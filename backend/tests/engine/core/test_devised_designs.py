from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.economy import WorkshopDesignRow, WorkshopRow
from aerona.db.tables.mind import SkillRow
from aerona.domain.enums.mind import SkillSource
from aerona.engine.economy.workshop_designs import DESIGN_SKILLS, devise_designs
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, mortal, settlement, tuned_rules


async def test_a_master_of_a_workshops_craft_draws_it_a_better_design(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "designs", tuned_rules(refining={"design_pct": 100}))
    kind, skill = next(iter(DESIGN_SKILLS.items()))
    skilled = await settlement(session, "Masterford", world, world.regions[0])
    unskilled = await settlement(session, "Plainford", world, world.regions[1])
    master = await mortal(session, "Brannoc", world, skilled.id)
    novice = await mortal(session, "Tilde", world, unskilled.id)
    for holder, level in ((master, 80), (novice, 10)):
        session.add(SkillRow(holder_node_id=holder.id, skill=skill, level=level, peak=level, last_used_epoch=1, source=SkillSource.PRACTICE))
    good = WorkshopRow(community_entity_id=skilled.id, kind=kind, level=1, built_epoch=0)
    plain = WorkshopRow(community_entity_id=unskilled.id, kind=kind, level=1, built_epoch=0)
    session.add_all([good, plain])
    await session.flush()
    assert await devise_designs(ctx) == 1
    assert plain.design_id is None and good.design_id is not None
    design = await session.get(WorkshopDesignRow, good.design_id)
    assert design is not None and design.output_pct > 100 and design.quality_bonus > 0 and design.base_kind is kind
    assert await devise_designs(ctx) == 0
