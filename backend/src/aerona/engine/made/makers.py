from sqlalchemy import select

from aerona.catalog.life.made import MAKERS, MAKING_FAMILIES
from aerona.constants.units import PERCENT
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.made import PatternRightRow, ReplicatorLineRow, ReplicatorPresenceRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.made import ReplicatorOutput, ReplicatorScale, ReplicatorStage
from aerona.domain.enums.material import MaterialKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.society import Commodity
from aerona.engine.context import TickContext
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.recording.record import record
from aerona.engine.renown.currencies import realm_of_community
from aerona.engine.technology.profiles import family_level


async def making_regions(ctx: TickContext) -> set[int]:
    lines = select(ReplicatorLineRow.id).where(ReplicatorLineRow.output.in_(MAKERS))
    return set(await ctx.session.scalars(select(ReplicatorPresenceRow.place_node_id).where(ReplicatorPresenceRow.line_id.in_(lines))))


async def grant_first_pattern(ctx: TickContext, owner_id: int, town: EntityRow) -> None:
    held_patterns = set(await ctx.session.scalars(select(PatternRightRow.commodity).where(PatternRightRow.holder_node_id == owner_id)))
    free = [commodity for commodity in Commodity if commodity not in held_patterns]
    if not free:
        return
    commodity = ctx.rng(f"maker.pattern.{town.id}.{ctx.epoch}").pick(free)
    table = ctx.rules.abundance
    ctx.session.add(PatternRightRow(commodity=commodity, holder_node_id=owner_id, licence_fee=table.pattern_fee, open=False, since_epoch=ctx.epoch, locked=[]))


async def maker_lines(ctx: TickContext) -> int:
    table = ctx.rules.abundance
    atlas = await RegionAtlas.load(ctx.session)
    taken = await making_regions(ctx)
    towns = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    made = 0
    for town in list(towns):
        region = atlas.top_region(town.id)
        if region is None or region in taken or held(town.id):
            continue
        if any([await family_level(ctx.session, town.id, family) < table.maker_level for family in MAKING_FAMILIES]):
            continue
        realm = await realm_of_community(ctx.session, town.id)
        owner = realm if realm is not None and not held(realm) else town.id
        line = ReplicatorLineRow(
            name=f"the makers of {town.name}",
            scale=ReplicatorScale.MACHINE,
            feedstock=MaterialKind.IRON,
            output=ReplicatorOutput.GOODS,
            growth_pct=table.maker_growth_pct,
            error_pct=table.maker_error_pct,
            set_id=None,
            containment=table.maker_containment,
            kill_switch=True,
            owner_node_id=owner,
            maker_node_id=town.id,
            mind_node_id=None,
            stage=ReplicatorStage.WORKING,
            drifted_from_id=None,
            founded_epoch=ctx.epoch,
            locked=[],
        )
        ctx.session.add(line)
        await ctx.session.flush()
        ctx.session.add(ReplicatorPresenceRow(line_id=line.id, place_node_id=region, mass=table.maker_mass, growth=PERCENT, locked=[]))
        await grant_first_pattern(ctx, owner, town)
        taken.add(region)
        made += 1
        await record(
            ctx,
            "replicator.founded",
            roles={IncidentRole.PLACE: region, IncidentRole.OWNER: owner},
            facts={"line": line.name, "scale": line.scale, "mass": table.maker_mass},
            place=region,
        )
    return made
