from types import SimpleNamespace
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.structures import ACTS_AS, MEGASTRUCTURES, STRUCTURES, SUCCESSORS
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.enums.society import KnowledgeBranch
from aerona.domain.enums.structure import StructureKind
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.manual import manual_context
from aerona.engine.structures.needs import NEEDS, PRESSING, SiteFacts, facts_for, modern_form, plan_weights
from tests.engine.core.factories import CoreWorld, settlement

GROWN = 9000
SMALL = 500


async def test_a_village_grown_past_a_town_presses_for_roads_and_a_small_one_does_not(session: AsyncSession, world: CoreWorld) -> None:
    grown = await settlement(session, "Wideford", world, world.regions[0], population=GROWN)
    small = await settlement(session, "Narrowford", world, world.regions[0], population=SMALL)
    session.add_all(
        [
            SettlementProfileRow(settlement_entity_id=grown.id, size_tier=SizeTier.VILLAGE, locked=[], foreigners={}),
            SettlementProfileRow(settlement_entity_id=small.id, size_tier=SizeTier.VILLAGE, locked=[], foreigners={}),
        ]
    )
    await session.flush()
    ctx = await manual_context(session, "works")
    knowledge, atlas = await KnowledgeMap.load(session), await RegionAtlas.load(session)
    road = dict(PRESSING)[StructureKind.ROAD]
    assert road(ctx.rules, await facts_for(ctx, grown, knowledge, atlas))
    assert not road(ctx.rules, await facts_for(ctx, small, knowledge, atlas))


def test_a_cloning_facility_is_reached_through_the_branch_of_its_technique() -> None:
    assert STRUCTURES[StructureKind.CLONING_FACILITY].branch is KnowledgeBranch.MEDICINE


def test_every_megastructure_is_a_need_the_engine_can_raise() -> None:
    raised = {kind for kind, _test in NEEDS}
    assert raised >= MEGASTRUCTURES


async def test_a_work_newly_made_possible_outweighs_an_older_want_listed_before_it(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Frontierford", world, world.regions[0], population=SMALL)
    session.add(SettlementProfileRow(settlement_entity_id=town.id, size_tier=SizeTier.CITY, locked=[], foreigners={}))
    await session.flush()
    ctx = await manual_context(session, "works")
    facts = await facts_for(ctx, town, await KnowledgeMap.load(session), await RegionAtlas.load(session))
    older, newer = plan_weights(ctx.rules, facts, [StructureKind.MARKET, StructureKind.CLONING_FACILITY])
    assert newer > older


def test_a_site_that_knows_the_modern_form_of_a_work_raises_that_form_instead_of_the_old() -> None:
    modern = cast(SiteFacts, SimpleNamespace(reaches=lambda kind: True))
    old = cast(SiteFacts, SimpleNamespace(reaches=lambda kind: False))
    assert modern_form(modern, StructureKind.ALCHEMIST_LAB) is StructureKind.LABORATORY
    assert modern_form(old, StructureKind.ALCHEMIST_LAB) is StructureKind.ALCHEMIST_LAB
    assert all(ACTS_AS[successor] is kind for kind, successor in SUCCESSORS.items())
