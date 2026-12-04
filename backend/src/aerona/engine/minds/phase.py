from collections import Counter
from collections.abc import Awaitable, Callable

from sqlalchemy import func, or_, select

from aerona.catalog.kinds.minds import ARCHIVE_KINDS, MIND_PURPOSES
from aerona.catalog.life.domain import STANDING_STATES
from aerona.catalog.life_traits import MEMORY_KIND_TRAITS, having
from aerona.constants.units import PERCENT
from aerona.core.dispatch import Handlers
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.constructs import ConstructRow
from aerona.db.tables.cosmos import CreatorRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.made import ReplicatorLineRow, ReplicatorPresenceRow
from aerona.db.tables.mind import MemoryRow
from aerona.db.tables.minds import MindArchiveRow, MindProfileRow, MindSeatRow, MindStateRow, MindWillChangeRow, RemoteBodyRow
from aerona.db.tables.powers import PowerRow, SourceDensityRow
from aerona.db.tables.sons import SonRow
from aerona.db.tables.structures import StructureProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.constructs import MindWill
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.life_traits import MemoryKindTrait
from aerona.domain.enums.mind import MemoryKind
from aerona.domain.enums.minds import MindPurpose, MindSeat, MindUpkeep, WillCause
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.powers import PowerState
from aerona.domain.enums.records import FactUnit, StepAction, StepOutcome
from aerona.engine.context import TickContext
from aerona.engine.economy.purse import points_of, shift_points
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.made.doctrine import doctrine_here
from aerona.engine.minds.carry_on import divide_vast, reseat_stranded, reunite_copies, revive_kept, spread_copies
from aerona.engine.minds.continuity import keep_disputes
from aerona.engine.minds.instructions import conflict_of
from aerona.engine.minds.kinds import ARCHIVE_UPKEEP, fade_state, tend_purpose, will_cause, will_pull
from aerona.engine.minds.law import KEEPING_STANCES
from aerona.engine.minds.profiles import WILL_ORDER, is_made, law_for, law_lets_will_grow, seed_missing, will_allowed, will_rank, world_of
from aerona.engine.minds.seat_loss import lose_seat, seat_lost
from aerona.engine.networks.book import members_of
from aerona.engine.networks.energy import starved
from aerona.engine.primitives.folk import present_among, towns_of_people
from aerona.engine.primitives.numbers import clamp_int, clamp_percent
from aerona.engine.primitives.queries import close
from aerona.engine.primitives.standing import ended_ids
from aerona.engine.primitives.stats import stat_or
from aerona.engine.recording.record import StepDraft, record
from aerona.engine.recording.record import record as record_incident
from aerona.rules.registry import Rules

REMOTE_FEEDBACK = 30
HARMS = having(MEMORY_KIND_TRAITS, MemoryKindTrait.HARMS)
CARES = having(MEMORY_KIND_TRAITS, MemoryKindTrait.CARES)


Keep = Callable[[TickContext, MindProfileRow, EntityRow], Awaitable[bool]]


UPKEEP: Handlers[MindUpkeep, Keep] = Handlers(MindUpkeep)


@UPKEEP.on(MindUpkeep.NONE)
@UPKEEP.on(MindUpkeep.FOOD)
@UPKEEP.on(MindUpkeep.PLACE)
@UPKEEP.on(MindUpkeep.BELIEF)
@UPKEEP.on(MindUpkeep.HOST)
async def by_itself(_ctx: TickContext, _row: MindProfileRow, _seat: EntityRow) -> bool:
    return True


@UPKEEP.on(MindUpkeep.MAINTENANCE)
async def by_care(ctx: TickContext, row: MindProfileRow, seat: EntityRow) -> bool:
    maker = await ctx.session.get(EntityRow, row.made_by_node_id) if row.made_by_node_id is not None else None
    if maker is not None and maker.status is EntityStatus.CANON:
        return True
    town = await ctx.session.get(EntityRow, seat.location_id) if seat.location_id is not None else None
    return town is not None and stat_or(town, "prosperity", 0) >= ctx.rules.minds.upkeep_prosperity


@UPKEEP.on(MindUpkeep.ENERGY)
async def by_energy(ctx: TickContext, row: MindProfileRow, seat: EntityRow) -> bool:
    if row.upkeep_energy is not None and await starved(ctx.session, seat.location_id, row.upkeep_energy, ctx.rules.networks.shortage_pct):
        return False
    return await by_care(ctx, row, seat)


@UPKEEP.on(MindUpkeep.VIS)
async def by_vis(ctx: TickContext, row: MindProfileRow, seat: EntityRow) -> bool:
    town = await ctx.session.get(EntityRow, seat.location_id) if seat.location_id is not None else None
    region = town.location_id if town is not None else None
    dense = await ctx.session.scalar(
        select(SourceDensityRow.id).where(SourceDensityRow.region_entity_id == region, SourceDensityRow.density >= ctx.rules.minds.vis_density).limit(1)
    )
    return dense is not None or await by_care(ctx, row, seat)


@UPKEEP.on(MindUpkeep.ESSENCE)
async def by_essence(ctx: TickContext, row: MindProfileRow, seat: EntityRow) -> bool:
    giver = row.made_by_node_id
    divine = giver is not None and (await ctx.session.get(SonRow, giver) is not None or await ctx.session.get(CreatorRow, giver) is not None)
    if divine:
        return True
    powered = await ctx.session.scalar(select(PowerRow.id).where(PowerRow.holder_node_id == seat.id, PowerRow.state == PowerState.ACTIVE).limit(1))
    return powered is not None


@UPKEEP.on(MindUpkeep.ATTENTION)
async def by_attention(ctx: TickContext, row: MindProfileRow, seat: EntityRow) -> bool:
    maker = await ctx.session.get(EntityRow, row.made_by_node_id) if row.made_by_node_id is not None else None
    if maker is not None and maker.status is EntityStatus.CANON and maker.world_id == seat.world_id:
        return True
    if seat.location_id is None:
        return False
    folk = await ctx.session.scalar(
        select(func.count())
        .select_from(EntityRow)
        .where(await present_among(ctx.session, [seat.location_id]), EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON)
    )
    return int(folk or 0) >= ctx.rules.minds.attention_folk


UPKEEP.seal()


async def kept(ctx: TickContext, row: MindProfileRow) -> bool:
    if UPKEEP[row.upkeep] is by_itself:
        return True
    seat = await ctx.session.get(EntityRow, row.seat_node_id) if row.seat_node_id is not None else None
    if seat is None or seat.status is not EntityStatus.CANON:
        return False
    return await UPKEEP[row.upkeep](ctx, row, seat)


def change_will(ctx: TickContext, row: MindProfileRow, will: MindWill, cause: WillCause) -> None:
    if "will" in row.locked or will is row.will:
        return
    ctx.session.add(MindWillChangeRow(mind_node_id=row.node_id, from_will=row.will, to_will=will, cause=cause, epoch=ctx.epoch))
    row.will = will


async def tend_seat(ctx: TickContext, row: MindProfileRow) -> None:
    table, will = ctx.rules.minds, ctx.rules.mind_will
    if "seat" not in row.locked and await seat_lost(ctx, row):
        await lose_seat(ctx, row)
        return
    if await kept(ctx, row):
        if "stability" not in row.locked:
            row.stability = clamp_percent(row.stability + table.kept_stability_gain)
        if "maker_bond" not in row.locked and row.made_by_node_id is not None:
            row.maker_bond = clamp_int(row.maker_bond + will.bond_care, -PERCENT, PERCENT)
        return
    if "stability" not in row.locked:
        row.stability = clamp_percent(row.stability - table.unkept_stability_loss)
    if "maker_bond" not in row.locked and row.made_by_node_id is not None:
        row.maker_bond = clamp_int(row.maker_bond - will.bond_neglect, -PERCENT, PERCENT)
    if row.stability <= 0 and "dormant" not in row.locked and not row.dormant:
        row.dormant = True
        await record_incident(ctx, "mind.dormant", roles={IncidentRole.SUBJECT: row.node_id}, facts={"stability": row.stability})


async def drift(ctx: TickContext, row: MindProfileRow) -> None:
    table = ctx.rules.minds
    if row.stability >= table.low_stability:
        return
    if "drift_pct" not in row.locked:
        row.drift_pct = clamp_percent(row.drift_pct + table.stability_drift)
    if row.perfect_recall:
        return
    for memory in await ctx.session.scalars(select(MemoryRow).where(MemoryRow.holder_node_id == row.node_id, MemoryRow.kind != MemoryKind.MEMORY_GAP)):
        step = table.memory_fade if memory.magnitude > 0 else -table.memory_fade
        memory.magnitude = memory.magnitude - step if abs(memory.magnitude) > table.memory_fade else 0


async def memory_counts(ctx: TickContext, ids: list[int]) -> tuple[Counter[int], Counter[int]]:
    harms: Counter[int] = Counter()
    cares: Counter[int] = Counter()
    if not ids:
        return harms, cares
    statement = (
        select(MemoryRow.holder_node_id, MemoryRow.kind, func.count())
        .where(MemoryRow.holder_node_id.in_(ids))
        .group_by(MemoryRow.holder_node_id, MemoryRow.kind)
    )
    for holder, kind, count in await ctx.session.execute(statement):
        if kind in HARMS:
            harms[holder] += count
        elif kind in CARES:
            cares[holder] += count
    return harms, cares


async def grow_will(ctx: TickContext, row: MindProfileRow, harms: int, cares: int, free_near: bool) -> None:
    table = ctx.rules.mind_will
    law = await law_for(ctx.session, await world_of(ctx.session, row.node_id), row.origin)
    if not will_allowed(law, row.will):
        change_will(ctx, row, WILL_ORDER[max(0, will_rank(row.will) - 1)], WillCause.DAMAGE)
        return
    if row.will not in {MindWill.INSTRUCTED, MindWill.EMERGENT} or not law_lets_will_grow(law):
        return
    run_share = min(1.0, row.run_epochs / table.run_epochs)
    conflict = await conflict_of(ctx, row.node_id)
    chance = table.base_chance + run_share * table.base_chance * 2 + conflict * table.conflict_weight_pct / PERCENT
    chance += harms * table.harm_weight + cares * table.care_weight + (table.contact_weight if free_near else 0) + await will_pull(ctx, row)
    chance = chance * MIND_PURPOSES[row.purpose].will_pct / PERCENT
    if not ctx.rng(f"mind.will.{row.node_id}.{ctx.epoch}").chance(min(PERCENT, chance)):
        return
    cause = await will_cause(ctx, row, harms, cares, conflict=conflict, free_near=free_near)
    grown = MindWill.EMERGENT if row.will is MindWill.INSTRUCTED else MindWill.FULL
    if not will_allowed(law, grown):
        return
    change_will(ctx, row, grown, cause)
    await record_incident(ctx, "mind.will_grew", roles={IncidentRole.SUBJECT: row.node_id}, facts={"will": grown, "cause": cause})


async def lose_will(ctx: TickContext, row: MindProfileRow) -> None:
    table = ctx.rules.mind_will
    if row.stability >= table.loss_below_stability or row.will in {MindWill.NONE, MindWill.INSTRUCTED}:
        return
    if ctx.rng(f"mind.will_lost.{row.node_id}.{ctx.epoch}").chance(table.base_chance * 5):
        change_will(ctx, row, WILL_ORDER[will_rank(row.will) - 1], WillCause.DAMAGE)


async def exceed(ctx: TickContext, row: MindProfileRow) -> None:
    if row.will is not MindWill.FULL:
        return
    maker = await ctx.session.get(MindProfileRow, row.made_by_node_id) if row.made_by_node_id is not None else None
    best = max(ctx.rules.minds.baseline_capacity, maker.capacity if maker is not None else 0)
    if row.capacity >= min(PERCENT, best + ctx.rules.mind_will.exceeding_margin):
        change_will(ctx, row, MindWill.EXCEEDING, WillCause.EXCEEDING)
        await record_incident(ctx, "mind.exceeding", roles={IncidentRole.SUBJECT: row.node_id}, facts={"capacity": row.capacity, "maker_capacity": best})


async def depart(ctx: TickContext, row: MindProfileRow) -> None:
    table = ctx.rules.mind_will
    if row.will not in {MindWill.FULL, MindWill.EXCEEDING} or row.made_by_node_id is None or row.maker_bond > table.departure_bond:
        return
    if "purpose" in row.locked or not ctx.rng(f"mind.depart.{row.node_id}.{ctx.epoch}").chance(table.departure_chance):
        return
    maker = row.made_by_node_id
    row.purpose = MindPurpose.FREE
    if "made_by_node_id" not in row.locked:
        row.made_by_node_id = None
    await record_incident(ctx, "mind.departed", roles={IncidentRole.SUBJECT: row.node_id, IncidentRole.MAKER: maker})


async def complexity(ctx: TickContext, row: MindProfileRow, parts: Counter[int]) -> float:
    table = ctx.rules.mind_awakening
    members = parts[row.node_id] + await members_of(ctx.session, row.node_id)
    return row.capacity * table.capacity_weight_pct / PERCENT + row.run_epochs * table.run_weight + members * table.member_weight


async def awaken(ctx: TickContext, row: MindProfileRow, parts: Counter[int]) -> None:
    table = ctx.rules.mind_awakening
    if row.will is not MindWill.NONE or row.seat in {MindSeat.NONE, MindSeat.DIVINE, MindSeat.BODY}:
        return
    if not law_lets_will_grow(await law_for(ctx.session, await world_of(ctx.session, row.node_id), row.origin)):
        return
    if await complexity(ctx, row, parts) < table.threshold or not ctx.rng(f"mind.awaken.{row.node_id}.{ctx.epoch}").chance(table.chance):
        return
    change_will(ctx, row, MindWill.EMERGENT, WillCause.CAPACITY)
    await record_incident(ctx, "mind.awakened", roles={IncidentRole.SUBJECT: row.node_id}, facts={"capacity": row.capacity})


async def bodies_of(ctx: TickContext, row: MindProfileRow) -> list[int]:
    anchor = row.seat_node_id or row.node_id
    towns = await towns_of_people(ctx.session, anchor)
    if towns:
        return towns
    places = await ctx.session.scalars(
        select(ReplicatorPresenceRow.place_node_id)
        .join(ReplicatorLineRow, ReplicatorLineRow.id == ReplicatorPresenceRow.line_id)
        .where(ReplicatorLineRow.mind_node_id == row.node_id, ReplicatorPresenceRow.mass > 0)
        .order_by(ReplicatorPresenceRow.place_node_id)
    )
    found = sorted(set(places))
    if found:
        return found
    group, frontier = {anchor}, [anchor]
    while frontier:
        node = frontier.pop()
        for source, target in await ctx.session.execute(
            select(BondRow.source_node_id, BondRow.target_node_id).where(
                BondRow.kind == BondKind.LINKED_WITH, BondRow.state == BondState.ACTIVE, or_(BondRow.source_node_id == node, BondRow.target_node_id == node)
            )
        ):
            other = target if source == node else source
            if other not in group:
                group.add(other)
                frontier.append(other)
    return sorted(group) if len(group) > 1 else []


async def seat_hives(ctx: TickContext) -> int:
    seated = select(MindSeatRow.mind_node_id)
    hives = select(MindProfileRow).where(MindProfileRow.seat == MindSeat.BODIES, MindProfileRow.node_id.not_in(seated)).order_by(MindProfileRow.node_id)
    made = 0
    for row in list(await ctx.session.scalars(hives)):
        if held(row.node_id) or "seat" in row.locked:
            continue
        towns = [town for town in await bodies_of(ctx, row) if not held(town)]
        for town in towns:
            ctx.session.add(MindSeatRow(mind_node_id=row.node_id, part_node_id=town, share_pct=max(1, PERCENT // len(towns)), vital=len(towns) == 1, locked=[]))
            made += 1
    return made


async def found_archives(ctx: TickContext) -> int:
    founded = 0
    kept = set(await ctx.session.scalars(select(MindArchiveRow.structure_entity_id)))
    keepers = select(StructureProfileRow).where(
        StructureProfileRow.kind.in_(sorted(ARCHIVE_KINDS)), StructureProfileRow.construction_state.in_(sorted(STANDING_STATES))
    )
    for structure in list(await ctx.session.scalars(keepers.order_by(StructureProfileRow.structure_entity_id))):
        building = await ctx.session.get(EntityRow, structure.structure_entity_id)
        if structure.structure_entity_id in kept or building is None or building.status is not EntityStatus.CANON or held(building.id):
            continue
        town = await ctx.session.get(EntityRow, building.location_id) if building.location_id is not None else None
        doctrine = await doctrine_here(ctx.session, building)
        keeps = doctrine is not None and doctrine.made_afterlife_stance in KEEPING_STANCES
        if town is None or not keeps or not await made_minds_near(ctx, town.id):
            continue
        ctx.session.add(MindArchiveRow(structure_entity_id=building.id, holder_node_id=structure.builder_entity_id or town.id, locked=[]))
        founded += 1
        await record_incident(
            ctx, "mind.archive_founded", roles={IncidentRole.PLACE: building.id, IncidentRole.OWNER: structure.builder_entity_id or town.id}, place=building.id
        )
    return founded


async def made_minds_near(ctx: TickContext, town_id: int) -> bool:
    here = select(EntityRow.id).where(await present_among(ctx.session, [town_id]))
    minds = await ctx.session.scalars(select(MindProfileRow).where(MindProfileRow.node_id.in_(here)).order_by(MindProfileRow.node_id))
    return any(is_made(row) for row in minds)


async def keep_archives(ctx: TickContext) -> int:
    lost = 0
    limit = ctx.rules.minds.archive_unpaid_limit
    for archive in list(await ctx.session.scalars(select(MindArchiveRow).order_by(MindArchiveRow.structure_entity_id))):
        if held(archive.structure_entity_id, archive.holder_node_id):
            continue
        holder = await ctx.session.get(EntityRow, archive.holder_node_id) if archive.holder_node_id is not None else None
        upkeep = archive.upkeep * ARCHIVE_UPKEEP[archive.access] // PERCENT
        paid = holder is not None and holder.status is EntityStatus.CANON and await points_of(ctx.session, holder) >= upkeep
        if "unpaid_epochs" not in archive.locked:
            archive.unpaid_epochs = 0 if paid else archive.unpaid_epochs + 1
        if archive.unpaid_epochs < limit:
            continue
        oldest = await ctx.session.scalar(
            select(MindStateRow).where(MindStateRow.holder_node_id == archive.structure_entity_id).order_by(MindStateRow.taken_epoch, MindStateRow.id).limit(1)
        )
        if oldest is not None and not oldest.locked and not held(oldest.mind_node_id):
            await ctx.session.delete(oldest)
            lost += 1
            await record_incident(
                ctx,
                "mind.archive_lost",
                roles={IncidentRole.PLACE: archive.structure_entity_id, IncidentRole.SUBJECT: oldest.mind_node_id},
                place=archive.structure_entity_id,
            )
    return lost


async def charge_states(ctx: TickContext) -> int:
    charged = 0
    for state in list(await ctx.session.scalars(select(MindStateRow).where(MindStateRow.owner_node_id.is_not(None)).order_by(MindStateRow.id))):
        owner = await ctx.session.get(EntityRow, state.owner_node_id)
        if owner is None or owner.status is not EntityStatus.CANON or held(owner.id):
            continue
        await shift_points(ctx.session, owner, -ctx.rules.minds.storage_upkeep * state.copies)
        fade_state(state)
        charged += 1
    return charged


async def break_links(ctx: TickContext) -> int:
    broken = 0
    links = select(BondRow).where(BondRow.kind == BondKind.LINKED_WITH, BondRow.state == BondState.ACTIVE).order_by(BondRow.id)
    for bond in list(await ctx.session.scalars(links)):
        ends = [await ctx.session.get(EntityRow, node) for node in (bond.source_node_id, bond.target_node_id)]
        if all(end is not None and end.status is EntityStatus.CANON for end in ends) or held(bond.source_node_id, bond.target_node_id):
            continue
        await close(ctx.session, bond, ctx.epoch, "the link broke")
        for end in ends:
            mind = await ctx.session.get(MindProfileRow, end.id) if end is not None and end.status is EntityStatus.CANON else None
            if mind is not None and "stability" not in mind.locked:
                mind.stability = clamp_percent(mind.stability - ctx.rules.interfaces.broken_link_stress)
        stress = ctx.rules.interfaces.broken_link_stress
        unlinked = StepDraft(
            StepAction.UNLINK,
            actor=bond.source_node_id,
            target=bond.target_node_id,
            amount=float(stress),
            unit=FactUnit.PERCENT,
            outcome=StepOutcome.SUCCESS,
            record_table=BondRow.__tablename__,
            record_key=str(bond.id),
        )
        await record_incident(
            ctx,
            "mind.link_broken",
            roles={IncidentRole.ACTOR: bond.source_node_id, IncidentRole.CO_ACTOR: bond.target_node_id},
            facts={"stress": stress},
            steps=(unlinked,),
        )
        broken += 1
    return broken


def bodies_allowed(rules: Rules, mind: MindProfileRow | None) -> int:
    capacity = mind.capacity if mind is not None else rules.minds.baseline_capacity
    return max(1, capacity // rules.interfaces.bodies_per_capacity)


async def take_up_bodies(ctx: TickContext) -> int:
    running = {row.body_node_id: row.mind_node_id for row in await ctx.session.scalars(select(RemoteBodyRow))}
    taken = 0
    for construct in list(await ctx.session.scalars(select(ConstructRow).where(ConstructRow.maker_entity_id.is_not(None)).order_by(ConstructRow.entity_id))):
        maker_id = construct.maker_entity_id
        if maker_id is None or construct.entity_id in running or held(construct.entity_id, maker_id):
            continue
        body = await ctx.session.get(EntityRow, construct.entity_id)
        mind = await ctx.session.get(MindProfileRow, maker_id)
        maker = await ctx.session.get(EntityRow, maker_id)
        if body is None or body.status is not EntityStatus.CANON or mind is None or mind.dormant or maker is None or maker.status is not EntityStatus.CANON:
            continue
        if sum(1 for owner in running.values() if owner == maker_id) >= bodies_allowed(ctx.rules, mind):
            continue
        ctx.session.add(RemoteBodyRow(body_node_id=body.id, mind_node_id=maker_id, feedback_pct=REMOTE_FEEDBACK, since_epoch=ctx.epoch, locked=[]))
        running[body.id] = maker_id
        await record(ctx, "minds.body_taken_up", roles={IncidentRole.ACTOR: maker_id, IncidentRole.INSTRUMENT: body.id})
        taken += 1
    return taken


async def keep_remote_bodies(ctx: TickContext) -> int:
    stranded = 0
    for link in list(await ctx.session.scalars(select(RemoteBodyRow).order_by(RemoteBodyRow.body_node_id))):
        if held(link.body_node_id, link.mind_node_id):
            continue
        body = await ctx.session.get(EntityRow, link.body_node_id)
        mind = await ctx.session.get(MindProfileRow, link.mind_node_id)
        if body is not None and body.status is EntityStatus.CANON and mind is not None and not mind.dormant:
            continue
        if mind is not None and "stability" not in mind.locked and (body is None or body.status is not EntityStatus.CANON):
            mind.stability = clamp_percent(mind.stability - link.feedback_pct)
        await ctx.session.delete(link)
        stranded += 1
    return stranded


@reads(
    "cult.zeal",
    "table.bonds",
    "table.constructs",
    "table.creator",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.memories",
    "table.mind_archives",
    "table.mind_laws",
    "table.mind_profiles",
    "table.mind_seats",
    "table.mind_states",
    "table.node_births",
    "table.nodes",
    "table.remote_bodies",
    "table.replicator_lines",
    "table.replicator_presence",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.structure_profiles",
    "table.worlds",
)
@writes(
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.memories",
    "table.mind_archives",
    "table.mind_profiles",
    "table.mind_seats",
    "table.mind_states",
    "table.mind_will_changes",
    "table.nodes",
    "table.remote_bodies",
)
async def minds(ctx: TickContext) -> None:
    ctx.count("minds_seeded", await seed_missing(ctx.session, ctx.rules, ctx.epoch))
    ctx.count("hive_seats_found", await seat_hives(ctx))
    living = select(MindProfileRow).where(MindProfileRow.node_id.not_in(ended_ids())).order_by(MindProfileRow.node_id)
    made = [row for row in await ctx.session.scalars(living) if is_made(row) and not held(row.node_id)]
    harms, cares = await memory_counts(ctx, [row.node_id for row in made])
    parts = Counter(part for part in await ctx.session.scalars(select(MindSeatRow.mind_node_id)))
    free_worlds = {await world_of(ctx.session, row.node_id) for row in made if row.will in {MindWill.FULL, MindWill.EXCEEDING}}
    for row in made:
        if row.dormant:
            continue
        row.run_epochs += 1
        row.updated_epoch = ctx.epoch
        await tend_seat(ctx, row)
        await drift(ctx, row)
        await grow_will(ctx, row, harms[row.node_id], cares[row.node_id], await world_of(ctx.session, row.node_id) in free_worlds)
        await lose_will(ctx, row)
        await exceed(ctx, row)
        await depart(ctx, row)
        await tend_purpose(ctx, row)
        await awaken(ctx, row, parts)
    ctx.count("archives_founded", await found_archives(ctx))
    ctx.count("archives_lost", await keep_archives(ctx))
    ctx.count("minds_revived", await revive_kept(ctx))
    ctx.count("minds_spread", await spread_copies(ctx))
    ctx.count("minds_reseated", await reseat_stranded(ctx))
    ctx.count("minds_reunited", await reunite_copies(ctx))
    ctx.count("minds_divided", await divide_vast(ctx))
    ctx.count("copy_disputes", await keep_disputes(ctx))
    ctx.count("remote_bodies_stranded", await keep_remote_bodies(ctx))
    ctx.count("remote_bodies_taken_up", await take_up_bodies(ctx))
    ctx.count("saved_states_charged", await charge_states(ctx))
    ctx.count("links_broken", await break_links(ctx))
    await ctx.session.flush()
