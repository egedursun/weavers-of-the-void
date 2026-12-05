from aerona.engine.context import TickContext
from aerona.engine.customs.age_sets import AgeSetTally, keep_age_sets
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.phases.dominion import count
from aerona.engine.youth.groups import keep_youth
from aerona.engine.youth.seed import seed_youth


@reads(
    "mortal.age",
    "settlement.prosperity",
    "table.age_set_members",
    "table.age_sets",
    "table.bonds",
    "table.captives",
    "table.child_standing",
    "table.culture_values",
    "table.districts",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.gathering_guests",
    "table.gatherings",
    "table.grade_duties",
    "table.incident_participants",
    "table.incidents",
    "table.lexemes",
    "table.mark_customs",
    "table.mortal_profiles",
    "table.name_forms",
    "table.naming_customs",
    "table.node_births",
    "table.nodes",
    "table.personality_values",
    "table.polity_members",
    "table.polity_profiles",
    "table.settlement_profiles",
    "table.turf",
    "table.world_seasons",
    "table.youth_group_members",
    "table.youth_groups",
    "table.youth_standing",
)
@writes(
    "table.age_set_members",
    "table.age_sets",
    "table.body_marks",
    "table.chronicle",
    "table.chronicle_entities",
    "table.faction_memberships",
    "table.gathering_guests",
    "table.gatherings",
    "table.grade_duties",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.mortal_profiles",
    "table.name_forms",
    "table.personality_values",
    "table.relationships",
    "table.settlement_profiles",
    "table.youth_group_members",
    "table.youth_groups",
    "table.youth_standing",
)
async def youth(ctx: TickContext) -> None:
    seeded = await seed_youth(ctx)
    ctx.count("youth_seeded_standing", seeded.standing)
    ctx.count("youth_seeded_groups", seeded.groups)
    tally = await keep_youth(ctx)
    ctx.count("youth_formed", tally.formed)
    ctx.count("youth_joined", tally.joined)
    ctx.count("youth_came_of_age", tally.came_of_age)
    ctx.count("youth_delinquent", tally.delinquent)
    ctx.count("youth_recruited", tally.recruited)
    ctx.count("youth_coopted", tally.coopted)
    ctx.count("youth_disbanded", tally.disbanded)
    sets = AgeSetTally()
    await keep_age_sets(ctx, sets)
    count(ctx, "age_sets", sets)


PHASES = (Phase("youth", youth),)
