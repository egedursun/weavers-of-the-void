from sqlalchemy import select

from aerona.db.tables.culture import CustomKindRow, IdeologyAdherentRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.culture import CustomCatalog
from aerona.domain.enums.entity import COMMUNITY_TYPES
from aerona.engine.context import TickContext
from aerona.engine.lore.learning_control import set_custom_technique, set_custom_tenet
from aerona.engine.primitives.queries import living_entity


async def hold_devised(ctx: TickContext, deviser: EntityRow, row: CustomKindRow) -> None:
    if row.catalog is CustomCatalog.TECHNIQUE:
        home = await living_entity(ctx.session, deviser.location_id)
        if home is not None and home.entity_type in COMMUNITY_TYPES and not held(home.id):
            await set_custom_technique(ctx, home.id, row.id, held=True, secret=False)
    elif row.catalog is CustomCatalog.TENET:
        creed = await ctx.session.scalar(
            select(IdeologyAdherentRow.ideology_entity_id)
            .where(IdeologyAdherentRow.adherent_entity_id == deviser.id)
            .order_by(IdeologyAdherentRow.strength.desc(), IdeologyAdherentRow.ideology_entity_id)
            .limit(1)
        )
        if creed is not None and not held(creed):
            await set_custom_tenet(ctx, creed, row.id, held=True)
