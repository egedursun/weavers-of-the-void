from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.agents.chronicle import EPOCH_CLOSE, ChroniclePhase, record_line
from aerona.catalog.incident_kinds.registry import INCIDENT_KINDS
from aerona.catalog.incident_kinds.sequence import RITE_YEARS
from aerona.db.record_context import RecordScope, scoped
from aerona.db.repositories.bonds import BondDraft, BondRepository
from aerona.db.repositories.cosmos import CosmosRepository
from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.gatherings import CollectionMemberRow, CollectionRow, GatheringRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.lore import ChronicleRow
from aerona.db.tables.mind import GriefRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.node import NodeBirthRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.chronicle import ChronicleKind
from aerona.domain.enums.demography import SexKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.epoch import EpochPhase
from aerona.domain.enums.gathering import CollectionKind, CollectionRole, GatheringKind, GatheringOutcome, GatheringStatus
from aerona.domain.enums.mind import GriefStage
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import LifeStage
from aerona.domain.enums.regime import ClientRole
from aerona.domain.models.calendar import epoch_end_year, epoch_start_year
from aerona.domain.models.entity_stats import MortalStats
from aerona.domain.models.moment import Moment
from aerona.engine.body.book import ensure_body
from aerona.engine.context import AgingState, TickContext
from aerona.engine.cycles.lineage import breeds
from aerona.engine.gatherings.hold import rite_floor, rites_already_kept
from aerona.engine.lifecycle.mortal_death import AgeTrack, age_at_death, death_moment, die
from aerona.engine.phases.births import bear_child
from aerona.engine.phases.mortals import mortal_aging, years_lived
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.maturity import life_years
from aerona.engine.primitives.stats import set_stats, stat, stat_or
from aerona.engine.recording.births import lived_since
from aerona.engine.recording.last_days import keep_deeds_before
from aerona.engine.recording.record import grown_floor, record
from aerona.engine.recording.rites import near_the_dead
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, entity, mortal, tuned_rules
from tests.engine.gods.factories import make_son

LIVED_BEFORE_END = 3
DEATH_DRAWS = 5
MADE_INTO_EPOCH = 40
WORN_AGE = 78
WORN_LIFESPAN = 80
AGE_SLACK = 2
LATE_AGE = 30
MISSED_YEARS = 4
LONG_LIFESPAN = 400

SLOW_START_AGE = 0
SLOW_YEARS = 80
SLOW_RATE = 0.5
GODS_LATE = 0.9
LATE_AGE = 16
LATE_LAG = 4
LATE_DIED_IN = 39


async def sexed(session: AsyncSession, name: str, world: CoreWorld, sex: SexKind) -> EntityRow:
    stats = MortalStats(hp=60, strength=40, agility=40, intellect=40, charisma=40, age=25, lifespan=70, sex=sex.value)
    return await entity(session, name, EntityType.MORTAL, stats, world_id=world.world.id, location_id=world.regions[0].id)


async def test_two_begetters_conceive_nothing_but_a_bearer_and_a_begetter_do(session: AsyncSession, world: CoreWorld) -> None:
    first = await sexed(session, "First Begetter", world, SexKind.BEGETTER)
    second = await sexed(session, "Second Begetter", world, SexKind.BEGETTER)
    bearer = await sexed(session, "The Bearer", world, SexKind.BEARER)
    assert not await breeds(session, first, second)
    assert await breeds(session, first, bearer)
    assert await breeds(session, bearer, second)


async def test_a_mortal_born_late_in_the_age_lives_only_the_years_left_of_it(ctx: TickContext, world: CoreWorld) -> None:
    child = await mortal(ctx.session, "Late Child", world, world.regions[0].id, age=0)
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    assert years_lived(ctx, child, end - 4) == 4
    assert years_lived(ctx, child, None) == ctx.rules.world_engine.first_epoch_years_son


async def test_a_child_is_born_before_anything_is_told_of_it(ctx: TickContext, world: CoreWorld) -> None:
    first = await sexed(ctx.session, "Blessed Begetter", world, SexKind.BEGETTER)
    first.creator_son_id = world.son.id
    second = await sexed(ctx.session, "Blessed Bearer", world, SexKind.BEARER)
    child = await bear_child(ctx, first, second)
    await ctx.session.flush()
    birth = await ctx.session.get(NodeBirthRow, child.id)
    assert birth is not None
    told = select(IncidentRow.kind, IncidentRow.year).join(IncidentParticipantRow, IncidentParticipantRow.incident_id == IncidentRow.id)
    rows = (await ctx.session.execute(told.where(IncidentParticipantRow.node_id == child.id))).all()
    assert rows
    assert all(year is not None and year >= birth.year for _, year in rows), rows
    assert ("births.child", birth.year) in rows


async def test_the_first_record_of_a_new_thing_dates_its_coming_into_being_a_grown_one_by_its_age(ctx: TickContext, world: CoreWorld) -> None:
    newcomer = await mortal(ctx.session, "Newcomer", world, world.regions[0].id)
    await record(ctx, "lifecycle.affairs_closed", roles={IncidentRole.SUBJECT: newcomer.id}, facts={"affairs": 1, "ties": 0})
    await ctx.session.flush()
    first = await ctx.session.scalar(
        select(IncidentRow)
        .join(IncidentParticipantRow, IncidentParticipantRow.incident_id == IncidentRow.id)
        .where(IncidentParticipantRow.node_id == newcomer.id)
    )
    birth = await ctx.session.get(NodeBirthRow, newcomer.id)
    assert first is not None and birth is not None and first.year is not None
    assert birth.year == max(0, first.year - (stat(newcomer, "age") or 0))


async def test_a_child_dead_in_its_birth_year_dies_at_no_age(ctx: TickContext, world: CoreWorld) -> None:
    child = await mortal(ctx.session, "Short Life", world, world.regions[0].id, age=6)
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    born = await record(ctx, "lifecycle.affairs_closed", roles={IncidentRole.SUBJECT: child.id}, facts={"affairs": 1, "ties": 0})
    ctx.session.add(IncidentParticipantRow(incident_id=born.incident_id, node_id=child.id, role=IncidentRole.CHILD, position=1))
    birth = await ctx.session.get(NodeBirthRow, child.id)
    assert birth is not None
    birth.year = end - 6
    await ctx.session.flush()
    after = in_phase(ctx, EpochPhase.ENGINE, AgingState(done=True))
    assert await age_at_death(after, child, end - 6) == 0
    assert await age_at_death(after, child, end - 3) == 3


def in_phase(ctx: TickContext, phase: EpochPhase, aging: AgingState | None = None) -> TickContext:
    return TickContext(replace(ctx.environment, phase=phase, aging=aging), ctx.session, ctx.phase)


async def test_one_who_dies_after_the_years_were_added_dies_at_the_age_reached_that_year(ctx: TickContext, world: CoreWorld) -> None:
    elder = await mortal(ctx.session, "Aged Elder", world, world.regions[0].id, age=70)
    elder.birth_epoch = ctx.epoch - 1
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    start = end - ctx.rules.time.years_per_epoch
    assert await age_at_death(in_phase(ctx, EpochPhase.ENGINE, AgingState(done=True)), elder, end - 20) == 50
    assert await age_at_death(in_phase(ctx, EpochPhase.FATE), elder, end - 5) == 65
    assert await age_at_death(in_phase(ctx, EpochPhase.ENGINE, AgingState()), elder, start + 10) == 80
    assert await age_at_death(in_phase(ctx, EpochPhase.GODS), elder, start + 4) == 74
    assert await age_at_death(ctx, elder, start + 4) == 70


async def test_deaths_of_old_age_spread_over_the_age_instead_of_its_last_year(ctx: TickContext, world: CoreWorld) -> None:
    years: set[int] = set()
    start = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - ctx.rules.time.years_per_epoch
    for index in range(12):
        elder = await mortal(ctx.session, f"Spent Elder {index}", world, world.regions[0].id, age=26)
        elder.birth_epoch = ctx.epoch - 1
        set_stats(elder, lifespan=30)
        await mortal_aging(in_phase(ctx, EpochPhase.ENGINE, AgingState()))
        if elder.status is EntityStatus.DEAD:
            died = stat_or(elder, "death_year", 0)
            years.add(died)
            assert stat_or(elder, "age", 0) == 26 + died - start
    assert len(years) > 1


async def test_a_death_given_a_year_happens_in_that_year(ctx: TickContext, world: CoreWorld) -> None:
    elder = await mortal(ctx.session, "Dated Elder", world, world.regions[0].id, age=60)
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    moment = await death_moment(ctx, elder, None, None, end - 30)
    assert moment.year == end - 30


async def test_a_wake_is_never_held_before_the_death_it_honours(ctx: TickContext, world: CoreWorld) -> None:
    host = await mortal(ctx.session, "Mourning Host", world, world.regions[0].id)
    honoured = await mortal(ctx.session, "The Mourned", world, world.regions[0].id, death_year=40)
    honoured.status, honoured.end_epoch = EntityStatus.DEAD, ctx.epoch
    row = GatheringRow(host_node_id=host.id, kind=GatheringKind.WAKE, status=GatheringStatus.PLANNED, honoured_node_id=honoured.id, epoch=ctx.epoch, locked=[])
    ctx.session.add(row)
    await ctx.session.flush()
    floor = await rite_floor(ctx, row)
    assert floor is not None
    assert floor.year >= 40


async def test_a_wedding_of_one_who_died_later_keeps_its_own_year(ctx: TickContext, world: CoreWorld) -> None:
    host = await mortal(ctx.session, "Wedding Host", world, world.regions[0].id)
    honoured = await mortal(ctx.session, "Wed Then Gone", world, world.regions[0].id, death_year=40)
    honoured.status, honoured.end_epoch = EntityStatus.DEAD, ctx.epoch
    row = GatheringRow(
        host_node_id=host.id, kind=GatheringKind.WEDDING, status=GatheringStatus.PLANNED, honoured_node_id=honoured.id, epoch=ctx.epoch, locked=[]
    )
    ctx.session.add(row)
    await ctx.session.flush()
    floor = await rite_floor(ctx, row)
    assert floor is None or floor.year < 40


async def test_the_fate_judgment_is_told_at_the_close_of_the_age(session: AsyncSession, world: CoreWorld) -> None:
    rules = Rules()
    await record_line(
        session,
        rules,
        "fate.reward",
        roles={IncidentRole.BENEFICIARY: world.son.id},
        facts={"fame": 3, "xp": 3, "detail": "."},
        kind=ChronicleKind.FATE,
        son_id=world.son.id,
        progress=EPOCH_CLOSE,
    )
    line = await session.scalar(select(ChronicleRow).where(ChronicleRow.template_key == "fate.reward"))
    assert line is not None
    assert line.year == epoch_end_year(world.cosmos.epoch, rules.time.years_per_epoch) - 1


async def test_a_child_who_grows_up_over_the_age_is_no_longer_a_child_once_aged(ctx: TickContext, world: CoreWorld) -> None:
    grower = await mortal(ctx.session, "Quick Grower", world, world.regions[0].id, age=5)
    grower.birth_epoch = ctx.epoch - 1
    set_stats(grower, lifespan=300)
    profile = await ctx.session.get(MortalProfileRow, grower.id)
    if profile is None:
        profile = MortalProfileRow(entity_id=grower.id)
        ctx.session.add(profile)
    profile.life_stage = LifeStage.CHILD
    await ctx.session.flush()
    await mortal_aging(in_phase(ctx, EpochPhase.ENGINE, AgingState()))
    assert stat_or(grower, "age", 0) == 5 + ctx.rules.time.years_per_epoch
    assert profile.life_stage is not LifeStage.CHILD


async def test_one_who_grieved_a_death_of_the_age_dies_no_earlier_than_it(ctx: TickContext, world: CoreWorld) -> None:
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    mourner = await mortal(ctx.session, "Grieving Kin", world, world.regions[0].id, age=60)
    lost = await mortal(ctx.session, "Lost Kin", world, world.regions[0].id, age=60)
    lost.status, lost.end_epoch = EntityStatus.DEAD, ctx.epoch
    set_stats(lost, death_year=end - 10)
    ctx.session.add(
        GriefRow(
            mourner_node_id=mourner.id,
            deceased_node_id=lost.id,
            stage=GriefStage.SHOCK,
            strength=50,
            started_epoch=ctx.epoch,
            stage_epoch=ctx.epoch,
            length_epochs=1,
        )
    )
    await ctx.session.flush()
    moment = await death_moment(ctx, mourner, None, None, end - 30)
    assert moment.year == end - 10


async def test_a_mourning_joins_only_the_rites_of_its_own_dead(ctx: TickContext, world: CoreWorld) -> None:
    first = await mortal(ctx.session, "First Mourned", world, world.regions[0].id, death_year=40)
    second = await mortal(ctx.session, "Second Mourned", world, world.regions[0].id, death_year=41)
    funeral = CollectionRow(kind=CollectionKind.FUNERAL, name="Funeral of First Mourned", start_epoch=ctx.epoch, locked=[])
    ctx.session.add(funeral)
    await ctx.session.flush()
    ctx.session.add_all(
        [
            CollectionMemberRow(collection_id=funeral.id, node_id=first.id, role=CollectionRole.VICTIM),
            CollectionMemberRow(collection_id=funeral.id, node_id=second.id, role=CollectionRole.GUEST),
        ]
    )
    rites = [
        GatheringRow(
            host_node_id=world.regions[0].id, kind=GatheringKind.MOURNING, status=GatheringStatus.PLANNED, honoured_node_id=node.id, epoch=ctx.epoch, locked=[]
        )
        for node in (first, second)
    ]
    ctx.session.add_all(rites)
    await ctx.session.flush()
    assert await rites_already_kept(ctx, rites[0]) is funeral
    assert await rites_already_kept(ctx, rites[1]) is None


async def test_a_mortal_never_dies_before_a_change_it_lived_through_this_epoch(ctx: TickContext, world: CoreWorld) -> None:
    elder = await mortal(ctx.session, "Late Changed Elder", world, world.regions[0].id, age=60)
    lived = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - LIVED_BEFORE_END
    with scoped(RecordScope(key="test.lived", epoch=ctx.epoch, moment=Moment(lived))):
        set_stats(elder, charisma=(stat(elder, "charisma") or 0) + 1)
        await ctx.session.flush()
    for _ in range(DEATH_DRAWS):
        moment = await death_moment(ctx, elder, None, None, None)
        assert moment.year >= lived


async def test_a_change_not_yet_written_still_keeps_the_death_after_it(ctx: TickContext, world: CoreWorld) -> None:
    elder = await mortal(ctx.session, "Bleeding Elder", world, world.regions[0].id, age=60)
    body = await ensure_body(ctx.session, ctx.rules, elder, ctx.epoch)
    await ctx.session.flush()
    lived = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - LIVED_BEFORE_END
    with scoped(RecordScope(key="test.lived", epoch=ctx.epoch, moment=Moment(lived))):
        body.blood -= 1
    for _ in range(DEATH_DRAWS):
        moment = await death_moment(ctx, elder, None, None, None)
        assert moment.year >= lived


async def test_what_a_death_writes_of_the_dead_is_dated_at_the_death(ctx: TickContext, world: CoreWorld) -> None:
    elder = await mortal(ctx.session, "Early Dead Elder", world, world.regions[0].id, age=60)
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    late = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - LIVED_BEFORE_END
    with scoped(RecordScope(key="test.late_step", epoch=ctx.epoch, moment=Moment(late))):
        result = await die(ctx, elder, year=start + LIVED_BEFORE_END)
        await ctx.session.flush()
    assert result is not None
    died = stat(elder, "death_year")
    assert died == start + LIVED_BEFORE_END
    years = set(
        await ctx.session.scalars(
            select(StateChangeRow.year).where(StateChangeRow.node_id == elder.id, StateChangeRow.field.in_(["stats", "status", "end_epoch"]))
        )
    )
    assert years == {died}


async def test_a_mortal_made_too_old_and_rejuvenated_is_born_as_much_later_as_it_was_made_younger(ctx: TickContext, world: CoreWorld) -> None:
    start = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - ctx.rules.time.years_per_epoch
    made_at = start + MADE_INTO_EPOCH
    worn = await mortal(ctx.session, "Made Worn", world, world.regions[0].id, age=WORN_AGE)
    worn.birth_epoch = ctx.epoch
    set_stats(worn, lifespan=WORN_LIFESPAN)
    birth = await ctx.session.get(NodeBirthRow, worn.id)
    if birth is None:
        birth = NodeBirthRow(node_id=worn.id, year=made_at - WORN_AGE, season=None, day=None, hour=None, locked=[])
        ctx.session.add(birth)
    birth.year = made_at - WORN_AGE
    await ctx.session.flush()
    await mortal_aging(in_phase(ctx, EpochPhase.ENGINE, AgingState()))
    if worn.status is EntityStatus.DEAD:
        return
    young = stat_or(worn, "age", 0)
    assert young < WORN_AGE
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - 1
    assert abs((end - birth.year) - young) <= AGE_SLACK


async def test_a_newcomer_who_came_after_last_epochs_aging_is_aged_for_the_years_it_missed(ctx: TickContext, world: CoreWorld) -> None:
    years = ctx.rules.time.years_per_epoch
    start = epoch_end_year(ctx.epoch, years) - years
    late = await mortal(ctx.session, "Late Promoted", world, world.regions[0].id, age=LATE_AGE)
    late.birth_epoch = ctx.epoch - 1
    set_stats(late, lifespan=LONG_LIFESPAN)
    birth = await ctx.session.get(NodeBirthRow, late.id)
    if birth is None:
        birth = NodeBirthRow(node_id=late.id, year=0, season=None, day=None, hour=None, locked=[])
        ctx.session.add(birth)
    birth.year = start - 1 - LATE_AGE - MISSED_YEARS
    await ctx.session.flush()
    await mortal_aging(in_phase(ctx, EpochPhase.ENGINE, AgingState()))
    assert late.status is not EntityStatus.DEAD
    assert stat_or(late, "age", 0) == LATE_AGE + MISSED_YEARS + years


async def test_one_who_aged_slower_than_the_years_dies_told_by_both_their_years_and_their_bodily_age(ctx: TickContext, world: CoreWorld) -> None:
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    slow = await mortal(ctx.session, "Slow Ager", world, world.regions[0].id, age=SLOW_START_AGE)
    ctx.session.add(NodeBirthRow(node_id=slow.id, year=end - SLOW_YEARS, season=None, day=None, hour=None, locked=[]))
    await ctx.session.flush()
    await die(ctx, slow, natural=True, year=end, track=AgeTrack(SLOW_START_AGE, end - SLOW_YEARS, SLOW_RATE))
    told = await ctx.session.scalar(
        select(ChronicleRow.text)
        .join(IncidentRow, IncidentRow.chronicle_id == ChronicleRow.id)
        .join(IncidentParticipantRow, IncidentParticipantRow.incident_id == IncidentRow.id)
        .where(IncidentRow.kind.like("mortal.death.%"), IncidentParticipantRow.node_id == slow.id)
    )
    bodily = SLOW_START_AGE + round(SLOW_YEARS * SLOW_RATE)
    assert told == f"Slow Ager died {SLOW_YEARS} years after their birth, at a bodily age of {bodily}."


async def test_a_birth_among_the_gods_is_told_in_the_gods_turn_of_the_age(session: AsyncSession, world: CoreWorld) -> None:
    rules = Rules()
    child = await make_son(session, "Late Child God", world.world.id)
    await record_line(
        session,
        rules,
        "son.born",
        roles={IncidentRole.PARENT: [world.son.id], IncidentRole.CHILD: child.id},
        facts={"label": "Late Child God"},
        phase=ChroniclePhase.GODS,
        kind=ChronicleKind.BIRTH,
        son_id=world.son.id,
        progress=GODS_LATE,
    )
    told = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "son.born").order_by(IncidentRow.id.desc()))
    cosmos = await CosmosRepository(session).require_cosmos()
    start = epoch_start_year(cosmos.epoch, rules.time.years_per_epoch)
    assert told is not None and told.year is not None and start <= told.year < start + rules.epoch_flow.year_gods


async def test_one_who_came_late_in_the_last_age_and_dies_before_this_age_ages_them_dies_at_their_true_age(ctx: TickContext, world: CoreWorld) -> None:
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    late = await mortal(ctx.session, "Late Comer", world, world.regions[0].id, age=LATE_AGE)
    late.birth_epoch = ctx.epoch - 1
    ctx.session.add(NodeBirthRow(node_id=late.id, year=start - LATE_LAG - LATE_AGE, season=None, day=None, hour=None, locked=[]))
    await ctx.session.flush()
    before = in_phase(ctx, EpochPhase.ENGINE, AgingState(done=False))
    died = start + LATE_DIED_IN
    assert await age_at_death(before, late, died) == died - (start - LATE_LAG - LATE_AGE)


async def test_two_wakes_of_one_host_name_whom_each_mourns(ctx: TickContext, world: CoreWorld) -> None:
    host = await mortal(ctx.session, "Twice Bereaved", world, world.regions[0].id)
    first = await mortal(ctx.session, "Elder Lost", world, world.regions[0].id)
    second = await mortal(ctx.session, "Younger Lost", world, world.regions[0].id)
    told = [
        (
            await record(
                ctx,
                "gathering.wake",
                roles={IncidentRole.HOST: host.id, IncidentRole.SUBJECT: [mourned.id]},
                facts={"gathering": GatheringKind.WAKE, "guests": 7, "outcome": next(iter(GatheringOutcome)), "cost": 0, "food": 0, "prestige": 0},
            )
        ).text
        for mourned in (first, second)
    ]
    assert told[0] != told[1] and "Elder Lost" in told[0] and "Younger Lost" in told[1]


def test_one_made_grown_in_the_first_years_of_the_world_is_never_born_before_it() -> None:
    elder = EntityRow(id=1, entity_type=EntityType.MORTAL, stats=MortalStats(age=41))
    assert lived_since(elder, Moment(34)).year == 0
    assert lived_since(elder, Moment(90)).year == 49


async def test_a_deed_of_one_grown_within_the_epoch_is_dated_after_it_came_of_age(ctx: TickContext, world: CoreWorld) -> None:
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    patron = await mortal(ctx.session, "Late Patron", world, world.regions[0].id, age=40)
    client = await mortal(ctx.session, "Old Client", world, world.regions[0].id, age=60)
    ctx.session.add(NodeBirthRow(node_id=patron.id, year=start + 2, locked=[]))
    await ctx.session.flush()
    young = await mortal(ctx.session, "Young Client", world, world.regions[0].id, age=40)
    ctx.session.add(NodeBirthRow(node_id=young.id, year=start + 2, locked=[]))
    await ctx.session.flush()
    for patron_id, client_id in ((patron.id, client.id), (client.id, young.id)):
        for _ in range(12):
            made = await record(
                ctx, "patronage.bound", roles={IncidentRole.PATRON: patron_id, IncidentRole.ACTOR: client_id}, facts={"role": ClientRole.OFFICIAL}
            )
            incident = await ctx.session.get(IncidentRow, made.incident_id)
            assert incident is not None and incident.year is not None
            assert incident.year >= start + 2 + ctx.rules.succession.regency_age


async def test_a_rite_for_one_dead_before_the_epoch_is_kept_in_its_first_years(ctx: TickContext, world: CoreWorld) -> None:
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    dead = await mortal(ctx.session, "Long Gone", world, world.regions[0].id, age=50)
    set_stats(dead, death_year=start - 30)
    dead.status, dead.end_epoch = EntityStatus.DEAD, ctx.epoch - 1
    await ctx.session.flush()
    moment = await near_the_dead(ctx, "gathering.wake", [dead.id], Moment(start + 40), None)
    assert start <= moment.year <= start + RITE_YEARS


async def test_a_deed_moved_before_a_death_stays_after_the_doer_was_made(ctx: TickContext, world: CoreWorld) -> None:
    start = epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    patron = await mortal(ctx.session, "Seated Patron", world, world.regions[0].id, age=50)
    with scoped(RecordScope(key="phase.polity_cycles", epoch=ctx.epoch, moment=Moment(start + MADE_INTO_EPOCH))):
        officer = await mortal(ctx.session, "Made Officer", world, world.regions[0].id, age=27)
        await ctx.session.flush()
    made = await record(
        ctx,
        "patronage.bound",
        roles={IncidentRole.PATRON: patron.id, IncidentRole.ACTOR: officer.id},
        facts={"role": ClientRole.OFFICIAL},
        at_moment=Moment(start + MADE_INTO_EPOCH + LATE_LAG + 2),
    )
    await keep_deeds_before(ctx, officer.id, Moment(start + MADE_INTO_EPOCH + LATE_LAG))
    incident = await ctx.session.get(IncidentRow, made.incident_id)
    assert incident is not None and incident.year is not None
    assert start + MADE_INTO_EPOCH < incident.year < start + MADE_INTO_EPOCH + LATE_LAG


async def test_a_parent_s_close_companion_living_near_stands_as_godparent_at_the_birth(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "births", rules=tuned_rules(world_effects={"godparent_pct": 100}))
    first = await sexed(session, "Begetter Rook", world, SexKind.BEGETTER)
    second = await sexed(session, "Bearer Wren", world, SexKind.BEARER)
    friend = await sexed(session, "Companion Tay", world, SexKind.BEARER)
    await BondRepository(session).connect(BondDraft(first.id, friend.id, BondKind.COMPANION, 0))
    await session.flush()
    child = await bear_child(ctx, first, second)
    assert await BondRepository(session).exists_between(friend.id, child.id, BondKind.GODPARENT_OF)


async def test_one_who_comes_of_age_only_after_the_epoch_pushes_no_deed_past_its_end(ctx: TickContext, world: CoreWorld) -> None:
    youth = await mortal(ctx.session, "Late Grower", world, world.regions[0].id, age=0)
    end = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch)
    birth = await ctx.session.get(NodeBirthRow, youth.id)
    if birth is None:
        birth = NodeBirthRow(node_id=youth.id, year=0)
        ctx.session.add(birth)
    birth.year = end - life_years(ctx.rules, youth, ctx.rules.succession.regency_age)
    await ctx.session.flush()
    assert await grown_floor(ctx, INCIDENT_KINDS["heroes.companions"], [(youth.id, IncidentRole.ACTOR)]) is None
