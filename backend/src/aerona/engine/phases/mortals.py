from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.conditions import OPEN_INJURY_STATES
from aerona.constants.units import PERCENT
from aerona.core.random import SeededRandom
from aerona.db.fixups import marker_key, settle
from aerona.db.repositories.entities import EntityRepository
from aerona.db.tables.body import InjuryRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.interconnect import IncidentParticipantRow
from aerona.db.tables.node import NodeBirthRow
from aerona.db.write_guard import unheld
from aerona.domain.enums.body import HarmCause, InjuryState
from aerona.domain.enums.entity import EntityFlag, EntityOrigin, EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import DeathCause
from aerona.domain.enums.records import FactUnit, StepAction, StepOutcome
from aerona.domain.enums.society import NaturalLaw
from aerona.domain.models.calendar import epoch_end_year
from aerona.engine.body.hits import Harm
from aerona.engine.context import TickContext
from aerona.engine.demography.wills import write_wills
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.lifecycle.aging import JUDGED_MARK, aging_rate, effective_lifespan, immortal, judged_this_epoch, medicine_regions
from aerona.engine.lifecycle.mortal_death import AgeTrack, die, world_year
from aerona.engine.lifecycle.wounds import fatal_injury
from aerona.engine.mortal.course import grow_into_stage
from aerona.engine.mortal.life import age_to, hazard_chance
from aerona.engine.mortal.profile import profile_of
from aerona.engine.phase import Phase
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.knowledge import LawBook
from aerona.engine.primitives.naming import seed_of
from aerona.engine.primitives.numbers import round_half_up
from aerona.engine.primitives.physics import PhysicsTable
from aerona.engine.primitives.queries import add_flag, canon
from aerona.engine.primitives.records import append_sentence
from aerona.engine.primitives.stats import set_stats, stat, stat_or
from aerona.engine.recording.births import appeared, birth_year
from aerona.engine.recording.record import StepDraft, record
from aerona.engine.recording.terms import explaining, term
from aerona.rules.registry import Rules

WOUND_DEATH = "succumbed to their wounds"

UNTOLD_ROLES = frozenset({IncidentRole.PRODUCT, IncidentRole.WITNESS, IncidentRole.TELLER})


async def mortal_flags(session: AsyncSession, mortal: EntityRow) -> set[EntityFlag]:
    return await EntityRepository(session).flags(mortal.id)


async def succumb(ctx: TickContext, mortal: EntityRow) -> None:
    open_wounds = [
        row
        for row in await ctx.session.scalars(select(InjuryRow).where(InjuryRow.bearer_node_id == mortal.id).order_by(InjuryRow.severity.desc(), InjuryRow.id))
        if row.state in OPEN_INJURY_STATES
    ]
    if open_wounds:
        open_wounds[0].state = InjuryState.LETHAL
    else:
        await fatal_injury(ctx, mortal, Harm(ctx.rules.casualties.wound_hp, HarmCause.ACCIDENT, WOUND_DEATH))
    await die(ctx, mortal, cause=WOUND_DEATH, manner=DeathCause.WOUNDS)


@reads("mortal.hp", "table.entities", "table.nodes")
@writes(
    "mortal.death_year",
    "mortal.hp",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.designated_heirs",
    "table.entities",
    "table.entity_flags",
    "table.incident_participants",
    "table.incidents",
    "table.injuries",
    "table.item_history",
    "table.language_profiles",
    "table.memories",
    "table.name_registry",
    "table.sons",
    "table.spirit_profiles",
)
async def mortal_wounds(ctx: TickContext) -> None:
    for mortal in await canon(ctx.session, [EntityType.MORTAL]):
        hp = stat(mortal, "hp")
        if hp is None or hp > 0 or immortal(await mortal_flags(ctx.session, mortal)):
            continue
        await succumb(ctx, mortal)


def years_lived(ctx: TickContext, mortal: EntityRow, born: int | None, seen: int | None = None) -> int:
    engine = ctx.rules.world_engine
    years = ctx.rules.time.years_per_epoch
    if mortal.birth_epoch != ctx.epoch:
        return years
    if born is not None:
        return min(years, max(1, epoch_end_year(ctx.epoch, years) - (born + (stat(mortal, "age") or 0))))
    if seen is not None:
        return min(years, max(1, epoch_end_year(ctx.epoch, years) - seen))
    return engine.first_epoch_years_engine if mortal.origin is EntityOrigin.ENGINE else engine.first_epoch_years_son


@dataclass(frozen=True)
class AgingWorld:
    laws: LawBook
    physics: PhysicsTable
    atlas: RegionAtlas
    medicine: dict[int, int]
    start_year: int
    healing: dict[int, int] = field(default_factory=dict)


def fatal_year(rng: SeededRandom, rules: Rules, age: int, *, multiplier: float, sampled_years: int, limit: int, health: int, medicine: bool) -> int | None:
    for year in range(sampled_years):
        if rng.chance(hazard_chance(rules, age + round_half_up(year * multiplier), limit, health, medicine=medicine)):
            return year
    return None


REJUVENATED_TERM = "aging.rejuvenated"


async def took_part(ctx: TickContext, mortal_id: int) -> bool:
    found = await ctx.session.scalar(
        select(IncidentParticipantRow.incident_id)
        .where(IncidentParticipantRow.node_id == mortal_id, IncidentParticipantRow.role.not_in(sorted(UNTOLD_ROLES)))
        .limit(1)
    )
    return found is not None


async def born_later(ctx: TickContext, mortal_id: int, years: int) -> None:
    birth = await ctx.session.get(NodeBirthRow, mortal_id)
    if birth is None or years <= 0 or "year" in (birth.locked or []):
        return
    with explaining():
        term(REJUVENATED_TERM, years, source_node_id=mortal_id)
        birth.year += years


async def years_missed(ctx: TickContext, mortal_id: int, age: int, start_year: int) -> int:
    born = await birth_year(ctx.session, mortal_id)
    if born is None:
        return 0
    lag = (start_year - 1) - born - age
    return lag if 0 < lag <= ctx.rules.time.years_per_epoch else 0


@dataclass(frozen=True)
class Fate:
    age: int
    aged: int
    multiplier: float
    rejuvenated: int
    lived: int
    first: bool
    fatal: int | None


async def fate_of(ctx: TickContext, mortal: EntityRow, world: AgingWorld, *, roll: bool) -> Fate | None:
    laws = world.laws
    rules = ctx.rules
    effects = rules.world_effects
    multiplier = await aging_rate(ctx, mortal, laws, world.physics)
    if multiplier <= 0:
        return None
    rng = ctx.rng(seed_of("aging", mortal.id))
    first = mortal.birth_epoch == ctx.epoch
    lifespan = stat_or(mortal, "lifespan", effects.default_lifespan)
    age = stat(mortal, "age") or 0
    born = await birth_year(ctx.session, mortal.id) if first else None
    seen = await appeared(ctx.session, mortal.id) if first and born is None else None
    lived = years_lived(ctx, mortal, born, seen.year if seen is not None else None)
    if mortal.birth_epoch == ctx.epoch - 1 and multiplier == 1:
        age += await years_missed(ctx, mortal.id, age, world.start_year)
    rejuvenated = 0
    if first and age >= lifespan - effects.rejuvenate_years_left and not await took_part(ctx, mortal.id):
        younger = round_half_up(lifespan * (effects.rejuvenate_age_min_pct / PERCENT + rng.random() * effects.rejuvenate_age_random_pct / PERCENT))
        rejuvenated = age - younger
        age = younger
        await born_later(ctx, mortal.id, rejuvenated)
    aged = age + round_half_up(lived * multiplier)
    if not roll:
        return Fate(age, aged, multiplier, rejuvenated, lived, first, None)
    info = await effective_lifespan(ctx.session, rules, mortal, world.atlas, world.medicine, healing=world.healing)
    if first and aged < info.effective:
        return Fate(age, aged, multiplier, rejuvenated, lived, first, None)
    profile = await profile_of(ctx.session, mortal.id)
    health = profile.health if profile is not None else PERCENT
    fatal = fatal_year(rng, rules, age, multiplier=multiplier, sampled_years=lived, limit=info.effective, health=health, medicine=info.medicine > 0)
    return Fate(age, aged, multiplier, rejuvenated, lived, first, fatal)


async def pass_away(ctx: TickContext, mortal: EntityRow, world: AgingWorld, fate: Fate, fatal: int) -> None:
    rules = ctx.rules
    years = rules.time.years_per_epoch
    offset = years - fate.lived if fate.first else 0
    death_age = fate.age + round_half_up(fatal * fate.multiplier)
    death_year = world.start_year + offset + fatal
    rng = ctx.rng(seed_of("aging.ghost", mortal.id))
    if world.laws.has(NaturalLaw.DEAD_RETURN, mortal.world_id) and rng.chance(rules.world_engine.ghost_chance):
        await age_to(ctx.session, ctx.rules, mortal, death_age)
        await add_flag(ctx.session, mortal.id, EntityFlag.GHOST, ctx.epoch)
        mortal.fate_note = append_sentence(mortal.fate_note, f"Epoch {ctx.epoch}, world year {death_year}: died at age {death_age} and returned as a ghost.")
        steps = (
            StepDraft(StepAction.AGE, actor=mortal.id, amount=death_age - fate.age, unit=FactUnit.YEARS),
            StepDraft(StepAction.DIE, actor=mortal.id, outcome=StepOutcome.KILLED),
            StepDraft(StepAction.RETURN_TO_LIFE, actor=mortal.id, outcome=StepOutcome.SUCCESS),
        )
        await record(
            ctx,
            "mortals.ghost",
            roles={IncidentRole.SUBJECT: mortal.id},
            facts={"age": death_age, "law": NaturalLaw.DEAD_RETURN, "year": death_year},
            steps=steps,
            son_id=mortal.creator_son_id,
        )
        return
    track = AgeTrack(fate.age, world.start_year + offset, fate.multiplier)
    await die(ctx, mortal, natural=True, year=death_year, manner=DeathCause.OLD_AGE, track=track)


async def age_one(ctx: TickContext, mortal: EntityRow, world: AgingWorld, *, judged: bool = False) -> None:
    fate = await fate_of(ctx, mortal, world, roll=not judged)
    if fate is None:
        return
    if fate.fatal is None:
        with explaining():
            if fate.rejuvenated:
                term(REJUVENATED_TERM, -fate.rejuvenated, source_node_id=mortal.id)
            set_stats(mortal, age=fate.aged)
            await grow_into_stage(ctx, mortal)
        return
    await pass_away(ctx, mortal, world, fate, fate.fatal)


async def aging_world(ctx: TickContext) -> AgingWorld:
    atlas = await RegionAtlas.load(ctx.session)
    return AgingWorld(
        laws=await ctx.laws(),
        physics=await PhysicsTable.load(ctx.session, ctx.rules),
        atlas=atlas,
        medicine=await medicine_regions(ctx.session, atlas),
        start_year=await world_year(ctx.session),
    )


async def judged_early(ctx: TickContext) -> set[int]:
    return await judged_this_epoch(ctx.session, ctx.epoch)


async def old_age_fates(ctx: TickContext) -> int:
    state = ctx.environment.aging
    if state is None or state.done:
        return 0
    state.judged |= await judged_early(ctx)
    world = await aging_world(ctx)
    died = 0
    while waiting := [mortal for mortal in unheld(await canon(ctx.session, [EntityType.MORTAL])) if mortal.id not in state.judged]:
        for mortal in waiting:
            state.judged.add(mortal.id)
            if mortal.status is not EntityStatus.CANON:
                continue
            fate = await fate_of(ctx, mortal, world, roll=True)
            if fate is None or fate.fatal is None:
                continue
            await pass_away(ctx, mortal, world, fate, fate.fatal)
            died += 1
    return died


@reads(
    "cult.zeal",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.strength",
    "settlement.population",
    "spirit.unrest",
    "table.afflictions",
    "table.armies",
    "table.army_officers",
    "table.avatars",
    "table.bonds",
    "table.community_societies",
    "table.cosmos",
    "table.creator",
    "table.crime_cases",
    "table.cult_doctrines",
    "table.cult_offices",
    "table.deep_passages",
    "table.designated_heirs",
    "table.dimensional_events",
    "table.dimensions",
    "table.divine_wounds",
    "table.doctrine_sacraments",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gatherings",
    "table.gifts",
    "table.grave_goods",
    "table.griefs",
    "table.hero_quests",
    "table.holder_levels",
    "table.holder_techniques",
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
    "table.kin_disownings",
    "table.kin_group_members",
    "table.kinship_systems",
    "table.language_profiles",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.legitimacy_rules",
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
    "table.relationships",
    "table.routes",
    "table.sacraments",
    "table.sons",
    "table.species_ranges",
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
    "table.will_heirs",
    "table.wills",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.worlds",
)
@writes(
    "mortal.age",
    "mortal.death_year",
    "mortal.hp",
    "mortal.lifespan",
    "table.armies",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.community_stocks",
    "table.designated_heirs",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.goods_flows",
    "table.grave_goods",
    "table.griefs",
    "table.hero_quests",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incident_terms",
    "table.incidents",
    "table.incorporeal_rights",
    "table.item_history",
    "table.language_profiles",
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
    "table.powers",
    "table.sacraments",
    "table.sons",
    "table.spirit_profiles",
    "table.thoughts",
    "table.transformations",
    "table.wills",
)
async def mortal_aging(ctx: TickContext) -> None:
    world = await aging_world(ctx)
    judged = (ctx.environment.aging.judged if ctx.environment.aging is not None else set()) | await judged_early(ctx)
    for mortal in unheld(await canon(ctx.session, [EntityType.MORTAL])):
        if mortal.status is EntityStatus.CANON:
            await age_one(ctx, mortal, world, judged=mortal.id in judged)
    if ctx.environment.aging is not None:
        ctx.environment.aging.done = True


PHASES = (Phase("mortal_wounds", mortal_wounds), Phase("mortal_aging", mortal_aging))


@reads(
    "cult.zeal",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.death_year",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.strength",
    "settlement.population",
    "spirit.unrest",
    "table.afflictions",
    "table.applied_fixups",
    "table.armies",
    "table.army_officers",
    "table.avatars",
    "table.biology_variants",
    "table.bodies",
    "table.bonds",
    "table.child_recognitions",
    "table.chronicle",
    "table.community_societies",
    "table.community_stocks",
    "table.cosmos",
    "table.creator",
    "table.crime_cases",
    "table.cult_doctrines",
    "table.cult_offices",
    "table.custom_kinds",
    "table.death_readings",
    "table.deep_passages",
    "table.designated_heirs",
    "table.dimensional_events",
    "table.dimensions",
    "table.divine_wounds",
    "table.doctrine_sacraments",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gatherings",
    "table.gifts",
    "table.goods_flows",
    "table.grave_goods",
    "table.griefs",
    "table.hero_quests",
    "table.holder_custom_techniques",
    "table.holder_levels",
    "table.holder_techniques",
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
    "table.kin_disownings",
    "table.kin_group_members",
    "table.kinship_systems",
    "table.language_profiles",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.legitimacy_rules",
    "table.lexemes",
    "table.mandates",
    "table.marriages",
    "table.memories",
    "table.messages",
    "table.mind_facets",
    "table.mind_profiles",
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
    "table.people_reproduction",
    "table.personality_values",
    "table.polity_members",
    "table.polity_profiles",
    "table.powers",
    "table.relationships",
    "table.role_norms",
    "table.routes",
    "table.sacraments",
    "table.sons",
    "table.species_ranges",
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
    "table.union_customs",
    "table.war_sides",
    "table.wars",
    "table.will_heirs",
    "table.wills",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.world_type_profiles",
    "table.worlds",
)
@writes(
    "mortal.age",
    "mortal.death_year",
    "mortal.hp",
    "mortal.lifespan",
    "table.applied_fixups",
    "table.armies",
    "table.army_officers",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.community_stocks",
    "table.designated_heirs",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.gifts",
    "table.goods_flows",
    "table.grave_goods",
    "table.griefs",
    "table.hero_quests",
    "table.household_members",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.incorporeal_rights",
    "table.incubating_ideas",
    "table.item_history",
    "table.marriages",
    "table.memories",
    "table.mind_facets",
    "table.mortal_profiles",
    "table.name_registry",
    "table.node_births",
    "table.oaths",
    "table.offices",
    "table.org_governance",
    "table.org_seats",
    "table.patronage_ties",
    "table.personality_values",
    "table.powers",
    "table.sacraments",
    "table.sons",
    "table.spirit_profiles",
    "table.thoughts",
    "table.transformations",
    "table.will_heirs",
    "table.wills",
)
async def mortal_fates(ctx: TickContext) -> None:
    ctx.count("wills_written", await write_wills(ctx))
    died = await old_age_fates(ctx)
    ctx.count("old_age_deaths", died)
    judged = sorted(ctx.environment.aging.judged) if ctx.environment.aging is not None else []
    living_then = await ctx.session.scalar(select(func.max(EntityRow.id)).where(EntityRow.entity_type == EntityType.MORTAL))
    await settle(ctx.session, marker_key(f"{JUDGED_MARK}{ctx.epoch}"), {"deaths": died, "judged": judged, "upto": living_then or 0})


FATE_PHASES = (Phase("mortal_fates", mortal_fates),)
