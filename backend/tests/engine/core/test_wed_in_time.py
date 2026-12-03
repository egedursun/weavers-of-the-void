from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.node import NodeBirthRow
from aerona.domain.models.calendar import epoch_start_year
from aerona.domain.models.moment import Moment
from aerona.engine.mortal.course import grown_in_time
from aerona.engine.primitives.manual import manual_context
from aerona.engine.recording.births import date_born
from tests.engine.core.factories import CoreWorld, mortal


async def born_in(session: AsyncSession, node: int, year: int) -> None:
    found = await session.scalar(select(NodeBirthRow).where(NodeBirthRow.node_id == node))
    if found is None:
        date_born(session, node, Moment(year))
    else:
        found.year, found.season, found.day, found.hour = year, None, None, None
    await session.flush()


async def test_one_who_is_not_grown_before_the_age_ends_is_not_wed_in_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "kin")
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    elder = await mortal(session, "Brannoc", world, world.regions[0].id, age=40)
    young = await mortal(session, "Ilsa", world, world.regions[0].id, age=20)
    await born_in(session, elder.id, start - 40)
    await born_in(session, young.id, start - 20)
    assert await grown_in_time(ctx, [elder, young])
    await born_in(session, young.id, start + ctx.rules.time.years_per_epoch - 2)
    assert not await grown_in_time(ctx, [elder, young])
