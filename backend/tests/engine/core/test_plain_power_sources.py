from sqlalchemy.ext.asyncio import AsyncSession

from aerona.core.grammar import spoken
from aerona.domain.enums.culture import MagicSource
from aerona.engine.powers.backfill import BUILT_IN, built_in_source, plain_source_names
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld


async def test_every_built_in_source_is_named_by_where_it_draws_from_and_old_names_give_way(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "powers")
    rows = {source: await built_in_source(session, source) for source in MagicSource}
    assert {row.name for row in rows.values()} == {f"power drawn from {spoken(spec.locus)}" for spec in BUILT_IN.values()}
    inborn, kept = rows[next(iter(MagicSource))], rows[list(MagicSource)[1]]
    inborn.name, kept.name, kept.locked = "An old name", "A name the god chose", ["name"]
    assert await plain_source_names(ctx) == 1
    assert inborn.name == f"power drawn from {spoken(inborn.drawn_from)}" and kept.name == "A name the god chose"
