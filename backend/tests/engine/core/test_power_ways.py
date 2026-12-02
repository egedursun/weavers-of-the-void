from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.faith import CultTenetRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.db.tables.powers import (
    MagicSystemGrammarRow,
    MagicSystemLinkRow,
    MagicSystemRow,
    MagicSystemSourceRow,
    PowerRestrictionRow,
    PowerSourceInteractionRow,
    PowerSourceKnowledgeRow,
    PowerSourceRow,
    SourceDensityRow,
    SourceLawRow,
    SourceStanceRow,
    SourceTideRow,
    SystemRestrictionRow,
)
from aerona.domain.enums.culture import MagicSource
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.enums.powers import (
    GiftedStance,
    PowerState,
    PowerStructure,
    RestrictionKind,
    SourceLawLevel,
    SourceLocus,
    SourceRelation,
    SourceRenewal,
    SystemRelation,
    TideCycle,
)
from aerona.domain.models.entity_stats import CultStats, PolityStats
from aerona.engine.powers.backfill import built_in_source
from aerona.engine.powers.phase import keep_powers
from aerona.engine.powers.sources import density_row
from aerona.engine.powers.systems import keep_systems
from aerona.engine.powers.use import restriction_factor, source_refused
from aerona.engine.powers.ways import keep_ways, take_bounds
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement
from tests.engine.core.test_minds_w44 import at
from tests.engine.core.test_powers_w45 import power_for

GIFTED_MANY = 12


async def test_two_systems_that_draw_on_a_common_source_are_joined_by_their_root_once(session: AsyncSession, world: CoreWorld) -> None:
    ley = await built_in_source(session, MagicSource.LEY)
    systems = [
        MagicSystemRow(name=f"The way of {scope}", scope_node_id=scope, structure=next(iter(PowerStructure)), locked=[])
        for scope in (world.world.id, world.regions[0].id)
    ]
    session.add_all(systems)
    await session.flush()
    session.add_all(MagicSystemSourceRow(system_id=system.id, source_id=ley.id, locked=[]) for system in systems)
    await session.flush()
    await keep_systems(await at(session, 2))
    await keep_systems(await at(session, 3))
    links = list(await session.scalars(select(MagicSystemLinkRow)))
    assert [(link.first_system_id, link.second_system_id, link.relation) for link in links] == [(systems[0].id, systems[1].id, SystemRelation.SAME_ROOT)]


async def faithful_realm(session: AsyncSession, world: CoreWorld, tenet: TenetKind) -> tuple[int, int]:
    town = await settlement(session, f"Town of {tenet.value}", world, world.regions[0])
    cult = await entity(session, f"Faith of {tenet.value}", EntityType.CULT, CultStats(), world_id=world.world.id)
    realm = await entity(session, f"Realm of {tenet.value}", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add_all(
        [
            CultTenetRow(cult_entity_id=cult.id, tenet=tenet),
            PolityProfileRow(
                polity_entity_id=realm.id,
                government=next(iter(GovernmentKind)),
                decision_rule=next(iter(DecisionRule)),
                core_entity_id=town.id,
                capital_entity_id=town.id,
                state_religion_id=cult.id,
                legitimacy=50,
            ),
            PolityMemberRow(polity_entity_id=realm.id, member_entity_id=town.id),
        ]
    )
    await session.flush()
    return cult.id, realm.id


async def test_a_faith_takes_a_stance_on_every_source_and_its_realm_writes_that_stance_into_law(session: AsyncSession, world: CoreWorld) -> None:
    ley = await built_in_source(session, MagicSource.LEY)
    shunning, shunned_realm = await faithful_realm(session, world, TenetKind.ANTI_MAGIC)
    blessing, blessed_realm = await faithful_realm(session, world, TenetKind.SANCTIFIED_MAGIC)
    await keep_ways(await at(session, 2))
    stances = {(row.cult_entity_id, row.source_id): row.stance for row in await session.scalars(select(SourceStanceRow))}
    assert stances[(shunning, ley.id)] is GiftedStance.FORBIDDEN and stances[(blessing, ley.id)] is GiftedStance.SACRED
    laws = {(row.polity_entity_id, row.source_id): row.level for row in await session.scalars(select(SourceLawRow))}
    assert laws[(shunned_realm, ley.id)] is SourceLawLevel.BANNED and laws[(blessed_realm, ley.id)] is SourceLawLevel.FREE
    profile = await session.get(PolityProfileRow, shunned_realm)
    assert profile is not None and profile.core_entity_id is not None
    wielder = await mortal(session, "Lessa", world, profile.core_entity_id)
    assert await source_refused(await at(session, 2), wielder, ley) is not None


async def test_a_power_takes_the_bounds_of_its_source_when_it_wakes(session: AsyncSession, world: CoreWorld) -> None:
    soul = await built_in_source(session, MagicSource.SOUL)
    town = await settlement(session, "Wakewell", world, world.regions[0])
    holder = await mortal(session, "Rhun", world, town.id)
    power = power_for(holder.id, state=PowerState.EMERGING, source_id=soul.id)
    session.add(power)
    await session.flush()
    await take_bounds(await at(session, 2), power)
    kinds = set(await session.scalars(select(PowerRestrictionRow.kind).where(PowerRestrictionRow.power_id == power.id)))
    assert kinds == {RestrictionKind.MUST_TOUCH}


async def test_seasonal_sources_take_a_tide_and_sources_drawn_alike_from_one_land_contend(session: AsyncSession, world: CoreWorld) -> None:
    region = world.regions[0]
    sources = [
        PowerSourceRow(name=name, drawn_from=SourceLocus.PLACE, renewal=renewal, locked=[])
        for name, renewal in (("Tidewell", SourceRenewal.SEASON), ("Stillwell", SourceRenewal.TIME))
    ]
    session.add_all(sources)
    await session.flush()
    session.add_all(
        SourceDensityRow(region_entity_id=region.id, source_id=source.id, density=50, base_density=50, renewal_pct=10, depleted=False, locked=[])
        for source in sources
    )
    await session.flush()
    await keep_ways(await at(session, 2))
    tides = list(await session.scalars(select(SourceTideRow)))
    assert [(tide.source_id, tide.cycle) for tide in tides] == [(sources[0].id, TideCycle.SEASON)]
    found = list(await session.scalars(select(PowerSourceInteractionRow)))
    assert [(row.first_source_id, row.second_source_id, row.relation) for row in found] == [(sources[0].id, sources[1].id, SourceRelation.CONFLICTS)]


async def test_a_holder_who_wields_a_power_comes_to_know_its_source_and_teaches_the_town_where_it_is_used(session: AsyncSession, world: CoreWorld) -> None:
    blood = await built_in_source(session, MagicSource.BLOOD)
    town = await settlement(session, "Usewell", world, world.regions[0])
    holder = await mortal(session, "Tamsin", world, town.id)
    power = power_for(holder.id, state=PowerState.ACTIVE, source_id=blood.id)
    power.last_used_epoch = 1
    session.add(power)
    await session.flush()
    await keep_ways(await at(session, 2))
    knowers = set(await session.scalars(select(PowerSourceKnowledgeRow.holder_node_id).where(PowerSourceKnowledgeRow.source_id == blood.id)))
    assert knowers == {holder.id, town.id}


async def test_a_power_born_in_a_world_takes_its_place_in_that_world_s_way_and_the_way_learns_its_grammar(session: AsyncSession, world: CoreWorld) -> None:
    blood = await built_in_source(session, MagicSource.BLOOD)
    ley = await built_in_source(session, MagicSource.LEY)
    system = MagicSystemRow(name="The way here", scope_node_id=world.world.id, structure=next(iter(PowerStructure)), locked=[])
    session.add(system)
    await session.flush()
    session.add_all(MagicSystemSourceRow(system_id=system.id, source_id=source.id, locked=[]) for source in (ley, blood))
    town = await settlement(session, "Bornwell", world, world.regions[0])
    holder = await mortal(session, "Ysolde", world, town.id)
    power = power_for(holder.id, state=PowerState.LATENT)
    session.add(power)
    await session.flush()
    await keep_ways(await at(session, 2))
    assert power.system_id == system.id and power.source_id in {blood.id, ley.id}
    grammar = {(row.technique, row.form) for row in await session.scalars(select(MagicSystemGrammarRow).where(MagicSystemGrammarRow.system_id == system.id))}
    assert grammar == {(power.technique, None), (None, power.form)}


async def test_a_bound_every_source_of_a_way_shares_holds_on_every_power_of_that_way(session: AsyncSession, world: CoreWorld) -> None:
    sources = [PowerSourceRow(name=name, drawn_from=SourceLocus.NAME, renewal=SourceRenewal.REST, locked=[]) for name in ("First Name", "True Name")]
    system = MagicSystemRow(name="The way of names", scope_node_id=world.world.id, structure=next(iter(PowerStructure)), locked=[])
    session.add_all([*sources, system])
    await session.flush()
    session.add_all(MagicSystemSourceRow(system_id=system.id, source_id=source.id, locked=[]) for source in sources)
    town = await settlement(session, "Namewell", world, world.regions[0])
    user = await mortal(session, "Ilse", world, town.id)
    stranger = await mortal(session, "Orm", world, town.id)
    power = power_for(user.id, system_id=system.id, source_id=sources[0].id)
    power.system_id = system.id
    session.add(power)
    await session.flush()
    await keep_ways(await at(session, 2))
    bounds = list(await session.scalars(select(SystemRestrictionRow.kind).where(SystemRestrictionRow.system_id == system.id)))
    assert bounds == [RestrictionKind.ONLY_BY_NAME]
    assert await restriction_factor(await at(session, 2), power, user, stranger) is None


async def test_a_way_holding_every_built_in_source_takes_the_bound_of_the_one_its_powers_draw_on(session: AsyncSession, world: CoreWorld) -> None:
    built = [await built_in_source(session, source) for source in MagicSource]
    soul = await built_in_source(session, MagicSource.SOUL)
    system = MagicSystemRow(name="The open way", scope_node_id=world.world.id, structure=next(iter(PowerStructure)), locked=[])
    session.add(system)
    await session.flush()
    session.add_all(MagicSystemSourceRow(system_id=system.id, source_id=source.id, locked=[]) for source in {row.id: row for row in built}.values())
    town = await settlement(session, "Openwell", world, world.regions[0])
    user = await mortal(session, "Tarn", world, town.id)
    power = power_for(user.id, system_id=system.id, source_id=soul.id)
    power.system_id = system.id
    session.add(power)
    await session.flush()
    await keep_ways(await at(session, 2))
    bounds = list(await session.scalars(select(SystemRestrictionRow.kind).where(SystemRestrictionRow.system_id == system.id)))
    assert bounds == [RestrictionKind.MUST_TOUCH]


async def test_a_power_given_awake_takes_the_bounds_of_its_source_at_the_next_keeping(session: AsyncSession, world: CoreWorld) -> None:
    soul = await built_in_source(session, MagicSource.SOUL)
    town = await settlement(session, "Bargainwell", world, world.regions[0])
    holder = await mortal(session, "Oset", world, town.id)
    power = power_for(holder.id, state=PowerState.ACTIVE, source_id=soul.id)
    session.add(power)
    await session.flush()
    await keep_powers(await at(session, 2))
    kinds = set(await session.scalars(select(PowerRestrictionRow.kind).where(PowerRestrictionRow.power_id == power.id)))
    assert RestrictionKind.MUST_TOUCH in kinds


async def test_a_land_rich_in_magic_raises_a_source_of_its_own_that_contends_with_the_way_drawn_there(session: AsyncSession, world: CoreWorld) -> None:
    region = world.regions[0]
    region.stats = region.stats.model_copy(update={"magic": 80})
    ley = await built_in_source(session, MagicSource.LEY)
    ctx = await at(session, 2, power_sources={"local_source_chance": 100})
    await density_row(ctx, ley, region.id)
    await keep_ways(ctx)
    local = await session.scalar(select(PowerSourceRow).where(PowerSourceRow.scope_node_id == region.id))
    assert local is not None and local.drawn_from is ley.drawn_from and local.name == f"Source of {region.name}" and "None" not in local.name
    pairs = {frozenset((row.first_source_id, row.second_source_id)) for row in await session.scalars(select(PowerSourceInteractionRow))}
    assert frozenset((local.id, ley.id)) in pairs


async def test_gifts_born_in_a_world_draw_on_the_many_sources_of_its_way_and_a_land_s_densest_one_first(session: AsyncSession, world: CoreWorld) -> None:
    built = {row.id: row for row in [await built_in_source(session, source) for source in MagicSource]}
    system = MagicSystemRow(name="The wide way", scope_node_id=world.world.id, structure=next(iter(PowerStructure)), locked=[])
    session.add(system)
    await session.flush()
    session.add_all(MagicSystemSourceRow(system_id=system.id, source_id=source_id, locked=[]) for source_id in built)
    town = await settlement(session, "Widewell", world, world.regions[0])
    powers = [power_for((await mortal(session, f"Gifted {index}", world, town.id)).id, state=PowerState.LATENT) for index in range(GIFTED_MANY)]
    session.add_all(powers)
    await session.flush()
    await keep_ways(await at(session, 2))
    assert len({power.source_id for power in powers}) > 1
    densest = max(built)
    session.add(SourceDensityRow(region_entity_id=world.regions[1].id, source_id=densest, density=90, base_density=90, renewal_pct=10, locked=[]))
    far = await settlement(session, "Densewell", world, world.regions[1])
    late = power_for((await mortal(session, "Dense Gifted", world, far.id)).id, state=PowerState.LATENT)
    session.add(late)
    await session.flush()
    await keep_ways(await at(session, 2))
    assert late.source_id == densest
