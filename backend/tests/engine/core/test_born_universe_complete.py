from collections import Counter
from collections.abc import Callable, Coroutine
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from aerona.db import fixups
from aerona.db.fixups import BORN_CURRENT, PAST_REWRITES, settle
from aerona.db.session import Database
from aerona.db.tables.cosmos import AppliedFixupRow
from aerona.db.tables.node import NodeRow
from aerona.engine.context import TickContext
from aerona.engine.interconnect.guards import run_guarded
from aerona.engine.phase import Phase
from aerona.engine.pipeline import all_phases, current_environment, simulate
from aerona.engine.startup import prepare_engine
from tests.engine.core.stirring import stir
from tests.engine.integration.factories import seed_rich_cosmos
from tests.unit.test_engine_makes_records import reached

SOURCE = Path(fixups.__file__).resolve().parents[1]
UNCOUNTED = frozenset(
    {
        "applied_fixups",
        "state_changes",
        "incidents",
        "incident_participants",
        "incident_facts",
        "incident_steps",
        "incident_terms",
        "chronicle",
        "chronicle_entities",
    }
)


def gated(phase: Phase) -> bool:
    try:
        return "fixup_due(" in reached([phase.run])
    except SyntaxError:
        return True


def gated_phases() -> list[Phase]:
    return [phase for phase in all_phases() if gated(phase)]


NODE_TABLES = frozenset({"nodes", "entities"})


def node_ids(row: object) -> list[int]:
    found: list[int] = []
    table = getattr(row, "__table__", None)
    for column in table.columns if table is not None else ():
        if any(key.column.table.name in NODE_TABLES for key in column.foreign_keys):
            value = getattr(row, column.key, None)
            if isinstance(value, int):
                found.append(value)
    return found


class Inserts:
    def __init__(self, mark: int) -> None:
        self.mark = mark
        self.tables: Counter[str] = Counter()

    def after_flush(self, session: Session, _context: object) -> None:
        for row in session.new:
            name = getattr(row, "__tablename__", None)
            if name is None or name in UNCOUNTED:
                continue
            nodes = node_ids(row)
            if all(node <= self.mark for node in nodes):
                self.tables[name] += 1


async def inserted(
    database: Database,
    phase: Phase,
    monkeypatch: pytest.MonkeyPatch,
    born: Callable[[AsyncSession], Coroutine[Any, Any, bool]],
    *,
    mark: int,
    settled: frozenset[str] = frozenset(),
) -> tuple[Counter[str], set[str]]:
    environment = replace(await current_environment(database))
    inserts = Inserts(mark)
    keys: set[str] = set()
    with monkeypatch.context() as patch:
        patch.setattr(fixups, "born_current", born)
        async with database.write() as session:
            nested = await session.begin_nested()
            known = set(await session.scalars(select(AppliedFixupRow.key)))
            session.add_all(AppliedFixupRow(key=key, result={}) for key in sorted(settled - known))
            await session.flush()
            before = set(await session.scalars(select(AppliedFixupRow.key)))
            event.listen(session.sync_session, "after_flush", inserts.after_flush)
            try:
                await run_guarded(phase, TickContext(environment, session, phase.name))
                await session.flush()
                keys = set(await session.scalars(select(AppliedFixupRow.key))) - before
            finally:
                event.remove(session.sync_session, "after_flush", inserts.after_flush)
            await nested.rollback()
            await session.rollback()
    return inserts.tables, keys


async def never_born(_session: AsyncSession) -> bool:
    return False


async def always_born(_session: AsyncSession) -> bool:
    return True


async def test_a_universe_born_current_misses_nothing_only_a_one_time_step_makes(database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    async with database.write() as session:
        await stir(session, await seed_rich_cosmos(session))
        await settle(session, BORN_CURRENT, {})
    await prepare_engine(database)
    await simulate(database, 1)
    async with database.read() as session:
        mark = int(await session.scalar(select(func.max(NodeRow.id))) or 0)
    await simulate(database, 1)
    missing: dict[str, str] = {}
    for phase in gated_phases():
        born, _ = await inserted(database, phase, monkeypatch, always_born, mark=mark)
        legacy, keys = await inserted(database, phase, monkeypatch, never_born, mark=mark)
        if not any(count > born[table] for table, count in legacy.items()):
            continue
        for key in sorted(keys - PAST_REWRITES):
            alone, _ = await inserted(database, phase, monkeypatch, never_born, mark=mark, settled=frozenset(keys - {key}))
            extra = {table: count - born[table] for table, count in alone.items() if count > born[table]}
            if extra:
                missing[key] = f"{phase.name} -> {extra}"
    assert missing == {}, "A one-time step is the only maker of what these steps leave out of a universe born current:\n" + "\n".join(
        f"{name}: {what}" for name, what in missing.items()
    )


def test_every_declared_past_rewrite_names_a_one_time_step() -> None:
    source = "\n".join(path.read_text() for path in SOURCE.rglob("*.py"))
    stale = sorted(key for key in PAST_REWRITES if f'"{key}"' not in source)
    assert stale == []
