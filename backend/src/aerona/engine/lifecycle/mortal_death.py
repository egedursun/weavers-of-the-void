from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.lore import MOURNING_RITE
from aerona.catalog.stats import max_essence
from aerona.catalog.worlds import WORLD_TYPES
from aerona.constants.schema import SINGLETON_ID
from aerona.constants.units import PERCENT
from aerona.core.errors import ValidationFailedError
from aerona.core.grammar import several
from aerona.db.record_context import RecordScope, current_scope, scoped
from aerona.db.repositories.chronicle import CAUSE_SCOPE, caused_by
from aerona.db.repositories.entities import EntityRepository
from aerona.db.repositories.nodes import NodeRepository
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.cosmos import CosmosRow
from aerona.db.tables.culture import ItemProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.mind import GriefRow
from aerona.db.write_guard import closing_the_ended, held
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.crafts import InsuranceCover
from aerona.domain.enums.culture import ItemDeed
from aerona.domain.enums.demography import InheritanceCustom
from aerona.domain.enums.divine import DomainHook
from aerona.domain.enums.entity import ALIVE_STATUSES, COMMUNITY_TYPES, EntityFlag, EntityOrigin, EntityStatus, EntityType
from aerona.domain.enums.epoch import EpochPhase
from aerona.domain.enums.faith import SpiritAlignment
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import DeathCause
from aerona.domain.enums.node import NodeKind
from aerona.domain.enums.records import ProcessClock, StepAction, StepOutcome
from aerona.domain.enums.transform import TransformKind
from aerona.domain.models.entity_stats import SpiritStats, TraditionStats
from aerona.domain.models.moment import Moment, latest
from aerona.engine.context import TickContext
from aerona.engine.crafts.cover import claim
from aerona.engine.crafts.heirs import pass_rights
from aerona.engine.death_work.handling import remains_of, spirit_share
from aerona.engine.demography.kinship import inheritance_of
from aerona.engine.demography.rites import mourning_factor, rite_of, spirit_factor
from aerona.engine.demography.rites import restless as restless_by_rite
from aerona.engine.demography.wills import allot, read_will, senior_heirs
from aerona.engine.divine.wounds import avatar_slain
from aerona.engine.faith.judgement import profile_for
from aerona.engine.folkways.wrongs import wrongly_condemned
from aerona.engine.gods.god_death import fallen_body_died
from aerona.engine.grave_goods.furnish import furnish_grave
from aerona.engine.interconnect.causes import killing_incident
from aerona.engine.lifecycle.affairs import settle_the_ended
from aerona.engine.lifecycle.aging import aging_rate, escaped_judgement, immortal, raise_lifespan_to_death_age
from aerona.engine.lifecycle.succession import dynasty_root, pass_rule
from aerona.engine.lore.history import record
from aerona.engine.military.command_ends import lay_down_command
from aerona.engine.mind.ethics import killing_act
from aerona.engine.mind.grief import bereave
from aerona.engine.mind.hooks import judged
from aerona.engine.mind.memories import inherit_memories, mourn
from aerona.engine.mortal.death import record_end
from aerona.engine.mortal.kin import children_of
from aerona.engine.mortal.life import age_to
from aerona.engine.mortal.readings import reading_for
from aerona.engine.polity.law_effects import bequest_order
from aerona.engine.primitives.naming import seed_of
from aerona.engine.primitives.numbers import clamp_int, round_half_up, scaled_cap
from aerona.engine.primitives.physics import PhysicsTable
from aerona.engine.primitives.queries import active_bonds, close, connect, count_societies, living_entity, living_sons
from aerona.engine.primitives.records import RecordSpec, append_sentence, open_record, sweep_dead_bonds
from aerona.engine.primitives.stats import set_stats, stat, stat_or
from aerona.engine.recording.births import appeared, birth_year
from aerona.engine.recording.chains import anchored
from aerona.engine.recording.last_days import keep_deeds_before
from aerona.engine.recording.moments import incident_moment, moment_for
from aerona.engine.recording.record import FactInput, RoleValue, StepDraft
from aerona.engine.recording.record import record as record_happening
from aerona.engine.recording.scope import phase_key
from aerona.engine.relations.passions import bereaved
from aerona.engine.sacred.guards import last_rites, unrest_shift
from aerona.engine.transform.record import blocked, record_transformation

LIVING_DEATH_STATUSES = ALIVE_STATUSES
RESTLESS_SPIRIT_SUBTYPE = "restless spirit"
ANCESTOR_SPIRIT_SUBTYPE = "ancestor spirit"
MOURNING_SUBTYPE = MOURNING_RITE
SPIRIT_SUBTYPES = (RESTLESS_SPIRIT_SUBTYPE, ANCESTOR_SPIRIT_SUBTYPE)
MOURNING_HOME_TYPES = frozenset({EntityType.SETTLEMENT, EntityType.PEOPLE})
DEFAULT_CAUSE = "died"


@dataclass(frozen=True)
class DeathResult:
    entity: EntityRow
    heir: EntityRow | None
    text: str


SOUL_DESCENT = "the soul's descent"


async def mourned_deaths(session: AsyncSession, mortal_id: int, epoch: int) -> Moment | None:
    grieved = select(GriefRow.deceased_node_id).where(GriefRow.mourner_node_id == mortal_id, GriefRow.started_epoch == epoch)
    years = await session.scalars(select(EntityRow.stats).where(EntityRow.id.in_(grieved), EntityRow.status != EntityStatus.CANON).order_by(EntityRow.id))
    return latest(*(Moment(year) for stats in years if isinstance(year := getattr(stats, "death_year", None), int)))


async def lived_until(session: AsyncSession, mortal_id: int, epoch: int) -> Moment | None:
    await session.flush()
    found = (
        await session.execute(
            select(StateChangeRow.year, StateChangeRow.season, StateChangeRow.day, StateChangeRow.hour)
            .where(StateChangeRow.node_id == mortal_id, StateChangeRow.epoch == epoch, StateChangeRow.year.is_not(None))
            .order_by(StateChangeRow.year.desc(), StateChangeRow.season.desc(), StateChangeRow.day.desc(), StateChangeRow.hour.desc(), StateChangeRow.id.desc())
            .limit(1)
        )
    ).first()
    return Moment(found.year, found.season, found.day, found.hour) if found is not None and found.year is not None else None


async def death_moment(ctx: TickContext, mortal: EntityRow, killer_id: int | None, cause_id: int | None, year: int | None) -> Moment:
    participants = [node for node in (mortal.id, killer_id) if node is not None]
    cause = await incident_moment(ctx.session, cause_id if cause_id is not None else CAUSE_SCOPE.get())
    floor = latest(anchored(ctx, [mortal.id]), await mourned_deaths(ctx.session, mortal.id, ctx.epoch), await lived_until(ctx.session, mortal.id, ctx.epoch))
    if year is not None:
        chosen = Moment(year).at_least(cause).at_least(floor)
    else:
        chosen = (await moment_for(ctx, ProcessClock.INSTANT, key=f"death.{mortal.id}", participants=participants, cause_moment=cause)).at_least(floor)
    return await keep_deeds_before(ctx, mortal.id, chosen)


AGED_PHASES = frozenset({EpochPhase.FATE, EpochPhase.TRANSITION})


@dataclass(frozen=True)
class AgeTrack:
    age: int
    since: int
    rate: float

    def at(self, year: int) -> int:
        return self.age + round_half_up(max(0, year - self.since) * self.rate)


async def aged_this_epoch(ctx: TickContext) -> bool | None:
    phase = ctx.environment.phase
    if phase is None:
        return None
    if phase is EpochPhase.ENGINE:
        return ctx.environment.aging is not None and ctx.environment.aging.done
    return phase in AGED_PHASES


async def age_at_death(ctx: TickContext, mortal: EntityRow, death_year: int) -> int | None:
    age = stat(mortal, "age")
    aged = await aged_this_epoch(ctx)
    if age is None or aged is None:
        return age
    rate = await aging_rate(ctx, mortal, await ctx.laws(), await PhysicsTable.load(ctx.session, ctx.rules))
    if rate <= 0:
        return age
    start = await world_year(ctx.session)
    if aged:
        end = start + ctx.rules.time.years_per_epoch
        return max(0, age - round_half_up(max(0, end - death_year) * rate))
    born = await birth_year(ctx.session, mortal.id)
    if born is not None and mortal.birth_epoch < ctx.epoch and born + age < start:
        age += round_half_up((start - born - age) * rate)
    seen = await appeared(ctx.session, mortal.id) if born is None else None
    since = max(start, born + age) if born is not None else max(start, seen.year) if seen is not None else start
    return age + round_half_up(max(0, death_year - since) * rate)


async def dated_death(ctx: TickContext, mortal: EntityRow, death_year: int, track: AgeTrack | None) -> int | None:
    age = track.at(death_year) if track is not None else await age_at_death(ctx, mortal, death_year)
    set_stats(mortal, death_year=death_year)
    if age is not None and age != stat(mortal, "age"):
        await age_to(ctx.session, ctx.rules, mortal, age)
    return age


async def world_year(session: AsyncSession) -> int:
    cosmos = await session.get(CosmosRow, SINGLETON_ID)
    return cosmos.epoch_start_year if cosmos is not None else 0


async def death_facts(ctx: TickContext, mortal: EntityRow, manner: DeathCause, age: int, year: int) -> dict[str, FactInput]:
    return {"manner": manner, "age": age, "year": year, "reading": await reading_for(ctx.session, ctx.rules, mortal, manner)}


async def years_since_birth(session: AsyncSession, mortal: EntityRow, death_year: int) -> int | None:
    born = await birth_year(session, mortal.id)
    return death_year - born if born is not None else None


def bodily_apart(age: int | None, years: int | None) -> bool:
    return age is not None and years is not None and years != age


def told_age(age: int | None, years: int | None) -> str:
    if age is None:
        return "unknown"
    return f"{age} in body, {several(years or 0, 'year', 'years')} after their birth" if bodily_apart(age, years) else str(age)


def death_key(*, natural: bool, slain: bool, aged_apart: bool) -> str:
    if natural:
        return "mortal.death.natural_aged" if aged_apart else "mortal.death.natural"
    return "mortal.death.slain" if slain else "mortal.death.cause"


async def mark_dead(ctx: TickContext, mortal: EntityRow, age_text: str, death_year: int, cause: str, *, natural: bool) -> None:
    fate = (
        f"Epoch {ctx.epoch}, world year {death_year}: died at age {age_text}."
        if natural
        else f"Epoch {ctx.epoch}, world year {death_year}: {cause} (age {age_text})."
    )
    ending = f"Died in epoch {ctx.epoch}, at age {age_text}." if natural else f"In epoch {ctx.epoch} {cause} (age {age_text})."
    mortal.description = append_sentence(mortal.description, ending)
    await EntityRepository(ctx.session).set_status(mortal, EntityStatus.DEAD, ctx.epoch, append_sentence(mortal.fate_note, fate))


async def settle_estate(ctx: TickContext, mortal: EntityRow) -> EntityRow | None:
    heir = await pass_rule(ctx, mortal)
    if heir is not None:
        await inherit_memories(ctx.session, ctx.rules, mortal, [heir.id], ctx.epoch)
        ctx.count("rights_inherited", await pass_rights(ctx.session, mortal.id, heir.id, ctx.epoch))
    if await claim(ctx.session, mortal.id, InsuranceCover.LIFE, ctx.rules.insurance.life_payout):
        ctx.count("lives_insured_paid")
    return heir


@contextmanager
def dated_to(ctx: TickContext, moment: Moment) -> Iterator[None]:
    outer = current_scope()
    dated = (
        replace(outer, moment=moment, phase_at=outer.phase_at or outer.moment)
        if outer is not None
        else RecordScope(key=phase_key(ctx.phase), epoch=ctx.epoch, phase=ctx.phase, moment=moment)
    )
    with scoped(dated):
        yield


async def die(
    ctx: TickContext,
    mortal: EntityRow,
    *,
    cause: str = DEFAULT_CAUSE,
    manner: DeathCause | None = None,
    killer_id: int | None = None,
    year: int | None = None,
    natural: bool = False,
    forced: bool = False,
    event_id: int | None = None,
    track: AgeTrack | None = None,
) -> DeathResult | None:
    with closing_the_ended():
        result = await passing(
            ctx, mortal, cause=cause, manner=manner, killer_id=killer_id, year=year, natural=natural, forced=forced, event_id=event_id, track=track
        )
        if result is not None:
            ctx.count("affairs_settled_at_death", (await settle_the_ended(ctx, mortal.id)).affairs)
    return result


async def passing(
    ctx: TickContext,
    mortal: EntityRow,
    *,
    cause: str,
    manner: DeathCause | None,
    killer_id: int | None,
    year: int | None,
    natural: bool,
    forced: bool,
    event_id: int | None,
    track: AgeTrack | None,
) -> DeathResult | None:
    session = ctx.session
    if mortal.entity_type is not EntityType.MORTAL or mortal.status not in LIVING_DEATH_STATUSES or held(mortal.id):
        return None
    entities = EntityRepository(session)
    await entities.load_columns(mortal)
    flags = await entities.flags(mortal.id)
    if not forced and immortal(flags):
        return None
    cause_id = None if natural or killer_id is None or CAUSE_SCOPE.get() is not None else await killing_incident(ctx.session, mortal.id, killer_id)
    moment = await death_moment(ctx, mortal, killer_id, cause_id, year)
    death_year = moment.year
    with dated_to(ctx, moment):
        if natural:
            await last_rites(ctx, mortal, at=moment)
        age = await dated_death(ctx, mortal, death_year, track)
        years = await years_since_birth(session, mortal, death_year)
        await mark_dead(ctx, mortal, told_age(age, years), death_year, cause, natural=natural)
        if event_id is not None:
            mortal.death_event_entity_id = event_id
        killer_kind = await NodeRepository(session).kind_of(killer_id) if killer_id is not None else None
        if killer_id is not None and killer_kind is not None:
            await connect(session, killer_id, mortal.id, BondKind.KILLED, ctx.epoch, description=cause)
        await record_end(ctx, mortal, manner or (DeathCause.OLD_AGE if natural else DeathCause.UNKNOWN))
        await avatar_slain(ctx, mortal.id, killer_id)
        heir = await settle_estate(ctx, mortal)
        ctx.count("memories_inherited", await mourn(session, ctx.rules, mortal, killer_id, ctx.epoch))
        ctx.count("griefs", await bereave(ctx, mortal, killer_id))
        ctx.count("passions_bereaved", await bereaved(ctx, mortal, killer_id))
        act = await killing_act(session, mortal, killer_id, manner)
        if act is not None:
            await judged(ctx, killer_id or mortal.id, mortal.id, act)
    son_id = killer_id if killer_kind is NodeKind.SON else mortal.creator_son_id
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.VICTIM: mortal.id}
    if killer_id is not None and killer_kind is not None:
        roles[IncidentRole.ACTOR] = killer_id
    key = death_key(natural=natural, slain=IncidentRole.ACTOR in roles, aged_apart=bodily_apart(age, years))
    facts = await death_facts(ctx, mortal, manner or (DeathCause.OLD_AGE if natural else DeathCause.UNKNOWN), age or 0, death_year)
    if natural and bodily_apart(age, years) and years is not None:
        facts["years"] = years
    steps = (
        StepDraft(
            StepAction.DIE,
            actor=mortal.id,
            target=killer_id if killer_kind is not None else None,
            outcome=StepOutcome.KILLED,
        ),
    )
    written = await record_happening(ctx, key, roles=roles, facts=facts, steps=steps, son_id=son_id, cause=cause_id, place=mortal.location_id, at_moment=moment)
    text = written.text
    with dated_to(ctx, moment):
        with caused_by(written.incident_id):
            await after_death(ctx, mortal)
        await leave_the_living(ctx, mortal)
        await fallen_body_died(ctx, mortal)
        await sweep_dead_bonds(session, ctx.epoch, mortal.id)
        if await raise_lifespan_to_death_age(session, ctx.rules, mortal, dying=await escaped_judgement(session, ctx.epoch, mortal.id)):
            ctx.count("lifespans_raised")
    ctx.count("deaths")
    return DeathResult(mortal, heir, text)


async def underworld_of(session: AsyncSession, mortal: EntityRow) -> EntityRow | None:
    statement = select(EntityRow).where(
        EntityRow.entity_type == EntityType.REGION,
        EntityRow.status == EntityStatus.CANON,
        EntityRow.is_underworld.is_(True),
        EntityRow.world_id == mortal.world_id,
    )
    found: EntityRow | None = await session.scalar(statement.order_by(EntityRow.id).limit(1))
    if found is not None:
        return found
    world = await session.get(WorldRow, mortal.world_id)
    if world is None or not WORLD_TYPES[world.world_type].realm_of_dead:
        return None
    region: EntityRow | None = await session.scalar(
        select(EntityRow)
        .where(EntityRow.entity_type == EntityType.REGION, EntityRow.status == EntityStatus.CANON, EntityRow.world_id == mortal.world_id)
        .order_by(EntityRow.id)
        .limit(1)
    )
    return region


async def _reward_death_domains(ctx: TickContext) -> None:
    effects = ctx.rules.world_effects
    for son in await living_sons(ctx.session):
        toll = await ctx.god_share(son.id, DomainHook.DEATH_TOLL)
        if toll <= 0:
            continue
        son.essence = min(max_essence(ctx.rules, son.might), son.essence + round(effects.death_domain_essence * toll))
        son.existence = min(PERCENT, son.existence + round(effects.death_domain_existence * toll))


def left_behind(mortal: EntityRow) -> tuple[ItemDeed, int, str]:
    if mortal.location_id is not None:
        return ItemDeed.BURIAL, mortal.id, f"laid in the grave of {mortal.name}"
    return ItemDeed.LOST, mortal.id, f"lost with {mortal.name}, who died far from any grave"


async def heirs_and_shares(ctx: TickContext, mortal: EntityRow, children: list[EntityRow], count: int) -> tuple[list[EntityRow], list[int]]:
    custom = await inheritance_of(ctx.session, mortal)
    willed = await read_will(ctx, mortal, children, custom)
    if willed is not None:
        return [heir for heir, _share in willed], allot(count, [share for _heir, share in willed])
    if custom is InheritanceCustom.SENIORITY:
        heirs = await senior_heirs(ctx, mortal, children)
    else:
        heirs = await bequest_order(ctx.session, mortal, children)
    return heirs, [index % max(1, len(heirs)) for index in range(count)]


async def _bequeath(ctx: TickContext, mortal: EntityRow, buried: frozenset[int] = frozenset()) -> None:
    session = ctx.session
    items = [bond for bond in await active_bonds(session, [BondKind.OWNS], sources=[mortal.id]) if bond.target_node_id not in buried]
    if not items:
        return
    children: list[EntityRow] = []
    for child_id in reversed(await children_of(session, mortal.id)):
        child = await living_entity(session, child_id)
        if child is not None:
            children.append(child)
    heirs, shares = await heirs_and_shares(ctx, mortal, children, len(items))
    receiver: EntityRow | None = heirs[0] if heirs else None
    if receiver is None:
        place = await living_entity(session, mortal.location_id)
        receiver = place if place is not None and place.entity_type in COMMUNITY_TYPES else None
    for index, bond in enumerate(items):
        receiver = heirs[shares[index]] if len(heirs) > 1 else receiver
        await close(session, bond, ctx.epoch, "inheritance")
        if heirs:
            taker = heirs[shares[index]]
            await connect(session, taker.id, bond.target_node_id, BondKind.OWNS, ctx.epoch, description=f"inherited from {mortal.name}")
            if await session.get(ItemProfileRow, bond.target_node_id) is not None:
                record(ctx, bond.target_node_id, ItemDeed.OWNED, taker.id, f"an heirloom of {mortal.name}")
    item_ids = [bond.target_node_id for bond in items]
    if receiver is None:
        for item_id in item_ids:
            if await session.get(ItemProfileRow, item_id) is not None:
                record(ctx, item_id, *left_behind(mortal))
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.PREDECESSOR: mortal.id, IncidentRole.INSTRUMENT: item_ids}
    if receiver is not None:
        roles[IncidentRole.HEIR] = [heir.id for heir in heirs] or [receiver.id]
    await record_happening(ctx, "mortal.inheritance" if receiver is not None else "mortal.inheritance_lost", roles=roles, facts={"items": len(items)})


async def _born_this_epoch(session: AsyncSession, entity_type: EntityType, subtypes: tuple[str, ...], epoch: int) -> int:
    statement = (
        select(func.count())
        .select_from(EntityRow)
        .where(
            EntityRow.entity_type == entity_type,
            EntityRow.origin == EntityOrigin.ENGINE,
            EntityRow.birth_epoch == epoch,
            EntityRow.subtype.in_(list(subtypes)),
        )
    )
    return int(await session.scalar(statement) or 0)


async def _spirits_at(session: AsyncSession, place_id: int | None) -> int:
    if place_id is None:
        return 0
    statement = (
        select(func.count())
        .select_from(EntityRow)
        .where(EntityRow.entity_type == EntityType.SPIRIT, EntityRow.status == EntityStatus.CANON, EntityRow.location_id == place_id)
    )
    return int(await session.scalar(statement) or 0)


async def _is_famous(ctx: TickContext, mortal: EntityRow, flags: set[EntityFlag]) -> bool:
    charisma = stat(mortal, "charisma")
    if charisma is not None and charisma >= ctx.rules.world_effects.famous_min_charisma:
        return True
    if EntityFlag.CHOSEN in flags:
        return True
    return bool(await active_bonds(ctx.session, [BondKind.KILLED], sources=[mortal.id]))


async def _leave_spirit(ctx: TickContext, mortal: EntityRow, underworld: EntityRow | None) -> None:
    session = ctx.session
    effects = ctx.rules.world_effects
    rng = ctx.rng(seed_of("spirit", mortal.id))
    place_id = underworld.id if underworld is not None else mortal.location_id
    rite = await rite_of(session, mortal)
    if await blocked(ctx, TransformKind.SPIRIT_RISING, mortal.id):
        return
    if not rng.chance(
        min(PERCENT, ctx.rules.world_engine.famous_spirit_chance * spirit_factor(ctx.rules, rite) * spirit_share(await remains_of(session, mortal)))
    ):
        return
    if await _spirits_at(session, place_id) >= ctx.rules.deep_world.spirits_per_place_cap:
        return
    if await _born_this_epoch(session, EntityType.SPIRIT, SPIRIT_SUBTYPES, ctx.epoch) >= scaled_cap(
        effects.afterdeath_cap, effects.afterdeath_cap_community_divisor, await count_societies(session)
    ):
        return
    murdered = bool(await active_bonds(session, [BondKind.KILLED], targets=[mortal.id]))
    wronged = ctx.rules.witchcraft.wrongful_unrest if await wrongly_condemned(session, mortal.id) else 0
    base = clamp_int((effects.spirit_unrest_murdered if murdered else effects.spirit_unrest_natural) + await unrest_shift(ctx, mortal) + wronged, 0, PERCENT)
    restless = restless_by_rite(ctx.rules, rite, base, effects.spirit_restless_threshold)
    strength = stat(mortal, "strength")
    origin = f"refused to descend to {underworld.name} or returned from there" if underworld is not None else "returned from the world"
    spirit = await open_record(
        session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.SPIRIT,
            name=f"Spirit of {mortal.name}",
            body=f"After {mortal.name} died, their spirit {origin}.",
            stats=SpiritStats(
                strength=clamp_int(
                    (strength if strength is not None else effects.inheritance_default_stat) / effects.spirit_strength_divisor + effects.spirit_strength_bonus,
                    0,
                    PERCENT,
                ),
                unrest=clamp_int(base + rng.die(effects.spirit_unrest_die), 0, PERCENT),
            ),
            power=max(effects.split_min_power, mortal.power_level - 1),
            location_id=place_id,
            world_id=mortal.world_id,
            subtype=RESTLESS_SPIRIT_SUBTYPE if restless else ANCESTOR_SPIRIT_SUBTYPE,
        ),
    )
    await connect(session, spirit.id, mortal.id, BondKind.DESCENDS_FROM, ctx.epoch, description="their spirit")
    profile = await profile_for(ctx, spirit, mortal)
    profile.alignment = SpiritAlignment.VENGEFUL if restless else SpiritAlignment.GUARDIAN
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.PREDECESSOR: mortal.id, IncidentRole.PRODUCT: spirit.id}
    risen = await record_happening(
        ctx,
        "mortal.spirit_restless" if restless else "mortal.spirit",
        roles=roles,
        facts={"alignment": profile.alignment, "unrest": stat_or(spirit, "unrest", 0)},
        place=place_id,
    )
    await record_transformation(ctx, TransformKind.SPIRIT_RISING, mortal.id, spirit.id, told=risen.incident_id)


async def _start_mourning(ctx: TickContext, mortal: EntityRow) -> None:
    session = ctx.session
    effects = ctx.rules.world_effects
    place = await living_entity(session, mortal.location_id)
    if place is None:
        return
    rng = ctx.rng(seed_of("mourning", mortal.id))
    if not rng.chance(min(PERCENT, ctx.rules.world_engine.mourning_tradition_chance * mourning_factor(ctx.rules, await rite_of(session, mortal)))):
        return
    if await _born_this_epoch(session, EntityType.TRADITION, (MOURNING_SUBTYPE,), ctx.epoch) >= scaled_cap(
        effects.afterdeath_cap, effects.afterdeath_cap_community_divisor, await count_societies(session)
    ):
        return
    tradition = await open_record(
        session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.TRADITION,
            name=f"Mourning of {dynasty_root(mortal.name)}",
            body=f"After the death of {mortal.name}, the people of {place.name} began to commemorate them every year.",
            stats=TraditionStats(spread=effects.mourning_spread, rigidity=effects.mourning_rigidity),
            power=effects.mourning_power,
            world_id=mortal.world_id,
            subtype=MOURNING_SUBTYPE,
        ),
    )
    await connect(session, tradition.id, mortal.id, BondKind.TELLS_OF, ctx.epoch)
    if place.entity_type in MOURNING_HOME_TYPES:
        await connect(session, place.id, tradition.id, BondKind.CELEBRATES, ctx.epoch)
    roles: dict[IncidentRole, RoleValue] = {IncidentRole.ACTOR: place.id, IncidentRole.SUBJECT: mortal.id, IncidentRole.PRODUCT: tradition.id}
    await record_happening(ctx, "mortal.mourning", roles=roles, facts={"spread": effects.mourning_spread}, place=place.id)


async def leave_the_living(ctx: TickContext, mortal: EntityRow) -> None:
    set_stats(mortal, hp=0)
    ctx.count("commands_laid_down", await lay_down_command(ctx.session, mortal.id, ctx.epoch))


async def after_death(ctx: TickContext, mortal: EntityRow) -> None:
    underworld = await underworld_of(ctx.session, mortal)
    if underworld is not None:
        await connect(ctx.session, mortal.id, underworld.id, BondKind.SOUL_DESCENDED_TO, ctx.epoch, description=SOUL_DESCENT)
    await _reward_death_domains(ctx)
    grave = await furnish_grave(ctx, mortal)
    await _bequeath(ctx, mortal, frozenset(grave.items or []) if grave is not None else frozenset())
    flags = await EntityRepository(ctx.session).flags(mortal.id)
    if not await _is_famous(ctx, mortal, flags):
        return
    await _leave_spirit(ctx, mortal, underworld)
    await _start_mourning(ctx, mortal)


async def force_death(ctx: TickContext, mortal_id: int, cause: str, manner: DeathCause = DeathCause.DIVINE) -> DeathResult:
    mortal = await living_entity(ctx.session, mortal_id)
    if mortal is None or mortal.entity_type is not EntityType.MORTAL:
        raise ValidationFailedError("Only a living, named mortal's life can be taken.")
    result = await die(ctx, mortal, cause=cause, manner=manner, forced=True)
    if result is None:
        raise ValidationFailedError("Only a living, named mortal's life can be taken.")
    return result
