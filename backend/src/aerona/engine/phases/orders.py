from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.orders.economy import OrderTally, keep_economy
from aerona.engine.orders.exchange import ExchangeTally, keep_exchange
from aerona.engine.orders.pressures import press_orders
from aerona.engine.orders.putting_out import PuttingOutTally, keep_putting_out
from aerona.engine.orders.savings import SavingTally, keep_savings
from aerona.engine.orders.tourism import TourismTally, keep_tourism
from aerona.engine.phase import Phase
from aerona.engine.phases.dominion import count


@reads(
    "table.entities",
    "table.hoards",
    "table.households",
    "table.mind_attributes",
    "table.nodes",
    "table.polity_members",
    "table.polity_profiles",
    "table.pressures",
    "table.savings",
    "table.settlement_profiles",
    "table.wars",
)
@writes("table.hoards", "table.households", "table.savings", "table.settlement_profiles")
async def saving(ctx: TickContext) -> None:
    tally = SavingTally()
    await keep_savings(ctx, tally)
    count(ctx, "saving", tally)


@reads(
    "people.population",
    "people.wealth",
    "settlement.population",
    "settlement.wealth",
    "table.bills_of_exchange",
    "table.community_societies",
    "table.currencies",
    "table.entities",
    "table.entity_flags",
    "table.exchange_rates",
    "table.goods_flows",
    "table.loans",
    "table.nodes",
    "table.polity_members",
    "table.polity_profiles",
    "table.skills",
    "table.trade_route_profiles",
)
@writes(
    "people.wealth",
    "settlement.wealth",
    "table.bills_of_exchange",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.exchange_rates",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_terms",
    "table.incidents",
    "table.loans",
    "table.polity_profiles",
)
async def money_changing(ctx: TickContext) -> None:
    tally = ExchangeTally()
    await keep_exchange(ctx, tally)
    count(ctx, "money_changing", tally)


@reads(
    "faction.wealth",
    "people.population",
    "people.prosperity",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "table.bonds",
    "table.community_societies",
    "table.economic_order_kinds",
    "table.economic_orders",
    "table.entities",
    "table.entity_flags",
    "table.holder_levels",
    "table.ideology_adherents",
    "table.ideology_tenets",
    "table.incident_participants",
    "table.incidents",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.movement_profiles",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.order_transitions",
    "table.polity_members",
    "table.polity_profiles",
    "table.resource_profiles",
    "table.sieges",
    "table.structure_profiles",
)
@writes(
    "faction.wealth",
    "people.prosperity",
    "settlement.prosperity",
    "settlement.wealth",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.community_stocks",
    "table.economic_order_kinds",
    "table.economic_orders",
    "table.entities",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.order_transitions",
    "table.polity_profiles",
)
async def economic_orders(ctx: TickContext) -> None:
    tally = OrderTally()
    await keep_economy(ctx, tally)
    ctx.count("economic_orders_pressed", await press_orders(ctx, tally))
    count(ctx, "economic_orders", tally)


@reads(
    "faction.wealth",
    "settlement.population",
    "settlement.prosperity",
    "table.chain_holdings",
    "table.community_stocks",
    "table.entities",
    "table.entity_flags",
    "table.node_births",
    "table.nodes",
    "table.production_runs",
    "table.putting_out",
    "table.research_progress",
    "table.settlement_profiles",
    "table.trade_route_profiles",
)
@writes(
    "faction.wealth",
    "settlement.prosperity",
    "table.chain_holdings",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_stocks",
    "table.entities",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.putting_out",
    "table.research_progress",
)
async def putting_out(ctx: TickContext) -> None:
    tally = PuttingOutTally()
    await keep_putting_out(ctx, tally)
    count(ctx, "putting_out", tally)


@reads(
    "settlement.population",
    "settlement.prosperity",
    "structure.splendor",
    "table.battlefield_features",
    "table.community_cohorts",
    "table.deep_passages",
    "table.disease_cures",
    "table.disease_profiles",
    "table.disease_routes",
    "table.districts",
    "table.drink_kinds",
    "table.endemic_diseases",
    "table.entities",
    "table.gardens",
    "table.herds",
    "table.holder_techniques",
    "table.immunities",
    "table.impurity_sources",
    "table.kind_holdings",
    "table.ley_lines",
    "table.museum_collections",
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
    "table.structure_profiles",
    "table.theory_adherents",
    "table.theory_profiles",
    "table.tourist_flows",
)
@writes("table.polity_profiles", "table.tourist_flows")
async def tourism(ctx: TickContext) -> None:
    tally = TourismTally()
    await keep_tourism(ctx, tally)
    count(ctx, "tourism", tally)


PHASES = (
    Phase("saving", saving),
    Phase("money_changing", money_changing),
    Phase("economic_orders", economic_orders),
    Phase("putting_out", putting_out),
    Phase("tourism", tourism),
)
