from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.life.domain import MEDICINE_ORDER
from aerona.catalog.medicine import MEDICINE
from aerona.domain.enums.body import MedicineTier
from aerona.engine.lore.research import lacks


async def known_tier(session: AsyncSession, holder_id: int | None, tier: MedicineTier) -> MedicineTier:
    for candidate in reversed(MEDICINE_ORDER[: MEDICINE_ORDER.index(tier) + 1]):
        technique = MEDICINE[candidate].technique
        if technique is None or not await lacks(session, holder_id, technique):
            return candidate
    return MedicineTier.NONE
