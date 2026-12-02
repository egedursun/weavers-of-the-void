from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.settlement import SettlementHistoryRow, SettlementInfrastructureRow, SettlementProfileRow
from aerona.domain.enums.settlement import SizeTier
from aerona.engine.primitives.manual import manual_context
from aerona.engine.settlement.book import Town
from aerona.engine.settlement.life import remember
from tests.engine.core.factories import CoreWorld, settlement

LATER_UNREST = 40


async def test_a_town_remembered_twice_in_one_epoch_keeps_one_line_of_history_with_the_later_state(session: AsyncSession, world: CoreWorld) -> None:
    entity = await settlement(session, "Twicewell", world, world.regions[0])
    profile = SettlementProfileRow(settlement_entity_id=entity.id, size_tier=SizeTier.TOWN, unrest=10, locked=[], foreigners={})
    session.add(profile)
    await session.flush()
    town = Town(entity, profile, SettlementInfrastructureRow(settlement_entity_id=entity.id, locked=[]), [])
    ctx = await manual_context(session, "history")
    await remember(ctx, town)
    await session.flush()
    profile.unrest = LATER_UNREST
    await remember(ctx, town)
    await session.flush()
    lines = await session.scalar(select(func.count()).select_from(SettlementHistoryRow).where(SettlementHistoryRow.settlement_entity_id == entity.id))
    kept = await session.get(SettlementHistoryRow, (entity.id, ctx.epoch))
    assert lines == 1 and kept is not None and kept.unrest == LATER_UNREST
