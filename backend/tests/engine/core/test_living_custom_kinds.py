from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.lore import IDEOLOGY_VALUES
from aerona.catalog.techniques import TECHNIQUES
from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.tables.culture import (
    CustomKindRow,
    HolderCustomTechniqueRow,
    HolderLevelRow,
    HolderTechniqueRow,
    IdeologyAdherentRow,
    IdeologyCustomTenetRow,
    IdeologyProfileRow,
    IdeologyTenetRow,
)
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.mind import SkillRow
from aerona.db.tables.mortal import KindVariantRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.culture import CustomCatalog, IdeologyTenet, Technique
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.mind import KindFamily, SkillKind, SkillSource, ValueAxis, ValueHolder
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.models.entity_stats import IdeologyStats
from aerona.engine.context import TickContext
from aerona.engine.couplings.teachers import give_technique
from aerona.engine.lore.creed_change import give_tenets, reshape_tenets, split_creed
from aerona.engine.lore.kinds import apply_custom_tenet, create_kind
from aerona.engine.lore.research import devise_techniques, diffuse_techniques
from aerona.engine.mind.book import write_values
from aerona.engine.primitives.manual import manual_context
from aerona.engine.regime.learning import pass_way, take_way
from tests.engine.core.factories import CoreWorld, bond, entity, mortal, settlement, tuned_rules

TENET = IdeologyTenet.LEGALISM
CRAFT = Technique.FORTIFICATION


async def creed_of(session: AsyncSession, world: CoreWorld, *followers: int) -> tuple[int, IdeologyProfileRow]:
    creed = await entity(session, "The Level Law", EntityType.IDEOLOGY, IdeologyStats(adherents=len(followers), appeal=40), world_id=world.world.id)
    profile = IdeologyProfileRow(ideology_entity_id=creed.id, value_delta={}, tenets=[TENET.value], founder_entity_id=None, appeal={}, texts=[], locked=[])
    session.add(profile)
    session.add(IdeologyTenetRow(ideology_entity_id=creed.id, tenet=TENET))
    for follower in followers:
        session.add(IdeologyAdherentRow(ideology_entity_id=creed.id, adherent_entity_id=follower, strength=60, since_epoch=0))
    await session.flush()
    return creed.id, profile


async def at(session: AsyncSession, epoch: int, **rules: dict[str, int]) -> TickContext:
    cosmos = await CosmosRepository(session).require_cosmos()
    cosmos.epoch = epoch
    await session.flush()
    return await manual_context(session, "custom_kinds", rules=tuned_rules(**rules))


async def test_a_creed_keeps_the_values_of_its_own_tenets_when_its_tenets_are_given_again(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 2)
    creed, profile = await creed_of(session, world)
    custom = await create_kind(ctx, CustomCatalog.TENET, TENET.value, "Hard Letter", params={"values": {ValueAxis.HIERARCHY.value: 15}})
    await apply_custom_tenet(ctx, profile, custom, held=True)
    await give_tenets(ctx, creed, profile, [TENET])
    assert profile.value_delta[ValueAxis.HIERARCHY.value] == IDEOLOGY_VALUES[TENET][ValueAxis.HIERARCHY] + 15


async def test_a_splinter_creed_takes_the_own_tenets_of_the_creed_it_left(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 2)
    town = await settlement(session, "Splitford", world, world.regions[0])
    other = await settlement(session, "Stayford", world, world.regions[0])
    creed, profile = await creed_of(session, world, town.id, other.id)
    custom = await create_kind(ctx, CustomCatalog.TENET, TENET.value, "Hard Letter", params={"values": {ValueAxis.HIERARCHY.value: 15}})
    await apply_custom_tenet(ctx, profile, custom, held=True)
    splinter = await split_creed(ctx, creed, town.id, None, None)
    assert await session.get(IdeologyCustomTenetRow, (splinter.id, custom.id)) is not None


async def test_a_way_of_a_craft_spreads_along_trade_to_those_who_know_the_craft(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 2)
    maker = await settlement(session, "Wallmoor", world, world.regions[0])
    buyer = await settlement(session, "Gatemoor", world, world.regions[1])
    custom = await create_kind(ctx, CustomCatalog.TECHNIQUE, CRAFT.value, "Deep Footing", params={"branch": KnowledgeBranch.ARCHITECTURE.value, "level": 3})
    for town in (maker, buyer):
        session.add(HolderTechniqueRow(holder_entity_id=town.id, technique=CRAFT, since_epoch=0, secret=False))
        session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.ARCHITECTURE, level=4))
    session.add(HolderCustomTechniqueRow(holder_entity_id=maker.id, kind_id=custom.id, since_epoch=0, secret=False))
    await bond(session, maker.id, buyer.id, BondKind.TRADES_WITH)
    await session.flush()
    await diffuse_techniques(ctx)
    assert await session.get(HolderCustomTechniqueRow, (buyer.id, custom.id)) is not None


async def test_a_teacher_passes_on_a_way_of_a_craft_the_learner_knows(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 2)
    master = await settlement(session, "Oldwall", world, world.regions[0])
    learner = await mortal(session, "Tam", world, master.id)
    custom = await create_kind(ctx, CustomCatalog.TECHNIQUE, CRAFT.value, "Deep Footing", params={"level": 3})
    session.add(HolderTechniqueRow(holder_entity_id=master.id, technique=CRAFT, since_epoch=0, secret=False))
    session.add(HolderTechniqueRow(holder_entity_id=learner.id, technique=CRAFT, since_epoch=0, secret=False))
    session.add(HolderCustomTechniqueRow(holder_entity_id=master.id, kind_id=custom.id, since_epoch=0, secret=False))
    await session.flush()
    assert await give_technique(ctx, [master.id], learner) == master.id
    assert await session.get(HolderCustomTechniqueRow, (learner.id, custom.id)) is not None


async def test_a_community_long_deep_in_a_craft_works_out_a_way_of_its_own(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 6, research={"devise_chance": 100})
    town = await settlement(session, "Deepwall", world, world.regions[0])
    session.add(HolderTechniqueRow(holder_entity_id=town.id, technique=CRAFT, since_epoch=0, secret=False))
    session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.ARCHITECTURE, level=6))
    await session.flush()
    assert await devise_techniques(ctx) == 1
    kind_id = await session.scalar(select(HolderCustomTechniqueRow.kind_id).where(HolderCustomTechniqueRow.holder_entity_id == town.id))
    custom = await session.get(CustomKindRow, kind_id)
    assert custom is not None and custom.base == CRAFT.value
    assert await devise_techniques(ctx) == 0


async def test_followers_who_stand_far_from_a_tenet_come_to_hold_it_their_own_way(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 2, ideologies={"reshape_chance": 100, "reshape_distance": 10})
    town = await settlement(session, "Loosemere", world, world.regions[0])
    await bond(session, town.id, world.people.id, BondKind.DESCENDS_FROM)
    await write_values(session, ValueHolder.CULTURE, world.people.id, {ValueAxis.HIERARCHY: -40, ValueAxis.TRADITION: -30})
    creed, profile = await creed_of(session, world, town.id)
    creed_row = await session.get(IdeologyProfileRow, creed)
    assert creed_row is not None
    follower_creed = await session.get(EntityRow, creed)
    assert follower_creed is not None
    assert await reshape_tenets(ctx, follower_creed) == 1
    custom = await session.scalar(select(IdeologyCustomTenetRow).where(IdeologyCustomTenetRow.ideology_entity_id == creed))
    assert custom is not None and "value_delta" not in profile.locked


async def test_a_school_founds_its_own_way_of_its_founder_s_skill_and_passes_it_on(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 2)
    town = await settlement(session, "Learnmoor", world, world.regions[0])
    master = await mortal(session, "Old Ren", world, town.id)
    pupil = await mortal(session, "Young Ren", world, town.id)
    for holder, level in ((master.id, 80), (pupil.id, 20)):
        session.add(SkillRow(holder_node_id=holder, skill=SkillKind.FARMING, level=level, peak=level, xp=0, last_used_epoch=1, source=SkillSource.PRACTICE))
    way = KindVariantRow(world_id=world.world.id, family=KindFamily.SKILL, base=SkillKind.FARMING.value, name="Farming of Old Ren", learning_pct=120, locked=[])
    session.add(way)
    await session.flush()
    await take_way(ctx, master.id, SkillKind.FARMING, way.id)
    await pass_way(ctx, master.id, pupil.id, SkillKind.FARMING)
    taught = await session.scalar(select(SkillRow.variant_id).where(SkillRow.holder_node_id == pupil.id))
    assert taught == way.id


async def test_a_community_works_out_one_way_an_epoch_in_the_craft_it_stands_deepest_in(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 6, research={"devise_chance": 100})
    town = await settlement(session, "Twinforge", world, world.regions[0])
    held_here = sorted((spec.level, technique) for technique, spec in TECHNIQUES.items() if spec.branch is KnowledgeBranch.ARCHITECTURE and spec.level <= 4)
    shallowest, deepest = held_here[-1][1], held_here[0][1]
    assert TECHNIQUES[shallowest].level > TECHNIQUES[deepest].level
    for technique in (shallowest, deepest):
        session.add(HolderTechniqueRow(holder_entity_id=town.id, technique=technique, since_epoch=0, secret=False))
    session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.ARCHITECTURE, level=6))
    await session.flush()
    assert await devise_techniques(ctx) == 1
    bases = list(
        await session.scalars(
            select(CustomKindRow.base)
            .join(HolderCustomTechniqueRow, HolderCustomTechniqueRow.kind_id == CustomKindRow.id)
            .where(HolderCustomTechniqueRow.holder_entity_id == town.id)
        )
    )
    assert bases == [deepest.value]
