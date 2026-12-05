import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.core.errors import ValidationFailedError
from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.repositories.entities import EntityRepository
from aerona.db.tables.crafts import IncorporealRightRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.households import HouseholdMemberRow, HouseholdRow
from aerona.db.tables.mind import IdeaRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.polity import HouseMemberRow, OfficeRow
from aerona.db.tables.regime import PatronageTieRow
from aerona.db.write_guard import ENDED_REFUSALS
from aerona.domain.enums.crafts import RightKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.genetics import HouseholdRole
from aerona.domain.enums.mind import IdeaKind, IdeaSource, IdeaState
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import LifeStage
from aerona.domain.enums.polity import OfficeKind
from aerona.domain.enums.regime import ClientRole
from aerona.domain.models.entity_stats import HouseStats, PolityStats
from aerona.engine.context import TickContext
from aerona.engine.crafts.rights import house_of
from aerona.engine.interconnect.ended import RESTORED_COUNTER
from aerona.engine.interconnect.guards import run_guarded
from aerona.engine.lifecycle.mortal_death import die
from aerona.engine.phase import Phase
from aerona.engine.primitives.manual import manual_context
from aerona.engine.recording.record import record
from tests.engine.core.factories import CoreWorld, entity, mortal


async def test_a_step_cannot_change_the_profile_of_one_who_ended_in_an_earlier_age_but_their_renown_lives_on(session: AsyncSession, world: CoreWorld) -> None:
    cosmos = await CosmosRepository(session).require_cosmos()
    cosmos.epoch = 3
    gone = await mortal(session, "Long Gone", world, None)
    gone.status, gone.end_epoch = EntityStatus.DEAD, 1
    session.add(MortalProfileRow(entity_id=gone.id, life_stage=LifeStage.ADULT, stress=10, renown=10))
    await session.flush()
    ctx = await manual_context(session, "ended_probe")

    async def stir(step: TickContext) -> None:
        profile = await step.session.get(MortalProfileRow, gone.id)
        assert profile is not None
        profile.stress, profile.renown = 60, 30

    await run_guarded(Phase("ended_probe_step", stir), TickContext(ctx.environment, session, "ended_probe_step"))
    profile = await session.get(MortalProfileRow, gone.id)
    assert profile is not None and profile.stress == 10 and profile.renown == 30
    assert ctx.environment.stats.counters[f"ended_probe_step.{RESTORED_COUNTER}.mortal_profiles.stress"] == 1


async def test_an_ending_step_may_settle_the_affairs_of_the_ended(session: AsyncSession, world: CoreWorld) -> None:
    cosmos = await CosmosRepository(session).require_cosmos()
    cosmos.epoch = 3
    gone = await mortal(session, "Settled", world, None)
    gone.status, gone.end_epoch = EntityStatus.DEAD, 1
    session.add(MortalProfileRow(entity_id=gone.id, life_stage=LifeStage.ADULT, stress=10))
    await session.flush()
    ctx = await manual_context(session, "ended_probe")

    async def settle(step: TickContext) -> None:
        profile = await step.session.get(MortalProfileRow, gone.id)
        assert profile is not None
        profile.stress = 0

    await run_guarded(Phase("affairs_of_the_ended", settle), TickContext(ctx.environment, session, "affairs_of_the_ended"))
    profile = await session.get(MortalProfileRow, gone.id)
    assert profile is not None and profile.stress == 0


async def dead_at_once(step: TickContext, node: EntityRow) -> None:
    await EntityRepository(step.session).set_status(node, EntityStatus.DEAD, step.epoch)


@pytest.mark.ended_write_expected
async def test_one_who_dies_in_this_age_is_guarded_from_the_next_write_on(session: AsyncSession, world: CoreWorld) -> None:
    patron = await mortal(session, "Ardel", world, None)
    client = await mortal(session, "Bessa", world, None)
    tie = PatronageTieRow(patron_node_id=patron.id, client_entity_id=client.id, role=ClientRole.RETAINER, strength=40, since_epoch=1, locked=[])
    session.add(tie)
    await session.flush()
    ctx = await manual_context(session, "ended_probe")

    async def step(inner: TickContext) -> None:
        await dead_at_once(inner, patron)
        tie.strength = 80
        inner.session.add(IncorporealRightRow(holder_node_id=patron.id, kind=RightKind.STORY, name="A Song Kept", since_epoch=inner.epoch, locked=[]))

    await run_guarded(Phase("ended_probe_step", step), TickContext(ctx.environment, session, "ended_probe_step"))
    assert tie.strength == 40
    assert await session.scalar(select(IncorporealRightRow).where(IncorporealRightRow.holder_node_id == patron.id)) is None
    refused = ENDED_REFUSALS.get()
    assert refused is not None and any("patronage_ties" in what for what in refused) and any("incorporeal_rights" in what for what in refused)


@pytest.mark.ended_write_expected
async def test_a_happening_never_tells_the_ended_acting(session: AsyncSession, world: CoreWorld) -> None:
    gone = await mortal(session, "Corvin", world, None)
    ctx = await manual_context(session, "ended_probe")
    refused: list[str] = []

    async def step(inner: TickContext) -> None:
        await dead_at_once(inner, gone)
        try:
            await record(
                inner,
                "council.task",
                roles={IncidentRole.AUTHORITY: world.world.id, IncidentRole.ACTOR: gone.id},
                facts={"office": "ruler", "task": "promote_trade"},
            )
        except ValidationFailedError as error:
            refused.append(str(error))

    await run_guarded(Phase("ended_probe_step", step), TickContext(ctx.environment, session, "ended_probe_step"))
    assert refused


async def test_a_right_to_the_work_of_the_dead_goes_to_their_living_house_or_to_no_one(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "trades")
    alone = await mortal(session, "Dovi", world, None)
    housed = await mortal(session, "Ezra", world, None)
    living = await mortal(session, "Fenn", world, None)
    house = await entity(session, "House of Ezra", EntityType.HOUSE, HouseStats(), world_id=world.world.id)
    session.add(HouseMemberRow(house_entity_id=house.id, mortal_entity_id=housed.id))
    await session.flush()
    for gone in (alone, housed):
        await EntityRepository(session).set_status(gone, EntityStatus.DEAD, ctx.epoch)
    assert await house_of(ctx, alone.id) is None
    assert await house_of(ctx, housed.id) == house.id
    assert await house_of(ctx, living.id) == living.id


async def test_a_death_settles_at_once_what_only_the_living_hold(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "after_death")
    holder = await mortal(session, "Gale", world, None)
    other = await mortal(session, "Hask", world, None)
    realm = await entity(session, "Realm of Gale", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    office = OfficeRow(polity_entity_id=realm.id, kind=OfficeKind.CHANCELLOR, holder_entity_id=holder.id, powers=[])
    household = HouseholdRow(name="Gale's hearth", head_node_id=other.id, locked=[])
    session.add_all([office, household])
    await session.flush()
    session.add(HouseholdMemberRow(member_node_id=holder.id, household_id=household.id, role=HouseholdRole.DEPENDENT))
    session.add(PatronageTieRow(patron_node_id=other.id, client_entity_id=holder.id, role=ClientRole.RETAINER, strength=40, since_epoch=1, locked=[]))
    idea = IdeaRow(holder_node_id=holder.id, idea=IdeaKind.RATIONALISM, source=IdeaSource.IDEOLOGY, state=IdeaState.INCUBATING, started_epoch=1)
    session.add(idea)
    await session.flush()
    await die(ctx, holder, natural=True)
    assert office.holder_entity_id is None
    assert await session.get(HouseholdMemberRow, holder.id) is None
    assert await session.scalar(select(PatronageTieRow).where(PatronageTieRow.client_entity_id == holder.id)) is None
    assert idea.state is IdeaState.LAPSED
