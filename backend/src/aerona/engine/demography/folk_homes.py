from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.engine.body.customs import people_of_community
from aerona.engine.primitives.stats import headcount


async def folk_for(session: AsyncSession, settlement: EntityRow) -> EntityRow | None:
    peoples = list(
        await session.scalars(
            select(EntityRow)
            .where(EntityRow.entity_type == EntityType.PEOPLE, EntityRow.status == EntityStatus.CANON, EntityRow.world_id == settlement.world_id)
            .order_by(EntityRow.id)
        )
    )
    if not peoples:
        return None
    near = [people for people in peoples if people.location_id is not None and people.location_id == settlement.location_id]
    return max(near or peoples, key=lambda people: (headcount(people), -people.id))


async def bind_folk(session: AsyncSession, settlement: EntityRow, epoch: int, preferred: EntityRow | None = None) -> EntityRow | None:
    if settlement.entity_type is not EntityType.SETTLEMENT or await people_of_community(session, settlement) is not None:
        return None
    people = preferred if preferred is not None and preferred.entity_type is EntityType.PEOPLE else await folk_for(session, settlement)
    if people is not None:
        await BondRepository(session).connect(BondDraft(settlement.id, people.id, BondKind.DESCENDS_FROM, epoch, "settled by its people"))
    return people
