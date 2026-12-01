from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.life.powers import AT_DEATH_POWER_ORIGINS
from aerona.db.tables.powers import PowerRow
from aerona.db.write_guard import held
from aerona.domain.enums.powers import PowerState


async def end_powers(session: AsyncSession, holders: Select[int] | list[int]) -> int:
    ended = 0
    statement = select(PowerRow).where(PowerRow.holder_node_id.in_(holders), PowerRow.state != PowerState.LOST).order_by(PowerRow.id)
    for power in list(await session.scalars(statement)):
        if held(power.holder_node_id) or "state" in power.locked:
            continue
        if power.origin in AT_DEATH_POWER_ORIGINS and power.item_node_id is not None and power.item_node_id != power.holder_node_id:
            power.holder_node_id = power.item_node_id
            power.state = PowerState.LATENT
        else:
            power.state = PowerState.LOST
        ended += 1
    return ended
