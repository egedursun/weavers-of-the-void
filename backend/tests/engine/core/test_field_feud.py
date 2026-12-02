from types import SimpleNamespace
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.warfare import BattleRow, WarRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.war import BattleOutcome, WarCause, WarStatus
from aerona.domain.models.entity_stats import EventStats
from aerona.engine.military.battle import BattleResult
from aerona.engine.military.w52_war import blood_of_the_field
from aerona.engine.primitives.manual import manual_context
from aerona.engine.services.community_relations import feud_between
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules


def fought(killed: int, start: int = 10000) -> BattleResult:
    return cast(BattleResult, SimpleNamespace(loser=SimpleNamespace(stacks=[SimpleNamespace(killed=killed, start=start)])))


async def test_a_side_that_loses_many_in_one_battle_may_swear_a_blood_feud_and_a_light_loss_does_not(session: AsyncSession, world: CoreWorld) -> None:
    victor = await settlement(session, "Stonegate", world, world.regions[0])
    beaten = await settlement(session, "Reedwick", world, world.regions[1])
    event = await entity(session, "The Reed War", EntityType.EVENT, EventStats(), world_id=world.world.id, location_id=world.regions[0].id)
    war = WarRow(event_entity_id=event.id, world_id=world.world.id, status=WarStatus.ONGOING, cause=WarCause.DECLARED, started_epoch=1, battles=2)
    session.add(war)
    await session.flush()
    light = BattleRow(war_id=war.id, epoch=1, sequence=1, winner_entity_id=victor.id, loser_entity_id=beaten.id, outcome=BattleOutcome.FIELD_VICTORY, gap=1.5)
    heavy = BattleRow(
        war_id=war.id,
        epoch=1,
        sequence=2,
        winner_entity_id=victor.id,
        loser_entity_id=beaten.id,
        outcome=BattleOutcome.FIELD_VICTORY,
        gap=1.5,
        place_entity_id=world.regions[1].id,
    )
    session.add_all([light, heavy])
    await session.flush()
    ctx = await manual_context(session, "battle", rules=tuned_rules(vendetta={"battle_feud_pct": 100, "field_feud_dead": 300}))
    await blood_of_the_field(ctx, light, fought(120), 0)
    assert await feud_between(session, beaten.id, victor.id) is None
    await blood_of_the_field(ctx, heavy, fought(250), 80)
    assert await feud_between(session, beaten.id, victor.id) is not None


async def test_a_small_side_that_loses_a_fifth_of_its_fighters_may_swear_a_feud(session: AsyncSession, world: CoreWorld) -> None:
    victor = await settlement(session, "Highcairn", world, world.regions[0])
    beaten = await settlement(session, "Lowmere", world, world.regions[1])
    event = await entity(session, "The Mere War", EntityType.EVENT, EventStats(), world_id=world.world.id, location_id=world.regions[0].id)
    war = WarRow(event_entity_id=event.id, world_id=world.world.id, status=WarStatus.ONGOING, cause=WarCause.DECLARED, started_epoch=1, battles=1)
    session.add(war)
    await session.flush()
    battle = BattleRow(war_id=war.id, epoch=1, sequence=1, winner_entity_id=victor.id, loser_entity_id=beaten.id, outcome=BattleOutcome.FIELD_VICTORY, gap=1.5)
    session.add(battle)
    await session.flush()
    ctx = await manual_context(session, "battle", rules=tuned_rules(vendetta={"battle_feud_pct": 100, "field_feud_dead": 300, "field_feud_share_pct": 20}))
    await blood_of_the_field(ctx, battle, fought(30, start=120), 0)
    assert await feud_between(session, beaten.id, victor.id) is not None
