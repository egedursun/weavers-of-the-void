from sqlalchemy import or_, select

from aerona.catalog.crimes import CRIMES
from aerona.constants.units import PERCENT
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.kin_dynamics import KinDisowningRow, KinDynamicRow
from aerona.db.tables.military import FeudRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.polity import SentenceRow
from aerona.db.write_guard import held
from aerona.domain.enums.kin_dynamics import DisownReason
from aerona.domain.enums.military import FeudParty, FeudStatus
from aerona.engine.context import TickContext
from aerona.engine.kin_dynamics.acts import disown
from aerona.engine.kin_dynamics.book import KinTally, children_of
from aerona.engine.kin_dynamics.heirs import disowned_by
from aerona.engine.mortal.kin import spouses_of
from aerona.engine.polity.houses import feuding
from aerona.engine.primitives.queries import living_entity
from aerona.engine.services.community_relations import relation
from aerona.engine.unions.customs import faith_of, house_id_of, partners_allowed


async def grave_sentence(ctx: TickContext, child_id: int) -> bool:
    crimes = await ctx.session.scalars(
        select(SentenceRow.crime).where(SentenceRow.mortal_entity_id == child_id, SentenceRow.epoch >= ctx.epoch - 1).order_by(SentenceRow.id)
    )
    return any(CRIMES[crime].severity >= ctx.rules.kin_dynamics.grave_crime_severity for crime in crimes)


async def strayed_faith(ctx: TickContext, head: EntityRow, child_id: int) -> bool:
    own, theirs = await faith_of(ctx.session, head.id), await faith_of(ctx.session, child_id)
    return own is not None and theirs is not None and own != theirs


async def houses_at_feud(ctx: TickContext, first: int, second: int) -> bool:
    if await feuding(ctx.session, first, second):
        return True
    found = await ctx.session.scalar(
        select(FeudRow.id)
        .where(
            FeudRow.party == FeudParty.HOUSE,
            FeudRow.status == FeudStatus.ACTIVE,
            or_(
                (FeudRow.first_entity_id == first) & (FeudRow.second_entity_id == second),
                (FeudRow.first_entity_id == second) & (FeudRow.second_entity_id == first),
            ),
        )
        .limit(1)
    )
    return found is not None


async def unfit_match(ctx: TickContext, house: int, child: EntityRow) -> bool:
    for spouse_id in await spouses_of(ctx.session, child.id):
        spouse = await living_entity(ctx.session, spouse_id)
        if spouse is None:
            continue
        theirs = await house_id_of(ctx.session, spouse.id)
        if (theirs is not None and theirs != house and await houses_at_feud(ctx, house, theirs)) or not await partners_allowed(ctx.session, child, spouse):
            return True
    return False


async def defiant(ctx: TickContext, head: EntityRow, child_id: int) -> bool:
    return await relation(ctx.session, ctx.rules, child_id, head.id) <= ctx.rules.kin_dynamics.defiance_regard


async def grievance_of(ctx: TickContext, house: int, head: EntityRow, child: EntityRow) -> DisownReason | None:
    if await grave_sentence(ctx, child.id):
        return DisownReason.CRIME
    if await strayed_faith(ctx, head, child.id):
        return DisownReason.FAITH
    if await unfit_match(ctx, house, child):
        return DisownReason.MARRIAGE
    if await defiant(ctx, head, child.id):
        return DisownReason.DISOBEDIENCE
    return None


def weight_of(ctx: TickContext, reason: DisownReason, profile: MortalProfileRow | None) -> int:
    table = ctx.rules.kin_dynamics
    if profile is None:
        return 0
    chances = {
        DisownReason.CRIME: table.crime_disown_pct * profile.honour,
        DisownReason.FAITH: table.faith_disown_pct * profile.loyalty_god,
        DisownReason.MARRIAGE: table.marriage_disown_pct * profile.honour,
        DisownReason.DISOBEDIENCE: table.defiance_disown_pct * profile.conviction,
    }
    return chances.get(reason, 0) // PERCENT


async def cast_out(ctx: TickContext, dynamic: KinDynamicRow, house: int, head: EntityRow, tally: KinTally) -> None:
    gone = await disowned_by(ctx.session, head.id)
    profile = await ctx.session.get(MortalProfileRow, head.id)
    for child_id in await children_of(ctx.session, head.id):
        child = await living_entity(ctx.session, child_id)
        if child is None or child_id in gone or held(child_id):
            continue
        reason = await grievance_of(ctx, house, head, child)
        if reason is None:
            continue
        before = await ctx.session.scalar(
            select(KinDisowningRow.id)
            .where(KinDisowningRow.disowner_node_id == head.id, KinDisowningRow.disowned_node_id == child_id, KinDisowningRow.reason == reason)
            .limit(1)
        )
        if before is None and ctx.rng(f"kin.cast_out.{head.id}.{child_id}.{ctx.epoch}").chance(weight_of(ctx, reason, profile)):
            await disown(ctx, dynamic, head.id, child, reason, tally=tally)
