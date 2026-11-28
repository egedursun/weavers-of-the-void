from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import ORMExecuteState, Session

from aerona.db.tables.intrigue import BeliefRow
from aerona.domain.enums.intrigue import BeliefSource
from aerona.engine.intrigue.beliefs import believe
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, mortal, settlement


async def test_believing_and_deleting_never_rescan_every_pending_row(session: AsyncSession, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = await manual_context(session, "pending_scans")
    town = await settlement(session, "Ashby", world, world.regions[0])
    holders = [await mortal(session, f"Holder {index}", world, town.id) for index in range(3)]
    await session.flush()
    scans = {"count": 0}
    original = Session.new

    def counted(self: Session) -> Any:
        scans["count"] += 1
        return original.fget(self) if original.fget is not None else None

    monkeypatch.setattr(Session, "new", property(counted))
    for holder in holders:
        for subject in range(200):
            await believe(ctx, holder.id, town.id, f"price.{subject}", 50, source=BeliefSource.RUMOUR, confidence=60)
    loose = BeliefRow(
        holder_node_id=holders[0].id, subject_node_id=town.id, attribute="defense", value=1, confidence=1, as_of_epoch=0, source=BeliefSource.RUMOUR, locked=[]
    )
    session.add(loose)
    await session.delete(loose)
    monkeypatch.setattr(Session, "new", original)
    assert scans["count"] == 0


async def test_believing_asks_nothing_of_the_database_for_a_holder_already_known(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "believe_reads")
    town = await settlement(session, "Quiet Ford", world, world.regions[0])
    holders = [await mortal(session, f"Listener {index}", world, town.id) for index in range(3)]
    await session.flush()
    for holder in holders:
        await believe(ctx, holder.id, town.id, "price.first", 50, source=BeliefSource.RUMOUR, confidence=60)
    statements = {"count": 0}

    def counted(state: ORMExecuteState) -> None:
        statements["count"] += 1

    event.listen(Session, "do_orm_execute", counted)
    try:
        for holder in holders:
            for subject in range(200):
                await believe(ctx, holder.id, town.id, f"price.{subject}", 50, source=BeliefSource.RUMOUR, confidence=60)
    finally:
        event.remove(Session, "do_orm_execute", counted)
    assert statements["count"] == 0
