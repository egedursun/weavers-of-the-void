import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sqlalchemy import select

from aerona.constants.units import PERCENT
from aerona.core.grammar import several
from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.repositories.entities import EntityRepository
from aerona.db.repositories.nodes import NodeRepository
from aerona.db.repositories.sons import SonRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.faith import CultDoctrineRow
from aerona.db.tables.mind import PressureRow
from aerona.db.tables.routes import JourneyRow
from aerona.db.tables.sons import SonRow
from aerona.db.write_guard import held, unheld
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.chronicle import ChronicleKind, FeedCategory
from aerona.domain.enums.culture import LanguageRegister
from aerona.domain.enums.entity import COMMUNITY_TYPES, SOCIETY_TYPES, EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.interpretation import InterpretedEvent
from aerona.domain.enums.mind import MemoryKind, PressureKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.polity import ClauseKind, LawKind
from aerona.domain.enums.son import SonStatus
from aerona.domain.enums.travel import JourneyStatus
from aerona.domain.enums.war import WarCause
from aerona.domain.models.entity_stats import CultStats
from aerona.engine.context import TickContext
from aerona.engine.divine.politics import god_grudge
from aerona.engine.divine.standing import neglect_of
from aerona.engine.divine_conceptions.conception import syncretism_fit
from aerona.engine.dominion.book import DominionBook
from aerona.engine.economy.routes import link_partners
from aerona.engine.faith.book import FaithBook
from aerona.engine.faith.zealotry import drifted, record_heresy
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.interpretation.work import interpret, reach_of
from aerona.engine.lore.language import intelligibility, interpreter, register_barrier, tongues_of
from aerona.engine.lore.traditions import absorb_festivals
from aerona.engine.mind.book import ValueIndex
from aerona.engine.mind.drives import zeal_drive
from aerona.engine.mind.hooks import converted
from aerona.engine.mind.space import DISTANCE_MAX, NEUTRAL_DISTANCE, value_distance
from aerona.engine.phase import Phase
from aerona.engine.polity.accords import clause_pairs
from aerona.engine.polity.laws import LawBook
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.faith import FaithIndex, change_religion, faith_dominance, faith_shares
from aerona.engine.primitives.numbers import clamp_float, clamp_int, fraction, round_half_up, scaled_cap
from aerona.engine.primitives.queries import canon, flags_by_entity, spoken_language
from aerona.engine.primitives.records import RecordSpec, create_record
from aerona.engine.primitives.stats import set_stats, stat_or
from aerona.engine.primitives.thresholds import relative_threshold
from aerona.engine.recording.record import record
from aerona.engine.services.community_relations import lend_settlement_values
from aerona.engine.services.war import declare_war
from aerona.rules.registry import Rules
from aerona.rules.registry.religion import ReligionRules

SCHISM_SUFFIX = "Schismatics"
SCHISM_SUBTYPE = "separatist sect"
ROMAN_TAIL = re.compile(r"\s+[IVXLCDM]+$")
GODLESS_TYPES = frozenset({EntityType.PEOPLE, EntityType.SETTLEMENT, EntityType.FACTION})
BLOCKING_GODLESS_FLAGS = (EntityFlag.GODLESS, EntityFlag.SEEKING_GOD, EntityFlag.WORSHIPS_PLANET)


def schism_root(name: str) -> str:
    root = name.strip()
    for _ in range(PERCENT):
        stripped = ROMAN_TAIL.sub("", root).strip()
        if stripped.endswith(SCHISM_SUFFIX):
            stripped = stripped[: -len(SCHISM_SUFFIX)].strip()
        if stripped == root or not stripped:
            break
        root = stripped
    return root


def schism_candidate(sons: Sequence[SonRow], old_patron: int | None, world_id: int) -> SonRow | None:
    active = [son for son in sons if son.status is SonStatus.ACTIVE and son.id != old_patron]
    local = [son for son in active if son.current_world_id == world_id]
    pool = local or active
    return max(pool, key=lambda son: (son.charisma, -son.id)) if pool else None


def schism_eligible(ctx: TickContext, cult: EntityRow, threshold: float) -> bool:
    settings = ctx.rules.religion
    followers = stat_or(cult, "followers", 0)
    age = ctx.epoch - cult.birth_epoch
    if followers < threshold or age < settings.schism_min_age:
        return False
    zealous = stat_or(cult, "zeal", 0) >= settings.schism_zealotry
    return zealous or (followers >= settings.schism_large_followers and age >= settings.schism_large_min_age)


async def split_cult(ctx: TickContext, cult: EntityRow, candidate: SonRow, old_patron: int | None) -> EntityRow:
    settings = ctx.rules.religion
    followers = stat_or(cult, "followers", 0)
    split = round_half_up(followers * fraction(settings.schism_split_pct))
    set_stats(cult, followers=max(1, followers - split))
    unknown = ctx.rules.world_effects.unknown_stat
    sect = await create_record(
        ctx,
        RecordSpec(
            name=f"{schism_root(cult.name)} {SCHISM_SUFFIX}",
            entity_type=EntityType.CULT,
            stats=CultStats(
                followers=max(1, split),
                zeal=clamp_int(stat_or(cult, "zeal", 0) + settings.schism_zealotry_gain, 0, PERCENT),
                influence=clamp_int(stat_or(cult, "influence", unknown) - settings.schism_influence_loss, 0, PERCENT),
            ),
            body=f"A schism occurred within {cult.name}; {several(split, 'follower', 'followers')} broke away and turned to {candidate.name}.",
            power=max(ctx.rules.world_effects.split_min_power, cult.power_level - 1),
            world_id=cult.world_id,
            location_id=cult.location_id,
            subtype=SCHISM_SUBTYPE,
        ),
    )
    await declare_war(ctx, sect.id, cult.id, "schism", cause=WarCause.SCHISM)
    bonds = BondRepository(ctx.session)
    await bonds.connect(BondDraft(sect.id, candidate.id, BondKind.WORSHIPS, ctx.epoch, "schism"))
    language = await spoken_language(ctx.session, cult.id)
    if language is not None:
        await bonds.connect(BondDraft(sect.id, language.id, BondKind.SPEAKS, ctx.epoch, "the tongue of the old cult"))
    sons = SonRepository(ctx.session)
    if old_patron is not None and await sons.get(old_patron) is not None:
        await sons.change_relation(old_patron, candidate.id, -settings.schism_patron_relation)
    await record(
        ctx,
        "religion.schism",
        roles={IncidentRole.SUBJECT: cult.id, IncidentRole.RECEIVER: candidate.id, IncidentRole.PRODUCT: sect.id},
        facts={"split": split},
        kind=ChronicleKind.WORSHIP,
        son_id=candidate.id,
    )
    return sect


@reads(
    "cult.followers",
    "cult.influence",
    "cult.zeal",
    "table.bonds",
    "table.ciphers",
    "table.creator",
    "table.cult_doctrines",
    "table.deep_passages",
    "table.deterrence_postures",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.incident_participants",
    "table.incidents",
    "table.league_members",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.reverences",
    "table.signal_links",
    "table.son_relations",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.vassalages",
    "table.war_sides",
    "table.wars",
    "table.world_maps",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "cult.followers",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.cult_doctrines",
    "table.entities",
    "table.heresies",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.messages",
    "table.name_registry",
    "table.node_births",
    "table.son_relations",
)
async def schisms(ctx: TickContext) -> None:
    settings = ctx.rules.religion
    cults = await canon(ctx.session, [EntityType.CULT])
    threshold = relative_threshold(cults, "followers", fraction(settings.schism_top_pct), settings.schism_min_followers, settings.schism_always_followers)
    faith = await FaithIndex.load(ctx.session)
    sons = list(faith.sons.values())
    rng = ctx.rng("schism")
    split = 0
    cap = scaled_cap(settings.schism_cap, settings.schism_cap_cult_divisor, len(cults))
    for cult in rng.shuffled(unheld(cults)):
        if split >= cap:
            break
        heretical = await drifted(ctx, cult.id)
        if not heretical and not schism_eligible(ctx, cult, threshold(cult)):
            continue
        zealous = heretical or stat_or(cult, "zeal", 0) >= settings.schism_zealotry
        if not rng.chance(settings.schism_zealous_chance if zealous else settings.schism_large_chance):
            continue
        old_patron = faith.patron(cult.id)
        candidate = schism_candidate(sons, old_patron, cult.world_id)
        if candidate is None or held(candidate.id):
            continue
        sect = await split_cult(ctx, cult, candidate, old_patron)
        await record_heresy(ctx, sect, cult.id)
        split += 1
    ctx.count("schisms", split)


@reads(
    "people.piety",
    "settlement.piety",
    "table.bonds",
    "table.creator",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.nodes",
    "table.reverences",
    "table.sons",
    "table.stars",
    "table.worlds",
)
@writes("table.chronicle", "table.chronicle_entities", "table.entity_flags", "table.incident_participants", "table.incidents")
async def godlessness(ctx: TickContext) -> None:
    settings = ctx.rules.religion
    faith = await FaithIndex.load(ctx.session)
    blocked: set[int] = set()
    for flag in BLOCKING_GODLESS_FLAGS:
        blocked |= await flags_by_entity(ctx.session, flag)
    rng = ctx.rng("godless")
    repository = EntityRepository(ctx.session)
    turned = 0
    for entity in await canon(ctx.session, GODLESS_TYPES):
        if held(entity.id) or entity.id in blocked or faith.patron(entity.id) is not None or faith.worships_anything(entity.id):
            continue
        if stat_or(entity, "piety", ctx.rules.world_effects.unknown_piety) >= settings.godlessness_piety:
            continue
        if not rng.chance(settings.godlessness_chance):
            continue
        await repository.add_flag(entity.id, EntityFlag.GODLESS, ctx.epoch)
        turned += 1
        await record(ctx, "religion.godless", roles={IncidentRole.SUBJECT: entity.id}, kind=ChronicleKind.WORSHIP)
    ctx.count("godless", turned)


@dataclass
class WorshipShares:
    weights: dict[int, float] = field(default_factory=lambda: defaultdict(float))
    faith: dict[int, float] = field(default_factory=dict)

    @classmethod
    def count(cls, rules: Rules, communities: Sequence[EntityRow], faith: FaithIndex) -> "WorshipShares":
        shares = cls()
        reverence = fraction(rules.religion.reverence_weight_pct)
        for community in communities:
            patron = faith.patron(community.id)
            if patron is not None:
                shares.weights[patron] += 1
            for god in faith.reverences(community.id):
                shares.weights[god] += reverence
        return shares

    def dominance(self, rules: Rules, god_id: int) -> float:
        total = sum(self.weights.values())
        share = self.weights.get(god_id, 0.0) / total * PERCENT if total else 0.0
        return faith_dominance(rules, god_id, self.faith, share)

    def move(self, old: int | None, new: int) -> None:
        self.weights[new] += 1
        if old is not None:
            self.weights[old] = max(0.0, self.weights[old] - 1)


@dataclass(frozen=True)
class ConversionSource:
    god_id: int
    pull: float
    reason: str
    converter_id: int | None = None


@dataclass(frozen=True)
class SpreadWorld:
    faith: FaithIndex
    atlas: RegionAtlas
    cults: Sequence[EntityRow]
    communities: Sequence[EntityRow]
    flags: Mapping[EntityFlag, set[int]]
    values: ValueIndex = field(default_factory=ValueIndex)
    impiety: Mapping[int, int] = field(default_factory=dict)
    zeal: Mapping[int, float] = field(default_factory=dict)
    roads: Mapping[int, Mapping[int, float]] = field(default_factory=dict)
    churches: FaithBook | None = None
    journeys: Mapping[int, Sequence[int]] = field(default_factory=dict)


def god_kinship(world: SpreadWorld, first: int, second: int) -> float:
    one, other = world.values.of(first), world.values.of(second)
    return (DISTANCE_MAX - value_distance(one, other)) / NEUTRAL_DISTANCE if one and other else 1.0


def doctrine_fit(rules: Rules, world: SpreadWorld, cult: EntityRow, community: EntityRow) -> float:
    doctrine, culture = world.values.of(cult.id), world.values.of(community.id)
    closeness = (DISTANCE_MAX - value_distance(doctrine, culture)) / NEUTRAL_DISTANCE if doctrine and culture else 1.0
    lift = 1 + world.impiety.get(community.id, 0) / DISTANCE_MAX * rules.needs.conversion_impiety_pct / PERCENT
    return closeness * lift


def preaching_pull(rules: Rules, cult: EntityRow, community: EntityRow) -> float:
    settings = rules.religion
    population = stat_or(community, "population", 0)
    follower_pull = stat_or(cult, "followers", 0) / max(settings.preach_follower_min_divisor, population * settings.preach_population_mult)
    return (
        fraction(settings.preach_base_pct)
        + stat_or(cult, "influence", 0) / settings.preach_influence_divisor
        + min(fraction(settings.preach_follower_max_pct), follower_pull)
    )


def conversion_sources(rules: Rules, community: EntityRow, world: SpreadWorld, seeker: bool) -> list[ConversionSource]:
    old = world.faith.patron(community.id)
    sources: list[ConversionSource] = []
    for cult in world.cults:
        god = world.faith.living_patron_son(cult.id)
        if god is None or god.id == old or cult.world_id != community.world_id or not world.atlas.adjacent(cult.id, community.id):
            continue
        church = world.churches.churches.get(cult.id) if world.churches is not None else None
        zealous = rules.doctrine.proselytism_pct / PERCENT if church is not None and church.holds(TenetKind.PROSELYTISM) else 1.0
        sources.append(
            ConversionSource(
                god.id,
                preaching_pull(rules, cult, community) * doctrine_fit(rules, world, cult, community) * world.zeal.get(cult.id, 1.0) * zealous,
                f"through the sermons of {cult.name}",
                cult.id,
            )
        )
    sources.extend(missions(rules, community, world, old))
    if seeker:
        for neighbour in world.communities:
            god = world.faith.living_patron_son(neighbour.id)
            if neighbour.id == community.id or god is None or god.id == old or neighbour.world_id != community.world_id:
                continue
            if world.atlas.adjacent(neighbour.id, community.id):
                sources.append(ConversionSource(god.id, fraction(rules.religion.seeker_pull_chance), f"from its neighbour {neighbour.name}", neighbour.id))
    for partner_id, weight in sorted(world.roads.get(community.id, {}).items()):
        god = world.faith.living_patron_son(partner_id)
        partner = next((item for item in world.communities if item.id == partner_id), None)
        if god is None or god.id == old or partner is None:
            continue
        pull = fraction(rules.trade_routes.missionary_pct) * weight * (1 + fraction(rules.religion.conversion_seeker_bonus_pct) if seeker else 1)
        sources.append(ConversionSource(god.id, pull, f"from missionaries who came with the traders of {partner.name}", partner.id))
    return sources


def missions(rules: Rules, community: EntityRow, world: SpreadWorld, old: int | None) -> list[ConversionSource]:
    if world.churches is None:
        return []
    table = rules.missions
    rival = world.churches.church_of(community.id) if old is not None else None
    rival_quality = rival.doctrine.clergy_quality if rival is not None and rival.doctrine is not None else 0
    found: list[ConversionSource] = []
    for partner_id in sorted(world.roads.get(community.id, {})):
        church = world.churches.church_of(partner_id)
        if church is None or church.god is None or church.god.id == old or church.doctrine is None or not church.holds(TenetKind.PROSELYTISM):
            continue
        skill = church.doctrine.clergy_quality / PERCENT * table.skill_pct / PERCENT
        miracles = (church.doctrine.zeal_parts.get("miracles of the god", 0) > 0) * table.miracle_pct / PERCENT
        pull = fraction(table.base_pct) * doctrine_fit(rules, world, church.cult, community) * (1 + skill + miracles)
        pull -= rival_quality / PERCENT * table.rival_clergy_pct / PERCENT * fraction(table.base_pct)
        if pull > 0:
            found.append(ConversionSource(church.god.id, pull, f"through the missionaries of {church.cult.name}", church.cult.id))
    for cult_id in sorted(set(world.journeys.get(community.id, ()))):
        church = world.churches.churches.get(cult_id)
        if church is None or church.god is None or church.god.id == old or church.doctrine is None or not church.holds(TenetKind.PROSELYTISM):
            continue
        skill = church.doctrine.clergy_quality / PERCENT * table.skill_pct / PERCENT
        pull = fraction(table.journey_pct) * doctrine_fit(rules, world, church.cult, community) * (1 + skill)
        pull -= rival_quality / PERCENT * table.rival_clergy_pct / PERCENT * fraction(table.journey_pct)
        if pull > 0:
            found.append(ConversionSource(church.god.id, pull, f"through the missionaries who came on the journeys of {church.cult.name}", church.cult.id))
    return sorted(found, key=lambda item: -item.pull)[: table.cap]


async def journey_missions(ctx: TickContext, book: FaithBook, atlas: RegionAtlas, communities: Sequence[EntityRow]) -> dict[int, list[int]]:
    arrived = await ctx.session.scalars(
        select(JourneyRow).where(
            JourneyRow.status == JourneyStatus.ARRIVED,
            JourneyRow.end_epoch.is_not(None),
            JourneyRow.end_epoch >= ctx.epoch - ctx.rules.missions.journey_epochs,
        )
    )
    found: dict[int, list[int]] = defaultdict(list)
    for journey in arrived:
        god = book.faith.patron(journey.traveller_entity_id)
        preachers = [church for church in book.by_god.get(god or -1, []) if church.holds(TenetKind.PROSELYTISM)]
        landing = journey.result_entity_id or journey.traveller_entity_id
        if not preachers:
            continue
        for community in communities:
            if community.world_id == journey.destination_world_id and (community.id == landing or atlas.same_cell(community.id, landing)):
                found[community.id].extend(church.cult.id for church in preachers)
    return found


async def preaching_barrier(ctx: TickContext, converter_id: int, community_id: int) -> float:
    doctrine = await ctx.session.get(CultDoctrineRow, converter_id)
    if doctrine is None or doctrine.liturgical_language_id is None:
        return await register_barrier(ctx.session, ctx.rules, converter_id, community_id, ctx.epoch, ours=LanguageRegister.LITURGICAL)
    theirs = await tongues_of(ctx.session, community_id)
    liturgy = doctrine.liturgical_language_id
    if not theirs or liturgy in theirs:
        return 1.0
    best = max([await intelligibility(ctx.session, ctx.rules, liturgy, other, ctx.epoch) for other in theirs] or [PERCENT])
    floor = ctx.rules.interpreters.barrier_floor_pct / PERCENT
    if best >= PERCENT:
        return 1.0
    if await interpreter(ctx.session, ctx.rules, converter_id, community_id):
        return reach_of(ctx, await interpret(ctx, InterpretedEvent.SERMON, converter_id, community_id))
    return floor + (1 - floor) * best / PERCENT


async def conceived_fit(ctx: TickContext, world: SpreadWorld, community_id: int, god_id: int) -> float:
    if world.churches is None:
        return 1.0
    holder = world.churches.church_of(community_id)
    newcomer = next(iter(world.churches.by_god.get(god_id, [])), None)
    cults = (holder.cult.id if holder is not None else None, newcomer.cult.id if newcomer is not None else None)
    return await syncretism_fit(ctx.session, ctx.rules.divine_conceptions.syncretism_fit_pct, *cults)


def syncretism_weight(rules: Rules, world: SpreadWorld, community_id: int, god_id: int) -> float:
    if world.churches is None:
        return 1.0
    holder = world.churches.church_of(community_id)
    newcomer = next(iter(world.churches.by_god.get(god_id, [])), None)
    for church in (holder, newcomer):
        if church is not None and church.holds(TenetKind.EXCLUSIVITY):
            return rules.doctrine.exclusive_syncretism_pct / PERCENT
    if any(church is not None and church.holds(TenetKind.SYNCRETIC_OPENNESS) for church in (holder, newcomer)):
        return rules.doctrine.open_syncretism_pct / PERCENT
    return 1.0


def tolerance(ctx: TickContext, laws: LawBook, community_id: int) -> float:
    level = laws.param(community_id, LawKind.RELIGIOUS_TOLERANCE, "level")
    table = ctx.rules.legislation
    if level == "free":
        return table.tolerance_spread_pct / PERCENT
    if level == "persecution":
        return table.persecution_spread_pct / PERCENT
    return 1.0


def best_source(
    rules: Rules, sources: Sequence[ConversionSource], old: int | None, seeker: bool, world: tuple[FaithIndex, WorshipShares]
) -> ConversionSource | None:
    faith, shares = world
    settings = rules.religion
    best: ConversionSource | None = None
    for source in sources:
        bonus = (faith.god_fame(source.god_id) - faith.god_fame(old)) / settings.conversion_renown_divisor
        seeking = fraction(settings.conversion_seeker_bonus_pct) if seeker else 0.0
        pull = clamp_float(source.pull + bonus + seeking, 0.0, fraction(settings.conversion_chance_cap)) * shares.dominance(rules, source.god_id)
        if best is None or pull > best.pull:
            best = ConversionSource(source.god_id, pull, source.reason, source.converter_id)
    return best


def god_name(faith: FaithIndex, god_id: int | None) -> str:
    if god_id is None:
        return "no god"
    son = faith.sons.get(god_id)
    return son.name if son is not None else "the Creator"


async def _announce(ctx: TickContext, community: EntityRow, faith: FaithIndex, old: int | None, chosen: ConversionSource, *, syncretic: bool) -> None:
    son_id = chosen.god_id if chosen.god_id in faith.sons else None
    await record(
        ctx,
        "religion.syncretism" if syncretic else "religion.conversion",
        roles={IncidentRole.SUBJECT: community.id, IncidentRole.TARGET: chosen.god_id, IncidentRole.PREDECESSOR: old},
        facts={
            "new_faith": god_name(faith, chosen.god_id),
            "old_faith": god_name(faith, old),
            "reason": chosen.reason,
            **({"forsaken": god_name(faith, old)} if old is not None and not syncretic else {}),
        },
        son_id=son_id,
        feed=FeedCategory.WORLD,
        kind=ChronicleKind.WORSHIP,
    )
    if not syncretic:
        await god_grudge(ctx, old, chosen.god_id, MemoryKind.STOLE_FAITHFUL, f"took {community.name} from {god_name(faith, old)}")


@reads(
    "cult.followers",
    "cult.influence",
    "people.population",
    "settlement.population",
    "table.bonds",
    "table.cult_doctrines",
    "table.cult_tenets",
    "table.culture_values",
    "table.divine_standing",
    "table.entity_flags",
    "table.journeys",
    "table.language_intelligibility",
    "table.language_profiles",
    "table.language_registers",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.lexemes",
    "table.memories",
    "table.minds",
    "table.nodes",
    "table.personality_values",
    "table.polity_members",
    "table.pressures",
    "table.reverences",
    "table.skills",
    "table.speaker_cohorts",
    "table.trade_flows",
    "table.trade_route_profiles",
    "table.trade_route_regions",
    "table.trade_route_tolls",
    "table.traits",
    "table.treaty_clauses",
    "table.world_maps",
    "trade_route.culture",
)
@writes(
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.incident_participants",
    "table.incidents",
    "table.language_intelligibility",
    "table.memories",
    "table.reverences",
)
def spread_caps(settings: ReligionRules, communities: int) -> tuple[int, int]:
    divisor = settings.conversion_cap_community_divisor
    return scaled_cap(settings.conversion_cap, divisor, communities), scaled_cap(settings.syncretism_cap, divisor, communities)


def nearness(ctx: TickContext, dominion: DominionBook, atlas: RegionAtlas, community: EntityRow, god_id: int) -> float:
    return 1 + dominion.share(atlas.top_region(community.id), god_id) * ctx.rules.dominion.conversion_pct / PERCENT / PERCENT


@reads(
    "cult.followers",
    "cult.influence",
    "people.population",
    "settlement.population",
    "table.bonds",
    "table.creator",
    "table.cult_doctrines",
    "table.cult_tenets",
    "table.culture_values",
    "table.deep_passages",
    "table.dimensions",
    "table.divine_standing",
    "table.dominions",
    "table.entities",
    "table.entity_flags",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.god_designs",
    "table.god_scales",
    "table.incident_participants",
    "table.journeys",
    "table.language_registers",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.node_births",
    "table.nodes",
    "table.personality_values",
    "table.polity_members",
    "table.pressures",
    "table.region_dominion",
    "table.reverences",
    "table.skills",
    "table.son_relations",
    "table.sons",
    "table.speaker_cohorts",
    "table.stars",
    "table.trade_flows",
    "table.trade_route_profiles",
    "table.trade_route_regions",
    "table.trade_route_tolls",
    "table.tradition_profiles",
    "table.traits",
    "table.treaty_clauses",
    "table.worlds",
    "trade_route.culture",
)
@writes(
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.memories",
    "table.son_relations",
)
async def religion_spread(ctx: TickContext) -> None:
    settings = ctx.rules.religion
    session = ctx.session
    faith = await FaithIndex.load(session)
    communities = await canon(session, COMMUNITY_TYPES)
    flags = {flag: await flags_by_entity(session, flag) for flag in (EntityFlag.GODLESS, EntityFlag.SEEKING_GOD)}
    values = await ValueIndex.load(session)
    await lend_settlement_values(session, values, {community.id for community in communities})
    book = await FaithBook.load(session)
    atlas = await RegionAtlas.load(session)
    world = SpreadWorld(
        faith,
        atlas,
        [cult for cult in communities if cult.entity_type is EntityType.CULT and faith.living_patron_son(cult.id) is not None],
        [community for community in communities if community.entity_type in SOCIETY_TYPES],
        flags,
        values,
        {row.entity_id: row.value for row in await session.scalars(select(PressureRow).where(PressureRow.pressure == PressureKind.IMPIETY))},
        {cult.id: await zeal_drive(session, ctx.rules, cult.id) for cult in communities if cult.entity_type is EntityType.CULT},
        await link_partners(ctx),
        book,
        await journey_missions(ctx, book, atlas, communities),
    )
    shares = WorshipShares.count(ctx.rules, communities, faith)
    shares.faith = await faith_shares(session)
    creator_id, dominion = await NodeRepository(session).creator_id(), await DominionBook.load(session)
    rng, laws, free_pairs = ctx.rng("spread"), await LawBook.load(session), await clause_pairs(session, ClauseKind.RELIGIOUS_FREEDOM)
    conversions = syncretisms = 0
    conversion_cap, syncretism_cap = spread_caps(settings, len(world.communities))
    for community in ctx.rng("order").shuffled(world.communities):
        if conversions >= conversion_cap and syncretisms >= syncretism_cap:
            break
        if community.status is not EntityStatus.CANON or held(community.id):
            continue
        old = faith.patron(community.id)
        if old is not None and old == creator_id:
            continue
        seeker = old is None or community.id in flags[EntityFlag.SEEKING_GOD] or community.id in flags[EntityFlag.GODLESS]
        chosen = best_source(ctx.rules, conversion_sources(ctx.rules, community, world, seeker), old, seeker, (faith, shares))
        understood = await preaching_barrier(ctx, chosen.converter_id, community.id) if chosen is not None and chosen.converter_id is not None else 1.0
        freedom = chosen is not None and chosen.converter_id is not None and frozenset((chosen.converter_id, community.id)) in free_pairs
        lenience = ctx.rules.legislation.tolerance_spread_pct / PERCENT if freedom else tolerance(ctx, laws, community.id)
        drift = 1 + (await neglect_of(ctx, community.id, old) if old is not None else 0) * ctx.rules.divine_standing.neglect_conversion_pct / PERCENT / PERCENT
        if chosen is None or not rng.probability(
            min(1.0, chosen.pull * understood * lenience * drift * nearness(ctx, dominion, atlas, community, chosen.god_id))
        ):
            continue
        weight = syncretism_weight(ctx.rules, world, community.id, chosen.god_id) * await conceived_fit(ctx, world, community.id, chosen.god_id)
        syncretic = old is not None and not seeker and rng.chance(settings.syncretism_pct * god_kinship(world, old, chosen.god_id) * weight)
        if (syncretisms if syncretic else conversions) >= (syncretism_cap if syncretic else conversion_cap):
            continue
        if not await change_religion(ctx.session, community, chosen.god_id, ctx.epoch, chosen.reason, syncretic=syncretic, faith=faith):
            continue
        if syncretic:
            syncretisms += 1
        else:
            conversions += 1
            shares.move(old, chosen.god_id)
        await _announce(ctx, community, faith, old, chosen, syncretic=syncretic)
        if chosen.converter_id is not None:
            await converted(ctx, community.id, chosen.converter_id, note=chosen.reason)
            for festival in await absorb_festivals(ctx, community, chosen.converter_id):
                ctx.count("festivals_absorbed")
                await record(
                    ctx,
                    "lore.festival_absorbed",
                    roles={IncidentRole.ACTOR: community.id, IncidentRole.SUBJECT: festival.id, IncidentRole.AUTHORITY: chosen.converter_id},
                )
    ctx.count("conversions", conversions)
    ctx.count("syncretisms", syncretisms)


PHASES = (
    Phase("schisms", schisms),
    Phase("godlessness", godlessness),
    Phase("religion_spread", religion_spread),
)
