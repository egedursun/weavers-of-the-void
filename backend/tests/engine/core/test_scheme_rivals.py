from aerona.domain.enums.bond import BondKind
from aerona.engine.context import TickContext
from aerona.engine.intrigue.schemes import rival_of
from tests.engine.core.factories import CoreWorld, bond, mortal, settlement


async def test_a_mortal_sees_its_sworn_enemy_as_a_rival_to_scheme_against(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Feudmarch", world, world.regions[0])
    schemer = await mortal(ctx.session, "Corvin", world, town.id)
    foe = await mortal(ctx.session, "Maelis", world, town.id)
    stranger = await mortal(ctx.session, "Odo", world, town.id)
    assert await rival_of(ctx, schemer.id) is None
    await bond(ctx.session, foe.id, schemer.id, BondKind.ENEMY)
    found = await rival_of(ctx, schemer.id)
    assert found is not None and found.id == foe.id and found.id != stranger.id
