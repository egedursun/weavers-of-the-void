from aerona.constants.units import PERCENT
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.db.write_guard import held
from aerona.engine.body.customs import people_of
from aerona.engine.context import TickContext
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.stats import stat


async def take_in(ctx: TickContext, origin: EntityRow, host: EntityRow, count: int) -> None:
    profile = await ctx.session.get(SettlementProfileRow, host.id)
    people = await people_of(ctx.session, origin)
    own = await people_of(ctx.session, host)
    if profile is None or people is None or own is None or own.id == people.id or "foreigners" in profile.locked or held(host.id):
        return
    share = round_half_up(count * PERCENT / max(1, stat(host, "population") or 0))
    if share <= 0:
        return
    key = str(people.id)
    profile.foreigners = {**profile.foreigners, key: clamp_int(int(profile.foreigners.get(key, 0)) + share, 0, PERCENT)}
