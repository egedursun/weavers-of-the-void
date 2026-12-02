from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.culture import HolderLevelRow
from aerona.db.tables.economy import CurrencyRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.economy import MoneyForm
from aerona.domain.enums.society import KnowledgeBranch
from aerona.engine.phases.trade import currency
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, bond, settlement, tuned_rules


async def test_a_poor_trading_town_without_metal_takes_up_commodity_money_and_a_lone_one_does_not(session: AsyncSession, world: CoreWorld) -> None:
    trader = await settlement(session, "Reedmarket", world, world.regions[0], prosperity=20)
    partner = await settlement(session, "Saltford", world, world.regions[1], prosperity=20)
    lone = await settlement(session, "Farhollow", world, world.regions[2], prosperity=20)
    for town in (trader, partner, lone):
        session.add(HolderLevelRow(holder_entity_id=town.id, branch=KnowledgeBranch.TRADE, level=1, locked=[]))
    await bond(session, trader.id, partner.id, BondKind.TRADES_WITH)
    await session.flush()
    await currency(await manual_context(session, "currency", rules=tuned_rules(trade={"coinage_chance": 100})))
    issued = {row.issuer_entity_id: row.form for row in await session.scalars(select(CurrencyRow))}
    assert trader.id in issued and issued.get(partner.id) is MoneyForm.COMMODITY and lone.id not in issued
