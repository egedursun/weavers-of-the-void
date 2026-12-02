from sqlalchemy import select

from aerona.db.tables.bonds import BondRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.faith.book import Church, FaithBook, FaithLine
from aerona.engine.primitives.faith import seats_of
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.queries import connect


async def unaffiliated_at(ctx: TickContext, seats: list[int]) -> list[EntityRow]:
    in_cults = (
        select(BondRow.source_node_id)
        .join(EntityRow, EntityRow.id == BondRow.target_node_id)
        .where(BondRow.kind == BondKind.MEMBER_OF, BondRow.state == BondState.ACTIVE, EntityRow.entity_type == EntityType.CULT)
    )
    statement = select(EntityRow).where(
        EntityRow.entity_type == EntityType.MORTAL,
        EntityRow.status == EntityStatus.CANON,
        await present_among(ctx.session, seats),
        EntityRow.id.not_in(in_cults),
    )
    return list(await ctx.session.scalars(statement.order_by(EntityRow.id)))


async def gods_worshipped(ctx: TickContext, mortal_ids: list[int]) -> dict[int, int]:
    statement = select(BondRow.source_node_id, BondRow.target_node_id).where(
        BondRow.source_node_id.in_(mortal_ids), BondRow.kind == BondKind.WORSHIPS, BondRow.state == BondState.ACTIVE
    )
    worshipped: dict[int, int] = {}
    for mortal_id, god_id in await ctx.session.execute(statement.order_by(BondRow.id)):
        worshipped.setdefault(mortal_id, god_id)
    return worshipped


def follows(book: FaithBook, mortal: EntityRow, worshipped: dict[int, int], god_id: int) -> bool:
    own = worshipped.get(mortal.id)
    if own is not None:
        return own == god_id
    return mortal.location_id is not None and book.faith.patron(mortal.location_id) == god_id


async def recruit(ctx: TickContext, church: Church, book: FaithBook) -> list[FaithLine]:
    chance = ctx.rules.faith.cult_join_chance
    if church.god is None or chance <= 0:
        return []
    seats = await seats_of(ctx.session, church.cult)
    if not seats:
        return []
    candidates = [mortal for mortal in await unaffiliated_at(ctx, seats) if not held(mortal.id)]
    worshipped = await gods_worshipped(ctx, [mortal.id for mortal in candidates])
    rng = ctx.rng(f"cult_join.{church.cult.id}.{ctx.epoch}")
    lines: list[FaithLine] = []
    for mortal in candidates:
        if not follows(book, mortal, worshipped, church.god.id) or not rng.chance(chance):
            continue
        if await connect(ctx.session, mortal.id, church.cult.id, BondKind.MEMBER_OF, ctx.epoch, description="joined the faithful of their home") is not None:
            lines.append(FaithLine("faith.joined_cult", {IncidentRole.SUBJECT: mortal.id, IncidentRole.AUTHORITY: church.cult.id}, {"chance": chance}))
    return lines
