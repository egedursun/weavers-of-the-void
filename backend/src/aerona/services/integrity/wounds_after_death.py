from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.death_causes import WOUNDLESS_DEATHS
from aerona.db.tables.body import InjuryRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.domain.enums.entity import ENDED_STATUSES
from aerona.engine.phases.body import date_at_death


async def wounds_dealt_after_death(session: AsyncSession) -> list[int]:
    rows = await session.scalars(
        select(InjuryRow.id)
        .join(EntityRow, EntityRow.id == InjuryRow.bearer_node_id)
        .where(EntityRow.status.in_(sorted(ENDED_STATUSES)), EntityRow.end_epoch.is_not(None), InjuryRow.epoch > EntityRow.end_epoch)
        .order_by(InjuryRow.id)
    )
    return list(rows)


async def wound_at_its_death(session: AsyncSession, injury_id: int) -> None:
    row = await session.get(InjuryRow, injury_id)
    if row is None:
        return
    bearer = await session.get(EntityRow, row.bearer_node_id)
    profile = await session.get(MortalProfileRow, row.bearer_node_id)
    if bearer is None:
        return
    if profile is not None and profile.cause_of_death in WOUNDLESS_DEATHS:
        await session.delete(row)
        return
    date_at_death(row, bearer)
