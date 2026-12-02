from sqlalchemy.ext.asyncio import AsyncSession

from aerona.domain.enums.bond import BondKind
from aerona.engine.lore.ideology import creed_home
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, bond, mortal, settlement


async def test_a_creed_takes_root_in_its_founders_town_or_people_never_in_bare_land(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "lore")
    town = await settlement(session, "Velmor", world, world.regions[0])
    townsman = await mortal(session, "Arro", world, town.id)
    wanderer = await mortal(session, "Isk", world, world.regions[1].id)
    await bond(session, world.people.id, world.regions[1].id, BondKind.INSIDE)
    await session.flush()
    assert await creed_home(ctx, townsman) == town.id
    assert await creed_home(ctx, wanderer) == world.people.id
