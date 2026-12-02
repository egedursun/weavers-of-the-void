from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.changes import StateChangeRow
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.enums.node import ActorKind
from aerona.domain.models.calendar import epoch_end_year
from aerona.engine.phases.mortals import years_lived
from aerona.engine.primitives.manual import manual_context
from aerona.engine.recording.births import appeared
from tests.engine.core.factories import CoreWorld, mortal, settlement


async def test_a_mortal_made_without_a_date_is_seen_from_its_first_dated_change_and_ages_only_from_then(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "aging")
    town = await settlement(session, "Wedmoor", world, world.regions[0])
    spouse = await mortal(session, "Ilsa", world, town.id, age=38)
    spouse.birth_epoch = ctx.epoch
    years = ctx.rules.time.years_per_epoch
    late = ctx.epoch * years - 15
    for year, operation in ((None, LedgerOperation.INSERT), (late, LedgerOperation.UPDATE)):
        session.add(
            StateChangeRow(
                epoch=ctx.epoch,
                year=year,
                table_name="entities",
                row_key=f'{{"id": {spouse.id}}}',
                node_id=spouse.id,
                operation=operation,
                actor_kind=ActorKind.ENGINE,
            )
        )
    await session.flush()
    seen = await appeared(session, spouse.id)
    assert seen is not None and seen.year == late
    assert years_lived(ctx, spouse, None, seen.year) == epoch_end_year(ctx.epoch, years) - late < years
