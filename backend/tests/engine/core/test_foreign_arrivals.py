from sqlalchemy import select

from aerona.db.tables.collective import DiasporaRow
from aerona.db.tables.settlement import SettlementInfrastructureRow, SettlementProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.models.entity_stats import PeopleStats
from aerona.engine.collective.demography import DemographyTally, tend_diasporas
from aerona.engine.context import TickContext
from aerona.engine.settlement.book import Town
from aerona.engine.settlement.life import foreigners
from tests.engine.core.factories import CoreWorld, bond, entity, settlement


async def test_a_band_of_migrants_of_another_people_becomes_a_foreign_quarter_and_a_diaspora(ctx: TickContext, world: CoreWorld) -> None:
    town = await settlement(ctx.session, "Harbourmeet", world, world.regions[0], population=4000)
    wanderers = await entity(ctx.session, "Wandering Folk", EntityType.PEOPLE, PeopleStats(population=900), world_id=world.world.id)
    await bond(ctx.session, wanderers.id, town.id, BondKind.MIGRATED_TO, epoch=ctx.epoch - 1)
    profile = SettlementProfileRow(settlement_entity_id=town.id, size_tier=SizeTier.TOWN, locked=[], foreigners={})
    ctx.session.add(profile)
    await ctx.session.flush()
    infrastructure = await ctx.session.get(SettlementInfrastructureRow, town.id) or SettlementInfrastructureRow(settlement_entity_id=town.id)
    await foreigners(ctx, Town(entity=town, profile=profile, infrastructure=infrastructure, districts=[]))
    assert profile.foreigners == {str(wanderers.id): ctx.rules.urban.migrant_share_pct}
    await tend_diasporas(ctx, DemographyTally())
    diaspora = await ctx.session.scalar(select(DiasporaRow).where(DiasporaRow.people_entity_id == wanderers.id, DiasporaRow.host_entity_id == town.id))
    assert diaspora is not None and diaspora.population > 0
