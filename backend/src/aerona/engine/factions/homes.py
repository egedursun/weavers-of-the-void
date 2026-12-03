from collections import Counter

from sqlalchemy import select

from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionMembershipRow, FactionProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.body.customs import people_id_of
from aerona.engine.context import TickContext
from aerona.engine.primitives.folk import present_among, towns_of_people
from aerona.engine.recording.record import record


async def living_town(ctx: TickContext, town_id: int | None) -> EntityRow | None:
    town = await ctx.session.get(EntityRow, town_id) if town_id is not None else None
    return town if town is not None and town.entity_type is EntityType.SETTLEMENT and town.status is EntityStatus.CANON else None


async def new_home(ctx: TickContext, profile: FactionProfileRow, old: EntityRow) -> EntityRow | None:
    joined = select(FactionMembershipRow.mortal_entity_id).where(FactionMembershipRow.faction_entity_id == profile.faction_entity_id)
    members = await ctx.session.scalars(joined)
    dwellings: Counter[int] = Counter()
    for member_id in sorted(members):
        member = await ctx.session.get(EntityRow, member_id)
        if member is not None and member.status is EntityStatus.CANON and member.location_id is not None:
            dwellings[member.location_id] += 1
    for town_id, _ in sorted(dwellings.items(), key=lambda item: (-item[1], item[0])):
        town = await living_town(ctx, town_id)
        if town is not None and not held(town.id):
            return town
    return await town_near(ctx, old)


async def town_near(ctx: TickContext, old: EntityRow) -> EntityRow | None:
    for town_id in await towns_of_people(ctx.session, await people_id_of(ctx.session, old)):
        town = await living_town(ctx, town_id)
        if town is not None and not held(town.id):
            return town
    towns = select(EntityRow).where(EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON, EntityRow.world_id == old.world_id)
    for nearby in (towns.where(EntityRow.location_id == old.location_id), towns):
        found = next((town for town in await ctx.session.scalars(nearby.order_by(EntityRow.id)) if not held(town.id)), None)
        if found is not None:
            return found
    return None


async def rehouse_mortals(ctx: TickContext) -> int:
    ended = await ctx.session.scalars(select(EntityRow.id).where(EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status != EntityStatus.CANON))
    stranded = await ctx.session.scalars(
        select(EntityRow)
        .where(EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON, await present_among(ctx.session, list(ended)))
        .order_by(EntityRow.id)
    )
    moved = 0
    for mortal in list(stranded):
        old = await ctx.session.get(EntityRow, mortal.location_id)
        if old is None or held(mortal.id):
            continue
        town = await town_near(ctx, old)
        if town is None:
            continue
        mortal.location_id = town.id
        moved += 1
        await record(
            ctx, "mortal.rehoused", roles={IncidentRole.SUBJECT: mortal.id, IncidentRole.ORIGIN: old.id, IncidentRole.DESTINATION: town.id}, place=town.id
        )
    return moved


async def rehome_factions(ctx: TickContext) -> int:
    moved = 0
    rows = await ctx.session.execute(
        select(FactionProfileRow, EntityRow)
        .join(EntityRow, EntityRow.id == FactionProfileRow.faction_entity_id)
        .where(EntityRow.status == EntityStatus.CANON, FactionProfileRow.home_entity_id.is_not(None))
        .order_by(FactionProfileRow.faction_entity_id)
    )
    for profile, faction in list(rows.all()):
        old = await ctx.session.get(EntityRow, profile.home_entity_id)
        if old is None or old.status is EntityStatus.CANON or held(faction.id) or "home_entity_id" in (profile.locked or []):
            continue
        town = await new_home(ctx, profile, old)
        if town is None:
            continue
        profile.home_entity_id = town.id
        faction.location_id = town.id
        moved += 1
        await record(
            ctx,
            "faction.moved",
            roles={IncidentRole.ACTOR: faction.id, IncidentRole.ORIGIN: old.id, IncidentRole.DESTINATION: town.id},
            place=town.id,
        )
    return moved
