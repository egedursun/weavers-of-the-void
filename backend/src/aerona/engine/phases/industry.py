from aerona.db.tables.entities import EntityRow
from aerona.db.tables.industry import CommunityIndustryRow
from aerona.db.write_guard import held, unheld
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.geology import UndergroundStratum
from aerona.domain.enums.industry import EnergyKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.place import PlaceKind
from aerona.domain.enums.records import FactUnit, StepAction, StepOutcome
from aerona.engine.context import TickContext
from aerona.engine.economy.book import EconomyBook
from aerona.engine.environment.deep import reached_strata
from aerona.engine.environment.place_traits import places_by_region
from aerona.engine.finance.access import gauge_access
from aerona.engine.industry.energy import gauge, industry_row, leys_by_region, unmet_pct
from aerona.engine.industry.methods import MethodTally, choose_methods
from aerona.engine.industry.owners import ProfitTally, magic_banned, tend_profits
from aerona.engine.industry.pollution import PollutionTally, tend_pollution
from aerona.engine.industry.stores import StoreTally, burn_fuel, kindle, noble_taste, pour_drink, preserve, spoil, wear_tools
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.living.grown import found_living_works
from aerona.engine.living.production import LIVING_METHODS
from aerona.engine.networks.energy import draw_networks
from aerona.engine.phase import Phase
from aerona.engine.recording.record import StepDraft, record


async def grow_living_works(ctx: TickContext, tally: MethodTally) -> int:
    grown = 0
    for community_id, method in tally.adopted:
        community = await ctx.session.get(EntityRow, community_id)
        if method in LIVING_METHODS and community is not None and community.entity_type is EntityType.SETTLEMENT and not held(community.id):
            await found_living_works(ctx, community, method, f"The grown works of {community.name}")
            grown += 1
    return grown


@reads(
    "people.population",
    "people.wealth",
    "settlement.population",
    "settlement.wealth",
    "structure.durability",
    "structure.function",
    "table.army_profiles",
    "table.beliefs",
    "table.bonds",
    "table.calendars",
    "table.community_cohorts",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_societies",
    "table.community_stocks",
    "table.company_profiles",
    "table.cosmos",
    "table.creator",
    "table.culture_values",
    "table.deep_passages",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.faction_goals",
    "table.faction_profiles",
    "table.forced_weather",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.goods_flows",
    "table.herds",
    "table.holder_levels",
    "table.holder_techniques",
    "table.ideology_adherents",
    "table.ideology_tenets",
    "table.incident_participants",
    "table.incidents",
    "table.intensification",
    "table.irregular_seasons",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.ley_lines",
    "table.living_profiles",
    "table.name_registry",
    "table.network_nodes",
    "table.network_profiles",
    "table.node_births",
    "table.nodes",
    "table.personality_values",
    "table.place_environment",
    "table.place_profiles",
    "table.plague_responses",
    "table.plant_profiles",
    "table.polity_members",
    "table.polity_profiles",
    "table.region_crops",
    "table.region_environment",
    "table.region_geology",
    "table.region_pollution",
    "table.region_underground",
    "table.resource_profiles",
    "table.resource_workers",
    "table.settlement_infrastructure",
    "table.skills",
    "table.sky_events",
    "table.sons",
    "table.species_products",
    "table.species_profiles",
    "table.stars",
    "table.state_changes",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.trade_route_profiles",
    "table.treaty_parties",
    "table.workshop_designs",
    "table.workshops",
    "table.world_biochemistries",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
    "trade_route.capacity",
    "trade_route.danger",
)
@writes(
    "people.wealth",
    "settlement.wealth",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_stocks",
    "table.entities",
    "table.faction_goals",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_terms",
    "table.incidents",
    "table.living_profiles",
    "table.name_registry",
    "table.node_births",
    "table.node_materials",
    "table.production_runs",
    "table.structure_profiles",
    "table.structure_staff",
)
async def industry_methods(ctx: TickContext) -> None:
    book = await EconomyBook.load(ctx)
    leys = await leys_by_region(ctx)
    falls = await places_by_region(ctx.session, PlaceKind.WATERFALL)
    magma = await reached_strata(ctx.session, UndergroundStratum.MAGMA_SEA)
    tally = MethodTally()
    banned = await magic_banned(ctx.session, book)
    ctx.count("access_gauged", await gauge_access(ctx, book))
    for community in unheld(book.communities):
        row = await gauge(ctx, book, community, leys, falls=falls, magma=magma)
        await choose_methods(ctx, book, community, tally, banned=community.id in banned)
        await kindle(ctx, book, community, row)
    ctx.count("network_energy_drawn", await draw_networks(ctx, book))
    await ctx.session.flush()
    ctx.count("living_works_grown", await grow_living_works(ctx, tally))
    ctx.count("methods_chosen", tally.chosen)
    ctx.count("methods_changed", tally.changed)
    ctx.count("artisans_displaced", tally.displaced)
    ctx.count("guilds_resisting", tally.resisted)


async def tell_shortfalls(ctx: TickContext, book: EconomyBook) -> int:
    told = 0
    for community in unheld(book.communities):
        row = book.industry.get(community.id)
        if row is None:
            continue
        worst = max(EnergyKind, key=lambda kind: (unmet_pct(row, kind), kind.value))
        if unmet_pct(row, worst) < ctx.rules.energy.shortfall_note_pct:
            continue
        told += 1
        await record(
            ctx,
            "industry.energy_short",
            roles={IncidentRole.SUBJECT: community.id},
            facts={"energy": worst, "unmet": unmet_pct(row, worst), "short": row.short.get(worst.value, 0)},
            place=community.id,
            steps=(
                StepDraft(
                    StepAction.WORK,
                    actor=community.id,
                    instrument_key=worst.value,
                    amount=row.spent.get(worst.value, 0),
                    unit=FactUnit.ENERGY,
                    outcome=StepOutcome.PARTIAL,
                    record_table=CommunityIndustryRow.__tablename__,
                    record_key=str(community.id),
                ),
            ),
        )
    return told


@reads(
    "mortal.age",
    "mortal.lifespan",
    "people.population",
    "settlement.population",
    "table.army_profiles",
    "table.bonds",
    "table.calendars",
    "table.chemical_works",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_relations",
    "table.community_societies",
    "table.community_stocks",
    "table.container_stocks",
    "table.cosmos",
    "table.creator",
    "table.dimensions",
    "table.divine_wounds",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.faction_profiles",
    "table.forced_weather",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.goods_flows",
    "table.herds",
    "table.holder_levels",
    "table.holder_techniques",
    "table.ideology_adherents",
    "table.ideology_tenets",
    "table.incident_participants",
    "table.incidents",
    "table.irregular_seasons",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.mortal_profiles",
    "table.node_births",
    "table.nodes",
    "table.place_environment",
    "table.plague_responses",
    "table.plant_profiles",
    "table.polity_members",
    "table.polity_profiles",
    "table.production_runs",
    "table.region_crops",
    "table.region_environment",
    "table.region_pollution",
    "table.resource_profiles",
    "table.resource_workers",
    "table.settlement_profiles",
    "table.skills",
    "table.sky_events",
    "table.sons",
    "table.species_products",
    "table.species_profiles",
    "table.species_ranges",
    "table.stars",
    "table.traits",
    "table.treaty_parties",
    "table.workshop_designs",
    "table.workshops",
    "table.world_biochemistries",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_industry",
    "table.community_relations",
    "table.community_societies",
    "table.community_stocks",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.memories",
    "table.mortal_profiles",
    "table.production_runs",
    "table.region_environment",
    "table.region_pollution",
)
async def industry_aftermath(ctx: TickContext) -> None:
    book = await EconomyBook.load(ctx)
    stores = StoreTally()
    for community in unheld(book.communities):
        row = industry_row(ctx, book, community.id)
        await preserve(ctx, book, community, row, stores)
        await burn_fuel(ctx, book, community, row, stores)
        await wear_tools(ctx, book, community, row, stores)
        await spoil(ctx, book, community, row, stores)
        await noble_taste(ctx, book, community, stores)
        await pour_drink(ctx, community, row)
    await ctx.session.flush()
    fouled = PollutionTally()
    await tend_pollution(ctx, book, fouled)
    ctx.count("energy_notes", await tell_shortfalls(ctx, book))
    await ctx.session.flush()
    ctx.count("preserved", stores.preserved)
    ctx.count("spoiled", stores.spoiled)
    ctx.count("tools_worn", stores.worn)
    ctx.count("fuel_burned", stores.burned)
    ctx.count("nobles_wanting", stores.coarse)
    ctx.count("pollution_added", fouled.fouled)
    ctx.count("pollution_cleared", fouled.cleared)
    ctx.count("purification_rites", fouled.rites)
    ctx.count("blights", fouled.blighted)
    ctx.count("turned_against_polluters", fouled.turned)


@reads(
    "people.prosperity",
    "settlement.prosperity",
    "table.army_profiles",
    "table.beliefs",
    "table.bonds",
    "table.calendars",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_societies",
    "table.company_profiles",
    "table.cosmos",
    "table.cult_doctrines",
    "table.cult_holdings",
    "table.economic_orders",
    "table.entities",
    "table.entity_flags",
    "table.faction_goals",
    "table.faction_profiles",
    "table.forced_weather",
    "table.herds",
    "table.holder_levels",
    "table.holder_techniques",
    "table.house_profiles",
    "table.incidents",
    "table.irregular_seasons",
    "table.kin_disownings",
    "table.kin_group_members",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.mind_profiles",
    "table.mortal_profiles",
    "table.node_births",
    "table.nodes",
    "table.place_environment",
    "table.plague_responses",
    "table.plant_profiles",
    "table.polity_leagues",
    "table.polity_members",
    "table.polity_profiles",
    "table.production_runs",
    "table.region_crops",
    "table.region_environment",
    "table.region_pollution",
    "table.relationships",
    "table.resource_profiles",
    "table.resource_workers",
    "table.settlement_profiles",
    "table.skills",
    "table.sky_events",
    "table.species_products",
    "table.species_profiles",
    "table.stars",
    "table.state_changes",
    "table.trade_policies",
    "table.treaty_parties",
    "table.vassalages",
    "table.worker_bodies",
    "table.workshop_designs",
    "table.workshops",
    "table.world_biochemistries",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "people.prosperity",
    "settlement.prosperity",
    "table.chronicle",
    "table.chronicle_entities",
    "table.cult_doctrines",
    "table.entities",
    "table.faction_goals",
    "table.faction_profiles",
    "table.house_profiles",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.mortal_profiles",
    "table.polity_profiles",
    "table.settlement_profiles",
    "table.site_profits",
    "table.workshops",
)
async def site_profits(ctx: TickContext) -> None:
    book = await EconomyBook.load(ctx)
    tally = ProfitTally()
    await tend_profits(ctx, book, tally)
    await ctx.session.flush()
    ctx.count("sites_owned", tally.owned)
    ctx.count("sites_settled", tally.sites)
    ctx.count("profit", tally.profit)
    ctx.count("losses", tally.losses)
    ctx.count("invested", tally.invested)
    ctx.count("taxes", tally.taxes)
    ctx.count("owners_lobbying", tally.lobbied)


PHASES = (
    Phase("industry_methods", industry_methods),
    Phase("industry_aftermath", industry_aftermath),
    Phase("site_profits", site_profits),
)
