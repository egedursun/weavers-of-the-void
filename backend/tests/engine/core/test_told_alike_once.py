from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.incident_kinds.registry import INCIDENT_KINDS
from aerona.db.tables.interconnect import IncidentRow
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.models.moment import Moment
from aerona.engine.primitives.manual import manual_context
from aerona.engine.recording.record import record
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, mortal


async def test_a_happening_told_alike_twice_in_one_year_stands_once(session: AsyncSession, world: CoreWorld) -> None:
    assert not INCIDENT_KINDS["duel.honour"].repeatable
    ctx = await manual_context(session, "alike", Rules())
    caller, called = await mortal(session, "Parar", world, world.regions[0].id), await mortal(session, "Wapnar", world, world.regions[0].id)
    third = await mortal(session, "Sorelind", world, world.regions[0].id)
    year = (await manual_context(session, "alike.year", Rules())).epoch * ctx.rules.time.years_per_epoch - 1
    roles = {IncidentRole.ACTOR: caller.id, IncidentRole.TARGET: called.id}
    first = await record(ctx, "duel.honour", roles=roles, facts={"grievance": 4}, at_moment=Moment(year))
    second = await record(ctx, "duel.honour", roles=roles, facts={"grievance": 4}, at_moment=Moment(year))
    other = await record(
        ctx, "duel.honour", roles={IncidentRole.ACTOR: caller.id, IncidentRole.TARGET: third.id}, facts={"grievance": 4}, at_moment=Moment(year)
    )
    await session.flush()
    assert first.incident_id == second.incident_id and other.incident_id != first.incident_id
    assert await session.scalar(select(func.count()).select_from(IncidentRow).where(IncidentRow.kind == "duel.honour")) == 2
