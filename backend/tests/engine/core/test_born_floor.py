from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.node import NodeBirthRow
from aerona.domain.enums.death_work import RemainsTreatment
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.models.entity_stats import PeopleStats
from aerona.domain.models.moment import Moment
from aerona.engine.primitives.manual import manual_context
from aerona.engine.recording.births import date_born
from aerona.engine.recording.record import record
from aerona.services.integrity.adult_births import date_adult_birth
from aerona.services.integrity.record_links import ahead_of_births, follow_births
from tests.engine.core.factories import CoreWorld, entity, mortal


async def test_a_happening_is_never_earlier_than_the_birth_of_a_folk_that_takes_part_in_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "remains")
    dead = await mortal(session, "Old Brann", world, world.regions[0].id)
    folk = await entity(session, "Folk of the Late Ford", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    late = ctx.epoch * 50 - 2
    found = await session.scalar(select(NodeBirthRow).where(NodeBirthRow.node_id == folk.id))
    if found is None:
        date_born(session, folk.id, Moment(late))
    else:
        found.year, found.season, found.day, found.hour = late, None, None, None
    await session.flush()
    written = await record(
        ctx,
        "death_work.remains_treated",
        roles={IncidentRole.SUBJECT: dead.id, IncidentRole.MEMBER: folk.id},
        facts={"treatment": RemainsTreatment.BURIAL, "cost": 0},
    )
    incident = await session.get(IncidentRow, written.incident_id)
    assert incident is not None and incident.year is not None and incident.year >= late


async def test_one_born_after_a_flood_is_no_victim_of_it_and_the_flood_keeps_its_year(session: AsyncSession, world: CoreWorld) -> None:
    region = world.regions[0]
    elder = await mortal(session, "Old Wenna", world, region.id)
    newborn = await mortal(session, "Young Wenna", world, region.id)
    for node, year in ((elder.id, 10), (newborn.id, 60), (region.id, 1)):
        found = await session.scalar(select(NodeBirthRow).where(NodeBirthRow.node_id == node))
        if found is None:
            date_born(session, node, Moment(year))
        else:
            found.year, found.season, found.day, found.hour = year, None, None, None
    flood = IncidentRow(kind="disasters.flood", epoch=1, year=40, world_id=world.world.id)
    session.add(flood)
    await session.flush()
    session.add_all(
        IncidentParticipantRow(incident_id=flood.id, node_id=node, role=role)
        for node, role in ((region.id, IncidentRole.PLACE), (elder.id, IncidentRole.VICTIM), (newborn.id, IncidentRole.VICTIM))
    )
    await session.flush()
    assert flood.id in await ahead_of_births(session)
    await follow_births(session, flood.id)
    kept = set(await session.scalars(select(IncidentParticipantRow.node_id).where(IncidentParticipantRow.incident_id == flood.id)))
    assert flood.year == 40 and kept == {region.id, elder.id}
    assert flood.id not in await ahead_of_births(session)


async def test_a_grown_one_who_came_forward_at_the_dawn_is_not_dated_before_the_world(session: AsyncSession, world: CoreWorld) -> None:
    session.add(IncidentRow(kind="player.history", epoch=1, year=0, world_id=world.world.id))
    elder = await mortal(session, "Hevra", world, world.regions[0].id, age=60)
    found = await session.scalar(select(NodeBirthRow).where(NodeBirthRow.node_id == elder.id))
    if found is None:
        date_born(session, elder.id, Moment(11))
    else:
        found.year, found.season, found.day, found.hour = 11, None, None, None
    await session.flush()
    await date_adult_birth(session, elder.id)
    birth = await session.scalar(select(NodeBirthRow).where(NodeBirthRow.node_id == elder.id))
    assert birth is not None and birth.year == 0
