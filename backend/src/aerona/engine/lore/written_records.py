from sqlalchemy import select

from aerona.db.tables.bonds import BondRow
from aerona.db.tables.culture import BookContentRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.culture import ItemClass
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.models.entity_stats import ItemStats
from aerona.engine.context import TickContext
from aerona.engine.lore.items import profile_of
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.queries import connect
from aerona.engine.primitives.records import RecordSpec, create_record
from aerona.engine.recording.record import record


async def write_down(ctx: TickContext) -> int:
    written = 0
    knowledge = await KnowledgeMap.load(ctx.session)
    towns = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    for town in list(towns):
        if held(town.id) or not knowledge.knows(town.id, KnowledgeBranch.WRITING):
            continue
        known = set(
            await ctx.session.scalars(
                select(BondRow.target_node_id).where(BondRow.source_node_id == town.id, BondRow.kind == BondKind.KNOWS, BondRow.state == BondState.ACTIVE)
            )
        )
        owned = select(BondRow.target_node_id).where(BondRow.source_node_id == town.id, BondRow.kind == BondKind.OWNS, BondRow.state == BondState.ACTIVE)
        covered = set(await ctx.session.scalars(select(BookContentRow.knowledge_entity_id).where(BookContentRow.book_entity_id.in_(owned))))
        if not known - covered or not ctx.rng(f"write_down.{town.id}.{ctx.epoch}").chance(ctx.rules.research.write_down_pct):
            continue
        scribe = await ctx.session.scalar(
            select(EntityRow)
            .where(EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON, await present_among(ctx.session, [town.id]))
            .order_by(EntityRow.id)
            .limit(1)
        )
        book = await create_record(
            ctx,
            RecordSpec(
                name=f"Records of {town.name}",
                entity_type=EntityType.ITEM,
                stats=ItemStats(),
                body=f"{town.name} set down what it knows.",
                power=1,
                world_id=town.world_id,
                location_id=town.id,
                maker_entity_id=scribe.id if scribe is not None else None,
            ),
        )
        await profile_of(ctx, book, ItemClass.BOOK)
        await connect(ctx.session, town.id, book.id, BondKind.OWNS, ctx.epoch, description="set it down")
        await record(ctx, "lore.records_written", roles={IncidentRole.OWNER: town.id, IncidentRole.SUBJECT: book.id}, place=town.id)
        written += 1
    return written
