from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.structures.backfill import backfill_structures, snapshot_styles
from aerona.engine.structures.functions import run_functions
from aerona.engine.structures.leftovers import keep_leftovers
from aerona.engine.structures.lessons import builders_learn
from aerona.engine.structures.types import type_standing
from aerona.engine.structures.upkeep import upkeep_all


@reads(
    "structure.durability",
    "structure.function",
    "table.applied_fixups",
    "table.bonds",
    "table.camps",
    "table.community_cohorts",
    "table.cuisines",
    "table.designs",
    "table.dishes",
    "table.drink_kinds",
    "table.entities",
    "table.entity_flags",
    "table.equipment_models",
    "table.holder_levels",
    "table.lexemes",
    "table.name_registry",
    "table.node_materials",
    "table.nodes",
    "table.people_culture",
    "table.region_environment",
    "table.region_geology",
    "table.sons",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.unit_designs",
    "table.workshops",
    "table.world_materials",
)
@writes(
    "structure.durability",
    "table.applied_fixups",
    "table.entities",
    "table.name_registry",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_staff",
    "table.workshops",
)
async def structure_survey(ctx: TickContext) -> None:
    result = await backfill_structures(ctx)
    for key, value in result.items():
        ctx.count(key, value)
    ctx.count("structures_typed", await type_standing(ctx))
    ctx.count("structures_styled", await snapshot_styles(ctx))


@reads(
    "settlement.population",
    "structure.durability",
    "structure.function",
    "table.bonds",
    "table.community_cohorts",
    "table.community_stocks",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.goods_flows",
    "table.holder_levels",
    "table.incidents",
    "table.name_registry",
    "table.node_births",
    "table.node_materials",
    "table.nodes",
    "table.polity_members",
    "table.settlement_profiles",
    "table.state_changes",
    "table.structure_design_sections",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.workshops",
    "table.world_materials",
)
@writes(
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_stocks",
    "table.entities",
    "table.entity_flags",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.name_registry",
    "table.node_births",
    "table.settlement_profiles",
    "table.settlement_treasury",
    "table.structure_design_sections",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.workshops",
)
async def structure_upkeep(ctx: TickContext) -> None:
    ctx.count("kept", await upkeep_all(ctx))
    ctx.count("designs_revised", await builders_learn(ctx))
    ctx.count("leftovers", await keep_leftovers(ctx))


@reads(
    "knowledge.spread",
    "mortal.agility",
    "mortal.charisma",
    "mortal.creativity",
    "mortal.endurance",
    "mortal.intellect",
    "mortal.perception",
    "mortal.strength",
    "mortal.willpower",
    "mortal.wisdom",
    "people.piety",
    "people.prosperity",
    "people.wealth",
    "settlement.defense",
    "settlement.piety",
    "settlement.prosperity",
    "settlement.wealth",
    "table.augment_effects",
    "table.augments",
    "table.bonds",
    "table.charms",
    "table.cosmos",
    "table.dimensional_events",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.incubating_ideas",
    "table.mind_attributes",
    "table.mortal_profiles",
    "table.node_births",
    "table.nodes",
    "table.people_culture",
    "table.personality_values",
    "table.polity_members",
    "table.skills",
    "table.sons",
    "table.stars",
    "table.structure_profiles",
    "table.traits",
    "table.worlds",
)
@writes(
    "knowledge.spread",
    "people.piety",
    "people.prosperity",
    "people.wealth",
    "settlement.defense",
    "settlement.piety",
    "settlement.prosperity",
    "settlement.wealth",
    "table.bodies",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.injuries",
    "table.people_culture",
    "table.skills",
    "table.sons",
    "table.traits",
)
async def structure_functions(ctx: TickContext) -> None:
    tally = await run_functions(ctx)
    ctx.count("knowledge_deepened", tally.deepened)
    ctx.count("functions", tally.held)
    ctx.count("duels", tally.duels)


SURVEY_PHASES = (Phase("structure_survey", structure_survey),)
UPKEEP_PHASES = (Phase("structure_upkeep", structure_upkeep),)
FUNCTION_PHASES = (Phase("structure_functions", structure_functions),)
PHASES = SURVEY_PHASES + UPKEEP_PHASES + FUNCTION_PHASES
