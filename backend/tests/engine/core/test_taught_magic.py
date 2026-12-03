from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.culture import HolderLevelRow
from aerona.db.tables.factions import FactionMembershipRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.phases.magic import taught_magic
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement


async def test_a_circle_that_knows_magic_teaches_its_members(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Plainmoor", world, world.regions[0])
    circle = await entity(session, "The Quiet Circle", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=town.id)
    member = await mortal(session, "Ysolde", world, town.id)
    outsider = await mortal(session, "Brann", world, town.id)
    session.add(HolderLevelRow(holder_entity_id=circle.id, branch=KnowledgeBranch.MAGIC, level=5))
    session.add(FactionMembershipRow(faction_entity_id=circle.id, mortal_entity_id=member.id, joined_epoch=1, locked=[]))
    await session.flush()
    ctx = await manual_context(session, "magic")
    knowledge = await KnowledgeMap.load(session)
    assert await taught_magic(ctx, knowledge, member)
    assert not await taught_magic(ctx, knowledge, outsider)
