from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.powers import PowerRow
from aerona.domain.enums.powers import PowerOrigin
from aerona.engine.powers.phase import exposed
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.stats import set_stats
from tests.engine.core.factories import CoreWorld, mortal, settlement, tuned_rules


async def test_those_who_live_in_a_land_of_great_magic_may_gain_a_power_by_exposure(session: AsyncSession, world: CoreWorld) -> None:
    rich, plain = world.regions[0], world.regions[1]
    set_stats(rich, magic=90)
    set_stats(plain, magic=10)
    here = await mortal(session, "Ysel", world, (await settlement(session, "Highmere", world, rich)).id)
    there = await mortal(session, "Orrin", world, (await settlement(session, "Lowfield", world, plain)).id)
    await session.flush()
    ctx = await manual_context(session, "powers", rules=tuned_rules(powers={"exposure_chance": 100, "exposure_magic": 75}))
    assert await exposed(ctx) == 1
    holders = {row.holder_node_id: row.origin for row in await session.scalars(select(PowerRow))}
    assert holders == {here.id: PowerOrigin.EXPOSURE} and there.id not in holders
