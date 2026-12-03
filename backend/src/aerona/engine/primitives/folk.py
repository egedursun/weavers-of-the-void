from collections.abc import Iterable

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.read_memo import memoized
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.domain.enums.bond import BondKind, BondRole
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.engine.primitives.queries import active_bonds

HOMELAND_BONDS = (BondKind.RULES, BondKind.LIVES_IN)

KIN_DEPTH = 4


async def own_people(session: AsyncSession, town_id: int) -> int | None:
    for bond in await active_bonds(session, [BondKind.LIVES_IN], targets=[town_id]):
        source = await session.get(EntityRow, bond.source_node_id)
        if bond.role is BondRole.HOMELAND and source is not None and source.entity_type is EntityType.PEOPLE and source.status is EntityStatus.CANON:
            return source.id
    for bond in await active_bonds(session, [BondKind.DESCENDS_FROM], sources=[town_id]):
        ancestor = await session.get(EntityRow, bond.target_node_id)
        if ancestor is not None and ancestor.entity_type is EntityType.PEOPLE and ancestor.status is EntityStatus.CANON:
            return ancestor.id
    return None


async def daughter_towns(session: AsyncSession, people: EntityRow, places: set[int]) -> set[int]:
    found: set[int] = set()
    frontier = sorted(places)
    for _ in range(KIN_DEPTH - 1):
        daughters = sorted({bond.source_node_id for bond in await active_bonds(session, [BondKind.DESCENDS_FROM], targets=frontier)} - places - found)
        frontier = []
        for town_id in daughters:
            town = await session.get(EntityRow, town_id)
            if town is None or town.entity_type is not EntityType.SETTLEMENT or await own_people(session, town_id) not in (None, people.id):
                continue
            found.add(town_id)
            frontier.append(town_id)
        if not frontier:
            break
    return found


async def homes_of(session: AsyncSession, community: EntityRow) -> set[int]:
    places = {community.id}
    if community.entity_type is EntityType.PEOPLE:
        held = await active_bonds(session, HOMELAND_BONDS, sources=[community.id])
        descended = await active_bonds(session, [BondKind.DESCENDS_FROM], targets=[community.id])
        places |= {bond.target_node_id for bond in held if bond.role is BondRole.HOMELAND}
        places |= {bond.source_node_id for bond in descended}
        places |= await daughter_towns(session, community, places - {community.id})
    if community.entity_type is EntityType.POLITY:
        for member_id in await session.scalars(select(PolityMemberRow.member_entity_id).where(PolityMemberRow.polity_entity_id == community.id)):
            member = await session.get(EntityRow, member_id)
            if member is not None and member.id != community.id:
                places |= await homes_of(session, member)
    return places


@memoized(EntityRow, BondRow, PolityMemberRow)
async def homes_of_ids(session: AsyncSession, ids: tuple[int, ...]) -> frozenset[int]:
    places: set[int] = set()
    for place_id in ids:
        found = await session.get(EntityRow, place_id)
        places |= await homes_of(session, found) if found is not None else {place_id}
    return frozenset(places)


async def homes_for(session: AsyncSession, ids: Iterable[int | None]) -> set[int]:
    return set(await homes_of_ids(session, tuple(place_id for place_id in ids if place_id is not None)))


async def present_among(session: AsyncSession, ids: Iterable[int | None]) -> ColumnElement[bool]:
    return EntityRow.location_id.in_(sorted(await homes_for(session, ids)))


async def folk_among(session: AsyncSession, ids: Iterable[int | None]) -> ColumnElement[bool]:
    places = sorted(await homes_for(session, ids))
    return or_(EntityRow.location_id.in_(places), EntityRow.affiliated_entity_id.in_(places))


async def present_in(session: AsyncSession, place: EntityRow) -> ColumnElement[bool]:
    return await present_among(session, [place.id])


async def folk_of(session: AsyncSession, community: EntityRow) -> ColumnElement[bool]:
    return await folk_among(session, [community.id])


async def towns_of_people(session: AsyncSession, people_id: int | None) -> list[int]:
    people = await session.get(EntityRow, people_id) if people_id is not None else None
    if people is None:
        return []
    places = sorted(await homes_of(session, people))
    found = await session.scalars(
        select(EntityRow.id)
        .where(EntityRow.id.in_(places), EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON)
        .order_by(EntityRow.id)
    )
    return list(found)


async def core_folk(session: AsyncSession, node_id: int) -> int | None:
    found = await session.get(EntityRow, node_id)
    if found is None or found.entity_type is not EntityType.POLITY:
        return node_id
    profile = await session.get(PolityProfileRow, node_id)
    return profile.core_entity_id if profile is not None else None
