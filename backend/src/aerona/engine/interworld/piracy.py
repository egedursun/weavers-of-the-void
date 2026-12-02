from sqlalchemy import select

from aerona.constants.units import PERCENT
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.routes import RouteRow
from aerona.db.write_guard import held
from aerona.domain.enums.mind import MemoryKind
from aerona.domain.enums.polity import LawKind
from aerona.domain.enums.war import WarCause
from aerona.engine.context import TickContext
from aerona.engine.cosmos.commerce import market_of
from aerona.engine.interworld.book import InterworldTally
from aerona.engine.polity.laws import law_param
from aerona.engine.sacred.places import realm_of_town
from aerona.engine.services.community_relations import change_relation
from aerona.engine.services.war import current_war, declare_war

OPEN_CLAIMS = "open"


async def end_party(ctx: TickContext, world_id: int, markets: dict[int, EntityRow | None]) -> tuple[EntityRow, EntityRow] | None:
    market = await market_of(ctx, world_id, markets)
    if market is None:
        return None
    realm_id = await realm_of_town(ctx.session, market.id)
    realm = await ctx.session.get(EntityRow, realm_id) if realm_id is not None else None
    return (realm or market), market


async def harbours_pirates(ctx: TickContext, market: EntityRow) -> bool:
    return str(await law_param(ctx.session, market.id, LawKind.SPACE_LAW, "claims")) == OPEN_CLAIMS


async def route_name(ctx: TickContext, route: RouteRow) -> str:
    first, second = await ctx.session.get(WorldRow, route.world_a_id), await ctx.session.get(WorldRow, route.world_b_id)
    return f"the route between {first.name if first is not None else 'a world'} and {second.name if second is not None else 'a world'}"


async def piracy_grievances(ctx: TickContext, tally: InterworldTally) -> None:
    table = ctx.rules.interworld
    markets: dict[int, EntityRow | None] = {}
    pirated = select(RouteRow).where(RouteRow.active.is_(True), RouteRow.piracy > 0, RouteRow.world_a_id != RouteRow.world_b_id)
    for route in list(await ctx.session.scalars(pirated.order_by(RouteRow.id))):
        if held(route.world_a_id, route.world_b_id):
            continue
        first, second = await end_party(ctx, route.world_a_id, markets), await end_party(ctx, route.world_b_id, markets)
        if first is None or second is None or first[0].id == second[0].id or held(first[0].id, second[0].id):
            continue
        named = await route_name(ctx, route)
        regard = await change_relation(
            ctx, first[0].id, second[0].id, -route.piracy * table.piracy_grudge_pct / PERCENT, MemoryKind.CHEATED_US, note=f"piracy on {named}"
        )
        tally.piracy_grudges += 1
        if regard > table.piracy_war_at or await current_war(ctx.session, first[0].id, second[0].id) is not None:
            continue
        harbour, aggrieved = (first, second) if await harbours_pirates(ctx, first[1]) and not await harbours_pirates(ctx, second[1]) else (second, first)
        if await declare_war(ctx, aggrieved[0].id, harbour[0].id, f"the piracy on {named}", cause=WarCause.TRADE_ROUTE, world_cap=False):
            tally.piracy_wars += 1
