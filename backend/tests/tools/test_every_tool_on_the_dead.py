from typing import Any

import pytest
from sqlalchemy import select

from aerona.db.repositories.entities import EntityRepository
from aerona.db.session import Database
from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.tools.framework.spec import TOUCHES_THE_ENDED
from tests.tools.every_mortal_tool import MORTAL_CASES
from tests.tools.every_son_tool import SON_CASES
from tests.tools.every_tool import Case, complete
from tests.tools.factories import Realm, mortal_toolkit, son_toolkit
from tests.tools.test_every_tool import MORTAL_SPECS, PORTS, SON_SPECS, staged


def ids_in(value: Any, *, named: bool = False) -> set[int]:
    if isinstance(value, bool):
        return set()
    if isinstance(value, int):
        return {value} if named else set()
    if isinstance(value, dict):
        return {found for key, item in value.items() for found in ids_in(item, named=named or str(key).endswith(("_id", "_ids")))}
    if isinstance(value, list | tuple):
        return {found for item in value for found in ids_in(item, named=named)}
    return set()


async def kill_the_named(database: Database, arguments: dict[str, Any], actor: int) -> list[int]:
    async with database.write() as session:
        named = ids_in(arguments) - {actor}
        mortals = list(
            await session.scalars(
                select(EntityRow).where(EntityRow.id.in_(sorted(named)), EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON)
            )
        )
        for mortal in mortals:
            await EntityRepository(session).set_status(mortal, EntityStatus.DEAD, 1)
        return [mortal.id for mortal in mortals]


async def aimed_at_the_dead(database: Database, name: str, case: Case, realm: Realm, ids: dict[str, int], *, son: bool) -> tuple[bool, str] | None:
    actor = case.actor(realm, ids) if case.actor is not None else (realm.son_id if son else realm.mortal_id)
    arguments = case.arguments(realm, ids)
    killed = await kill_the_named(database, arguments, actor)
    if not killed:
        return None
    toolkit = await (son_toolkit if son else mortal_toolkit)(database, actor, action_points=case.action_points, ports=PORTS)
    specs = SON_SPECS if son else MORTAL_SPECS
    outcome = await toolkit.runtime.call(name, complete(specs[name].input_model, arguments))
    return outcome.is_error, outcome.text


@pytest.mark.ended_write_expected
@pytest.mark.parametrize("name", sorted(SON_CASES))
async def test_a_son_tool_aimed_at_the_dead_is_refused_or_concerns_the_dead(database: Database, name: str) -> None:
    case = SON_CASES[name]
    realm, ids = await staged(database, case)
    found = await aimed_at_the_dead(database, name, case, realm, ids, son=True)
    if found is None or TOUCHES_THE_ENDED & SON_SPECS[name].tags:
        return
    refused, text = found
    assert refused, f"{name} acted on the dead: {text}"


@pytest.mark.ended_write_expected
@pytest.mark.parametrize("name", sorted(MORTAL_CASES))
async def test_a_mortal_tool_aimed_at_the_dead_is_refused_or_concerns_the_dead(database: Database, name: str) -> None:
    case = MORTAL_CASES[name]
    realm, ids = await staged(database, case)
    found = await aimed_at_the_dead(database, name, case, realm, ids, son=False)
    if found is None or TOUCHES_THE_ENDED & MORTAL_SPECS[name].tags:
        return
    refused, text = found
    assert refused, f"{name} acted on the dead: {text}"
