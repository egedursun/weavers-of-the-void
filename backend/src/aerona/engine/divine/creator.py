from sqlalchemy import func, select

from aerona.catalog.backfill_words import ACT_WORDS
from aerona.catalog.life.divine import (
    CHOSEN_OF_PASSION,
    CREATOR_SIGN_KINDS,
    KEPT_OR_FREED_PASSIONS,
    MEMORY_WORKS,
    OFFENCES_OF_PASSION,
    TARGET_FOR_CREATOR_PASSIONS,
    TARGET_FOR_CREATOR_PASSIONS_2,
)
from aerona.constants.units import PERCENT
from aerona.db.fixups import marker, settle
from aerona.db.tables.agency import ActionRecordRow
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.cosmos import CreatorRow
from aerona.db.tables.creator_bonds import CreatorStandingRow
from aerona.db.tables.divine import CreatorTabooRow, WorldAttentionRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.sons import SonRow
from aerona.db.tables.warfare import CaptiveRow
from aerona.db.write_guard import held
from aerona.domain.enums.creator import CreatorPassion
from aerona.domain.enums.entity import COMMUNITY_TYPES, EngineKind, EntityStatus, EntityType, MortalRole
from aerona.domain.enums.node import ActorKind
from aerona.domain.enums.world import Discovery
from aerona.engine.context import TickContext
from aerona.engine.divine.creator_bonds import mark
from aerona.engine.gods.queries import creator_row
from aerona.engine.gods.signs import grace_sign, lonely_dream, silence, wrath_sign
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.numbers import clamp_percent
from aerona.engine.primitives.words import names_word

P = CreatorPassion
TABOOS_TYPED = "creator.taboos_typed."
TABOOS_FROM_PASSIONS = f"{TABOOS_TYPED}passions"
SCHOLARS = frozenset({MortalRole.SAGE, MortalRole.SCRIBE, MortalRole.SEER, MortalRole.SCIENTIST})


async def place_of(ctx: TickContext, node_id: int) -> EntityRow | None:
    row = await ctx.session.get(EntityRow, node_id)
    if row is None:
        return None
    if row.entity_type in COMMUNITY_TYPES:
        return row
    return await ctx.session.get(EntityRow, row.location_id) if row.location_id is not None else row


async def taboo_wrath(ctx: TickContext, creator: CreatorRow) -> int:
    table = ctx.rules.creator
    struck = 0
    broken = await ctx.session.scalars(select(CreatorTabooRow).where(CreatorTabooRow.last_broken_epoch >= ctx.epoch - 1).order_by(CreatorTabooRow.act))
    for row in broken:
        if row.answered_epoch is not None and row.last_broken_epoch is not None and row.answered_epoch >= row.last_broken_epoch:
            continue
        target = await place_of(ctx, row.last_breaker_node_id) if row.last_breaker_node_id is not None else None
        if target is None or not ctx.rng(f"taboo.{row.act.value}").chance(row.severity * table.taboo_wrath_pct / PERCENT):
            continue
        if await wrath_sign(ctx, creator, target) is not None:
            row.answered_epoch = ctx.epoch
            struck += 1
    return struck


async def passion_taboos(ctx: TickContext, creator: CreatorRow) -> int:
    if not creator.passions or await marker(ctx.session, TABOOS_FROM_PASSIONS) is not None:
        return 0
    added = 0
    for passion in sorted(creator.passions):
        for act in sorted(OFFENCES_OF_PASSION[passion]):
            if await ctx.session.get(CreatorTabooRow, act) is None:
                ctx.session.add(
                    CreatorTabooRow(act=act, creator_node_id=creator.id, severity=ctx.rules.creator.taboo_default_severity, since_epoch=ctx.epoch, broken=0)
                )
                await ctx.session.flush()
                added += 1
    await settle(ctx.session, TABOOS_FROM_PASSIONS, {"taboos": added})
    return added


async def type_taboos(ctx: TickContext) -> int:
    creator = await creator_row(ctx.session)
    if creator is None or held(creator.id):
        return 0
    if creator.depth is None:
        return await passion_taboos(ctx, creator)
    typed = f"{TABOOS_TYPED}{creator.depth.epoch}"
    if await marker(ctx.session, typed) is not None:
        return 0
    added = 0
    for text in creator.depth.taboos:
        for act, words in ACT_WORDS.items():
            if names_word(text, words) and await ctx.session.get(CreatorTabooRow, act) is None:
                ctx.session.add(
                    CreatorTabooRow(act=act, creator_node_id=creator.id, severity=ctx.rules.creator.taboo_default_severity, since_epoch=ctx.epoch, broken=0)
                )
                added += 1
    await settle(ctx.session, typed, {"taboos": added})
    await ctx.session.flush()
    return added


async def attention_row(ctx: TickContext, world_id: int) -> WorldAttentionRow:
    row = await ctx.session.get(WorldAttentionRow, world_id)
    if row is None:
        row = WorldAttentionRow(world_id=world_id, attention=ctx.rules.creator.attention_start, watched=False, epoch=ctx.epoch, locked=[])
        ctx.session.add(row)
    return row


async def acted_on(ctx: TickContext) -> dict[int, int]:
    counts: dict[int, int] = {}
    rows = await ctx.session.execute(
        select(EntityRow.world_id)
        .join(ActionRecordRow, ActionRecordRow.target_node_id == EntityRow.id)
        .where(ActionRecordRow.epoch == ctx.epoch, ActionRecordRow.actor_kind == ActorKind.CREATOR)
    )
    for (world_id,) in rows:
        counts[world_id] = counts.get(world_id, 0) + 1
    return counts


async def signed_on(ctx: TickContext) -> dict[int, int]:
    rows = await ctx.session.execute(
        select(IncidentRow.world_id, func.count())
        .where(IncidentRow.kind.in_(CREATOR_SIGN_KINDS), IncidentRow.epoch == ctx.epoch, IncidentRow.world_id.is_not(None))
        .group_by(IncidentRow.world_id)
    )
    return {int(world_id): int(count) for world_id, count in rows.all() if world_id is not None}


async def awe_by_world(ctx: TickContext) -> dict[int, float]:
    rows = await ctx.session.execute(
        select(EntityRow.world_id, func.avg(CreatorStandingRow.awe))
        .join(EntityRow, EntityRow.id == CreatorStandingRow.people_entity_id)
        .group_by(EntityRow.world_id)
    )
    return {world_id: float(awe) for world_id, awe in rows.all() if world_id is not None and awe is not None}


def eye_shares(rows: list[WorldAttentionRow], watched: list[WorldAttentionRow], awe: dict[int, float], budget: float, roaming_pct: int) -> dict[int, float]:
    if watched:
        return {row.world_id: budget / len(watched) for row in watched}
    weights = {row.world_id: 1.0 + awe.get(row.world_id, 0.0) for row in rows}
    whole = sum(weights.values())
    roaming = budget * roaming_pct / PERCENT
    return {world_id: roaming * weight / whole for world_id, weight in weights.items()} if whole else {}


async def tend_attention(ctx: TickContext) -> int:
    table = ctx.rules.creator
    creator = await creator_row(ctx.session)
    if creator is None:
        return 0
    worlds = list(await ctx.session.scalars(select(WorldRow).where(WorldRow.discovery != Discovery.FORGOTTEN).order_by(WorldRow.id)))
    rows = [await attention_row(ctx, world.id) for world in worlds]
    watched = [row for row in rows if row.watched]
    budget = creator.mood_interest * table.attention_budget_pct / PERCENT
    acts = await acted_on(ctx)
    for world_id, count in (await signed_on(ctx)).items():
        acts[world_id] = acts.get(world_id, 0) + count
    awe = await awe_by_world(ctx)
    shares = eye_shares(rows, watched, awe, budget, table.roaming_eye_pct)
    for row in rows:
        if "attention" in row.locked:
            continue
        drawn = awe.get(row.world_id, 0.0) * ctx.rules.creator_bonds.awe_pull / PERCENT
        pull = shares.get(row.world_id, 0.0) + acts.get(row.world_id, 0) * table.world_attention_per_action + drawn
        row.attention = clamp_percent(row.attention * (PERCENT - table.attention_decay_pct) / PERCENT + pull)
        row.epoch = ctx.epoch
    await ctx.session.flush()
    return len(rows)


async def far_from_eye(ctx: TickContext, world_id: int | None) -> bool:
    if world_id is None:
        return False
    row = await ctx.session.get(WorldAttentionRow, world_id)
    return row is not None and row.attention < ctx.rules.creator.far_eye_below


async def freed_or_kept(ctx: TickContext, passion: CreatorPassion) -> EntityRow | None:
    if passion is P.FREEDOM:
        freed = await ctx.session.scalar(select(CaptiveRow.captive_entity_id).where(CaptiveRow.released_epoch == ctx.epoch).order_by(CaptiveRow.id).limit(1))
        return await place_of(ctx, freed) if freed is not None else None
    born = select(EntityRow.id).where(EntityRow.birth_epoch == ctx.epoch, EntityRow.status == EntityStatus.CANON, EntityRow.engine_kind.in_(list(MEMORY_WORKS)))
    archive = await ctx.session.scalar(born.order_by(EntityRow.id).limit(1))
    return await place_of(ctx, archive) if archive is not None else None


async def target_for(ctx: TickContext, passion: CreatorPassion) -> EntityRow | None:
    born = select(EntityRow).where(EntityRow.birth_epoch == ctx.epoch, EntityRow.status == EntityStatus.CANON)
    if passion is P.KNOWLEDGE:
        scholars = list(
            await ctx.session.scalars(
                select(EntityRow).where(EntityRow.status == EntityStatus.CANON, EntityRow.mortal_role.in_(list(SCHOLARS))).order_by(EntityRow.id)
            )
        )
        return ctx.rng("creator.passion.scholar").pick(scholars) if scholars else None
    if passion is P.BEAUTY:
        work = await ctx.session.scalar(born.where(EntityRow.entity_type.in_([EntityType.ARTWORK, EntityType.STRUCTURE])).order_by(EntityRow.id).limit(1))
        return await place_of(ctx, work.id) if work is not None else None
    if passion in TARGET_FOR_CREATOR_PASSIONS:
        battle = await ctx.session.scalar(born.where(EntityRow.engine_kind.in_([EngineKind.BATTLE, EngineKind.SIEGE])).order_by(EntityRow.id).limit(1))
        return await place_of(ctx, battle.id) if battle is not None else None
    if passion is P.MERCY:
        plague = await ctx.session.scalar(born.where(EntityRow.engine_kind == EngineKind.PLAGUE).order_by(EntityRow.id).limit(1))
        return await place_of(ctx, plague.id) if plague is not None else None
    if passion in TARGET_FOR_CREATOR_PASSIONS_2:
        return await ctx.session.scalar(born.where(EntityRow.entity_type.in_(list(COMMUNITY_TYPES))).order_by(EntityRow.id).limit(1))
    return None


async def passion_sign(ctx: TickContext, creator: CreatorRow, *, signed: bool = False) -> CreatorPassion | None:
    table = ctx.rules.creator
    rng = ctx.rng("passion_sign")
    if not creator.passions or not rng.chance(table.passion_sign_chance):
        return None
    passion = rng.pick(list(creator.passions))
    if passion is P.SILENCE:
        await silence(ctx, creator, not signed)
        quiet = await fitting_anywhere(ctx, passion)
        if quiet is not None and rng.chance(ctx.rules.creator_bonds.mark_pct):
            await mark(ctx, creator, quiet)
        return None
    target = await (freed_or_kept(ctx, passion) if passion in KEPT_OR_FREED_PASSIONS else target_for(ctx, passion))
    if target is None:
        return None
    if passion is P.KNOWLEDGE:
        await lonely_dream(ctx, creator, target)
    elif passion is P.CHAOS:
        await wrath_sign(ctx, creator, target)
    else:
        await grace_sign(ctx, creator, target)
    chosen = await fitting_mortal(ctx, passion, target)
    if chosen is not None and rng.chance(ctx.rules.creator_bonds.mark_pct):
        await mark(ctx, creator, chosen)
    return passion


async def fitting_anywhere(ctx: TickContext, passion: CreatorPassion) -> EntityRow | None:
    callings = CHOSEN_OF_PASSION[passion]
    if not callings:
        return None
    fitting = (EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON, EntityRow.mortal_role.in_(sorted(callings)))
    count = int(await ctx.session.scalar(select(func.count(EntityRow.id)).where(*fitting)) or 0)
    if count == 0:
        return None
    offset = ctx.rng(f"creator.fitting.{passion.value}").below(count)
    found = await ctx.session.scalar(select(EntityRow).where(*fitting).order_by(EntityRow.id).offset(offset).limit(1))
    return found if found is not None and not held(found.id) else None


async def fitting_mortal(ctx: TickContext, passion: CreatorPassion, target: EntityRow) -> EntityRow | None:
    callings = CHOSEN_OF_PASSION[passion]
    if target.entity_type is EntityType.MORTAL:
        return target if target.mortal_role in callings and target.status is EntityStatus.CANON else None
    if not callings:
        return None
    found = await ctx.session.scalar(
        select(EntityRow)
        .where(
            EntityRow.entity_type == EntityType.MORTAL,
            EntityRow.status == EntityStatus.CANON,
            EntityRow.mortal_role.in_(sorted(callings)),
            await present_among(ctx.session, [target.id]),
        )
        .order_by(EntityRow.power_level.desc(), EntityRow.id)
        .limit(1)
    )
    return found


async def autonomy(ctx: TickContext, son: SonRow) -> int:
    return ctx.rules.creator.far_eye_rebel_pct if await far_from_eye(ctx, son.current_world_id) else 0
