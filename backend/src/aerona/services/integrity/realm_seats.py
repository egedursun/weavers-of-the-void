from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.entities import EntityRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.engine.primitives.stats import stat_or


async def capitals_gone(session: AsyncSession) -> list[int]:
    living = select(EntityRow.id).where(EntityRow.status == EntityStatus.CANON)
    rows = await session.scalars(
        select(PolityProfileRow.polity_entity_id)
        .where(
            PolityProfileRow.capital_entity_id.is_not(None), PolityProfileRow.capital_entity_id.not_in(living), PolityProfileRow.polity_entity_id.in_(living)
        )
        .order_by(PolityProfileRow.polity_entity_id)
    )
    return [polity for polity in rows if not held(polity)]


async def seat_a_living_capital(session: AsyncSession, polity_id: int) -> None:
    profile = await session.get(PolityProfileRow, polity_id)
    if profile is None or "capital_entity_id" in (profile.locked or []):
        return
    core = await session.get(EntityRow, profile.core_entity_id) if profile.core_entity_id is not None else None
    if core is not None and core.status is EntityStatus.CANON and core.entity_type is EntityType.SETTLEMENT:
        profile.capital_entity_id = core.id
        return
    members = await session.scalars(
        select(EntityRow)
        .join(PolityMemberRow, PolityMemberRow.member_entity_id == EntityRow.id)
        .where(PolityMemberRow.polity_entity_id == polity_id, EntityRow.status == EntityStatus.CANON, EntityRow.entity_type == EntityType.SETTLEMENT)
        .order_by(EntityRow.id)
    )
    towns = list(members)
    profile.capital_entity_id = max(towns, key=lambda town: (stat_or(town, "population", 0), -town.id)).id if towns else None
