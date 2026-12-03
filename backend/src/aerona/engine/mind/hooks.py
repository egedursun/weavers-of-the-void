from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.harm_kinds import injuries_where
from aerona.catalog.mind import COMMAND_SKILLS, HEALING_SKILLS, MELEE_SKILLS, MEMORIES, MISSILE_SKILLS
from aerona.catalog.thoughts import ATROCITIES
from aerona.constants.units import PERCENT
from aerona.db.read_memo import memoized
from aerona.db.repositories.chronicle import ChronicleRepository, incident_for
from aerona.db.tables.body import InjuryRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.node import NodeRow
from aerona.domain.enums.body import InjuryState
from aerona.domain.enums.entity import COMMUNITY_TYPES, HERO_ROLES, EntityStatus, EntityType, MortalRole
from aerona.domain.enums.intrigue import FavourOrigin
from aerona.domain.enums.mind import ActKind, MemoryKind, SkillKind, ThoughtKind, TraitKind, TraitSource
from aerona.domain.models.moment import Moment
from aerona.engine.body.treatment import exert
from aerona.engine.context import TickContext
from aerona.engine.divine.taboos import taboo_broken
from aerona.engine.intrigue.favours import owe
from aerona.engine.lore.taboos import violated
from aerona.engine.mind.book import load_holder, values_for
from aerona.engine.mind.ethics import conscience, ethic_reading
from aerona.engine.mind.memories import kin_of, remember
from aerona.engine.mind.skills import practise, practise_any
from aerona.engine.mind.thoughts import think
from aerona.engine.mind.traits import gain_trait
from aerona.engine.mythic.geas_acts import geas_acted
from aerona.engine.primitives.folk import present_among
from aerona.engine.recording.births import birth_moments
from aerona.engine.renown.currencies import on_act
from aerona.engine.renown.deeds import deed_seen
from aerona.engine.standing.hypocrisy import professed_act

LOSS_KINDS = injuries_where(lambda spec: spec.cut_away)
FIGHTING_ROLES = frozenset({*HERO_ROLES, MortalRole.CAPTAIN, MortalRole.BANDIT, MortalRole.OFFICER, MortalRole.PILOT})
BATTLE_TRAITS = (TraitKind.BRAVE, TraitKind.CRAVEN)
MAIMED_TRAITS = (TraitKind.MELANCHOLIC, TraitKind.IRON_WILLED)
CAPTIVITY_TRAITS = (TraitKind.PARANOID, TraitKind.DEFIANT, TraitKind.OBEDIENT)
DEFEAT_TRAITS = (TraitKind.CAUTIOUS, TraitKind.RECKLESS)
PRACTICE_TRAITS = (TraitKind.DILIGENT, TraitKind.SLOTHFUL)
ACT_MEMORIES: dict[ActKind, MemoryKind] = {}
for _kind, _spec in MEMORIES.items():
    if _spec.act is not None:
        ACT_MEMORIES.setdefault(_spec.act, _kind)
COMMUNITY_KINDS = tuple(COMMUNITY_TYPES)


def is_mortal(node: object) -> bool:
    return isinstance(node, EntityRow) and node.entity_type is EntityType.MORTAL


async def wound_memories(ctx: TickContext, bearer: object, source_id: int | None, rows: Iterable[InjuryRow], lost: int) -> None:
    items = [row for row in rows if row.state is not InjuryState.LETHAL]
    bearer_id = getattr(bearer, "id", None)
    if not isinstance(bearer_id, int) or not items:
        return
    maimed = any(row.kind in LOSS_KINDS for row in items)
    if source_id is not None and source_id != bearer_id and await load_holder(ctx.session, bearer_id) is not None:
        size = -max(1, round(lost * ctx.rules.memory.wound_memory_pct / PERCENT))
        await remember(
            ctx.session,
            ctx.rules,
            holder_id=bearer_id,
            subject_id=source_id,
            kind=MemoryKind.MAIMED_ME if maimed else MemoryKind.HARMED_ME,
            magnitude=size,
            epoch=ctx.epoch,
        )
        if maimed:
            await judged(ctx, source_id, bearer_id, ActKind.MUTILATION)
    if maimed and isinstance(bearer, EntityRow) and bearer.mortal_role in FIGHTING_ROLES:
        await gain_trait(
            ctx,
            bearer.id,
            MAIMED_TRAITS,
            ctx.rules.traits.maimed_chance,
            TraitSource.EXPERIENCE,
            values=await values_for(ctx.session, bearer.id),
            stream="maimed_trait",
        )


async def fought(ctx: TickContext, fighter: EntityRow, *, commander: bool = False, survived: bool = True, won: bool | None = None) -> None:
    if not is_mortal(fighter):
        return
    if survived and won is not None:
        await think(ctx.session, ctx.rules, fighter.id, ThoughtKind.WON_BATTLE if won else ThoughtKind.DEFEATED, ctx.epoch)
    skills = ctx.rules.skills
    await exert(ctx, fighter)
    await practise_any(ctx.session, ctx.rules, fighter.id, (*MELEE_SKILLS, *MISSILE_SKILLS), skills.battle_xp, epoch=ctx.epoch)
    if commander:
        await practise_any(ctx.session, ctx.rules, fighter.id, COMMAND_SKILLS, skills.command_xp, epoch=ctx.epoch)
    if survived and won is False:
        await gain_trait(
            ctx,
            fighter.id,
            DEFEAT_TRAITS,
            ctx.rules.traits.defeat_chance,
            TraitSource.EXPERIENCE,
            values=await values_for(ctx.session, fighter.id),
            stream="defeat_trait",
        )
    if survived:
        await gain_trait(
            ctx,
            fighter.id,
            BATTLE_TRAITS,
            ctx.rules.traits.battle_chance,
            TraitSource.EXPERIENCE,
            values=await values_for(ctx.session, fighter.id),
            stream="battle_trait",
        )


async def duelled(ctx: TickContext, duellist: object) -> None:
    if isinstance(duellist, EntityRow) and is_mortal(duellist):
        await exert(ctx, duellist)
        await practise_any(ctx.session, ctx.rules, duellist.id, MELEE_SKILLS, ctx.rules.skills.duel_xp, epoch=ctx.epoch)


async def taken_captive(ctx: TickContext, captive_id: int, captor_id: int) -> None:
    await remember(
        ctx.session,
        ctx.rules,
        holder_id=captive_id,
        subject_id=captor_id,
        kind=MemoryKind.HELD_CAPTIVE,
        magnitude=-ctx.rules.memory.backfill_magnitude,
        epoch=ctx.epoch,
    )
    await judged(ctx, captor_id, captive_id, ActKind.TAKING_CAPTIVES)


async def freed(ctx: TickContext, captive: EntityRow, captor_id: int | None, rescuer_id: int | None = None) -> None:
    if not is_mortal(captive):
        return
    await gain_trait(
        ctx, captive.id, CAPTIVITY_TRAITS, ctx.rules.traits.captivity_chance, TraitSource.EXPERIENCE, source_node_id=captor_id, stream="captivity_trait"
    )
    if rescuer_id is not None and rescuer_id != captive.id:
        await owe(ctx, captive.id, rescuer_id, FavourOrigin.RESCUE, ctx.rules.intrigue.rescue_favour)
        await remember(
            ctx.session,
            ctx.rules,
            holder_id=captive.id,
            subject_id=rescuer_id,
            kind=MemoryKind.FREED_US,
            magnitude=ctx.rules.memory.backfill_magnitude,
            epoch=ctx.epoch,
        )


async def healed(ctx: TickContext, healer_id: int, patient_id: int, *, saved: bool) -> None:
    await practise_any(ctx.session, ctx.rules, healer_id, HEALING_SKILLS, ctx.rules.skills.heal_xp, epoch=ctx.epoch)
    await think(ctx.session, ctx.rules, patient_id, ThoughtKind.WAS_HEALED, ctx.epoch, subject_id=healer_id)
    if saved:
        await remember(
            ctx.session,
            ctx.rules,
            holder_id=patient_id,
            subject_id=healer_id,
            kind=MemoryKind.SAVED_ME,
            magnitude=ctx.rules.memory.backfill_magnitude,
            epoch=ctx.epoch,
        )


async def failed_to_heal(ctx: TickContext, healer_id: int, patient: EntityRow) -> int:
    formed = 0
    mourners = [*await kin_of(ctx.session, patient.id)]
    if patient.status is EntityStatus.CANON:
        mourners.append(patient)
    for mourner in mourners:
        if mourner.id == healer_id:
            continue
        if await remember(
            ctx.session,
            ctx.rules,
            holder_id=mourner.id,
            subject_id=healer_id,
            kind=MemoryKind.FAILED_TO_HEAL,
            magnitude=-ctx.rules.memory.backfill_magnitude,
            epoch=ctx.epoch,
            note=patient.name,
        ):
            formed += 1
    return formed


async def practised(ctx: TickContext, node_id: int, skill: SkillKind, xp_rule: int) -> None:
    await practise(ctx.session, ctx.rules, node_id, skill, xp_rule, epoch=ctx.epoch)
    if not ctx.rng(f"practice_trait.{node_id}.{skill.value}.{ctx.epoch}").chance(ctx.rules.traits.practice_chance):
        return
    values = await values_for(ctx.session, node_id)
    await gain_trait(ctx, node_id, PRACTICE_TRAITS, PERCENT, TraitSource.EXPERIENCE, values=values, stream="practice_trait")


async def witnessed(
    ctx: TickContext, holder_id: int, subject_id: int, act: ActKind, *, base: int, note: str | None = None, victim_id: int | None = None
) -> int:
    if holder_id == subject_id:
        return 0
    values = await values_for(ctx.session, holder_id)
    reading = await ethic_reading(ctx.session, ctx.rules, holder_id, act, values, actor_id=subject_id, victim_id=victim_id)
    size = round(base * reading / PERCENT)
    if not size:
        return 0
    kind = MemoryKind.GOODWILL if size > 0 else ACT_MEMORIES.get(act, MemoryKind.ILL_WILL)
    await remember(ctx.session, ctx.rules, holder_id=holder_id, subject_id=subject_id, kind=kind, magnitude=size, epoch=ctx.epoch, note=note)
    await deed_seen(ctx, holder_id, subject_id, act, reading)
    await on_act(ctx, subject_id, act, reading, holder_id)
    return size


async def onlookers(ctx: TickContext, actor_id: int, victim_id: int) -> list[int]:
    victim = await ctx.session.get(EntityRow, victim_id)
    if victim is None or victim.location_id is None:
        return []
    return [node for node in await communities_at(ctx.session, victim.location_id) if node not in (actor_id, victim_id)]


@memoized(EntityRow, NodeRow)
async def communities_at(session: AsyncSession, location_id: int) -> tuple[int, ...]:
    statement = select(EntityRow.id).where(
        EntityRow.location_id == location_id, EntityRow.status == EntityStatus.CANON, EntityRow.entity_type.in_(COMMUNITY_KINDS)
    )
    return tuple(await session.scalars(statement.order_by(EntityRow.id)))


async def horrified(ctx: TickContext, actor_id: int, victim_id: int) -> list[int]:
    victim = await ctx.session.get(EntityRow, victim_id)
    if victim is None or victim.location_id is None:
        return []
    statement = select(EntityRow.id).where(
        await present_among(ctx.session, [victim.location_id]),
        EntityRow.status == EntityStatus.CANON,
        EntityRow.entity_type == EntityType.MORTAL,
        EntityRow.id.not_in([actor_id, victim_id]),
    )
    witnesses = list(await ctx.session.scalars(statement.order_by(EntityRow.id)))
    for witness in witnesses:
        await think(ctx.session, ctx.rules, witness, ThoughtKind.WITNESSED_ATROCITY, ctx.epoch, subject_id=actor_id)
    return witnesses


async def there_by_then(session: AsyncSession, nodes: list[int], incident_id: int | None) -> list[int]:
    happening = await session.get(IncidentRow, incident_id) if incident_id is not None else None
    if happening is None or happening.year is None or not nodes:
        return nodes
    moment = Moment(happening.year, happening.season, happening.day, happening.hour)
    births = await birth_moments(session, nodes)
    return [node for node in nodes if (born := births.get(node)) is None or not moment.before(born)]


async def judged(ctx: TickContext, actor_id: int, victim_id: int, act: ActKind, *, note: str | None = None) -> int:
    await geas_acted(ctx, actor_id, act)
    await violated(ctx, actor_id, act)
    await taboo_broken(ctx, actor_id, act)
    base = ctx.rules.memory.witness_magnitude
    if not base:
        return 0
    moved = 0
    incident = incident_for(ctx.session, actor_id, ctx.epoch) or incident_for(ctx.session, victim_id, ctx.epoch)
    seen = await there_by_then(ctx.session, await onlookers(ctx, actor_id, victim_id), incident)
    for holder in seen:
        moved += abs(await witnessed(ctx, holder, actor_id, act, base=base, note=note, victim_id=victim_id))
    if act in ATROCITIES:
        moved += len(await horrified(ctx, actor_id, victim_id))
    await conscience(ctx, actor_id, act, victim_id)
    await professed_act(ctx, actor_id, act, len(seen))
    if incident is not None and seen:
        await ChronicleRepository(ctx.session).witness(incident, seen)
    return moved


async def committed(ctx: TickContext, actor_id: int, act: ActKind, victim_id: int | None = None, *, seen: bool = True) -> int:
    if not seen:
        await conscience(ctx, actor_id, act, victim_id)
        return 0
    return await judged(ctx, actor_id, actor_id if victim_id is None else victim_id, act)


async def converted(ctx: TickContext, convert_id: int, converter_id: int, *, note: str | None = None) -> int:
    if convert_id == converter_id:
        return 0
    size = ctx.rules.memory.conversion_magnitude
    await remember(
        ctx.session, ctx.rules, holder_id=convert_id, subject_id=converter_id, kind=MemoryKind.CONVERTED_ME, magnitude=size, epoch=ctx.epoch, note=note
    )
    return size


async def desecrated(ctx: TickContext, keeper_id: int, desecrator_id: int, *, note: str | None = None) -> int:
    if keeper_id == desecrator_id:
        return 0
    size = -ctx.rules.memory.outrage_magnitude
    await remember(
        ctx.session, ctx.rules, holder_id=keeper_id, subject_id=desecrator_id, kind=MemoryKind.DESECRATED_HOLY, magnitude=size, epoch=ctx.epoch, note=note
    )
    return size
