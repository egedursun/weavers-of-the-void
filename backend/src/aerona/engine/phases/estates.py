from aerona.engine.context import TickContext
from aerona.engine.factions.companies import CompanyTally, tend_companies
from aerona.engine.factions.estates import EstateTally, monopoly_rent, tend_estates
from aerona.engine.factions.guilds import GuildTally, tend_guilds
from aerona.engine.factions.movements import MovementTally, tend_movements
from aerona.engine.factions.orders import OrderTally, tend_orders
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase


@reads(
    "army.equipment",
    "army.experience",
    "army.morale",
    "army.size",
    "cult.followers",
    "faction.strength",
    "faction.wealth",
    "people.piety",
    "people.population",
    "settlement.defense",
    "settlement.piety",
    "settlement.population",
    "table.armies",
    "table.army_profiles",
    "table.army_templates",
    "table.army_units",
    "table.beast_profiles",
    "table.bonds",
    "table.community_societies",
    "table.company_profiles",
    "table.company_shares",
    "table.creator",
    "table.culture_values",
    "table.deep_passages",
    "table.designs",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.equipment_models",
    "table.equipment_stores",
    "table.estate_privileges",
    "table.estate_profiles",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.guild_secrets",
    "table.herds",
    "table.holder_levels",
    "table.holder_techniques",
    "table.holy_order_profiles",
    "table.incident_participants",
    "table.incidents",
    "table.indentures",
    "table.intoxicant_customs",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.law_proposals",
    "table.manumissions",
    "table.mind_profiles",
    "table.movement_profiles",
    "table.movement_support",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.outbreaks",
    "table.policy_approval",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.powers",
    "table.purity_ranks",
    "table.revivals",
    "table.routes",
    "table.settlement_profiles",
    "table.skills",
    "table.sons",
    "table.species_ranges",
    "table.species_uses",
    "table.stars",
    "table.state_changes",
    "table.trade_route_profiles",
    "table.unit_design_techniques",
    "table.unit_designs",
    "table.vassalages",
    "table.vehicle_groups",
    "table.war_sides",
    "table.wars",
    "table.world_maps",
    "table.worlds",
)
@writes(
    "faction.strength",
    "faction.wealth",
    "settlement.defense",
    "settlement.population",
    "table.armies",
    "table.army_officers",
    "table.army_profiles",
    "table.army_units",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.company_profiles",
    "table.company_shares",
    "table.entities",
    "table.estate_privileges",
    "table.estate_profiles",
    "table.faction_goals",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.guild_secrets",
    "table.holder_techniques",
    "table.holy_order_profiles",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.law_proposals",
    "table.movement_profiles",
    "table.movement_support",
    "table.name_registry",
    "table.node_births",
    "table.occupations",
    "table.polity_profiles",
    "table.settlement_profiles",
    "table.war_sides",
)
async def estates(ctx: TickContext) -> None:
    tallies = (EstateTally(), MovementTally(), CompanyTally(), OrderTally(), GuildTally())
    estate, movement, company, order, guild = tallies
    await tend_estates(ctx, estate)
    await monopoly_rent(ctx, estate)
    await tend_movements(ctx, movement)
    await tend_companies(ctx, company)
    await tend_orders(ctx, order)
    await tend_guilds(ctx, guild)
    for prefix, tally in zip(("estates", "movements", "companies", "holy_orders", "guilds"), tallies, strict=True):
        for key, value in vars(tally).items():
            ctx.count(f"{prefix}_{key}", value)


PHASES = (Phase("estates", estates),)
