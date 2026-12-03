from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.entities import EntityRow
from aerona.db.tables.faith import CultTenetRow
from aerona.db.tables.geology import RegionStratumRow
from aerona.db.tables.sacred import DoctrineAfterlifeRow
from aerona.db.tables.society import SoulRow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.geology import UndergroundStratum
from aerona.domain.enums.sacred import AfterlifeModel
from aerona.domain.models.entity_stats import CultStats
from aerona.engine.faith.realms import rebirth_tenets, taught_realms
from aerona.engine.phases.afterlife import soul_descent
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, mortal, tuned_rules


async def teaching(session: AsyncSession, world: CoreWorld, model: AfterlifeModel) -> EntityRow:
    cult = await entity(session, f"The Faith of {model.value}", EntityType.CULT, CultStats(followers=300), world_id=world.world.id)
    session.add(DoctrineAfterlifeRow(cult_entity_id=cult.id, model=model, locked=[]))
    await session.flush()
    return cult


async def realms_of(session: AsyncSession, world: CoreWorld) -> list[EntityRow]:
    return list(await session.scalars(select(EntityRow).where(EntityRow.world_id == world.world.id, EntityRow.is_underworld.is_(True))))


async def test_a_faith_that_teaches_a_realm_of_the_dead_gives_it_a_place_once(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "beyond")
    await teaching(session, world, AfterlifeModel.COMMON_REALM)
    deep = RegionStratumRow(region_entity_id=world.regions[0].id, stratum=UndergroundStratum.DEEP_UNDERWORLD, locked=[])
    session.add(deep)
    await session.flush()
    assert await taught_realms(ctx) == 1
    assert await taught_realms(ctx) == 0
    realms = await realms_of(session, world)
    assert len(realms) == 1 and realms[0].entity_type is EntityType.REGION
    assert deep.realm_entity_id == realms[0].id


async def test_no_realm_takes_a_place_where_no_faith_teaches_one(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "beyond")
    for model in (AfterlifeModel.OBLIVION, AfterlifeModel.REBIRTH, AfterlifeModel.AMONG_LIVING):
        await teaching(session, world, model)
    assert await taught_realms(ctx) == 0
    assert await realms_of(session, world) == []


async def test_a_faith_that_teaches_rebirth_holds_the_tenet_of_reincarnation(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "beyond")
    cult = await teaching(session, world, AfterlifeModel.REBIRTH)
    assert await rebirth_tenets(ctx) == 1
    assert await session.get(CultTenetRow, (cult.id, TenetKind.REINCARNATION)) is not None
    assert await rebirth_tenets(ctx) == 0


async def test_the_dead_go_down_to_the_realm_their_faith_taught(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "beyond", rules=tuned_rules(beyond={"soul_descent_chance": 100}))
    await teaching(session, world, AfterlifeModel.JUDGED_REALMS)
    await taught_realms(ctx)
    gone = await mortal(session, "Old Senna", world, world.regions[0].id)
    gone.status, gone.end_epoch = EntityStatus.DEAD, ctx.epoch
    await session.flush()
    assert await soul_descent(ctx) == 1
    assert await session.scalar(select(func.count()).select_from(SoulRow)) == 1
