from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.bonds import BondRepository
from aerona.db.repositories.entities import EntityRepository
from aerona.db.repositories.sons import SonRepository
from aerona.db.repositories.worlds import WorldRepository
from aerona.db.tables.culture import CastingRow
from aerona.db.tables.demography import PeopleBiologyRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.lore import ChronicleRow
from aerona.db.tables.warfare import WarRow, WarSideRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.culture import Technique
from aerona.domain.enums.domain import Domain
from aerona.domain.enums.economy import CommodityKind, GoodsFlow
from aerona.domain.enums.entity import EngineKind, EntityFlag, EntityStatus, EntityType, MortalRole
from aerona.domain.enums.environment import TemperatureBand
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.mind import SkillKind, SkillSource
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.enums.war import WarCause, WarEnding, WarSide, WarStatus
from aerona.domain.models.entity_stats import EventStats, SettlementStats
from aerona.engine.body.customs import people_of_community
from aerona.engine.demography.folk_homes import bind_folk
from aerona.engine.economy.stocks import goods_of
from aerona.engine.factions.mage_orders import OrderTally, found_laws
from aerona.engine.lore.control import set_technique
from aerona.engine.mind.book import set_skill
from aerona.engine.mortal.raising import BirthPlan, born_mortal
from aerona.engine.phases.births import villages
from aerona.engine.phases.doom import doom_clock, doom_items
from aerona.engine.phases.factions import eligible_kinds, factions, found_faction
from aerona.engine.phases.magic import wizards
from aerona.engine.phases.world_age import world_age
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.ledger import DoomItem
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.naming import Namer
from aerona.engine.primitives.queries import active_bonds, has_flag
from aerona.engine.primitives.stats import set_stats, stat
from aerona.engine.recording.scope import phase_moment
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, add_empty_world, add_flag, bond, entity, knowledge, mortal, settlement, son_draft, tuned_rules
from tests.engine.warfare.factories import society as seed_society

WIZARD_TOWNS = 8


async def keys(session: AsyncSession) -> list[str | None]:
    return list(await session.scalars(select(ChronicleRow.template_key).order_by(ChronicleRow.id)))


async def count_settlements(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(EntityRow).where(EntityRow.entity_type == EntityType.SETTLEMENT)) or 0)


async def test_crowded_people_resettle_a_ruin_instead_of_founding_a_village(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "villages", tuned_rules(deep_life={"first_village_chance": 100}))
    ruin = await settlement(session, "Ashen Hold", world, world.regions[0], population=50)
    await EntityRepository(session).set_status(ruin, EntityStatus.DEAD, 2, "burned")
    await add_flag(session, ruin.id, EntityFlag.RUIN)
    before = await count_settlements(session)
    await villages(ctx, await RegionAtlas.load(session), Namer(session, ctx.rules))
    assert ruin.status is EntityStatus.CANON
    assert await has_flag(session, ruin.id, EntityFlag.REBUILT)
    assert not await has_flag(session, ruin.id, EntityFlag.RUIN)
    assert await count_settlements(session) == before
    assert await BondRepository(session).exists_between(ruin.id, world.people.id, BondKind.DESCENDS_FROM)
    recorded = await keys(session)
    assert "births.village_ruin" in recorded and "births.village" not in recorded


async def test_crowded_people_found_a_village_when_no_ruin_stands(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "villages", tuned_rules(deep_life={"first_village_chance": 100}))
    before = await count_settlements(session)
    await villages(ctx, await RegionAtlas.load(session), Namer(session, ctx.rules))
    assert await count_settlements(session) == before + 1
    assert "births.village" in await keys(session)


async def test_a_crowded_people_founds_several_villages_in_an_epoch_but_no_more_than_its_years_allow(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "villages", tuned_rules(deep_life={"first_village_chance": 100, "extra_village_chance": 100}))
    set_stats(world.people, population=90000)
    before = await count_settlements(session)
    await villages(ctx, await RegionAtlas.load(session), Namer(session, ctx.rules))
    assert await count_settlements(session) == before + 1
    room = -(-(stat(world.people, "population") or 0) // ctx.rules.deep_world.people_per_village) - 1
    allowed = ctx.rules.deep_life.years_per_epoch // ctx.rules.deep_life.village_years
    assert room > allowed > 1
    await villages(ctx, await RegionAtlas.load(session), Namer(session, ctx.rules))
    assert await count_settlements(session) - before == 1 + allowed


async def faction_town(session: AsyncSession, world: CoreWorld, **shares: float) -> EntityRow:
    town = await settlement(session, "Marketholm", world, world.regions[1], population=3000, prosperity=70)
    await seed_society(session, town.id, warrior=shares.get("warrior", 1.0), merchant=shares.get("merchant", 1.0), priest=shares.get("priest", 1.0))
    return town


async def test_merchant_guild_needs_trade_prosperity_and_merchants(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(factions={"faction_chance": 100, "faction_min_population": 100, "faction_cap": 10})
    ctx = await manual_context(session, "guild", rules)
    town = await faction_town(session, world, merchant=25.0)
    assert FactionKind.MERCHANT_GUILD not in await eligible_kinds(ctx, town)
    partner = await settlement(session, "Saltgate", world, world.regions[3])
    await bond(session, town.id, partner.id, BondKind.TRADES_WITH)
    assert FactionKind.MERCHANT_GUILD in await eligible_kinds(ctx, town)
    await factions(ctx)
    guild = await session.scalar(select(EntityRow).where(EntityRow.entity_type == EntityType.FACTION, EntityRow.affiliated_entity_id == town.id))
    assert guild is not None and guild.engine_kind is EngineKind.MERCHANT_GUILD and guild.affiliated_entity_id == town.id
    assert "faction.founded" in await keys(session)
    assert FactionKind.MERCHANT_GUILD not in await eligible_kinds(ctx, town)


async def test_merchant_guild_is_refused_to_a_poor_town(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "guild", tuned_rules())
    town = await faction_town(session, world, merchant=25.0)
    partner = await settlement(session, "Saltgate", world, world.regions[3])
    await bond(session, town.id, partner.id, BondKind.TRADES_WITH)
    town.stats = town.stats.model_copy(update={"prosperity": ctx.rules.factions.guild_min_prosperity - 1})
    assert FactionKind.MERCHANT_GUILD not in await eligible_kinds(ctx, town)


async def test_priests_council_needs_priests_and_a_god(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(factions={"faction_chance": 100, "faction_min_population": 100, "faction_cap": 10})
    ctx = await manual_context(session, "council", rules)
    town = await faction_town(session, world, priest=25.0)
    assert FactionKind.PRIESTHOOD not in await eligible_kinds(ctx, town)
    await bond(session, town.id, world.son.id, BondKind.WORSHIPS)
    assert FactionKind.PRIESTHOOD in await eligible_kinds(ctx, town)
    await found_faction(ctx, town, FactionKind.PRIESTHOOD)
    council = await session.scalar(select(EntityRow).where(EntityRow.entity_type == EntityType.FACTION, EntityRow.affiliated_entity_id == town.id))
    assert council is not None and council.engine_kind is EngineKind.PRIESTS_COUNCIL
    assert await BondRepository(session).exists_between(council.id, world.son.id, BondKind.WORSHIPS)
    assert "faction.founded" in await keys(session)


async def test_wizard_wards_a_home_with_protection_or_plenty(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Brookhold", world, world.regions[0], defense=30)
    mage = await mortal(session, "Vesna", world, town.id, intellect=90)
    lore = await knowledge(session, world, "Ember Lore", KnowledgeBranch.MAGIC)
    await bond(session, mage.id, lore.id, BondKind.KNOWS)
    mason = await SonRepository(session).create(son_draft("Halden", world.world.id, (Domain.STONE, Domain.EARTH)))
    await bond(session, mage.id, mason.id, BondKind.WORSHIPS)
    await set_skill(session, mage.id, SkillKind.SPELLCRAFT, Rules().rites.wizard_skill, epoch=1, source=SkillSource.PLAYER)
    set_stats(world.regions[0], magic=90)
    quiet = {"invention_chance": 100}
    protect = await manual_context(
        session,
        "ward",
        tuned_rules(
            world_engine={"sorcerer_act_chance": 100, "sorcerer_curse_chance": 0},
            world_effects={"sorcerer_protect_chance": 100},
            rites=quiet,
            backlash={"per_power_pct": 0},
        ),
    )
    await set_technique(protect, town.id, Technique.WARDING, held=True, secret=False)
    await goods_of(session, protect.epoch).add(town.id, CommodityKind.MAGICAL_REAGENTS, 40, GoodsFlow.PLAYER)
    await wizards(protect)
    assert await has_flag(session, town.id, EntityFlag.PROTECTED)
    assert stat(town, "defense") == 30 + protect.rules.intervention_effects.protection_defense_gain
    assert "magic.rite" in await keys(session)
    plenty = await manual_context(
        session,
        "plenty",
        tuned_rules(
            world_engine={"sorcerer_act_chance": 100, "sorcerer_curse_chance": 0},
            world_effects={"sorcerer_protect_chance": 0},
            rites=quiet,
            backlash={"per_power_pct": 0},
        ),
    )
    await wizards(plenty)
    effects = list(await session.scalars(select(CastingRow.effect).where(CastingRow.caster_entity_id == mage.id).order_by(CastingRow.id)))
    assert effects == ["blessed Brookhold; warded Brookhold", "blessed the fields of Brookhold"]


async def test_doom_clock_chronicles_the_first_and_final_omens(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(
        apocalypse={"cursed": 50, "cursed_cap": 1000, "peace": 0, "faith_cap": 0, "warning_1_pct": 10, "warning_2_pct": 20}, balance={"apocalypse_speed": 100}
    )
    ctx = await manual_context(session, "doom", rules)
    await add_flag(session, world.people.id, EntityFlag.CURSED)
    world.cosmos.doom_clock = 0
    await doom_clock(ctx)
    recorded = await keys(session)
    assert world.cosmos.doom_clock > 0
    assert "doom.omen_first" in recorded and "doom.omen_final" in recorded


async def test_a_crowd_of_cursed_things_advances_the_clock_no_further_than_the_cap_of_each_world(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(apocalypse={"cursed": 50, "cursed_cap": 3, "peace": 0, "faith_cap": 0, "godless": 0, "restless_spirit": 0, "hostility_divisor": 100})
    ctx = await manual_context(session, "doom", rules)
    await add_flag(session, world.people.id, EntityFlag.CURSED)
    for region in world.regions:
        await add_flag(session, region.id, EntityFlag.CURSED)
    items = await doom_items(ctx, await world_age(ctx, ctx.epoch + 1))
    worlds = len(await WorldRepository(session).reachable_worlds())
    assert items[DoomItem.CURSED] == 3 * max(1, worlds)


async def test_doom_clock_omen_is_silent_below_the_warning_point(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(apocalypse={"cursed": 0, "peace": 0, "faith_cap": 0, "godless": 0, "warning_1_pct": 50, "warning_2_pct": 80})
    ctx = await manual_context(session, "doom", rules)
    world.cosmos.doom_clock = 0
    await doom_clock(ctx)
    assert not any(key and key.startswith("doom.omen") for key in await keys(session))


async def test_veterans_home_from_a_war_found_a_free_company(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "veterans", tuned_rules(factions={"faction_min_population": 100}))
    town = await faction_town(session, world, warrior=8.0)
    assert FactionKind.MERCENARY_COMPANY not in await eligible_kinds(ctx, town)
    event = await entity(session, "The Ford War", EntityType.EVENT, EventStats(), world_id=world.world.id)
    fought = WarRow(
        event_entity_id=event.id,
        world_id=world.world.id,
        status=WarStatus.ENDED,
        cause=WarCause.HOSTILITY,
        started_epoch=ctx.epoch - 1,
        ended_epoch=ctx.epoch - 1,
        ending=WarEnding.EXHAUSTION,
    )
    session.add(fought)
    await session.flush()
    session.add(WarSideRow(war_id=fought.id, entity_id=town.id, side=WarSide.DEFENDER, joined_epoch=ctx.epoch - 1, left_epoch=ctx.epoch - 1))
    await session.flush()
    assert FactionKind.MERCENARY_COMPANY in await eligible_kinds(ctx, town)


async def test_wizards_living_in_a_town_found_a_mage_order_that_keeps_laws(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "mages", tuned_rules(factions={"faction_min_population": 100}))
    town = await faction_town(session, world)
    first = await mortal(session, "Orla", world, town.id)
    assert FactionKind.MAGE_ORDER not in await eligible_kinds(ctx, town)
    second = await mortal(session, "Tamsin", world, town.id)
    for wizard in (first, second):
        await add_flag(session, wizard.id, EntityFlag.WIZARD)
    assert FactionKind.MAGE_ORDER in await eligible_kinds(ctx, town)
    order = await found_faction(ctx, town, FactionKind.MAGE_ORDER)
    assert await found_laws(ctx, order, OrderTally())


async def test_an_interworld_federation_counts_its_town_and_its_partners_beyond_the_world_as_members(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "federation", tuned_rules(factions={"faction_min_population": 100}))
    town = await faction_town(session, world)
    other, regions = await add_empty_world(session, "Farshore")
    beyond = await entity(session, "Farshore Port", EntityType.SETTLEMENT, SettlementStats(population=900), world_id=other.id, location_id=regions[0].id)
    await bond(session, town.id, beyond.id, BondKind.TRADES_WITH)
    assert FactionKind.INTERWORLD_FEDERATION in await eligible_kinds(ctx, town)
    federation = await found_faction(ctx, town, FactionKind.INTERWORLD_FEDERATION)
    members = {bond.source_node_id for bond in await active_bonds(session, [BondKind.MEMBER_OF], targets=[federation.id])}
    assert members == {town.id, beyond.id}


async def test_a_settlement_founded_without_a_folk_descends_from_the_people_of_its_land(session: AsyncSession, world: CoreWorld) -> None:
    hold = await entity(
        session, "Unclaimed Hold", EntityType.SETTLEMENT, SettlementStats(population=400), world_id=world.world.id, location_id=world.people.location_id
    )
    assert await people_of_community(session, hold) is None
    assert await bind_folk(session, hold, 1) is not None
    folk = await people_of_community(session, hold)
    assert folk is not None and folk.id == world.people.id
    assert await bind_folk(session, hold, 1) is None


async def test_a_mortal_born_of_a_people_lives_in_its_largest_town(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "born")
    small = await settlement(session, "Small Hearth", world, world.regions[0])
    large = await settlement(session, "Great Hearth", world, world.regions[0])
    small.stats = small.stats.model_copy(update={"population": 100})
    large.stats = large.stats.model_copy(update={"population": 5000})
    for town in (small, large):
        await bond(session, town.id, world.people.id, BondKind.DESCENDS_FROM)
    born = await born_mortal(ctx, world.people, BirthPlan(name="Hearth Child", subtype="commoner", role=MortalRole.COMMONER, body="Born among the folk."))
    assert born.location_id == large.id


async def test_one_the_world_raises_is_never_older_than_the_world_it_rises_in(session: AsyncSession, world: CoreWorld) -> None:
    world.cosmos.epoch = 1
    ctx = await manual_context(session, "born")
    young = await born_mortal(ctx, world.people, BirthPlan(name="First Child", subtype="commoner", role=MortalRole.COMMONER, body="Born among the folk."))
    assert (stat(young, "age") or 0) <= phase_moment(ctx.environment).year


async def test_one_the_world_raises_is_never_older_than_the_life_its_genome_gives(session: AsyncSession, world: CoreWorld) -> None:
    world.cosmos.epoch = 4
    ctx = await manual_context(session, "born")
    table = ctx.rules.deep_life
    share = (table.birth_age_min_pct + table.birth_age_range_pct) / 100
    for index in range(12):
        plan = BirthPlan(name=f"Folk Child {index}", subtype="commoner", role=MortalRole.COMMONER, body="Born among the folk.")
        raised = await born_mortal(ctx, world.people, plan)
        assert (stat(raised, "age") or 0) <= round((stat(raised, "lifespan") or 0) * share) + 1


async def test_most_wizards_of_magic_towns_work_a_rite_within_the_epoch(session: AsyncSession, world: CoreWorld) -> None:
    lore = await knowledge(session, world, "Deep Lore", KnowledgeBranch.MAGIC)
    mason = await SonRepository(session).create(son_draft("Orrin", world.world.id, (Domain.STONE, Domain.EARTH)))
    set_stats(world.regions[0], magic=90)
    for index in range(WIZARD_TOWNS):
        town = await settlement(session, f"Spellford {index}", world, world.regions[0], defense=30)
        mage = await mortal(session, f"Mage {index}", world, town.id, intellect=90)
        await bond(session, mage.id, lore.id, BondKind.KNOWS)
        await bond(session, mage.id, mason.id, BondKind.WORSHIPS)
        await set_skill(session, mage.id, SkillKind.SPELLCRAFT, Rules().rites.wizard_skill, epoch=1, source=SkillSource.PLAYER)
    ctx = await manual_context(
        session, "spells", tuned_rules(world_engine={"sorcerer_curse_chance": 0}, world_effects={"sorcerer_protect_chance": 100}, backlash={"per_power_pct": 0})
    )
    await wizards(ctx)
    worked = list(await session.scalars(select(CastingRow.caster_entity_id).distinct()))
    assert len(worked) * 2 >= WIZARD_TOWNS


async def test_one_raised_in_their_prime_by_a_folk_slow_to_grow_is_never_older_than_their_own_span(session: AsyncSession, world: CoreWorld) -> None:
    world.cosmos.epoch = 5
    session.add(
        PeopleBiologyRow(
            people_entity_id=world.people.id,
            maturity_years=40,
            adult_years=20,
            elder_years=10,
            fertility_pct=50,
            acclimatised=next(iter(TemperatureBand)),
            staple=CommodityKind.GRAIN,
            locked=[],
        )
    )
    await session.flush()
    ctx = await manual_context(session, "prime")
    for index in range(8):
        plan = BirthPlan(name=f"Elder Clerk {index}", subtype="official", role=MortalRole.OFFICER, body="Rose to serve.", in_prime=True)
        official = await born_mortal(ctx, world.people, plan)
        assert (stat(official, "age") or 0) < (stat(official, "lifespan") or 0)
