from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.couplings import DeepSealRow
from aerona.db.tables.ecology import SpeciesRangeRow
from aerona.db.tables.geology import DeepPassageRow
from aerona.domain.enums.couplings import SealKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.geology import DeepPassageOrigin, DeepPassageState
from aerona.domain.models.entity_stats import BeastStats, SpeciesStats
from aerona.engine.couplings.deep import seal_passages
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules


async def passage_with_danger(session: AsyncSession, world: CoreWorld, danger: int) -> DeepPassageRow:
    near, far = world.regions[0], world.regions[1]
    beast = await entity(session, "Deep Stalker", EntityType.SPECIES, SpeciesStats(danger=danger), world_id=world.world.id)
    session.add(SpeciesRangeRow(species_entity_id=beast.id, region_entity_id=far.id, abundance=40, fit=100, since_epoch=0, locked=[]))
    passage = DeepPassageRow(
        world_id=world.world.id,
        first_region_entity_id=near.id,
        first_stratum=None,
        second_region_entity_id=far.id,
        second_stratum=None,
        state=DeepPassageState.OPEN,
        origin=DeepPassageOrigin.NATURAL,
        width=50,
        progress=100,
        opened=True,
        created_epoch=1,
        locked=[],
    )
    session.add(passage)
    await session.flush()
    return passage


async def test_a_town_beside_a_passage_to_dangerous_depths_seals_it(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Gatehold", world, world.regions[0], prosperity=70)
    passage = await passage_with_danger(session, world, 90)
    ctx = await manual_context(session, "seals", rules=tuned_rules(deep_seals={"passage_seal_pct": 100}))
    assert await seal_passages(ctx) == 1
    seal = await session.scalar(select(DeepSealRow).where(DeepSealRow.passage_id == passage.id))
    assert seal is not None and seal.sealer_node_id == town.id and seal.kind is SealKind.STRUCTURE
    assert await seal_passages(ctx) == 0


async def test_a_passage_to_tame_depths_stays_open(session: AsyncSession, world: CoreWorld) -> None:
    await settlement(session, "Quietford", world, world.regions[0], prosperity=70)
    await passage_with_danger(session, world, 10)
    ctx = await manual_context(session, "seals", rules=tuned_rules(deep_seals={"passage_seal_pct": 100}))
    assert await seal_passages(ctx) == 0


async def test_a_beast_dwelling_beyond_a_passage_has_it_sealed(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Wardgate", world, world.regions[0], prosperity=70)
    near, far = world.regions[0], world.regions[1]
    await entity(session, "The Hollow Maw", EntityType.BEAST, BeastStats(danger=95), world_id=world.world.id, location_id=far.id)
    passage = DeepPassageRow(
        world_id=world.world.id,
        first_region_entity_id=near.id,
        first_stratum=None,
        second_region_entity_id=far.id,
        second_stratum=None,
        state=DeepPassageState.OPEN,
        origin=DeepPassageOrigin.NATURAL,
        width=50,
        progress=100,
        opened=True,
        created_epoch=1,
        locked=[],
    )
    session.add(passage)
    await session.flush()
    ctx = await manual_context(session, "seals", rules=tuned_rules(deep_seals={"passage_seal_pct": 100}))
    assert await seal_passages(ctx) == 1
    seal = await session.scalar(select(DeepSealRow).where(DeepSealRow.passage_id == passage.id))
    assert seal is not None and seal.sealer_node_id == town.id


async def test_a_passage_to_middling_danger_is_walled_off_by_its_neighbours(session: AsyncSession, world: CoreWorld) -> None:
    await settlement(session, "Midgate", world, world.regions[0], prosperity=70)
    passage = await passage_with_danger(session, world, 40)
    ctx = await manual_context(session, "seals", rules=tuned_rules(deep_seals={"passage_seal_pct": 100}))
    assert await seal_passages(ctx) == 1
    assert await session.scalar(select(DeepSealRow).where(DeepSealRow.passage_id == passage.id)) is not None
