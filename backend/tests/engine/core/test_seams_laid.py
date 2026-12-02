from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.economy import ResourceProfileRow
from aerona.domain.enums.material import MaterialKind
from aerona.engine.economy.book import EconomyBook
from aerona.engine.economy.survey import hide_seams
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, tuned_rules
from tests.engine.core.test_disease_carried import ground_of


async def test_every_workable_mineral_layer_of_a_region_is_laid_as_a_hidden_seam_once(session: AsyncSession, world: CoreWorld) -> None:
    ground = await ground_of(session, world.regions[0].id, world.world.id)
    ground.mineral_layers = {MaterialKind.IRON.value: 80, MaterialKind.COPPER.value: 40, MaterialKind.SILVER.value: 5}
    await session.flush()
    ctx = await manual_context(session, "seams", tuned_rules(extraction={"hidden_share_pct": 100}))
    assert await hide_seams(ctx, await EconomyBook.load(ctx)) >= 2
    laid = set(await session.scalars(select(ResourceProfileRow.material).where(ResourceProfileRow.revealed.is_(False))))
    assert {MaterialKind.IRON, MaterialKind.COPPER} <= laid and MaterialKind.SILVER not in laid
    assert await hide_seams(ctx, await EconomyBook.load(ctx)) == 0
