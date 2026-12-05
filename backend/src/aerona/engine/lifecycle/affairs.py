from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from typing import Any

from sqlalchemy import Select, Table, and_, or_, select

from aerona.catalog.affairs import OUTLIVES
from aerona.catalog.ended_columns import EXPLICIT, HELD_IN_MIND, ColumnRule, Settlement
from aerona.db.base import Base
from aerona.db.repositories.bonds import BondRepository
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import closing_the_ended, held
from aerona.domain.enums.bond import BondState
from aerona.domain.enums.entity import ENDED_STATUSES
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.recording.record import record
from aerona.engine.recording.scope import recording


@dataclass(frozen=True)
class Settled:
    row: type[Any]
    column: str
    rule: ColumnRule


ENDING = [kind for kind, outlives in OUTLIVES.items() if not outlives]


@dataclass
class AffairTally:
    affairs: int = 0
    ties: int = 0
    holders: int = 0


@cache
def settled_columns() -> tuple[Settled, ...]:
    classes = {mapper.local_table.name: mapper for mapper in Base.registry.mappers if isinstance(mapper.local_table, Table)}
    found: list[Settled] = []
    for (table, column), rule in sorted(EXPLICIT.items()):
        mapper = classes.get(table)
        if mapper is None or rule.settlement is Settlement.FREEZE:
            continue
        found.append(Settled(mapper.class_, mapper.get_property_by_column(mapper.local_table.columns[column]).key, rule))
    return tuple(found)


def ended() -> Select[int]:
    return select(EntityRow.id).where(EntityRow.status.in_(sorted(ENDED_STATUSES)))


Holders = Select[int] | list[int]


async def open_affairs(ctx: TickContext, holders: Holders) -> dict[int, list[tuple[object, Settled]]]:
    found: dict[int, list[tuple[object, Settled]]] = defaultdict(list)
    taken: set[int] = set()
    for settled in settled_columns():
        side = getattr(settled.row, settled.column)
        statement = select(settled.row).where(side.in_(holders))
        closing = settled.rule.closing
        if closing is not None:
            statement = statement.where(getattr(settled.row, closing.column).in_(sorted(closing.active)))
        for row in await ctx.session.scalars(statement.order_by(*settled.row.__table__.primary_key.columns)):
            if id(row) not in taken:
                taken.add(id(row))
                found[int(getattr(row, settled.column))].append((row, settled))
    return found


async def open_ties(ctx: TickContext, holders: Holders) -> dict[int, list[BondRow]]:
    gone = set(await ctx.session.scalars(ended())) if not isinstance(holders, list) else set(holders)
    statement = select(BondRow).where(
        BondRow.state == BondState.ACTIVE,
        BondRow.kind.in_(ENDING),
        or_(BondRow.source_node_id.in_(holders), and_(BondRow.target_node_id.in_(holders), BondRow.kind.not_in(sorted(HELD_IN_MIND)))),
    )
    found: dict[int, list[BondRow]] = defaultdict(list)
    for tie in await ctx.session.scalars(statement.order_by(BondRow.id)):
        found[tie.source_node_id if tie.source_node_id in gone else tie.target_node_id].append(tie)
    return found


async def ended_lately(ctx: TickContext, holder: int) -> bool:
    end = await ctx.session.scalar(select(EntityRow.end_epoch).where(EntityRow.id == holder))
    return end is None or end >= ctx.epoch - 1


async def settle_affairs(ctx: TickContext, bonds: BondRepository, affairs: list[tuple[object, Settled]], ties: list[BondRow]) -> None:
    for row, settled in affairs:
        closing = settled.rule.closing
        if settled.rule.settlement is Settlement.CLOSE and closing is not None:
            setattr(row, closing.column, closing.ended)
        elif settled.rule.settlement is Settlement.VACATE:
            setattr(row, settled.column, None)
        else:
            await ctx.session.delete(row)
    for tie in ties:
        await bonds.deactivate(tie, ctx.epoch, "the end of one bound by it")


async def close_affairs(ctx: TickContext, tally: AffairTally, holders: Holders | None = None) -> None:
    bonds = BondRepository(ctx.session)
    chosen = ended() if holders is None else holders
    affairs_of = await open_affairs(ctx, chosen)
    ties_of = await open_ties(ctx, chosen)
    for holder in sorted(set(affairs_of) | set(ties_of)):
        if held(holder):
            continue
        affairs = affairs_of.get(holder, [])
        ties = [tie for tie in ties_of.get(holder, []) if not held(tie.source_node_id, tie.target_node_id)]
        if not affairs and not ties:
            continue
        if await ended_lately(ctx, holder):
            async with recording(ctx, "lifecycle.affairs_closed", participants=[holder]):
                await settle_affairs(ctx, bonds, affairs, ties)
                await record(ctx, "lifecycle.affairs_closed", roles={IncidentRole.SUBJECT: holder}, facts={"affairs": len(affairs), "ties": len(ties)})
        else:
            await settle_affairs(ctx, bonds, affairs, ties)
        tally.affairs += len(affairs)
        tally.ties += len(ties)
        tally.holders += 1
    await ctx.session.flush()


async def settle_the_ended(ctx: TickContext, node_id: int) -> AffairTally:
    tally = AffairTally()
    with closing_the_ended():
        await close_affairs(ctx, tally, [node_id])
    return tally
