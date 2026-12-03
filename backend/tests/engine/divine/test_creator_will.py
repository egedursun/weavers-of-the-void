from dataclasses import replace

from sqlalchemy import select

from aerona.db.repositories.cosmos import CosmosRepository, CreatorDraft
from aerona.db.tables.cosmos import CreatorRow
from aerona.db.tables.creator_bonds import CovenantRow, CreatorChosenRow, CreatorStandingRow
from aerona.db.tables.divine import CreatorTabooRow, WorldAttentionRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.domain.enums.creator import CreatorPassion, CreatorSignKind, CreatorStance
from aerona.domain.enums.entity import MortalRole
from aerona.domain.enums.mind import ActKind
from aerona.engine.divine.creator import passion_sign, tend_attention, type_taboos
from aerona.engine.divine.creator_bonds import answer_petitions, mood_sign
from aerona.engine.gods.mood import MoodInputs, MoodState, compute_mood_update
from aerona.rules.registry import Rules
from tests.engine.society.factories import Realm, context, mortal, people


async def creator_of(realm: Realm, *passions: CreatorPassion) -> CreatorRow:
    creator = await CosmosRepository(realm.session).create_creator(
        CreatorDraft(name="Aeron", essence=500, mood_contentment=50, mood_anger=20, mood_interest=60, mood_loneliness=30)
    )
    creator.passions = list(passions)
    await realm.session.flush()
    return creator


async def test_a_creator_without_depth_takes_as_taboos_the_acts_that_offend_its_passions(realm: Realm) -> None:
    await creator_of(realm, CreatorPassion.MERCY)
    ctx = context(realm.session)
    assert await type_taboos(ctx) == 3
    taboos = set(await realm.session.scalars(select(CreatorTabooRow.act)))
    assert taboos == {ActKind.EXECUTION, ActKind.MUTILATION, ActKind.KILLING_CAPTIVE}
    assert await type_taboos(ctx) == 0


async def test_the_creator_s_own_signs_draw_its_eye_to_the_world_they_fall_on(realm: Realm) -> None:
    await creator_of(realm)
    ctx = context(realm.session)
    realm.session.add(WorldAttentionRow(world_id=realm.world.id, attention=10, watched=False, epoch=ctx.epoch, locked=[]))
    realm.session.add(IncidentRow(kind="gods.mood.grace", epoch=ctx.epoch, world_id=realm.world.id))
    await realm.session.flush()
    await tend_attention(ctx)
    row = await realm.session.get(WorldAttentionRow, realm.world.id)
    assert row is not None and row.attention >= 10 * 80 // 100 + ctx.rules.creator.world_attention_per_action


async def test_a_people_that_worships_the_creator_asks_for_a_covenant_and_is_offered_one(realm: Realm) -> None:
    creator = await creator_of(realm)
    folk = await people(realm, "Folk of the Rise")
    realm.session.add(CreatorStandingRow(people_entity_id=folk.id, stance=CreatorStance.WORSHIP, locked=[]))
    await realm.session.flush()
    rules = Rules()
    ctx = context(realm.session, replace(rules, creator_bonds=replace(rules.creator_bonds, petition_pct=100)))
    assert await answer_petitions(ctx, creator) == 1
    assert await realm.session.scalar(select(CovenantRow.id).where(CovenantRow.people_entity_id == folk.id)) is not None


async def test_a_sign_of_the_creator_s_passion_marks_a_mortal_of_fitting_calling(realm: Realm) -> None:
    creator = await creator_of(realm, CreatorPassion.KNOWLEDGE)
    sage = await mortal(realm, "Ilmar", role=MortalRole.SAGE)
    rules = Rules()
    ctx = context(
        realm.session,
        replace(rules, creator=replace(rules.creator, passion_sign_chance=100), creator_bonds=replace(rules.creator_bonds, mark_pct=100)),
    )
    assert await passion_sign(ctx, creator) is CreatorPassion.KNOWLEDGE
    assert await realm.session.get(CreatorChosenRow, sage.id) is not None


def test_every_passion_answers_the_mood_and_draws_the_creator_s_eye_without_any_act_of_the_player() -> None:
    rules = Rules()
    for passion in CreatorPassion:
        inputs = MoodInputs(
            wars=0,
            godless=2,
            communities=4,
            rebels=1,
            doom_clock=0,
            cult=3,
            new_life=2,
            actions=0,
            active_sons=2,
            unanswered_weight=0.0,
            passions=(passion,),
            works=2,
            discoveries=2,
            battles=1,
            killings=1,
        )
        update = compute_mood_update(rules, MoodState(contentment=50, anger=20, interest=0, loneliness=30), inputs)
        assert update.state.interest > 0, passion


async def test_the_creator_s_eye_roams_every_world_while_no_world_is_watched(realm: Realm) -> None:
    creator = await creator_of(realm)
    creator.mood_interest = 50
    ctx = context(realm.session)
    realm.session.add(WorldAttentionRow(world_id=realm.world.id, attention=0, watched=False, epoch=ctx.epoch, locked=[]))
    await realm.session.flush()
    await tend_attention(ctx)
    row = await realm.session.get(WorldAttentionRow, realm.world.id)
    assert row is not None and row.attention >= 50 * ctx.rules.creator.roaming_eye_pct // 100 - 1


async def test_a_sign_of_silence_marks_a_mortal_of_fitting_calling(realm: Realm) -> None:
    creator = await creator_of(realm, CreatorPassion.SILENCE)
    seer = await mortal(realm, "Ovath", role=MortalRole.SEER)
    rules = Rules()
    ctx = context(
        realm.session,
        replace(rules, creator=replace(rules.creator, passion_sign_chance=100), creator_bonds=replace(rules.creator_bonds, mark_pct=100)),
    )
    await passion_sign(ctx, creator)
    assert await realm.session.get(CreatorChosenRow, seer.id) is not None


async def test_an_interested_creator_sends_the_signs_its_feeling_leads_to_and_may_mark_a_people_chosen(realm: Realm) -> None:
    creator = await creator_of(realm, CreatorPassion.SILENCE)
    creator.mood_interest, creator.mood_anger, creator.mood_contentment, creator.mood_loneliness = 95, 0, 0, 0
    folk = await people(realm, "Ardun")
    rules = Rules()
    ctx = context(realm.session, replace(rules, creator_bonds=replace(rules.creator_bonds, mood_sign_pct=100)))
    sent = {await mood_sign(context(realm.session, ctx.rules, epoch=epoch), creator) for epoch in range(2, 14)}
    assert sent <= {CreatorSignKind.REVELATION, CreatorSignKind.OMEN, CreatorSignKind.MARK} and CreatorSignKind.MARK in sent
    assert await realm.session.get(CreatorChosenRow, folk.id) is not None
    told = list(await realm.session.scalars(select(IncidentRow.kind).where(IncidentRow.kind == "creator.sign_sent")))
    assert told
