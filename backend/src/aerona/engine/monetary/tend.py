from sqlalchemy import select

from aerona.db.tables.economy import CurrencyRow
from aerona.db.tables.monetary import MonetaryAuthorityRow
from aerona.db.write_guard import held
from aerona.engine.context import TickContext
from aerona.engine.monetary.authorities import MonetaryTally, authority_of, establish
from aerona.engine.monetary.policy import tend_authority


async def establish_missing(ctx: TickContext, tally: MonetaryTally) -> None:
    for currency in await ctx.session.scalars(select(CurrencyRow).order_by(CurrencyRow.id)):
        if held(currency.issuer_entity_id) or await authority_of(ctx.session, currency.id) is not None:
            continue
        await establish(ctx, currency)
        tally.founded += 1
    await ctx.session.flush()


async def tend_money_policy(ctx: TickContext) -> MonetaryTally:
    tally = MonetaryTally()
    await establish_missing(ctx, tally)
    for authority in list(await ctx.session.scalars(select(MonetaryAuthorityRow).order_by(MonetaryAuthorityRow.id))):
        await tend_authority(ctx, authority, tally)
    return tally
