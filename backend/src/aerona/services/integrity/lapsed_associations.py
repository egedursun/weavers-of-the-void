from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.cosmos import CosmosRepository, rules_from_snapshot
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus
from aerona.engine.honours.veterans import associations_standing, veterans_at
from aerona.engine.primitives.records import retire


async def associations_without_veterans(session: AsyncSession) -> list[int]:
    cosmos = await CosmosRepository(session).require_cosmos()
    floor = rules_from_snapshot(cosmos.rules_snapshot).veterans.association_lapse_below
    return [faction.id for faction, town_id in await associations_standing(session) if not held(faction.id) and await veterans_at(session, town_id) < floor]


async def lapse_association(session: AsyncSession, faction_id: int) -> None:
    faction = await session.get(EntityRow, faction_id)
    cosmos = await CosmosRepository(session).require_cosmos()
    if faction is None or faction.status is not EntityStatus.CANON:
        return
    await retire(session, faction, cosmos.epoch, f"Epoch {cosmos.epoch}: its veterans had passed, and the association lapsed.", append=True, close_bonds=True)
