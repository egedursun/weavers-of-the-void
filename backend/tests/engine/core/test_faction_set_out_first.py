from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.factions import FactionGoalRow, FactionProfileRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.faction import FactionGoalKind, FactionKind
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.factions.agenda import pursue
from aerona.engine.factions.book import FactionBook
from aerona.engine.polity.book import RealmBook
from aerona.engine.polity.laws import LawBook
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, settlement, tuned_rules


async def test_a_riot_is_told_after_the_faction_set_out_to_riot_and_as_its_outcome(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Furrowby", world, world.regions[0])
    session.add(SettlementProfileRow(settlement_entity_id=town.id, size_tier=SizeTier.TOWN, public_order=60, locked=[], foreigners={}))
    league = await entity(session, "The Furrow League", EntityType.FACTION, FactionStats(strength=30), world_id=world.world.id, location_id=town.id)
    session.add(FactionProfileRow(faction_entity_id=league.id, kind=FactionKind.PEASANT_LEAGUE, home_entity_id=town.id, treasury=0, locked=[]))
    session.add(FactionGoalRow(faction_entity_id=league.id, kind=FactionGoalKind.LOWER_TAXES, target_node_id=town.id, priority=90, progress=60, locked=[]))
    await session.flush()
    ctx = await manual_context(session, "factions", rules=tuned_rules(factions={"act_chance": 100}))
    assert await pursue(ctx, await FactionBook.load(session), await RealmBook.load(session), await LawBook.load(session)) == 1
    set_out = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "faction.acted"))
    riot = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "faction.riot"))
    assert set_out is not None and riot is not None and riot.cause_incident_id == set_out.id
    assert (riot.year, riot.season or 0, riot.day or 0) >= (set_out.year, set_out.season or 0, set_out.day or 0)
