import random

from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.models.entity_stats import PeopleStats
from aerona.engine.body.customs import people_id_of
from aerona.engine.industry.energy import drawers_at
from aerona.engine.primitives.folk import KIN_DEPTH, towns_of_people
from tests.engine.core.factories import CoreWorld, bond, entity, settlement


async def test_a_people_reaches_the_towns_its_towns_founded_but_not_those_of_another_folk(session: AsyncSession, world: CoreWorld) -> None:
    first = await entity(session, "Folk of the Ford", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    second = await entity(session, "Folk of the Fen", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    ford = await settlement(session, "Fordham", world, world.regions[0])
    daughter = await settlement(session, "Newford", world, world.regions[0])
    granddaughter = await settlement(session, "Lowford", world, world.regions[0])
    fenward = await settlement(session, "Fenward", world, world.regions[0])
    await bond(session, ford.id, first.id, BondKind.DESCENDS_FROM)
    await bond(session, daughter.id, ford.id, BondKind.DESCENDS_FROM)
    await bond(session, granddaughter.id, daughter.id, BondKind.DESCENDS_FROM)
    await bond(session, fenward.id, daughter.id, BondKind.DESCENDS_FROM)
    await bond(session, fenward.id, second.id, BondKind.DESCENDS_FROM)
    await session.flush()
    assert await towns_of_people(session, first.id) == sorted([ford.id, daughter.id, granddaughter.id])
    assert await towns_of_people(session, second.id) == [fenward.id]


async def test_every_town_is_reached_by_the_people_it_belongs_to(session: AsyncSession, world: CoreWorld) -> None:
    roll = random.Random(17)
    peoples = [await entity(session, f"Folk {index}", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id) for index in range(3)]
    towns: list[EntityRow] = []
    for index in range(18):
        town = await settlement(session, f"Town {index}", world, world.regions[0])
        if not towns or roll.random() < 0.25:
            await bond(session, town.id, roll.choice(peoples).id, BondKind.DESCENDS_FROM)
        else:
            await bond(session, town.id, roll.choice(towns).id, BondKind.DESCENDS_FROM)
        towns.append(town)
    await session.flush()
    assert KIN_DEPTH > 1
    for town in towns:
        owner = await people_id_of(session, town)
        if owner is not None:
            assert town.id in await towns_of_people(session, owner), town.name
        for people in peoples:
            if people.id != owner:
                assert town.id not in await towns_of_people(session, people.id), town.name


async def test_a_people_draws_power_in_the_towns_its_towns_founded(session: AsyncSession, world: CoreWorld) -> None:
    folk = await entity(session, "Folk of the Weir", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    weir = await settlement(session, "Weirham", world, world.regions[0])
    daughter = await settlement(session, "Newweir", world, world.regions[0])
    await bond(session, weir.id, folk.id, BondKind.DESCENDS_FROM)
    await bond(session, daughter.id, weir.id, BondKind.DESCENDS_FROM)
    await session.flush()
    assert folk.id in await drawers_at(session, daughter.id)
