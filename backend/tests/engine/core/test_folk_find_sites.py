from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.dominion import MagicSiteRow
from aerona.domain.enums.culture import MagicSchool
from aerona.domain.enums.dominion import MagicSiteKind
from aerona.engine.dominion.sites import SiteTally, search_sites
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, settlement, tuned_rules


async def test_the_folk_of_a_land_come_to_know_and_keep_a_place_of_power_no_searcher_found(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Wellmouth", world, world.regions[0])
    site = MagicSiteRow(place_entity_id=world.regions[0].id, kind=MagicSiteKind.SOURCE, school=MagicSchool.ELEMENTAL_FIRE, strength=60, locked=[])
    session.add(site)
    await session.flush()
    ctx = await manual_context(session, "sites", rules=tuned_rules(magic_sites={"folk_find_pct": 100}))
    tally = SiteTally()
    await search_sites(ctx, await RegionAtlas.load(session), tally)
    assert tally.found == 1 and site.found_epoch == ctx.epoch and site.holder_node_id == town.id and site.found_by_node_id == town.id
