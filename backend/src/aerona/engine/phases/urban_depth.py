from aerona.engine.context import TickContext
from aerona.engine.economy.convoys import ConvoyTally, run_convoys, wear_fleets
from aerona.engine.economy.manipulation import PlayTally, play_markets
from aerona.engine.factions.crime import CrimeTally, run_underworld
from aerona.engine.factions.mage_orders import OrderTally, keep_orders
from aerona.engine.factions.trading_posts import PostTally, keep_posts
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.phases.dominion import count
from aerona.engine.urban.coverage import CoverageTally, cover_towns
from aerona.engine.urban.desirability import DesirabilityTally, assess_towns
from aerona.engine.urban.housing import HousingTally, house_towns
from aerona.engine.urban.turf import TurfTally, hold_turf


@reads(
    "settlement.population",
    "table.bonds",
    "table.district_services",
    "table.districts",
    "table.entities",
    "table.holder_levels",
    "table.municipal_services",
    "table.nodes",
    "table.polity_profiles",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
    "table.structure_profiles",
)
@writes("table.district_services", "table.districts", "table.settlement_profiles", "table.structure_profiles")
async def district_coverage(ctx: TickContext) -> None:
    tally = CoverageTally()
    await cover_towns(ctx, tally)
    count(ctx, "coverage", tally)


@reads(
    "settlement.population",
    "table.deep_passages",
    "table.districts",
    "table.entities",
    "table.land_use_rules",
    "table.nodes",
    "table.purity_ranks",
    "table.region_pollution",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
    "table.structure_profiles",
)
@writes("table.districts")
async def desirability(ctx: TickContext) -> None:
    tally = DesirabilityTally()
    await assess_towns(ctx, tally)
    count(ctx, "desirability", tally)


@reads(
    "settlement.defense",
    "settlement.population",
    "table.bonds",
    "table.community_societies",
    "table.district_designs",
    "table.district_services",
    "table.districts",
    "table.entities",
    "table.entity_flags",
    "table.holder_levels",
    "table.land_use_rules",
    "table.node_births",
    "table.nodes",
    "table.polity_profiles",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
    "table.structure_profiles",
    "table.turf",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.districts",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
)
async def housing_evolution(ctx: TickContext) -> None:
    tally = HousingTally()
    await house_towns(ctx, tally)
    count(ctx, "housing", tally)


@reads("table.districts", "table.entities", "table.faction_profiles", "table.nodes", "table.turf")
@writes("table.turf")
async def turf(ctx: TickContext) -> None:
    tally = TurfTally()
    await hold_turf(ctx, tally)
    count(ctx, "turf", tally)


@reads(
    "faction.wealth",
    "mortal.age",
    "mortal.lifespan",
    "table.bonds",
    "table.cosmos",
    "table.crime_payroll",
    "table.crime_stances",
    "table.dimensional_events",
    "table.dimensions",
    "table.districts",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.hooks",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.node_births",
    "table.nodes",
    "table.oaths",
    "table.offices",
    "table.organisation_kinds",
    "table.polity_members",
    "table.rackets",
    "table.settlement_profiles",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.turf",
    "table.worlds",
    "table.youth_groups",
)
@writes(
    "table.applied_fixups",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.crime_payroll",
    "table.crime_stances",
    "table.entities",
    "table.faction_profiles",
    "table.hooks",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.mortal_profiles",
    "table.name_registry",
    "table.node_births",
    "table.oaths",
    "table.organisation_kinds",
    "table.rackets",
    "table.settlement_profiles",
    "table.turf",
)
async def crime_orgs(ctx: TickContext) -> None:
    tally = CrimeTally()
    await run_underworld(ctx, tally)
    count(ctx, "underworld", tally)


@reads(
    "structure.durability",
    "table.bonds",
    "table.camps",
    "table.community_stocks",
    "table.cuisines",
    "table.deep_passages",
    "table.designs",
    "table.dishes",
    "table.drink_kinds",
    "table.entities",
    "table.entity_flags",
    "table.equipment_models",
    "table.faction_profiles",
    "table.holder_levels",
    "table.lexemes",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.polity_members",
    "table.polity_profiles",
    "table.region_geology",
    "table.resource_profiles",
    "table.secrets",
    "table.settlement_profiles",
    "table.skills",
    "table.state_changes",
    "table.structure_designs",
    "table.structure_sections",
    "table.structure_staff",
    "table.trading_posts",
    "table.unit_designs",
    "table.world_materials",
)
@writes(
    "structure.durability",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.constructions",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.name_registry",
    "table.node_births",
    "table.node_materials",
    "table.secrets",
    "table.settlement_profiles",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_staff",
    "table.trading_posts",
)
async def trading_posts(ctx: TickContext) -> None:
    tally = PostTally()
    await keep_posts(ctx, tally)
    count(ctx, "trading_post", tally)


@reads(
    "table.bonds",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.node_births",
    "table.nodes",
    "table.order_laws",
    "table.polity_members",
    "table.powers",
    "table.structure_profiles",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.faction_profiles",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.mortal_profiles",
    "table.order_laws",
    "table.order_tribunals",
)
async def magical_orders(ctx: TickContext) -> None:
    tally = OrderTally()
    await keep_orders(ctx, tally)
    count(ctx, "order", tally)


@reads(
    "people.piety",
    "people.population",
    "people.prosperity",
    "people.wealth",
    "settlement.defense",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "table.art_form_practitioners",
    "table.bonds",
    "table.community_cohorts",
    "table.community_dishes",
    "table.convoys",
    "table.creator",
    "table.crime_stances",
    "table.design_sections",
    "table.dimensions",
    "table.disease_cures",
    "table.disease_profiles",
    "table.disease_routes",
    "table.districts",
    "table.divine_wounds",
    "table.drink_kinds",
    "table.endemic_diseases",
    "table.entities",
    "table.entity_flags",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.herds",
    "table.holder_techniques",
    "table.immunities",
    "table.impurity_sources",
    "table.incidents",
    "table.kind_holdings",
    "table.ley_lines",
    "table.lifecycle_states",
    "table.node_births",
    "table.nodes",
    "table.outbreaks",
    "table.plague_responses",
    "table.polity_members",
    "table.polity_profiles",
    "table.quarantines",
    "table.settlement_profiles",
    "table.sons",
    "table.species_hosts",
    "table.species_profiles",
    "table.species_ranges",
    "table.stars",
    "table.structure_profiles",
    "table.theory_adherents",
    "table.theory_profiles",
    "table.trade_flows",
    "table.trade_route_profiles",
    "table.transport_fleets",
    "table.treaty_clauses",
    "table.treaty_profiles",
    "table.vehicle_group_sections",
    "table.vehicle_groups",
    "table.war_sides",
    "table.world_domain_hooks",
    "table.worlds",
    "trade_route.capacity",
)
@writes(
    "people.piety",
    "people.population",
    "settlement.piety",
    "settlement.population",
    "table.art_form_practitioners",
    "table.beliefs",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_dishes",
    "table.convoys",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.outbreaks",
    "table.transport_fleets",
)
async def convoys(ctx: TickContext) -> None:
    tally = ConvoyTally()
    await run_convoys(ctx, tally)
    count(ctx, "convoy", tally)


@reads(
    "people.wealth",
    "settlement.wealth",
    "table.kin_disownings",
    "table.kin_group_members",
    "table.polity_members",
    "table.polity_profiles",
    "table.relationships",
    "table.transport_fleets",
)
@writes("people.wealth", "settlement.wealth", "table.entities", "table.polity_profiles", "table.transport_fleets")
async def transport_fleets(ctx: TickContext) -> None:
    tally = ConvoyTally()
    await wear_fleets(ctx, tally)
    count(ctx, "fleet", tally)


@reads(
    "table.community_stocks",
    "table.entities",
    "table.entity_flags",
    "table.faction_profiles",
    "table.market_plays",
    "table.node_births",
    "table.nodes",
    "table.trading_posts",
)
@writes("table.chronicle", "table.chronicle_entities", "table.incident_facts", "table.incident_participants", "table.incidents", "table.market_plays")
async def market_manipulation(ctx: TickContext) -> None:
    tally = PlayTally()
    await play_markets(ctx, tally)
    count(ctx, "market_play", tally)


PHASES = (
    Phase("district_coverage", district_coverage),
    Phase("desirability", desirability),
    Phase("housing_evolution", housing_evolution),
    Phase("turf", turf),
    Phase("crime_orgs", crime_orgs),
    Phase("trading_posts", trading_posts),
    Phase("magical_orders", magical_orders),
    Phase("convoys", convoys),
    Phase("transport_fleets", transport_fleets),
    Phase("market_manipulation", market_manipulation),
)
