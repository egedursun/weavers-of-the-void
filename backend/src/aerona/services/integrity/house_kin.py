from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.entities import EntityRow
from aerona.db.tables.kin import KinGroupRow
from aerona.domain.enums.entity import EntityStatus
from aerona.engine.kin.groups import close_kin_group


async def kin_of_ended_houses(session: AsyncSession) -> list[int]:
    rows = await session.scalars(
        select(KinGroupRow.house_entity_id)
        .join(EntityRow, EntityRow.id == KinGroupRow.house_entity_id)
        .where(EntityRow.status != EntityStatus.CANON)
        .order_by(KinGroupRow.house_entity_id)
    )
    return sorted({house for house in rows if house is not None})


async def close_kin_of_ended_house(session: AsyncSession, house_id: int) -> None:
    await close_kin_group(session, house_id)
