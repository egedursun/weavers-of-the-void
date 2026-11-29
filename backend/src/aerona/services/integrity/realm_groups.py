from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.estates import EstateProfileRow, MovementProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import ENDED_STATUSES, EntityStatus
from aerona.engine.primitives.records import retire


async def groups_of_ended_realms(session: AsyncSession) -> list[int]:
    realm = aliased(EntityRow)
    found: set[int] = set()
    for profile in (EstateProfileRow, MovementProfileRow):
        rows = await session.scalars(
            select(profile.faction_entity_id)
            .join(EntityRow, EntityRow.id == profile.faction_entity_id)
            .join(realm, realm.id == profile.polity_entity_id)
            .where(EntityRow.status == EntityStatus.CANON, realm.status.in_(sorted(ENDED_STATUSES)))
            .order_by(profile.faction_entity_id)
        )
        found.update(faction_id for faction_id in rows if not held(faction_id))
    return sorted(found)


async def dissolve_with_its_realm(session: AsyncSession, faction_id: int) -> None:
    faction = await session.get(EntityRow, faction_id)
    cosmos = await CosmosRepository(session).require_cosmos()
    if faction is None or faction.status is not EntityStatus.CANON:
        return
    await retire(session, faction, cosmos.epoch, f"Epoch {cosmos.epoch}: the realm it stood in had ended, and it dissolved.", append=True, close_bonds=True)
