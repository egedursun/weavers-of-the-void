from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.techniques import PROGRAMMES, TECHNIQUES
from aerona.db.tables.polity import PolityProfileRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.models.entity_stats import PolityStats
from aerona.engine.cycles.plan_works import nearest_programme
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, settlement


async def test_a_long_plan_opens_the_nearest_great_programme_a_realm_lacks(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "plans")
    capital = await settlement(session, "Planhold", world, world.regions[0])
    polity = await entity(session, "The Planning Crown", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    realm = PolityProfileRow(
        polity_entity_id=polity.id,
        government=next(iter(GovernmentKind)),
        decision_rule=next(iter(DecisionRule)),
        core_entity_id=capital.id,
        capital_entity_id=capital.id,
    )
    session.add(realm)
    await session.flush()
    chosen = await nearest_programme(ctx, realm)
    assert chosen in PROGRAMMES
    assert TECHNIQUES[chosen].level == min(TECHNIQUES[item].level for item in PROGRAMMES)
