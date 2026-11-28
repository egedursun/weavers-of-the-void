from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.relations import CIRCLES
from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.lore import ChronicleRow
from aerona.domain.enums.meta import LedgerOperation
from aerona.engine.primitives.manual import manual_context
from aerona.engine.relations.circles import found_circle
from tests.engine.core.factories import CoreWorld, mortal, settlement


async def test_a_circle_is_told_founded_once_by_the_name_it_was_given(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Lantern Steps", world, world.regions[0])
    members = [await mortal(session, f"Member {index}", world, town.id) for index in range(3)]
    ctx = await manual_context(session, "circle_line")
    spec = next(iter(CIRCLES.values()))
    axis = next(iter(spec.axes), None)
    taste = next(iter(spec.tastes), None)
    row = await found_circle(ctx, town, (taste, "probe", axis) if axis is None else (None, None, axis), [member.id for member in members])
    assert row is not None
    lines = list(await session.scalars(select(ChronicleRow.text).join(IncidentRow, IncidentRow.chronicle_id == ChronicleRow.id)))
    founded = [line for line in lines if "gathered" in line or "founded" in line]
    assert len(founded) == 1 and founded[0].startswith(f"The {spec.label} of {town.name}"), founded
    made = await session.scalar(
        select(StateChangeRow.after_text).where(
            StateChangeRow.table_name == "nodes", StateChangeRow.operation == LedgerOperation.INSERT, StateChangeRow.node_id == row.faction_entity_id
        )
    )
    assert made is not None and f"The {spec.label} of {town.name}" in made
