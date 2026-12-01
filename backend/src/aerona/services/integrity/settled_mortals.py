from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.bonds import BondRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.engine.mortal.raising import home_within


async def folk_left_in_the_field(session: AsyncSession) -> list[int]:
    rows = await session.execute(
        select(EntityRow, BondRow.target_node_id)
        .join(BondRow, (BondRow.source_node_id == EntityRow.id) & (BondRow.kind == BondKind.DESCENDS_FROM) & (BondRow.state == BondState.ACTIVE))
        .where(EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON, EntityRow.location_id.is_not(None))
        .order_by(EntityRow.id, BondRow.id)
    )
    found: list[int] = []
    for mortal, people_id in rows:
        people = await session.get(EntityRow, people_id)
        if people is None or people.entity_type is not EntityType.PEOPLE or held(mortal.id) or mortal.id in found:
            continue
        if mortal.location_id == people.location_id and await home_within(session, people) != people.location_id:
            found.append(mortal.id)
    return found


async def settle_in_folk_town(session: AsyncSession, mortal_id: int) -> None:
    mortal = await session.get(EntityRow, mortal_id)
    ancestors = await session.scalars(
        select(BondRow.target_node_id)
        .where(BondRow.source_node_id == mortal_id, BondRow.kind == BondKind.DESCENDS_FROM, BondRow.state == BondState.ACTIVE)
        .order_by(BondRow.id)
    )
    for people_id in ancestors:
        people = await session.get(EntityRow, people_id)
        if mortal is not None and people is not None and people.entity_type is EntityType.PEOPLE and mortal.location_id == people.location_id:
            mortal.location_id = await home_within(session, people)
            return
