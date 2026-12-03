from dataclasses import replace

from aerona.domain.enums.epoch import EpochPhase
from aerona.engine.context import AgingState
from aerona.engine.pipeline import FATES, current_environment, run_phase
from aerona.epoch.context import EpochContext
from aerona.epoch.state import require_run


async def judge_old_age(ec: EpochContext) -> None:
    async with ec.database.read() as session:
        run = await require_run(session, ec.epoch)
        reached = run.phase
    if reached >= EpochPhase.GODS:
        return
    environment = await current_environment(ec.database, ec.runtime.publish, phase=EpochPhase.GODS)
    await run_phase(replace(environment, aging=AgingState()), ec.database, FATES)
