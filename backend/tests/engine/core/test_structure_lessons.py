from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.bonds import BondRow
from aerona.db.tables.economy import CommunityStockRow, ResourceProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.integrity import StructureDesignSectionRow
from aerona.db.tables.structures import StructureDesignRow, StructureProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.economy import CommodityKind, GoodsFlow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.integrity import SectionState
from aerona.domain.enums.material import MaterialKind
from aerona.domain.enums.structure import ConstructionState, StructureKind, StructureSection
from aerona.domain.models.entity_stats import ResourceStats
from aerona.engine.context import TickContext
from aerona.engine.economy.household import wear as household_wear
from aerona.engine.economy.stocks import epoch_need, goods_of
from aerona.engine.economy.workings import take_up_deposits
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.stats import headcount
from aerona.engine.settlement.book import town_of
from aerona.engine.structures.construction import Commission, begin, finish
from aerona.engine.structures.integrity import ensure_sections
from aerona.engine.structures.lessons import builders_learn
from aerona.engine.structures.types import draw_structure_type
from aerona.engine.structures.upkeep import keep
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules


async def town_with_coin(ctx: TickContext, world: CoreWorld) -> EntityRow:
    town = await settlement(ctx.session, "Brookhold", world, world.regions[0], population=6000, prosperity=80, piety=70)
    found = await town_of(ctx, town, await KnowledgeMap.load(ctx.session))
    found.profile.treasury = 100000
    await ctx.session.flush()
    return town


async def fort(ctx: TickContext, town: EntityRow) -> tuple[EntityRow, StructureProfileRow]:
    work, row = await begin(ctx, Commission(site=town, kind=StructureKind.FORT, material=MaterialKind.WOOD))
    await finish(ctx, row)
    profile = await ctx.session.get(StructureProfileRow, work.id)
    assert profile is not None
    return work, profile


async def stock_of(session: AsyncSession, town_id: int, commodity: CommodityKind) -> int:
    rows = await session.scalars(select(CommunityStockRow).where(CommunityStockRow.community_entity_id == town_id, CommunityStockRow.commodity == commodity))
    return sum(row.quantity for row in rows)


async def test_a_town_lacking_the_upkeep_good_keeps_its_building_by_hand(ctx: TickContext, world: CoreWorld) -> None:
    town = await town_with_coin(ctx, world)
    work, profile = await fort(ctx, town)
    assert await stock_of(ctx.session, town.id, CommodityKind.WEAPONS) == 0
    await keep(ctx, work, profile)
    assert profile.unpaid_epochs == 0


async def test_a_town_without_coin_keeps_its_building_by_its_own_hands_while_it_has_them(ctx: TickContext, world: CoreWorld) -> None:
    town = await town_with_coin(ctx, world)
    work, profile = await fort(ctx, town)
    found = await town_of(ctx, town, await KnowledgeMap.load(ctx.session))
    found.profile.treasury = 0
    await keep(ctx, work, profile)
    assert profile.unpaid_epochs == 0
    handless = await manual_context(ctx.session, "handless", tuned_rules(upkeep={"patch_hands_per_good": headcount(town)}))
    await keep(handless, work, profile)
    assert profile.unpaid_epochs == 1


async def test_households_leave_the_goods_their_buildings_are_kept_with(ctx: TickContext, world: CoreWorld) -> None:
    town = await town_with_coin(ctx, world)
    _, profile = await fort(ctx, town)
    need = epoch_need(ctx.rules, headcount(town), CommodityKind.WEAPONS)
    assert need > 0 and profile.upkeep_goods > 0
    await goods_of(ctx.session, ctx.epoch).add(town.id, CommodityKind.WEAPONS, need, GoodsFlow.PLAYER)
    await household_wear(ctx, town)
    assert await stock_of(ctx.session, town.id, CommodityKind.WEAPONS) == min(need, profile.upkeep_goods)


async def kept_forts(ctx: TickContext, world: CoreWorld, material: MaterialKind) -> tuple[EntityRow, StructureDesignRow]:
    town = await town_with_coin(ctx, world)
    design = await draw_structure_type(ctx, town, StructureKind.FORT, world_id=town.world_id, material=material)
    for _ in range(2):
        work, profile = await fort(ctx, town)
        profile.design_id = design.id
        profile.unpaid_epochs = 0
        for row in await ensure_sections(ctx.session, work, profile):
            row.material = material
            if row.section is StructureSection.KEEP:
                row.condition = 0
                row.state = SectionState.DESTROYED
    await ctx.session.flush()
    return town, design


async def test_builders_raise_a_collapsing_critical_section_in_a_lasting_material_at_hand(ctx: TickContext, world: CoreWorld) -> None:
    town, design = await kept_forts(ctx, world, MaterialKind.WOOD)
    await goods_of(ctx.session, ctx.epoch).add(town.id, CommodityKind.STONE, 50, GoodsFlow.PLAYER, material=MaterialKind.STONE)
    assert await builders_learn(ctx) == 1
    row = await ctx.session.get(StructureDesignSectionRow, (design.id, StructureSection.KEEP))
    assert row is not None and row.material is MaterialKind.STONE
    assert await builders_learn(ctx) == 0


async def test_builders_with_no_lasting_material_give_the_section_more_of_the_building(ctx: TickContext, world: CoreWorld) -> None:
    _, design = await kept_forts(ctx, world, MaterialKind.STONE)
    assert await builders_learn(ctx) == 1
    row = await ctx.session.get(StructureDesignSectionRow, (design.id, StructureSection.KEEP))
    assert row is not None and row.material is None and row.share == 20 + ctx.rules.upkeep.lesson_share_step
    assert await builders_learn(ctx) == 0


async def test_the_buildings_of_a_dead_town_have_no_host_and_fall_to_ruin(ctx: TickContext, world: CoreWorld) -> None:
    town = await town_with_coin(ctx, world)
    work, profile = await fort(ctx, town)
    town.status = EntityStatus.DEAD
    town.end_epoch = ctx.epoch
    await ctx.session.flush()
    for _ in range(ctx.rules.upkeep.ruin_neglect_epochs):
        await keep(ctx, work, profile)
    assert profile.host_entity_id is None and profile.construction_state is ConstructionState.RUINED


async def test_a_town_takes_up_an_unworked_deposit_of_its_own_land(ctx: TickContext, world: CoreWorld) -> None:
    town = await town_with_coin(ctx, world)
    mine = await entity(ctx.session, "Grey Seam", EntityType.RESOURCE, ResourceStats(), world_id=world.world.id, location_id=world.regions[0].id)
    ctx.session.add(
        ResourceProfileRow(
            resource_entity_id=mine.id, commodity=CommodityKind.ORE, reserve=100, initial_reserve=100, richness=50, extraction_difficulty=20, quality=50
        )
    )
    await ctx.session.flush()
    assert await take_up_deposits(ctx) == 1
    owners = await ctx.session.scalars(select(BondRow.source_node_id).where(BondRow.target_node_id == mine.id, BondRow.kind == BondKind.OWNS))
    assert list(owners) == [town.id]
    assert await take_up_deposits(ctx) == 0


async def test_builders_learn_from_a_building_of_their_design_that_fell_to_ruin(ctx: TickContext, world: CoreWorld) -> None:
    town = await town_with_coin(ctx, world)
    design = await draw_structure_type(ctx, town, StructureKind.FORT, world_id=town.world_id, material=MaterialKind.STONE)
    for fallen in (False, True):
        work, profile = await fort(ctx, town)
        profile.design_id = design.id
        profile.unpaid_epochs = 3 if fallen else 0
        if fallen:
            profile.construction_state = ConstructionState.RUINED
        for row in await ensure_sections(ctx.session, work, profile):
            row.material = MaterialKind.STONE
            if fallen and row.section is StructureSection.KEEP:
                row.condition, row.state = 0, SectionState.DESTROYED
    await ctx.session.flush()
    assert await builders_learn(ctx) == 1
    assert await ctx.session.get(StructureDesignSectionRow, (design.id, StructureSection.KEEP)) is not None
