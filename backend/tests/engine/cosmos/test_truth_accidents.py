from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.concealment import HiddenTruthRow
from aerona.engine.concealment.kinds import by_accident
from aerona.rules.registry import Rules
from tests.engine.cosmos.factories import tick

EPOCHS = 50
KEPT_WELL = 65


async def test_a_well_kept_truth_still_slips_out_by_accident_over_the_epochs(session: AsyncSession) -> None:
    truth = HiddenTruthRow(id=1, strength=KEPT_WELL)
    slips = [by_accident(tick(session, Rules(), epoch=epoch), truth) for epoch in range(1, EPOCHS + 1)]
    assert any(slips) and not all(slips)
