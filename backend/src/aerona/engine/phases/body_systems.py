from aerona.engine.body.systems import BodySystemTally, keep_body_systems
from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase


@reads(
    "item.protection",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.creativity",
    "mortal.endurance",
    "mortal.hp",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.perception",
    "mortal.strength",
    "mortal.willpower",
    "mortal.wisdom",
    "settlement.prosperity",
    "table.augment_effects",
    "table.augments",
    "table.biology_variants",
    "table.body_systems",
    "table.bonds",
    "table.community_stocks",
    "table.conditions",
    "table.cult_tenets",
    "table.culture_values",
    "table.entities",
    "table.entity_flags",
    "table.entity_tags",
    "table.garment_kinds",
    "table.holder_levels",
    "table.incident_participants",
    "table.incidents",
    "table.incubating_ideas",
    "table.injuries",
    "table.item_profiles",
    "table.kind_holdings",
    "table.mind_attributes",
    "table.node_births",
    "table.nodes",
    "table.powers",
    "table.prostheses",
    "table.region_environment",
    "table.rite_grammar",
    "table.sensitivities",
    "table.species_profiles",
    "table.state_changes",
    "table.traits",
    "table.worlds",
)
@writes(
    "mortal.hp",
    "settlement.prosperity",
    "table.bodies",
    "table.body_customs",
    "table.body_systems",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_step_states",
    "table.incident_steps",
    "table.incidents",
    "table.injuries",
    "table.mortal_profiles",
    "table.sensitivities",
)
async def body_systems(ctx: TickContext) -> None:
    tally = BodySystemTally()
    await keep_body_systems(ctx, tally)
    ctx.count("body_systems_seeded", tally.seeded)
    ctx.count("body_systems_strained", tally.strained)
    ctx.count("body_systems_failed", tally.failed)
    ctx.count("body_systems_recovered", tally.recovered)
    ctx.count("body_systems_adapted", tally.adapted)
    ctx.count("body_sensitivity_reactions", tally.reactions)


PHASES = (Phase("body_systems", body_systems),)
