from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.medicine import MEDICINE
from aerona.db.tables.culture import HolderLevelRow, HolderTechniqueRow
from aerona.domain.enums.body import MedicineTier
from aerona.domain.enums.culture import Technique
from aerona.domain.enums.society import KnowledgeBranch
from aerona.engine.context import TickContext
from aerona.engine.lifecycle.aging import effective_lifespan
from aerona.engine.primitives.stats import set_stats
from tests.engine.core.factories import CoreWorld, mortal, settlement

SPAN = 100


async def test_deep_medicine_lengthens_a_span_only_as_far_as_the_techniques_a_town_knows(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    town = await settlement(session, "Salvemoor", world, world.regions[0])
    session.add(
        HolderLevelRow(
            holder_entity_id=town.id, branch=KnowledgeBranch.MEDICINE, level=10, practitioners=0, progress=0, secret=False, updated_epoch=1, locked=[]
        )
    )
    session.add(HolderTechniqueRow(holder_entity_id=town.id, technique=Technique.SURGERY, since_epoch=0))
    elder = await mortal(session, "Orla", world, town.id)
    set_stats(elder, lifespan=SPAN)
    await session.flush()
    info = await effective_lifespan(session, ctx.rules, elder)
    assert info.medicine <= SPAN * MEDICINE[MedicineTier.SURGERY].lifespan_pct // 100 + SPAN * 30 // 100
    assert info.medicine < SPAN * MEDICINE[MedicineTier.CELLULAR_MACHINES].lifespan_pct // 100
