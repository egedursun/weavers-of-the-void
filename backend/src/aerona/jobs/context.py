from dataclasses import dataclass
from typing import Any

from aerona.domain.enums.job import JobKind
from aerona.events.bus import EventBus
from aerona.events.kinds import EventKind

JOB_LABEL_KEY = "label"


@dataclass
class JobContext:
    job_id: str
    kind: JobKind
    params: dict[str, Any]
    bus: EventBus
    progress: float = 0.0
    stage: str | None = None

    def report(self, progress: float, stage: str | None = None) -> None:
        self.progress = max(0.0, min(1.0, progress))
        self.stage = stage
        self.bus.publish(EventKind.JOB_PROGRESS, {"job_id": self.job_id, "kind": self.kind.value, "progress": self.progress, "stage": stage})


class JobPart(JobContext):
    def __init__(self, whole: JobContext, index: int, total: int, noun: str) -> None:
        super().__init__(whole.job_id, whole.kind, whole.params, whole.bus)
        self.whole = whole
        self.index = index
        self.total = total
        self.noun = noun

    def report(self, progress: float, stage: str | None = None) -> None:
        self.progress = max(0.0, min(1.0, progress))
        self.stage = stage
        place = f"{self.noun} {self.index + 1} of {self.total}"
        self.whole.report((self.index + self.progress) / self.total, f"{place} · {stage}" if stage else place)
