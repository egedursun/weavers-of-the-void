from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.goods_tables import WORKSHOP_GOODS
from aerona.catalog.ownership import GUILD_KINDS, OWNER_CLASS
from aerona.constants.units import PERCENT
from aerona.core.total import total
from aerona.db.read_memo import memoized
from aerona.db.tables.economy import ProductionRunRow, WorkshopRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.estates import CompanyProfileRow
from aerona.db.tables.factions import FactionGoalRow, FactionProfileRow
from aerona.db.tables.faith import CultDoctrineRow, CultHoldingRow
from aerona.db.tables.labour import WorkerBodyRow
from aerona.db.tables.minds import MindProfileRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.orders import EconomicOrderRow
from aerona.db.tables.ownership import SiteProfitRow
from aerona.db.tables.polity import HouseProfileRow, PolityMemberRow, PolityProfileRow, VassalageRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.economy import CommodityKind, WorkshopKind
from aerona.domain.enums.entity import ENDED_STATUSES, EntityStatus
from aerona.domain.enums.faction import FactionGoalKind, FactionKind
from aerona.domain.enums.industry import OwnerClass
from aerona.domain.enums.labour import WorkerBodyForm
from aerona.domain.enums.minds import MindOrigin
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.orders import OwnershipRegime
from aerona.domain.enums.polity import LawKind
from aerona.engine.context import TickContext
from aerona.engine.economy.book import EconomyBook
from aerona.engine.faith.book import patron_node
from aerona.engine.finance.access import sold_share
from aerona.engine.finance.policy import PolicyBook, PolicyTally, subsidy_paid
from aerona.engine.industry.methods import local_price
from aerona.engine.industry.quality import premium
from aerona.engine.polity.laws import LawBook
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.prosperity import PROSPERITY_KEY, add_prosperity
from aerona.engine.primitives.queries import ended_node
from aerona.engine.primitives.records import heir_of
from aerona.engine.primitives.standing import still_standing
from aerona.engine.primitives.stats import stat
from aerona.engine.recording.record import record

THOUSAND = 1000
HARVEST_STEP = "harvest"
MADE_ORIGINS = frozenset({MindOrigin.MADE, MindOrigin.GROWN, MindOrigin.TRAINED, MindOrigin.COPIED})
WIDER_OWNERS: dict[OwnerClass, tuple[OwnerClass, ...]] = {
    OwnerClass.MERCHANTS: (OwnerClass.COMPANY, OwnerClass.INDIVIDUAL, OwnerClass.FOREIGN_POWER),
    OwnerClass.GUILD: (OwnerClass.COOPERATIVE, OwnerClass.COMPANY, OwnerClass.MADE_MIND),
    OwnerClass.HOUSE: (OwnerClass.INDIVIDUAL, OwnerClass.FOREIGN_POWER),
    OwnerClass.COMMUNITY: (OwnerClass.COOPERATIVE, OwnerClass.INDIVIDUAL),
    OwnerClass.CULT: (OwnerClass.GOD,),
    OwnerClass.REALM: (OwnerClass.FOREIGN_POWER, OwnerClass.MADE_MIND),
}


@dataclass
class ProfitTally:
    owned: int = 0
    sites: int = 0
    profit: int = 0
    losses: int = 0
    invested: int = 0
    taxes: int = 0
    lobbied: int = 0


@dataclass
class Ledger:
    owner: int | None
    community: int
    workshop: int | None
    resource: int | None
    site: str
    revenue: float = 0.0
    inputs: float = 0.0
    wages: float = 0.0
    upkeep: float = 0.0


async def company_owner(session: AsyncSession, community: EntityRow) -> int | None:
    query = select(CompanyProfileRow.faction_entity_id).where(CompanyProfileRow.headquarters_entity_id == community.id)
    return await session.scalar(query.order_by(CompanyProfileRow.faction_entity_id).limit(1))


async def cooperative_owner(session: AsyncSession, community: EntityRow) -> int | None:
    cooperative = await session.scalar(
        select(WorkerBodyRow.faction_node_id)
        .join(FactionProfileRow, FactionProfileRow.faction_entity_id == WorkerBodyRow.faction_node_id)
        .where(FactionProfileRow.home_entity_id == community.id, WorkerBodyRow.form == WorkerBodyForm.WORKER_COOPERATIVE)
        .order_by(WorkerBodyRow.faction_node_id)
        .limit(1)
    )
    if cooperative is not None:
        return cooperative
    query = select(FactionProfileRow.faction_entity_id).where(
        FactionProfileRow.home_entity_id == community.id, FactionProfileRow.kind == FactionKind.WORKERS_UNION
    )
    return await session.scalar(query.order_by(FactionProfileRow.faction_entity_id).limit(1))


async def individual_owner(session: AsyncSession, community: EntityRow) -> int | None:
    query = (
        select(MortalProfileRow.entity_id)
        .join(EntityRow, EntityRow.id == MortalProfileRow.entity_id)
        .where(EntityRow.location_id == community.id, EntityRow.status == EntityStatus.CANON)
    )
    owners = select(WorkshopRow.owner_node_id).where(WorkshopRow.community_entity_id == community.id, WorkshopRow.owner_node_id.is_not(None))
    ordered = query.order_by(MortalProfileRow.entity_id.in_(owners), MortalProfileRow.wealth.desc(), MortalProfileRow.entity_id)
    return await session.scalar(ordered.limit(1))


async def made_mind_owner(session: AsyncSession, community: EntityRow) -> int | None:
    here = select(EntityRow.id).where(EntityRow.location_id == community.id, EntityRow.status == EntityStatus.CANON)
    query = select(MindProfileRow.node_id).where(MindProfileRow.node_id.in_(here), MindProfileRow.origin.in_(list(MADE_ORIGINS)))
    return await session.scalar(query.order_by(MindProfileRow.node_id).limit(1))


async def foreign_owner(session: AsyncSession, community: EntityRow) -> int | None:
    realm = await session.scalar(select(PolityMemberRow.polity_entity_id).where(PolityMemberRow.member_entity_id == community.id).limit(1))
    subject = await session.get(VassalageRow, realm) if realm is not None else None
    return subject.overlord_entity_id if subject is not None else None


async def god_owner(session: AsyncSession, community: EntityRow) -> int | None:
    return await patron_node(session, community.id)


OWNER_FINDERS: Mapping[OwnerClass, Callable[[AsyncSession, EntityRow], Awaitable[int | None]]] = {
    OwnerClass.COMPANY: company_owner,
    OwnerClass.COOPERATIVE: cooperative_owner,
    OwnerClass.INDIVIDUAL: individual_owner,
    OwnerClass.MADE_MIND: made_mind_owner,
    OwnerClass.FOREIGN_POWER: foreign_owner,
    OwnerClass.GOD: god_owner,
}


async def wider_owner(ctx: TickContext, community: EntityRow, owner_class: OwnerClass) -> int | None:
    find = OWNER_FINDERS.get(owner_class)
    return await find(ctx.session, community) if find is not None else None


async def regime_class(ctx: TickContext, community: EntityRow, base: OwnerClass) -> OwnerClass:
    for wider in WIDER_OWNERS.get(base, ()):
        if ctx.rng(f"owner.{community.id}.{wider.value}").chance(ctx.rules.ownership.wider_owner_pct) and await wider_owner(ctx, community, wider) is not None:
            return wider
    return base


async def owner_for(ctx: TickContext, community: EntityRow, owner_class: OwnerClass) -> int:
    session = ctx.session
    found_wider = await wider_owner(ctx, community, owner_class)
    if found_wider is not None:
        return found_wider
    if owner_class in GUILD_KINDS:
        found = await session.scalar(
            select(FactionProfileRow.faction_entity_id)
            .where(FactionProfileRow.home_entity_id == community.id, FactionProfileRow.kind.in_(list(GUILD_KINDS[owner_class])))
            .order_by(FactionProfileRow.faction_entity_id)
            .limit(1)
        )
        return found if found is not None else community.id
    if owner_class is OwnerClass.CULT:
        found = await session.scalar(
            select(CultHoldingRow.cult_entity_id).where(CultHoldingRow.holding_entity_id == community.id).order_by(CultHoldingRow.cult_entity_id).limit(1)
        )
        return found if found is not None else community.id
    if owner_class is OwnerClass.REALM:
        found = await session.scalar(select(PolityMemberRow.polity_entity_id).where(PolityMemberRow.member_entity_id == community.id).limit(1))
        return found if found is not None else community.id
    if owner_class is OwnerClass.HOUSE:
        for house in await session.scalars(select(HouseProfileRow).where(HouseProfileRow.extinct_epoch.is_(None)).order_by(HouseProfileRow.house_entity_id)):
            if community.id in (house.seats or []):
                return house.house_entity_id
    return community.id


REGIME_OWNERS: Mapping[OwnershipRegime, OwnerClass] = total(
    OwnershipRegime,
    {
        OwnershipRegime.HOUSEHOLD: OwnerClass.INDIVIDUAL,
        OwnershipRegime.KIN_GROUP: OwnerClass.HOUSE,
        OwnershipRegime.COMMUNITY: OwnerClass.COMMUNITY,
        OwnershipRegime.TEMPLE: OwnerClass.CULT,
        OwnershipRegime.RULER: OwnerClass.REALM,
        OwnershipRegime.STATE: OwnerClass.REALM,
        OwnershipRegime.PRIVATE: OwnerClass.INDIVIDUAL,
        OwnershipRegime.COOPERATIVE: OwnerClass.COOPERATIVE,
        OwnershipRegime.COMPANY: OwnerClass.COMPANY,
        OwnershipRegime.COMMON: OwnerClass.COMMUNITY,
        OwnershipRegime.NONE: OwnerClass.COMMUNITY,
    },
)


@memoized(PolityMemberRow, EconomicOrderRow)
async def orders_over(session: AsyncSession, community_id: int) -> tuple[EconomicOrderRow, ...]:
    realm = await session.scalar(select(PolityMemberRow.polity_entity_id).where(PolityMemberRow.member_entity_id == community_id).limit(1))
    if realm is None:
        return ()
    return tuple(await session.scalars(select(EconomicOrderRow).where(EconomicOrderRow.polity_entity_id == realm).order_by(EconomicOrderRow.id)))


async def order_over(ctx: TickContext, community: EntityRow, kind: WorkshopKind) -> EconomicOrderRow | None:
    orders = await orders_over(ctx.session, community.id)
    good = WORKSHOP_GOODS.get(kind)
    return next((order for order in orders if order.sector is not None and order.sector is good), None) or next(
        (order for order in orders if order.sector is None), None
    )


async def base_class(ctx: TickContext, community: EntityRow, kind: WorkshopKind) -> OwnerClass:
    base = OWNER_CLASS.get(kind, OwnerClass.COMMUNITY)
    order = await order_over(ctx, community, kind) if base is OwnerClass.COMMUNITY else None
    return REGIME_OWNERS[order.ownership] if order is not None else base


async def pass_commons(ctx: TickContext, community: EntityRow, workshop: WorkshopRow, tally: ProfitTally) -> None:
    if workshop.owner_node_id != community.id or workshop.held:
        return
    order = await order_over(ctx, community, workshop.kind)
    if order is None or REGIME_OWNERS[order.ownership] is OwnerClass.COMMUNITY:
        return
    if not ctx.rng(f"owner.commons.{workshop.id}.{ctx.epoch}").chance(ctx.rules.ownership.order_shift_pct):
        return
    owner = await owner_for(ctx, community, REGIME_OWNERS[order.ownership])
    if owner == community.id or held(owner) or await ended_node(ctx.session, owner):
        return
    workshop.owner_node_id = owner
    tally.owned += 1
    await record(
        ctx,
        "ownership.commons_passed",
        roles={IncidentRole.PLACE: community.id, IncidentRole.BENEFICIARY: owner},
        facts={"workshop": workshop.kind, "ownership": order.ownership},
        place=community.id,
    )


async def pass_from_the_ended(ctx: TickContext, community: EntityRow, workshop: WorkshopRow, tally: ProfitTally) -> bool:
    if workshop.held or workshop.owner_node_id is None or await still_standing(ctx.session, workshop.owner_node_id):
        return False
    former = await ctx.session.get(EntityRow, workshop.owner_node_id)
    heir = await heir_of(ctx.session, former) if former is not None else None
    successor = heir.id if heir is not None and not held(heir.id) and heir.status not in ENDED_STATUSES else community.id
    workshop.owner_node_id = successor
    tally.owned += 1
    await record(
        ctx,
        "ownership.inherited",
        roles={IncidentRole.PLACE: community.id, IncidentRole.SUBJECT: former.id if former is not None else None, IncidentRole.BENEFICIARY: successor},
        facts={"workshop": workshop.kind},
        place=community.id,
    )
    return True


async def assign_owners(ctx: TickContext, book: EconomyBook, tally: ProfitTally) -> None:
    for community in book.communities:
        if held(community.id) or community.status in ENDED_STATUSES:
            continue
        for workshop in book.workshops.get(community.id, {}).values():
            if workshop.owner_node_id is not None:
                if not await pass_from_the_ended(ctx, community, workshop, tally):
                    await pass_commons(ctx, community, workshop, tally)
                continue
            if workshop.held:
                continue
            base = await base_class(ctx, community, workshop.kind)
            chosen = await owner_for(ctx, community, await regime_class(ctx, community, base))
            workshop.owner_node_id = community.id if await ended_node(ctx.session, chosen) else chosen
            tally.owned += 1


async def credit_owner(ctx: TickContext, owner_id: int | None, value: int) -> None:
    if owner_id is None or value == 0 or held(owner_id):
        return
    session = ctx.session
    table = ctx.rules.ownership
    for row_type, column in (
        (FactionProfileRow, "treasury"),
        (CultDoctrineRow, "treasury"),
        (PolityProfileRow, "treasury"),
        (SettlementProfileRow, "treasury"),
        (HouseProfileRow, "wealth"),
    ):
        row = await session.get(row_type, owner_id)
        if row is not None:
            setattr(row, column, max(0, int(getattr(row, column)) + value))
            return
    mortal = await session.get(MortalProfileRow, owner_id)
    if mortal is not None:
        if "standing" not in (mortal.locked or []):
            mortal.wealth = clamp_int(mortal.wealth + value / table.wealth_per_value, 0, PERCENT)
        return
    owner = await session.get(EntityRow, owner_id)
    if owner is not None:
        add_prosperity(ctx.rules, owner, round_half_up(value / table.prosperity_per_value))


async def purse_value(ctx: TickContext, owner_id: int) -> int:
    session = ctx.session
    for row_type, column in (
        (FactionProfileRow, "treasury"),
        (CultDoctrineRow, "treasury"),
        (PolityProfileRow, "treasury"),
        (SettlementProfileRow, "treasury"),
        (HouseProfileRow, "wealth"),
    ):
        row = await session.get(row_type, owner_id)
        if row is not None:
            return int(getattr(row, column))
    mortal = await session.get(MortalProfileRow, owner_id)
    if mortal is not None:
        return mortal.wealth * ctx.rules.ownership.wealth_per_value
    owner = await session.get(EntityRow, owner_id)
    prosperity = stat(owner, PROSPERITY_KEY) if owner is not None else None
    return int(prosperity * ctx.rules.ownership.prosperity_per_value) if prosperity is not None else 0


async def buy(ctx: TickContext, workshop: WorkshopRow, buyer_id: int) -> int | None:
    price = workshop.level * ctx.rules.ownership.price_per_level
    if workshop.owner_node_id == buyer_id or await purse_value(ctx, buyer_id) < price:
        return None
    await credit_owner(ctx, buyer_id, -price)
    await credit_owner(ctx, workshop.owner_node_id or workshop.community_entity_id, price)
    workshop.owner_node_id = buyer_id
    return price


def coin(ctx: TickContext, value: float) -> float:
    return value * ctx.rules.ownership.coin_pct / PERCENT / PERCENT


def run_value(book: EconomyBook, ctx: TickContext, run: ProductionRunRow) -> tuple[float, float]:
    revenue = run.quantity * local_price(book, run.community_entity_id, run.output) * premium(ctx.rules, run.quality)
    inputs = sum(
        units * local_price(book, run.community_entity_id, CommodityKind(commodity)) for commodity, units in run.inputs.items() if commodity in COMMODITY_KEYS
    )
    return coin(ctx, revenue), coin(ctx, inputs)


COMMODITY_KEYS = frozenset(kind.value for kind in CommodityKind)


async def ledgers_of(
    ctx: TickContext, book: EconomyBook, *, policies: PolicyBook | None = None, policy_tally: PolicyTally | None = None
) -> dict[tuple[int, str], Ledger]:
    table = ctx.rules.ownership
    ledgers: dict[tuple[int, str], Ledger] = {}
    runs = await ctx.session.scalars(
        select(ProductionRunRow).where(ProductionRunRow.epoch == ctx.epoch, ProductionRunRow.quantity > 0).order_by(ProductionRunRow.id)
    )
    for run in runs:
        community = run.community_entity_id
        workshop = book.workshop(community, run.workshop) if run.workshop is not None and run.resource_entity_id is None else None
        if run.resource_entity_id is not None:
            owners = [owner for owner in book.owners.get(run.resource_entity_id, []) if await still_standing(ctx.session, owner)]
            key = (community, f"resource.{run.resource_entity_id}")
            ledger = ledgers.setdefault(key, Ledger(owners[0] if owners else community, community, None, run.resource_entity_id, run.step))
        elif run.step == HARVEST_STEP:
            key = (community, "fields")
            if key not in ledgers:
                land = book.entities.get(community)
                landlord = await owner_for(ctx, land, OwnerClass.HOUSE) if land is not None else community
                ledgers[key] = Ledger(landlord, community, None, None, "fields")
            ledger = ledgers[key]
        elif workshop is not None:
            key = (community, f"workshop.{workshop.id}")
            ledger = ledgers.setdefault(key, Ledger(workshop.owner_node_id or community, community, workshop.id, None, workshop.kind.value))
            ledger.upkeep = workshop.level * table.upkeep_per_level
        else:
            continue
        revenue, inputs = run_value(book, ctx, run)
        revenue *= sold_share(ctx.rules, book.industry.get(community))
        if policies is not None:
            revenue += await subsidy_paid(ctx, policies, community, run.output, revenue, tally=policy_tally)
        ledger.revenue += revenue
        ledger.inputs += inputs
        ledger.wages += run.workers * table.wage_per_1000_workers / THOUSAND
    return ledgers


async def settle(ctx: TickContext, book: EconomyBook, ledger: Ledger, tally: ProfitTally) -> SiteProfitRow:
    table = ctx.rules.ownership
    if ledger.owner is not None and not await still_standing(ctx.session, ledger.owner):
        ledger.owner = ledger.community
    settlement = await ctx.session.get(SettlementProfileRow, ledger.community)
    taxes = ledger.revenue * (settlement.tax_rate if settlement is not None else 0) / PERCENT
    profit = round_half_up(ledger.revenue - ledger.inputs - ledger.wages - ledger.upkeep - taxes)
    invested = round_half_up(profit * table.invest_pct / PERCENT) if profit > 0 and settlement is not None else 0
    row = SiteProfitRow(
        epoch=ctx.epoch,
        owner_node_id=ledger.owner,
        community_node_id=ledger.community,
        workshop_id=ledger.workshop,
        resource_node_id=ledger.resource,
        site=ledger.site,
        revenue=round_half_up(ledger.revenue),
        inputs=round_half_up(ledger.inputs),
        wages=round_half_up(ledger.wages),
        upkeep=round_half_up(ledger.upkeep),
        taxes=round_half_up(taxes),
        profit=profit,
        invested=invested,
        locked=[],
    )
    ctx.session.add(row)
    if settlement is not None and not held(ledger.community):
        settlement.treasury += row.taxes
        if "investment_pool" not in (settlement.locked or []):
            settlement.investment_pool += invested
    community = book.entities.get(ledger.community)
    if community is not None and not held(community.id):
        add_prosperity(ctx.rules, community, round_half_up(row.wages / table.prosperity_per_value))
    await credit_owner(ctx, ledger.owner, profit - invested)
    tally.sites += 1
    tally.taxes += row.taxes
    tally.invested += invested
    if profit >= 0:
        tally.profit += profit
    else:
        tally.losses -= profit
    return row


async def press(ctx: TickContext, faction_id: int, kind: FactionGoalKind, *, target: int | None, key: str | None, progress: int) -> bool:
    if held(faction_id) or (target is not None and await ended_node(ctx.session, target)):
        return False
    goal = await ctx.session.scalar(
        select(FactionGoalRow).where(FactionGoalRow.faction_entity_id == faction_id, FactionGoalRow.kind == kind, FactionGoalRow.achieved_epoch.is_(None))
    )
    if goal is None:
        goal = FactionGoalRow(
            faction_entity_id=faction_id,
            kind=kind,
            target_node_id=target,
            target_key=key,
            priority=PERCENT // 2,
            progress=0,
            since_epoch=ctx.epoch,
            set_by_player=False,
            locked=[],
        )
        ctx.session.add(goal)
    if "progress" not in goal.locked:
        goal.progress = clamp_int(goal.progress + progress, 0, PERCENT)
    return True


async def lobby(ctx: TickContext, book: EconomyBook, rows: list[SiteProfitRow], banned: set[int], tally: ProfitTally) -> None:
    table = ctx.rules.ownership
    revenue: dict[int, int] = defaultdict(int)
    taxes: dict[int, int] = defaultdict(int)
    homes: dict[int, int] = {}
    for row in rows:
        if row.owner_node_id is None:
            continue
        revenue[row.owner_node_id] += row.revenue
        taxes[row.owner_node_id] += row.taxes
        homes.setdefault(row.owner_node_id, row.community_node_id)
    for owner_id in sorted(revenue):
        profile = await ctx.session.get(FactionProfileRow, owner_id)
        if profile is None:
            continue
        home = homes[owner_id]
        realm = await ctx.session.scalar(select(PolityMemberRow.polity_entity_id).where(PolityMemberRow.member_entity_id == home).limit(1))
        if revenue[owner_id] > 0 and taxes[owner_id] * PERCENT >= revenue[owner_id] * table.lobby_tax_pct:
            tally.lobbied += await press(ctx, owner_id, FactionGoalKind.LOWER_TAXES, target=realm or home, key=None, progress=table.lobby_progress)
        if home in banned:
            tally.lobbied += await press(
                ctx, owner_id, FactionGoalKind.ABOLISH_LAW, target=realm or home, key=LawKind.MAGIC_BAN.value, progress=table.law_progress
            )


async def magic_banned(session: AsyncSession, book: EconomyBook) -> set[int]:
    laws = await LawBook.load(session)
    return {community.id for community in book.communities if laws.in_force(community.id, LawKind.MAGIC_BAN) is not None}


def barred_works(book: EconomyBook, banned: set[int]) -> set[int]:
    return {community_id for community_id in banned if (row := book.industry.get(community_id)) is not None and row.magic > 0}


@memoized(WorkshopRow)
async def outside_owners(session: AsyncSession) -> dict[int, frozenset[int]]:
    found: dict[int, set[int]] = {}
    statement = select(WorkshopRow.community_entity_id, WorkshopRow.owner_node_id).where(WorkshopRow.owner_node_id.is_not(None))
    for community_id, owner in await session.execute(statement):
        if owner is not None and owner != community_id:
            found.setdefault(community_id, set()).add(owner)
    return {community_id: frozenset(owners) for community_id, owners in found.items()}


async def owners_starved(session: AsyncSession, community_id: int) -> int:
    return len((await outside_owners(session)).get(community_id, frozenset()))


async def tend_profits(ctx: TickContext, book: EconomyBook, tally: ProfitTally) -> list[SiteProfitRow]:
    await assign_owners(ctx, book, tally)
    policies = await PolicyBook.load(ctx, book)
    ledgers = await ledgers_of(ctx, book, policies=policies, policy_tally=PolicyTally())
    rows = [await settle(ctx, book, ledger, tally) for ledger in ledgers.values() if not held(ledger.community)]
    banned = barred_works(book, await magic_banned(ctx.session, book))
    await lobby(ctx, book, rows, banned, tally)
    return rows
