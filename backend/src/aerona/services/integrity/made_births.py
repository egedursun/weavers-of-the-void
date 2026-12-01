from sqlalchemy import Subquery, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.node import NodeBirthRow, NodeRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityOrigin, EntityType
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.models.moment import Moment
from aerona.engine.recording.births import GENESIS, GENESIS_EPOCH, MADE_TABLES, made_by, made_in_genesis, years_per_epoch

YEAR = "year"


def made(years: int) -> Subquery:
    year = func.coalesce(StateChangeRow.year, StateChangeRow.epoch * years - 1)
    return (
        select(
            StateChangeRow.node_id,
            func.min(year).label("made"),
        )
        .where(
            StateChangeRow.operation == LedgerOperation.INSERT,
            StateChangeRow.table_name.in_(MADE_TABLES),
            (StateChangeRow.year.is_not(None)) | (StateChangeRow.epoch > GENESIS_EPOCH),
        )
        .group_by(StateChangeRow.node_id)
        .subquery()
    )


async def born_after_their_making(session: AsyncSession) -> list[int]:
    making = made(await years_per_epoch(session))
    made_first = case((EntityRow.origin == EntityOrigin.CREATOR, GENESIS.year), else_=making.c.made)
    rows = await session.execute(
        select(NodeBirthRow.node_id, NodeBirthRow.locked)
        .join(EntityRow, EntityRow.id == NodeBirthRow.node_id)
        .outerjoin(making, making.c.node_id == NodeBirthRow.node_id)
        .where(
            EntityRow.entity_type != EntityType.MORTAL,
            ((EntityRow.origin == EntityOrigin.CREATOR) & (EntityRow.birth_epoch == GENESIS_EPOCH)) | (making.c.made.is_not(None)),
            NodeBirthRow.year > made_first,
        )
        .order_by(NodeBirthRow.node_id)
    )
    genesis_nodes = await session.execute(
        select(NodeBirthRow.node_id, NodeBirthRow.locked)
        .join(StateChangeRow, StateChangeRow.node_id == NodeBirthRow.node_id)
        .outerjoin(EntityRow, EntityRow.id == NodeBirthRow.node_id)
        .where(
            EntityRow.id.is_(None),
            StateChangeRow.table_name == NodeRow.__tablename__,
            StateChangeRow.operation == LedgerOperation.INSERT,
            StateChangeRow.epoch == GENESIS_EPOCH,
            StateChangeRow.phase.is_(None),
            NodeBirthRow.year > GENESIS.year,
        )
        .order_by(NodeBirthRow.node_id)
    )
    found = {node for node, locked in [*rows, *genesis_nodes] if YEAR not in (locked or []) and not held(node)}
    return sorted(found)


async def date_birth_at_making(session: AsyncSession, node_id: int) -> None:
    row = await session.get(NodeBirthRow, node_id)
    making = (
        GENESIS
        if await made_in_genesis(session, node_id, await session.get(NodeRow, node_id))
        else await made_by(session, node_id)
        if row is not None
        else None
    )
    if row is None or making is None or YEAR in (row.locked or []):
        return
    if making.before(Moment(row.year, row.season, row.day, row.hour)):
        row.year, row.season, row.day, row.hour = making.year, making.season, making.day, making.hour
