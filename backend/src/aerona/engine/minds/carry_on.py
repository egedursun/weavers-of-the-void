from sqlalchemy import select

from aerona.core.errors import ValidationFailedError
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.minds import MindArchiveRow, MindProfileRow, MindStateRow
from aerona.db.tables.structures import StructureProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.minds import MindSeat
from aerona.domain.enums.structure import StructureKind
from aerona.engine.context import TickContext
from aerona.engine.made.doctrine import doctrine_here
from aerona.engine.minds.continuity import copy_mind, divide_mind, merge_minds, restore_mind, running, transfer_mind
from aerona.engine.minds.law import KEEPING_STANCES
from aerona.engine.primitives.naming import seed_of


async def revive_kept(ctx: TickContext) -> int:
    table = ctx.rules.continuity
    archives = select(MindArchiveRow.structure_entity_id)
    revived = 0
    for state in list(await ctx.session.scalars(select(MindStateRow).where(MindStateRow.holder_node_id.in_(archives)).order_by(MindStateRow.id))):
        entity = await ctx.session.get(EntityRow, state.mind_node_id)
        if entity is None or entity.status is EntityStatus.CANON or held(entity.id, state.holder_node_id):
            continue
        doctrine = await doctrine_here(ctx.session, entity)
        if doctrine is None or doctrine.made_afterlife_stance not in KEEPING_STANCES:
            continue
        if not ctx.rng(seed_of("mind.revive", state.id, ctx.epoch)).chance(table.revive_pct):
            continue
        await restore_mind(ctx, state.id, MindSeat.STRUCTURE, state.holder_node_id)
        revived += 1
    return revived


async def vacant_cores(ctx: TickContext, world_id: int | None) -> list[EntityRow]:
    cores = await ctx.session.scalars(
        select(EntityRow)
        .join(StructureProfileRow, StructureProfileRow.structure_entity_id == EntityRow.id)
        .where(StructureProfileRow.kind == StructureKind.AI_CORE, EntityRow.status == EntityStatus.CANON, EntityRow.world_id == world_id)
        .order_by(EntityRow.id)
    )
    seated = set(await ctx.session.scalars(select(MindProfileRow.seat_node_id).where(MindProfileRow.seat_node_id.is_not(None))))
    return [core for core in cores if not held(core.id) and core.id not in seated]


async def running_minds(ctx: TickContext) -> list[tuple[EntityRow, MindProfileRow]]:
    statement = select(EntityRow, MindProfileRow).join(MindProfileRow, MindProfileRow.node_id == EntityRow.id).where(EntityRow.status == EntityStatus.CANON)
    rows = await ctx.session.execute(statement.order_by(EntityRow.id))
    return [(entity, mind) for entity, mind in rows.all() if running(mind) and not held(entity.id)]


async def spread_copies(ctx: TickContext) -> int:
    table = ctx.rules.continuity
    spread = 0
    for entity, mind in await running_minds(ctx):
        if not mind.copyable or not ctx.rng(seed_of("mind.spread", entity.id, ctx.epoch)).chance(table.spread_pct):
            continue
        cores = await vacant_cores(ctx, entity.world_id)
        if not cores:
            continue
        try:
            await copy_mind(ctx, entity.id, MindSeat.STRUCTURE, cores[0].id)
        except ValidationFailedError:
            continue
        spread += 1
    return spread


async def reseat_stranded(ctx: TickContext) -> int:
    moved = 0
    for entity, mind in await running_minds(ctx):
        if not mind.transferable or mind.seat_node_id in {None, entity.id}:
            continue
        seat = await ctx.session.get(EntityRow, mind.seat_node_id)
        if seat is not None and seat.status is EntityStatus.CANON:
            continue
        cores = [core for core in await vacant_cores(ctx, entity.world_id) if core.id != entity.id]
        if not cores:
            continue
        await transfer_mind(ctx, entity.id, MindSeat.STRUCTURE, cores[0].id)
        moved += 1
    return moved


async def reunite_copies(ctx: TickContext) -> int:
    table = ctx.rules.continuity
    joined = 0
    bonds = await ctx.session.scalars(select(BondRow).where(BondRow.kind == BondKind.COPY_OF, BondRow.state == BondState.ACTIVE).order_by(BondRow.id))
    for bond in list(bonds):
        copy, source = await ctx.session.get(MindProfileRow, bond.source_node_id), await ctx.session.get(MindProfileRow, bond.target_node_id)
        if copy is None or source is None or not (copy.mergeable and source.mergeable and running(copy) and running(source)):
            continue
        if held(copy.node_id, source.node_id) or not ctx.rng(seed_of("mind.reunite", bond.id, ctx.epoch)).chance(table.reunite_pct):
            continue
        try:
            await merge_minds(ctx, source.node_id, copy.node_id)
        except ValidationFailedError:
            continue
        joined += 1
    return joined


async def divide_vast(ctx: TickContext) -> int:
    table = ctx.rules.continuity
    divided = 0
    for entity, mind in await running_minds(ctx):
        if not mind.copyable or mind.capacity < table.divide_capacity:
            continue
        if not ctx.rng(seed_of("mind.divide", entity.id, ctx.epoch)).chance(table.divide_pct):
            continue
        cores = await vacant_cores(ctx, entity.world_id)
        if not cores:
            continue
        await divide_mind(ctx, entity.id, MindSeat.STRUCTURE, cores[0].id)
        divided += 1
    return divided
