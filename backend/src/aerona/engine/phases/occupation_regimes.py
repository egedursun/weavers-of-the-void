from dataclasses import asdict

from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.occupation_regime.tend import tend_regimes
from aerona.engine.phase import Phase


@reads(
    "people.wealth",
    "settlement.wealth",
    "table.collaborations",
    "table.collection_members",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.law_jurisdictions",
    "table.leader_cults",
    "table.node_births",
    "table.nodes",
    "table.occupation_measures",
    "table.occupation_regimes",
    "table.occupations",
    "table.offices",
    "table.polity_members",
    "table.polity_territories",
    "table.state_changes",
)
@writes(
    "people.wealth",
    "settlement.wealth",
    "table.applied_fixups",
    "table.captive_cohorts",
    "table.chronicle",
    "table.chronicle_entities",
    "table.collaborations",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.law_jurisdictions",
    "table.node_births",
    "table.occupation_measures",
    "table.occupation_regimes",
    "table.occupations",
    "table.polity_profiles",
    "table.reckoning_measures",
    "table.reckonings",
)
async def occupation_regimes(ctx: TickContext) -> None:
    for key, value in asdict(await tend_regimes(ctx)).items():
        ctx.count(f"occupation_regimes_{key}", value)


PHASES = (Phase("occupation_regimes", occupation_regimes),)
