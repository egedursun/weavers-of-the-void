from dataclasses import replace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.life_traits import CARRYING_ROUTES
from aerona.catalog.mythic import SKILL_DOMAINS
from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.culture import HolderCustomTechniqueRow, HolderLevelRow
from aerona.db.tables.cycles import IndentureRow
from aerona.db.tables.ecology import SpeciesProfileRow
from aerona.db.tables.economy import ProductionRunRow, TradeRouteProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.kin import WillRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.orders import BillOfExchangeRow, ChainHoldingRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.db.tables.powers import PowerSourceKnowledgeRow, PowerSourceRow, SourceDensityRow
from aerona.db.tables.renown import ReputationRow
from aerona.db.tables.settlement import SettlementInfrastructureRow, SettlementProfileRow
from aerona.domain.enums.bond import BondKind, BondRole, BondState
from aerona.domain.enums.culture import CustomCatalog, Technique
from aerona.domain.enums.ecology import SpeciesClass
from aerona.domain.enums.economy import CommodityKind, TradeMode
from aerona.domain.enums.entity import CivilizationTier, EngineKind, EntityStatus, EntityType, MortalRole
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.mind import SkillKind
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.enums.powers import SourceLocus, SourceRenewal
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.models.entity_stats import FactionStats, KnowledgeStats, PeopleStats, PolityStats, SpeciesStats, TradeRouteStats
from aerona.engine.body.customs import people_of
from aerona.engine.context import AgingState, TickContext
from aerona.engine.cosmos.tiers import TierScene, compute_tier
from aerona.engine.cycles import bondage
from aerona.engine.cycles.bondage import BondageTally, keep_bondage
from aerona.engine.demography.wills import write_wills
from aerona.engine.economy.purse import shift_points
from aerona.engine.environment.years import SUB_STEPS_USED, world_years
from aerona.engine.lore import ideology
from aerona.engine.lore.devised import hold_devised
from aerona.engine.lore.kinds import create_kind
from aerona.engine.lore.rites import spellcraft
from aerona.engine.mass_weapons.book import rivals_of
from aerona.engine.mythic.heroquests import renown_of
from aerona.engine.orders import exchange
from aerona.engine.orders.putting_out import PuttingOutTally, buy_in
from aerona.engine.phases import factions, knowledge_levels
from aerona.engine.phases.life_seed import life_seed
from aerona.engine.phases.magic import wizards
from aerona.engine.phases.mortal_life import mortal_survey
from aerona.engine.phases.warfare import hail_victor
from aerona.engine.powers.sources import keep_knowledge
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.maturity import life_years
from aerona.engine.primitives.queries import canon, partners_of
from aerona.engine.primitives.standing import role_status
from aerona.engine.primitives.stats import set_stats
from aerona.engine.settlement.book import Town
from aerona.engine.settlement.life import foreigners
from tests.engine.core.factories import CoreWorld, bond, entity, mortal, settlement, tuned_rules
from tests.engine.society.factories import link


async def realm_over(session: AsyncSession, world: CoreWorld, name: str, town_id: int) -> int:
    polity = await entity(session, name, EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(
        PolityProfileRow(
            polity_entity_id=polity.id, government=GovernmentKind.CHIEFDOM, decision_rule=DecisionRule.AUTOCRATIC, emblem={}, legitimacy_parts={}, locked=[]
        )
    )
    session.add(PolityMemberRow(polity_entity_id=polity.id, member_entity_id=town_id))
    await session.flush()
    return polity.id


async def test_a_realm_sees_as_rivals_the_realms_its_communities_are_enemies_with(session: AsyncSession, world: CoreWorld) -> None:
    ours = await settlement(session, "Ourhold", world, world.regions[0])
    theirs = await settlement(session, "Theirhold", world, world.regions[1])
    mine = await realm_over(session, world, "Realm of Ourhold", ours.id)
    other = await realm_over(session, world, "Realm of Theirhold", theirs.id)
    await link(session, ours.id, theirs.id, BondKind.ENEMY)
    assert await rivals_of(session, mine) == {other}
    assert await rivals_of(session, other) == {mine}


async def test_a_contract_bound_this_epoch_is_still_served_at_its_end(ctx: TickContext, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    town = await settlement(ctx.session, "Debtmark", world, world.regions[0])

    async def bind(inner: TickContext, tally: BondageTally) -> None:
        inner.session.add(IndentureRow(community_entity_id=town.id, count=10, term_epochs=1, debt=50, locked=[]))
        await inner.session.flush()

    async def idle(_inner: TickContext, _tally: BondageTally) -> None:
        return None

    for name in ("lay_corvees", "work_corvees", "bind_migrants", "keep_markets", "slave_risings", "raise_freed"):
        monkeypatch.setattr(bondage, name, idle)
    monkeypatch.setattr(bondage, "bind_debtors", bind)
    await keep_bondage(ctx, BondageTally())
    assert len(list(await ctx.session.scalars(select(IndentureRow).where(IndentureRow.community_entity_id == town.id)))) == 1


async def test_a_foreign_share_lent_by_trade_fades_instead_of_vanishing(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Portmeet", world, world.regions[0], population=4000)
    traders = await entity(ctx.session, "Sea Folk", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    profile = SettlementProfileRow(settlement_entity_id=town.id, size_tier=SizeTier.TOWN, locked=[], foreigners={str(traders.id): 40, "traders": 5})
    ctx.session.add(profile)
    await ctx.session.flush()
    infrastructure = await ctx.session.get(SettlementInfrastructureRow, town.id) or SettlementInfrastructureRow(settlement_entity_id=town.id)
    await foreigners(ctx, Town(entity=town, profile=profile, infrastructure=infrastructure, districts=[]))
    kept = ctx.rules.urban.foreigner_fade_pct
    assert profile.foreigners == {str(traders.id): 40 * (100 - kept) // 100}


async def test_a_community_founds_a_kind_of_faction_it_lacks(ctx: TickContext, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    town = await settlement(ctx.session, "Guildmoot", world, world.regions[0], population=50000)
    guild = await entity(ctx.session, "Old Guild", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=town.id)
    ctx.session.add(
        FactionProfileRow(
            faction_entity_id=guild.id, kind=FactionKind.MERCHANT_GUILD, home_entity_id=town.id, treasury=0, influence_over={}, cohort_share={}, locked=[]
        )
    )
    await ctx.session.flush()

    async def eligible(_ctx: TickContext, _community: object) -> list[FactionKind]:
        return [FactionKind.MERCHANT_GUILD, FactionKind.SCHOLARS_ACADEMY]

    founded: list[FactionKind] = []

    async def found(_ctx: TickContext, _community: object, kind: FactionKind) -> None:
        founded.append(kind)

    async def certain(*_args: object, **_kwargs: object) -> float:
        return 1.0

    monkeypatch.setattr(factions, "eligible_kinds", eligible)
    monkeypatch.setattr(factions, "found_faction", found)
    monkeypatch.setattr(factions, "canon", lambda *_args, **_kwargs: _towns(town))
    for name in ("faction_drive", "founding_factor", "stress_factor"):
        monkeypatch.setattr(factions, name, certain)
    sure = await manual_context(ctx.session, "found", tuned_rules(factions={"faction_chance": 100, "faction_min_population": 1}))
    await factions.found_factions(sure)
    assert founded == [FactionKind.SCHOLARS_ACADEMY]


async def test_circles_and_estates_leave_a_town_room_for_a_guild(ctx: TickContext, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    town = await settlement(ctx.session, "Crowdmoot", world, world.regions[0], population=6000)
    for index, kind in enumerate((FactionKind.SOCIAL_CIRCLE, FactionKind.SOCIAL_CIRCLE, FactionKind.ESTATE, FactionKind.MOVEMENT)):
        held_group = await entity(ctx.session, f"Group {index}", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=town.id)
        ctx.session.add(
            FactionProfileRow(faction_entity_id=held_group.id, kind=kind, home_entity_id=town.id, treasury=0, influence_over={}, cohort_share={}, locked=[])
        )
    await ctx.session.flush()

    async def eligible(_ctx: TickContext, _community: object) -> list[FactionKind]:
        return [FactionKind.MERCHANT_GUILD]

    founded: list[FactionKind] = []

    async def found(_ctx: TickContext, _community: object, kind: FactionKind) -> None:
        founded.append(kind)

    async def certain(*_args: object, **_kwargs: object) -> float:
        return 1.0

    monkeypatch.setattr(factions, "eligible_kinds", eligible)
    monkeypatch.setattr(factions, "found_faction", found)
    monkeypatch.setattr(factions, "canon", lambda *_args, **_kwargs: _towns(town))
    for name in ("faction_drive", "founding_factor", "stress_factor"):
        monkeypatch.setattr(factions, name, certain)
    sure = await manual_context(ctx.session, "found", tuned_rules(factions={"faction_chance": 100, "faction_min_population": 1}))
    await factions.found_factions(sure)
    assert founded == [FactionKind.MERCHANT_GUILD]


async def _towns(town: object) -> list[object]:
    return [town]


async def test_a_route_that_carried_goods_this_epoch_draws_a_bill(ctx: TickContext, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    first = await settlement(ctx.session, "Bankmouth", world, world.regions[0], population=6000)
    second = await settlement(ctx.session, "Ledgerford", world, world.regions[1], population=5000)
    road = await entity(ctx.session, "The Ledger Road", EntityType.TRADE_ROUTE, TradeRouteStats(), world_id=world.world.id)
    ctx.session.add(
        TradeRouteProfileRow(
            route_entity_id=road.id,
            first_market_id=first.id,
            second_market_id=second.id,
            mode=next(iter(TradeMode)),
            status=next(iter(CARRYING_ROUTES)),
            length=3,
            founded_epoch=1,
            last_traffic_epoch=ctx.epoch,
        )
    )
    await ctx.session.flush()

    async def banking(*_args: object) -> bool:
        return True

    monkeypatch.setattr(exchange, "banking_between", banking)
    tally = exchange.ExchangeTally()
    await exchange.draw_bills(ctx, tally)
    assert tally.drawn == 1
    assert await ctx.session.scalar(select(BillOfExchangeRow).where(BillOfExchangeRow.from_entity_id == first.id)) is not None


async def test_a_community_that_holds_a_branch_level_but_no_knowledge_record_deepens_it(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Furrowby", world, world.regions[0], population=5000, prosperity=80)
    lore = await entity(ctx.session, "Lore of Sowing", EntityType.KNOWLEDGE, KnowledgeStats(level=1, spread=20), world_id=world.world.id)
    lore.knowledge_branch = KnowledgeBranch.AGRICULTURE
    ctx.session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.AGRICULTURE, level=1, progress=0))
    await ctx.session.flush()
    sure = await manual_context(ctx.session, "deepen", tuned_rules(knowledge={"deepen_chance": 100}, research={"progress_pct": 500}))
    assert await knowledge_levels.deepen_round(sure, await knowledge_levels.KnowledgeScene.load(sure)) == 1
    row = await ctx.session.get(HolderLevelRow, (town.id, KnowledgeBranch.AGRICULTURE))
    assert row is not None and row.level == 2


async def test_a_gifted_mortal_studies_the_magic_its_town_teaches(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Runeward", world, world.regions[0], population=4000)
    ctx.session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.MAGIC, level=1, progress=0))
    student = await mortal(ctx.session, "Ilse", world, town.id, intellect=90)
    await ctx.session.flush()
    await wizards(ctx)
    assert await spellcraft(ctx.session, student.id) > 0


async def test_a_world_that_already_has_a_species_still_grows_native_life_and_plants(world: CoreWorld, session: AsyncSession) -> None:
    await entity(session, "Old Grazers", EntityType.SPECIES, SpeciesStats(), world_id=world.world.id, location_id=world.regions[0].id)
    rules = tuned_rules(
        deep_world={"native_species_chance": 100, "native_plant_share_pct": 100, "native_people_chance": 0},
        deep_life={"life_min_fertility": 0},
        life_classes={"species_complexity": 0},
    )
    ctx = await manual_context(session, "life", rules)
    before = len(await canon(session, [EntityType.SPECIES], world.world.id))
    await life_seed(ctx)
    grown = await canon(session, [EntityType.SPECIES], world.world.id)
    assert len(grown) > before
    fresh = [species for species in grown if species.name.startswith("Plants of ")]
    profiles = [await session.get(SpeciesProfileRow, species.id) for species in fresh]
    assert fresh and all(profile is not None and profile.species_class is SpeciesClass.PLANT for profile in profiles)


async def test_a_system_cut_short_by_the_epoch_budget_weighs_each_year_for_the_years_it_lost(ctx: TickContext) -> None:
    environment = ctx.environment
    full = world_years(environment, 1, "first")
    assert full and all(year.weight == 1.0 for year in full)
    environment.stats.count(SUB_STEPS_USED, environment.rules.engine_budget.max_sub_steps_per_epoch)
    starved = world_years(environment, 1, "late")
    assert len(starved) == 1 and starved[0].weight == len(full)


async def test_a_scholar_who_cannot_found_a_creed_leaves_the_chance_to_the_next(
    world: CoreWorld, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = await settlement(session, "Lyceum", world, world.regions[0])
    first = await mortal(session, "Mira", world, town.id, intellect=95)
    second = await mortal(session, "Noor", world, town.id, intellect=95)
    tried: list[int] = []

    async def found(_ctx: TickContext, founder: EntityRow) -> EntityRow | None:
        tried.append(founder.id)
        return founder if founder.id == second.id else None

    monkeypatch.setattr(ideology, "found", found)
    ctx = await manual_context(session, "creed", tuned_rules(ideologies={"emergence_chance": 100}))
    assert await ideology.emerge(ctx) is second
    assert tried == [first.id, second.id]


async def test_a_town_on_a_land_at_its_starting_density_can_come_to_know_the_source(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Wellmouth", world, world.regions[0])
    well = PowerSourceRow(name="Deep Well", drawn_from=SourceLocus.PLACE, renewal=SourceRenewal.REST, locked=[])
    session.add(well)
    await session.flush()
    start = ctx.rules.power_sources.start_density
    session.add(SourceDensityRow(region_entity_id=world.regions[0].id, source_id=well.id, density=start, base_density=start, locked=[]))
    await session.flush()
    sure = await manual_context(session, "know", tuned_rules(power_sources={"discovery_chance": 100}))
    assert await keep_knowledge(sure) >= 1
    known = await session.scalar(select(PowerSourceKnowledgeRow).where(PowerSourceKnowledgeRow.holder_node_id == town.id))
    assert known is not None and known.source_id == well.id


async def test_a_mortal_famed_in_its_own_record_counts_that_renown_for_quests(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Fameholt", world, world.regions[0])
    hero = await mortal(session, "Rhea", world, town.id)
    session.add(MortalProfileRow(entity_id=hero.id, renown=55, locked=[]))
    await session.flush()
    assert await renown_of(ctx, hero.id) == 55


async def test_a_mortal_whose_purse_moves_first_is_still_born_with_its_standing(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Purseford", world, world.regions[0])
    lord = await mortal(session, "Sava", world, town.id)
    lord.mortal_role = MortalRole.RULER
    lord.importance = 40
    await session.flush()
    await shift_points(session, lord, 1)
    profile = await session.get(MortalProfileRow, lord.id)
    expected = role_status(ctx.rules, MortalRole.RULER) * ctx.rules.standing.wealth_status_pct // 100
    assert profile is not None and profile.renown == 40 and profile.wealth >= expected


async def test_a_gifted_mortal_studies_the_magic_its_people_keeps(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Plainwell", world, world.regions[0], population=4000)
    folk = await entity(session, "Lorekeepers", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    await BondRepository(session).connect(BondDraft(folk.id, town.id, BondKind.LIVES_IN, 1, role=BondRole.HOMELAND))
    session.add(HolderLevelRow(holder_entity_id=folk.id, branch=KnowledgeBranch.MAGIC, level=1, progress=0))
    student = await mortal(session, "Tamsin", world, town.id, intellect=90)
    await session.flush()
    await wizards(ctx)
    assert await spellcraft(session, student.id) > 0


async def test_a_merchant_house_at_the_far_end_of_a_route_buys_into_the_making_at_the_near_end(ctx: TickContext, world: CoreWorld) -> None:
    maker = await settlement(ctx.session, "Loomstead", world, world.regions[0], population=3000)
    market = await settlement(ctx.session, "Bayward", world, world.regions[1], population=3000)
    road = await entity(ctx.session, "The Loom Road", EntityType.TRADE_ROUTE, TradeRouteStats(), world_id=world.world.id)
    house = await entity(ctx.session, "Bayward House", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=market.id)
    house.engine_kind = EngineKind.MERCHANT_GUILD
    ctx.session.add_all(
        [
            TradeRouteProfileRow(
                route_entity_id=road.id,
                first_market_id=maker.id,
                second_market_id=market.id,
                mode=next(iter(TradeMode)),
                status=next(iter(CARRYING_ROUTES)),
                length=3,
                founded_epoch=1,
                last_traffic_epoch=ctx.epoch,
            ),
            ProductionRunRow(epoch=ctx.epoch - 1, community_entity_id=maker.id, step="weave", output=CommodityKind.CLOTH, quantity=30, quality=50),
        ]
    )
    await ctx.session.flush()
    sure = await manual_context(ctx.session, "chains", tuned_rules(putting_out={"chain_chance": 100}))
    await buy_in(sure, PuttingOutTally())
    assert await ctx.session.get(ChainHoldingRow, (house.id, maker.id, CommodityKind.CLOTH)) is not None


async def test_a_way_a_mortal_devises_is_kept_by_its_town(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Kilnmouth", world, world.regions[0], population=3000)
    maker = await mortal(session, "Ondra", world, town.id)
    kind = await create_kind(ctx, CustomCatalog.TECHNIQUE, next(iter(Technique)).value, "Slow Kiln Working", params={}, world_id=world.world.id)
    await hold_devised(ctx, maker, kind)
    assert await session.get(HolderCustomTechniqueRow, (town.id, kind.id)) is not None


async def test_a_town_learns_from_its_trade_partner_what_the_partner_already_knows_and_no_more(ctx: TickContext, world: CoreWorld) -> None:
    pupil = await settlement(ctx.session, "Lowford", world, world.regions[0], population=3000, prosperity=10)
    teacher = await settlement(ctx.session, "Highford", world, world.regions[1], population=3000, prosperity=10)
    lore = await entity(ctx.session, "Lore of Tallies", EntityType.KNOWLEDGE, KnowledgeStats(level=3, spread=20), world_id=world.world.id)
    lore.knowledge_branch = KnowledgeBranch.TRADE
    ctx.session.add_all(
        [
            HolderLevelRow(holder_entity_id=pupil.id, branch=KnowledgeBranch.TRADE, level=1, progress=0),
            HolderLevelRow(holder_entity_id=teacher.id, branch=KnowledgeBranch.TRADE, level=2, progress=0),
        ]
    )
    await link(ctx.session, pupil.id, teacher.id, BondKind.TRADES_WITH)
    sure = await manual_context(ctx.session, "learn", tuned_rules(knowledge={"learn_from_pct": 100}))
    assert await knowledge_levels.learn_from_partners(sure, await knowledge_levels.KnowledgeScene.load(sure)) == 1
    assert await knowledge_levels.learn_from_partners(sure, await knowledge_levels.KnowledgeScene.load(sure)) == 0
    row = await ctx.session.get(HolderLevelRow, (pupil.id, KnowledgeBranch.TRADE))
    assert row is not None and row.level == 2
    told = await ctx.session.scalar(select(IncidentRow).where(IncidentRow.kind == "knowledge.learned"))
    assert told is not None


async def test_a_learned_town_deepens_several_branches_in_one_epoch(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Twofold", world, world.regions[0], population=5000, prosperity=80)
    for name, branch in (("Lore of Furrows", KnowledgeBranch.AGRICULTURE), ("Lore of Barter", KnowledgeBranch.TRADE)):
        lore = await entity(ctx.session, name, EntityType.KNOWLEDGE, KnowledgeStats(level=1, spread=20), world_id=world.world.id)
        lore.knowledge_branch = branch
        ctx.session.add(HolderLevelRow(holder_entity_id=town.id, branch=branch, level=1, progress=0))
    await ctx.session.flush()
    sure = await manual_context(ctx.session, "deepen", tuned_rules(knowledge={"deepen_chance": 100, "deepen_fields": 2}, research={"progress_pct": 500}))
    assert await knowledge_levels.deepen_round(sure, await knowledge_levels.KnowledgeScene.load(sure)) == 2


async def test_a_poor_town_still_deepens_its_knowledge_only_more_slowly(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Leanfold", world, world.regions[0], population=3000, prosperity=10)
    lore = await entity(ctx.session, "Lore of Furrows", EntityType.KNOWLEDGE, KnowledgeStats(level=1, spread=20), world_id=world.world.id)
    lore.knowledge_branch = KnowledgeBranch.AGRICULTURE
    row = HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.AGRICULTURE, level=1, progress=0)
    ctx.session.add(row)
    await ctx.session.flush()
    sure = await manual_context(ctx.session, "deepen", tuned_rules(knowledge={"deepen_chance": 70, "deepen_fields": 1}))
    await knowledge_levels.deepen_round(sure, await knowledge_levels.KnowledgeScene.load(sure))
    assert 0 < row.progress < 70


async def test_one_epoch_of_study_makes_an_able_student_a_wizard(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Starwell", world, world.regions[0], population=4000)
    session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.MAGIC, level=1, progress=0))
    student = await mortal(session, "Ilvi", world, town.id, intellect=70)
    await session.flush()
    await wizards(ctx)
    assert await spellcraft(session, student.id) >= ctx.rules.rites.wizard_skill


async def test_a_tie_counts_for_both_its_ends(ctx: TickContext, world: CoreWorld) -> None:
    first = await settlement(ctx.session, "Eastmarket", world, world.regions[0])
    second = await settlement(ctx.session, "Westmarket", world, world.regions[1])
    await link(ctx.session, first.id, second.id, BondKind.TRADES_WITH)
    found = await partners_of(ctx.session, [BondKind.TRADES_WITH], [first.id, second.id])
    assert found == {first.id: {second.id}, second.id: {first.id}}


async def test_a_town_that_holds_knowledge_rises_to_a_city(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Lettermere", world, world.regions[0])
    set_stats(town, population=ctx.rules.civilization.city_state_population)
    scene = await TierScene.load(ctx.session, ctx.rules)
    assert compute_tier(scene, scene.entities[town.id], [scene.entities[town.id]]) is CivilizationTier.TRIBE
    ctx.session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.WRITING, level=1))
    await ctx.session.flush()
    scene = await TierScene.load(ctx.session, ctx.rules)
    assert compute_tier(scene, scene.entities[town.id], [scene.entities[town.id]]) is CivilizationTier.CITY_STATE


async def test_a_victorious_commander_is_known_for_strategy_and_so_walks_a_war_god_s_path(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Winhold", world, world.regions[0])
    commander = await mortal(ctx.session, "Tarse", world, town.id)
    await hail_victor(ctx, town, commander.id)
    skills = set(await ctx.session.scalars(select(ReputationRow.skill).where(ReputationRow.subject_node_id == commander.id)))
    assert SkillKind.STRATEGY in skills and SKILL_DOMAINS[SkillKind.STRATEGY]


async def test_a_region_s_communities_are_its_towns_and_peoples_not_their_bodies(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Crossford", world, world.regions[0], population=900)
    body = await entity(ctx.session, "Crossford Brotherhood", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=town.id)
    atlas = await RegionAtlas.load(ctx.session)
    found = atlas.communities_in(world.regions[0].id)
    assert town.id in found and body.id not in found


async def test_an_elder_of_a_short_lived_people_writes_a_will(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Briefhold", world, world.regions[0])
    elder = await mortal(ctx.session, "Tesk", world, town.id, age=18, lifespan=22)
    heir = await mortal(ctx.session, "Tesk the Younger", world, town.id, age=2, lifespan=22)
    await link(ctx.session, elder.id, heir.id, BondKind.PARENT_OF)
    assert life_years(ctx.rules, elder, ctx.rules.inheritance.will_age) < 18 < ctx.rules.inheritance.will_age
    sure = await manual_context(ctx.session, "wills", tuned_rules(inheritance={"will_pct": 100}))
    assert await write_wills(sure) == 1


async def test_a_mortal_out_in_the_wilds_keeps_the_people_of_its_kin(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Kinhold", world, world.regions[0])
    await bond(ctx.session, town.id, world.people.id, BondKind.DESCENDS_FROM)
    parent = await mortal(ctx.session, "Avel", world, town.id, age=40)
    wanderer = await mortal(ctx.session, "Avel the Younger", world, world.regions[1].id, age=20)
    await link(ctx.session, parent.id, wanderer.id, BondKind.PARENT_OF)
    found = await people_of(ctx.session, wanderer)
    assert found is not None and found.id == world.people.id


async def test_an_elder_fated_to_die_this_epoch_writes_a_will_first(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Lastword", world, world.regions[0])
    elder = await mortal(ctx.session, "Ovar", world, town.id, age=70, lifespan=70)
    heir = await mortal(ctx.session, "Ovar the Younger", world, town.id, age=30, lifespan=70)
    await link(ctx.session, elder.id, heir.id, BondKind.PARENT_OF)
    base = await manual_context(ctx.session, "survey", tuned_rules(inheritance={"will_pct": 100}))
    survey = TickContext(replace(base.environment, aging=AgingState()), ctx.session, "survey")
    elder.birth_epoch = heir.birth_epoch = survey.epoch - 1
    await mortal_survey(survey)
    assert elder.status is EntityStatus.DEAD
    assert await ctx.session.scalar(select(WillRow.id).where(WillRow.testator_node_id == elder.id)) is not None


async def test_a_community_deepens_by_its_own_level_a_top_record_and_a_branch_it_holds_without_knowing_its_record(
    ctx: TickContext, world: CoreWorld
) -> None:
    town = await settlement(ctx.session, "Inkby", world, world.regions[0], population=5000, prosperity=80)
    script = await entity(ctx.session, "Lore of Letters", EntityType.KNOWLEDGE, KnowledgeStats(level=10, spread=20), world_id=world.world.id)
    script.knowledge_branch = KnowledgeBranch.WRITING
    ledger = await entity(ctx.session, "Lore of Ledgers", EntityType.KNOWLEDGE, KnowledgeStats(level=1, spread=20), world_id=world.world.id)
    ledger.knowledge_branch = KnowledgeBranch.TRADE
    ctx.session.add_all(
        [
            HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.WRITING, level=1, progress=0),
            HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.TRADE, level=1, progress=0),
            BondRow(source_node_id=town.id, target_node_id=script.id, kind=BondKind.KNOWS, state=BondState.ACTIVE, epoch=1),
        ]
    )
    await ctx.session.flush()
    sure = await manual_context(ctx.session, "deepen", tuned_rules(knowledge={"deepen_chance": 100, "deepen_fields": 5}, research={"progress_pct": 500}))
    assert await knowledge_levels.deepen_round(sure, await knowledge_levels.KnowledgeScene.load(sure)) == 2
    levels = {row.branch: row.level for row in await ctx.session.scalars(select(HolderLevelRow).where(HolderLevelRow.holder_entity_id == town.id))}
    assert levels[KnowledgeBranch.WRITING] == 2 and levels[KnowledgeBranch.TRADE] == 2
