from dataclasses import dataclass, field, replace
from enum import StrEnum

from sqlalchemy import select

from aerona.catalog.anatomy import SIGHT_PARTS
from aerona.catalog.harm_kinds import DAMAGE, INJURIES, injuries_where
from aerona.catalog.incident_kinds.body_lines import injury_line
from aerona.catalog.kinds.harm import HARM_CAUSES
from aerona.catalog.mind import MELEE_SKILLS
from aerona.catalog.tissues import COUNTED_PARTS, DIGIT_LIMBS
from aerona.constants.units import PERCENT
from aerona.core.grammar import fill
from aerona.db.record_context import PHASE_FAMILY, current_scope
from aerona.db.repositories.chronicle import incident_for
from aerona.db.repositories.entities import EntityRepository
from aerona.db.tables.anatomy import CreatureAnatomyRow
from aerona.db.tables.body import SEVERITY_MAX, BodyRow, InjuryRow
from aerona.db.tables.culture import ItemProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.foreign_gods import ForeignGodRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.records import IncidentStepStateRow
from aerona.db.tables.sons import SonRow
from aerona.db.write_guard import held
from aerona.domain.enums.body import BodyFunction, ConditionKind, DamageType, HarmCause, InjuryKind, InjuryState
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.culture import ItemClass
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.mind import Attribute
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import HarshnessScale
from aerona.domain.enums.records import StepState
from aerona.engine.body.book import Bearer, anatomy_for, ensure_body, function_level, metallurgy_of
from aerona.engine.body.conditions import gain_condition
from aerona.engine.body.digits import lose
from aerona.engine.body.hits import MARK_KINDS, TOTAL_LOSS_KINDS, Armour, Harm, Hit, hits_for, loss_for
from aerona.engine.body.state import refresh
from aerona.engine.body.strike import Layer, Wielding, generic_layers, worn_layers
from aerona.engine.body.tissues import Hardness, hardness_of, skin_kept, tissue_loss
from aerona.engine.body.variants import ORDINARY, folk_biology, shaped, tissue_of
from aerona.engine.context import TickContext
from aerona.engine.economy.equipment import weapon_of
from aerona.engine.economy.materials import draw_strength, sharpness
from aerona.engine.gods.queries import community_of
from aerona.engine.interconnect.guards import blocked
from aerona.engine.lifecycle.aging import is_immortal, is_notable
from aerona.engine.lifecycle.mortal_death import die
from aerona.engine.lore.arms import grip
from aerona.engine.mind.book import skills_of
from aerona.engine.mind.hooks import wound_memories
from aerona.engine.mind.split import attribute, lean_factor
from aerona.engine.mortal.death import manner_of
from aerona.engine.mortal.equipment import mount_pct, off_hand_pct, wielded
from aerona.engine.mortal.standing import add_stress
from aerona.engine.primitives.harshness import harshness
from aerona.engine.primitives.naming import seed_of
from aerona.engine.primitives.numbers import round_half_up
from aerona.engine.primitives.queries import connect
from aerona.engine.primitives.records import retire_in
from aerona.engine.primitives.stats import set_stats, stat
from aerona.engine.recording.births import birth_year
from aerona.engine.recording.moments import incident_moment
from aerona.engine.recording.record import FactInput, RoleValue, record
from aerona.engine.recording.scope import phase_moment


class WoundOutcome(StrEnum):
    IMMORTAL = "immortal"
    WOUNDED = "wounded"
    DIED = "died"


@dataclass
class Wounding:
    outcome: WoundOutcome | None
    injuries: list[InjuryRow] = field(default_factory=list)
    hp_lost: int = 0


def _spare(hit: Hit) -> Hit:
    if hit.kind is not InjuryKind.DESTROYED or not hit.part.vital:
        return hit
    return replace(hit, kind=DAMAGE[hit.damage_type].spared or InjuryKind.CRUSH, severity=SEVERITY_MAX - 1)


async def wielding_of(ctx: TickContext, harm: Harm) -> Wielding | None:
    wielder_id = harm.source_node_id or harm.killer_id
    if wielder_id is None:
        return None
    wielder = await ctx.session.get(EntityRow, wielder_id)
    if wielder is not None and wielder.entity_type is EntityType.MORTAL:
        levels = await skills_of(ctx.session, wielder.id)
        best = max((levels[skill].level for skill in MELEE_SKILLS if skill in levels), default=0)
        skill = best / PERCENT
    else:
        body = await ctx.session.get(BodyRow, wielder_id)
        skill = (body.melee if body is not None else PERCENT // 2) / PERCENT
    return Wielding(await weapon_of(ctx.session, wielder_id), min(1.0, skill), harm.heft)


async def layers_for(ctx: TickContext, bearer: Bearer, body: BodyRow) -> tuple[Layer, ...]:
    if isinstance(bearer, EntityRow):
        worn = await worn_layers(ctx.session, bearer.id)
        if worn:
            return worn
        community = await community_of(ctx.session, bearer)
        level = await metallurgy_of(ctx.session, bearer.id, community.id if community is not None else None)
    else:
        level = ctx.rules.strike.divine_metallurgy
    return generic_layers(body.armour_head, body.armour_torso, body.armour_limbs, level)


async def scorch_items(ctx: TickContext, hits: list[Hit]) -> None:
    for hit in hits:
        for burnt in hit.scorched:
            profile = await ctx.session.get(ItemProfileRow, burnt.item_id)
            if profile is None:
                continue
            profile.condition = 0 if burnt.destroyed else max(0, profile.condition - ctx.rules.strike.melt_wear)


def _armour(body: BodyRow) -> Armour:
    return Armour(body.armour_head, body.armour_torso, body.armour_limbs)


def _lethal(hit: Hit) -> bool:
    return hit.part.vital and hit.kind is InjuryKind.DESTROYED


async def _deadly(ctx: TickContext, bearer: Bearer, body: BodyRow, hit: Hit, rng_key: str) -> bool:
    if _lethal(hit):
        chance = PERCENT * harshness(ctx.rules, HarshnessScale.WOUND_LETHALITY)
        if isinstance(bearer, EntityRow) and is_notable(ctx.rules, bearer, await EntityRepository(ctx.session).flags(bearer.id)):
            spared = ctx.rules.injury.notable_survival_pct * harshness(ctx.rules, HarshnessScale.NOTABLE_SURVIVAL)
            chance *= max(0.0, PERCENT - spared) / PERCENT
        return ctx.rng(seed_of("lethal", rng_key)).chance(chance)
    if anatomy_for(body).colonial:
        return body.vital < ctx.rules.body.colonial_member_floor_pct
    if hit.severity < SEVERITY_MAX or not hit.part.vital:
        return False
    weakness = (PERCENT - body.vital) * ctx.rules.injury.vital_lethality_pct / PERCENT
    return ctx.rng(seed_of("vital", rng_key)).chance(weakness * harshness(ctx.rules, HarshnessScale.WOUND_LETHALITY))


INJURY_KEY = "injuries"
DRAWN = frozenset({ItemClass.BOW, ItemClass.CROSSBOW})


async def lost_parts(ctx: TickContext, bearer_id: int) -> set[str]:
    rows = await ctx.session.scalars(
        select(InjuryRow.part).where(InjuryRow.bearer_node_id == bearer_id, InjuryRow.kind.in_(sorted(TOTAL_LOSS_KINDS)), InjuryRow.healed_epoch.is_(None))
    )
    return set(rows)


async def _record(ctx: TickContext, bearer: Bearer, body: BodyRow, harm: Harm, hits: list[Hit], *, world_id: int | None) -> list[InjuryRow]:
    rows: list[InjuryRow] = []
    if blocked(bearer.id, INJURY_KEY):
        return rows
    gone = await lost_parts(ctx, bearer.id)
    for index, hit in enumerate(hits):
        if hit.absorbed or hit.part.key in gone:
            continue
        if hit.kind in TOTAL_LOSS_KINDS:
            gone.add(hit.part.key)
        state = InjuryState.PERMANENT if hit.kind in MARK_KINDS else InjuryState.FRESH
        if await _deadly(ctx, bearer, body, hit, f"{bearer.id}.{ctx.epoch}.{index}.{harm.cause.value}"):
            state = InjuryState.LETHAL
        elif _lethal(hit):
            state = InjuryState.FRESH
        counted = COUNTED_PARTS.get(hit.part.key)
        taken: list[str] = []
        if counted is not None and hit.kind is InjuryKind.SEVERED:
            if hit.part.key in DIGIT_LIMBS:
                rng = ctx.rng(f"digits.{bearer.id}.{ctx.epoch}.{index}.{harm.cause.value}")
                taken = lose(body, hit.part.key, hit.severity * ctx.rules.anatomy.fingers_per_severity, rng)
            else:
                setattr(body, counted, max(0, getattr(body, counted) - hit.severity * ctx.rules.anatomy.fingers_per_severity))
        cause_incident = harm.incident_id or scoped_incident() or incident_for(ctx.session, bearer.id, ctx.epoch)
        row = InjuryRow(
            bearer_node_id=bearer.id,
            world_id=world_id,
            part=hit.part.key,
            kind=hit.kind,
            damage_type=hit.damage_type,
            severity=hit.severity,
            state=state,
            function_loss=0
            if counted is not None and hit.kind is InjuryKind.SEVERED
            else max(loss_for(ctx.rules.injury, hit.kind, hit.severity), tissue_loss(ctx.rules, hit.tissue)),
            tissue=hit.tissue.deepest,
            bleeding=hit.tissue.bleeding,
            nerve=hit.tissue.nerve,
            cause_kind=harm.cause,
            cause_node_id=harm.source_node_id or harm.killer_id,
            event_entity_id=harm.event_entity_id,
            epoch=ctx.epoch,
            year=await injury_year(ctx, cause_incident, bearer.id),
            visible=hit.part.visible,
            incident_id=cause_incident,
            digits=taken,
            step_id=harm.step_id,
            instrument_kind=harm.instrument_kind,
            instrument_key=harm.instrument_key,
            instrument_node_id=harm.instrument_node_id,
        )
        ctx.session.add(row)
        rows.append(row)
        await body_plan_harm(ctx, bearer, body, hit, row, rng_key=f"{bearer.id}.{ctx.epoch}.{index}.{harm.cause.value}")
    if rows:
        await ctx.session.flush()
        await mark_wound_states(ctx, bearer.id, rows)
    return rows


async def injury_year(ctx: TickContext, incident_id: int | None, bearer_id: int) -> int:
    told = await ctx.session.scalar(select(IncidentRow.year).where(IncidentRow.id == incident_id)) if incident_id is not None else None
    if told is not None:
        return int(told)
    born = await birth_year(ctx.session, bearer_id)
    return max(phase_moment(ctx.environment).year or 0, born if born is not None else 0)


MEMBER_SEVERITY = 3
TOLD_WOUND_LINES = "told_wound_lines"


async def tell_wound(ctx: TickContext, row: InjuryRow, key: str, bearer_id: int, facts: dict[str, FactInput], *, after: int | None) -> int:
    lines: dict[tuple[int, str, str, int | None, int], int] = ctx.session.sync_session.info.setdefault(TOLD_WOUND_LINES, {})
    line = (bearer_id, key, repr(sorted((name, str(value)) for name, value in facts.items())), row.cause_node_id, ctx.epoch)
    if line not in lines:
        moment = await incident_moment(ctx.session, after) if after is not None else None
        told = await record(
            ctx, key, roles={IncidentRole.SUBJECT: bearer_id}, facts=facts, cause=after if after is not None else row.incident_id, at_moment=moment
        )
        lines[line] = told.incident_id
    if after is None:
        year = await ctx.session.scalar(select(IncidentRow.year).where(IncidentRow.id == lines[line]))
        if year is not None:
            row.year = int(year)
    return lines[line]


async def body_plan_harm(ctx: TickContext, bearer: Bearer, body: BodyRow, hit: Hit, row: InjuryRow, *, rng_key: str) -> None:
    told: int | None = None
    if hit.kind is InjuryKind.DISLOCATION:
        row.function_loss = ctx.rules.injuries.dislocation_disable
    if hit.kind is InjuryKind.INTERNAL_BLEEDING:
        row.visible = not ctx.rng(seed_of("hidden", rng_key)).chance(ctx.rules.injuries.internal_bleed_hidden_pct)
    if INJURIES[hit.kind].noted:
        told = await tell_wound(ctx, row, "body.injured", bearer.id, {"injury": hit.kind, "part": hit.part.key, "severity": hit.severity}, after=told)
    if hit.part.paralyses and ctx.rng(seed_of("spine", rng_key)).chance(ctx.rules.body.spine_paralysis_pct):
        row.function_loss = PERCENT
        told = await tell_wound(ctx, row, "body.paralysed", bearer.id, {"severity": hit.severity}, after=told)
        await gain_condition(ctx, bearer, ConditionKind.PARALYSIS, row.cause_kind, severity=hit.severity, part=hit.part.key, source_node_id=row.cause_node_id)
    if hit.damage_type is DamageType.ASPHYXIA:
        told = await tell_wound(ctx, row, "body.asphyxiated", bearer.id, {"severity": hit.severity}, after=told)
    if anatomy_for(body).colonial and hit.part.shared and hit.severity >= MEMBER_SEVERITY:
        await tell_wound(ctx, row, "body.member_lost", bearer.id, {"severity": hit.severity, "vitality": body.vital}, after=told)


BLINDING = injuries_where(lambda spec: spec.blinding)


def wound_states(row: InjuryRow) -> tuple[StepState, ...]:
    states: list[StepState] = []
    if row.bleeding > 0:
        states.append(StepState.BLEEDING)
    if row.kind is InjuryKind.CONCUSSION:
        states.append(StepState.STUNNED)
    if row.kind in BLINDING and row.part in SIGHT_PARTS:
        states.append(StepState.BLINDED)
    return tuple(states)


async def mark_wound_states(ctx: TickContext, bearer_id: int, rows: list[InjuryRow]) -> None:
    marks = dict.fromkeys((row.step_id, state) for row in rows if row.step_id is not None for state in wound_states(row))
    for step_id, state in marks:
        if await ctx.session.get(IncidentStepStateRow, (step_id, bearer_id, state)) is None:
            ctx.session.add(IncidentStepStateRow(step_id=step_id, node_id=bearer_id, state=state))


TOLD_WOUNDS = "told_wounds"


def scoped_incident() -> int | None:
    scope = current_scope()
    return scope.incident_id if scope is not None and not scope.key.startswith(f"{PHASE_FAMILY}.") else None


def world_of(bearer: Bearer) -> int | None:
    return bearer.world_id if isinstance(bearer, EntityRow | ForeignGodRow) else None


async def _announce(ctx: TickContext, bearer: Bearer, rows: list[InjuryRow]) -> None:
    if not isinstance(bearer, EntityRow):
        return
    grave = [row for row in rows if row.severity >= ctx.rules.injury.note_severity or row.kind in MARK_KINDS]
    if not grave or not is_notable(ctx.rules, bearer, await EntityRepository(ctx.session).flags(bearer.id)):
        return
    told: dict[tuple[int, str, str, int | None, int], int] = ctx.session.sync_session.info.setdefault(TOLD_WOUNDS, {})
    for row in grave:
        key = (bearer.id, row.kind.value, row.part.value, row.cause_node_id, ctx.epoch)
        if key in told:
            if row.step_id is None:
                row.incident_id = told[key]
            continue
        roles: dict[IncidentRole, RoleValue] = {IncidentRole.PATIENT: bearer.id, IncidentRole.ACTOR: row.cause_node_id}
        facts: dict[str, FactInput] = {
            "part": row.part,
            "injury": row.kind,
            "severity": row.severity,
            "damage_type": row.damage_type,
            "cause": row.cause_kind,
            "digits_lost": len(row.digits),
        }
        written = await record(ctx, f"injury.{row.kind.value}", roles=roles, facts=facts, place=bearer.location_id)
        if written.incident_id is not None:
            told[key] = written.incident_id
        if row.step_id is None:
            row.incident_id = written.incident_id


def wound_sentence(name: str, kind: InjuryKind, part: str) -> str:
    return fill(injury_line(kind), patient=name, part=part, actor=None).rstrip(".")


async def _hp_loss(ctx: TickContext, bearer: Bearer, harm: Harm, hits: list[Hit], lethal: bool) -> tuple[int, bool]:
    lost = round_half_up(sum(hit.hp for hit in hits))
    floor = 0 if lethal else 1
    if isinstance(bearer, SonRow):
        before = bearer.hp
        bearer.hp = max(floor, before - lost)
        return before - bearer.hp, bearer.hp <= 0
    if isinstance(bearer, EntityRow):
        current = stat(bearer, "hp")
        base = current if current is not None else ctx.rules.world_effects.heir_hp
        remaining = max(floor, round_half_up(base - lost))
        set_stats(bearer, hp=remaining)
        return base - remaining, remaining <= 0
    return 0, False


DAMAGE_TYPES = frozenset(item.value for item in DamageType)
BODIED = frozenset({EntityType.MORTAL, EntityType.BEAST, EntityType.COSMIC_BEING, EntityType.OUTER_BEING})
RETIRED_ON_DEATH = frozenset({EntityType.BEAST, EntityType.COSMIC_BEING, EntityType.OUTER_BEING})


async def armed(ctx: TickContext, harm: Harm) -> Harm:
    wielder = harm.source_node_id or harm.killer_id
    if harm.edge is None and harm.damage_type is None:
        blade = await weapon_of(ctx.session, wielder)
        if blade is not None:
            harm = replace(harm, edge=sharpness(blade), heft=blade.weight)
        in_hand = await wielded(ctx.session, wielder, ctx.rules.item_wear.broken)
        if in_hand is not None:
            _, riding = await mount_pct(ctx.session, ctx.rules, wielder) if wielder is not None else (1.0, 1.0)
            second = await off_hand_pct(ctx.session, ctx.rules, wielder) if wielder is not None else 1.0
            draw = 1 + draw_strength(blade) * ctx.rules.materials.bow_draw_pct / PERCENT if blade is not None and in_hand.item_class in DRAWN else 1.0
            harm = replace(
                harm,
                damage=harm.damage * grip(in_hand) * riding * second * draw,
                damage_type=DamageType(in_hand.damage_type) if in_hand.damage_type in DAMAGE_TYPES else None,
                heft=(harm.heft or 0) + in_hand.weight,
            )
    if harm.cause is HarmCause.MONSTER and harm.venom_pct is None and harm.damage_type is None:
        harm = replace(harm, venom_pct=await function_level(ctx.session, ctx.rules, wielder, BodyFunction.VENOM))
    return harm


async def apply_hits(ctx: TickContext, bearer: Bearer, harm: Harm, *, lethal: bool = True) -> Wounding:
    if held(bearer.id) or (isinstance(bearer, EntityRow) and (bearer.entity_type not in BODIED or bearer.status is not EntityStatus.CANON)):
        return Wounding(None)
    if isinstance(bearer, EntityRow) and await is_immortal(ctx.session, bearer):
        return Wounding(WoundOutcome.IMMORTAL)
    body = await ensure_body(ctx.session, ctx.rules, bearer, ctx.epoch)
    nature = await folk_biology(ctx.session, bearer) if isinstance(bearer, EntityRow) else ORDINARY
    anatomy = shaped(anatomy_for(body), nature)
    tissue = tissue_of(nature)
    rng = ctx.rng(seed_of("hits", bearer.id, harm.cause.value, round_half_up(harm.damage)))
    harm = await armed(ctx, harm)
    hardiness = lean_factor(await attribute(ctx.session, ctx.rules, bearer, Attribute.TOUGHNESS), ctx.rules.mind_split.toughness_pct)
    creature = await ctx.session.get(CreatureAnatomyRow, bearer.id)
    harm = replace(harm, damage=harm.damage * max(0.0, 1 - hardiness) * skin_kept(ctx.rules, creature, harm.damage_type))
    hits = hits_for(
        ctx.rules,
        anatomy,
        harm,
        _armour(body),
        rng,
        wielding=await wielding_of(ctx, harm),
        layers=await layers_for(ctx, bearer, body),
        hardness=hardness_of(creature) if creature is not None or tissue is None else Hardness(tissue, tissue),
    )
    await scorch_items(ctx, hits)
    if not lethal:
        hits = [_spare(hit) for hit in hits]
    rows = await _record(ctx, bearer, body, harm, hits, world_id=world_of(bearer))
    if rows and HARM_CAUSES[harm.cause].noted:
        await record(ctx, "body.harmed", roles={IncidentRole.SUBJECT: bearer.id}, facts={"cause": harm.cause, "wounds": len(rows)})
    if isinstance(bearer, EntityRow) and bearer.entity_type is EntityType.MORTAL and rows:
        await add_stress(ctx.session, bearer.id, sum(row.severity for row in rows) * ctx.rules.stress.wound_per_severity, ctx.epoch)
    lost, emptied = await _hp_loss(ctx, bearer, harm, hits, lethal)
    await refresh(ctx.session, ctx.rules, bearer, ctx.epoch)
    await _announce(ctx, bearer, rows)
    await wound_memories(ctx, bearer, harm.source_node_id or harm.killer_id, rows, lost)
    killed = lethal and (emptied or any(row.state is InjuryState.LETHAL for row in rows))
    if not killed:
        return Wounding(WoundOutcome.WOUNDED, rows, lost)
    if not isinstance(bearer, EntityRow):
        return Wounding(WoundOutcome.DIED, rows, lost)
    if bearer.entity_type in RETIRED_ON_DEATH:
        if harm.killer_id is not None:
            await connect(ctx.session, harm.killer_id, bearer.id, BondKind.KILLED, ctx.epoch, description=harm.death_cause)
        await retire_in(ctx, bearer, harm.death_cause)
        return Wounding(WoundOutcome.DIED, rows, lost)
    if rows and not any(row.state is InjuryState.LETHAL for row in rows):
        max(rows, key=lambda row: row.severity).state = InjuryState.LETHAL
    result = await die(
        ctx, bearer, cause=harm.death_cause, manner=manner_of(harm.cause, damage=harm.damage_type), killer_id=harm.killer_id, event_id=harm.event_entity_id
    )
    return Wounding(WoundOutcome.DIED if result is not None else WoundOutcome.WOUNDED, rows, lost)


async def slay(ctx: TickContext, mortal: EntityRow, harm: Harm, *, forced: bool = True, event_id: int | None = None) -> bool:
    if mortal.entity_type is not EntityType.MORTAL or mortal.status is not EntityStatus.CANON:
        return False
    await fatal_injury(ctx, mortal, replace(harm, event_entity_id=harm.event_entity_id or event_id))
    return (
        await die(
            ctx,
            mortal,
            cause=harm.death_cause,
            manner=manner_of(harm.cause, damage=harm.damage_type),
            killer_id=harm.killer_id,
            forced=forced,
            event_id=event_id,
        )
        is not None
    )


async def fatal_injury(ctx: TickContext, mortal: EntityRow, harm: Harm) -> InjuryRow | None:
    if mortal.entity_type is not EntityType.MORTAL:
        return None
    body = await ensure_body(ctx.session, ctx.rules, mortal, ctx.epoch)
    anatomy = anatomy_for(body)
    rng = ctx.rng(seed_of("fatal", mortal.id, harm.cause.value))
    vital = [part for part in anatomy.parts if part.vital]
    target = harm.part or (vital[rng.below(len(vital))].key if vital else None)
    hits = hits_for(ctx.rules, anatomy, replace(harm, part=target, severity=harm.severity or SEVERITY_MAX), Armour(), rng)
    rows = await _record(ctx, mortal, body, harm, hits[:1], world_id=mortal.world_id)
    for row in rows:
        row.state = InjuryState.LETHAL
    return rows[0] if rows else None
