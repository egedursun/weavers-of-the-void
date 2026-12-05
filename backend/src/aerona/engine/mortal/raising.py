import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from aerona.constants.units import PERCENT
from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType, MortalRole
from aerona.domain.models.entity_stats import MortalStats
from aerona.engine.context import TickContext
from aerona.engine.genetics.life import express, found_genome
from aerona.engine.mortal.life import age_to, biology_of, folk_lifespan, stage_bounds
from aerona.engine.primitives.faith import living_patron
from aerona.engine.primitives.folk import homes_of
from aerona.engine.primitives.naming import Namer, seed_of
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.queries import connect, spoken_language
from aerona.engine.primitives.records import RecordSpec, open_record
from aerona.engine.primitives.stats import headcount, set_stats, stat_or
from aerona.engine.recording.scope import phase_moment

STAT_KEYS = ("strength", "agility", "intellect", "charisma")


async def home_within(session: AsyncSession, community: EntityRow) -> int | None:
    if community.entity_type is EntityType.SETTLEMENT:
        return community.id
    towns = [town for town in [await session.get(EntityRow, place) for place in sorted(await homes_of(session, community))] if town is not None]
    settled = [town for town in towns if town.entity_type is EntityType.SETTLEMENT and town.status is EntityStatus.CANON]
    return max(settled, key=lambda town: (headcount(town), -town.id)).id if settled else community.location_id


PRIME_MARGIN_PCT = 20


@dataclass(frozen=True)
class BirthPlan:
    name: str
    subtype: str
    role: MortalRole
    body: str
    biases: Mapping[str, int] = field(default_factory=dict)
    extra_lifespan: int = 0
    flags: tuple[EntityFlag, ...] = ()
    age: int | None = None
    in_prime: bool = False


async def born_mortal(ctx: TickContext, community: EntityRow, plan: BirthPlan, namer: Namer | None = None) -> EntityRow:
    life = ctx.rules.deep_life
    rng = ctx.rng(seed_of("born", community.id, plan.subtype, plan.name))
    stats = {key: clamp_int(life.birth_stat_base + plan.biases.get(key, 0) + rng.die(life.birth_stat_die), 0, PERCENT) for key in STAT_KEYS}
    language_name = await (namer or Namer(ctx.session, ctx.rules)).person(
        [community], seed_of(community.id, ctx.epoch, plan.subtype, rng.below(PERCENT * PERCENT))
    )
    lifespan = (
        folk_lifespan(await biology_of(ctx.session, community), life.birth_lifespan_base, rng.die(life.birth_lifespan_die), life.birth_lifespan_die)
        + plan.extra_lifespan
    )
    drawn = round_half_up(lifespan * (life.birth_age_min_pct / PERCENT + rng.random() * life.birth_age_range_pct / PERCENT))
    if plan.in_prime:
        bounds = stage_bounds(ctx.rules, await biology_of(ctx.session, community), lifespan)
        settled = bounds.youth + max(0.0, bounds.mature - bounds.youth) / 4
        serving = min(bounds.mature, lifespan * max(0, ctx.rules.departures.retirement_age_share_pct - PRIME_MARGIN_PCT) / PERCENT)
        drawn = round_half_up(settled + rng.random() * max(0.0, serving - settled))
    age = min(drawn, phase_moment(ctx.environment).year) if plan.age is None else plan.age
    flags = plan.flags + ((EntityFlag.NAME_FROM_LANGUAGE,) if language_name else ())
    mortal = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.MORTAL,
            name=language_name or plan.name,
            body=plan.body,
            stats=MortalStats(hp=life.birth_hp, age=age, lifespan=min(lifespan, life.lifespan_cap), **stats),
            power=clamp_int(round_half_up(community.power_level * life.birth_power_share_pct / PERCENT) + 1, 1, life.birth_power_max),
            location_id=await home_within(ctx.session, community),
            world_id=community.world_id,
            subtype=plan.subtype,
            mortal_role=plan.role,
            title=plan.name if language_name else None,
            flags=flags,
        ),
    )
    await connect(ctx.session, mortal.id, community.id, BondKind.DESCENDS_FROM, ctx.epoch)
    await connect(ctx.session, mortal.id, community.id, BondKind.PROTECTS, ctx.epoch)
    patron = await living_patron(ctx.session, community)
    if patron is not None:
        await connect(ctx.session, mortal.id, patron.id, BondKind.WORSHIPS, ctx.epoch)
    language = await spoken_language(ctx.session, community.id)
    if language is not None:
        await connect(ctx.session, mortal.id, language.id, BondKind.SPEAKS, ctx.epoch)
    genome = await found_genome(ctx, mortal)
    express(ctx.rules, mortal, genome.genes)
    span = stat_or(mortal, "lifespan", lifespan)
    if plan.age is None and not plan.in_prime and span < lifespan:
        await age_to(ctx.session, ctx.rules, mortal, round_half_up(stat_or(mortal, "age", 0) * span / max(1, lifespan)))
    if plan.in_prime:
        grown = stage_bounds(ctx.rules, await biology_of(ctx.session, mortal), span)
        serving = min(math.floor(grown.mature), math.floor(span * max(0, ctx.rules.departures.retirement_age_share_pct - PRIME_MARGIN_PCT) / PERCENT))
        prime = max(math.ceil(grown.youth), min(stat_or(mortal, "age", 0), serving))
        if prime >= span:
            set_stats(mortal, lifespan=max(prime + 1, math.ceil(grown.elder)))
        await age_to(ctx.session, ctx.rules, mortal, min(prime, phase_moment(ctx.environment).year))
    ctx.count("mortals_born")
    return mortal
