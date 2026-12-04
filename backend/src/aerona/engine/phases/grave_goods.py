from dataclasses import asdict

from aerona.engine.context import TickContext
from aerona.engine.grave_goods.robbery import tend_graves
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase


@reads(
    "mortal.age",
    "mortal.lifespan",
    "settlement.wealth",
    "table.bonds",
    "table.creator",
    "table.creator_taboos",
    "table.culture_ethics",
    "table.culture_honour",
    "table.deed_claims",
    "table.deeds",
    "table.entities",
    "table.entity_flags",
    "table.geasa",
    "table.grave_goods",
    "table.incident_participants",
    "table.incidents",
    "table.minds",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.personality_values",
    "table.professions_of_value",
    "table.reputations",
    "table.ruler_currencies",
    "table.state_changes",
    "table.structure_profiles",
    "table.thoughts",
    "table.tradition_profiles",
    "table.traits",
)
@writes(
    "settlement.wealth",
    "table.applied_fixups",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.creator",
    "table.creator_taboos",
    "table.crime_cases",
    "table.deed_claims",
    "table.deeds",
    "table.entities",
    "table.grave_goods",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.item_history",
    "table.memories",
    "table.mortal_profiles",
    "table.professions_of_value",
    "table.reputations",
    "table.ruler_currencies",
    "table.thoughts",
)
async def grave_goods(ctx: TickContext) -> None:
    for key, value in asdict(await tend_graves(ctx)).items():
        ctx.count(f"graves_{key}", value)


PHASES = (Phase("grave_goods", grave_goods),)
