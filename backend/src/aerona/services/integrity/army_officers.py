from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.military import ArmyOfficerRow
from aerona.db.tables.warfare import ArmyRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.military import ArmyRole


async def commanders_without_a_seat(session: AsyncSession) -> list[int]:
    seated = select(ArmyOfficerRow.army_entity_id).where(ArmyOfficerRow.role == ArmyRole.COMMANDER, ArmyOfficerRow.until_epoch.is_(None))
    armies = await session.scalars(
        select(ArmyRow.entity_id)
        .join(EntityRow, EntityRow.id == ArmyRow.commander_entity_id)
        .where(ArmyRow.disbanded_epoch.is_(None), EntityRow.status == EntityStatus.CANON, ArmyRow.entity_id.not_in(seated))
        .order_by(ArmyRow.entity_id)
    )
    return [army_id for army_id in armies if not held(army_id)]


async def seat_the_commander(session: AsyncSession, army_id: int) -> None:
    army = await session.get(ArmyRow, army_id)
    if army is None or army.commander_entity_id is None:
        return
    epoch = (await CosmosRepository(session).require_cosmos()).epoch
    session.add(ArmyOfficerRow(army_entity_id=army_id, mortal_entity_id=army.commander_entity_id, role=ArmyRole.COMMANDER, since_epoch=epoch, locked=[]))
