from aerona.domain.enums.job import JobKind
from aerona.events.bus import EventBus
from aerona.events.kinds import EventKind
from aerona.jobs.context import JobContext, JobPart


def test_a_part_of_a_job_speaks_only_through_the_whole_and_in_its_scale() -> None:
    bus = EventBus()
    heard: list[dict[str, object]] = []
    bus.add_listener(lambda event: heard.append(event.payload) if event.kind is EventKind.JOB_PROGRESS else None)
    whole = JobContext("run", JobKind.SIMULATION, {}, bus)
    part = JobPart(whole, 1, 4, "Epoch")
    part.report(0.5, "Fate")
    part.report(2.0)
    assert [(report["progress"], report["stage"]) for report in heard] == [(0.375, "Epoch 2 of 4 · Fate"), (0.5, "Epoch 2 of 4")]
    assert (whole.progress, whole.stage) == (0.5, "Epoch 2 of 4")
