from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.engine.body.customs import people_of_community
from aerona.engine.demography.folk_homes import bind_folk, folk_for


async def settlements_without_folk(session: AsyncSession) -> list[int]:
    towns = await session.scalars(
        select(EntityRow).where(EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    found: list[int] = []
    for town in towns:
        if not held(town.id) and await people_of_community(session, town) is None and await folk_for(session, town) is not None:
            found.append(town.id)
    return found


async def give_settlement_its_folk(session: AsyncSession, town_id: int) -> None:
    town = await session.get(EntityRow, town_id)
    if town is not None and town.status is EntityStatus.CANON:
        await bind_folk(session, town, (await CosmosRepository(session).require_cosmos()).epoch)
