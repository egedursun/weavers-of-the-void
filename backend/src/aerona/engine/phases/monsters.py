from aerona.constants.units import PERCENT
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import unheld
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.ecology.foodweb import appetites, raid_chance, raid_herds
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.phases.heroism import encounter, monsters_of
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.queries import active_bonds, canon, connect, directed_bond, living_entity
from aerona.engine.primitives.stats import set_stats, stat, stat_or
from aerona.engine.recording.record import FactInput, record
from aerona.rules.registry import Rules


def raid_loss(rules: Rules, monster: EntityRow) -> float:
    danger = stat(monster, "danger")
    return (danger if danger is not None else rules.world_effects.raid_default_danger) / rules.world_engine.raid_loss_divisor


async def raid(ctx: TickContext, monster: EntityRow, settlement: EntityRow) -> None:
    rules = ctx.rules
    effects = rules.world_effects
    limits = rules.limits
    for bond in await active_bonds(ctx.session, [BondKind.PROTECTS], targets=[settlement.id]):
        protector = await living_entity(ctx.session, bond.source_node_id)
        if protector is not None and protector.entity_type is EntityType.MORTAL:
            await encounter(ctx, protector, monster, f"while protecting {settlement.name}")
            return
    herds = await raid_herds(ctx, monster, settlement)
    if herds > 0:
        if await directed_bond(ctx.session, monster.id, settlement.id, BondKind.HUNTS) is None:
            await connect(ctx.session, monster.id, settlement.id, BondKind.HUNTS, ctx.epoch, description="raids its herds")
        ctx.count("herd_raids")
        await record(
            ctx, "monsters.herd_raid", roles={IncidentRole.ACTOR: monster.id, IncidentRole.VICTIM: settlement.id}, facts={"head": herds}, place=settlement.id
        )
        return
    loss = raid_loss(rules, monster)
    population = stat(settlement, "population")
    prosperity = stat(settlement, "prosperity")
    defense = stat(settlement, "defense")
    set_stats(
        settlement,
        population=clamp_int((population or effects.raid_default_population) * (1 - loss), limits.population_floor, limits.settlement_population_cap),
        prosperity=clamp_int((prosperity if prosperity is not None else effects.unknown_prosperity) - effects.raid_prosperity_loss, 0, PERCENT),
        defense=clamp_int((defense if defense is not None else effects.unknown_stat) + effects.raid_defense_gain, 0, PERCENT),
    )
    if await directed_bond(ctx.session, monster.id, settlement.id, BondKind.HUNTS) is None:
        await connect(ctx.session, monster.id, settlement.id, BondKind.HUNTS, ctx.epoch, description="raids")
    ctx.count("raids")
    facts: dict[str, FactInput] = {
        "lost_pct": round_half_up(loss * PERCENT),
        "population_before": population or effects.raid_default_population,
        "population_after": stat_or(settlement, "population", 0),
        "prosperity_loss": effects.raid_prosperity_loss,
    }
    await record(ctx, "monsters.raid", roles={IncidentRole.ACTOR: monster.id, IncidentRole.VICTIM: settlement.id}, facts=facts, place=settlement.id)


@reads(
    "cult.zeal",
    "item.damage",
    "item.might",
    "item.protection",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.death_year",
    "mortal.hp",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.strength",
    "settlement.defense",
    "settlement.population",
    "settlement.prosperity",
    "species.agility",
    "species.danger",
    "species.strength",
    "spirit.unrest",
    "table.afflictions",
    "table.armies",
    "table.army_officers",
    "table.avatars",
    "table.bodies",
    "table.bonds",
    "table.community_societies",
    "table.community_stocks",
    "table.cosmos",
    "table.creator",
    "table.creator_taboos",
    "table.creature_anatomy",
    "table.creature_attacks",
    "table.crime_cases",
    "table.cult_doctrines",
    "table.cult_offices",
    "table.culture_ethics",
    "table.culture_values",
    "table.death_readings",
    "table.deed_claims",
    "table.deeds",
    "table.deep_passages",
    "table.designated_heirs",
    "table.dimensional_events",
    "table.dimensions",
    "table.divine_wounds",
    "table.doctrine_sacraments",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gatherings",
    "table.geasa",
    "table.gifts",
    "table.goods_flows",
    "table.grave_goods",
    "table.griefs",
    "table.herds",
    "table.hero_quests",
    "table.holder_levels",
    "table.holder_techniques",
    "table.house_members",
    "table.house_profiles",
    "table.household_members",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.incorporeal_rights",
    "table.incubating_ideas",
    "table.indentures",
    "table.injuries",
    "table.insurance_policies",
    "table.insurers",
    "table.item_profiles",
    "table.kinship_systems",
    "table.language_profiles",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.lexemes",
    "table.mandates",
    "table.marriages",
    "table.memories",
    "table.messages",
    "table.mind_facets",
    "table.minds",
    "table.mobs",
    "table.mortal_profiles",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.node_births",
    "table.nodes",
    "table.oaths",
    "table.offices",
    "table.org_governance",
    "table.org_seats",
    "table.outbreaks",
    "table.passions",
    "table.patronage_ties",
    "table.people_biology",
    "table.people_culture",
    "table.personality_values",
    "table.polity_members",
    "table.powers",
    "table.professions_of_value",
    "table.reputations",
    "table.routes",
    "table.sacraments",
    "table.skills",
    "table.sons",
    "table.species_profiles",
    "table.species_ranges",
    "table.species_uses",
    "table.spirit_offices",
    "table.spirit_profiles",
    "table.stars",
    "table.state_changes",
    "table.structure_profiles",
    "table.thoughts",
    "table.tradition_profiles",
    "table.traits",
    "table.transform_prospects",
    "table.transport_fleets",
    "table.war_sides",
    "table.wars",
    "table.wills",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.worlds",
)
@writes(
    "item.might",
    "mortal.age",
    "mortal.charisma",
    "mortal.death_year",
    "mortal.hp",
    "mortal.lifespan",
    "settlement.defense",
    "settlement.population",
    "settlement.prosperity",
    "species.danger",
    "table.armies",
    "table.army_officers",
    "table.bodies",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.community_stocks",
    "table.creature_attacks",
    "table.deed_claims",
    "table.deeds",
    "table.designated_heirs",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.goods_flows",
    "table.grave_goods",
    "table.griefs",
    "table.house_profiles",
    "table.household_members",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.incorporeal_rights",
    "table.injuries",
    "table.marriages",
    "table.memories",
    "table.mind_facets",
    "table.mortal_profiles",
    "table.name_registry",
    "table.node_births",
    "table.oaths",
    "table.offices",
    "table.patronage_ties",
    "table.personality_values",
    "table.reputations",
    "table.sacraments",
    "table.sons",
    "table.spirit_profiles",
    "table.thoughts",
    "table.transformations",
)
async def monster_raids(ctx: TickContext) -> None:
    rules = ctx.rules
    rng = ctx.rng()
    atlas = await RegionAtlas.load(ctx.session)
    settlements = await canon(ctx.session, [EntityType.SETTLEMENT])
    monsters = await monsters_of(ctx, beasts=False)
    hunger = await appetites(ctx, unheld(monsters), adjust=False)
    for monster in unheld(monsters):
        if monster.status is not EntityStatus.CANON:
            continue
        targets = unheld(settlement for settlement in settlements if atlas.distance(monster.id, settlement.id) <= rules.world_effects.raid_distance)
        if not targets or not rng.probability(min(1.0, await raid_chance(ctx, monster, hunger))):
            continue
        target = rng.pick(targets)
        if target.status is EntityStatus.CANON:
            await raid(ctx, monster, target)


PHASES = (Phase("monster_raids", monster_raids),)
