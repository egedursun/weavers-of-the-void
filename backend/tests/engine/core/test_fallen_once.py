from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.ecology import BeastProfileRow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.models.entity_stats import BeastStats
from aerona.engine.context import TickContext
from aerona.engine.ecology.beasts import fallen
from aerona.engine.interconnect.ended import ended_kept
from tests.engine.core.factories import CoreWorld, entity


async def test_a_beast_slain_after_its_step_falls_once_in_the_next_epoch_and_never_again(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    lair = world.regions[0]
    beast = await entity(session, "Late Wyrm", EntityType.BEAST, BeastStats(hp=0), world_id=world.world.id, location_id=lair.id)
    beast.status, beast.end_epoch = EntityStatus.DEAD, ctx.epoch - 1
    row = BeastProfileRow(beast_entity_id=beast.id, endurance=50, lair_place_id=lair.id, locked=[])
    session.add(row)
    await session.flush()
    with ended_kept(ctx, "beast_cycles", frozenset({beast.id})):
        first = await fallen(ctx)
        await session.flush()
        again = await fallen(ctx)
    await session.refresh(row)
    assert len(first) == 1 and again == [] and row.lair_place_id is None
