from sqlalchemy import func, select

from aerona.catalog.life.referendums import PETITIONS
from aerona.catalog.movement_causes import LAW_TARGETS
from aerona.constants.units import PERCENT
from aerona.core.grammar import spoken
from aerona.core.total import total
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.communication import PublicOpinionRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.estates import MovementProfileRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.polity import LawJurisdictionRow, LawProfileRow, PolityMemberRow, PolityProfileRow, TreatyPartyRow, TreatyProfileRow
from aerona.db.tables.referendums import ReferendumRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import ENDED_STATUSES, EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.polity import DecisionRule, LawKind, TreatyStatus
from aerona.domain.enums.referendums import ReferendumCaller, ReferendumResult, ReferendumSubject
from aerona.engine.context import TickContext
from aerona.engine.lore.theories import faiths_of
from aerona.engine.polity.laws import ruling_law
from aerona.engine.polity.signatories import signatories_of
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.queries import ended_node, living_entity
from aerona.engine.recording.record import record
from aerona.engine.referendums.book import SALIENCE_PCT, ReferendumTally, enfranchised_pct, franchise_at, realm_of_holder, realm_profile
from aerona.engine.referendums.outcomes import carry_out
from aerona.engine.services.war import ongoing_wars

ASKING = sorted(cause for cause, subject in PETITIONS.items() if subject is not None)
APPROVAL_SPAN = 100
RC = ReferendumCaller
CALLER_WEIGHT = total(ReferendumCaller, {RC.RULER: 0, RC.ASSEMBLY: 10, RC.PETITION: -10, RC.LEAGUE: 20, RC.GOD: 100})


async def call_vote(
    ctx: TickContext,
    holder: EntityRow,
    subject: ReferendumSubject,
    target: int | None,
    *,
    binding: bool,
    caller: ReferendumCaller,
    called_by: int | None,
    tally: ReferendumTally,
) -> ReferendumRow:
    realm = await realm_of_holder(ctx.session, holder)
    row = ReferendumRow(
        name=f"the vote of {holder.name} on {spoken(subject)}",
        holder_node_id=holder.id,
        subject=subject,
        target_node_id=target,
        caller=caller,
        called_by_node_id=called_by,
        franchise=await franchise_at(ctx.session, realm),
        binding=binding,
        called_epoch=ctx.epoch,
        locked=[],
    )
    ctx.session.add(row)
    await ctx.session.flush()
    tally.called += 1
    await record(
        ctx,
        "vote.called",
        roles={IncidentRole.ACTOR: called_by, IncidentRole.SUBJECT: holder.id, IncidentRole.TARGET: target},
        facts={"question": subject, "caller": caller, "franchise": row.franchise, "binding": "binding" if binding else "not binding"},
    )
    return row


async def opinion_lean(ctx: TickContext, row: ReferendumRow, holder: EntityRow) -> int:
    if row.target_node_id is None:
        return 0
    towns = [holder.id]
    if holder.entity_type is EntityType.POLITY:
        towns = list(await ctx.session.scalars(select(PolityMemberRow.member_entity_id).where(PolityMemberRow.polity_entity_id == holder.id)))
    query = select(func.avg(PublicOpinionRow.approval)).where(
        PublicOpinionRow.subject_node_id == row.target_node_id, PublicOpinionRow.community_node_id.in_(towns)
    )
    approval = await ctx.session.scalar(query)
    return round_half_up(float(approval or 0) * ctx.rules.referendums.opinion_weight_pct / APPROVAL_SPAN)


def spending_lean(ctx: TickContext, row: ReferendumRow) -> int:
    return round_half_up((row.yes_spending - row.no_spending) * ctx.rules.referendums.campaign_shift_pct / PERCENT)


def carried(yes: int, threshold: int) -> bool:
    return yes > threshold or yes >= PERCENT


async def hold(ctx: TickContext, row: ReferendumRow, tally: ReferendumTally) -> None:
    table = ctx.rules.referendums
    holder = await ctx.session.get(EntityRow, row.holder_node_id)
    if holder is None:
        return
    locked = row.locked or []
    if "yes_pct" not in locked:
        row.yes_pct = clamp_int(row.yes_pct + await opinion_lean(ctx, row, holder) + spending_lean(ctx, row), 0, PERCENT)
    if "turnout_pct" not in locked:
        row.turnout_pct = clamp_int(
            await enfranchised_pct(ctx, holder, row.franchise) * SALIENCE_PCT[row.subject] * table.salience_turnout_pct // (PERCENT * PERCENT), 0, PERCENT
        )
    row.held_epoch = ctx.epoch
    tally.held += 1
    await record(ctx, "vote.held", roles={IncidentRole.SUBJECT: holder.id}, facts={"question": row.subject, "turnout": row.turnout_pct, "yes": row.yes_pct})
    if row.fraud and ctx.rng(f"referendums.fraud.{row.id}").chance(row.fraud * table.fraud_detect_pct / PERCENT):
        row.result = ReferendumResult.VOID
        tally.voided += 1
        await record(ctx, "vote.fraud_exposed", roles={IncidentRole.SUBJECT: holder.id}, facts={"question": row.subject, "fraud": row.fraud})
        return
    row.result = ReferendumResult.PASSED if carried(row.yes_pct, row.threshold_pct) else ReferendumResult.FAILED
    tally.passed += 1 if row.result is ReferendumResult.PASSED else 0
    tally.failed += 1 if row.result is ReferendumResult.FAILED else 0
    await record(
        ctx,
        "vote.result",
        roles={IncidentRole.SUBJECT: holder.id, IncidentRole.TARGET: row.target_node_id},
        facts={"question": row.subject, "result": row.result, "yes": row.yes_pct},
    )
    await answer(ctx, row, holder, tally)


async def answer(ctx: TickContext, row: ReferendumRow, holder: EntityRow, tally: ReferendumTally) -> None:
    table = ctx.rules.referendums
    obeyed = clamp_int(table.obey_chance_pct + CALLER_WEIGHT[row.caller], 0, PERCENT)
    if row.binding or row.result is not ReferendumResult.PASSED or ctx.rng(f"referendums.obey.{row.id}").chance(obeyed):
        if await carry_out(ctx, row, holder):
            tally.carried += 1
        return
    row.ignored = True
    tally.ignored += 1
    profile = await realm_profile(ctx.session, await realm_of_holder(ctx.session, holder))
    if profile is not None and "legitimacy" not in (profile.locked or []):
        profile.legitimacy = clamp_int(profile.legitimacy - table.ignore_legitimacy_loss, 0, PERCENT)
    await record(ctx, "vote.ignored", roles={IncidentRole.SUBJECT: holder.id}, facts={"question": row.subject, "legitimacy_lost": table.ignore_legitimacy_loss})


async def assembly_questions(ctx: TickContext, tally: ReferendumTally) -> None:
    query = select(PolityProfileRow).where(PolityProfileRow.decision_rule == DecisionRule.ASSEMBLY).order_by(PolityProfileRow.polity_entity_id)
    for profile in list(await ctx.session.scalars(query)):
        if held(profile.polity_entity_id) or not ctx.rng(f"referendums.assembly.{profile.polity_entity_id}.{ctx.epoch}").chance(
            ctx.rules.referendums.assembly_call_pct
        ):
            continue
        realm = await ctx.session.get(EntityRow, profile.polity_entity_id)
        question = await open_question(ctx, realm) if realm is not None else None
        if realm is not None and question is not None:
            subject, target = question
            await call_vote(ctx, realm, subject, target, binding=True, caller=ReferendumCaller.ASSEMBLY, called_by=realm.id, tally=tally)


async def put_before(ctx: TickContext, target_id: int) -> bool:
    return await ctx.session.scalar(select(ReferendumRow.id).where(ReferendumRow.target_node_id == target_id).limit(1)) is not None


async def open_question(ctx: TickContext, realm: EntityRow) -> tuple[ReferendumSubject, int] | None:
    charter = await ruling_law(ctx.session, realm.id, LawKind.CONSTITUTION)
    if charter is not None and not await asked(ctx, realm.id, ReferendumSubject.CONSTITUTION) and not await put_before(ctx, charter.law_entity_id):
        return ReferendumSubject.CONSTITUTION, charter.law_entity_id
    ruled = select(LawJurisdictionRow.law_entity_id).where(LawJurisdictionRow.node_entity_id == realm.id)
    living = select(EntityRow.id).where(EntityRow.status == EntityStatus.CANON, EntityRow.entity_type == EntityType.LAW, EntityRow.id.in_(ruled))
    laws = select(LawProfileRow.law_entity_id).where(LawProfileRow.law_entity_id.in_(living))
    for law_id in list(await ctx.session.scalars(laws.order_by(LawProfileRow.enacted_epoch.desc(), LawProfileRow.law_entity_id.desc()))):
        if not await put_before(ctx, law_id):
            return ReferendumSubject.LAW, law_id
    bound = select(TreatyPartyRow.treaty_entity_id).where(TreatyPartyRow.party_node_id.in_(await signatories_of(ctx.session, realm.id)))
    treaties = select(TreatyProfileRow.treaty_entity_id).where(TreatyProfileRow.treaty_entity_id.in_(bound), TreatyProfileRow.status == TreatyStatus.IN_FORCE)
    for treaty_id in list(await ctx.session.scalars(treaties.order_by(TreatyProfileRow.signed_epoch.desc(), TreatyProfileRow.treaty_entity_id.desc()))):
        if not await put_before(ctx, treaty_id):
            return ReferendumSubject.TREATY, treaty_id
    return None


async def asked(ctx: TickContext, holder_id: int, subject: ReferendumSubject) -> bool:
    query = select(ReferendumRow.id).where(
        ReferendumRow.holder_node_id == holder_id, ReferendumRow.subject == subject, ReferendumRow.result == ReferendumResult.PENDING
    )
    return await ctx.session.scalar(query.limit(1)) is not None


async def petition_target(ctx: TickContext, movement: MovementProfileRow, realm: EntityRow) -> int | None:
    subject = PETITIONS[movement.cause]
    asked_law = (
        LAW_TARGETS.get(movement.cause) if subject is ReferendumSubject.LAW else LawKind.CONSTITUTION if subject is ReferendumSubject.CONSTITUTION else None
    )
    if asked_law is not None:
        law = await ruling_law(ctx.session, realm.id, asked_law)
        return law.law_entity_id if law is not None else None
    members = set(await ctx.session.scalars(select(PolityMemberRow.member_entity_id).where(PolityMemberRow.polity_entity_id == realm.id)))
    faction = await ctx.session.get(FactionProfileRow, movement.faction_entity_id)
    home = await living_entity(ctx.session, faction.home_entity_id) if faction is not None and faction.home_entity_id is not None else None
    if subject is ReferendumSubject.INDEPENDENCE:
        return home.id if home is not None and home.id in members else None
    if subject is ReferendumSubject.FAITH:
        return await faith_asked(ctx, movement, realm, home)
    return await foe_of(ctx, {realm.id, *members}) if subject is ReferendumSubject.WAR else None


async def foe_of(ctx: TickContext, ours: set[int]) -> int | None:
    for war in await ongoing_wars(ctx.session):
        if war.attacker_id in ours and war.defender_id not in ours:
            return war.defender_id
        if war.defender_id in ours and war.attacker_id not in ours:
            return war.attacker_id
    return None


async def faith_asked(ctx: TickContext, movement: MovementProfileRow, realm: EntityRow, home: EntityRow | None) -> int | None:
    profile = await ctx.session.get(PolityProfileRow, realm.id)
    state = profile.state_religion_id if profile is not None else None
    carried = select(BondRow.target_node_id).where(
        BondRow.source_node_id == movement.faction_entity_id, BondRow.kind == BondKind.SOURCE_OF, BondRow.state == BondState.ACTIVE
    )
    reformed = await ctx.session.scalar(
        select(EntityRow.id)
        .where(EntityRow.id.in_(carried), EntityRow.entity_type == EntityType.CULT, EntityRow.status == EntityStatus.CANON)
        .order_by(EntityRow.id)
        .limit(1)
    )
    if reformed is not None:
        return None if reformed == state else int(reformed)
    faiths = await faiths_of(ctx.session, home) if home is not None else []
    return next((faith for faith in faiths if faith != state), None)


async def petitions(ctx: TickContext, tally: ReferendumTally) -> None:
    floor = ctx.rules.referendums.petition_threshold_pct
    query = select(MovementProfileRow).where(MovementProfileRow.support >= floor, MovementProfileRow.cause.in_(ASKING))
    for movement in list(await ctx.session.scalars(query.order_by(MovementProfileRow.faction_entity_id))):
        realm = await ctx.session.get(EntityRow, movement.polity_entity_id) if movement.polity_entity_id is not None else None
        subject = PETITIONS[movement.cause]
        if subject is None or realm is None or held(realm.id) or held(movement.faction_entity_id) or await asked(ctx, realm.id, subject):
            continue
        if realm.status in ENDED_STATUSES or await ended_node(ctx.session, movement.faction_entity_id):
            continue
        if "target_entity_id" not in (movement.locked or []) and await living_entity(ctx.session, movement.target_entity_id) is None:
            movement.target_entity_id = await petition_target(ctx, movement, realm)
        if movement.target_entity_id is None:
            continue
        await call_vote(
            ctx, realm, subject, movement.target_entity_id, binding=False, caller=ReferendumCaller.PETITION, called_by=movement.faction_entity_id, tally=tally
        )
