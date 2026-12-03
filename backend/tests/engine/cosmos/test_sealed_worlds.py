from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.culture import HolderLevelRow
from aerona.db.tables.demography import PeopleBiologyRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.physics import TerraformingRow, WorldPhysicsRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.physics import AirNeed, TerraformAim
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.enums.world_view import SettleMode
from aerona.domain.models.entity_stats import PeopleStats, SettlementStats
from aerona.engine.body.customs import people_of
from aerona.engine.context import TickContext
from aerona.engine.cosmos.terraform import powers_reshape
from aerona.engine.demography.peoples import biology_for
from aerona.engine.phases.physics import settle_heavens
from aerona.engine.phases.travel import colony_fit
from aerona.engine.primitives.queries import connect
from aerona.engine.settlement.modes import ModeTally, reseal, scene_of
from aerona.rules.registry import Rules
from tests.engine.cosmos.factories import Cosmos, make_entity, make_region, make_world, tick, tuned

THIN_OXYGEN = 5


async def lettered(session: AsyncSession, holder: EntityRow, branch: KnowledgeBranch, level: int) -> None:
    session.add(HolderLevelRow(holder_entity_id=holder.id, branch=branch, level=level, practitioners=10, progress=0, secret=False, updated_epoch=1))
    await session.flush()


async def unbreathable(session: AsyncSession, rules: Rules, cosmos: Cosmos) -> tuple[EntityRow, EntityRow, EntityRow]:
    await settle_heavens(session, rules)
    far = await make_world(session, "Ashfall", star_id=cosmos.star.id)
    await settle_heavens(session, rules)
    physics = await session.get(WorldPhysicsRow, far.id)
    assert physics is not None
    physics.oxygen = THIN_OXYGEN
    people = await make_entity(session, "Vael", EntityType.PEOPLE, PeopleStats(), world_id=cosmos.home.id)
    people.civ_tier = 2
    biology = biology_for(rules, people, 70, None)
    biology.air = AirNeed.OXYGEN
    session.add(biology)
    home_region = await make_region(session, "Old Shore", cosmos.home.id)
    founder = await make_entity(
        session, "First Harbour", EntityType.SETTLEMENT, SettlementStats(population=900), world_id=cosmos.home.id, location_id=home_region.id
    )
    await connect(session, founder.id, people.id, BondKind.DESCENDS_FROM, 1)
    founder.status, founder.end_epoch = EntityStatus.DEAD, 1
    far_region = await make_region(session, "Ash Basin", far.id)
    colony = await make_entity(session, "Ash Camp", EntityType.SETTLEMENT, SettlementStats(population=300), world_id=far.id, location_id=far_region.id)
    await connect(session, colony.id, founder.id, BondKind.DESCENDS_FROM, 1)
    await session.flush()
    return people, founder, colony


async def test_a_colony_of_a_fallen_founding_town_still_belongs_to_its_people(session: AsyncSession, cosmos: Cosmos, rules: Rules) -> None:
    people, _founder, colony = await unbreathable(session, rules, cosmos)
    found = await people_of(session, colony)
    assert found is not None and found.id == people.id


async def test_a_kingdom_reshapes_the_world_of_its_colony_whose_air_it_cannot_breathe(session: AsyncSession, cosmos: Cosmos, rules: Rules) -> None:
    people, _founder, colony = await unbreathable(session, rules, cosmos)
    await lettered(session, people, KnowledgeBranch.VOID_LIVING, 10)
    await lettered(session, people, KnowledgeBranch.SKY_NAVIGATION, 10)
    ctx = tick(session, tuned(rules, "terraforming", polity_chance=100))
    assert await powers_reshape(ctx) == 1
    project = await session.scalar(select(TerraformingRow))
    assert project is not None and project.world_id == colony.world_id and project.by_node_id == people.id
    assert project.aim is TerraformAim.BREATHABLE_AIR


async def test_a_people_without_the_craft_of_reshaping_leaves_its_colony_world_alone(session: AsyncSession, cosmos: Cosmos, rules: Rules) -> None:
    people, _founder, _colony = await unbreathable(session, rules, cosmos)
    await lettered(session, people, KnowledgeBranch.SKY_NAVIGATION, 10)
    assert await powers_reshape(tick(session, tuned(rules, "terraforming", polity_chance=100))) == 0


async def test_a_people_that_lives_in_the_void_plants_a_sealed_colony_where_it_cannot_breathe(
    session: AsyncSession, ctx: TickContext, cosmos: Cosmos, rules: Rules
) -> None:
    people, _founder, colony = await unbreathable(session, rules, cosmos)
    sender = await make_entity(session, "Second Harbour", EntityType.SETTLEMENT, SettlementStats(population=900), world_id=cosmos.home.id)
    await connect(session, sender.id, people.id, BondKind.DESCENDS_FROM, 1)
    biology = await session.get(PeopleBiologyRow, people.id)
    floor = rules.life_classes.settle_floor
    assert await colony_fit(ctx, sender, biology, colony.world_id) < floor
    await lettered(session, sender, KnowledgeBranch.VOID_LIVING, rules.life_classes.sealed_level)
    assert await colony_fit(ctx, sender, biology, colony.world_id) >= floor


async def test_a_town_that_cannot_breathe_its_air_seals_itself_and_opens_when_the_air_is_reshaped(
    session: AsyncSession, ctx: TickContext, cosmos: Cosmos, rules: Rules
) -> None:
    _people, _founder, colony = await unbreathable(session, rules, cosmos)
    profile = SettlementProfileRow(settlement_entity_id=colony.id, size_tier=next(iter(SizeTier)), settle_mode=SettleMode.GROUND, updated_epoch=1, locked=[])
    session.add(profile)
    await session.flush()
    tally = ModeTally()
    await reseal(ctx, colony, profile, await scene_of(session, rules, colony), tally)
    assert profile.settle_mode is SettleMode.HABITAT and tally.sealed == 1
    physics = await session.get(WorldPhysicsRow, colony.world_id)
    assert physics is not None
    physics.oxygen = rules.life_classes.breathable_oxygen + 6
    await reseal(ctx, colony, profile, await scene_of(session, rules, colony), tally)
    assert profile.settle_mode is not SettleMode.HABITAT and tally.unsealed == 1


async def test_a_people_whose_greatest_town_is_a_city_state_reshapes_air_too_heavy_to_bear(session: AsyncSession, cosmos: Cosmos, rules: Rules) -> None:
    people, _founder, colony = await unbreathable(session, rules, cosmos)
    people.civ_tier = 0
    colony.civ_tier = rules.terraforming.polity_tier
    physics = await session.get(WorldPhysicsRow, colony.world_id)
    assert physics is not None
    physics.oxygen = rules.life_classes.breathable_oxygen + 6
    physics.pressure = rules.orbits.dense_air_hundredths / 100 + 1
    await lettered(session, people, KnowledgeBranch.VOID_LIVING, 10)
    await lettered(session, people, KnowledgeBranch.SKY_NAVIGATION, 10)
    assert await powers_reshape(tick(session, tuned(rules, "terraforming", polity_chance=100))) == 1
    project = await session.scalar(select(TerraformingRow))
    assert project is not None and project.aim is TerraformAim.THIN_AIR


async def test_a_people_that_knows_the_craft_reshapes_air_it_cannot_breathe_from_small_towns(
    session: AsyncSession, cosmos: Cosmos, rules: Rules
) -> None:
    people, _founder, colony = await unbreathable(session, rules, cosmos)
    people.civ_tier = 0
    colony.civ_tier = 0
    await lettered(session, people, KnowledgeBranch.VOID_LIVING, 10)
    await lettered(session, people, KnowledgeBranch.SKY_NAVIGATION, 10)
    assert await powers_reshape(tick(session, tuned(rules, "terraforming", polity_chance=100))) == 1
    project = await session.scalar(select(TerraformingRow))
    assert project is not None and project.aim is TerraformAim.BREATHABLE_AIR
