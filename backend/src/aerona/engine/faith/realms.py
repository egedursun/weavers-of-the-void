from sqlalchemy import select

from aerona.catalog.sacred import REALM_MODELS
from aerona.db.repositories.worlds import WorldRepository
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.faith import CultTenetRow
from aerona.db.tables.geology import RegionStratumRow
from aerona.db.tables.sacred import DoctrineAfterlifeRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.geology import UndergroundStratum
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.sacred import AfterlifeModel
from aerona.domain.models.entity_stats import RegionStats
from aerona.engine.context import TickContext
from aerona.engine.cosmos.world_types import is_realm_of_dead
from aerona.engine.primitives.records import RecordSpec, open_record
from aerona.engine.primitives.stats import stat_or
from aerona.engine.recording.record import record


async def realm_on(ctx: TickContext, world_id: int) -> EntityRow | None:
    return await ctx.session.scalar(
        select(EntityRow)
        .where(
            EntityRow.world_id == world_id,
            EntityRow.is_underworld.is_(True),
            EntityRow.status == EntityStatus.CANON,
            EntityRow.entity_type == EntityType.REGION,
        )
        .order_by(EntityRow.id)
        .limit(1)
    )


async def realm_teacher(ctx: TickContext, world_id: int) -> EntityRow | None:
    taught = select(DoctrineAfterlifeRow.cult_entity_id).where(DoctrineAfterlifeRow.model.in_(sorted(REALM_MODELS)))
    cults = await ctx.session.scalars(
        select(EntityRow)
        .where(EntityRow.entity_type == EntityType.CULT, EntityRow.status == EntityStatus.CANON, EntityRow.world_id == world_id, EntityRow.id.in_(taught))
        .order_by(EntityRow.id)
    )
    living = [cult for cult in cults if not held(cult.id)]
    return max(living, key=lambda cult: (stat_or(cult, "followers", 0), -cult.id), default=None)


async def bind_deep(ctx: TickContext, world_id: int, realm_id: int) -> None:
    lands = select(EntityRow.id).where(EntityRow.world_id == world_id, EntityRow.entity_type == EntityType.REGION)
    rows = await ctx.session.scalars(
        select(RegionStratumRow)
        .where(
            RegionStratumRow.stratum == UndergroundStratum.DEEP_UNDERWORLD,
            RegionStratumRow.realm_entity_id.is_(None),
            RegionStratumRow.region_entity_id.in_(lands),
        )
        .order_by(RegionStratumRow.id)
    )
    for row in rows:
        if "realm_entity_id" not in (row.locked or []) and not held(row.region_entity_id):
            row.realm_entity_id = realm_id


async def place_taught_realm(ctx: TickContext, world: WorldRow) -> EntityRow | None:
    if held(world.id) or is_realm_of_dead(world.world_type) or await realm_on(ctx, world.id) is not None:
        return None
    teacher = await realm_teacher(ctx, world.id)
    if teacher is None:
        return None
    realm = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            name=f"Realm of the dead of {world.name}",
            entity_type=EntityType.REGION,
            body=f"Where the dead of {world.name} go, as {teacher.name} teaches.",
            stats=RegionStats(),
            power=1,
            world_id=world.id,
            subtype="realm of the dead",
            is_underworld=True,
        ),
    )
    await bind_deep(ctx, world.id, realm.id)
    await record(ctx, "afterlife.realm_taught", roles={IncidentRole.SUBJECT: realm.id, IncidentRole.ACTOR: teacher.id}, world_id=world.id)
    return realm


async def taught_realms(ctx: TickContext) -> int:
    placed = 0
    for world in await WorldRepository(ctx.session).reachable_worlds():
        if await place_taught_realm(ctx, world) is not None:
            placed += 1
    await ctx.session.flush()
    return placed


async def rebirth_tenets(ctx: TickContext) -> int:
    seeded = 0
    rows = await ctx.session.scalars(
        select(DoctrineAfterlifeRow).where(DoctrineAfterlifeRow.model == AfterlifeModel.REBIRTH).order_by(DoctrineAfterlifeRow.cult_entity_id)
    )
    for row in list(rows):
        cult = await ctx.session.get(EntityRow, row.cult_entity_id)
        if cult is None or cult.status is not EntityStatus.CANON or held(cult.id):
            continue
        if await ctx.session.get(CultTenetRow, (cult.id, TenetKind.REINCARNATION)) is None:
            ctx.session.add(CultTenetRow(cult_entity_id=cult.id, tenet=TenetKind.REINCARNATION, since_epoch=ctx.epoch))
            seeded += 1
    await ctx.session.flush()
    return seeded
