from pydantic import Field

from aerona.api.schemas.common import ApiModel
from aerona.api.schemas.records import EpochRecord
from aerona.epoch.orchestrator import MOST_EPOCHS_IN_A_RUN


class WorldNarrative(ApiModel):
    world_id: int
    world_name: str
    narrative: str | None
    summary: str | None


class EpochListItem(EpochRecord):
    worlds: list[WorldNarrative] = Field(default_factory=list)


class EpochRunRequest(ApiModel):
    epochs: int = Field(ge=1, le=MOST_EPOCHS_IN_A_RUN, description="How many epochs to run one after another")
