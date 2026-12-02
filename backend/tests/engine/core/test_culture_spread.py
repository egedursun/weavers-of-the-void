from sqlalchemy.ext.asyncio import AsyncSession

from aerona.core.random import RandomKey, SeededRandom
from aerona.domain.enums.mind import ValueAxis
from aerona.engine.demography.peoples import LEAN, customs_of
from aerona.engine.mind.values import seed_people
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld

SEEDS = 60


async def test_peoples_seeded_apart_lean_on_axes_their_gods_do_not_touch_and_keep_different_customs(session: AsyncSession, world: CoreWorld) -> None:
    rules = Rules()
    seeded = [await seed_people(session, rules, world.people, SeededRandom(RandomKey(7, 1, f"spread.{number}"))) for number in range(SEEDS)]
    hierarchy = [values[ValueAxis.HIERARCHY] for values in seeded]
    assert any(value >= LEAN for value in hierarchy) and any(value <= -LEAN for value in hierarchy)
    assert len({customs_of(values)[0] for values in seeded}) >= 4
