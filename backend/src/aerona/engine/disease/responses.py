from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.life.disease import LEANINGS
from aerona.catalog.medicine import MEDICINE
from aerona.catalog.peoples import FUNERALS
from aerona.constants.units import PERCENT
from aerona.core.total import total
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.discovery import TheoryAdherentRow, TheoryProfileRow
from aerona.db.tables.disease import DiseaseProfileRow, OutbreakRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.evolution import CureResearchRow, PlagueResponseRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.body import MedicineTier
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.demography import FuneralCustom
from aerona.domain.enums.discovery import TheoryDomain
from aerona.domain.enums.disease import OutbreakStatus
from aerona.domain.enums.entity import ENDED_STATUSES, SOCIETY_TYPES
from aerona.domain.enums.evolution import PlagueResponse
from aerona.domain.enums.mind import ValueAxis
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.disease.control import quarantine
from aerona.engine.disease.research import institutions
from aerona.engine.disease.routes import learn_routes
from aerona.engine.disease.stigma import values_for
from aerona.engine.economy.purse import take_coin
from aerona.engine.eras.effects import era_techniques
from aerona.engine.faith.judgement import funeral_custom
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.folk import towns_of_people
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.queries import canon
from aerona.engine.primitives.stats import has_stat, shift_bounded, shift_stat, stat
from aerona.engine.recording.record import record

R = PlagueResponse
STABILITY = "stability"
LEANING_FLOOR = 0.05


RESPONSE_KEYS = total(
    PlagueResponse,
    {
        PlagueResponse.CLOSE_BORDERS: "disease.plague_response.close_borders",
        PlagueResponse.QUARANTINE: "disease.plague_response.quarantine",
        PlagueResponse.BURN_DEAD: "disease.plague_response.burn_dead",
        PlagueResponse.EXPEL_SICK: "disease.plague_response.expel_sick",
        PlagueResponse.PRAYER: "disease.plague_response.prayer",
        PlagueResponse.SEEK_CURE: "disease.plague_response.seek_cure",
        PlagueResponse.SANITATION: "disease.plague_response.sanitation",
        PlagueResponse.FLEE: "disease.plague_response.flee",
        PlagueResponse.INOCULATE: "disease.plague_response.inoculate",
        PlagueResponse.CLOSE_GATHERINGS: "disease.plague_response.close_gatherings",
    },
)


def bodies_left(rite: FuneralCustom | None) -> bool:
    return rite is not None and FUNERALS[rite].body_left


@dataclass
class ResponseTally:
    taken: int = 0
    lifted: int = 0
    riots: int = 0


def leaning(values: dict[ValueAxis, int], response: PlagueResponse) -> float:
    held_values = LEANINGS.get(response, ())
    return max(LEANING_FLOOR, 1 + sum(values.get(axis, 0) for axis in held_values) / PERCENT)


def resentment(values: dict[ValueAxis, int]) -> float:
    return max(0.0, 1 + (values.get(ValueAxis.KINSHIP, 0) + values.get(ValueAxis.MERCY, 0) - 2 * values.get(ValueAxis.LAW, 0)) / (2 * PERCENT))


async def institutions_in(session: AsyncSession, community_id: int) -> list[int]:
    return [row.id for row in await institutions(session) if row.location_id == community_id]


async def options_for(ctx: TickContext, community: EntityRow) -> list[PlagueResponse]:
    options = [R.CLOSE_BORDERS, R.QUARANTINE, R.EXPEL_SICK]
    if not bodies_left(await funeral_custom(ctx, community.id)):
        options.append(R.BURN_DEAD)
    worships = await ctx.session.scalar(
        select(BondRow.id).where(BondRow.source_node_id == community.id, BondRow.kind == BondKind.WORSHIPS, BondRow.state == BondState.ACTIVE).limit(1)
    )
    if worships is not None:
        options.append(R.PRAYER)
    if await institutions_in(ctx.session, community.id):
        options.append(R.SEEK_CURE)
    if await cleaning_backed(ctx, community):
        options.append(R.SANITATION)
    options.append(R.FLEE)
    options.append(R.CLOSE_GATHERINGS)
    if await knows_tier(ctx, community.id, MedicineTier.IMMUNISATION):
        options.append(R.INOCULATE)
    return options


async def knows_tier(ctx: TickContext, community_id: int, tier: MedicineTier) -> bool:
    technique = MEDICINE[tier].technique
    return technique is not None and technique in await era_techniques(ctx.session, community_id)


async def cleaning_backed(ctx: TickContext, community: EntityRow) -> bool:
    belief = await ctx.session.scalar(
        select(TheoryAdherentRow.theory_entity_id)
        .join(TheoryProfileRow, TheoryProfileRow.theory_entity_id == TheoryAdherentRow.theory_entity_id)
        .where(
            TheoryAdherentRow.adherent_entity_id == community.id,
            TheoryAdherentRow.strength >= ctx.rules.plague_responses.sanitation_belief,
            TheoryProfileRow.domain == TheoryDomain.MEDICINE,
        )
        .limit(1)
    )
    return belief is not None


async def cleaned_towns(ctx: TickContext, community: EntityRow) -> list[SettlementProfileRow]:
    found: list[SettlementProfileRow] = []
    for town_id in await towns_of_people(ctx.session, community.id):
        works = None if held(town_id) else await ctx.session.get(SettlementProfileRow, town_id)
        if works is not None and "sanitation" not in works.locked:
            found.append(works)
    return found


async def build_cleaning(ctx: TickContext, community: EntityRow, disease_id: int) -> None:
    table = ctx.rules.plague_responses
    towns = await cleaned_towns(ctx, community)
    if not towns or not await take_coin(ctx.session, ctx.rules, community, table.sanitation_cost):
        return
    for works in towns:
        works.sanitation = clamp_int(works.sanitation + table.sanitation_works, 0, PERCENT)
    await record(
        ctx,
        "disease.sanitation_ordered",
        roles={IncidentRole.ACTOR: community.id, IncidentRole.TARGET: disease_id},
        facts={"cost": table.sanitation_cost, "sanitation": round_half_up(sum(works.sanitation for works in towns) / len(towns))},
    )


async def take_up(ctx: TickContext, community: EntityRow, disease_id: int, response: PlagueResponse, *, strength: int | None = None) -> PlagueResponseRow:
    table = ctx.rules.plague_responses
    row = await ctx.session.get(PlagueResponseRow, (community.id, disease_id, response))
    if row is None:
        first = await ctx.session.scalar(
            select(PlagueResponseRow.response)
            .where(PlagueResponseRow.community_entity_id == community.id, PlagueResponseRow.disease_entity_id == disease_id)
            .limit(1)
        )
        await learn_routes(ctx, community, disease_id, response, first=first is None)
        row = PlagueResponseRow(community_entity_id=community.id, disease_entity_id=disease_id, response=response, since_epoch=ctx.epoch, locked=[])
        ctx.session.add(row)
    if "strength" not in row.locked:
        row.strength = strength if strength is not None else row.strength or PERCENT * 6 // 10
    if "until_epoch" not in row.locked:
        row.until_epoch = ctx.epoch + table.length
    if response is R.SANITATION and row.since_epoch == ctx.epoch:
        await build_cleaning(ctx, community, disease_id)
    if response is R.QUARANTINE:
        region = (await RegionAtlas.load(ctx.session)).top_region(community.id)
        if region is not None:
            await quarantine(ctx, region, epochs=table.length, son_id=None)
    await ctx.session.flush()
    return row


async def struck(ctx: TickContext) -> list[tuple[EntityRow, int]]:
    atlas = await RegionAtlas.load(ctx.session)
    sick: dict[int, set[int]] = {}
    for outbreak in await ctx.session.scalars(select(OutbreakRow).where(OutbreakRow.status != OutbreakStatus.ENDED).order_by(OutbreakRow.id)):
        sick.setdefault(outbreak.region_entity_id, set()).add(outbreak.disease_entity_id)
    found: list[tuple[EntityRow, int]] = []
    for community in await canon(ctx.session, SOCIETY_TYPES):
        region = atlas.top_region(community.id)
        for disease_id in sorted(sick.get(region or -1, set())):
            found.append((community, disease_id))
    return found


async def bear_wider(ctx: TickContext, row: PlagueResponseRow, community: EntityRow, weight: float) -> bool:
    table = ctx.rules.plague_responses
    if row.response is R.FLEE:
        fled = round_half_up((stat(community, "population") or 0) * table.flee_share_pct / PERCENT * weight)
        if fled > 0 and has_stat(community, "population"):
            shift_stat(community, "population", -fled)
        return True
    elif row.response is R.INOCULATE:
        profile = await ctx.session.get(DiseaseProfileRow, row.disease_entity_id)
        if profile is not None and "virulence" not in profile.locked:
            profile.virulence = clamp_int(profile.virulence - round(table.inoculate_cut * weight), 1, PERCENT)
        return True
    elif row.response is R.CLOSE_GATHERINGS:
        shift_bounded(ctx.rules, community, STABILITY, -table.gathering_morale * weight)
        shift_stat(community, "prosperity", -round(table.gathering_trade * weight))
        return True
    return False


async def bear(ctx: TickContext, row: PlagueResponseRow, community: EntityRow, tally: ResponseTally) -> None:
    table = ctx.rules.plague_responses
    weight = row.strength / PERCENT
    if await bear_wider(ctx, row, community, weight):
        return
    if row.response is R.CLOSE_BORDERS:
        shift_bounded(ctx.rules, community, STABILITY, -table.border_unrest * weight)
    elif row.response is R.QUARANTINE and ctx.rng(f"plague_riot.{community.id}.{row.disease_entity_id}").chance(
        table.riot_pct * weight * resentment(await values_for(ctx, community))
    ):
        shift_bounded(ctx.rules, community, STABILITY, -table.riot_unrest)
        tally.riots += 1
        await record(
            ctx,
            "disease.quarantine_riot",
            roles={IncidentRole.ACTOR: community.id, IncidentRole.INSTRUMENT: row.disease_entity_id},
            facts={"unrest": table.riot_unrest},
            place=community.id,
        )
    elif row.response is R.BURN_DEAD:
        if bodies_left(await funeral_custom(ctx, community.id)):
            shift_bounded(ctx.rules, community, STABILITY, -table.burn_cohesion * weight)
    elif row.response is R.EXPEL_SICK:
        profile = await ctx.session.get(DiseaseProfileRow, row.disease_entity_id)
        if profile is not None and "stigma" not in profile.locked:
            profile.stigma = clamp_int(profile.stigma + round(table.expel_stigma * weight), 0, PERCENT)
    elif row.response is R.PRAYER:
        shift_bounded(ctx.rules, community, STABILITY, table.prayer_morale * weight)
    elif row.response is R.SEEK_CURE:
        for institution_id in await institutions_in(ctx.session, community.id):
            research = await ctx.session.get(CureResearchRow, (institution_id, row.disease_entity_id))
            if research is None:
                research = CureResearchRow(
                    institution_entity_id=institution_id, disease_entity_id=row.disease_entity_id, points=0, specimens=0, started_epoch=ctx.epoch, locked=[]
                )
                ctx.session.add(research)
            if "points" not in research.locked and research.cured_epoch is None:
                research.points = (research.points or 0) + round(table.cure_points * weight)


async def respond(ctx: TickContext, tally: ResponseTally) -> None:
    table = ctx.rules.plague_responses
    for row in list(await ctx.session.scalars(select(PlagueResponseRow).where(PlagueResponseRow.until_epoch < ctx.epoch))):
        if held(row.community_entity_id, row.disease_entity_id) or "until_epoch" in row.locked:
            continue
        await ctx.session.delete(row)
        tally.lifted += 1
    await ctx.session.flush()
    for community, disease_id in await struck(ctx):
        if held(community.id, disease_id):
            continue
        taken = list(
            await ctx.session.scalars(
                select(PlagueResponseRow.response).where(
                    PlagueResponseRow.community_entity_id == community.id, PlagueResponseRow.disease_entity_id == disease_id
                )
            )
        )
        rng = ctx.rng(f"plague_response.{community.id}.{disease_id}")
        if taken or not rng.chance(table.choose_pct):
            continue
        options = await options_for(ctx, community)
        values = await values_for(ctx, community)
        response = rng.weighted(options, [leaning(values, option) for option in options])
        await take_up(ctx, community, disease_id, response)
        tally.taken += 1
        disease = await ctx.session.get(EntityRow, disease_id)
        if disease is not None:
            await record(
                ctx,
                RESPONSE_KEYS[response],
                roles={IncidentRole.ACTOR: community.id, IncidentRole.TARGET: disease_id},
                facts={"response": response},
                place=community.id,
            )
    for row in list(await ctx.session.scalars(select(PlagueResponseRow).order_by(PlagueResponseRow.community_entity_id, PlagueResponseRow.disease_entity_id))):
        bearer = await ctx.session.get(EntityRow, row.community_entity_id)
        if bearer is not None and not held(bearer.id) and bearer.status not in ENDED_STATUSES:
            await bear(ctx, row, bearer, tally)
    await ctx.session.flush()
