from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.civilization import TIER_LABELS
from aerona.constants.units import PERCENT
from aerona.core.errors import NotFoundError, ValidationFailedError
from aerona.core.total import total
from aerona.db.faction_kinds import kinds_by_faction
from aerona.db.record_context import Term
from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.repositories.entities import EntityRepository
from aerona.db.repositories.worlds import WorldRepository
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.cosmic_state import CivilizationTierLockRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.lore import ThreadLinkRow, ThreadRow
from aerona.db.tables.warfare import CaptiveRow
from aerona.db.write_guard import held, unheld
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.chronicle import ThreadLinkRole, ThreadStatus
from aerona.domain.enums.civilization import DebtTiming, IndependenceAnswer, TierCapability
from aerona.domain.enums.cycles import AdoptionKind
from aerona.domain.enums.entity import COMMUNITY_TYPES, CivilizationTier, EngineKind, EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.mind import MemoryKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.polity import ClauseKind, PartyRole, TreatyKind
from aerona.domain.enums.records import FactUnit, StepAction
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.enums.war import CaptiveStatus, DebtStatus, WarCause
from aerona.domain.models.entity_stats import FactionStats, ItemStats, KnowledgeStats, PlaceStats
from aerona.engine.context import TickContext
from aerona.engine.cosmos.routes import RouteBook, method_label
from aerona.engine.cosmos.tiers import TierScene, may, planned_tiers, tier_lock, tier_of
from aerona.engine.cycles.lineage import kinship_of
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.monetary.authorities import PLAIN_MONEY, money_word
from aerona.engine.mortal.course import life_moment, life_window
from aerona.engine.mortal.kin import fosterers_of, parents_of
from aerona.engine.phase import Phase
from aerona.engine.polity.accords import Clause, sign
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.maturity import life_years
from aerona.engine.primitives.numbers import clamp_percent
from aerona.engine.primitives.queries import BondIndex, active_bonds, canon
from aerona.engine.primitives.records import RecordSpec, open_record
from aerona.engine.primitives.stats import headcount, put_stat, stat, stat_or
from aerona.engine.recording.record import StepDraft
from aerona.engine.recording.record import record as record_incident
from aerona.engine.services.community_relations import change_relation, relation
from aerona.engine.services.war import declare_war
from aerona.rules.registry import Rules

T = CivilizationTier
TIER_TYPES = frozenset({EntityType.PEOPLE, EntityType.FACTION, EntityType.SETTLEMENT})
GOODS_TYPES = frozenset({EntityType.RESOURCE, EntityType.ITEM, EntityType.VESSEL, EntityType.STRUCTURE})
VALUE_KEYS = ("might", "damage", "protection", "splendor", "speed")
WEALTH_KEY = "wealth"
PROSPERITY_KEY = "prosperity"
AGE_KEY = "age"
GOODS = "goods"


@dataclass(frozen=True)
class AdoptionTie:
    words: str
    regard_pct: int
    heir: bool


ADOPTION_TIES = total(
    AdoptionKind,
    {
        AdoptionKind.HEIR: AdoptionTie("as an heir", 150, heir=True),
        AdoptionKind.WARD: AdoptionTie("as a ward", 70, heir=False),
        AdoptionKind.FOSTER: AdoptionTie("as a fosterling", 100, heir=False),
        AdoptionKind.SPONSOR: AdoptionTie("under a sponsorship", 60, heir=False),
        AdoptionKind.BLOOD_BOND: AdoptionTie("by a bond of blood", 130, heir=False),
        AdoptionKind.CHOSEN_KIN: AdoptionTie("as chosen kin", 120, heir=False),
    },
)


def tier_name(tier: int) -> str:
    return TIER_LABELS[T(tier)].lower()


async def _dwell_blocked(ctx: TickContext, entity: EntityRow, old: int, new: int) -> bool:
    direction = 1 if new > old else -1
    previous = entity.civ_tier_previous
    last_direction = direction if previous is None or previous == old else (1 if old > previous else -1)
    recent = entity.civ_tier_epoch is not None and ctx.epoch - entity.civ_tier_epoch < ctx.rules.civilization.stage_min_epochs
    return recent and last_direction != direction


async def apply_tier(ctx: TickContext, entity: EntityRow, new: int, *, forced: bool = False) -> bool:
    old = tier_of(entity)
    if entity.civ_tier is None:
        entity.civ_tier = old
    if new == old or (not forced and await _dwell_blocked(ctx, entity, old, new)):
        return False
    entity.civ_tier_epoch = ctx.epoch
    entity.civ_tier_previous = old
    entity.civ_tier = new
    repository = EntityRepository(ctx.session)
    if new > old and new >= T.KINGDOM:
        await record_incident(
            ctx, "civilization.rose", roles={IncidentRole.SUBJECT: entity.id}, facts={"tier": int(new), "tier_label": tier_name(new), "from_tier": int(old)}
        )
        if new >= T.WORLD_EMPIRE:
            await repository.add_flag(entity.id, EntityFlag.EMPIRE, ctx.epoch)
    if new < old and old >= T.KINGDOM:
        await record_incident(
            ctx, "civilization.declined", roles={IncidentRole.SUBJECT: entity.id}, facts={"tier": int(new), "tier_label": tier_name(new), "from_tier": int(old)}
        )
    if new < T.WORLD_EMPIRE <= old:
        await repository.remove_flag(entity.id, EntityFlag.EMPIRE)
    return True


async def update_tiers(ctx: TickContext) -> int:
    scene = await TierScene.load(ctx.session, ctx.rules)
    candidates = await canon(ctx.session, TIER_TYPES)
    targets, forced = planned_tiers(scene, candidates)
    changed = 0
    for entity in unheld(candidates):
        locked = await tier_lock(ctx.session, entity.id)
        new = locked if locked is not None else targets[entity.id]
        if await apply_tier(ctx, entity, new, forced=locked is None and entity.id in forced):
            changed += 1
    return changed


async def colony_independence(ctx: TickContext) -> int:
    civ = ctx.rules.civilization
    rng = ctx.rng("independence")
    freed = 0
    for colony in await EntityRepository(ctx.session).with_flag(EntityFlag.COLONY):
        if colony.entity_type is not EntityType.SETTLEMENT or ctx.epoch - colony.birth_epoch < civ.colony_independence_min_age:
            continue
        bond = next(iter(await active_bonds(ctx.session, [BondKind.RULES], targets=[colony.id])), None)
        mother = await ctx.session.get(EntityRow, bond.source_node_id) if bond is not None else None
        if bond is None or mother is None or mother.status is not EntityStatus.CANON:
            continue
        far = mother.world_id != colony.world_id
        await change_relation(
            ctx, mother.id, colony.id, -(civ.colony_far_cooling if far else civ.colony_near_cooling), MemoryKind.ILL_WILL, note="distance from the homeland"
        )
        chance = (civ.colony_far_independence_chance if far else civ.colony_near_independence_chance) / PERCENT
        chance += (stat_or(colony, PROSPERITY_KEY, civ.colony_prosperity_base) - civ.colony_prosperity_base) / civ.colony_prosperity_divisor
        chance += civ.colony_grudge_bonus_pct / PERCENT if await relation(ctx.session, ctx.rules, mother.id, colony.id) < 0 else 0
        if rng.probability(chance):
            await declare_independence(ctx, colony, mother, bond, war=rng.chance(civ.independence_war_chance))
            freed += 1
    return freed


async def declare_independence(ctx: TickContext, colony: EntityRow, mother: EntityRow, bond: BondRow, *, war: bool) -> str:
    repository = EntityRepository(ctx.session)
    await BondRepository(ctx.session).deactivate(bond, ctx.epoch, "independence")
    await repository.remove_flag(colony.id, EntityFlag.COLONY)
    await repository.add_flag(colony.id, EntityFlag.INDEPENDENT, ctx.epoch)
    fought = war and await declare_war(ctx, mother.id, colony.id, "war of independence", cause=WarCause.INDEPENDENCE)
    written = await record_incident(
        ctx,
        "civilization.independence",
        roles={IncidentRole.ACTOR: colony.id, IncidentRole.OPPONENT: mother.id},
        facts={"answer": IndependenceAnswer.WAR if fought else IndependenceAnswer.RELEASED},
    )
    return written.text


async def _federated(session: AsyncSession) -> tuple[set[int], int]:
    kinds = await kinds_by_faction(session)
    federations = {item.id for item in await canon(session, [EntityType.FACTION]) if kinds.get(item.id) is FactionKind.INTERWORLD_FEDERATION}
    members = {bond.source_node_id for bond in await active_bonds(session, [BondKind.MEMBER_OF], targets=list(federations))} if federations else set()
    return members, len(federations)


async def found_federation_of(ctx: TickContext, members: list[EntityRow]) -> EntityRow:
    civ = ctx.rules.civilization
    first = members[0]
    federation = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            name=f"{first.name} Federation",
            entity_type=EntityType.FACTION,
            body=f"{', '.join(item.name for item in members)} swore to each other across the worlds and founded a federation.",
            stats=FactionStats(strength=civ.federation_strength, wealth=civ.federation_wealth, sway=civ.federation_sway),
            power=civ.federation_power,
            world_id=first.world_id,
            location_id=first.location_id if first.entity_type is not EntityType.SETTLEMENT else first.id,
            subtype="interworld federation",
            engine_kind=EngineKind.INTERWORLD_FEDERATION,
            flags=(EntityFlag.FEDERATION,),
        ),
    )
    for member in members:
        await BondRepository(ctx.session).connect(BondDraft(member.id, federation.id, BondKind.MEMBER_OF, ctx.epoch, "federation oath"))
    await record_incident(ctx, "civilization.federation", roles={IncidentRole.PRODUCT: federation.id, IncidentRole.MEMBER: [item.id for item in members]})
    return federation


async def federations(ctx: TickContext) -> EntityRow | None:
    civ = ctx.rules.civilization
    members_already, count = await _federated(ctx.session)
    if count >= civ.federation_max:
        return None
    allies = await BondIndex.load(ctx.session, [BondKind.ALLY])
    rng = ctx.rng("federation")
    for node in await canon(ctx.session, COMMUNITY_TYPES):
        if node.id in members_already or not may(ctx.rules, node, TierCapability.FEDERATION):
            continue
        partner_ids = {bond.other_end(node.id) for bond in allies.touching(node.id, BondKind.ALLY)}
        partners = [await ctx.session.get(EntityRow, item) for item in sorted(partner_ids - members_already)]
        members = [
            node,
            *(item for item in partners if item is not None and item.status is EntityStatus.CANON and may(ctx.rules, item, TierCapability.FEDERATION)),
        ]
        if len(members) < civ.federation_min_members or len({item.world_id for item in members}) < civ.federation_min_worlds:
            continue
        if not rng.chance(civ.federation_chance):
            continue
        return await found_federation_of(ctx, members)
    return None


async def reveal_previous_creation(ctx: TickContext, world: WorldRow) -> EntityRow | None:
    regions = unheld(await canon(ctx.session, [EntityType.REGION], world.id))
    if not regions or held(world.id):
        return None
    civ = ctx.rules.civilization
    rng = ctx.rng(f"previous_creation.{world.id}")
    region = max(regions, key=lambda item: (stat_or(item, "danger", 0), -item.id))
    creator = await CosmosRepository(ctx.session).creator()
    maker = creator.name if creator is not None else "the creator"
    ruin = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            name=f"Ruins beneath {region.name}",
            entity_type=EntityType.PLACE,
            body=f"Beneath {region.name} were found the remains of a civilization that {maker} created and forgot before this cosmos.",
            stats=PlaceStats(
                danger=clamp_percent(civ.relic_site_danger + rng.die(civ.relic_site_danger_die)),
                fertility=civ.relic_site_fertility,
                mystery=civ.relic_site_mystery,
            ),
            power=civ.relic_site_power,
            world_id=world.id,
            location_id=region.id,
            subtype="ruin of the previous creation",
            flags=(EntityFlag.PREVIOUS_CREATION, EntityFlag.RUIN),
        ),
    )
    relic = await _relic(ctx, region, ruin)
    knowledge = await _ancient_knowledge(ctx, world)
    await BondRepository(ctx.session).connect(BondDraft(ruin.id, knowledge.id, BondKind.SOURCE_OF, ctx.epoch, "hidden in the ruins"))
    thread = ThreadRow(
        epoch=ctx.epoch,
        text=f"Ruins of a previous creation were found in {world.name}. What they hold is not yet known.",
        status=ThreadStatus.OPEN,
    )
    ctx.session.add(thread)
    await ctx.session.flush()
    ctx.session.add_all(
        ThreadLinkRow(thread_id=thread.id, entity_id=item.id, role=ThreadLinkRole.RELATED, epoch=ctx.epoch) for item in (ruin, relic, knowledge)
    )
    await record_incident(
        ctx,
        "civilization.previous_creation",
        roles={IncidentRole.PLACE: ruin.id, IncidentRole.PRODUCT: [relic.id, knowledge.id], IncidentRole.SUBJECT: world.id},
        world_id=world.id,
        place=ruin.id,
    )
    return ruin


async def _relic(ctx: TickContext, region: EntityRow, ruin: EntityRow) -> EntityRow:
    civ = ctx.rules.civilization
    dice = ctx.rng(f"relic.{ruin.id}")
    return await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            name=f"{region.name} Relic",
            entity_type=EntityType.ITEM,
            body="An object of a forgotten civilization, found in the ruins; it carries a curse.",
            stats=ItemStats(
                damage=clamp_percent(civ.heirloom_damage + dice.die(civ.heirloom_damage_die)),
                protection=clamp_percent(civ.heirloom_protection + dice.die(civ.heirloom_protection_die)),
                might=clamp_percent(civ.heirloom_might + dice.die(civ.heirloom_might_die)),
                curse=clamp_percent(civ.heirloom_curse + dice.die(civ.heirloom_curse_die)),
            ),
            power=civ.heirloom_power,
            world_id=ruin.world_id,
            location_id=ruin.id,
            subtype="relic of the previous creation",
            flags=(EntityFlag.PREVIOUS_CREATION, EntityFlag.CURSED),
        ),
    )


async def _ancient_knowledge(ctx: TickContext, world: WorldRow) -> EntityRow:
    civ = ctx.rules.civilization
    forbidden = ctx.rng(f"ancient.{world.id}").chance(civ.ancient_knowledge_forbidden_chance)
    return await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            name=f"Knowledge of the Previous Creation ({world.name})",
            entity_type=EntityType.KNOWLEDGE,
            body="A knowledge older than this cosmos, hidden in the ruins.",
            stats=KnowledgeStats(level=civ.ancient_knowledge_level, spread=0),
            power=civ.ancient_knowledge_power,
            world_id=world.id,
            subtype="forgotten knowledge",
            knowledge_branch=KnowledgeBranch.FORBIDDEN if forbidden else KnowledgeBranch.MAGIC,
            flags=(EntityFlag.PREVIOUS_CREATION, EntityFlag.LOST),
        ),
    )


async def previous_creations(ctx: TickContext) -> int:
    marked = {entity.world_id for entity in await EntityRepository(ctx.session).with_flag(EntityFlag.PREVIOUS_CREATION, status=None)}
    found = 0
    for world in await WorldRepository(ctx.session).reachable_worlds():
        if world.id in marked or not ctx.rng(f"previous_roll.{world.id}").chance(ctx.rules.civilization.previous_creation_relic_chance):
            continue
        if await reveal_previous_creation(ctx, world) is not None:
            found += 1
    return found


def wealth_key(entity: EntityRow) -> str | None:
    if stat(entity, WEALTH_KEY) is not None:
        return WEALTH_KEY
    return PROSPERITY_KEY if stat(entity, PROSPERITY_KEY) is not None else None


def wealth_of(entity: EntityRow) -> int | None:
    key = wealth_key(entity)
    return stat(entity, key) if key is not None else None


def transfer(rules: Rules, entity: EntityRow, delta: int) -> None:
    key = wealth_key(entity)
    if key is not None:
        put_stat(rules, entity, key, stat_or(entity, key, 0) + delta)


async def repay(ctx: TickContext, bond: BondRow, debtor: EntityRow, creditor: EntityRow) -> str:
    amount = bond.debt_amount or 0
    paid = amount if wealth_of(debtor) is not None else 0
    transfer(ctx.rules, debtor, -paid)
    transfer(ctx.rules, creditor, paid)
    overdue = bond.debt_status is DebtStatus.OVERDUE
    bond.debt_status = DebtStatus.REPAID
    await BondRepository(ctx.session).deactivate(bond, ctx.epoch, "debt paid")
    await change_relation(ctx, debtor.id, creditor.id, ctx.rules.civilization.loan_repay_relation, MemoryKind.KEPT_OATH, note="debt paid")
    written = await record_incident(
        ctx,
        "civilization.debt_paid",
        roles={IncidentRole.BORROWER: debtor.id, IncidentRole.LENDER: creditor.id},
        facts={"amount": amount, "goods": bond.debt_what or PLAIN_MONEY, "overdue": DebtTiming.OVERDUE if overdue else DebtTiming.ON_TIME},
        steps=(StepDraft(StepAction.REPAY, actor=debtor.id, target=creditor.id, amount=paid, unit=FactUnit.WEALTH_POINTS),),
    )
    return written.text


async def _debt_parties(ctx: TickContext, bond: BondRow) -> tuple[EntityRow, EntityRow] | None:
    debtor, creditor = await ctx.session.get(EntityRow, bond.source_node_id), await ctx.session.get(EntityRow, bond.target_node_id)
    if debtor is None or creditor is None or debtor.status is not EntityStatus.CANON or creditor.status is not EntityStatus.CANON:
        await BondRepository(ctx.session).deactivate(bond, ctx.epoch, "a party is gone")
        return None
    return debtor, creditor


async def repayments(ctx: TickContext) -> int:
    civ = ctx.rules.civilization
    rng = ctx.rng("repay")
    paid = 0
    for bond in await active_bonds(ctx.session, [BondKind.OWES]):
        parties = await _debt_parties(ctx, bond)
        if parties is None or held(*(party.id for party in parties)):
            continue
        have = wealth_of(parties[0])
        if have is not None and have - (bond.debt_amount or 0) < civ.loan_repay_reserve:
            continue
        if rng.chance(civ.loan_repay_chance):
            await repay(ctx, bond, *parties)
            paid += 1
    return paid


async def late_debts(ctx: TickContext) -> int:
    marked = 0
    for bond in await active_bonds(ctx.session, [BondKind.OWES]):
        if held(bond.source_node_id, bond.target_node_id):
            continue
        if bond.debt_status is DebtStatus.OVERDUE or bond.debt_due_epoch is None or bond.debt_due_epoch >= ctx.epoch:
            continue
        parties = await _debt_parties(ctx, bond)
        if parties is None:
            continue
        debtor, creditor = parties
        await change_relation(ctx, creditor.id, debtor.id, -ctx.rules.civilization.loan_default_relation, MemoryKind.CHEATED_US, note="unpaid debt")
        bond.debt_status = DebtStatus.OVERDUE
        await record_incident(
            ctx,
            "civilization.debt_late",
            roles={IncidentRole.BORROWER: debtor.id, IncidentRole.LENDER: creditor.id},
            facts={
                "amount": bond.debt_amount or 0,
                "goods": bond.debt_what or PLAIN_MONEY,
                "due_epoch": bond.debt_due_epoch,
                "relation": -ctx.rules.civilization.loan_default_relation,
            },
        )
        marked += 1
    return marked


async def lend(ctx: TickContext, lender: EntityRow, borrower: EntityRow, amount: int) -> str:
    civ = ctx.rules.civilization
    lent = max(1, min(amount, wealth_of(lender) or amount))
    what = await money_word(ctx.session, lender.id) if wealth_key(lender) == WEALTH_KEY else GOODS
    due = ctx.epoch + civ.loan_term
    transfer(ctx.rules, lender, -lent)
    transfer(ctx.rules, borrower, lent)
    owes = next(iter(await active_bonds(ctx.session, [BondKind.OWES], sources=[borrower.id], targets=[lender.id])), None)
    if owes is None:
        await BondRepository(ctx.session).connect(
            BondDraft(borrower.id, lender.id, BondKind.OWES, ctx.epoch, f"loan of {lent} {what}", debt_amount=lent, debt_what=what, debt_due_epoch=due)
        )
        owes = next(iter(await active_bonds(ctx.session, [BondKind.OWES], sources=[borrower.id], targets=[lender.id])), None)
    else:
        owes.debt_amount = (owes.debt_amount or 0) + lent
        owes.debt_due_epoch = max(owes.debt_due_epoch or due, due)
        owes.description = f"loan of {owes.debt_amount} {owes.debt_what or what}"
    if owes is not None and owes.debt_status is None:
        owes.debt_status = DebtStatus.OPEN
    await change_relation(ctx, lender.id, borrower.id, civ.loan_relation, MemoryKind.GIFTED_ME, note="loan")
    written = await record_incident(
        ctx,
        "civilization.loan",
        roles={IncidentRole.LENDER: lender.id, IncidentRole.BORROWER: borrower.id},
        facts={"amount": lent, "goods": what, "due_epoch": due},
        terms=[Term("rules.civilization.loan_term", civ.loan_term)],
    )
    return written.text


def may_lend(rules: Rules, lender: EntityRow) -> bool:
    return (wealth_of(lender) or 0) >= rules.civilization.loan_lender_min and may(rules, lender, TierCapability.LOAN)


def loan_size(rules: Rules, lender: EntityRow, borrower: EntityRow) -> int:
    civ = rules.civilization
    spare = (wealth_of(lender) or 0) - civ.loan_lender_min
    wanted = civ.loan_borrower_max - (wealth_of(borrower) or 0)
    return max(1, min(civ.loan_amount, spare, wanted))


def may_borrow(rules: Rules, borrower: EntityRow) -> bool:
    return (wealth_of(borrower) or 0) <= rules.civilization.loan_borrower_max


async def _loan_candidates(ctx: TickContext) -> list[tuple[EntityRow, EntityRow]]:
    civ = ctx.rules.civilization
    communities = [item for item in unheld(await canon(ctx.session, COMMUNITY_TYPES)) if wealth_key(item) is not None]
    lenders = [item for item in communities if may_lend(ctx.rules, item)]
    borrowers = [item for item in communities if may_borrow(ctx.rules, item)]
    if not lenders or not borrowers:
        return []
    atlas = await RegionAtlas.load(ctx.session)
    enemies = {frozenset((bond.source_node_id, bond.target_node_id)) for bond in await active_bonds(ctx.session, [BondKind.ENEMY])}
    owing = {(bond.source_node_id, bond.target_node_id) for bond in await active_bonds(ctx.session, [BondKind.OWES])}
    return [
        (lender, borrower)
        for lender in lenders
        for borrower in borrowers
        if borrower.id != lender.id
        and borrower.world_id == lender.world_id
        and frozenset((lender.id, borrower.id)) not in enemies
        and (borrower.id, lender.id) not in owing
        and atlas.distance(lender.id, borrower.id) <= civ.loan_distance
    ]


async def spontaneous_loans(ctx: TickContext) -> int:
    await repayments(ctx)
    await late_debts(ctx)
    civ = ctx.rules.civilization
    helped: set[int] = set()
    for lender, borrower in ctx.rng("loan.order").shuffled(await _loan_candidates(ctx)):
        if borrower.id in helped or not may_lend(ctx.rules, lender) or not may_borrow(ctx.rules, borrower):
            continue
        if not ctx.rng(f"loan.{lender.id}.{borrower.id}").chance(civ.loan_chance):
            continue
        await lend(ctx, lender, borrower, loan_size(ctx.rules, lender, borrower))
        helped.add(borrower.id)
    return len(helped)


def good_value(entity: EntityRow) -> int:
    value = stat(entity, "value")
    if value is not None:
        return value
    return max((stat(entity, key) or 0 for key in VALUE_KEYS), default=0)


async def owned_goods(ctx: TickContext, owner_id: int) -> list[EntityRow]:
    goods = []
    for bond in await active_bonds(ctx.session, [BondKind.OWNS], sources=[owner_id]):
        item = await ctx.session.get(EntityRow, bond.target_node_id)
        if item is not None and item.status is EntityStatus.CANON and item.entity_type in GOODS_TYPES:
            goods.append(item)
    return goods


async def swap_goods(ctx: TickContext, first: EntityRow, second: EntityRow, first_good: EntityRow, second_good: EntityRow) -> str:
    bonds = BondRepository(ctx.session)
    await bonds.close_between(first.id, first_good.id, [BondKind.OWNS], ctx.epoch, "bartered away")
    await bonds.close_between(second.id, second_good.id, [BondKind.OWNS], ctx.epoch, "bartered away")
    await bonds.connect(BondDraft(first.id, second_good.id, BondKind.OWNS, ctx.epoch, "barter"))
    await bonds.connect(BondDraft(second.id, first_good.id, BondKind.OWNS, ctx.epoch, "barter"))
    await change_relation(ctx, first.id, second.id, ctx.rules.civilization.barter_relation, MemoryKind.TRADED_WITH, note="barter")
    written = await record_incident(
        ctx,
        "civilization.barter",
        roles={IncidentRole.BUYER: first.id, IncidentRole.SELLER: second.id, IncidentRole.INSTRUMENT: [first_good.id, second_good.id]},
        facts={"value_given": good_value(first_good), "value_taken": good_value(second_good)},
    )
    return written.text


async def _barter_goods(ctx: TickContext, first: EntityRow, second: EntityRow, moved: set[int]) -> tuple[EntityRow, EntityRow] | None:
    gap = ctx.rules.civilization.barter_max_value_diff
    theirs_all = [item for item in await owned_goods(ctx, second.id) if item.id not in moved]
    for mine in await owned_goods(ctx, first.id):
        if mine.id in moved:
            continue
        theirs = next((item for item in theirs_all if abs(good_value(item) - good_value(mine)) <= gap), None)
        if theirs is not None:
            return mine, theirs
    return None


async def spontaneous_barter(ctx: TickContext) -> int:
    enemies = {frozenset((bond.source_node_id, bond.target_node_id)) for bond in await active_bonds(ctx.session, [BondKind.ENEMY])}
    moved: set[int] = set()
    bartered = 0
    for bond in ctx.rng("barter.order").shuffled(await active_bonds(ctx.session, [BondKind.TRADES_WITH])):
        first, second = await ctx.session.get(EntityRow, bond.source_node_id), await ctx.session.get(EntityRow, bond.target_node_id)
        if first is None or second is None or first.id == second.id or first.status is not EntityStatus.CANON or second.status is not EntityStatus.CANON:
            continue
        if held(first.id, second.id) or frozenset((first.id, second.id)) in enemies:
            continue
        goods = await _barter_goods(ctx, first, second, moved)
        if goods is None or not ctx.rng(f"barter.{first.id}.{second.id}").chance(ctx.rules.civilization.barter_chance):
            continue
        await swap_goods(ctx, first, second, *goods)
        moved.update(item.id for item in goods)
        bartered += 1
    return bartered


async def adoption_custom(ctx: TickContext, adopter: EntityRow) -> AdoptionKind:
    system = await kinship_of(ctx.session, adopter)
    return system.adoption if system is not None else AdoptionKind.FOSTER


async def in_time_to_adopt(ctx: TickContext, adopter: EntityRow, child: EntityRow) -> bool:
    floor, ceiling = await life_window(ctx, [adopter], (child, life_years(ctx.rules, child, ctx.rules.civilization.adoption_max_child_age)))
    return floor < ceiling


async def adopt(ctx: TickContext, adopter: EntityRow, child: EntityRow) -> str:
    kind = await adoption_custom(ctx, adopter)
    tie = ADOPTION_TIES[kind]
    await BondRepository(ctx.session).connect(BondDraft(child.id, adopter.id, BondKind.FOSTERED_BY, ctx.epoch, f"adopted: {tie.words}"))
    relation_row = ctx.rules.civilization.adoption_relation * tie.regard_pct // PERCENT
    await change_relation(ctx, adopter.id, child.id, relation_row, MemoryKind.GOODWILL, note="adoption")
    if tie.heir:
        await BondRepository(ctx.session).connect(BondDraft(adopter.id, child.id, BondKind.PARENT_OF, ctx.epoch, "made heir by adoption"))
    written = await record_incident(
        ctx,
        "civilization.adoption",
        roles={IncidentRole.PARENT: adopter.id, IncidentRole.CHILD: child.id},
        facts={"custom": kind, "heir": int(tie.heir), "regard": relation_row},
        at_moment=await life_moment(
            ctx, "civilization.adoption", [adopter], (child, life_years(ctx.rules, child, ctx.rules.civilization.adoption_max_child_age))
        ),
    )
    return written.text


async def _orphan(ctx: TickContext, child: EntityRow) -> bool:
    for parent_id in [*await parents_of(ctx.session, child.id), *await fosterers_of(ctx.session, child.id)]:
        parent = await ctx.session.get(EntityRow, parent_id)
        if parent is not None and parent.entity_type is EntityType.MORTAL and parent.status is EntityStatus.CANON:
            return False
    return True


async def _adopter_for(ctx: TickContext, child: EntityRow, mortals: list[EntityRow], atlas: RegionAtlas) -> EntityRow | None:
    civ = ctx.rules.civilization
    bonds = BondRepository(ctx.session)
    for adopter in mortals:
        if (
            adopter.id == child.id
            or adopter.world_id != child.world_id
            or stat_or(adopter, AGE_KEY, 0) - stat_or(child, AGE_KEY, 0) < life_years(ctx.rules, adopter, civ.adoption_min_age_gap)
        ):
            continue
        near = adopter.location_id == child.location_id and adopter.location_id is not None
        if not near and atlas.distance(adopter.id, child.id) > civ.adoption_distance:
            continue
        if (
            await bonds.exists_between(adopter.id, child.id, BondKind.PARENT_OF)
            or await bonds.exists_between(adopter.id, child.id, BondKind.FOSTERED_BY)
            or await bonds.exists_between(adopter.id, child.id, BondKind.ENEMY)
        ):
            continue
        return adopter
    return None


async def spontaneous_adoption(ctx: TickContext) -> int:
    civ = ctx.rules.civilization
    captives = set(await ctx.session.scalars(select(CaptiveRow.captive_entity_id).where(CaptiveRow.status == CaptiveStatus.HELD)))
    mortals = [item for item in await canon(ctx.session, [EntityType.MORTAL]) if stat(item, AGE_KEY) is not None and item.id not in captives]
    children = sorted(
        (item for item in mortals if stat_or(item, AGE_KEY, 0) <= life_years(ctx.rules, item, civ.adoption_max_child_age)),
        key=lambda item: (stat_or(item, AGE_KEY, 0), item.id),
    )
    atlas = await RegionAtlas.load(ctx.session)
    adopted = 0
    for child in ctx.rng("adoption.order").shuffled(children):
        if held(child.id) or not ctx.rng(f"adoption.{child.id}").chance(civ.adoption_chance) or not await _orphan(ctx, child):
            continue
        adopter = await _adopter_for(ctx, child, mortals, atlas)
        if adopter is None or held(adopter.id) or not await in_time_to_adopt(ctx, adopter, child):
            continue
        await adopt(ctx, adopter, child)
        adopted += 1
    return adopted


@dataclass(frozen=True)
class TreatyOffer:
    first: EntityRow
    second: EntityRow
    kind: BondKind
    relation: int
    method: str


async def sign_treaty(ctx: TickContext, offer: TreatyOffer) -> str:
    clauses = [Clause(ClauseKind.TRADE_RIGHTS, offer.first.id, offer.second.id), Clause(ClauseKind.NON_AGGRESSION, offer.first.id, offer.second.id)]
    if offer.kind is BondKind.ALLY:
        clauses.extend([Clause(ClauseKind.CALL_TO_ARMS, offer.first.id, offer.second.id), Clause(ClauseKind.CALL_TO_ARMS, offer.second.id, offer.first.id)])
    await sign(
        ctx,
        TreatyKind.INTERWORLD,
        [(offer.first.id, PartyRole.SIGNATORY), (offer.second.id, PartyRole.SIGNATORY)],
        clauses=clauses,
        until=ctx.epoch + ctx.rules.treaties.alliance_epochs,
    )
    if offer.kind is BondKind.ALLY:
        await sign(
            ctx,
            TreatyKind.ALLIANCE_DEFENSIVE,
            [(offer.first.id, PartyRole.SIGNATORY), (offer.second.id, PartyRole.SIGNATORY)],
            clauses=clauses[2:],
            until=ctx.epoch + ctx.rules.treaties.alliance_epochs,
            witnessed=False,
        )
    await change_relation(ctx, offer.first.id, offer.second.id, ctx.rules.civilization.treaty_relation, MemoryKind.ALLIED_WITH, note="interworld treaty")
    written = await record_incident(
        ctx,
        "civilization.treaty",
        roles={IncidentRole.ACTOR: offer.first.id, IncidentRole.CO_ACTOR: offer.second.id},
        facts={"bond": offer.kind, "route": offer.method, "relation": offer.relation},
    )
    return written.text


async def _offer_for(ctx: TickContext, first: EntityRow, second: EntityRow, method: str) -> TreatyOffer | None:
    civ = ctx.rules.civilization
    bonds = BondRepository(ctx.session)
    if await bonds.exists_between(first.id, second.id, BondKind.ENEMY) or await bonds.exists_between(first.id, second.id, BondKind.ALLY):
        return None
    value = await relation(ctx.session, ctx.rules, first.id, second.id)
    trading = await bonds.exists_between(first.id, second.id, BondKind.TRADES_WITH)
    if not trading and value >= civ.treaty_trade_min_relation:
        return TreatyOffer(first, second, BondKind.TRADES_WITH, value, method)
    if trading and value >= civ.treaty_alliance_min_relation:
        return TreatyOffer(first, second, BondKind.ALLY, value, method)
    return None


async def _top_communities(ctx: TickContext, world_id: int) -> list[EntityRow]:
    communities = [item for item in await canon(ctx.session, COMMUNITY_TYPES, world_id) if may(ctx.rules, item, TierCapability.INTERWORLD_TREATY)]
    return sorted(communities, key=lambda item: (-headcount(item), item.id))[: ctx.rules.civilization.treaty_candidates]


async def spontaneous_treaty(ctx: TickContext) -> int:
    book = await RouteBook.load(ctx.session, ctx.rules, ctx.epoch)
    offers: dict[frozenset[int], TreatyOffer] = {}
    for route in book.open_known():
        if route.world_a_id == route.world_b_id:
            continue
        for first in await _top_communities(ctx, route.world_a_id):
            for second in await _top_communities(ctx, route.world_b_id):
                pair = frozenset((first.id, second.id))
                if pair in offers or held(first.id, second.id):
                    continue
                offer = await _offer_for(ctx, first, second, method_label(route.method))
                if offer is not None:
                    offers[pair] = offer
    signed = 0
    for offer in ctx.rng("treaty.order").shuffled([offers[pair] for pair in sorted(offers, key=sorted)]):
        if not ctx.rng(f"treaty.{offer.first.id}.{offer.second.id}").chance(ctx.rules.civilization.treaty_chance):
            continue
        await sign_treaty(ctx, offer)
        signed += 1
    return signed


@reads(
    "faction.wealth",
    "item.damage",
    "item.might",
    "item.protection",
    "language.complexity",
    "mortal.age",
    "mortal.lifespan",
    "people.population",
    "people.prosperity",
    "people.wealth",
    "region.danger",
    "resource.value",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "table.afflictions",
    "table.bonds",
    "table.captives",
    "table.civilization_tier_locks",
    "table.community_relations",
    "table.community_stocks",
    "table.cosmos",
    "table.creator",
    "table.creator_taboos",
    "table.culture_ethics",
    "table.culture_values",
    "table.currencies",
    "table.deed_claims",
    "table.deeds",
    "table.deep_passages",
    "table.dimensional_events",
    "table.dimensions",
    "table.divine_wounds",
    "table.entities",
    "table.entity_flags",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.geasa",
    "table.held_identities",
    "table.holder_levels",
    "table.incident_participants",
    "table.incidents",
    "table.interpretations",
    "table.item_profiles",
    "table.kinship_systems",
    "table.language_grammar",
    "table.language_intelligibility",
    "table.language_profiles",
    "table.language_registers",
    "table.lexemes",
    "table.memories",
    "table.mind_profiles",
    "table.minds",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.node_births",
    "table.node_materials",
    "table.nodes",
    "table.offices",
    "table.people_biology",
    "table.personality_values",
    "table.polity_members",
    "table.professions_of_value",
    "table.region_environment",
    "table.relation_components",
    "table.relationships",
    "table.reputations",
    "table.resource_profiles",
    "table.routes",
    "table.ruler_currencies",
    "table.skills",
    "table.sons",
    "table.speaker_cohorts",
    "table.stars",
    "table.state_changes",
    "table.tradition_profiles",
    "table.traits",
    "table.treaty_profiles",
    "table.tributes",
    "table.vessel_profiles",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.world_materials",
    "table.worlds",
    "vessel.speed",
)
@writes(
    "faction.wealth",
    "people.wealth",
    "settlement.prosperity",
    "settlement.wealth",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_relations",
    "table.deed_claims",
    "table.deeds",
    "table.entities",
    "table.entity_flags",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incident_terms",
    "table.incidents",
    "table.language_grammar",
    "table.language_intelligibility",
    "table.memories",
    "table.name_registry",
    "table.node_births",
    "table.node_materials",
    "table.professions_of_value",
    "table.reputations",
    "table.thread_links",
    "table.threads",
    "table.treaty_clauses",
    "table.treaty_parties",
    "table.treaty_profiles",
)
async def civilization_phase(ctx: TickContext) -> None:
    await update_tiers(ctx)
    await colony_independence(ctx)
    await federations(ctx)
    await previous_creations(ctx)
    ctx.count("spontaneous_loans", await spontaneous_loans(ctx))
    ctx.count("spontaneous_barters", await spontaneous_barter(ctx))
    ctx.count("spontaneous_adoptions", await spontaneous_adoption(ctx))
    ctx.count("spontaneous_treaties", await spontaneous_treaty(ctx))
    await ctx.session.flush()


async def _living(session: AsyncSession, entity_id: int) -> EntityRow:
    entity = await session.get(EntityRow, entity_id)
    if entity is None or entity.status is not EntityStatus.CANON:
        raise NotFoundError("No such living record.")
    return entity


async def set_tier(session: AsyncSession, rules: Rules, entity_id: int, tier: int, *, lock: bool) -> EntityRow:
    if tier not in [item.value for item in T]:
        raise ValidationFailedError("No such civilization tier.")
    ctx = await manual_context(session, "tier", rules, key=str(entity_id))
    entity = await _living(session, entity_id)
    if entity.entity_type not in TIER_TYPES:
        raise ValidationFailedError("Only peoples, settlements and factions have a civilization tier.")
    existing = await session.get(CivilizationTierLockRow, entity_id)
    if lock and existing is None:
        session.add(CivilizationTierLockRow(entity_id=entity_id, tier=tier, since_epoch=ctx.epoch))
    elif lock and existing is not None:
        existing.tier = tier
    elif existing is not None:
        await session.delete(existing)
    entity.civ_tier_epoch = None
    await apply_tier(ctx, entity, tier)
    await session.flush()
    return entity


async def grant_independence(session: AsyncSession, rules: Rules, colony_id: int, *, war: bool = False) -> str:
    ctx = await manual_context(session, "independence", rules, key=str(colony_id))
    colony = await _living(session, colony_id)
    bond = next(iter(await active_bonds(session, [BondKind.RULES], targets=[colony.id])), None)
    if bond is None:
        raise ValidationFailedError(f"{colony.name} is ruled by no one.")
    return await declare_independence(ctx, colony, await _living(session, bond.source_node_id), bond, war=war)


async def reclaim_colony(session: AsyncSession, rules: Rules, mother_id: int, colony_id: int) -> None:
    ctx = await manual_context(session, "reclaim", rules, key=f"{mother_id}:{colony_id}")
    mother, colony = await _living(session, mother_id), await _living(session, colony_id)
    await BondRepository(session).connect(BondDraft(mother.id, colony.id, BondKind.RULES, ctx.epoch, "colony beyond the worlds"))
    repository = EntityRepository(session)
    await repository.remove_flag(colony.id, EntityFlag.INDEPENDENT)
    await repository.add_flag(colony.id, EntityFlag.COLONY, ctx.epoch)


async def order_previous_creation(session: AsyncSession, rules: Rules, world_id: int) -> EntityRow:
    ctx = await manual_context(session, "previous_creation", rules, key=str(world_id))
    world = await session.get(WorldRow, world_id)
    if world is None:
        raise NotFoundError("No such world.")
    ruin = await reveal_previous_creation(ctx, world)
    if ruin is None:
        raise ValidationFailedError("A world without regions hides no ruins.")
    return ruin


async def impose_loan(session: AsyncSession, rules: Rules, lender_id: int, borrower_id: int, amount: int) -> str:
    ctx = await manual_context(session, "loan", rules, key=f"{lender_id}:{borrower_id}")
    return await lend(ctx, await _living(session, lender_id), await _living(session, borrower_id), amount)


async def _debt(session: AsyncSession, bond_id: int) -> BondRow:
    bond = await session.get(BondRow, bond_id)
    if bond is None or bond.kind is not BondKind.OWES or not bond.active:
        raise NotFoundError("No such open debt.")
    return bond


async def forgive_debt(session: AsyncSession, rules: Rules, bond_id: int) -> None:
    ctx = await manual_context(session, "forgive", rules, key=str(bond_id))
    bond = await _debt(session, bond_id)
    bond.debt_status = DebtStatus.FORGIVEN
    await BondRepository(session).deactivate(bond, ctx.epoch, "forgiven")


async def enforce_debt(session: AsyncSession, rules: Rules, bond_id: int) -> str:
    ctx = await manual_context(session, "enforce", rules, key=str(bond_id))
    bond = await _debt(session, bond_id)
    return await repay(ctx, bond, await _living(session, bond.source_node_id), await _living(session, bond.target_node_id))


async def order_barter(session: AsyncSession, rules: Rules, first_id: int, second_id: int) -> str:
    ctx = await manual_context(session, "barter", rules, key=f"{first_id}:{second_id}")
    first, second = await _living(session, first_id), await _living(session, second_id)
    mine, theirs = await owned_goods(ctx, first.id), await owned_goods(ctx, second.id)
    if not mine or not theirs:
        raise ValidationFailedError("Both sides need something to barter.")
    return await swap_goods(ctx, first, second, mine[0], min(theirs, key=lambda item: abs(good_value(item) - good_value(mine[0]))))


async def order_adoption(session: AsyncSession, rules: Rules, adopter_id: int, child_id: int) -> str:
    ctx = await manual_context(session, "adoption", rules, key=f"{adopter_id}:{child_id}")
    return await adopt(ctx, await _living(session, adopter_id), await _living(session, child_id))


async def order_treaty(session: AsyncSession, rules: Rules, first_id: int, second_id: int, *, alliance: bool) -> str:
    ctx = await manual_context(session, "treaty", rules, key=f"{first_id}:{second_id}")
    first, second = await _living(session, first_id), await _living(session, second_id)
    kind = BondKind.ALLY if alliance else BondKind.TRADES_WITH
    return await sign_treaty(ctx, TreatyOffer(first, second, kind, await relation(session, rules, first.id, second.id), "worlds' will"))


async def run_civilization_phase(session: AsyncSession, rules: Rules) -> None:
    await civilization_phase(await manual_context(session, "civilization", rules))


PHASES = (Phase("civilization", civilization_phase),)
