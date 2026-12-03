from sqlalchemy.ext.asyncio import AsyncSession

from aerona.constants.units import PERCENT
from aerona.db.tables.node import NodeBirthRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.models.calendar import epoch_start_year
from aerona.domain.models.entity_stats import MortalStats
from aerona.engine.primitives.distance import RegionAtlas
from aerona.rules.registry import Rules
from aerona.services.books.model import LIFESPAN_WITH_CARE, YEARS_SINCE_BIRTH, BookBuilder
from tests.services.app.factories import Cosmos, make_entity

NATURAL_SPAN = 70
NATURAL_SPAN_LABEL = "Natural lifespan"


def stats_for(age: int) -> MortalStats:
    return MortalStats(hp=60, strength=40, agility=40, intellect=40, charisma=40, age=age, lifespan=NATURAL_SPAN)


async def test_a_mortal_past_its_natural_lifespan_shows_the_span_care_gave_it(session: AsyncSession, world: Cosmos) -> None:
    elder = await make_entity(session, "Old Seer", EntityType.MORTAL, world_id=world.world.id, location_id=world.region.id, stats=stats_for(80))
    youth = await make_entity(session, "Young Seer", EntityType.MORTAL, world_id=world.world.id, location_id=world.region.id, stats=stats_for(30))
    builder = BookBuilder(session, Rules())
    await builder.load_common()
    builder.healers = (await RegionAtlas.load(session), {world.region.id: PERCENT}, {})
    told = {item.label: item.value for item in (await builder.entity_article(elder)).stats}
    assert int(told[LIFESPAN_WITH_CARE]) > int(told[NATURAL_SPAN_LABEL]) == NATURAL_SPAN
    assert LIFESPAN_WITH_CARE not in {item.label for item in (await builder.entity_article(youth)).stats}


async def test_a_mortal_whose_body_aged_apart_shows_the_years_since_birth(session: AsyncSession, world: Cosmos) -> None:
    slow = await make_entity(session, "Slow Seer", EntityType.MORTAL, world_id=world.world.id, location_id=world.region.id, stats=stats_for(30))
    plain = await make_entity(session, "Plain Seer", EntityType.MORTAL, world_id=world.world.id, location_id=world.region.id, stats=stats_for(30))
    builder = BookBuilder(session, Rules())
    await builder.load_common()
    now = epoch_start_year(await builder.current_epoch(), Rules().time.years_per_epoch)
    session.add_all([NodeBirthRow(node_id=slow.id, year=now - 90, locked=[]), NodeBirthRow(node_id=plain.id, year=now - 30, locked=[])])
    await session.flush()
    told = {item.label: item.value for item in (await builder.entity_article(slow)).stats}
    assert told[YEARS_SINCE_BIRTH] == "90"
    assert YEARS_SINCE_BIRTH not in {item.label for item in (await builder.entity_article(plain)).stats}
