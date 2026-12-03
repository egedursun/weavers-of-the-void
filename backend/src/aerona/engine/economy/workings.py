from collections import defaultdict

from sqlalchemy import select

from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.economy import ResourceProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.stats import headcount
from aerona.engine.recording.record import record


async def worked_by_the_living(ctx: TickContext) -> dict[int, list[int]]:
    rows = await ctx.session.execute(
        select(BondRow.target_node_id, BondRow.source_node_id)
        .join(EntityRow, EntityRow.id == BondRow.source_node_id)
        .where(BondRow.kind == BondKind.OWNS, BondRow.state == BondState.ACTIVE, EntityRow.status == EntityStatus.CANON)
        .order_by(BondRow.id)
    )
    owners: dict[int, list[int]] = defaultdict(list)
    for resource_id, owner_id in rows.all():
        owners[resource_id].append(owner_id)
    return owners


def reach_of(atlas: RegionAtlas, home: int, region: int | None, reach: int) -> int | None:
    if region is None:
        return None
    hops = atlas.region_hops(home, region)
    return hops if hops is not None and hops <= reach else None


async def take_up_deposits(ctx: TickContext) -> int:
    hands = ctx.rules.extraction.deposit_hands
    reach = ctx.rules.extraction.deposit_reach
    if hands <= 0:
        return 0
    atlas = await RegionAtlas.load(ctx.session)
    owners = await worked_by_the_living(ctx)
    towns = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.entity_type == EntityType.SETTLEMENT, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    homes: list[tuple[int, EntityRow]] = []
    for town in towns:
        region = atlas.top_region(town.id)
        if region is not None and not held(town.id) and headcount(town) >= hands:
            homes.append((region, town))
    worked: dict[int, int] = defaultdict(int)
    for owner_ids in owners.values():
        for owner_id in owner_ids:
            worked[owner_id] += 1
    deposits = await ctx.session.execute(
        select(EntityRow, ResourceProfileRow)
        .join(ResourceProfileRow, ResourceProfileRow.resource_entity_id == EntityRow.id)
        .where(
            EntityRow.entity_type == EntityType.RESOURCE,
            EntityRow.status == EntityStatus.CANON,
            ResourceProfileRow.revealed.is_(True),
            ResourceProfileRow.reserve > 0,
        )
        .order_by(ResourceProfileRow.richness.desc(), EntityRow.id)
    )
    bonds = BondRepository(ctx.session)
    taken = 0
    for resource, profile in deposits.all():
        if resource.id in owners or held(resource.id) or (profile.sealed_until_epoch is not None and profile.sealed_until_epoch >= ctx.epoch):
            continue
        region = atlas.top_region(resource.id)
        able = [
            (hops, town) for home, town in homes if worked[town.id] < headcount(town) // hands and (hops := reach_of(atlas, home, region, reach)) is not None
        ]
        if not able:
            continue
        _, town = min(able, key=lambda found: (found[0], worked[found[1].id] * hands - headcount(found[1]), found[1].id))
        await bonds.connect(BondDraft(town.id, resource.id, BondKind.OWNS, ctx.epoch, "took it up to work"))
        worked[town.id] += 1
        owners[resource.id] = [town.id]
        taken += 1
        await record(
            ctx,
            "economy.deposit_taken",
            roles={IncidentRole.ACTOR: town.id, IncidentRole.SUBJECT: resource.id},
            facts={"commodity": profile.commodity},
            place=region,
        )
    return taken
