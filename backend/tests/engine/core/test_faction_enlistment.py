from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.factions import FactionGoalRow, FactionMembershipRow, FactionProfileRow
from aerona.domain.enums.entity import EntityFlag, EntityType
from aerona.domain.enums.faction import FactionGoalKind, FactionKind
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.factions.agenda import enlist
from aerona.engine.factions.book import FactionBook
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.queries import add_flag
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement, tuned_rules


async def test_an_order_pursuing_its_goal_still_takes_in_the_wizards_of_its_home(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Starward", world, world.regions[0])
    order = await entity(session, "The Starward Circle", EntityType.FACTION, FactionStats(strength=30), world_id=world.world.id, location_id=town.id)
    session.add(FactionProfileRow(faction_entity_id=order.id, kind=FactionKind.MAGE_ORDER, home_entity_id=town.id, treasury=0, locked=[]))
    session.add(FactionGoalRow(faction_entity_id=order.id, kind=next(iter(FactionGoalKind)), target_node_id=town.id, priority=90, progress=0, locked=[]))
    wizard = await mortal(session, "Orrin", world, town.id)
    await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
    await mortal(session, "Pell", world, town.id)
    await session.flush()
    ctx = await manual_context(session, "factions", rules=tuned_rules(factions={"enlist_chance": 100}))
    assert await enlist(ctx, await FactionBook.load(session)) == 1
    members = set(await session.scalars(select(FactionMembershipRow.mortal_entity_id).where(FactionMembershipRow.faction_entity_id == order.id)))
    assert members == {wizard.id}
