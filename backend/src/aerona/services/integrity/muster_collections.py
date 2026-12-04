from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.gatherings import GATHERING_COLLECTIONS, HOST_ROLES, RANKED_GUESTS
from aerona.core.grammar import spoken
from aerona.db.tables.gatherings import CollectionMemberRow, CollectionRow, GatheringRow
from aerona.domain.enums.gathering import CollectionKind, CollectionRole


async def musters_filed_as_wars(session: AsyncSession) -> list[int]:
    rows = await session.scalars(
        select(CollectionRow.id)
        .join(GatheringRow, GatheringRow.collection_id == CollectionRow.id)
        .where(GatheringRow.kind.in_(sorted(RANKED_GUESTS)), CollectionRow.kind == CollectionKind.WAR, CollectionRow.source_key.like("gathering.%"))
        .order_by(CollectionRow.id)
    )
    return sorted(set(rows))


async def file_muster_as_its_own(session: AsyncSession, collection_id: int) -> None:
    collection = await session.get(CollectionRow, collection_id)
    gathering = await session.scalar(select(GatheringRow).where(GatheringRow.collection_id == collection_id).order_by(GatheringRow.id).limit(1))
    if collection is None or gathering is None:
        return
    collection.kind = GATHERING_COLLECTIONS[gathering.kind]
    collection.name = collection.name.replace("War", spoken(collection.kind).capitalize(), 1)
    await session.execute(
        update(CollectionMemberRow)
        .where(CollectionMemberRow.collection_id == collection_id, CollectionMemberRow.role == CollectionRole.GUEST)
        .values(role=RANKED_GUESTS.get(gathering.kind, CollectionRole.MEMBER))
    )
    await session.execute(
        update(CollectionMemberRow)
        .where(CollectionMemberRow.collection_id == collection_id, CollectionMemberRow.node_id == gathering.host_node_id)
        .values(role=HOST_ROLES.get(gathering.kind, CollectionRole.HOST))
    )
