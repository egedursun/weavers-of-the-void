from pathlib import Path

from aerona.engine.context import TickContext
from aerona.engine.environment.years import SUB_STEPS_USED, granted_seasons

SOURCE = Path(__file__).resolve().parents[3] / "src" / "aerona"
HOME = SOURCE / "engine" / "environment" / "years.py"


async def test_a_war_or_a_hazard_still_gets_a_season_when_the_epoch_spent_its_budget(ctx: TickContext) -> None:
    ctx.environment.stats.count(SUB_STEPS_USED, ctx.rules.engine_budget.max_sub_steps_per_epoch)
    assert granted_seasons(ctx.environment, 8) == 1
    assert granted_seasons(ctx.environment, 0) == 0


def test_no_step_takes_raw_sub_steps_that_can_run_out_to_nothing() -> None:
    found = sorted(str(path.relative_to(SOURCE)) for path in SOURCE.rglob("*.py") if path != HOME and "grant_sub_steps(" in path.read_text(encoding="utf-8"))
    assert found == []
