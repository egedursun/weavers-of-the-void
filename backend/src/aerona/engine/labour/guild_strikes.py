from sqlalchemy import select

from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.labour import LabourDisputeRow
from aerona.db.write_guard import held
from aerona.domain.enums.demography import Job
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.labour import DisputeAct, LabourDemand, WorkerBodyForm
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.labour.bodies import LabourTally, Parties, body_covering, body_of
from aerona.engine.labour.disputes import open_dispute
from aerona.engine.labour.founding import found_body
from aerona.engine.labour.hirers import hirer_of, own_side

GUILD_STRIKE = "faction.strike"


async def struck_this_epoch(ctx: TickContext) -> list[tuple[int, int]]:
    rows = await ctx.session.execute(
        select(IncidentParticipantRow.node_id, IncidentRow.place_entity_id)
        .join(IncidentRow, IncidentRow.id == IncidentParticipantRow.incident_id)
        .where(IncidentRow.kind == GUILD_STRIKE, IncidentRow.epoch == ctx.epoch, IncidentParticipantRow.role == IncidentRole.ACTOR)
        .order_by(IncidentRow.id)
    )
    return [(actor, place) for actor, place in rows.all() if place is not None]


async def disputed_this_epoch(ctx: TickContext, town_id: int) -> bool:
    found = await ctx.session.scalar(
        select(LabourDisputeRow.id)
        .where(LabourDisputeRow.settlement_entity_id == town_id, LabourDisputeRow.trade == Job.CRAFTING, LabourDisputeRow.started_epoch == ctx.epoch)
        .limit(1)
    )
    return found is not None


async def guild_strikes(ctx: TickContext, tally: LabourTally) -> int:
    opened = 0
    for guild_id, town_id in await struck_this_epoch(ctx):
        profile = await ctx.session.get(FactionProfileRow, guild_id)
        town = await ctx.session.get(EntityRow, town_id)
        if profile is None or profile.kind is not FactionKind.CRAFT_GUILD or await body_of(ctx.session, guild_id) is not None:
            continue
        if town is None or town.status is not EntityStatus.CANON or held(guild_id) or held(town.id) or await disputed_this_epoch(ctx, town.id):
            continue
        society = await body_covering(ctx.session, town.id, Job.CRAFTING)
        if society is None:
            society = await found_body(ctx, town, [Job.CRAFTING], WorkerBodyForm.COMPANION_SOCIETY)
        hirer = await hirer_of(ctx.session, town, Job.CRAFTING)
        if held(hirer.id) or await own_side(ctx.session, society.faction_node_id, hirer.id):
            continue
        await open_dispute(ctx, Parties(society, hirer, town, Job.CRAFTING), DisputeAct.STRIKE, LabourDemand.WAGE, tally)
        opened += 1
    return opened
