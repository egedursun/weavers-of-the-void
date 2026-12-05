import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sqlalchemy import func, select

from aerona.catalog.reproduction import BEARING_KINDS, kind_of_sex
from aerona.catalog.society import SOCIAL_CLASSES
from aerona.constants.units import PERCENT
from aerona.core.errors import ValidationFailedError
from aerona.core.grammar import an, several
from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.repositories.chronicle import ChronicleRepository, scoped_cause
from aerona.db.repositories.entities import EntityRepository
from aerona.db.tables.body import BodyRow
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.culture import HolderLevelRow
from aerona.db.tables.demography import PeopleCultureRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.genetics import GenomeRow
from aerona.db.tables.households import HouseholdMemberRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.node import NodeBirthRow
from aerona.db.tables.polity import HouseProfileRow
from aerona.db.write_guard import held, unheld
from aerona.domain.enums.affliction import PackageKind, Transmission
from aerona.domain.enums.body import BodyPart, ConditionKind, HarmCause
from aerona.domain.enums.bond import BondKind, BondRole, BondState
from aerona.domain.enums.demography import SexKind
from aerona.domain.enums.entity import COMMUNITY_TYPES, SOCIETY_TYPES, EntityFlag, EntityStatus, EntityType, MortalRole
from aerona.domain.enums.genetics import HouseholdRole
from aerona.domain.enums.mind import MemoryKind, PressureKind, TraitEffect, ValueAxis
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import DeathCause, HarshnessScale, LifeStage
from aerona.domain.enums.records import StepAction, StepOutcome
from aerona.domain.enums.society import KnowledgeBranch, SocialClass
from aerona.domain.enums.storyteller import RecoveryKind
from aerona.domain.enums.transform import TransformKind
from aerona.domain.enums.unions import UnionForm, UnionPurpose
from aerona.domain.enums.world import TechnologyEra
from aerona.domain.models.calendar import epoch_start_year
from aerona.domain.models.entity_stats import MortalStats, PeopleStats, SettlementStats
from aerona.domain.models.moment import Moment, latest
from aerona.engine.agrarian.book import gap_site
from aerona.engine.body.afflictions import afflict, inherit
from aerona.engine.body.cohorts import healer_demand
from aerona.engine.body.conditions import condition_of
from aerona.engine.body.customs import culture_of, people_of
from aerona.engine.body.healing import Care, HealingWorld, tier_index
from aerona.engine.body.hits import Harm, weighted
from aerona.engine.context import TickContext
from aerona.engine.customs.time_budgets import rested_fertility
from aerona.engine.cycles.breeding import assign_caste, bearer_among, born_sex
from aerona.engine.cycles.lineage import breeds, system_of, union_of
from aerona.engine.demography.kinship import may_wed
from aerona.engine.demography.urban import founding_factor
from aerona.engine.environment.cells import level_for
from aerona.engine.eras.effects import MODERN_FROM, era_at, era_order
from aerona.engine.fertility_means.factor import user_factor
from aerona.engine.folkways.fed import fed_fertility
from aerona.engine.genetics.genome import genome_of
from aerona.engine.genetics.life import fertility_factor, found_genome, raise_child, twinning_chance, upbringing_pct
from aerona.engine.gods.queries import community_of
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.intimacy.course import birth_course
from aerona.engine.intrigue.sources import hidden_birth
from aerona.engine.lifecycle.aging import effective_lifespan
from aerona.engine.lifecycle.mortal_death import die
from aerona.engine.lifecycle.ruler_roles import ruler_role
from aerona.engine.lifecycle.wounds import apply_hits
from aerona.engine.mind.book import effect_of, pressures_of, scaled_by
from aerona.engine.mind.memories import remember
from aerona.engine.mind.needs import sustenance_need
from aerona.engine.mind.space import value_distance
from aerona.engine.mortal.course import life_moment
from aerona.engine.mortal.kin import betrothed_of, children_of, partners_of
from aerona.engine.mortal.kinship import add_parent, marry
from aerona.engine.mortal.life import (
    CHILD_SUBTYPE,
    adult,
    age_to,
    assign_sex,
    biology_of,
    fertility_window,
    folk_span,
    inherited_summaries,
    refresh_life,
    sex_of_stats,
)
from aerona.engine.mortal.profile import ensure_profile
from aerona.engine.mortal.raising import BirthPlan, born_mortal
from aerona.engine.mythic.geasa import birth_geas, inherit_geasa
from aerona.engine.numbers.book import PolicyBook
from aerona.engine.phase import Phase
from aerona.engine.phases.settlements import resettle_ruin
from aerona.engine.polity.houses import bloodline_fertility
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.faith import living_patron
from aerona.engine.primitives.first_bonds import bind_language_and_faith
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.harshness import harsh_chance
from aerona.engine.primitives.naming import Namer, seed_of
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.queries import (
    BondIndex,
    active_bonds,
    add_flag,
    canon,
    close,
    connect,
    descendants,
    has_flag,
    living_entity,
    living_son,
    spoken_language,
)
from aerona.engine.primitives.quota import WorldQuota
from aerona.engine.primitives.records import RecordSpec, open_record, sentence_case
from aerona.engine.primitives.society import class_shares
from aerona.engine.primitives.stats import headcount, headcount_bounds, set_stats, stat, stat_or
from aerona.engine.recording.births import date_born
from aerona.engine.recording.moments import epoch_span, incident_moment, moment_for
from aerona.engine.recording.record import FactInput, RoleValue, StepDraft, kind_of, record
from aerona.engine.recording.scope import phase_moment
from aerona.engine.settlement.modes import choose_mode
from aerona.engine.storyteller.pace import recovered
from aerona.engine.transform.record import blocked, record_transformation
from aerona.engine.unions.axes import spousing_of
from aerona.language.generator import NameKind
from aerona.language.titles import from_among
from aerona.rules.registry import Rules

Bias = Callable[[Rules], int]
COUPLE_KINDS = (BondKind.SPOUSE_OF, BondKind.CONCUBINE_OF, BondKind.LOVES)
CLASS_RANK = {
    cls: index
    for index, cls in enumerate(
        (
            SocialClass.NOBLE,
            SocialClass.PRIEST,
            SocialClass.WARRIOR,
            SocialClass.SCRIBE,
            SocialClass.MERCHANT,
            SocialClass.ARTISAN,
            SocialClass.FARMER,
            SocialClass.SERF_OR_SLAVE,
        )
    )
}
BIRTH_KEY = "births.child"
VILLAGE_SUBTYPE = "village"
HOMELAND_SUBTYPE = "homeland"
NEW_PEOPLE_SUBTYPE = "new tribe"
SAPIENT_SUBTYPE = "sapient species"
DIVERGENCE = "divergence"


@dataclass(frozen=True)
class NotableRole:
    key: str
    suffix: str
    subtype: str
    role: MortalRole
    biases: Mapping[str, Bias] = field(default_factory=dict)


NOTABLE_ROLES: dict[SocialClass, tuple[NotableRole, ...]] = {
    SocialClass.FARMER: (
        NotableRole(
            "leader",
            "Leader",
            "folk leader",
            MortalRole.FARMER,
            {"strength": lambda r: r.deep_life.role_farmer_leader_strength, "charisma": lambda r: r.deep_life.role_farmer_leader_charisma},
        ),
        NotableRole(
            "shepherd",
            "Shepherd",
            "shepherd",
            MortalRole.FARMER,
            {"agility": lambda r: r.deep_life.role_farmer_shepherd_agility, "strength": lambda r: r.deep_life.role_farmer_shepherd_strength},
        ),
        NotableRole(
            "midwife",
            "Midwife",
            "midwife",
            MortalRole.HEALER,
            {"intellect": lambda r: r.deep_life.role_farmer_midwife_intellect, "charisma": lambda r: r.deep_life.role_farmer_midwife_charisma},
        ),
    ),
    SocialClass.ARTISAN: (
        NotableRole(
            "master",
            "Master",
            "master artisan",
            MortalRole.ARTISAN,
            {"intellect": lambda r: r.deep_life.role_artisan_master_intellect, "agility": lambda r: r.deep_life.role_artisan_master_agility},
        ),
        NotableRole("smith", "Metalworker", "metalworker", MortalRole.ARTISAN, {"strength": lambda r: r.deep_life.role_artisan_smith_strength}),
        NotableRole("architect", "Architect", "architect", MortalRole.ARTISAN, {"intellect": lambda r: r.deep_life.role_artisan_architect_intellect}),
    ),
    SocialClass.MERCHANT: (
        NotableRole(
            "trader",
            "Merchant",
            "merchant",
            MortalRole.MERCHANT,
            {"intellect": lambda r: r.deep_life.role_merchant_trader_intellect, "charisma": lambda r: r.deep_life.role_merchant_trader_charisma},
        ),
        NotableRole(
            "caravaneer",
            "Carrier",
            "carrier",
            MortalRole.MERCHANT,
            {"agility": lambda r: r.deep_life.role_merchant_caravaneer_agility, "strength": lambda r: r.deep_life.role_merchant_caravaneer_strength},
        ),
        NotableRole("moneychanger", "Banker", "banker", MortalRole.MERCHANT, {"intellect": lambda r: r.deep_life.role_merchant_moneychanger_intellect}),
    ),
    SocialClass.PRIEST: (
        NotableRole(
            "seer",
            "Seer",
            "seer",
            MortalRole.SEER,
            {"intellect": lambda r: r.deep_life.role_priest_seer_intellect, "charisma": lambda r: r.deep_life.role_priest_seer_charisma},
        ),
        NotableRole(
            "healer",
            "Healer",
            "healer",
            MortalRole.HEALER,
            {"intellect": lambda r: r.deep_life.role_priest_healer_intellect, "charisma": lambda r: r.deep_life.role_priest_healer_charisma},
        ),
        NotableRole("bard", "Performer", "performer", MortalRole.SCRIBE, {"charisma": lambda r: r.deep_life.role_priest_bard_charisma}),
    ),
    SocialClass.WARRIOR: (
        NotableRole(
            "warrior",
            "Warrior",
            "hero",
            MortalRole.HERO,
            {"strength": lambda r: r.deep_life.role_warrior_warrior_strength, "agility": lambda r: r.deep_life.role_warrior_warrior_agility},
        ),
        NotableRole(
            "hunter",
            "Hunter",
            "hunter",
            MortalRole.HUNTER,
            {"agility": lambda r: r.deep_life.role_warrior_hunter_agility, "strength": lambda r: r.deep_life.role_warrior_hunter_strength},
        ),
        NotableRole(
            "guard",
            "Guard",
            "guard warrior",
            MortalRole.WARRIOR,
            {"strength": lambda r: r.deep_life.role_warrior_guard_strength, "charisma": lambda r: r.deep_life.role_warrior_guard_charisma},
        ),
    ),
    SocialClass.SCRIBE: (
        NotableRole("sage", "Sage", "sage", MortalRole.SAGE, {"intellect": lambda r: r.deep_life.role_scribe_sage_intellect}),
        NotableRole(
            "historian",
            "Historian",
            "historian",
            MortalRole.SCRIBE,
            {"intellect": lambda r: r.deep_life.role_scribe_historian_intellect, "charisma": lambda r: r.deep_life.role_scribe_historian_charisma},
        ),
        NotableRole(
            "cartographer",
            "Cartographer",
            "cartographer",
            MortalRole.EXPLORER,
            {"intellect": lambda r: r.deep_life.role_scribe_cartographer_intellect, "agility": lambda r: r.deep_life.role_scribe_cartographer_agility},
        ),
    ),
    SocialClass.NOBLE: (
        NotableRole("landholder", "Landholder", "landholder", MortalRole.RULER, {"charisma": lambda r: r.deep_life.role_noble_landholder_charisma}),
        NotableRole(
            "sworn_warrior", "Sworn warrior", "sworn warrior", MortalRole.SWORN_WARRIOR, {"strength": lambda r: r.deep_life.role_noble_sworn_warrior_strength}
        ),
    ),
    SocialClass.SERF_OR_SLAVE: (NotableRole("bonded", "Bonded", "bonded", MortalRole.COMMONER, {"strength": lambda r: r.deep_life.role_serf_strength}),),
    SocialClass.OUTCAST: (
        NotableRole("beggar", "Beggar", "beggar", MortalRole.COMMONER, {"charisma": lambda r: r.deep_life.role_outcast_charisma}),
        NotableRole("outlaw", "Outlaw", "outlaw", MortalRole.BANDIT, {"agility": lambda r: r.deep_life.role_outcast_outlaw_agility}),
    ),
    SocialClass.MONASTIC: (NotableRole("ascetic", "Ascetic", "ascetic", MortalRole.SAGE, {"intellect": lambda r: r.deep_life.role_monastic_intellect}),),
    SocialClass.WORKER: (
        NotableRole("labourer", "Labourer", "labourer", MortalRole.COMMONER, {"strength": lambda r: r.deep_life.role_worker_strength}),
        NotableRole("organiser", "Organiser", "organiser", MortalRole.COMMONER, {"charisma": lambda r: r.deep_life.role_worker_organiser_charisma}),
        NotableRole("mechanic", "Mechanic", "mechanic", MortalRole.ENGINEER, {"intellect": lambda r: r.deep_life.role_worker_mechanic_intellect}),
    ),
    SocialClass.PROFESSIONAL: (
        NotableRole("physician", "Physician", "physician", MortalRole.PHYSICIAN, {"intellect": lambda r: r.deep_life.role_professional_physician_intellect}),
        NotableRole("engineer", "Engineer", "engineer", MortalRole.ENGINEER, {"intellect": lambda r: r.deep_life.role_professional_engineer_intellect}),
        NotableRole("scientist", "Scientist", "scientist", MortalRole.SCIENTIST, {"intellect": lambda r: r.deep_life.role_professional_scientist_intellect}),
        NotableRole("journalist", "Journalist", "journalist", MortalRole.JOURNALIST, {"charisma": lambda r: r.deep_life.role_professional_journalist_charisma}),
    ),
    SocialClass.OFFICIAL: (
        NotableRole(
            "administrator", "Administrator", "administrator", MortalRole.SCRIBE, {"intellect": lambda r: r.deep_life.role_official_administrator_intellect}
        ),
        NotableRole("officer", "Officer", "officer", MortalRole.OFFICER, {"strength": lambda r: r.deep_life.role_official_officer_strength}),
    ),
    SocialClass.CITIZEN: (
        NotableRole("citizen", "Citizen", "citizen", MortalRole.COMMONER, {"charisma": lambda r: r.deep_life.role_citizen_charisma}),
        NotableRole("executive", "Executive", "executive", MortalRole.EXECUTIVE, {"charisma": lambda r: r.deep_life.role_citizen_executive_charisma}),
        NotableRole("pilot", "Pilot", "pilot", MortalRole.PILOT, {"agility": lambda r: r.deep_life.role_citizen_pilot_agility}),
    ),
    SocialClass.UNEMPLOYED: (
        NotableRole("drifter", "Drifter", "drifter", MortalRole.COMMONER, {"agility": lambda r: r.deep_life.role_unemployed_agility}),
        NotableRole("informant", "Informant", "informant", MortalRole.SPY, {"agility": lambda r: r.deep_life.role_unemployed_informant_agility}),
    ),
}


@dataclass(frozen=True)
class RulerTitle:
    early: str
    modern: str

    def noun(self, era: TechnologyEra) -> str:
        return self.modern if era_order(era) >= era_order(MODERN_FROM) else self.early


RULER_TITLES: dict[EntityType, RulerTitle] = {
    EntityType.CULT: RulerTitle("High Priest", "High Priest"),
    EntityType.FACTION: RulerTitle("Leader", "Leader"),
    EntityType.PEOPLE: RulerTitle("Chieftain", "Leader"),
    EntityType.SETTLEMENT: RulerTitle("Sovereign", "Sovereign"),
}


async def has_ruler(ctx: TickContext, target_id: int, except_id: int | None = None) -> bool:
    for bond in await active_bonds(ctx.session, [BondKind.RULES], targets=[target_id]):
        if bond.source_node_id != except_id and await living_entity(ctx.session, bond.source_node_id) is not None:
            return True
    return False


async def single_rule(ctx: TickContext) -> int:
    closed = 0
    for community in unheld(await canon(ctx.session, COMMUNITY_TYPES)):
        bonds = []
        for bond in await active_bonds(ctx.session, [BondKind.RULES], targets=[community.id]):
            if await living_entity(ctx.session, bond.source_node_id) is not None:
                bonds.append(bond)
        if len({bond.source_node_id for bond in bonds}) <= 1:
            continue
        newest_first = sorted(bonds, key=lambda bond: bond.id, reverse=True)
        keep = next((bond for bond in newest_first if bond.role is not BondRole.HOMELAND), newest_first[0])
        for bond in newest_first:
            if bond.id == keep.id or bond.source_node_id == keep.source_node_id:
                continue
            await close(ctx.session, bond, ctx.epoch, "single ruler")
            closed += 1
            if bond.role is BondRole.HOMELAND and not await active_bonds(
                ctx.session, [BondKind.LIVES_IN], sources=[bond.source_node_id], targets=[community.id]
            ):
                await BondRepository(ctx.session).connect(
                    BondDraft(bond.source_node_id, community.id, BondKind.LIVES_IN, ctx.epoch, "homeland", role=BondRole.HOMELAND)
                )
    return closed


async def birthed_people(ctx: TickContext, settlement_id: int) -> bool:
    for bond in await active_bonds(ctx.session, [BondKind.RULES, BondKind.LIVES_IN], targets=[settlement_id]):
        source = await living_entity(ctx.session, bond.source_node_id)
        if bond.role is BondRole.HOMELAND and source is not None and source.entity_type is EntityType.PEOPLE:
            return True
    for bond in await active_bonds(ctx.session, [BondKind.DESCENDS_FROM], sources=[settlement_id]):
        ancestor = await living_entity(ctx.session, bond.target_node_id)
        if ancestor is not None and ancestor.entity_type is EntityType.PEOPLE:
            for divergence in await active_bonds(ctx.session, [BondKind.DESCENDS_FROM], sources=[ancestor.id]):
                if divergence.description == DIVERGENCE:
                    return True
    return False


def pick_class(rng_value: float, shares: Mapping[SocialClass, float]) -> SocialClass:
    total = sum(max(0.0, value) for value in shares.values())
    if total <= 0:
        return SocialClass.FARMER
    threshold = rng_value * total
    running = 0.0
    for social_class in SocialClass:
        running += max(0.0, shares.get(social_class, 0.0))
        if threshold < running:
            return social_class
    return SocialClass.FARMER


def notable_plan(rules: Rules, community: EntityRow, social_class: SocialClass, role: NotableRole) -> BirthPlan:
    circle = from_among(community.name, SOCIAL_CLASSES[social_class].plural.lower())
    return BirthPlan(
        name=f"{community.name} {role.suffix}",
        subtype=role.subtype,
        role=role.role,
        body=f"{sentence_case(an(role.subtype))} whose name is spoken arose {circle}.",
        biases={key: bias(rules) for key, bias in role.biases.items()},
        extra_lifespan=rules.deep_life.notable_warrior_lifespan_bonus if social_class is SocialClass.WARRIOR else 0,
    )


async def raise_notable(ctx: TickContext, community: EntityRow, social_class: SocialClass, role: NotableRole, namer: Namer | None = None) -> EntityRow:
    plan = notable_plan(ctx.rules, community, social_class, role)
    mortal = await born_mortal(ctx, community, plan, namer)
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.SUBJECT: mortal.id, IncidentRole.ORIGIN: community.id}
    await record(ctx, "births.notable", roles=roles, facts={"social_class": social_class, "role": role.role}, place=mortal.location_id)
    return mortal


async def notables(ctx: TickContext, namer: Namer) -> None:
    rules = ctx.rules
    life = rules.deep_life
    rng = ctx.rng("notables")
    communities = await canon(ctx.session, SOCIETY_TYPES)
    worlds = max(1, len({community.world_id for community in communities}))
    cap = clamp_int(math.ceil(len(communities) * life.notable_cap_share_pct / PERCENT), life.notable_cap_min, rules.deep_world.notable_cap * worlds)
    born = 0
    for community in unheld(rng.shuffled(communities)):
        if born >= cap:
            return
        population = stat(community, "population") or 0
        if population < rules.deep_world.notable_min_population:
            continue
        crowd = math.log10(max(1, population))
        living = await descendants(ctx.session, community.id, [EntityType.MORTAL])
        if len(living) >= life.notable_alive_base + math.floor(crowd):
            continue
        chance = rules.deep_world.notable_chance + PERCENT * min(life.notable_crowd_max_pct / PERCENT, crowd / life.notable_crowd_divisor)
        if not rng.chance(chance):
            continue
        social_class = pick_class(rng.random(), await class_shares(ctx.session, rules, community.id))
        demand = await recovered(ctx, community.world_id, RecoveryKind.HEALER_BIRTH, await healer_demand(ctx, community))
        roles = NOTABLE_ROLES[social_class]
        pick = weighted(rng, {index: demand if role.role is MortalRole.HEALER else 1.0 for index, role in enumerate(roles)})
        await raise_notable(ctx, community, social_class, roles[pick] if pick is not None else rng.pick(roles), namer)
        born += 1


async def crown(ctx: TickContext, community: EntityRow, namer: Namer | None = None) -> EntityRow:
    life = ctx.rules.deep_life
    suffix = RULER_TITLES[community.entity_type].noun(await era_at(ctx.session, community.id))
    subtype = ruler_role(ctx.rules, community, await class_shares(ctx.session, ctx.rules, community.id), ctx.rng(seed_of("ruler_role", community.id)))
    plan = BirthPlan(
        name=f"{community.name} {suffix}",
        subtype=subtype,
        role=MortalRole.RULER,
        body=f"Came to lead {community.name} as {subtype}.",
        biases={"charisma": life.ruler_charisma_bias, "intellect": life.ruler_intellect_bias},
        extra_lifespan=life.ruler_lifespan_bonus,
    )
    ruler = await born_mortal(ctx, community, plan, namer)
    await connect(ctx.session, ruler.id, community.id, BondKind.RULES, ctx.epoch, description="came to lead")
    await record(ctx, "births.ruler", roles={IncidentRole.SUCCESSOR: ruler.id, IncidentRole.SUBJECT: community.id}, facts={"role": MortalRole.RULER})
    return ruler


async def rulers(ctx: TickContext, namer: Namer) -> None:
    world_rules = ctx.rules.deep_world
    rng = ctx.rng("rulers")
    crowned = 0
    communities = unheld(await canon(ctx.session, COMMUNITY_TYPES))
    cap = world_rules.ruler_cap * max(1, len({community.world_id for community in communities}))
    for community in rng.shuffled(communities):
        if crowned >= cap:
            return
        if community.entity_type is not EntityType.FACTION and headcount(community) < world_rules.ruler_min_population:
            continue
        if await has_ruler(ctx, community.id) or not rng.chance(world_rules.ruler_chance):
            continue
        await crown(ctx, community, namer)
        crowned += 1


async def kin_settlements(ctx: TickContext, atlas: RegionAtlas, people: EntityRow) -> list[EntityRow]:
    language = await spoken_language(ctx.session, people.id)
    region = atlas.top_region(people.id)
    found = []
    for settlement in await canon(ctx.session, [EntityType.SETTLEMENT], people.world_id):
        if atlas.top_region(settlement.id) != region:
            continue
        descends = bool(await active_bonds(ctx.session, [BondKind.DESCENDS_FROM], sources=[settlement.id], targets=[people.id]))
        speaks = language is not None and bool(await active_bonds(ctx.session, [BondKind.SPEAKS], sources=[settlement.id], targets=[language.id]))
        if descends or speaks:
            found.append(settlement)
    return found


async def homeland_rule(ctx: TickContext, people: EntityRow, settlement: EntityRow) -> None:
    await BondRepository(ctx.session).connect(BondDraft(people.id, settlement.id, BondKind.RULES, ctx.epoch, "own people's homeland", role=BondRole.HOMELAND))


async def found_settlement(
    ctx: TickContext, atlas: RegionAtlas, people: EntityRow, region: EntityRow, *, migrants: int, existing: int, namer: Namer
) -> EntityRow:
    life = ctx.rules.deep_life
    floor, _ = headcount_bounds(ctx.rules, people)
    set_stats(people, population=max(floor, (stat(people, "population") or 0) - migrants))
    reason = f"when {people.name} grew crowded"
    ruin = await resettle_ruin(ctx, region, people, migrants, reason, atlas=atlas)
    if ruin is not None:
        if not await has_ruler(ctx, ruin.id):
            await homeland_rule(ctx, people, ruin)
        roles: dict[IncidentRole, RoleValue] = {IncidentRole.ACTOR: people.id, IncidentRole.DESTINATION: ruin.id}
        await record(ctx, "births.village_ruin", roles=roles, facts={"migrants": migrants}, place=ruin.id, destination=ruin.id)
        return ruin
    name = await namer.from_speaker(people.id, seed_of(people.id, ctx.epoch, "village", existing), NameKind.PLACE)
    subtype = VILLAGE_SUBTYPE if existing else HOMELAND_SUBTYPE
    piety = stat(people, "piety")
    settlement = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.SETTLEMENT,
            name=name or f"{people.name} {'Village' if existing else 'Homeland'}",
            body=f"{people.name} grew crowded; {several(migrants, 'person', 'people')} founded a new settlement in {region.name}.",
            stats=SettlementStats(
                population=migrants,
                prosperity=life.village_prosperity,
                defense=life.village_defense,
                piety=piety if piety is not None else ctx.rules.society.default_stat,
            ),
            power=max(life.derived_min_power, people.power_level - 1),
            location_id=people.location_id if people.location_id is not None else region.id,
            world_id=people.world_id,
            subtype=subtype,
            flags=(EntityFlag.NAME_FROM_LANGUAGE,) if name else (),
        ),
    )
    settlement.stratum = await level_for(ctx, atlas, people, region.id)
    atlas.remember(settlement)
    await connect(ctx.session, settlement.id, people.id, BondKind.DESCENDS_FROM, ctx.epoch)
    await homeland_rule(ctx, people, settlement)
    if settlement.stratum is not None:
        await record(
            ctx,
            "deep.settled",
            roles={IncidentRole.ACTOR: people.id, IncidentRole.PRODUCT: settlement.id, IncidentRole.PLACE: region.id},
            facts={"stratum": settlement.stratum},
            place=region.id,
        )
    language = await spoken_language(ctx.session, people.id)
    if language is not None:
        await connect(ctx.session, settlement.id, language.id, BondKind.SPEAKS, ctx.epoch)
    patron = await living_patron(ctx.session, people)
    if patron is not None:
        await connect(ctx.session, settlement.id, patron.id, BondKind.WORSHIPS, ctx.epoch)
    await bind_language_and_faith(ctx, settlement, atlas, people)
    founded: dict[IncidentRole, RoleValue] = {IncidentRole.ACTOR: people.id, IncidentRole.PRODUCT: settlement.id, IncidentRole.PLACE: region.id}
    mode = await choose_mode(ctx.session, ctx.rules, settlement)
    await record(
        ctx,
        "births.village",
        roles=founded,
        facts={"migrants": migrants, "settlements_before": existing, "mode": mode},
        place=region.id,
        destination=settlement.id,
    )
    ctx.count("villages")
    return settlement


def village_migrants(rules: Rules, population: int) -> int:
    world_rules = rules.deep_world
    wanted = max(world_rules.village_min_population, round_half_up(population * rules.deep_life.village_migration_pct / PERCENT))
    return min(wanted, max(0, population - world_rules.village_people_remainder))


async def villages(ctx: TickContext, atlas: RegionAtlas, namer: Namer) -> None:
    rules = ctx.rules
    world_rules = rules.deep_world
    life = rules.deep_life
    rng = ctx.rng("villages")
    for people in rng.shuffled(unheld(await canon(ctx.session, [EntityType.PEOPLE]))):
        population = stat(people, "population") or 0
        region = await living_entity(ctx.session, atlas.top_region(people.id))
        if population < world_rules.first_village_population or region is None:
            continue
        existing = len(await kin_settlements(ctx, atlas, people))
        if existing and population < world_rules.extra_village_population:
            continue
        room = math.ceil(population / world_rules.people_per_village) - existing
        culture = await ctx.session.get(PeopleCultureRow, people.id)
        for _try in range(min(room, max(1, life.years_per_epoch // life.village_years)) if existing else min(1, room)):
            if not rng.chance(min(PERCENT, (life.extra_village_chance if existing else life.first_village_chance) * founding_factor(rules, culture))):
                continue
            migrants = village_migrants(rules, stat(people, "population") or 0)
            if migrants < world_rules.village_min_population:
                break
            site = await gap_site(ctx.session, rules, atlas, region.id) if existing else None
            land = await living_entity(ctx.session, site) if site is not None else None
            await found_settlement(ctx, atlas, people, land or region, migrants=migrants, existing=existing, namer=namer)
            existing += 1


async def ethnogenesis(ctx: TickContext, atlas: RegionAtlas, settlement: EntityRow, ancestor: EntityRow, namer: Namer) -> EntityRow:
    life = ctx.rules.deep_life
    rng = ctx.rng(seed_of("ethnogenesis", settlement.id))
    population = stat(settlement, "population") or 0
    split = round_half_up(population * min(PERCENT, life.ethnogenesis_population_pct) / PERCENT)
    region = await living_entity(ctx.session, atlas.top_region(settlement.id))
    name = await namer.from_speaker(settlement.id, seed_of(settlement.id, ctx.epoch, "people"), NameKind.PEOPLE)
    piety = stat(settlement, "piety")
    people = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.PEOPLE,
            name=name or f"People of {settlement.name}",
            body=(
                f"Rooted in {region.name if region else settlement.name} and descended from {ancestor.name}, the people of {settlement.name} "
                "became a distinct folk over generations, with its own customs, its own tongue and its own name."
            ),
            stats=PeopleStats(
                population=max(ctx.rules.limits.people_population_floor, split),
                martiality=clamp_int(life.ethno_stat_base + rng.die(life.ethno_stat_die), 0, PERCENT),
                magic=clamp_int(rng.die(life.ethno_magic_die), 0, PERCENT),
                craft=clamp_int(life.ethno_stat_base + rng.die(life.ethno_stat_die), 0, PERCENT),
                piety=piety if piety is not None else ctx.rules.society.default_stat,
            ),
            power=max(life.derived_min_power, settlement.power_level),
            location_id=region.id if region is not None else settlement.location_id,
            world_id=settlement.world_id,
            subtype=NEW_PEOPLE_SUBTYPE,
            flags=(EntityFlag.NAME_FROM_LANGUAGE,) if name else (),
        ),
    )
    floor, cap = headcount_bounds(ctx.rules, settlement)
    set_stats(settlement, population=clamp_int(population - split, floor, cap))
    await connect(ctx.session, people.id, ancestor.id, BondKind.DESCENDS_FROM, ctx.epoch, description=DIVERGENCE)
    await connect(ctx.session, settlement.id, people.id, BondKind.DESCENDS_FROM, ctx.epoch)
    await BondRepository(ctx.session).connect(BondDraft(people.id, settlement.id, BondKind.LIVES_IN, ctx.epoch, "homeland", role=BondRole.HOMELAND))
    language = await spoken_language(ctx.session, settlement.id)
    if language is not None:
        await connect(ctx.session, people.id, language.id, BondKind.SPEAKS, ctx.epoch)
    patron = await living_patron(ctx.session, settlement)
    if patron is not None:
        await connect(ctx.session, people.id, patron.id, BondKind.WORSHIPS, ctx.epoch)
    atlas.remember(people)
    await bind_language_and_faith(ctx, people, atlas, settlement)
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.PRODUCT: people.id, IncidentRole.ORIGIN: settlement.id, IncidentRole.PREDECESSOR: ancestor.id}
    await record(ctx, "births.ethnogenesis", roles=roles, facts={"population": stat_or(people, "population", 0)}, place=settlement.id)
    ctx.count("new_peoples")
    return people


async def first_ancestor(ctx: TickContext, settlement: EntityRow) -> EntityRow | None:
    bonds = await active_bonds(ctx.session, [BondKind.DESCENDS_FROM], sources=[settlement.id])
    return await living_entity(ctx.session, bonds[0].target_node_id) if bonds else None


async def ethnogeneses(ctx: TickContext, atlas: RegionAtlas, namer: Namer, born: WorldQuota) -> None:
    world_rules = ctx.rules.deep_world
    rng = ctx.rng("ethnogenesis")
    for settlement in rng.shuffled(unheld(await canon(ctx.session, [EntityType.SETTLEMENT]))):
        if born.full(settlement.world_id):
            continue
        if (
            ctx.epoch - settlement.birth_epoch < world_rules.ethnogenesis_min_age
            or (stat(settlement, "population") or 0) < world_rules.ethnogenesis_min_population
        ):
            continue
        ancestor = await first_ancestor(ctx, settlement)
        if ancestor is None or ancestor.entity_type not in SOCIETY_TYPES:
            continue
        region, ancestor_region = atlas.top_region(settlement.id), atlas.top_region(ancestor.id)
        if region is None or ancestor_region is None or region == ancestor_region:
            continue
        own, parent = await culture_of(ctx.session, settlement.id), await culture_of(ctx.session, ancestor.id)
        if own and parent and value_distance(own, parent) < ctx.rules.peoples.ethnogenesis_distance:
            continue
        if await birthed_people(ctx, settlement.id) or not rng.chance(world_rules.ethnogenesis_chance):
            continue
        await ethnogenesis(ctx, atlas, settlement, ancestor, namer)
        born.take(settlement.world_id)


async def uplift(ctx: TickContext, atlas: RegionAtlas, species: EntityRow) -> EntityRow:
    life = ctx.rules.deep_life
    rng = ctx.rng(seed_of("sapience", species.id))
    region_id = atlas.top_region(species.id)
    if region_id is None:
        homes = await active_bonds(ctx.session, [BondKind.LIVES_IN], sources=[species.id])
        region_id = homes[0].target_node_id if homes else species.location_id
    strength = stat(species, "strength")
    people = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.PEOPLE,
            name=f"Lineage of {species.name}",
            body=f"Among the {species.name} a branch arose that learned to think and speak; it is now a people.",
            stats=PeopleStats(
                population=life.sapient_population_base + rng.die(life.sapient_population_die),
                martiality=clamp_int((strength if strength is not None else life.sapient_default_strength) + rng.die(life.sapient_martiality_die), 0, PERCENT),
                magic=clamp_int(rng.die(life.sapient_magic_die), 0, PERCENT),
                craft=clamp_int(rng.die(life.sapient_craft_die), 0, PERCENT),
                piety=clamp_int(life.sapient_piety_base + rng.die(life.sapient_piety_die), 0, PERCENT),
            ),
            power=max(life.derived_min_power, species.power_level),
            location_id=region_id,
            world_id=species.world_id,
            subtype=SAPIENT_SUBTYPE,
        ),
    )
    await connect(ctx.session, people.id, species.id, BondKind.DESCENDS_FROM, ctx.epoch, description="sapience")
    await add_flag(ctx.session, species.id, EntityFlag.SPECIES_BECAME_PEOPLE, ctx.epoch)
    creator = await living_son(ctx.session, species.creator_son_id)
    if creator is not None:
        await connect(ctx.session, people.id, creator.id, BondKind.WORSHIPS, ctx.epoch, description="its creator")
    atlas.remember(people)
    await bind_language_and_faith(ctx, people, atlas)
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.PRODUCT: people.id, IncidentRole.ORIGIN: species.id}
    woke = await record(ctx, "births.sapience", roles=roles, facts={"population": stat_or(people, "population", 0)})
    ctx.count("new_peoples")
    await record_transformation(ctx, TransformKind.UPLIFT, species.id, people.id, told=woke.incident_id)
    return people


async def sapience(ctx: TickContext, atlas: RegionAtlas, born: WorldQuota) -> None:
    life = ctx.rules.deep_life
    rng = ctx.rng("sapience")
    for species in rng.shuffled(unheld(await canon(ctx.session, [EntityType.SPECIES]))):
        if born.full(species.world_id):
            continue
        if (stat(species, "intelligence") or 0) < life.sapience_min_intelligence or await has_flag(ctx.session, species.id, EntityFlag.SPECIES_BECAME_PEOPLE):
            continue
        if not rng.chance(ctx.rules.deep_world.sapience_chance) or await blocked(ctx, TransformKind.UPLIFT, species.id):
            continue
        await uplift(ctx, atlas, species)
        born.take(species.world_id)


@reads(
    "cult.followers",
    "mortal.age",
    "mortal.agility",
    "mortal.beauty",
    "mortal.charisma",
    "mortal.creativity",
    "mortal.endurance",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.perception",
    "mortal.strength",
    "mortal.willpower",
    "mortal.wisdom",
    "people.piety",
    "people.population",
    "settlement.defense",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "species.intelligence",
    "species.strength",
    "table.allele_pools",
    "table.bonds",
    "table.community_societies",
    "table.creator",
    "table.culture_values",
    "table.deep_passages",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.genomes",
    "table.incident_participants",
    "table.incidents",
    "table.land_rings",
    "table.language_profiles",
    "table.lexemes",
    "table.maimed_cohorts",
    "table.mind_attributes",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.people_biology",
    "table.people_culture",
    "table.polity_deep_knowledge",
    "table.polity_members",
    "table.region_underground",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.storytellers",
    "table.transform_prospects",
    "table.world_maps",
    "table.worlds",
)
@writes(
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.strength",
    "people.population",
    "settlement.defense",
    "settlement.population",
    "settlement.prosperity",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.entity_flags",
    "table.genomes",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.language_profiles",
    "table.name_registry",
    "table.node_births",
    "table.transformations",
)
async def spontaneous_births(ctx: TickContext) -> None:
    await single_rule(ctx)
    namer = Namer(ctx.session, ctx.rules)
    atlas = await RegionAtlas.load(ctx.session)
    await notables(ctx, namer)
    await rulers(ctx, namer)
    await villages(ctx, atlas, namer)
    born = WorldQuota(ctx.rules.deep_life.new_people_cap)
    await ethnogeneses(ctx, atlas, namer, born)
    await sapience(ctx, atlas, born)


def inherited(rules: Rules, first: EntityRow, second: EntityRow, key: str) -> int:
    default = rules.world_effects.inheritance_default_stat
    return (stat_or(first, key, default)) + (stat_or(second, key, default))


def child_class(first: EntityRow, second: EntityRow) -> SocialClass | None:
    classes = [mortal.social_class for mortal in (first, second) if mortal.social_class is not None]
    if not classes:
        return None
    return min(classes, key=lambda item: CLASS_RANK.get(item, len(CLASS_RANK)))


async def couple_moment(ctx: TickContext, first: EntityRow, second: EntityRow, progress: float | None, world_id: int | None) -> Moment:
    wed = await ChronicleRepository(ctx.session).prior_incident([first.id, second.id], ("kin.marriage",), shared=True)
    cause = latest(await incident_moment(ctx.session, scoped_cause()), await incident_moment(ctx.session, wed))
    return await moment_for(
        ctx,
        kind_of(BIRTH_KEY).clock,
        key=BIRTH_KEY,
        participants=[first.id, second.id],
        cause_moment=cause,
        progress=progress,
        world_id=world_id,
        whole_epoch=progress is not None,
    )


async def birth_moment(ctx: TickContext, child: EntityRow, first: EntityRow, second: EntityRow, progress: float | None = None) -> Moment:
    return await couple_moment(ctx, first, second, progress, child.world_id)


async def sponsor_child(ctx: TickContext, child: EntityRow, parents: tuple[EntityRow, EntityRow]) -> None:
    if not ctx.rng(seed_of("godparent", child.id)).chance(ctx.rules.world_effects.godparent_pct):
        return
    parent_ids = {parent.id for parent in parents}
    ties = [bond for bond in await active_bonds(ctx.session, [BondKind.COMPANION, BondKind.SWORN_KIN], sources=sorted(parent_ids))]
    ties += [bond for bond in await active_bonds(ctx.session, [BondKind.COMPANION, BondKind.SWORN_KIN], targets=sorted(parent_ids))]
    for friend_id in sorted({bond.target_node_id if bond.source_node_id in parent_ids else bond.source_node_id for bond in ties} - parent_ids):
        friend = await living_entity(ctx.session, friend_id)
        if friend is None or friend.entity_type is not EntityType.MORTAL or friend.location_id != child.location_id or held(friend.id):
            continue
        await connect(ctx.session, friend.id, child.id, BondKind.GODPARENT_OF, ctx.epoch, description="stood for the child at its naming")
        return


async def bear_child(
    ctx: TickContext,
    first: EntityRow,
    second: EntityRow,
    namer: Namer | None = None,
    *,
    twin: int | None = None,
    bearer: EntityRow | None = None,
    attendant: int | None = None,
    birth: Mapping[str, FactInput] | None = None,
    progress: float | None = None,
) -> EntityRow:
    effects = ctx.rules.world_effects
    order = twin or 0
    rng = ctx.rng(seed_of("child", first.id, second.id, order))
    deviation = effects.inheritance_deviation

    def averaged(key: str) -> int:
        total = inherited(ctx.rules, first, second, key)
        return clamp_int(total / 2 + rng.integer(-deviation, deviation), 0, PERCENT)

    lifespans = (stat_or(first, "lifespan", effects.default_lifespan)) + (stat_or(second, "lifespan", effects.default_lifespan))
    child_namer = namer or Namer(ctx.session, ctx.rules)
    name = await child_namer.person([first], seed_of(first.id, second.id, ctx.epoch, CHILD_SUBTYPE, order)) or await child_namer.person(
        [second], seed_of(second.id, first.id, ctx.epoch, CHILD_SUBTYPE, order)
    )
    sex = born_sex(ctx.rules, await system_of(ctx.session, first), rng)
    child = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.MORTAL,
            name=name or f"Child of {first.name} and {second.name}",
            body=f"A child was born from the union of {first.name} and {second.name}.",
            stats=MortalStats(
                hp=effects.child_hp,
                strength=averaged("strength"),
                agility=averaged("agility"),
                intellect=averaged("intellect"),
                charisma=averaged("charisma"),
                age=0,
                lifespan=clamp_int(
                    (lifespans / 2 + folk_span(await biology_of(ctx.session, first), round_half_up(lifespans / 2))) / 2 + rng.integer(-deviation, deviation),
                    effects.child_min_lifespan,
                    ctx.rules.deep_life.lifespan_cap,
                ),
                sex=sex.value,
                **inherited_summaries(ctx.rules, first, second, rng),
            ),
            power=max(1, round_half_up((first.power_level + second.power_level) / 2) - 1),
            location_id=first.location_id,
            world_id=first.world_id,
            subtype=CHILD_SUBTYPE,
            mortal_role=MortalRole.COMMONER,
            flags=(EntityFlag.NAME_FROM_LANGUAGE,) if name else (),
        ),
    )
    moment = await birth_moment(ctx, child, first, second, progress)
    date_born(ctx.session, child.id, moment)
    child.social_class = child_class(first, second)
    await assign_caste(ctx.session, child, first, rng, ctx.epoch)
    for parent in (first, second):
        await add_parent(ctx.session, parent.id, child.id, ctx.epoch)
    profile, _ = await ensure_profile(ctx.session, child.id, ctx.epoch)
    profile.life_stage = LifeStage.INFANT
    await bloodline_marks(ctx, child, (first, second))
    genome = await found_genome(ctx, child, (first, second))
    await raise_child(ctx, child, genome, await upbringing_pct(ctx, child.id, (first, second)))
    language = await spoken_language(ctx.session, first.id) or await spoken_language(ctx.session, second.id)
    if language is not None:
        await connect(ctx.session, child.id, language.id, BondKind.SPEAKS, ctx.epoch)
    patron = await living_patron(ctx.session, first) or await living_patron(ctx.session, second)
    if patron is not None:
        await connect(ctx.session, child.id, patron.id, BondKind.WORSHIPS, ctx.epoch)
        await birth_geas(ctx, child, patron.id)
    await inherit_geasa(ctx, child, (first, second))
    await sponsor_child(ctx, child, (first, second))
    mother = bearer or first
    roles: dict[IncidentRole, RoleValue] = {
        IncidentRole.CHILD: child.id,
        IncidentRole.PARENT: [first.id] if first.id == second.id else [first.id, second.id],
        IncidentRole.HEALER: attendant,
    }
    facts: dict[str, FactInput] = {"sex": sex, "lifespan": stat_or(child, "lifespan", 0), **({"twin": twin + 1} if twin is not None else {}), **(birth or {})}
    steps = (
        StepDraft(StepAction.GO_INTO_LABOUR, actor=mother.id),
        StepDraft(StepAction.GIVE_BIRTH, actor=mother.id, target=child.id, outcome=StepOutcome.SUCCESS),
        StepDraft(StepAction.NAME_CHILD, actor=first.id, target=child.id),
    )
    await record(ctx, BIRTH_KEY, roles=roles, facts=facts, steps=steps, place=child.location_id, at_moment=moment)
    ctx.count("children")
    return child


async def bloodline_marks(ctx: TickContext, child: EntityRow, parents: tuple[EntityRow, EntityRow]) -> None:
    repository = EntityRepository(ctx.session)
    for parent in parents:
        flags = await repository.flags(parent.id)
        if EntityFlag.BLOODLINE_CURSE in flags:
            await add_flag(ctx.session, child.id, EntityFlag.BLOODLINE_CURSE, ctx.epoch)
        if EntityFlag.CHOSEN in flags or parent.creator_son_id is not None:
            await afflict(ctx, child, PackageKind.DIVINE_BLESSING, Transmission.BIRTH, source_node_id=parent.creator_son_id)
    await inherit(ctx, child, [parent.id for parent in parents])


def bond_rate(rules: Rules, kind: BondKind) -> int:
    table = rules.fertility
    return {BondKind.SPOUSE_OF: PERCENT, BondKind.CONCUBINE_OF: table.concubine_rate_pct, BondKind.LOVES: table.unwed_rate_pct}.get(kind, 0)


async def couple_chance(ctx: TickContext, first: EntityRow, second: EntityRow, kind: BondKind) -> float:
    rules = ctx.rules
    table = rules.fertility
    rate = bond_rate(rules, kind) / PERCENT
    if kind is BondKind.CONCUBINE_OF and not await concubinage_allowed(ctx, first):
        return 0.0
    chance = rules.world_engine.birth_chance * rate
    for parent in (first, second):
        profile, created = await ensure_profile(ctx.session, parent.id, ctx.epoch)
        if created:
            await refresh_life(ctx.session, rules, parent, profile)
        if profile.life_stage is LifeStage.YOUTH:
            chance *= table.youth_rate_pct / PERCENT
        elif not adult(profile.life_stage):
            return 0.0
        if await condition_of(ctx, parent.id, ConditionKind.INFERTILITY) is not None:
            return 0.0
        chance *= await fertility_now(ctx, parent, profile) / PERCENT
        chance *= max(0.0, 1 - profile.stress / table.stress_divisor)
        chance *= await sustenance_need(ctx.session, parent.id)
        chance *= scaled_by(await effect_of(ctx.session, parent.id, TraitEffect.FERTILITY, rules.traits.effect_scale_pct))
        chance *= fertility_factor(rules, await ctx.session.get(GenomeRow, parent.id))
        chance *= await fed_fertility(ctx.session, rules, parent.id)
        chance *= await rested_fertility(ctx.session, rules, parent)
        chance *= await user_factor(ctx.session, rules, parent)
    culture = await culture_of(ctx.session, first.location_id) if first.location_id is not None else {}
    chance *= max(0.0, 1 + culture.get(ValueAxis.KINSHIP, 0) * table.kinship_pct / PERCENT / PERCENT)
    return chance if await breeds(ctx.session, first, second) else 0.0


async def fertility_now(ctx: TickContext, parent: EntityRow, profile: MortalProfileRow) -> int:
    if "fertility" in (profile.locked or []):
        return profile.fertility
    biology = await biology_of(ctx.session, parent)
    body = await ctx.session.get(BodyRow, parent.id)
    people = (biology.fertility_pct if biology is not None else PERCENT) / PERCENT
    capacity = (body.fertility if body is not None else PERCENT) / PERCENT
    return clamp_int(PERCENT * min(1.0, people) * capacity, 0, PERCENT)


async def concubinage_allowed(ctx: TickContext, mortal: EntityRow) -> bool:
    return spousing_of(await union_of(ctx.session, mortal)).several


def bearer_of(first: EntityRow, second: EntityRow) -> EntityRow:
    for mortal in (first, second):
        if isinstance(mortal.stats, MortalStats) and kind_of_sex(mortal.stats.sex) in BEARING_KINDS:
            return mortal
    return first


async def birth_risk(ctx: TickContext, bearer: EntityRow) -> tuple[float, Care]:
    table = ctx.rules.fertility
    healing = await HealingWorld.load(ctx.session, ctx.rules)
    care = await healing.care_for(ctx.session, bearer)
    medicine = tier_index(care.tier) * ctx.rules.healing.lethal_medicine_cut_pct / PERCENT
    profile, _ = await ensure_profile(ctx.session, bearer.id, ctx.epoch)
    start, end = fertility_window(
        ctx.rules, await biology_of(ctx.session, bearer), sex_of_stats(bearer), stat_or(bearer, "lifespan", ctx.rules.world_effects.default_lifespan)
    )
    age = stat(bearer, "age") or 0
    late = age >= start + (end - start) * table.late_age_from_pct / PERCENT
    risk = table.mortality_base_pct * max(0.0, 1 - medicine) * (table.late_age_risk_pct / PERCENT if late else 1.0)
    risk *= 1 + (PERCENT - profile.health) / PERCENT
    return harsh_chance(ctx.rules, HarshnessScale.CHILDBIRTH_DEATH, risk), care


async def hunger_of(ctx: TickContext, mortal: EntityRow) -> int:
    community = await community_of(ctx.session, mortal)
    return (await pressures_of(ctx.session, community.id)).get(PressureKind.HUNGER, 0) if community is not None else 0


def pushed_past_its_slot(ctx: TickContext, when: Moment, progress: float) -> bool:
    start, span = epoch_span(ctx, whole=True)
    slotted = start + min(span - 1, int(min(max(progress, 0.0), 1.0) * span))
    return when.year - slotted >= ctx.rules.fertility.birth_spacing_years


async def deliver(ctx: TickContext, first: EntityRow, second: EntityRow, namer: Namer, progress: float | None = None) -> list[EntityRow]:
    if first.status is not EntityStatus.CANON or second.status is not EntityStatus.CANON:
        return []
    table = ctx.rules.fertility
    rng = ctx.rng(seed_of("delivery", first.id, second.id, ctx.epoch))
    bearer = await bearer_among(ctx.session, first, second, rng, bearer_of(first, second))
    stillborn = table.stillbirth_pct * (table.hunger_stillbirth_pct / PERCENT if await hunger_of(ctx, bearer) >= table.hunger_from else 1.0)
    born: list[EntityRow] = []
    risk, care = await birth_risk(ctx, bearer)
    attendant = care.healer.mortal.id if care.healer is not None and care.healer.mortal.id not in (first.id, second.id) else None
    lost = rng.chance(risk)
    when = await couple_moment(ctx, first, second, progress, bearer.world_id) if progress is not None else None
    if when is not None and progress is not None and pushed_past_its_slot(ctx, when, progress):
        return []
    hunger = await hunger_of(ctx, bearer)
    facts: dict[str, FactInput] = {
        "stillbirth_chance": round_half_up(stillborn),
        "death_risk": round_half_up(risk),
        "hunger": hunger,
        "medicine": care.tier,
        "bearer_died": int(lost),
    }
    if rng.chance(stillborn):
        steps = [StepDraft(StepAction.GO_INTO_LABOUR, actor=bearer.id), StepDraft(StepAction.LOSE_CHILD, actor=bearer.id, outcome=StepOutcome.FAILURE)]
        if lost:
            steps.append(StepDraft(StepAction.DIE, actor=bearer.id, outcome=StepOutcome.KILLED))
        roles: dict[IncidentRole, RoleValue] = {IncidentRole.PARENT: [first.id, second.id], IncidentRole.PATIENT: bearer.id, IncidentRole.HEALER: attendant}
        await record(ctx, "births.stillborn", roles=roles, facts=facts, steps=steps, place=bearer.location_id, at_moment=when)
        ctx.count("stillborn")
    else:
        twins_pct = twinning_chance(ctx.rules, table.twins_pct, [await genome_of(ctx.session, first.id), await genome_of(ctx.session, second.id)])
        count = 2 if table.twin_cap > 1 and rng.chance(twins_pct) else 1
        while 1 < count < table.twin_cap and rng.chance(twins_pct):
            count += 1
        for twin in range(count):
            order = twin if count > 1 else None
            born.append(await bear_child(ctx, first, second, namer, twin=order, bearer=bearer, attendant=attendant, birth=facts, progress=progress))
        if count > 1:
            roles = {IncidentRole.PARENT: [first.id, second.id], IncidentRole.CHILD: [child.id for child in born], IncidentRole.HEALER: attendant}
            await record(ctx, "births.twins", roles=roles, facts={"children": count, **facts}, place=bearer.location_id)
            ctx.count("twins")
    if born and not lost:
        await birth_course(ctx, bearer, born, attendant)
        await birth_harm(ctx, bearer)
    if lost:
        other = second if bearer is first else first
        for child in born:
            await remember(
                ctx.session,
                ctx.rules,
                holder_id=child.id,
                subject_id=bearer.id,
                kind=MemoryKind.LAMENTED,
                magnitude=ctx.rules.kinship.orphan_magnitude,
                epoch=ctx.epoch,
            )
        await remember(
            ctx.session,
            ctx.rules,
            holder_id=other.id,
            subject_id=bearer.id,
            kind=MemoryKind.LAMENTED,
            magnitude=ctx.rules.kinship.widowed_magnitude,
            epoch=ctx.epoch,
        )
        await die(ctx, bearer, cause="died in childbirth", manner=DeathCause.CHILDBIRTH, year=when.year if when is not None else None)
        ctx.count("childbirth_deaths")
    return born


async def birth_harm(ctx: TickContext, bearer: EntityRow) -> None:
    table = ctx.rules.harm
    level = await ctx.session.get(HolderLevelRow, (bearer.location_id or 0, KnowledgeBranch.MEDICINE)) if bearer.location_id is not None else None
    levels = ctx.rules.morale.medicine_levels
    medicine = min(levels, level.level if level is not None else 0)
    risk = table.childbirth_risk_pct * (1 - table.childbirth_medicine_cut_pct / PERCENT * medicine / levels)
    if ctx.rng(seed_of("birth_harm", bearer.id, ctx.epoch)).chance(risk):
        await apply_hits(ctx, bearer, Harm(table.childbirth_hp, HarmCause.CHILDBIRTH, "died in childbirth", part=BodyPart.GROIN), lethal=False)


async def unwed_heads(ctx: TickContext) -> list[int]:
    houses = select(HouseProfileRow.head_entity_id).where(HouseProfileRow.head_entity_id.is_not(None))
    households = select(HouseholdMemberRow.member_node_id).where(HouseholdMemberRow.role == HouseholdRole.HEAD)
    found = set(await ctx.session.scalars(houses)) | set(await ctx.session.scalars(households))
    return sorted(head for head in found if head is not None)


async def grown_to_wed(ctx: TickContext) -> list[int]:
    heads = await unwed_heads(ctx)
    grown = select(MortalProfileRow.entity_id).where(MortalProfileRow.life_stage.in_(sorted(stage for stage in LifeStage if adult(stage))))
    others = await ctx.session.scalars(
        select(EntityRow.id)
        .where(EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON, EntityRow.id.in_(grown))
        .order_by(EntityRow.id)
    )
    known = set(heads)
    return [*heads, *(found for found in others if found not in known)]


SUITORS = 5
AGE_PATH = "$.age"


async def neighbour_to_wed(ctx: TickContext, head: EntityRow, community: EntityRow) -> EntityRow | None:
    people = await people_of(ctx.session, community)
    circles = [community.id, *([people.id] if people is not None and people.id != community.id else [])]
    for circle in circles:
        found = await suitor_among(ctx, head, circle)
        if found is not None:
            return found
    return None


async def suitor_among(ctx: TickContext, head: EntityRow, circle: int) -> EntityRow | None:
    wed = select(BondRow.source_node_id).where(BondRow.kind == BondKind.SPOUSE_OF, BondRow.state == BondState.ACTIVE)
    wed_too = select(BondRow.target_node_id).where(BondRow.kind == BondKind.SPOUSE_OF, BondRow.state == BondState.ACTIVE)
    grown = select(MortalProfileRow.entity_id).where(MortalProfileRow.life_stage.in_(sorted(stage for stage in LifeStage if adult(stage))))
    query = select(EntityRow).where(
        EntityRow.entity_type == EntityType.MORTAL,
        EntityRow.status == EntityStatus.CANON,
        await present_among(ctx.session, [circle]),
        EntityRow.id != head.id,
        EntityRow.id.not_in(wed),
        EntityRow.id.not_in(wed_too),
        EntityRow.id.in_(grown),
    )
    near_in_age = func.abs(func.coalesce(func.json_extract(EntityRow.stats, AGE_PATH), 0) - (stat(head, "age") or 0))
    for other in list(await ctx.session.scalars(query.order_by(near_in_age, EntityRow.id).limit(SUITORS))):
        profile, _created = await ensure_profile(ctx.session, other.id, ctx.epoch)
        if held(other.id) or not adult(profile.life_stage) or await partners_of(ctx.session, other.id):
            continue
        if await may_wed(ctx.session, ctx.rules, head, other):
            return other
    return None


WED_SEXES = {SexKind.BEARER: SexKind.BEGETTER, SexKind.BEGETTER: SexKind.BEARER}


async def same_stage_age(ctx: TickContext, head: EntityRow, spouse: EntityRow, head_age: int) -> int:
    head_span = (await effective_lifespan(ctx.session, ctx.rules, head)).effective
    spouse_span = (await effective_lifespan(ctx.session, ctx.rules, spouse)).effective
    if head_span <= 0 or spouse_span >= head_span or head_age <= spouse_span:
        return head_age
    return round_half_up(head_age * spouse_span / head_span)


async def spouse_from_the_folk(ctx: TickContext, head: EntityRow, community: EntityRow) -> EntityRow | None:
    if community.entity_type not in SOCIETY_TYPES or not ctx.rng(seed_of("folk_spouse", head.id, ctx.epoch)).chance(ctx.rules.kinship.folk_spouse_pct):
        return None
    plan = BirthPlan(
        name=f"{community.name} spouse",
        subtype="spouse",
        role=MortalRole.COMMONER,
        body=f"Wed {head.name} from among the people of {community.name}.",
        age=int(stat_or(head, "age", 0)),
    )
    spouse = await born_mortal(ctx, community, plan)
    own = sex_of_stats(head)
    assign_sex(spouse, WED_SEXES.get(own, own))
    now = phase_moment(ctx.environment).year
    passed = max(0, now - epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch))
    head_now = int(stat_or(head, "age", 0)) + passed
    spouse_span = (await effective_lifespan(ctx.session, ctx.rules, spouse)).effective
    before_old_age = max(0, spouse_span * ctx.rules.aging.hazard_start_pct // PERCENT - 1)
    spouse_now = min(await same_stage_age(ctx, head, spouse, head_now), before_old_age)
    await age_to(ctx.session, ctx.rules, spouse, max(0, spouse_now - passed))
    head_born = await ctx.session.get(NodeBirthRow, head.id)
    if await ctx.session.get(NodeBirthRow, spouse.id) is None:
        born = (
            Moment(now - spouse_now, head_born.season, head_born.day, head_born.hour) if head_born is not None else Moment(now - spouse_now, None, None, None)
        )
        date_born(ctx.session, spouse.id, born)
    return spouse if await may_wed(ctx.session, ctx.rules, head, spouse) else None


async def home_to_wed_in(ctx: TickContext, head: EntityRow) -> EntityRow | None:
    found = await community_of(ctx.session, head)
    if found is not None and found.entity_type in SOCIETY_TYPES:
        return found
    nearby = (
        await ctx.session.scalar(
            select(EntityRow)
            .where(EntityRow.location_id == head.location_id, EntityRow.entity_type.in_(sorted(SOCIETY_TYPES)), EntityRow.status == EntityStatus.CANON)
            .order_by(EntityRow.id)
            .limit(1)
        )
        if head.location_id is not None
        else None
    )
    if isinstance(nearby, EntityRow):
        return nearby
    folk = await people_of(ctx.session, head)
    return folk if folk is not None and folk.status is EntityStatus.CANON else None


async def wed_within_the_community(ctx: TickContext) -> int:
    table = ctx.rules.kinship
    wed = 0
    for head_id in await grown_to_wed(ctx):
        head = await living_entity(ctx.session, head_id)
        community = await home_to_wed_in(ctx, head) if head is not None else None
        if head is None or community is None or held(head.id) or held(community.id):
            continue
        profile = await ctx.session.get(MortalProfileRow, head.id)
        if profile is None or not adult(profile.life_stage) or await partners_of(ctx.session, head.id) or await betrothed_of(ctx.session, head.id):
            continue
        if await active_bonds(ctx.session, [BondKind.LOVES], sources=[head.id]):
            continue
        rng = ctx.rng(seed_of("community_marriage", head.id, ctx.epoch))
        if not rng.chance(table.over_epoch(table.community_marriage_chance)):
            continue
        spouse = await neighbour_to_wed(ctx, head, community) or await spouse_from_the_folk(ctx, head, community)
        if spouse is None:
            continue
        await marry(ctx.session, head, spouse, ctx.epoch, purpose=UnionPurpose.KINSHIP, description="wed within the community")
        await record(
            ctx,
            "kin.marriage",
            roles={IncidentRole.SPOUSE: [head.id, spouse.id]},
            facts={"form": UnionForm.PAIR, "purpose": UnionPurpose.KINSHIP},
            steps=(StepDraft(StepAction.MARRY, actor=head.id, target=spouse.id),),
            place=community.id,
            at_moment=await life_moment(ctx, "kin.marriage", [head, spouse]),
        )
        wed += 1
    return wed


@reads(
    "cult.zeal",
    "mortal.age",
    "mortal.agility",
    "mortal.beauty",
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
    "people.population",
    "settlement.population",
    "spirit.unrest",
    "table.afflictions",
    "table.age_set_members",
    "table.armies",
    "table.army_officers",
    "table.augment_effects",
    "table.augments",
    "table.bodies",
    "table.bonds",
    "table.charms",
    "table.chemical_works",
    "table.child_standing",
    "table.conditions",
    "table.cosmos",
    "table.crime_cases",
    "table.cult_offices",
    "table.cult_tenets",
    "table.culture_values",
    "table.deep_passages",
    "table.dimensional_events",
    "table.dimensions",
    "table.disease_profiles",
    "table.divine_wounds",
    "table.doctrine_sacraments",
    "table.dwellings",
    "table.endemic_diseases",
    "table.entities",
    "table.entity_flags",
    "table.fertility_uses",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gardens",
    "table.geasa",
    "table.genomes",
    "table.grave_goods",
    "table.griefs",
    "table.holder_levels",
    "table.holder_techniques",
    "table.house_members",
    "table.house_profiles",
    "table.household_members",
    "table.households",
    "table.immunities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.incorporeal_rights",
    "table.injuries",
    "table.insurance_policies",
    "table.insurers",
    "table.item_profiles",
    "table.kin_group_members",
    "table.kin_groups",
    "table.kinship_systems",
    "table.language_profiles",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.lexemes",
    "table.marriages",
    "table.membership_categories",
    "table.memories",
    "table.mind_attributes",
    "table.mind_facets",
    "table.mortal_profiles",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.needs",
    "table.node_births",
    "table.nodes",
    "table.outbreaks",
    "table.passions",
    "table.people_biology",
    "table.people_culture",
    "table.people_reproduction",
    "table.personality_values",
    "table.polity_members",
    "table.polity_profiles",
    "table.population_instruments",
    "table.population_policies",
    "table.pressures",
    "table.prostheses",
    "table.purity",
    "table.region_environment",
    "table.reproductive_courses",
    "table.routes",
    "table.sacraments",
    "table.skills",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.structure_profiles",
    "table.thoughts",
    "table.time_budgets",
    "table.tradition_profiles",
    "table.traits",
    "table.transform_prospects",
    "table.war_sides",
    "table.wars",
    "table.world_domain_hooks",
    "table.worlds",
)
@writes(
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
    "table.bodies",
    "table.body_customs",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.community_stocks",
    "table.conditions",
    "table.designated_heirs",
    "table.entities",
    "table.entity_flags",
    "table.geasa",
    "table.genomes",
    "table.goods_flows",
    "table.griefs",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.injuries",
    "table.marriages",
    "table.memories",
    "table.mind_attributes",
    "table.mortal_profiles",
    "table.name_registry",
    "table.node_births",
    "table.sacraments",
    "table.sons",
    "table.spirit_profiles",
    "table.thoughts",
    "table.transformations",
)
async def couples_bear_children(ctx: TickContext) -> None:
    rules = ctx.rules
    rng = ctx.rng()
    namer = Namer(ctx.session, rules)
    ctx.count("community_marriages", await wed_within_the_community(ctx))
    bonds = await BondIndex.load(ctx.session, COUPLE_KINDS)
    seen: set[frozenset[int]] = set()
    numbers = await PolicyBook.load(ctx)
    for bond in bonds.bonds:
        pair = frozenset((bond.source_node_id, bond.target_node_id))
        if pair in seen:
            continue
        seen.add(pair)
        first = await living_entity(ctx.session, bond.source_node_id)
        second = await living_entity(ctx.session, bond.target_node_id)
        if first is None or second is None or first.entity_type is not EntityType.MORTAL or second.entity_type is not EntityType.MORTAL:
            continue
        if held(first.id) or held(second.id):
            continue
        fertile = await bloodline_fertility(ctx.session, rules, first.id, second.id)
        limit = numbers.child_limit(first.location_id)
        if limit is not None and len(await children_of(ctx.session, first.id)) >= limit:
            ctx.count("births_held_by_child_limit")
            continue
        chance = await couple_chance(ctx, first, second, bond.kind) * fertile * numbers.birth_factor(first.location_id)
        births = 0
        slots = max(1, rules.fertility.years_per_epoch // rules.fertility.birth_spacing_years)
        for slot in range(slots):
            years = slot * rules.fertility.birth_spacing_years
            if births >= rules.fertility.births_per_epoch_cap or not await fertile_after(ctx, first, years) or not await fertile_after(ctx, second, years):
                continue
            if not rng.chance(chance):
                continue
            children = await deliver(ctx, first, second, namer, (slot + rng.random()) / slots)
            births += 1
            if bond.kind is BondKind.LOVES:
                await hidden_birth(ctx, first, second, children)
            if first.status is not EntityStatus.CANON or second.status is not EntityStatus.CANON:
                break
            if limit is not None and len(await children_of(ctx.session, first.id)) >= limit:
                break


async def fertile_after(ctx: TickContext, mortal: EntityRow, years: int) -> bool:
    lifespan = stat_or(mortal, "lifespan", ctx.rules.world_effects.default_lifespan)
    start, end = fertility_window(ctx.rules, await biology_of(ctx.session, mortal), sex_of_stats(mortal), lifespan)
    aged = ctx.environment.aging is not None and ctx.environment.aging.done
    age = (stat(mortal, "age") or 0) - (ctx.rules.time.years_per_epoch - 1 if aged else 0) + years
    return start <= age < end


async def require_living(ctx: TickContext, entity_id: int, types: frozenset[EntityType], label: str) -> EntityRow:
    found = await living_entity(ctx.session, entity_id)
    if found is None or found.entity_type not in types:
        raise ValidationFailedError(f"{label} must be a living record of the right kind.")
    return found


async def bless_with_child(ctx: TickContext, first_id: int, second_id: int) -> EntityRow:
    mortals = frozenset({EntityType.MORTAL})
    first = await require_living(ctx, first_id, mortals, "The first parent")
    second = await require_living(ctx, second_id, mortals, "The second parent")
    if first.id == second.id:
        raise ValidationFailedError("A child needs two parents.")
    return await bear_child(ctx, first, second)


async def raise_notable_by_hand(ctx: TickContext, community_id: int, social_class: SocialClass | None = None, role_key: str | None = None) -> EntityRow:
    community = await require_living(ctx, community_id, frozenset(SOCIETY_TYPES), "The community")
    rng = ctx.rng(seed_of("notable_by_hand", community.id))
    chosen_class = social_class or pick_class(rng.random(), await class_shares(ctx.session, ctx.rules, community.id))
    roles = NOTABLE_ROLES[chosen_class]
    role = next((item for item in roles if item.key == role_key), None) if role_key else rng.pick(roles)
    if role is None:
        raise ValidationFailedError(f"No {role_key} role exists among the {SOCIAL_CLASSES[chosen_class].plural.lower()}.")
    return await raise_notable(ctx, community, chosen_class, role)


async def crown_ruler(ctx: TickContext, community_id: int) -> EntityRow:
    community = await require_living(ctx, community_id, frozenset(COMMUNITY_TYPES), "The community")
    if await has_ruler(ctx, community.id):
        raise ValidationFailedError(f"{community.name} already has a ruler.")
    return await crown(ctx, community)


async def order_village(ctx: TickContext, people_id: int, settlers: int | None = None) -> EntityRow:
    people = await require_living(ctx, people_id, frozenset({EntityType.PEOPLE}), "The people")
    atlas = await RegionAtlas.load(ctx.session)
    region = await living_entity(ctx.session, atlas.top_region(people.id))
    if region is None:
        raise ValidationFailedError(f"{people.name} lives in no region.")
    population = stat(people, "population") or 0
    migrants = (
        village_migrants(ctx.rules, population) if settlers is None else min(settlers, max(0, population - ctx.rules.deep_world.village_people_remainder))
    )
    if migrants < ctx.rules.deep_world.village_min_population:
        raise ValidationFailedError(f"{people.name} is too small to send out settlers.")
    existing = len(await kin_settlements(ctx, atlas, people))
    return await found_settlement(ctx, atlas, people, region, migrants=migrants, existing=existing, namer=Namer(ctx.session, ctx.rules))


async def trigger_ethnogenesis(ctx: TickContext, settlement_id: int) -> EntityRow:
    settlement = await require_living(ctx, settlement_id, frozenset({EntityType.SETTLEMENT}), "The settlement")
    ancestor = await first_ancestor(ctx, settlement)
    if ancestor is None:
        raise ValidationFailedError(f"{settlement.name} descends from no living community.")
    if await birthed_people(ctx, settlement.id):
        raise ValidationFailedError(f"A people already sprang from {settlement.name}.")
    return await ethnogenesis(ctx, await RegionAtlas.load(ctx.session), settlement, ancestor, Namer(ctx.session, ctx.rules))


async def awaken_species(ctx: TickContext, species_id: int) -> EntityRow:
    species = await require_living(ctx, species_id, frozenset({EntityType.SPECIES}), "The species")
    if await has_flag(ctx.session, species.id, EntityFlag.SPECIES_BECAME_PEOPLE):
        raise ValidationFailedError(f"{species.name} already became a people.")
    return await uplift(ctx, await RegionAtlas.load(ctx.session), species)


COUPLE_PHASES = (Phase("couple_births", couples_bear_children),)
SPONTANEOUS_PHASES = (Phase("spontaneous_births", spontaneous_births),)
PHASES = COUPLE_PHASES + SPONTANEOUS_PHASES
