from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.couplings import CaptiveRestraintRow
from aerona.db.tables.warfare import CaptiveRow
from aerona.domain.enums.culture import MagicSchool
from aerona.domain.enums.entity import EntityFlag
from aerona.engine.couplings.restraints import restrain_casters
from aerona.engine.lore.rites import devise
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.queries import add_flag
from tests.engine.core.factories import CoreWorld, mortal, settlement


async def test_a_captured_wizard_who_devised_no_rite_is_held_against_the_rites_of_its_school(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "restrain")
    await devise(ctx, MagicSchool.LIFE, await mortal(session, "Old Delver", world, world.regions[1].id))
    keep = await settlement(session, "Stonekeep", world, world.regions[0])
    wizard = await mortal(session, "Quen", world, keep.id)
    await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
    held_row = CaptiveRow(captive_entity_id=wizard.id, captor_entity_id=keep.id, taken_epoch=ctx.epoch)
    session.add(held_row)
    await session.flush()
    await restrain_casters(ctx)
    assert list(await session.scalars(select(CaptiveRestraintRow.restraint).where(CaptiveRestraintRow.captive_id == held_row.id)))
