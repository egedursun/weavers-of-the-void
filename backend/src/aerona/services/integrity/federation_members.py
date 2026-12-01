from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.faction_kinds import of_kinds
from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.engine.primitives.queries import active_bonds, partners_of


async def federations_without_members(session: AsyncSession) -> list[int]:
    federations = await session.scalars(
        select(EntityRow)
        .where(EntityRow.entity_type == EntityType.FACTION, EntityRow.status == EntityStatus.CANON, of_kinds([FactionKind.INTERWORLD_FEDERATION]))
        .order_by(EntityRow.id)
    )
    found: list[int] = []
    for federation in federations:
        if held(federation.id) or federation.affiliated_entity_id is None:
            continue
        if not await active_bonds(session, [BondKind.MEMBER_OF], targets=[federation.id]):
            found.append(federation.id)
    return found


async def seat_federation_members(session: AsyncSession, federation_id: int) -> None:
    federation = await session.get(EntityRow, federation_id)
    home = await session.get(EntityRow, federation.affiliated_entity_id) if federation is not None and federation.affiliated_entity_id is not None else None
    if federation is None or home is None or home.status is not EntityStatus.CANON:
        return
    partners = sorted((await partners_of(session, [BondKind.TRADES_WITH], [home.id]))[home.id])
    foreign = await session.scalars(
        select(EntityRow.id)
        .where(EntityRow.id.in_(partners), EntityRow.world_id != home.world_id, EntityRow.status == EntityStatus.CANON)
        .order_by(EntityRow.id)
    )
    epoch = (await CosmosRepository(session).require_cosmos()).epoch
    bonds = BondRepository(session)
    for member in [home.id, *foreign]:
        await bonds.connect(BondDraft(member, federation.id, BondKind.MEMBER_OF, epoch, "federation oath"))
