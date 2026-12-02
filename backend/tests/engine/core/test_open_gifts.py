import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.genetics import GenomeRow
from aerona.db.tables.powers import PowerRow
from aerona.domain.enums.culture import MagicSchool
from aerona.domain.enums.powers import PowerVisibility
from aerona.engine.powers import backfill
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, mortal

STRONG = 85
WEAK = 65


async def test_a_strong_born_gift_shows_itself_openly_and_a_weak_one_stays_quiet(
    session: AsyncSession, world: CoreWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    strong = await mortal(session, "Brightborn", world, world.regions[0].id)
    weak = await mortal(session, "Dimborn", world, world.regions[0].id)
    session.add_all([GenomeRow(holder_node_id=strong.id, genes={"gift": ["strong"]}), GenomeRow(holder_node_id=weak.id, genes={"gift": ["weak"]})])
    await session.flush()
    monkeypatch.setattr(backfill, "aptitudes", lambda _rules, genes: {MagicSchool.EARTH: STRONG if genes.get("gift") == ["strong"] else WEAK})
    ctx = await manual_context(session, "gifted")
    await backfill.gifted(ctx)
    shown = {row.holder_node_id: row.visibility for row in await session.scalars(select(PowerRow))}
    assert shown[strong.id] is PowerVisibility.OVERT and shown[weak.id] is PowerVisibility.SUBTLE
