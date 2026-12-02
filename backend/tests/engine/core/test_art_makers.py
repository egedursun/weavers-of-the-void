from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.arts import ArtMovementRow
from aerona.db.tables.culture import ArtworkProfileRow
from aerona.db.tables.mind import SkillRow
from aerona.domain.enums.culture import ArtMode
from aerona.domain.enums.mind import SkillKind, SkillSource
from aerona.engine.arts.movements import MovementTally, found_movements
from aerona.engine.lore.art import make_own_works
from tests.engine.core.factories import CoreWorld, mortal, settlement
from tests.engine.core.test_minds_w44 import at

SKILLED_MAKERS = 10


async def test_skilled_makers_make_works_of_their_own_and_three_of_them_in_one_town_found_a_movement(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Inkwell", world, world.regions[0])
    makers = [await mortal(session, name, world, town.id) for name in ("Aster", "Brin", "Cael")]
    novice = await mortal(session, "Dov", world, town.id)
    for maker in makers:
        session.add(SkillRow(holder_node_id=maker.id, skill=SkillKind.WRITING, level=60, peak=60, last_used_epoch=1, source=SkillSource.PRACTICE))
    session.add(SkillRow(holder_node_id=novice.id, skill=SkillKind.WRITING, level=5, peak=5, last_used_epoch=1, source=SkillSource.PRACTICE))
    await session.flush()
    assert await make_own_works(await at(session, 2, art_movements={"maker_work_pct": 100})) == 3
    works = list(await session.scalars(select(ArtworkProfileRow)))
    assert sorted(work.author_entity_id or 0 for work in works) == sorted(maker.id for maker in makers)
    assert {work.medium for work in works} == {ArtMode.VERBAL} and {work.quality for work in works} == {60}
    await found_movements(await at(session, 2, art_movements={"found_chance": 100}), MovementTally())
    assert await session.scalar(select(ArtMovementRow)) is not None


async def test_most_skilled_makers_finish_a_work_of_their_own_within_the_epoch(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Quillford", world, world.regions[0])
    for index in range(SKILLED_MAKERS):
        maker = await mortal(session, f"Skilled {index}", world, town.id)
        session.add(SkillRow(holder_node_id=maker.id, skill=SkillKind.WRITING, level=60, peak=60, last_used_epoch=1, source=SkillSource.PRACTICE))
    await session.flush()
    assert await make_own_works(await at(session, 2)) * 2 > SKILLED_MAKERS
