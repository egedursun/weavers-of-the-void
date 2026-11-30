from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.intrigue import SchemeRow
from aerona.domain.enums.bond import BondKind
from aerona.engine.context import TickContext
from aerona.engine.intrigue.schemes import SchemeTally, plotters, rival_of
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, bond, mortal, settlement, tuned_rules


async def test_a_mortal_sees_its_sworn_enemy_as_a_rival_to_scheme_against(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Feudmarch", world, world.regions[0])
    schemer = await mortal(ctx.session, "Corvin", world, town.id)
    foe = await mortal(ctx.session, "Maelis", world, town.id)
    stranger = await mortal(ctx.session, "Odo", world, town.id)
    assert await rival_of(ctx, schemer.id) is None
    await bond(ctx.session, foe.id, schemer.id, BondKind.ENEMY)
    found = await rival_of(ctx, schemer.id)
    assert found is not None and found.id == foe.id and found.id != stranger.id


async def test_a_mortal_with_a_sworn_enemy_schemes_without_a_scheming_temper(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "plots", tuned_rules(intrigue={"scheme_ambition_pct": 100}))
    town = await settlement(session, "Grudgeford", world, world.regions[0])
    schemer = await mortal(session, "Ysolde", world, town.id, age=40)
    foe = await mortal(session, "Brannoc", world, town.id, age=40)
    await bond(session, schemer.id, foe.id, BondKind.ENEMY)
    tally = SchemeTally()
    await plotters(ctx, tally)
    assert tally.begun >= 1
    assert await session.scalar(select(SchemeRow).where(SchemeRow.owner_node_id.in_([schemer.id, foe.id]))) is not None
