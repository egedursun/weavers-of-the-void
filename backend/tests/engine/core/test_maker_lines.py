from sqlalchemy import select

from aerona.db.tables.made import FabricationRow, PatternRightRow, ReplicatorLineRow, ReplicatorPresenceRow
from aerona.db.tables.society import CommunitySocietyRow
from aerona.db.tables.technology import TechnologyProfileRow
from aerona.domain.enums.eras import TechFamily
from aerona.domain.enums.made import ReplicatorOutput
from aerona.domain.enums.society import SocialClass
from aerona.engine.context import TickContext
from aerona.engine.made.abundance import fabricate, fabricating_towns
from aerona.engine.made.makers import maker_lines
from aerona.engine.primitives.distance import RegionAtlas
from tests.engine.core.factories import CoreWorld, settlement


async def test_a_town_that_masters_computing_and_materials_sets_going_making_machines_and_holds_their_pattern(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Gearmoot", world, world.regions[0])
    plain = await settlement(ctx.session, "Handmoot", world, world.regions[1])
    level = ctx.rules.abundance.maker_level
    for family in (TechFamily.COMPUTATION, TechFamily.MATERIALS):
        ctx.session.add(TechnologyProfileRow(holder_node_id=town.id, family=family, level=level, locked=[]))
    ctx.session.add(TechnologyProfileRow(holder_node_id=plain.id, family=TechFamily.COMPUTATION, level=level, locked=[]))
    await ctx.session.flush()
    assert await maker_lines(ctx) == 1
    assert await maker_lines(ctx) == 0
    line = await ctx.session.scalar(select(ReplicatorLineRow))
    assert line is not None and line.output is ReplicatorOutput.GOODS and line.maker_node_id == town.id
    presence = await ctx.session.scalar(select(ReplicatorPresenceRow).where(ReplicatorPresenceRow.line_id == line.id))
    assert presence is not None and presence.place_node_id == world.regions[0].id and presence.growth == 100
    assert await ctx.session.scalar(select(PatternRightRow).where(PatternRightRow.holder_node_id == line.owner_node_id)) is not None
    await fabricate(ctx, await RegionAtlas.load(ctx.session), town)
    fabrication = await ctx.session.get(FabricationRow, town.id)
    assert fabrication is not None and fabrication.share_pct > 0


async def test_only_towns_fabricate_and_a_people_is_never_counted_as_one(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Loommoot", world, world.regions[0])
    for holder in (town.id, world.people.id):
        ctx.session.add(
            CommunitySocietyRow(
                entity_id=holder,
                **{f"share_{item.value}": 10.0 for item in SocialClass},
                **{f"satisfaction_{item.value}": 50 for item in SocialClass},
                stock_food=100,
                stock_ore=100,
                stock_goods=100,
                price_food=100,
                price_ore=100,
                price_goods=100,
            )
        )
    await ctx.session.flush()
    assert [row.id for row in await fabricating_towns(ctx)] == [town.id]
