from dataclasses import replace

from aerona.engine.context import TickContext
from aerona.engine.divine.creator import passion_sign, taboo_wrath
from aerona.engine.divine.creator_bonds import mood_sign
from aerona.engine.gods.mood import compute_mood_update, gather_mood_inputs, mood_of, store_breakdown, store_mood
from aerona.engine.gods.queries import cosmos_row, creator_row
from aerona.engine.gods.signs import estranged_turn, grace_sign, lonely_dream, silence, wrath_sign
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.primitives.numbers import clamp_percent


@reads(
    "knowledge.spread",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.creativity",
    "mortal.death_year",
    "mortal.endurance",
    "mortal.hp",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.perception",
    "mortal.strength",
    "mortal.willpower",
    "mortal.wisdom",
    "people.piety",
    "people.population",
    "people.prosperity",
    "region.danger",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "structure.function",
    "table.action_records",
    "table.afflictions",
    "table.applied_fixups",
    "table.armies",
    "table.army_officers",
    "table.assistive_aids",
    "table.augment_effects",
    "table.augments",
    "table.avatars",
    "table.biology_variants",
    "table.bodies",
    "table.body_customs",
    "table.bonds",
    "table.charms",
    "table.chronicle",
    "table.chronicle_entities",
    "table.coasts",
    "table.community_cohorts",
    "table.community_societies",
    "table.conditions",
    "table.cosmos",
    "table.creator",
    "table.creator_mood_inputs",
    "table.creator_standing",
    "table.creator_taboos",
    "table.creature_anatomy",
    "table.cult_tenets",
    "table.culture_values",
    "table.custom_kinds",
    "table.death_readings",
    "table.deep_passages",
    "table.designated_heirs",
    "table.dimensional_events",
    "table.dimensions",
    "table.districts",
    "table.divine_standing",
    "table.divine_wounds",
    "table.dominions",
    "table.dwelling_furnishings",
    "table.dwelling_kinds",
    "table.dwellings",
    "table.entities",
    "table.entity_flags",
    "table.event_casualties",
    "table.event_footprints",
    "table.event_profiles",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.genomes",
    "table.god_designs",
    "table.god_scales",
    "table.grave_goods",
    "table.griefs",
    "table.holder_custom_techniques",
    "table.holder_levels",
    "table.holder_techniques",
    "table.household_members",
    "table.households",
    "table.incident_participants",
    "table.incidents",
    "table.incorporeal_rights",
    "table.incubating_ideas",
    "table.injuries",
    "table.insurance_policies",
    "table.insurers",
    "table.item_profiles",
    "table.language_profiles",
    "table.lexemes",
    "table.marriages",
    "table.memories",
    "table.messages",
    "table.mind_attributes",
    "table.mind_facets",
    "table.mind_profiles",
    "table.minds",
    "table.mortal_equipment",
    "table.mortal_profiles",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.node_births",
    "table.node_materials",
    "table.nodes",
    "table.nutrition_scores",
    "table.passions",
    "table.people_culture",
    "table.personality_values",
    "table.polity_members",
    "table.polity_profiles",
    "table.powers",
    "table.preparedness",
    "table.prostheses",
    "table.reconstructions",
    "table.region_dominion",
    "table.region_environment",
    "table.resurrection_orders",
    "table.role_norms",
    "table.routes",
    "table.sense_profiles",
    "table.sieges",
    "table.sons",
    "table.species_profiles",
    "table.stars",
    "table.state_changes",
    "table.structure_design_sections",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.thoughts",
    "table.tradition_profiles",
    "table.traits",
    "table.transform_prospects",
    "table.war_sides",
    "table.wars",
    "table.world_domain_hooks",
    "table.world_ends",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.world_type_profiles",
    "table.worlds",
)
@writes(
    "mortal.death_year",
    "mortal.hp",
    "people.population",
    "people.prosperity",
    "settlement.population",
    "settlement.prosperity",
    "table.bodies",
    "table.body_customs",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.creator",
    "table.creator_mood_inputs",
    "table.creator_standing",
    "table.districts",
    "table.divine_standing",
    "table.entities",
    "table.entity_flags",
    "table.event_casualties",
    "table.event_footprints",
    "table.event_profiles",
    "table.grave_goods",
    "table.griefs",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incident_terms",
    "table.incidents",
    "table.injuries",
    "table.memories",
    "table.mortal_profiles",
    "table.name_registry",
    "table.node_births",
    "table.reconstructions",
    "table.sons",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.thoughts",
)
async def creator_mood(ctx: TickContext) -> None:
    creator = await creator_row(ctx.session)
    cosmos = await cosmos_row(ctx.session)
    if creator is None or cosmos is None:
        return
    rules = ctx.rules.creator
    rng = ctx.rng("signs")
    gathered = await gather_mood_inputs(ctx.session, ctx.rules, ctx.epoch - 1, cosmos.doom_clock)
    temper = ctx.rng("temperament")
    inputs = replace(gathered, temperament_roll=temper.random(), anger_roll=temper.random(), content_roll=temper.random())
    update = compute_mood_update(ctx.rules, mood_of(creator), inputs)
    store_mood(creator, update.state)
    await store_breakdown(ctx.session, ctx.epoch, update.breakdown)
    signed = False
    if creator.mood_anger >= rules.wrath_threshold and rng.chance(rules.wrath_sign_chance):
        signed = await wrath_sign(ctx, creator) is not None
    if creator.mood_contentment >= rules.content_threshold and rng.chance(rules.content_sign_chance) and await grace_sign(ctx, creator) is not None:
        creator.mood_contentment = clamp_percent(creator.mood_contentment - rules.content_discharge)
        signed = True
    if creator.mood_loneliness >= rules.lonely_threshold and rng.chance(rules.loneliness_sign_chance):
        signed = await lonely_dream(ctx, creator) is not None or signed
    signed = await passion_sign(ctx, creator, signed=signed) is not None or signed
    signed = await mood_sign(ctx, creator) is not None or signed
    if creator.mood_interest <= rules.indifferent_threshold:
        await silence(ctx, creator, rng.chance(rules.silence_sign_chance) and not signed)
    await estranged_turn(ctx, creator)
    await taboo_wrath(ctx, creator)
    await ctx.session.flush()


PHASES = (Phase("creator_mood", creator_mood),)
