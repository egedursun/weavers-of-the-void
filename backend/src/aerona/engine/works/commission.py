from sqlalchemy import select

from aerona.db.tables.polity import PolityProfileRow
from aerona.db.tables.settlement import SettlementInfrastructureRow
from aerona.db.tables.works import PublicWorksRow
from aerona.db.write_guard import held
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.works import LabourRegime, WorksKind, WorksStatus
from aerona.engine.context import TickContext
from aerona.engine.numbers.book import towns_in
from aerona.engine.recording.record import record
from aerona.engine.services.war import ongoing_war_count
from aerona.engine.works.building import LEVEL_MAX, take_treasury

COMMISSIONED_STAGES = 3
PAID_QUALITY = 70
LEVIED_QUALITY = 50


async def wanted_work(ctx: TickContext, realm_id: int) -> tuple[int, WorksKind] | None:
    rows: list[SettlementInfrastructureRow] = []
    for town_id in await towns_in(ctx.session, realm_id):
        row = await ctx.session.get(SettlementInfrastructureRow, town_id)
        if row is not None and not held(town_id):
            rows.append(row)
    for row in sorted(rows, key=lambda item: (item.walls_level, item.settlement_entity_id)):
        if row.walls_level < LEVEL_MAX and await ongoing_war_count(ctx.session, row.settlement_entity_id):
            return row.settlement_entity_id, WorksKind.WALLS
    unroaded = sorted((row for row in rows if row.roads < LEVEL_MAX), key=lambda item: (item.roads, item.settlement_entity_id))
    return (unroaded[0].settlement_entity_id, WorksKind.ROAD) if unroaded else None


async def commission_works(ctx: TickContext) -> int:
    table = ctx.rules.public_works
    building = set(await ctx.session.scalars(select(PublicWorksRow.polity_entity_id).where(PublicWorksRow.status == WorksStatus.BUILDING)))
    budget = table.labour_per_stage * COMMISSIONED_STAGES
    begun = 0
    for profile in list(await ctx.session.scalars(select(PolityProfileRow).order_by(PolityProfileRow.polity_entity_id))):
        realm_id = profile.polity_entity_id
        if realm_id in building or held(realm_id):
            continue
        if not ctx.rng(f"works.commission.{realm_id}.{ctx.epoch}").chance(table.begin_chance_pct):
            continue
        wanted = await wanted_work(ctx, realm_id)
        if wanted is None:
            continue
        paid = profile.treasury >= budget and await take_treasury(ctx.session, realm_id, budget)
        labour = LabourRegime.PAID if paid else LabourRegime.CORVEE
        town_id, kind = wanted
        ctx.session.add(
            PublicWorksRow(
                polity_entity_id=realm_id,
                place_node_id=town_id,
                kind=kind,
                labour=labour,
                stages=COMMISSIONED_STAGES,
                budget=budget if paid else 0,
                quality=PAID_QUALITY if paid else LEVIED_QUALITY,
                begun_epoch=ctx.epoch,
                locked=[],
            )
        )
        await record(ctx, "works.begun", roles={IncidentRole.ACTOR: realm_id, IncidentRole.PLACE: town_id}, facts={"kind": kind, "labour": labour})
        begun += 1
    await ctx.session.flush()
    return begun
