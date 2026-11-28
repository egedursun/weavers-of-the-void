import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.entity import SOCIETY_TYPES, EntityType
from aerona.domain.enums.faith import TenetKind
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.polity.book import RealmBook
from aerona.engine.primitives.manual import manual_context
from aerona.engine.services import casus_belli
from tests.engine.core.factories import CoreWorld, entity, settlement

GROUPS_PER_TOWN = 3


async def test_holy_war_grievances_are_held_and_suffered_by_peoples_and_towns_never_by_the_groups_inside_them(
    session: AsyncSession, world: CoreWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    towns = [await settlement(session, f"Shrine Town {index}", world, world.regions[index]) for index in range(2)]
    for town in towns:
        for index in range(GROUPS_PER_TOWN):
            await entity(session, f"{town.name} Circle {index}", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=town.location_id)
    await session.flush()

    async def zealous(_session: AsyncSession, _community: int) -> set[TenetKind]:
        return {TenetKind.HOLY_WAR}

    async def own_god(_session: AsyncSession, community: int) -> int:
        return community

    monkeypatch.setattr(casus_belli, "faith_tenets", zealous)
    monkeypatch.setattr(casus_belli, "patron_node", own_god)
    ctx = await manual_context(session, "holy_war_grievances")
    found = await casus_belli.holy_wars_and_hunger(ctx, await RealmBook.load(session))
    named = [await session.get(EntityRow, node) for grievance in found for node in grievance[:2]]
    assert found and all(row is not None and row.entity_type in SOCIETY_TYPES for row in named)
