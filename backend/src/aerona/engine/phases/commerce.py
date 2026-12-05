from aerona.db.write_guard import held, unheld
from aerona.domain.enums.region import DangerHarm
from aerona.engine.context import TickContext
from aerona.engine.economy.book import EconomyBook
from aerona.engine.economy.chokepoints import route_grants
from aerona.engine.economy.deep_routes import keep_deep_routes
from aerona.engine.economy.markets import MarketTally, apply_aggregate_prices, epoch_prices, market_nodes, quote_market, raise_district, store_quotes
from aerona.engine.economy.money import MoneyTally, collect, lend
from aerona.engine.economy.realm_credit import collect_from_realms, lend_to_realms
from aerona.engine.economy.route_backfill import route_backfill
from aerona.engine.economy.route_dangers import Lairs
from aerona.engine.economy.route_states import mark_seasonal, take_officials, weigh_contest
from aerona.engine.economy.routes import (
    RouteTally,
    assess,
    carry,
    close_orphan,
    contacts,
    controllers,
    enemies_of,
    found_route,
    load_routes,
    orphaned,
    set_tolls,
    upkeep,
)
from aerona.engine.economy.stocks import sync_aggregates
from aerona.engine.economy.toll_polities import Realms
from aerona.engine.environment.dangers import weighted_dangers
from aerona.engine.environment.deep_war import DeepWarTally
from aerona.engine.environment.works import works_by_region
from aerona.engine.factions.book import robber_ids
from aerona.engine.finance.policy import PolicyBook, tell_smuggling
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.water.ice import ice_open_pct


@reads(
    "people.piety",
    "people.population",
    "people.prosperity",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "table.army_profiles",
    "table.bonds",
    "table.calendars",
    "table.cartels",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_societies",
    "table.community_stocks",
    "table.creator",
    "table.cult_tenets",
    "table.currencies",
    "table.deep_passages",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.faction_profiles",
    "table.forced_weather",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.good_kinds",
    "table.goods_flows",
    "table.held_identities",
    "table.herds",
    "table.holder_levels",
    "table.holder_techniques",
    "table.irregular_seasons",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.mandates",
    "table.market_plays",
    "table.market_price_holds",
    "table.market_prices",
    "table.market_structures",
    "table.monetary_authorities",
    "table.node_births",
    "table.nodes",
    "table.people_biology",
    "table.people_culture",
    "table.personality_values",
    "table.place_environment",
    "table.plague_responses",
    "table.plant_profiles",
    "table.polity_members",
    "table.polity_profiles",
    "table.preferences",
    "table.price_wars",
    "table.region_crops",
    "table.region_environment",
    "table.region_pollution",
    "table.relationships",
    "table.reputations",
    "table.resource_profiles",
    "table.resource_workers",
    "table.skills",
    "table.sky_events",
    "table.sons",
    "table.species_products",
    "table.species_profiles",
    "table.stars",
    "table.tradition_profiles",
    "table.traits",
    "table.treaty_parties",
    "table.workshop_designs",
    "table.workshops",
    "table.world_biochemistries",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_relations",
    "table.community_societies",
    "table.community_stocks",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.market_prices",
    "table.memories",
    "table.workshops",
)
async def markets(ctx: TickContext) -> None:
    book = await EconomyBook.load(ctx)
    tally = MarketTally()
    for community in unheld(book.communities):
        await raise_district(ctx, book, community, tally)
        quotes = await quote_market(ctx, book, community)
        await apply_aggregate_prices(book, community, quotes)
    prices = await epoch_prices(ctx)
    for market in unheld(market_nodes(book)):
        await store_quotes(ctx, market, await quote_market(ctx, book, market), prices.get(market.id, {}))
        tally.priced += 1
    ctx.count("districts", tally.districts)
    ctx.count("markets", tally.priced)


@reads(
    "beast.danger",
    "faction.wealth",
    "people.piety",
    "people.population",
    "people.prosperity",
    "people.wealth",
    "region.danger",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "table.applied_fixups",
    "table.armies",
    "table.army_profiles",
    "table.augment_effects",
    "table.augments",
    "table.beast_profiles",
    "table.beliefs",
    "table.bills_of_exchange",
    "table.bonds",
    "table.border_controls",
    "table.calendars",
    "table.cartels",
    "table.celestial_readings",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_societies",
    "table.community_stocks",
    "table.container_stocks",
    "table.convoys",
    "table.creator",
    "table.creature_groups",
    "table.cult_tenets",
    "table.deep_passages",
    "table.deterrence_postures",
    "table.dimensions",
    "table.districts",
    "table.divine_wounds",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.forced_weather",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gatherings",
    "table.gifts",
    "table.goods_flows",
    "table.herds",
    "table.hero_quests",
    "table.holder_levels",
    "table.holder_techniques",
    "table.household_members",
    "table.impurity_sources",
    "table.incident_participants",
    "table.incidents",
    "table.incorporeal_rights",
    "table.incubating_ideas",
    "table.indentures",
    "table.insurance_policies",
    "table.insurers",
    "table.irregular_seasons",
    "table.language_registers",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.league_members",
    "table.mandates",
    "table.market_plays",
    "table.market_price_holds",
    "table.market_prices",
    "table.market_structures",
    "table.measure_standards",
    "table.messages",
    "table.mobs",
    "table.monetary_authorities",
    "table.name_registry",
    "table.navigation_kits",
    "table.network_profiles",
    "table.node_births",
    "table.nodes",
    "table.number_systems",
    "table.oaths",
    "table.observation_methods",
    "table.offices",
    "table.org_governance",
    "table.org_seats",
    "table.patronage_ties",
    "table.people_biology",
    "table.people_culture",
    "table.place_environment",
    "table.plague_responses",
    "table.plant_profiles",
    "table.polity_leagues",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.powers",
    "table.preferences",
    "table.price_wars",
    "table.public_works",
    "table.region_crops",
    "table.region_cryosphere",
    "table.region_dangers",
    "table.region_environment",
    "table.region_pollution",
    "table.region_winds",
    "table.resource_profiles",
    "table.resource_workers",
    "table.sense_profiles",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
    "table.sign_origins",
    "table.signal_links",
    "table.skills",
    "table.sky_events",
    "table.sons",
    "table.speaker_cohorts",
    "table.species_products",
    "table.species_profiles",
    "table.species_ranges",
    "table.spirit_offices",
    "table.stars",
    "table.state_changes",
    "table.structure_profiles",
    "table.theory_adherents",
    "table.theory_profiles",
    "table.trade_flows",
    "table.trade_policies",
    "table.trade_route_profiles",
    "table.trade_route_regions",
    "table.trade_route_tolls",
    "table.tradition_profiles",
    "table.transport_fleets",
    "table.treaty_clauses",
    "table.treaty_parties",
    "table.treaty_profiles",
    "table.vassalages",
    "table.war_aims",
    "table.war_sides",
    "table.wars",
    "table.workshop_designs",
    "table.workshops",
    "table.world_biochemistries",
    "table.world_domain_hooks",
    "table.world_fields",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
    "trade_route.capacity",
    "trade_route.culture",
    "trade_route.danger",
    "trade_route.renown",
)
@writes(
    "faction.wealth",
    "people.population",
    "people.prosperity",
    "people.wealth",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "table.applied_fixups",
    "table.beast_profiles",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_industry",
    "table.community_relations",
    "table.community_societies",
    "table.community_stocks",
    "table.entities",
    "table.faction_profiles",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_step_states",
    "table.incident_steps",
    "table.incidents",
    "table.insurance_policies",
    "table.insurers",
    "table.market_prices",
    "table.memories",
    "table.messages",
    "table.name_registry",
    "table.node_births",
    "table.polity_profiles",
    "table.polity_regard",
    "table.polity_treasury",
    "table.settlement_profiles",
    "table.settlement_treasury",
    "table.trade_flows",
    "table.trade_route_losses",
    "table.trade_route_profiles",
    "table.trade_route_regions",
    "table.trade_route_tolls",
    "table.war_aims",
    "table.wars",
    "trade_route.capacity",
    "trade_route.culture",
    "trade_route.danger",
    "trade_route.renown",
)
async def trade_flow(ctx: TickContext) -> None:
    book = await EconomyBook.load(ctx)
    book.merchant_danger = await weighted_dangers(ctx.session, ctx.rules, DangerHarm.MERCHANTS)
    book.robbers = await robber_ids(ctx.session)
    tally = RouteTally()
    works = await works_by_region(ctx, book.ground)
    nodes = market_nodes(book)
    realms = await Realms.load(ctx.session)
    for key, value in (await route_backfill(ctx, realms)).items():
        ctx.count(f"backfilled_{key}", value)
    routes = await load_routes(ctx)
    below = DeepWarTally()
    await keep_deep_routes(ctx, routes, below)
    ctx.count("routes_cut_below", below.cut)
    ctx.count("routes_reopened_below", below.reopened)
    quotes = {market.id: await quote_market(ctx, book, market) for market in nodes}
    policies = await PolicyBook.load(ctx, book)
    for first, second, path in await contacts(ctx, book, nodes, routes, quotes):
        if held(first.id, second.id):
            continue
        routes.append(await found_route(ctx, book, first, second, path, works=works))
        tally.founded += 1
    masters = await controllers(ctx, book, realms)
    grants = await route_grants(ctx.session)
    enemies = await enemies_of(ctx)
    lairs = await Lairs.load(ctx, book)
    ctx.count("routes_seasonal", await mark_seasonal(ctx, book, routes))
    for route in routes:
        if orphaned(book, route):
            await close_orphan(ctx, route, tally)
            continue
        tally.dangers[route.entity.id] = assess(ctx, book, route, lairs, await ice_open_pct(ctx, route.profile.mode, route.path))
        await take_officials(ctx, route, tally.dangers[route.entity.id])
        await weigh_contest(ctx, route, enemies)
        await set_tolls(ctx, book, route, masters, realms=realms, grants=grants)
        await carry(ctx, book, route, quotes, tally, policies=policies)
        await upkeep(ctx, book, route, works=works, enemies=enemies, tally=tally)
    await tell_smuggling(ctx, tally.policy)
    for market in nodes:
        await sync_aggregates(ctx.session, ctx.rules, market)
    ctx.count("routes_founded", tally.founded)
    ctx.count("routes_opened", tally.opened)
    ctx.count("routes_decayed", tally.decayed)
    ctx.count("routes_blockaded", tally.blockaded)
    ctx.count("loads_moved", tally.moved)
    ctx.count("loads_lost", tally.lost)
    ctx.count("tolls", tally.tolls)
    ctx.count("shipwrecks", tally.shipwrecks)
    ctx.count("route_wars", tally.wars)
    ctx.count("polity_tolls", tally.polity_tolls)
    ctx.count("beast_losses", tally.beast_losses)
    ctx.count("weather_losses", tally.weather_losses)
    ctx.count("chokepoints", tally.chokepoints)


@reads(
    "faction.wealth",
    "people.prosperity",
    "people.wealth",
    "settlement.prosperity",
    "table.army_profiles",
    "table.bonds",
    "table.calendars",
    "table.captives",
    "table.community_cohorts",
    "table.community_industry",
    "table.community_labour",
    "table.community_methods",
    "table.community_relations",
    "table.community_societies",
    "table.credit_profiles",
    "table.culture_values",
    "table.currencies",
    "table.deed_claims",
    "table.deeds",
    "table.entities",
    "table.entity_flags",
    "table.faction_profiles",
    "table.forced_weather",
    "table.geasa",
    "table.held_identities",
    "table.herds",
    "table.holder_levels",
    "table.holder_techniques",
    "table.incident_participants",
    "table.incidents",
    "table.irregular_seasons",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.loans",
    "table.minds",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.personality_values",
    "table.place_environment",
    "table.plague_responses",
    "table.plant_profiles",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.professions_of_value",
    "table.region_crops",
    "table.region_environment",
    "table.region_pollution",
    "table.relationships",
    "table.reputations",
    "table.resource_profiles",
    "table.resource_workers",
    "table.settlement_profiles",
    "table.skills",
    "table.sky_events",
    "table.species_products",
    "table.species_profiles",
    "table.stars",
    "table.tradition_profiles",
    "table.traits",
    "table.treaty_parties",
    "table.vassalages",
    "table.workshop_designs",
    "table.workshops",
    "table.world_biochemistries",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "faction.wealth",
    "people.prosperity",
    "people.wealth",
    "settlement.prosperity",
    "table.bonds",
    "table.captives",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_cohorts",
    "table.community_relations",
    "table.community_societies",
    "table.credit_profiles",
    "table.deed_claims",
    "table.deeds",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.loans",
    "table.memories",
    "table.polity_profiles",
    "table.polity_treasury",
    "table.reputations",
    "table.settlement_profiles",
)
async def banking(ctx: TickContext) -> None:
    book = await EconomyBook.load(ctx)
    tally = MoneyTally()
    await lend(ctx, book, tally)
    await lend_to_realms(ctx, book, tally)
    await collect(ctx, book, tally)
    await collect_from_realms(ctx, book, tally)
    ctx.count("loans", tally.lent)
    ctx.count("repaid", tally.repaid)
    ctx.count("defaults", tally.defaulted)
    ctx.count("collapses", tally.collapsed)
    ctx.count("rescues", tally.rescued)
    ctx.count("bank_runs", tally.runs)


PHASES = (Phase("markets", markets), Phase("trade_flow", trade_flow), Phase("banking", banking))
