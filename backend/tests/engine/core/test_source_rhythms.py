from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.environment import WorldSeasonRow
from aerona.db.tables.powers import SourceTideRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.powers import SourceRenewal
from aerona.domain.models.entity_stats import RegionStats
from aerona.engine.powers.ways import keep_tides, renewal_of_land
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity


async def test_the_sources_of_a_world_of_strong_seasons_wax_with_them_and_keep_a_tide(session: AsyncSession, world: CoreWorld) -> None:
    for position, growth in enumerate((10, 70)):
        session.add(
            WorldSeasonRow(
                world_id=world.world.id, position=position, name=f"Season {position}", temperature_shift=0, rain_shift=0, growth=growth, travel=50, campaign=50
            )
        )
    await session.flush()
    ctx = await manual_context(session, "sources")
    lands = [await entity(session, f"Land {index}", EntityType.REGION, RegionStats(), world_id=world.world.id) for index in range(12)]
    renewals = {await renewal_of_land(ctx, land) for land in lands}
    assert renewals <= {SourceRenewal.RETURN_TO_PLACE, SourceRenewal.SEASON} and SourceRenewal.SEASON in renewals


async def test_a_world_without_seasons_or_moons_keeps_its_sources_to_their_place(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "sources")
    land = await entity(session, "Even Land", EntityType.REGION, RegionStats(), world_id=world.world.id)
    assert await renewal_of_land(ctx, land) is SourceRenewal.RETURN_TO_PLACE
    assert await keep_tides(ctx) == 0
    assert (await session.scalar(select(SourceTideRow.id).limit(1))) is None
