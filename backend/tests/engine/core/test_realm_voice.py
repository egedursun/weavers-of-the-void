from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.bonds import BondRow
from aerona.db.tables.polity import PolityProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.models.entity_stats import LegendStats, PolityStats
from aerona.engine.lore.rumours import tell_the_tale
from aerona.engine.phases.society_support.knowledge import teach
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, knowledge, settlement


async def realm_over(session: AsyncSession, world: CoreWorld, core: int) -> int:
    realm = await entity(session, "Crown of the Vale", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(
        PolityProfileRow(
            polity_entity_id=realm.id, government=GovernmentKind.MONARCHY, decision_rule=DecisionRule.AUTOCRATIC, core_entity_id=core, locked=[], emblem={}
        )
    )
    await session.flush()
    return realm.id


async def bond_between(session: AsyncSession, source: int, target: int, kind: BondKind) -> bool:
    found = await session.scalar(select(BondRow.id).where(BondRow.source_node_id == source, BondRow.target_node_id == target, BondRow.kind == kind))
    return found is not None


async def test_a_realm_that_steals_or_learns_knowledge_keeps_it_in_its_core_folk(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "knowledge")
    town = await settlement(session, "Valeholm", world, world.regions[0])
    realm = await realm_over(session, world, town.id)
    lore = await knowledge(session, world, "Vale Lore", KnowledgeBranch.WRITING)
    assert await teach(ctx, realm, lore, "stolen")
    assert await bond_between(session, town.id, lore.id, BondKind.KNOWS)
    assert not await bond_between(session, realm, lore.id, BondKind.KNOWS)


async def test_a_realm_that_tells_a_tale_tells_it_through_its_core_folk(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "rumours")
    town = await settlement(session, "Talewick", world, world.regions[0])
    realm = await realm_over(session, world, town.id)
    tale = await entity(session, "The Tale of the Vale", EntityType.LEGEND, LegendStats(), world_id=world.world.id)
    await tell_the_tale(ctx, realm, tale.id)
    assert await bond_between(session, town.id, tale.id, BondKind.CELEBRATES)
    assert not await bond_between(session, realm, tale.id, BondKind.CELEBRATES)
