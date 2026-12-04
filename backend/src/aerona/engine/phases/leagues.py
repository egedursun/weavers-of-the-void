from dataclasses import asdict

from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.leagues.tend import tend_leagues
from aerona.engine.phase import Phase


@reads(
    "league.strength",
    "table.entities",
    "table.entity_flags",
    "table.league_decisions",
    "table.league_members",
    "table.name_registry",
    "table.network_nodes",
    "table.node_births",
    "table.nodes",
    "table.polity_leagues",
    "table.polity_members",
    "table.state_changes",
    "table.treaty_parties",
    "table.treaty_profiles",
)
@writes(
    "league.cohesion",
    "league.members",
    "league.strength",
    "table.applied_fixups",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.league_decisions",
    "table.league_members",
    "table.name_registry",
    "table.node_births",
    "table.polity_leagues",
    "table.polity_profiles",
    "table.trade_policies",
)
async def leagues(ctx: TickContext) -> None:
    for key, value in asdict(await tend_leagues(ctx)).items():
        ctx.count(f"leagues_{key}", value)


PHASES = (Phase("leagues", leagues),)
