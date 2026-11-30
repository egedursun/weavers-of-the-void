from sqlalchemy import select

from aerona.catalog.life.made import ROLLED_CONTENTS
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.made import DataStoreContentRow, DataStoreRow
from aerona.db.tables.polity import PolityProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.culture import Technique
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.made import DataContent
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.lore.research import has_technique
from aerona.engine.primitives.numbers import clamp_percent
from aerona.engine.primitives.stats import stat_or
from aerona.engine.recording.record import record


async def rolls_of(ctx: TickContext, polity_id: int) -> DataStoreRow | None:
    return await ctx.session.scalar(
        select(DataStoreRow).where(DataStoreRow.owner_node_id == polity_id, DataStoreRow.holder_node_id == polity_id).order_by(DataStoreRow.id).limit(1)
    )


async def enter(ctx: TickContext, store: DataStoreRow, content: DataContent, subject_id: int, reference: int) -> None:
    row = await ctx.session.scalar(select(DataStoreContentRow).where(DataStoreContentRow.store_id == store.id, DataStoreContentRow.content == content).limit(1))
    if row is None:
        ctx.session.add(DataStoreContentRow(store_id=store.id, content=content, subject_node_id=subject_id, reference=reference, epoch=ctx.epoch, locked=[]))
        return
    if "reference" not in row.locked:
        row.reference, row.epoch = reference, ctx.epoch


async def keep_rolls(ctx: TickContext) -> int:
    opened = 0
    for profile in list(await ctx.session.scalars(select(PolityProfileRow).order_by(PolityProfileRow.polity_entity_id))):
        polity = await ctx.session.get(EntityRow, profile.polity_entity_id)
        if polity is None or polity.status is not EntityStatus.CANON or held(polity.id) or not await has_technique(ctx.session, polity.id, Technique.CENSUS):
            continue
        store = await rolls_of(ctx, polity.id)
        if store is None:
            security = clamp_percent(ctx.rules.intrusion.rolls_security + profile.administration // 2)
            store = DataStoreRow(holder_node_id=polity.id, security=security, owner_node_id=polity.id, locked=[])
            ctx.session.add(store)
            await ctx.session.flush()
            opened += 1
            await record(ctx, "polity.rolls_kept", roles={IncidentRole.SUBJECT: polity.id}, facts={"security": security})
        references = {DataContent.IDENTITY: stat_or(polity, "subjects", 0), DataContent.LEDGER: profile.treasury}
        for content in ROLLED_CONTENTS:
            await enter(ctx, store, content, polity.id, references[content])
    return opened
