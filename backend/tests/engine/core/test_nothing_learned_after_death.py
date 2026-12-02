from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.minds import MindProfileRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.mind import SkillKind
from aerona.engine.mind.book import skills_of
from aerona.engine.mind.skills import practise
from aerona.engine.minds.profiles import seed_missing
from aerona.engine.mortal.attraction import assign_attraction
from aerona.engine.mortal.learning import practise_subject
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, mortal, settlement


async def test_the_dead_learn_nothing_are_given_no_attraction_and_no_mind_after_death(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "after_death")
    town = await settlement(session, "Stillwater", world, world.regions[0])
    living = await mortal(session, "Wren", world, town.id)
    dead = await mortal(session, "Hollis", world, town.id)
    dead.status, dead.end_epoch = EntityStatus.DEAD, ctx.epoch
    session.add_all([MortalProfileRow(entity_id=living.id, locked=[]), MortalProfileRow(entity_id=dead.id, locked=[])])
    await session.flush()
    assert await practise(session, ctx.rules, dead.id, SkillKind.ASTRONOMY, 500, epoch=ctx.epoch) == 0
    assert await practise_subject(session, ctx.rules, dead.id, SkillKind.ASTRONOMY, subject_id=dead.id, xp=500, epoch=ctx.epoch) == 0
    assert SkillKind.ASTRONOMY not in await skills_of(session, dead.id)
    assert await practise(session, ctx.rules, living.id, SkillKind.ASTRONOMY, 500, epoch=ctx.epoch) > 0
    await assign_attraction(ctx)
    assert (await session.get_one(MortalProfileRow, dead.id)).drawn_to is None
    assert (await session.get_one(MortalProfileRow, living.id)).drawn_to is not None
    await seed_missing(session, ctx.rules, ctx.epoch)
    minded = set(await session.scalars(select(MindProfileRow.node_id)))
    assert living.id in minded and dead.id not in minded
