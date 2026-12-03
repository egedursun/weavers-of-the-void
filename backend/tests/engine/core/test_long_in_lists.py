from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.long_in_lists import JSON_LIST, shortened
from aerona.db.tables.entities import EntityRow
from tests.engine.core.factories import CoreWorld

PAST_THE_LIMIT = 40000


async def test_a_read_by_more_ids_than_sqlite_takes_at_once_still_answers(session: AsyncSession, world: CoreWorld) -> None:
    wanted = [world.world.id, *range(10**7, 10**7 + PAST_THE_LIMIT)]
    found = list(await session.scalars(select(EntityRow.id).where(EntityRow.id.in_(wanted))))
    assert isinstance(found, list)


def test_a_long_list_becomes_one_json_value_and_the_rest_keep_their_places() -> None:
    marks = ", ".join(["?"] * 600)
    statement, parameters = shortened(f"SELECT a FROM t WHERE b = ? AND c IN ({marks}) AND d = ?", ["b", *range(600), "d"])
    assert JSON_LIST in statement and parameters[0] == "b" and parameters[-1] == "d" and len(parameters) == 3
