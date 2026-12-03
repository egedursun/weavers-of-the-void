from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.factions import FactionMembershipRow, FactionProfileRow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.factions.homes import rehome_factions, rehouse_mortals
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement


async def test_a_faction_whose_seat_has_ended_moves_to_where_most_of_its_members_live(session: AsyncSession, world: CoreWorld) -> None:
    ruin = await settlement(session, "Ashford", world, world.regions[0])
    haven = await settlement(session, "Newford", world, world.regions[1])
    faction = await entity(session, "The Ash Guild", EntityType.FACTION, FactionStats(), world_id=world.world.id, location_id=ruin.id)
    profile = FactionProfileRow(faction_entity_id=faction.id, kind=FactionKind.CRAFT_GUILD, home_entity_id=ruin.id, influence_over={}, locked=[])
    session.add(profile)
    member = await mortal(session, "Orl", world, haven.id)
    session.add(FactionMembershipRow(faction_entity_id=faction.id, mortal_entity_id=member.id, locked=[]))
    ruin.status, ruin.end_epoch = EntityStatus.DEAD, 1
    await session.flush()
    assert await rehome_factions(await manual_context(session, "homes")) == 1
    assert profile.home_entity_id == haven.id and faction.location_id == haven.id


async def test_a_mortal_left_in_an_ended_town_makes_a_home_in_a_living_one(session: AsyncSession, world: CoreWorld) -> None:
    ruin = await settlement(session, "Emberwick", world, world.regions[0])
    haven = await settlement(session, "Greenwick", world, world.regions[0])
    stranded = await mortal(session, "Lark", world, ruin.id)
    ruin.status, ruin.end_epoch = EntityStatus.DEAD, 1
    await session.flush()
    assert await rehouse_mortals(await manual_context(session, "homes")) == 1
    assert stranded.location_id == haven.id
