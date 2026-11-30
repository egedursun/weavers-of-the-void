from collections.abc import Callable, Coroutine
from typing import Any, cast

import pytest
from sqlalchemy import func, select

from aerona.agents.ports import bus_publisher
from aerona.agents.runtime import AgentRuntime
from aerona.core.errors import ValidationFailedError
from aerona.db.fixups import BORN_CURRENT, settle
from aerona.db.record_context import PHASE_FAMILY
from aerona.db.repositories.cosmos import snapshot_rules
from aerona.db.session import Database
from aerona.db.tables.celestial import StarRow
from aerona.db.tables.cosmography import ClusterRow, DimensionRow, GalaxyRow
from aerona.db.tables.cosmos import CosmosRow
from aerona.db.tables.entities import CreationVerdictRow
from aerona.db.tables.epochs import EpochEnginePhaseRow, EpochRunRow, EpochStepRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.domain.enums.epoch import EngineStage, EpochPhase, EpochStepKind, EpochStepStatus
from aerona.domain.enums.job import JobKind
from aerona.domain.enums.world import FateMode
from aerona.engine.context import TickContext, phase_window
from aerona.engine.phase import Phase
from aerona.epoch import orchestrator
from aerona.epoch.context import EpochContext
from aerona.epoch.eta import estimate
from aerona.epoch.orchestrator import EPOCHS_KEY, MOST_EPOCHS_IN_A_RUN, EpochOrchestrator
from aerona.epoch.phases import engine_tick as engine_tick_module
from aerona.epoch.ports import EpochHooks
from aerona.epoch.resume import half_epoch
from aerona.events.bus import EventBus
from aerona.events.kinds import EventKind
from aerona.jobs.context import JobContext
from aerona.jobs.manager import JobManager
from aerona.rules.registry import Rules
from aerona.rules.snapshot import with_value
from tests.agents.fakes import FakeModel
from tests.agents.world import AgentWorld

MIN_STEP_YEARS = 5


async def cosmos_epoch(database: Database) -> int:
    async with database.read() as session:
        return (await session.scalars(select(CosmosRow))).one().epoch


async def test_engine_only_epochs_run_end_to_end(database: Database, bus: EventBus, world: AgentWorld, rules: Rules) -> None:
    backups: list[str] = []

    async def backup(label: str) -> str:
        backups.append(label)
        return f"{label}.db"

    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False), publish=bus_publisher(bus))
    orchestrator = EpochOrchestrator(runtime, hooks=EpochHooks(backup=backup))
    first = await orchestrator.run()
    second = await orchestrator.run()
    assert (first.epoch, second.epoch) == (1, 2)
    assert await cosmos_epoch(database) == 3
    assert backups == ["epoch1", "epoch2"]
    async with database.read() as session:
        runs = list(await session.scalars(select(EpochRunRow).order_by(EpochRunRow.epoch)))
        cosmos = (await session.scalars(select(CosmosRow))).one()
        steps = {row.step: row.status for row in await session.scalars(select(EpochStepRow).where(EpochStepRow.epoch == 1))}
        engine_phases = int(await session.scalar(select(func.count()).select_from(EpochEnginePhaseRow).where(EpochEnginePhaseRow.epoch == 1)) or 0)
        assert await half_epoch(session) is None
        eta = await estimate(session, rules)
    assert all(run.finished for run in runs)
    assert cosmos.fate_debt_epoch == 1
    assert steps[EpochStepKind.FATE_JUDGMENT] is EpochStepStatus.DONE
    assert steps[EpochStepKind.CHRONICLE] is EpochStepStatus.SKIPPED
    assert engine_phases > 10
    assert eta.samples == 2
    kinds = [event.kind for event in bus.replay_after(0)]
    assert kinds.count(EventKind.EPOCH_FINISHED) == 2
    assert EventKind.ENGINE_PHASE in kinds


async def test_fate_off_records_unjudged_without_llm(database: Database, world: AgentWorld) -> None:
    async with database.write() as session:
        (await session.scalars(select(CosmosRow))).one().fate_mode = FateMode.OFF
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    await EpochOrchestrator(runtime).run()
    async with database.read() as session:
        verdict = await session.get(CreationVerdictRow, world.creation.id)
    assert verdict is not None and verdict.verdict.value == "unjudged"


async def test_distribution_hook_runs_on_fresh_epochs(database: Database, world: AgentWorld) -> None:
    calls: list[int] = []

    async def distribute() -> int:
        calls.append(1)
        return 0

    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    await EpochOrchestrator(runtime, hooks=EpochHooks(distribute=distribute)).run()
    assert calls == [1]


async def test_post_transition_phases_run_and_switches_are_honoured(database: Database, world: AgentWorld, rules: Rules) -> None:
    async with database.write() as session:
        cosmos = (await session.scalars(select(CosmosRow))).one()
        cosmos.rules_snapshot = snapshot_rules(with_value(with_value(rules, "engine_phases", "reputation", 0), "engine_phases", "trade_income", 0))
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    await EpochOrchestrator(runtime).run()
    async with database.read() as session:
        rows = list(await session.scalars(select(EpochEnginePhaseRow).where(EpochEnginePhaseRow.epoch == 1)))
    by_stage: dict[EngineStage, set[str]] = {}
    for row in rows:
        by_stage.setdefault(row.stage, set()).add(row.phase)
    assert {"creator_mood", "god_power", "goals"} <= by_stage[EngineStage.AFTER_TRANSITION]
    assert "reputation" not in by_stage[EngineStage.AFTER_TRANSITION]
    assert "trade_income" not in by_stage[EngineStage.TICK]
    assert "advance_epoch" in by_stage[EngineStage.TRANSITION]


async def test_after_tick_hook_runs_right_after_the_engine_tick(database: Database, world: AgentWorld) -> None:
    calls: list[tuple[int, int]] = []

    async def after_tick(epoch: int, since_id: int) -> None:
        async with database.read() as session:
            run = (await session.scalars(select(EpochRunRow).where(EpochRunRow.epoch == epoch))).one()
        assert not run.finished
        calls.append((epoch, since_id))

    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    await EpochOrchestrator(runtime, hooks=EpochHooks(after_tick=after_tick)).run()
    assert [epoch for epoch, _ in calls] == [1]


async def test_an_epoch_run_spreads_its_engine_steps_over_the_years_in_step_order(database: Database, world: AgentWorld) -> None:
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    await EpochOrchestrator(runtime, hooks=EpochHooks()).run()
    engine = phase_window(Rules(), EpochPhase.ENGINE)
    async with database.read() as session:
        steps = select(IncidentRow.year).where(
            IncidentRow.epoch == 1, IncidentRow.kind.like(f"{PHASE_FAMILY}.%"), IncidentRow.year >= engine.start, IncidentRow.year < engine.end
        )
        years = [year for year in await session.scalars(steps.order_by(IncidentRow.id)) if year is not None]
    assert years == sorted(years)
    assert len(set(years)) >= min(MIN_STEP_YEARS, engine.end - engine.start)


@pytest.mark.engine_step_failure_expected
async def test_a_broken_body_step_is_skipped_and_named_while_the_epoch_completes(
    database: Database, bus: EventBus, world: AgentWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[int] = []

    async def broken(ctx: TickContext) -> None:
        raise RuntimeError("a step that always breaks")

    async def sound(ctx: TickContext) -> None:
        ran.append(ctx.epoch)

    monkeypatch.setattr(engine_tick_module, "TICK_ORDER", (Phase("broken_step", broken), Phase("sound_step", sound)))
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False), publish=bus_publisher(bus))
    report = await EpochOrchestrator(runtime).run()
    assert report.epoch == 1 and await cosmos_epoch(database) == 2 and ran == [1]
    errors = [event.payload.get("text", "") for event in bus.replay_after(0) if event.kind is EventKind.SYSTEM_ERROR]
    assert any("broken_step" in str(text) for text in errors)


async def test_an_epoch_without_its_backup_does_not_start(database: Database, world: AgentWorld) -> None:
    async def failing(label: str) -> str:
        raise OSError("no space left on the disk")

    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    with pytest.raises(ValidationFailedError):
        await EpochOrchestrator(runtime, hooks=EpochHooks(backup=failing)).run()
    assert await cosmos_epoch(database) == 1
    async with database.read() as session:
        run = await session.scalar(select(EpochRunRow).where(EpochRunRow.epoch == 1))
    assert run is not None and not run.started


async def test_a_series_runs_each_epoch_in_turn_and_reports_its_progress(database: Database, bus: EventBus, world: AgentWorld) -> None:
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False), publish=bus_publisher(bus))
    heard: list[dict[str, Any]] = []
    bus.add_listener(lambda event: heard.append(event.payload) if event.kind is EventKind.JOB_PROGRESS else None)
    job = JobContext("series", JobKind.SIMULATION, {EPOCHS_KEY: 3}, bus)
    result = await EpochOrchestrator(runtime).handler(job)
    assert await cosmos_epoch(database) == 4
    assert result["epochs_planned"] == 3 and result["epochs_finished"] == 3 and result["epoch"] == 3
    reports = [report for report in heard if report.get("job_id") == "series"]
    stages = [str(report["stage"]) for report in reports]
    progress = [float(report["progress"]) for report in reports]
    assert stages[0] == "Epoch 1 of 3" and all(stage.startswith(("Epoch 1 of 3", "Epoch 2 of 3", "Epoch 3 of 3")) for stage in stages)
    assert {"Epoch 2 of 3", "Epoch 3 of 3"} <= set(stages) and any(" · " in stage for stage in stages)
    assert progress == sorted(progress) and progress[0] >= 0.0 and progress[-1] <= 1.0 and progress[-1] >= 2 / 3
    assert job.progress == progress[-1] and job.stage == stages[-1]


async def test_a_stop_within_an_epoch_ends_the_series_there_and_leaves_it_to_resume(database: Database, bus: EventBus, world: AgentWorld) -> None:
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False), publish=bus_publisher(bus))
    orchestrator: EpochOrchestrator

    async def stop_after_tick(epoch: int, since: int) -> None:
        orchestrator.request_stop()

    orchestrator = EpochOrchestrator(runtime, hooks=EpochHooks(after_tick=stop_after_tick))
    result = await orchestrator.handler(JobContext("series", JobKind.SIMULATION, {EPOCHS_KEY: 4}, bus))
    assert result["stopped"] and result["epochs_finished"] == 0
    assert await cosmos_epoch(database) == 1
    async with database.read() as session:
        assert await half_epoch(session) is not None


async def test_a_stop_between_epochs_starts_no_further_epoch(database: Database, bus: EventBus, world: AgentWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False), publish=bus_publisher(bus))
    orchestrator = EpochOrchestrator(runtime)
    settle = orchestrator.after_transition

    async def settle_then_stop(ec: EpochContext) -> None:
        await settle(ec)
        orchestrator.request_stop()

    monkeypatch.setattr(orchestrator, "after_transition", settle_then_stop)
    result = await orchestrator.handler(JobContext("series", JobKind.SIMULATION, {EPOCHS_KEY: 5}, bus))
    assert result["epochs_finished"] == 1 and await cosmos_epoch(database) == 2
    assert not orchestrator.stop.requested


@pytest.mark.parametrize("epochs", [0, MOST_EPOCHS_IN_A_RUN + 1])
async def test_a_run_outside_one_to_a_hundred_epochs_is_refused(database: Database, world: AgentWorld, epochs: int) -> None:
    runtime = AgentRuntime(database=database, model=FakeModel(enabled=False))
    orchestrator = EpochOrchestrator(runtime, jobs=JobManager(database, EventBus()))
    with pytest.raises(ValidationFailedError):
        await orchestrator.submit(epochs)


async def test_a_universe_born_current_has_its_heavens_after_its_first_epoch(database: Database, world: AgentWorld) -> None:
    async with database.write() as session:
        await settle(session, BORN_CURRENT, {})
    await EpochOrchestrator(AgentRuntime(database=database, model=FakeModel(enabled=False))).run()
    async with database.read() as session:
        dimensions = int(await session.scalar(select(func.count()).select_from(DimensionRow)) or 0)
        clusters = int(await session.scalar(select(func.count()).select_from(ClusterRow)) or 0)
        galaxies = int(await session.scalar(select(func.count()).select_from(GalaxyRow)) or 0)
        homeless = int(await session.scalar(select(func.count()).select_from(StarRow).where(StarRow.galaxy_id.is_(None))) or 0)
    assert (dimensions, clusters, galaxies, homeless) == (1, 1, 1, 0)


async def test_background_work_is_launched_before_the_epoch_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []

    def noting(name: str) -> Callable[[object], Coroutine[Any, Any, None]]:
        async def step(_ec: object) -> None:
            order.append(name)

        return step

    for name in ("deferred_worlds", "network_rule_repair", "localise", "prune", "close_epoch", "launch_background", "image_autogen"):
        monkeypatch.setattr(orchestrator, name, noting(name))
    await EpochOrchestrator.after_transition(object.__new__(EpochOrchestrator), cast(Any, None))
    assert order.index("launch_background") < order.index("close_epoch")
