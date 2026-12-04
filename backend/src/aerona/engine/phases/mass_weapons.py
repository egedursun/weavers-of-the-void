from dataclasses import asdict

from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.mass_weapons.tend import tend_arsenals
from aerona.engine.phase import Phase


@reads(
    "settlement.population",
    "settlement.prosperity",
    "table.battles",
    "table.deep_passages",
    "table.deterrence_postures",
    "table.entities",
    "table.entity_flags",
    "table.holder_custom_techniques",
    "table.holder_techniques",
    "table.incident_participants",
    "table.incidents",
    "table.league_members",
    "table.mass_weapons",
    "table.node_births",
    "table.nodes",
    "table.polity_members",
    "table.polity_profiles",
    "table.war_remnants",
    "table.war_sides",
    "table.wars",
)
@writes(
    "settlement.population",
    "settlement.prosperity",
    "table.applied_fixups",
    "table.chronicle",
    "table.chronicle_entities",
    "table.deterrence_postures",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.mass_weapons",
    "table.polity_profiles",
    "table.treaty_clauses",
    "table.treaty_profiles",
    "table.war_remnants",
)
async def mass_weapons(ctx: TickContext) -> None:
    for key, value in asdict(await tend_arsenals(ctx)).items():
        ctx.count(f"mass_weapons_{key}", value)


PHASES = (Phase("mass_weapons", mass_weapons),)
