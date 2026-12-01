from sqlalchemy import func, select

from aerona.catalog.life.made import CHARTER_REACH, HOLDING_WEIGHT
from aerona.constants.units import PERCENT
from aerona.db.faction_kinds import of_kinds
from aerona.db.tables.economy import TradeRouteProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.estates import CompanyProfileRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.made import CompanyHoldingRow, CompanyPresenceRow, EnclaveRow
from aerona.db.tables.polity import PolityProfileRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.made import CompanyCharter, CompanyHoldingKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.polity import GovernmentKind
from aerona.engine.context import TickContext
from aerona.engine.factions.companies import realm_of
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.primitives.numbers import clamp_percent
from aerona.engine.recording.record import record


async def holding_places(ctx: TickContext, company_id: int) -> list[tuple[int, int]]:
    places: list[tuple[int, int]] = []
    for holding in await ctx.session.scalars(select(CompanyHoldingRow).where(CompanyHoldingRow.company_entity_id == company_id).order_by(CompanyHoldingRow.id)):
        thing = await ctx.session.get(EntityRow, holding.holding_node_id)
        if thing is None:
            continue
        if holding.kind is CompanyHoldingKind.LAND and thing.entity_type is EntityType.REGION:
            places += [(town, HOLDING_WEIGHT[holding.kind]) for town in await towns_on(ctx, thing.id)]
            continue
        if holding.kind is CompanyHoldingKind.ROUTE:
            places += [(town, HOLDING_WEIGHT[holding.kind]) for town in await route_towns(ctx, thing.id)]
            continue
        town = thing if thing.entity_type is EntityType.SETTLEMENT else await ctx.session.get(EntityRow, thing.location_id) if thing.location_id else None
        if town is not None and town.entity_type is EntityType.SETTLEMENT:
            places.append((town.id, HOLDING_WEIGHT[holding.kind]))
    return places


async def route_towns(ctx: TickContext, route_id: int) -> list[int]:
    route = await ctx.session.get(TradeRouteProfileRow, route_id)
    return [town for town in (route.first_market_id, route.second_market_id) if town is not None] if route is not None else []


async def charter_holdings(ctx: TickContext, company: EntityRow, row: CompanyProfileRow) -> int:
    if row.headquarters_entity_id is None and "headquarters_entity_id" not in (row.locked or []) and company.location_id is not None:
        home = await ctx.session.get(EntityRow, company.location_id)
        if home is not None and home.entity_type is EntityType.SETTLEMENT and home.status is EntityStatus.CANON:
            row.headquarters_entity_id = home.id
    seat = await ctx.session.get(EntityRow, row.headquarters_entity_id) if row.headquarters_entity_id is not None else None
    wanted: list[tuple[int | None, CompanyHoldingKind]] = [
        (seat.id if seat is not None and seat.entity_type is EntityType.SETTLEMENT else None, CompanyHoldingKind.STRUCTURE),
        (row.route_entity_id, CompanyHoldingKind.ROUTE),
        (row.region_entity_id, CompanyHoldingKind.LAND),
    ]
    if seat is not None and row.value >= ctx.rules.company_power.land_value:
        wanted.append((seat.location_id, CompanyHoldingKind.LAND))
    known = {
        (holding.holding_node_id, holding.kind)
        for holding in await ctx.session.scalars(select(CompanyHoldingRow).where(CompanyHoldingRow.company_entity_id == company.id))
    }
    taken = 0
    for node_id, kind in wanted:
        if node_id is None or (node_id, kind) in known or held(node_id):
            continue
        thing = await ctx.session.get(EntityRow, node_id)
        if thing is None or thing.status is not EntityStatus.CANON:
            continue
        ctx.session.add(CompanyHoldingRow(company_entity_id=company.id, holding_node_id=node_id, kind=kind, locked=[]))
        known.add((node_id, kind))
        taken += 1
        await record(ctx, "company.holding_taken", roles={IncidentRole.OWNER: company.id, IncidentRole.SUBJECT: node_id}, facts={"holding": kind})
    return taken


async def towns_on(ctx: TickContext, region_id: int) -> list[int]:
    return list(
        await ctx.session.scalars(
            select(EntityRow.id)
            .where(EntityRow.location_id == region_id, EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON)
            .order_by(EntityRow.id)
        )
    )


async def guild_weight(ctx: TickContext, row: CompanyProfileRow, town: int, weight: int) -> int:
    if row.charter is not CompanyCharter.GUILD:
        return weight
    homed = await ctx.session.scalar(
        select(FactionProfileRow.faction_entity_id)
        .join(EntityRow, EntityRow.id == FactionProfileRow.faction_entity_id)
        .where(of_kinds([FactionKind.CRAFT_GUILD]), FactionProfileRow.home_entity_id == town)
        .limit(1)
    )
    return weight * (PERCENT + ctx.rules.company_power.guild_privilege_pct) // PERCENT if homed is not None else weight


async def presence_in(ctx: TickContext, company_id: int, polity_id: int) -> CompanyPresenceRow:
    row = await ctx.session.get(CompanyPresenceRow, (company_id, polity_id))
    if row is None:
        row = CompanyPresenceRow(company_entity_id=company_id, polity_entity_id=polity_id, licensed=True, influence=0, locked=[])
        ctx.session.add(row)
    return row


async def take_enclave(ctx: TickContext, company: EntityRow, town_id: int) -> bool:
    if held(town_id) or await ctx.session.get(EnclaveRow, town_id) is not None:
        return False
    ctx.session.add(EnclaveRow(settlement_entity_id=town_id, company_entity_id=company.id, since_epoch=ctx.epoch, locked=[]))
    await record(ctx, "company.enclave", roles={IncidentRole.OWNER: company.id, IncidentRole.PLACE: town_id}, place=town_id)
    return True


async def capture(ctx: TickContext, company: EntityRow, polity_id: int) -> None:
    profile = await ctx.session.get(PolityProfileRow, polity_id)
    if profile is None or held(polity_id) or "government" in profile.locked or profile.government is GovernmentKind.OLIGARCHY:
        return
    profile.government = GovernmentKind.OLIGARCHY
    await record(
        ctx, "company.capture", roles={IncidentRole.ACTOR: company.id, IncidentRole.SUBJECT: polity_id}, facts={"government": GovernmentKind.OLIGARCHY}
    )


async def secede(ctx: TickContext, company: EntityRow) -> int:
    freed = 0
    for enclave in await ctx.session.scalars(select(EnclaveRow).where(EnclaveRow.company_entity_id == company.id)):
        town = await ctx.session.get(SettlementProfileRow, enclave.settlement_entity_id)
        if town is None or held(enclave.settlement_entity_id) or town.free_city:
            continue
        town.free_city, town.charter_entity_id = True, company.id
        freed += 1
    if freed:
        await record(ctx, "company.sovereign", roles={IncidentRole.SUBJECT: company.id}, facts={"enclaves": freed})
    return freed


async def grow(ctx: TickContext, company: EntityRow, row: CompanyProfileRow) -> None:
    table = ctx.rules.company_power
    held_places = await holding_places(ctx, company.id)
    places = [town for town, _weight in held_places]
    captures, secedes = CHARTER_REACH[row.charter]
    realms: dict[int, int] = {}
    for town, weight in held_places:
        realm = await realm_of(ctx, town)
        if realm is not None:
            realms[realm] = realms.get(realm, 0) + await guild_weight(ctx, row, town, weight)
    for realm, weight in realms.items():
        presence = await presence_in(ctx, company.id, realm)
        if "influence" not in presence.locked:
            gain = weight * table.influence_per_holding // PERCENT if presence.licensed else 0
            presence.influence = clamp_percent(presence.influence + gain - table.influence_decay)
        if presence.influence >= table.enclave_influence:
            for town in places:
                if await realm_of(ctx, town) == realm:
                    await take_enclave(ctx, company, town)
        if captures and presence.influence >= table.capture_influence:
            await capture(ctx, company, realm)
    await ctx.session.flush()
    enclaves = int(await ctx.session.scalar(select(func.count()).where(EnclaveRow.company_entity_id == company.id)) or 0)
    if secedes and enclaves >= table.sovereignty_enclaves:
        await secede(ctx, company)


@reads(
    "table.company_holdings",
    "table.company_profiles",
    "table.enclaves",
    "table.entities",
    "table.polity_members",
    "table.polity_profiles",
    "table.trade_route_profiles",
)
@writes("table.company_holdings", "table.company_presences", "table.enclaves", "table.polity_profiles", "table.settlement_profiles")
async def keep_company_power(ctx: TickContext) -> None:
    for row in list(await ctx.session.scalars(select(CompanyProfileRow).order_by(CompanyProfileRow.faction_entity_id))):
        company = await ctx.session.get(EntityRow, row.faction_entity_id)
        if company is None or company.status is not EntityStatus.CANON or held(company.id):
            continue
        ctx.count("holdings_taken", await charter_holdings(ctx, company, row))
        await grow(ctx, company, row)
        ctx.count("companies_weighed")
