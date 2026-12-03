import math
from contextvars import ContextVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.medicine import MEDICINE, tier_of
from aerona.constants.units import PERCENT
from aerona.db.tables.disease import DiseaseProfileRow, OutbreakRow
from aerona.db.tables.ecology import SpeciesProfileRow
from aerona.db.tables.entities import EntityRow, EntityTraitRow
from aerona.db.tables.environment import RegionEnvironmentRow
from aerona.db.tables.sons import SonRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.disease import ClimateMoisture, ClimateWarmth, OutbreakStatus, SpreadPath
from aerona.domain.enums.divine import DomainHook
from aerona.domain.enums.ecology import SpeciesClass
from aerona.domain.enums.environment import TemperatureBand
from aerona.domain.enums.evolution import PlagueResponse
from aerona.domain.enums.mortal import HarshnessScale
from aerona.domain.enums.society import CreatureTrait, KnowledgeBranch
from aerona.domain.enums.son import SonStatus
from aerona.engine.context import TickContext
from aerona.engine.disease.book import DiseaseBook
from aerona.engine.disease.emergence import COLD_BANDS, DRY, WARM_BANDS, WET, new_disease
from aerona.engine.disease.vectors import Spot, crowd_weight, host_factor, sanitation_weight, vector_factor
from aerona.engine.gods.progress import cap_gained_essence
from aerona.engine.lore.truth import truth_factor
from aerona.engine.primitives.harshness import harshness
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.medicine_tiers import known_tier
from aerona.engine.primitives.numbers import clamp_int
from aerona.engine.primitives.queries import connect
from aerona.engine.primitives.stats import set_stats, stat, stat_or
from aerona.rules.registry import Rules

STRIKING: ContextVar[DiseaseProfileRow | None] = ContextVar("striking_disease", default=None)
FACTOR_FLOOR, FACTOR_CEILING = 0.05, 6.0
HALF_FACTOR = 0.5
SEVERITY_LOCK = "severity"
STATUS_LOCK = "status"
INFECTED_LOCK = "infected"
DEAD_LOCK = "dead"
QUARANTINE_LOCK = "quarantined"
OUTBREAK_LOCKS = (SEVERITY_LOCK, STATUS_LOCK, INFECTED_LOCK, DEAD_LOCK, QUARANTINE_LOCK)


async def disease_for(ctx: TickContext, book: DiseaseBook, region: EntityRow, *, quiet: bool = False) -> EntityRow:
    rng = ctx.rng(f"disease.for.{region.id}")
    nearby = {region.id, *book.atlas.neighbour_regions(region.id)}
    known = sorted(
        {row.disease_entity_id for place in nearby for row in book.endemic.get(place, [])}
        | {item.disease_entity_id for item in book.outbreaks if item.region_entity_id in nearby}
        | {disease_id for disease_id, profile in book.profiles.items() if profile.origin_region_id in nearby}
    )
    known = [disease_id for disease_id in known if disease_id in book.diseases]
    if known and rng.chance(ctx.rules.epidemiology.reuse_disease_chance):
        return book.diseases[rng.pick(known)]
    return await new_disease(ctx, book, region, path=SpreadPath.ORIGIN, host=await host_for(ctx, book, region.id), quiet=quiet)


async def host_for(ctx: TickContext, book: DiseaseBook, region_id: int) -> EntityRow | None:
    table = ctx.rules.epidemiology
    bearers = set(await ctx.session.scalars(select(EntityTraitRow.entity_id).where(EntityTraitRow.trait == CreatureTrait.PLAGUE_BEARER)))
    animals = set(await ctx.session.scalars(select(SpeciesProfileRow.species_entity_id).where(SpeciesProfileRow.species_class != SpeciesClass.PLANT)))
    found = sorted(
        (
            (species_id in bearers, abundance, species_id)
            for (species_id, place), abundance in book.ranges.items()
            if place == region_id and species_id in animals | bearers
        ),
        reverse=True,
    )
    if not found:
        return None
    bearing, abundance, species_id = found[0]
    chance = table.host_emergence_pct * min(PERCENT, abundance) / PERCENT * (1.0 if bearing else table.common_host_pct / PERCENT)
    if not ctx.rng(f"disease.host.{region_id}.{len(book.diseases)}").chance(chance):
        return None
    return await ctx.session.get(EntityRow, species_id)


def warmth_fit(warmth: ClimateWarmth, ground: RegionEnvironmentRow) -> int:
    if warmth is ClimateWarmth.ANY:
        return 0
    fits = ground.temperature_band in (WARM_BANDS if warmth is ClimateWarmth.WARM else COLD_BANDS)
    opposed = ground.temperature_band in (COLD_BANDS if warmth is ClimateWarmth.WARM else WARM_BANDS | {TemperatureBand.TEMPERATE})
    return 1 if fits else -1 if opposed else 0


def moisture_fit(moisture: ClimateMoisture, ground: RegionEnvironmentRow) -> int:
    if moisture is ClimateMoisture.ANY:
        return 0
    wet, dry = ground.wetland >= WET, ground.rainfall <= DRY
    if moisture is ClimateMoisture.WET:
        return 1 if wet else -1 if dry else 0
    return 1 if dry else -1 if wet else 0


def climate_fit(rules: Rules, profile: DiseaseProfileRow, ground: RegionEnvironmentRow | None) -> float:
    if ground is None:
        return 1.0
    axes = [axis for axis in (profile.affinity_warmth.value, profile.affinity_moisture.value) if axis != "any"]
    if not axes:
        return 1.0
    score = (warmth_fit(profile.affinity_warmth, ground) + moisture_fit(profile.affinity_moisture, ground)) / len(axes)
    if score >= 0:
        return 1 + score * (rules.disease.affinity_fit_pct - PERCENT) / PERCENT
    return 1 + score * (PERCENT - rules.disease.affinity_misfit_pct) / PERCENT


def tolerance_fit(profile: DiseaseProfileRow, ground: RegionEnvironmentRow | None) -> float:
    if ground is None:
        return 1.0
    if ground.temperature_band in COLD_BANDS:
        return HALF_FACTOR + profile.cold_tolerance / PERCENT
    if ground.temperature_band in WARM_BANDS:
        return HALF_FACTOR + profile.heat_tolerance / PERCENT
    return 1.0


def resisted(rules: Rules, profile: DiseaseProfileRow, kept: float) -> float:
    return kept + (1 - kept) * profile.resistance / PERCENT * rules.pathogen_evolution.resistance_pct / PERCENT


def answered(rules: Rules, responses: set[PlagueResponse]) -> float:
    table = rules.plague_responses
    factor = 1.0
    for response, share in (
        (PlagueResponse.QUARANTINE, -table.quarantine_spread_pct),
        (PlagueResponse.BURN_DEAD, -table.burn_spread_pct),
        (PlagueResponse.EXPEL_SICK, -table.expel_spread_pct),
        (PlagueResponse.PRAYER, table.prayer_spread_pct),
    ):
        if response in responses:
            factor *= 1 + share / PERCENT
    return max(0.0, factor)


def virgin(book: DiseaseBook, community: EntityRow, disease_id: int) -> bool:
    if book.met_before(community.id, disease_id):
        return False
    seen = any(key[1] == disease_id for key in book.immunity) or any(row.disease_entity_id == disease_id for rows in book.endemic.values() for row in rows)
    return seen


async def lethality_factor(session: AsyncSession, book: DiseaseBook, disease_id: int, communities: list[EntityRow], knowledge: KnowledgeMap) -> float:
    table = book.rules.epidemiology
    profile = book.profiles.get(disease_id)
    if profile is None:
        return 1.0
    base = profile.lethality / table.neutral_lethality
    weight = 0.0
    total = 0.0
    for community in communities:
        people = max(1, stat(community, "population") or 0)
        factor = 1 - book.immune_share(community.id, disease_id) * table.immunity_strength_pct / PERCENT
        if virgin(book, community, disease_id):
            factor *= table.virgin_soil_pct / PERCENT
        if book.cured(disease_id, community.id) or knowledge.level(community.id, KnowledgeBranch.MEDICINE) >= profile.cure_level:
            factor *= resisted(book.rules, profile, table.cure_lethality_pct / PERCENT)
        tier = await known_tier(session, community.id, tier_of(book.rules.healing, knowledge.level(community.id, KnowledgeBranch.MEDICINE), 0, False))
        factor *= (PERCENT - MEDICINE[tier].epidemic_cut) / PERCENT
        ward = book.hospital_strength.get(book.atlas.top_region(community.id) or -1, 0.0)
        factor *= resisted(book.rules, profile, 1 - ward * (1 - table.hospital_lethality_pct / PERCENT))
        if community.id in book.medicine:
            factor *= 2 - truth_factor(book.rules, book.medicine[community.id])
        if community.id in book.tended:
            factor *= resisted(book.rules, profile, 1 - book.rules.technique_effects.hospitals_pct / PERCENT)
        if community.id in book.era_cures:
            factor *= resisted(book.rules, profile, 1 - min(book.rules.eras.disease_cap_pct, book.era_cures[community.id]) / PERCENT)
        factor *= 1 + book.shunning.get(community.id, 0) * book.rules.purity.carer_loss_pct / PERCENT / PERCENT
        weight += people * factor
        total += people
    blended = weight / total if total else 1.0
    return max(FACTOR_FLOOR, min(FACTOR_CEILING, base * blended * harshness(book.rules, HarshnessScale.DISEASE_DEATH)))


def spread_factor(
    book: DiseaseBook,
    disease_id: int,
    target: EntityRow,
    ground: RegionEnvironmentRow | None,
    *,
    source_region: int | None,
    path: SpreadPath = SpreadPath.ORIGIN,
    hidden: float = 0.0,
    sealed: bool = False,
) -> float:
    table = book.rules.epidemiology
    profile = book.profiles.get(disease_id)
    if profile is None:
        return 1.0
    immune = book.immune_share(target.id, disease_id)
    if immune >= book.herd_threshold(disease_id):
        return 0.0
    region = book.atlas.top_region(target.id)
    factor = profile.virulence / table.neutral_virulence
    factor *= climate_fit(book.rules, profile, ground)
    factor *= tolerance_fit(profile, ground)
    factor *= answered(book.rules, book.responses.get((target.id, disease_id), set()))
    factor *= 1 - book.shunning.get(target.id, 0) * book.rules.purity.avoidance_pct / PERCENT / PERCENT
    if book.camps.get(target.id, 0) > 0:
        factor *= 1 + book.rules.districts.camp_disease_pct / PERCENT
    if book.lazarettos.get(target.id, 0) > 0:
        factor *= 1 - book.rules.districts.lazaretto_spread_cut_pct / PERCENT
    if path in (SpreadPath.ROUTE, SpreadPath.JOURNEY) and PlagueResponse.CLOSE_BORDERS in book.responses.get((target.id, disease_id), set()):
        factor *= 1 - book.rules.plague_responses.border_trade_pct / PERCENT
    factor *= 1 - immune * table.immunity_strength_pct / PERCENT
    load = ground.disease_load if ground is not None else 0
    factor *= 1 + load / PERCENT * table.load_spread_pct / PERCENT
    crowd = min(1.0, math.log1p(max(0, stat_or(target, "population", 0))) / math.log1p(max(1, table.crowd_population)))
    factor *= 1 + crowd * crowd_weight(book, profile)
    factor *= max(0.0, 1 - book.sanitation.get(region or -1, 0) / PERCENT * sanitation_weight(book, profile))
    factor *= vector_factor(book, profile, Spot(target, ground, region, path))
    factor *= host_factor(book, profile, region)
    if sealed or book.quarantined(region) or book.quarantined(source_region):
        held = table.quarantine_spread_pct / PERCENT
        factor *= held + (1 - held) * hidden
    factor *= 1 + hidden * table.incubation_spread_pct / PERCENT
    if target.id in book.inoculated:
        factor *= 1 - book.rules.technique_effects.inoculation_pct / PERCENT
    factor *= book.seasonal.get(region or -1, 1.0)
    return max(0.0, factor)


async def open_outbreak(
    ctx: TickContext,
    book: DiseaseBook,
    disease: EntityRow,
    region_id: int,
    *,
    path: SpreadPath,
    severity: int,
    event: EntityRow | None = None,
    source: OutbreakRow | None = None,
) -> OutbreakRow:
    found = book.active_of(disease.id, region_id)
    if found is not None:
        if SEVERITY_LOCK not in found.locked:
            found.severity = clamp_int(max(found.severity, severity), 0, PERCENT)
        if STATUS_LOCK not in found.locked:
            found.status = OutbreakStatus.ACTIVE
        if event is not None and found.event_entity_id is None:
            found.event_entity_id = event.id
        return found
    row = OutbreakRow(
        disease_entity_id=disease.id,
        region_entity_id=region_id,
        event_entity_id=event.id if event is not None else None,
        source_outbreak_id=source.id if source is not None else None,
        path=path,
        status=OutbreakStatus.ACTIVE,
        severity=clamp_int(severity, 0, PERCENT),
        infected=0,
        dead=0,
        started_epoch=ctx.epoch,
        ended_epoch=None,
        quarantined=book.quarantined(region_id),
        locked=[],
    )
    ctx.session.add(row)
    await ctx.session.flush()
    book.outbreaks.append(row)
    if event is not None:
        await connect(ctx.session, disease.id, event.id, BondKind.CAUSED, ctx.epoch, description="the sickness behind it")
    await feed_gods(ctx, disease)
    ctx.count(f"outbreak.{path.value}")
    return row


def tally(disease: EntityRow, outbreak: OutbreakRow, *, infected: int, dead: int) -> None:
    if INFECTED_LOCK not in outbreak.locked:
        outbreak.infected += max(0, infected)
    if DEAD_LOCK not in outbreak.locked:
        outbreak.dead += max(0, dead)
    set_stats(disease, infected=(stat(disease, "infected") or 0) + max(0, infected), dead=(stat(disease, "dead") or 0) + max(0, dead))


async def feed_gods(ctx: TickContext, disease: EntityRow) -> None:
    table = ctx.rules.epidemiology
    sons = await ctx.session.scalars(select(SonRow).where(SonRow.status == SonStatus.ACTIVE, SonRow.current_world_id == disease.world_id).order_by(SonRow.id))
    for son in sons:
        gain = round(table.essence_per_outbreak * await ctx.god_share(son.id, DomainHook.PLAGUE_TITHE, disease.world_id))
        if son.id == disease.creator_son_id:
            gain += table.creator_essence_per_outbreak
        if gain:
            before = son.essence
            son.essence += gain
            cap_gained_essence(ctx.rules, son, before)


async def disease_god(session: AsyncSession, plague: EntityRow) -> SonRow | None:
    outbreak = await session.scalar(select(OutbreakRow).where(OutbreakRow.event_entity_id == plague.id).order_by(OutbreakRow.id).limit(1))
    if outbreak is None:
        return None
    disease = await session.get(EntityRow, outbreak.disease_entity_id)
    if disease is None or disease.creator_son_id is None:
        return None
    return await session.get(SonRow, disease.creator_son_id)
