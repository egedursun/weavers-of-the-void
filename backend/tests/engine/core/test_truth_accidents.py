from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.concealment import HiddenTruthRow, PublicKnowledgeRow, TruthSeekerRow
from aerona.db.tables.polity import PolityProfileRow
from aerona.domain.enums.concealment import BreachCause, ConcealScope, HiddenTruthKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.models.entity_stats import PolityStats
from aerona.engine.concealment.kinds import by_accident
from aerona.engine.concealment.truths import breach, draw_seekers
from aerona.engine.primitives.manual import manual_context
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement, tuned_rules
from tests.engine.cosmos.factories import tick

EPOCHS = 50
KEPT_WELL = 65


async def test_a_well_kept_truth_still_slips_out_by_accident_over_the_epochs(session: AsyncSession) -> None:
    truth = HiddenTruthRow(id=1, strength=KEPT_WELL)
    slips = [by_accident(tick(session, Rules(), epoch=epoch), truth) for epoch in range(1, EPOCHS + 1)]
    assert any(slips) and not all(slips)


async def test_a_truth_about_a_realm_that_slips_out_is_rumoured_in_its_heart(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "truths")
    town = await settlement(session, "Hushmere", world, world.regions[0])
    realm = await entity(session, "The Hushed Crown", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(
        PolityProfileRow(polity_entity_id=realm.id, government=next(iter(GovernmentKind)), decision_rule=next(iter(DecisionRule)), core_entity_id=town.id)
    )
    truth = HiddenTruthRow(
        title="what the crown hid",
        description="",
        subject_node_id=realm.id,
        kind=HiddenTruthKind.EVENT,
        hidden_from=ConcealScope.EVERYONE,
        strength=60,
        by_oath=False,
        founded_epoch=1,
        tended_epoch=1,
        locked=[],
    )
    session.add(truth)
    await session.flush()
    await breach(ctx, truth, BreachCause.ACCIDENT)
    rumour = await session.scalar(select(PublicKnowledgeRow).where(PublicKnowledgeRow.truth_id == truth.id))
    assert rumour is not None and rumour.population_node_id == town.id


async def test_a_folk_that_hears_a_truth_rumoured_sends_one_of_its_own_to_seek_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "truths", rules=tuned_rules(concealment={"rumour_seek_chance": 100}))
    town = await settlement(session, "Earford", world, world.regions[0])
    asker = await mortal(session, "Pell Asker", world, town.id)
    truth = HiddenTruthRow(
        title="what was buried",
        description="",
        subject_node_id=town.id,
        kind=HiddenTruthKind.EVENT,
        hidden_from=ConcealScope.EVERYONE,
        strength=60,
        by_oath=False,
        founded_epoch=1,
        tended_epoch=1,
        locked=[],
    )
    session.add(truth)
    await session.flush()
    session.add(PublicKnowledgeRow(truth_id=truth.id, population_node_id=town.id, know_pct=100, believe_pct=50, locked=[]))
    await session.flush()
    await draw_seekers(ctx, truth)
    seeker = await session.scalar(select(TruthSeekerRow).where(TruthSeekerRow.truth_id == truth.id))
    assert seeker is not None and seeker.seeker_node_id == asker.id


async def test_a_rumour_few_have_heard_still_draws_a_seeker(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "truths", rules=tuned_rules(concealment={"rumour_seek_chance": 100}))
    town = await settlement(session, "Farwell", world, world.regions[0])
    asker = await mortal(session, "Ros Asker", world, town.id)
    truth = HiddenTruthRow(
        title="what was kept",
        description="",
        subject_node_id=town.id,
        kind=HiddenTruthKind.EVENT,
        hidden_from=ConcealScope.EVERYONE,
        strength=80,
        by_oath=False,
        founded_epoch=1,
        tended_epoch=1,
        locked=[],
    )
    session.add(truth)
    await session.flush()
    session.add(PublicKnowledgeRow(truth_id=truth.id, population_node_id=town.id, know_pct=5, believe_pct=10, locked=[]))
    await session.flush()
    await draw_seekers(ctx, truth)
    seeker = await session.scalar(select(TruthSeekerRow).where(TruthSeekerRow.truth_id == truth.id))
    assert seeker is not None and seeker.seeker_node_id == asker.id
