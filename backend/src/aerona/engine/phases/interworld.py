from dataclasses import asdict

from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.interworld.tend import tend_interworld
from aerona.engine.phase import Phase


@reads(
    "settlement.population",
    "settlement.prosperity",
    "table.bonds",
    "table.community_relations",
    "table.deep_passages",
    "table.entities",
    "table.held_identities",
    "table.interworld_campaigns",
    "table.interworld_migrations",
    "table.journeys",
    "table.memories",
    "table.nodes",
    "table.occupations",
    "table.orbital_control",
    "table.polity_members",
    "table.relationships",
    "table.reputations",
    "table.routes",
    "table.traits",
    "table.transport_fleets",
    "table.war_sides",
    "table.wars",
    "table.worlds",
)
@writes(
    "table.bonds",
    "table.community_relations",
    "table.interworld_campaigns",
    "table.interworld_migrations",
    "table.journeys",
    "table.memories",
    "table.network_outages",
    "table.orbital_control",
    "table.routes",
)
async def interworld(ctx: TickContext) -> None:
    for key, value in asdict(await tend_interworld(ctx)).items():
        ctx.count(f"interworld_{key}", value)


PHASES = (Phase("interworld", interworld),)
