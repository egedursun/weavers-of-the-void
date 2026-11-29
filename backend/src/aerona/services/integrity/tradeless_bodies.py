from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.cosmos import CosmosRepository, rules_from_snapshot
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.labour import WorkerBodyRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus
from aerona.engine.labour.bodies import trade_workers, trades_of
from aerona.engine.primitives.records import retire


async def bodies_without_their_trades(session: AsyncSession) -> list[int]:
    cosmos = await CosmosRepository(session).require_cosmos()
    floor = rules_from_snapshot(cosmos.rules_snapshot).labour.dissolve_below_workers
    rows = await session.execute(
        select(WorkerBodyRow, FactionProfileRow.home_entity_id)
        .join(EntityRow, EntityRow.id == WorkerBodyRow.faction_node_id)
        .join(FactionProfileRow, FactionProfileRow.faction_entity_id == WorkerBodyRow.faction_node_id)
        .where(EntityRow.status == EntityStatus.CANON)
        .order_by(WorkerBodyRow.faction_node_id)
    )
    found = []
    for body, home in rows:
        if held(body.faction_node_id) or home is None:
            continue
        if await trade_workers(session, home, trades_of(body)) < floor:
            found.append(body.faction_node_id)
    return found


async def dissolve_tradeless_body(session: AsyncSession, faction_id: int) -> None:
    faction = await session.get(EntityRow, faction_id)
    cosmos = await CosmosRepository(session).require_cosmos()
    if faction is None or faction.status is not EntityStatus.CANON:
        return
    await retire(
        session, faction, cosmos.epoch, f"Epoch {cosmos.epoch}: its trades left the town, and the workers' body dissolved.", append=True, close_bonds=True
    )
