from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.terrain import terrain_kinship
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.ecology import BeastProfileRow, HerdRow, SpeciesProfileRow, SpeciesRangeRow, SpeciesUseRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.domain.enums.ecology import AnimalRole, DomesticationStage, SizeClass
from aerona.domain.enums.economy import CommodityKind, GoodsFlow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.environment import TerrainKind
from aerona.domain.models.entity_stats import SpeciesStats
from aerona.engine.ecology.beasts import champions
from aerona.engine.ecology.domestication import devise_way, husbandry, use_boosts
from aerona.engine.ecology.profiles import SpeciesSpec, profile_of
from aerona.engine.economy.stocks import goods_of
from aerona.engine.phases.life_seed import life_seed, native_species
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.queries import canon
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules


async def test_native_life_brings_forth_large_bodied_kinds(world: CoreWorld, session: AsyncSession) -> None:
    ctx = await manual_context(session, "life", tuned_rules(deep_life={"native_great_pct": 100, "native_huge_strength": 0}))
    home = await session.get(WorldRow, world.world.id)
    assert home is not None
    kind = await native_species(ctx, home, world.regions[0])
    profile = await session.get(SpeciesProfileRow, kind.id)
    assert profile is not None and profile.size_class is SizeClass.HUGE
    assert kind.power_level == ctx.rules.deep_life.native_great_power


async def test_native_life_arises_in_every_fertile_land_not_only_the_richest(world: CoreWorld, session: AsyncSession) -> None:
    rules = tuned_rules(
        deep_world={"native_species_chance": 100, "native_people_chance": 0},
        deep_life={"life_min_fertility": 0, "life_region_pick": 1},
        life_classes={"species_complexity": 0},
    )
    ctx = await manual_context(session, "life", rules)
    await life_seed(ctx)
    lands = {kind.location_id for kind in await canon(session, [EntityType.SPECIES], world.world.id)}
    assert len(lands) == len([region for region in world.regions if not region.is_water])


async def test_a_living_world_without_a_fertile_land_still_raises_life_in_its_least_harsh_lands(world: CoreWorld, session: AsyncSession) -> None:
    rules = tuned_rules(
        deep_world={"native_species_chance": 100, "native_people_chance": 0},
        deep_life={"life_min_fertility": 101, "life_region_pick": 2},
        life_classes={"species_complexity": 0},
    )
    ctx = await manual_context(session, "life", rules)
    await life_seed(ctx)
    assert await canon(session, [EntityType.SPECIES], world.world.id)


def test_a_kind_of_one_land_fits_a_land_of_kin_terrain_better_than_a_strange_one() -> None:
    assert terrain_kinship(TerrainKind.JUNGLE, TerrainKind.FOREST) > terrain_kinship(TerrainKind.JUNGLE, TerrainKind.HILLS)
    assert terrain_kinship(TerrainKind.PLAIN, TerrainKind.PLAIN) == 1.0


async def test_a_large_and_dangerous_kind_raises_a_named_beast(world: CoreWorld, session: AsyncSession) -> None:
    hunter = await entity(
        session, "Ridge Stalkers", EntityType.SPECIES, SpeciesStats(strength=80, danger=85), world_id=world.world.id, location_id=world.regions[0].id
    )
    ctx = await manual_context(session, "beasts", tuned_rules(beasts={"promotion_chance": 100}))
    await profile_of(ctx, hunter, SpeciesSpec(size_class=SizeClass.LARGE))
    assert await champions(ctx) == 1
    risen = await session.scalar(select(BeastProfileRow).where(BeastProfileRow.species_entity_id == hunter.id))
    assert risen is not None
    assert len(await canon(session, [EntityType.BEAST], world.world.id)) == 1


async def test_a_settlement_tames_a_wild_kind_of_its_land_and_keeps_a_herd(world: CoreWorld, session: AsyncSession) -> None:
    land = world.regions[0]
    town = await settlement(session, "Grazemoor", world, land)
    grazers = await entity(session, "Field Grazers", EntityType.SPECIES, SpeciesStats(strength=30, danger=5), world_id=world.world.id, location_id=land.id)
    ctx = await manual_context(session, "herds", tuned_rules(domestication={"wild_tame_pct": 100, "wild_tame_floor": 0}))
    profile = await profile_of(ctx, grazers, SpeciesSpec())
    profile.tameability = 100
    session.add(SpeciesRangeRow(species_entity_id=grazers.id, region_entity_id=land.id, abundance=60))
    await goods_of(session, ctx.epoch).add(town.id, CommodityKind.FODDER, 1000, GoodsFlow.HARVEST)
    await session.flush()
    counts = await husbandry(ctx)
    assert counts["tamed"] == 1 and counts["herds_opened"] == 1
    herd = await session.get(HerdRow, (town.id, grazers.id))
    assert herd is not None
    told = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "life.wild_tamed"))
    assert told is not None
    assert (await husbandry(ctx))["tamed"] == 0


async def test_a_community_that_keeps_a_herd_devises_its_own_way_to_keep_it(world: CoreWorld, session: AsyncSession) -> None:
    land = world.regions[0]
    town = await settlement(session, "Fleecebrook", world, land)
    grazers = await entity(session, "Hill Grazers", EntityType.SPECIES, SpeciesStats(strength=30, danger=5), world_id=world.world.id, location_id=land.id)
    ctx = await manual_context(session, "ways", tuned_rules(domestication={"way_chance": 100, "way_epochs": 0}))
    session.add(SpeciesUseRow(species_entity_id=grazers.id, use=AnimalRole.FIBRE))
    herd = HerdRow(community_entity_id=town.id, species_entity_id=grazers.id, head=40, stage=DomesticationStage.HERDED, since_epoch=0, fed_epochs=2, locked=[])
    session.add(herd)
    await session.flush()
    assert await devise_way(ctx, herd)
    boosts = await use_boosts(ctx, grazers.id)
    assert boosts == {AnimalRole.FIBRE: 100 + ctx.rules.domestication.way_gain_pct}
    assert not await devise_way(ctx, herd)
