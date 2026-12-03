from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.tables.factions import FactionGoalRow, FactionMembershipRow, FactionProfileRow
from aerona.domain.enums.bond import BondKind, BondRole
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


async def test_a_mortal_already_in_as_many_factions_as_one_keeps_is_not_taken_in_again(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Busyford", world, world.regions[0])
    joiner = await mortal(session, "Hale", world, town.id)
    rules = tuned_rules(factions={"enlist_chance": 100, "memberships_cap": 2})
    for index in range(3):
        faction = await entity(session, f"Busy Circle {index}", EntityType.FACTION, FactionStats(strength=10), world_id=world.world.id, location_id=town.id)
        session.add(FactionProfileRow(faction_entity_id=faction.id, kind=FactionKind.SOCIAL_CIRCLE, home_entity_id=town.id, treasury=0, locked=[]))
    await session.flush()
    await enlist(await manual_context(session, "factions", rules=rules), await FactionBook.load(session))
    held = list(await session.scalars(select(FactionMembershipRow.faction_entity_id).where(FactionMembershipRow.mortal_entity_id == joiner.id)))
    assert len(held) == 2


async def test_a_mage_order_takes_in_a_wizard_of_its_people_who_lives_in_another_town(session: AsyncSession, world: CoreWorld) -> None:
    seat = await settlement(session, "Spirehold", world, world.regions[0])
    far = await settlement(session, "Farholt", world, world.regions[1])
    for town in (seat, far):
        await BondRepository(session).connect(BondDraft(world.people.id, town.id, BondKind.LIVES_IN, 0, role=BondRole.HOMELAND))
    order = await entity(session, "The Spire Circle", EntityType.FACTION, FactionStats(strength=30), world_id=world.world.id, location_id=seat.id)
    session.add(FactionProfileRow(faction_entity_id=order.id, kind=FactionKind.MAGE_ORDER, home_entity_id=seat.id, treasury=0, locked=[]))
    wizard = await mortal(session, "Ysa", world, far.id)
    await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
    await session.flush()
    ctx = await manual_context(session, "factions", rules=tuned_rules(factions={"enlist_chance": 100}))
    await enlist(ctx, await FactionBook.load(session))
    members = set(await session.scalars(select(FactionMembershipRow.mortal_entity_id).where(FactionMembershipRow.faction_entity_id == order.id)))
    assert members == {wizard.id}


async def test_a_wizard_who_keeps_as_many_factions_as_one_keeps_still_joins_a_mage_order(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Fullhall", world, world.regions[0])
    wizard = await mortal(session, "Mira", world, town.id)
    await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
    circle = await entity(session, "The Full Circle", EntityType.FACTION, FactionStats(strength=10), world_id=world.world.id, location_id=town.id)
    session.add(FactionProfileRow(faction_entity_id=circle.id, kind=FactionKind.SOCIAL_CIRCLE, home_entity_id=town.id, treasury=0, locked=[]))
    session.add(FactionMembershipRow(faction_entity_id=circle.id, mortal_entity_id=wizard.id, locked=[]))
    order = await entity(session, "The Full Order", EntityType.FACTION, FactionStats(strength=10), world_id=world.world.id, location_id=town.id)
    session.add(FactionProfileRow(faction_entity_id=order.id, kind=FactionKind.MAGE_ORDER, home_entity_id=town.id, treasury=0, locked=[]))
    await session.flush()
    rules = tuned_rules(factions={"enlist_chance": 100, "memberships_cap": 1})
    await enlist(await manual_context(session, "factions", rules=rules), await FactionBook.load(session))
    assert await session.get(FactionMembershipRow, (order.id, wizard.id)) is not None
