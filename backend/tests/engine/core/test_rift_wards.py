from sqlalchemy.ext.asyncio import AsyncSession

from aerona.domain.enums.entity import EngineKind, EntityType
from aerona.domain.models.entity_stats import StructureStats
from aerona.engine.cosmos.rifts import wards_near
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, settlement


async def test_the_walls_and_temples_of_a_land_s_towns_ward_a_rift_in_that_land(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "rifts")
    region = world.regions[0]
    town = await settlement(session, "Wardholm", world, region)
    wall = await entity(session, "Wardholm Walls", EntityType.STRUCTURE, StructureStats(), world_id=world.world.id, location_id=town.id)
    wall.engine_kind = EngineKind.WALL
    await session.flush()
    assert await wards_near(ctx, region.id) == 1
    assert await wards_near(ctx, world.regions[1].id) == 0
