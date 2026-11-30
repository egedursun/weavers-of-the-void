from sqlalchemy import select

from aerona.db.tables.culture import HolderTechniqueRow
from aerona.db.tables.made import DataStoreContentRow, DataStoreRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.domain.enums.culture import Technique
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.made import DataContent, IntrusionTarget
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.models.entity_stats import PolityStats
from aerona.engine.context import TickContext
from aerona.engine.made.intrusion import target_of_foe
from aerona.engine.made.rolls import keep_rolls
from tests.engine.core.factories import CoreWorld, entity, settlement


async def crown(ctx: TickContext, world: CoreWorld, name: str, treasury: int) -> int:
    polity = await entity(ctx.session, name, EntityType.POLITY, PolityStats(), world_id=world.world.id)
    ctx.session.add(
        PolityProfileRow(
            polity_entity_id=polity.id,
            government=GovernmentKind.CHIEFDOM,
            decision_rule=DecisionRule.AUTOCRATIC,
            treasury=treasury,
            emblem={},
            legitimacy_parts={},
            locked=[],
        )
    )
    await ctx.session.flush()
    return polity.id


async def test_a_realm_that_takes_a_census_keeps_rolls_of_its_people_and_treasury(ctx: TickContext, world: CoreWorld) -> None:
    counted = await crown(ctx, world, "Counted Crown", 400)
    unlettered = await crown(ctx, world, "Unlettered Crown", 400)
    ctx.session.add(HolderTechniqueRow(holder_entity_id=counted, technique=Technique.CENSUS, since_epoch=0))
    await ctx.session.flush()
    assert await keep_rolls(ctx) == 1
    assert await keep_rolls(ctx) == 0
    stores = list(await ctx.session.scalars(select(DataStoreRow)))
    assert [store.owner_node_id for store in stores] == [counted]
    assert unlettered not in {store.holder_node_id for store in stores}
    contents = {
        row.content: row.reference for row in await ctx.session.scalars(select(DataStoreContentRow).where(DataStoreContentRow.store_id == stores[0].id))
    }
    assert contents.keys() == {DataContent.IDENTITY, DataContent.LEDGER} and contents[DataContent.LEDGER] == 400


async def test_a_foe_of_a_town_reaches_for_the_rolls_its_realm_keeps(ctx: TickContext, world: CoreWorld) -> None:
    realm = await crown(ctx, world, "Rolled Crown", 100)
    town = await settlement(ctx.session, "Rolltown", world, world.regions[0])
    ctx.session.add(PolityMemberRow(polity_entity_id=realm, member_entity_id=town.id))
    ctx.session.add(HolderTechniqueRow(holder_entity_id=realm, technique=Technique.CENSUS, since_epoch=0))
    await ctx.session.flush()
    await keep_rolls(ctx)
    store = await ctx.session.scalar(select(DataStoreRow.id).where(DataStoreRow.owner_node_id == realm))
    assert await target_of_foe(ctx, town.id) == (IntrusionTarget.DATA_STORE, store)
