from aerona.domain.enums.economy import CommodityKind, GoodsFlow
from aerona.engine.context import TickContext
from aerona.engine.economy.stocks import goods_of, holding


async def building_stock(ctx: TickContext, community_id: int, needs: tuple[tuple[CommodityKind, int], ...]) -> bool:
    short = [(commodity, amount) for commodity, amount in needs if await holding(ctx.session, community_id, commodity) < amount]
    if short and not ctx.rng(f"haul.{community_id}.{ctx.epoch}").chance(ctx.rules.construction.unpaid_work_pct):
        return False
    ledger = goods_of(ctx.session, ctx.epoch)
    for commodity, amount in needs:
        if (commodity, amount) not in short:
            await ledger.take(community_id, commodity, amount, GoodsFlow.CONSTRUCTION)
    return True
