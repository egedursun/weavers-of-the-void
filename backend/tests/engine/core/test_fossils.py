from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.constructs import ConstructRow
from aerona.db.tables.environment import RegionEnvironmentRow
from aerona.db.tables.fossils import FossilBedRow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.fossil import FossilReading, FossilSource, Preservation
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.models.entity_stats import BeastStats, SpeciesStats
from aerona.engine.context import TickContext
from aerona.engine.ecology.fossils import FossilTally, depth_of, lay_beds, preservation_of
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.recording.record import record
from tests.engine.core.factories import CoreWorld, entity, surveyed


async def test_a_wet_land_keeps_its_beds_in_bog_and_a_dry_one_keeps_them_dry(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    await surveyed(session, world)
    land = await session.get(RegionEnvironmentRow, world.regions[0].id)
    assert land is not None
    land.wetland = ctx.rules.fossils.bog_wetland
    assert await preservation_of(ctx, land.entity_id, frozen=False) is Preservation.BOG
    assert await preservation_of(ctx, land.entity_id, frozen=True) is Preservation.ICE
    land.wetland, land.rainfall = 0, 0
    assert await preservation_of(ctx, land.entity_id, frozen=False) is Preservation.DRY


def test_a_bed_lies_deeper_with_the_years(ctx: TickContext) -> None:
    bed = FossilBedRow(region_entity_id=1, source=FossilSource.MEGAFAUNA, richness=30, laid_epoch=0, layer=0, locked=[])
    assert depth_of(ctx, bed) == min(100, ctx.epoch * ctx.rules.fossils.layer_per_epoch)


async def test_a_dead_construct_of_a_beast_body_lays_one_bed(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    await surveyed(session, world)
    body = await entity(session, "Fallen Warden", EntityType.BEAST, BeastStats(hp=0), world_id=world.world.id, location_id=world.regions[0].id)
    body.status, body.end_epoch = EntityStatus.DEAD, ctx.epoch
    session.add(ConstructRow(entity_id=body.id, locked=[]))
    await session.flush()
    await lay_beds(ctx, await RegionAtlas.load(session), FossilTally())
    beds = list(await session.scalars(select(FossilBedRow).where(FossilBedRow.source_entity_id == body.id)))
    assert len(beds) == 1


async def test_the_remains_that_come_to_light_are_told_by_the_kind_they_were(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    body = await entity(session, "Longhorn Grazer", EntityType.SPECIES, SpeciesStats(), world_id=world.world.id)
    region = world.regions[0]
    written = await record(
        ctx,
        f"fossil.{FossilReading.LEGEND.value}",
        roles={IncidentRole.PLACE: region.id, IncidentRole.SUBJECT: body.id},
        facts={"source": FossilSource.EXTINCT_SPECIES, "reading": FossilReading.LEGEND, "richness": 40},
        place=region.id,
        world_id=world.world.id,
    )
    assert written.text is not None and "Longhorn Grazer" in written.text
