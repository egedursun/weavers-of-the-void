from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.faith import CultDoctrineRow
from aerona.db.tables.minds import MindArchiveRow, MindSeatRow
from aerona.db.tables.structures import StructureProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.made import MadeMindStance
from aerona.domain.enums.minds import MindOrigin, MindSeat
from aerona.domain.enums.structure import ConstructionState, StructureKind
from aerona.domain.models.entity_stats import CultStats, SettlementStats, StructureStats
from aerona.engine.minds.law import nearest_archive
from aerona.engine.minds.phase import found_archives, seat_hives
from aerona.engine.minds.profiles import profile_of
from tests.engine.core.factories import CoreWorld, add_empty_world, entity, mortal, settlement
from tests.engine.core.test_minds_w44 import at
from tests.engine.society.factories import link


async def test_a_mind_seated_across_the_bodies_of_a_people_has_a_seat_in_every_town_of_that_people(session: AsyncSession, world: CoreWorld) -> None:
    towns = [await settlement(session, name, world, world.regions[0]) for name in ("Hivehold", "Hivemere")]
    for town in towns:
        await link(session, town.id, world.people.id, BondKind.DESCENDS_FROM)
    ctx = await at(session, 2)
    mind = await profile_of(session, ctx.rules, world.people.id, ctx.epoch)
    mind.seat, mind.seat_node_id = MindSeat.BODIES, world.people.id
    await session.flush()
    assert await seat_hives(ctx) == 2
    seats = list(await session.scalars(select(MindSeatRow).where(MindSeatRow.mind_node_id == world.people.id)))
    assert sorted(seat.part_node_id for seat in seats) == sorted(town.id for town in towns) and not any(seat.vital for seat in seats)
    assert await seat_hives(ctx) == 0


async def test_a_finished_library_whose_faith_keeps_made_minds_becomes_their_archive_once_a_made_mind_lives_there(
    session: AsyncSession, world: CoreWorld
) -> None:
    town = await settlement(session, "Keepwell", world, world.regions[0])
    cult = await entity(session, "The Keepers", EntityType.CULT, CultStats(), world_id=world.world.id, location_id=town.id)
    session.add(CultDoctrineRow(cult_entity_id=cult.id, made_afterlife_stance=MadeMindStance.KIN, locked=[]))
    library = await entity(session, "The Long Shelf", EntityType.STRUCTURE, StructureStats(), world_id=world.world.id, location_id=town.id)
    session.add(StructureProfileRow(structure_entity_id=library.id, kind=StructureKind.LIBRARY, construction_state=ConstructionState.COMPLETE, locked=[]))
    await session.flush()
    ctx = await at(session, 2)
    assert await found_archives(ctx) == 0
    made = await mortal(session, "Echo", world, town.id)
    mind = await profile_of(session, ctx.rules, made.id, ctx.epoch)
    mind.origin = MindOrigin.MADE
    await session.flush()
    assert await found_archives(ctx) == 1
    archive = await session.get(MindArchiveRow, library.id)
    assert archive is not None and archive.holder_node_id == town.id
    assert await found_archives(ctx) == 0


async def test_a_dead_made_mind_is_kept_in_the_nearest_archive_of_its_own_world(session: AsyncSession, world: CoreWorld) -> None:
    other, other_regions = await add_empty_world(session)
    far_town = await entity(session, "Farshelf", EntityType.SETTLEMENT, SettlementStats(), world_id=other.id, location_id=other_regions[0].id)
    home = await settlement(session, "Nearshelf", world, world.regions[0])
    archives = []
    for name, town, world_id in (("The Far Shelf", far_town, other.id), ("The Near Shelf", home, world.world.id)):
        hall = await entity(session, name, EntityType.STRUCTURE, StructureStats(), world_id=world_id, location_id=town.id)
        session.add(MindArchiveRow(structure_entity_id=hall.id, holder_node_id=town.id, locked=[]))
        archives.append(hall)
    made = await mortal(session, "Echo Two", world, home.id)
    await session.flush()
    chosen = await nearest_archive(await at(session, 2), made)
    assert chosen is not None and chosen.structure_entity_id == archives[1].id


async def test_a_gestalt_of_linked_minds_is_seated_in_each_of_its_members(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Weldmoor", world, world.regions[0])
    members = [await mortal(session, name, world, town.id) for name in ("Ana", "Bel", "Cor")]
    await link(session, members[0].id, members[1].id, BondKind.LINKED_WITH)
    await link(session, members[1].id, members[2].id, BondKind.LINKED_WITH)
    ctx = await at(session, 2)
    mind = await profile_of(session, ctx.rules, members[0].id, ctx.epoch)
    mind.seat, mind.seat_node_id, mind.origin = MindSeat.BODIES, members[0].id, MindOrigin.MERGED
    await session.flush()
    assert await seat_hives(ctx) == len(members)
    seats = list(await session.scalars(select(MindSeatRow).where(MindSeatRow.mind_node_id == members[0].id)))
    assert sorted(seat.part_node_id for seat in seats) == sorted(member.id for member in members)
