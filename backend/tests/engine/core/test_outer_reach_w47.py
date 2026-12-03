from collections.abc import Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.core.total import total
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.outer_agency import OuterHeraldRow, OuterIncursionRow, OuterPactRow, OuterPlanRow, OuterRelationRow, OuterSealRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.outer import IncursionStage, OuterGoal, OuterPrice
from aerona.domain.enums.son import SonStatus
from aerona.domain.models.entity_stats import OuterBeingStats
from aerona.engine.divine.outer import found_outer_cult, outer_profile
from aerona.engine.divine.outer_agency import (
    FULFIL,
    choose_goal,
    cults_of,
    fulfil_enter,
    fulfil_worship,
    outer_agency,
    press_incursions,
    strike_bargain,
    tempt,
    ward_off,
)
from aerona.engine.primitives.queries import add_flag, connect
from aerona.engine.primitives.stats import set_stats, stat_or
from aerona.engine.recording.scope import phase_moment
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement
from tests.engine.core.test_minds_w44 import at

CULT_MEMBERS = 41
TOWNSFOLK = 3
CULT_FLOOR = 1


async def test_an_aim_to_be_worshipped_founds_a_cult_the_being_counts(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4)
    await settlement(session, "Oddmere", world, world.regions[0])
    being = await entity(session, "The Far Listener", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    plan = OuterPlanRow(outer_entity_id=being.id, goal=OuterGoal.BE_WORSHIPPED, started_epoch=ctx.epoch, locked=[])
    await fulfil_worship(ctx, being, plan)
    assert len(await cults_of(ctx, being.id)) == 1
    await fulfil_worship(ctx, being, plan)
    assert len(await cults_of(ctx, being.id)) == 1


async def test_a_member_of_an_outer_cult_strikes_a_pact_and_service_binds_a_herald(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"bargain_pct": 100})
    town = await settlement(session, "Oddmere", world, world.regions[0])
    being = await entity(session, "The Far Listener", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    cult = await found_outer_cult(ctx, town)
    await connect(session, cult.id, being.id, BondKind.WORSHIPS, ctx.epoch, description="serves")
    member = await mortal(session, "Wren", world, town.id)
    await connect(session, member.id, cult.id, BondKind.MEMBER_OF, ctx.epoch, description="sworn")
    assert await tempt(ctx, being) == 1
    assert await session.scalar(select(OuterPactRow.id).where(OuterPactRow.holder_node_id == member.id)) is not None
    servant = await mortal(session, "Ash", world, town.id)
    await strike_bargain(ctx, being, servant, OuterPrice.SERVICE)
    await session.flush()
    assert await session.scalar(select(OuterHeraldRow.outer_entity_id).where(OuterHeraldRow.herald_node_id == servant.id)) == being.id
    told = list(await session.scalars(select(IncidentRow.kind).where(IncidentRow.kind.in_(["outer.pact_struck", "outer.herald_bound"]))))
    assert sorted(told) == ["outer.herald_bound", "outer.pact_struck", "outer.pact_struck"]


async def test_an_aim_to_enter_opens_an_incursion_and_two_beings_take_a_stance(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4)
    first = await entity(session, "The Far Listener", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    second = await entity(session, "The Near Hunger", EntityType.OUTER_BEING, OuterBeingStats(size=30, interest=50, influence=30), world_id=world.world.id)
    await fulfil_enter(ctx, first, OuterPlanRow(outer_entity_id=first.id, goal=OuterGoal.ENTER, started_epoch=ctx.epoch, locked=[]))
    assert await session.scalar(select(OuterIncursionRow.id).where(OuterIncursionRow.outer_entity_id == first.id)) is not None
    await outer_agency(ctx)
    pair = (min(first.id, second.id), max(first.id, second.id))
    found = await session.scalars(select(OuterRelationRow))
    assert pair in {(min(row.outer_entity_id, row.other_entity_id), max(row.outer_entity_id, row.other_entity_id)) for row in found}


FILLS_A_LACK: Mapping[OuterGoal, bool] = total(
    OuterGoal,
    {
        OuterGoal.FEED: True,
        OuterGoal.OPEN_RIFT: True,
        OuterGoal.BE_WORSHIPPED: True,
        OuterGoal.UNMAKE_LAW: False,
        OuterGoal.GAIN_NAME: False,
        OuterGoal.ENTER: False,
    },
)


async def test_every_aim_that_fills_a_lack_is_not_chosen_again_once_fulfilled(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4)
    await settlement(session, "Oddmere", world, world.regions[0])
    being = await entity(session, "The Far Listener", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=60), world_id=world.world.id)
    profile = await outer_profile(ctx, being)
    profile.fed = 0
    chosen: list[OuterGoal] = []
    for _ in OuterGoal:
        goal, target = await choose_goal(ctx, being, profile)
        chosen.append(goal)
        if not FILLS_A_LACK[goal]:
            break
        await FULFIL[goal](ctx, being, OuterPlanRow(outer_entity_id=being.id, goal=goal, target_node_id=target, started_epoch=ctx.epoch, locked=[]))
        await session.flush()
        assert (await choose_goal(ctx, being, profile))[0] is not goal
    assert [goal for goal in chosen if FILLS_A_LACK[goal]] == [OuterGoal.FEED, OuterGoal.OPEN_RIFT, OuterGoal.BE_WORSHIPPED]
    assert not FILLS_A_LACK[chosen[-1]]


async def test_a_being_that_enters_again_presses_its_open_incursion_instead_of_opening_another(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4)
    being = await entity(session, "The Patient Weight", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    plan = OuterPlanRow(outer_entity_id=being.id, goal=OuterGoal.ENTER, started_epoch=ctx.epoch, locked=[])
    await fulfil_enter(ctx, being, plan)
    await fulfil_enter(ctx, being, plan)
    rows = list(await session.scalars(select(OuterIncursionRow).where(OuterIncursionRow.outer_entity_id == being.id)))
    assert len(rows) == 1 and rows[0].strength == min(100, 2 * ctx.rules.outer_beings.breach_strength)


async def test_a_manifestation_driven_back_by_a_warding_son_is_sealed_away_by_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"ward_push": 100})
    being = await entity(session, "The Pressing Dark", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    world.son.status, world.son.current_world_id, world.son.essence, world.son.rebel = SonStatus.ACTIVE, world.world.id, 100, False
    session.add(
        OuterIncursionRow(outer_entity_id=being.id, stage=IncursionStage.MANIFESTATION, strength=ctx.rules.outer_beings.manifest_at, started_epoch=3, locked=[])
    )
    await session.flush()
    await press_incursions(ctx)
    seal = await session.scalar(select(OuterSealRow).where(OuterSealRow.outer_entity_id == being.id))
    assert seal is not None and seal.sealer_node_id == world.son.id
    assert await session.scalar(select(IncidentRow.id).where(IncidentRow.kind == "outer.sealed")) is not None


async def test_some_members_of_a_large_outer_cult_strike_a_bargain_within_the_epoch(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4)
    town = await settlement(session, "Hushmere", world, world.regions[0])
    being = await entity(session, "The Quiet Want", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    cult = await found_outer_cult(ctx, town)
    await connect(session, cult.id, being.id, BondKind.WORSHIPS, ctx.epoch, description="serves")
    for index in range(CULT_MEMBERS):
        member = await mortal(session, f"Sworn {index}", world, town.id)
        await connect(session, member.id, cult.id, BondKind.MEMBER_OF, ctx.epoch, description="sworn")
    assert await tempt(ctx, being) >= CULT_FLOOR


async def test_the_townsfolk_of_an_outer_cult_bargain_in_the_measure_of_its_followers(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"bargain_pct": 100})
    town = await settlement(session, "Murmurford", world, world.regions[0])
    being = await entity(session, "The Listening Deep", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    cult = await found_outer_cult(ctx, town)
    set_stats(cult, followers=stat_or(town, "population", 0))
    await connect(session, cult.id, being.id, BondKind.WORSHIPS, ctx.epoch, description="serves")
    for index in range(TOWNSFOLK):
        await mortal(session, f"Townsfolk {index}", world, town.id)
    await session.flush()
    assert await tempt(ctx, being) == TOWNSFOLK


async def test_a_manifestation_driven_back_by_the_wizards_of_its_world_is_sealed_away_with_no_son_near(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"mortal_ward_pct": 100})
    being = await entity(session, "The Leaning Dark", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    world.son.status, world.son.current_world_id = SonStatus.ACTIVE, None
    wizards = [await mortal(session, f"Warder {index}", world, world.regions[0].id) for index in range(3)]
    for wizard in wizards:
        await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
    session.add(
        OuterIncursionRow(outer_entity_id=being.id, stage=IncursionStage.MANIFESTATION, strength=ctx.rules.outer_beings.manifest_at, started_epoch=3, locked=[])
    )
    await session.flush()
    for _ in range(ctx.rules.outer_beings.manifest_at // ctx.rules.outer_beings.mortal_ward_push + 1):
        await press_incursions(ctx)
    seal = await session.scalar(select(OuterSealRow).where(OuterSealRow.outer_entity_id == being.id))
    assert seal is not None and seal.sealer_node_id in {wizard.id for wizard in wizards}


async def test_many_cults_add_no_more_than_their_cap_so_wizards_still_drive_a_manifestation_back(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"mortal_ward_pct": 100})
    being = await entity(session, "The Patient Hush", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    world.son.status, world.son.current_world_id = SonStatus.ACTIVE, None
    for index in range(12):
        town = await settlement(session, f"Hushwick {index}", world, world.regions[0])
        cult = await found_outer_cult(ctx, town)
        await connect(session, cult.id, being.id, BondKind.WORSHIPS, ctx.epoch)
    wizards = [await mortal(session, f"Hushward {index}", world, world.regions[0].id) for index in range(3)]
    for wizard in wizards:
        await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
    table = ctx.rules.outer_beings
    session.add(OuterIncursionRow(outer_entity_id=being.id, stage=IncursionStage.MANIFESTATION, strength=table.manifest_at, started_epoch=3, locked=[]))
    await session.flush()
    net = 3 * table.mortal_ward_push - table.incursion_growth - table.cult_push_cap
    assert net > 0
    for _ in range(table.manifest_at // net + 2):
        await press_incursions(ctx)
    seal = await session.scalar(select(OuterSealRow).where(OuterSealRow.outer_entity_id == being.id))
    assert seal is not None


async def test_a_wizard_fated_to_die_later_in_the_age_still_stands_against_an_incursion(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"mortal_ward_pct": 100, "town_ward_push": 0})
    being = await entity(session, "The Waiting Hollow", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    world.son.status, world.son.current_world_id = SonStatus.ACTIVE, None
    fated = await mortal(session, "Late Warder", world, world.regions[0].id)
    gone = await mortal(session, "Early Warder", world, world.regions[0].id)
    for wizard in (fated, gone):
        await add_flag(session, wizard.id, EntityFlag.WIZARD, 0)
        wizard.status, wizard.end_epoch = EntityStatus.DEAD, ctx.epoch
    step = phase_moment(ctx.environment).year
    set_stats(fated, death_year=step + 10)
    set_stats(gone, death_year=step - 10)
    row = OuterIncursionRow(outer_entity_id=being.id, stage=IncursionStage.BREACH, strength=40, started_epoch=3, locked=[])
    session.add(row)
    await session.flush()
    pushed, wardens = await ward_off(ctx, row, world.world.id)
    assert wardens == [fated.id] and pushed == ctx.rules.outer_beings.mortal_ward_push


async def test_the_pious_towns_of_a_world_stand_against_an_incursion_on_it(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await at(session, 4, outer_beings={"mortal_ward_pct": 0, "town_ward_push": 10})
    being = await entity(session, "The Far Quiet", EntityType.OUTER_BEING, OuterBeingStats(size=40, interest=50, influence=30), world_id=world.world.id)
    world.son.status, world.son.current_world_id = SonStatus.ACTIVE, None
    devout = await settlement(session, "Hallowmere", world, world.regions[0], piety=80)
    lax = await settlement(session, "Idlecombe", world, world.regions[1], piety=0)
    row = OuterIncursionRow(outer_entity_id=being.id, stage=IncursionStage.BREACH, strength=40, started_epoch=3, locked=[])
    session.add(row)
    await session.flush()
    pushed, wardens = await ward_off(ctx, row, world.world.id)
    assert devout.id in wardens and lax.id not in wardens and pushed >= 8
