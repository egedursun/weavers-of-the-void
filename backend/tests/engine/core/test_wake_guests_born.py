from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.gatherings import GatheringRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.gathering import GatheringKind, GatheringStatus
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.enums.node import ActorKind
from aerona.domain.models.calendar import epoch_start_year
from aerona.engine.gatherings.hold import Holding, chronicle
from aerona.engine.gatherings.occasions import deaths
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, mortal, settlement


async def test_one_who_first_appears_after_a_wake_is_not_among_its_guests_and_does_not_move_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "gatherings")
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    town = await settlement(session, "Greyhollow", world, world.regions[0])
    host = await mortal(session, "Wake Host", world, town.id)
    honoured = await mortal(session, "The Mourned", world, town.id, death_year=start + 3)
    honoured.status, honoured.end_epoch = EntityStatus.DEAD, ctx.epoch
    late = await mortal(session, "Late Comer", world, town.id)
    late.birth_epoch = ctx.epoch
    session.add(
        StateChangeRow(
            epoch=ctx.epoch,
            year=start + 40,
            table_name="entities",
            row_key=f'{{"id": {late.id}}}',
            node_id=late.id,
            operation=LedgerOperation.INSERT,
            actor_kind=ActorKind.ENGINE,
        )
    )
    row = GatheringRow(
        host_node_id=host.id, kind=GatheringKind.WAKE, status=GatheringStatus.PLANNED, honoured_node_id=honoured.id, epoch=ctx.epoch, year=start + 4, locked=[]
    )
    session.add(row)
    await session.flush()
    holding = Holding(row, host, attendees=[host.id, late.id])
    await chronicle(ctx, holding)
    told = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "gathering.wake"))
    assert late.id not in holding.attendees
    assert told is not None and told.year is not None and told.year <= start + 3 + 1


async def test_a_wake_in_the_next_epoch_honours_only_one_who_died_just_before_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "gatherings")
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    town = await settlement(session, "Ashbourne", world, world.regions[0])
    lately = await mortal(session, "Lately Gone", world, town.id, death_year=start - 1)
    long_ago = await mortal(session, "Long Gone", world, town.id, death_year=start - 30)
    for dead in (lately, long_ago):
        dead.status, dead.end_epoch = EntityStatus.DEAD, ctx.epoch - 1
        session.add(MortalProfileRow(entity_id=dead.id, renown=10, locked=[]))
    await session.flush()
    honoured = {occasion.honoured_id for occasion in await deaths(ctx)}
    assert lately.id in honoured and long_ago.id not in honoured
