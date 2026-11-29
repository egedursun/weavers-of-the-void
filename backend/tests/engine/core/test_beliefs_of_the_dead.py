from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.belief_depth import SourceTrustRow
from aerona.db.tables.intrigue import BeliefRow
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.intrigue import BeliefSource
from aerona.domain.enums.mind import MemoryKind, TraitKind, TraitSource
from aerona.engine.intrigue.belief_depth import judge_sources
from aerona.engine.intrigue.beliefs import believe, fade_beliefs
from aerona.engine.mind.book import add_trait
from aerona.engine.mind.memories import remember
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, mortal, settlement

KNOWN = 70


async def test_the_dead_learn_nothing_and_what_they_knew_stays_as_they_left_it(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Witness Town", world, world.regions[0])
    living = await mortal(session, "Still Here", world, town.id)
    dead = await mortal(session, "Long Gone", world, town.id)
    ctx = await manual_context(session, "beliefs_of_the_dead")
    for holder in (living, dead):
        session.add(
            BeliefRow(
                holder_node_id=holder.id,
                subject_node_id=town.id,
                attribute="defense",
                value=40,
                confidence=KNOWN,
                as_of_epoch=0,
                source=BeliefSource.RUMOUR,
                locked=[],
            )
        )
    dead.status, dead.end_epoch = EntityStatus.DEAD, ctx.epoch
    await session.flush()
    assert await believe(ctx, dead.id, town.id, "prosperity", 50, source=BeliefSource.OBSERVATION, confidence=80) is None
    assert await believe(ctx, living.id, town.id, "prosperity", 50, source=BeliefSource.OBSERVATION, confidence=80) is not None
    living_id, dead_id = living.id, dead.id
    await fade_beliefs(ctx)
    session.expire_all()
    rows = await session.execute(select(BeliefRow.holder_node_id, BeliefRow.confidence).where(BeliefRow.attribute == "defense"))
    kept = {holder: confidence for holder, confidence in rows}
    assert kept[dead_id] == KNOWN
    assert kept[living_id] < KNOWN


async def test_the_dead_do_not_weigh_their_sources(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Judged Town", world, world.regions[0])
    dead = await mortal(session, "Quiet Judge", world, town.id)
    ctx = await manual_context(session, "dead_sources")
    session.add(
        BeliefRow(
            holder_node_id=dead.id,
            subject_node_id=town.id,
            attribute="population",
            value=1,
            confidence=KNOWN,
            as_of_epoch=ctx.epoch - 1,
            source=BeliefSource.RUMOUR,
            locked=[],
        )
    )
    dead.status, dead.end_epoch = EntityStatus.DEAD, ctx.epoch - 1
    await session.flush()
    assert await judge_sources(ctx) == 0
    assert await session.get(SourceTrustRow, (dead.id, BeliefSource.RUMOUR)) is None


async def test_what_has_ended_takes_no_new_memory_unless_a_god_sets_one(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Oath Town", world, world.regions[0])
    living = await mortal(session, "Oath Keeper", world, town.id)
    gone = await mortal(session, "Oath Ender", world, town.id)
    ctx = await manual_context(session, "memories_of_the_ended")
    gone.status, gone.end_epoch = EntityStatus.DESTROYED, ctx.epoch
    await session.flush()
    kept = MemoryKind.KEPT_OATH
    assert await remember(session, ctx.rules, holder_id=gone.id, subject_id=living.id, kind=kept, magnitude=KNOWN, epoch=ctx.epoch) is None
    assert await remember(session, ctx.rules, holder_id=living.id, subject_id=gone.id, kind=kept, magnitude=KNOWN, epoch=ctx.epoch) is not None
    assert await remember(session, ctx.rules, holder_id=gone.id, subject_id=living.id, kind=kept, magnitude=KNOWN, epoch=ctx.epoch, forced=True) is not None


async def test_what_has_ended_takes_no_new_trait_unless_a_god_gives_it(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Trait Town", world, world.regions[0])
    gone = await mortal(session, "Trait Ender", world, town.id)
    ctx = await manual_context(session, "traits_of_the_ended")
    gone.status, gone.end_epoch = EntityStatus.DEAD, ctx.epoch
    await session.flush()
    assert not await add_trait(session, gone.id, TraitKind.LOYAL, TraitSource.EXPERIENCE, ctx.epoch)
    assert await add_trait(session, gone.id, TraitKind.LOYAL, TraitSource.PLAYER, ctx.epoch)
