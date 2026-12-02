from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.factions import FactionGoalRow, FactionProfileRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.law_depth import KillingRow
from aerona.db.tables.polity import OfficeRow, PolityMemberRow, PolityProfileRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.faction import FactionGoalKind, FactionKind
from aerona.domain.enums.law_depth import KillMethod
from aerona.domain.enums.polity import DecisionRule, GovernmentKind, OfficeKind
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.models.entity_stats import FactionStats, PolityStats
from aerona.engine.factions.agenda import Move, assassinate, pursue
from aerona.engine.factions.book import FactionBook
from aerona.engine.polity.book import RealmBook
from aerona.engine.polity.laws import LawBook
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, entity, mortal, settlement, tuned_rules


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


async def test_a_ruler_killed_by_a_faction_s_assassins_leaves_a_killing_for_the_examiners(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Quietmere", world, world.regions[0])
    crown = await entity(session, "Crown of Quietmere", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(
        PolityProfileRow(
            polity_entity_id=crown.id,
            government=next(iter(GovernmentKind)),
            decision_rule=next(iter(DecisionRule)),
            capital_entity_id=town.id,
            emblem={},
            legitimacy_parts={},
            locked=[],
        )
    )
    session.add(PolityMemberRow(polity_entity_id=crown.id, member_entity_id=town.id))
    sovereign = await mortal(session, "Sovereign Ilka", world, town.id)
    session.add(OfficeRow(polity_entity_id=crown.id, kind=OfficeKind.RULER, holder_entity_id=sovereign.id))
    band = await entity(session, "The Quiet Hand", EntityType.FACTION, FactionStats(strength=30), world_id=world.world.id, location_id=town.id)
    profile = FactionProfileRow(faction_entity_id=band.id, kind=next(iter(FactionKind)), home_entity_id=town.id, treasury=0, locked=[])
    goal = FactionGoalRow(faction_entity_id=band.id, kind=FactionGoalKind.INSTALL_CLAIMANT, target_node_id=crown.id, priority=90, progress=60, locked=[])
    session.add_all([profile, goal])
    await session.flush()
    ctx = await manual_context(session, "factions", rules=tuned_rules(intrigue={"assassinate_chance": 100, "assassinate_hp": 1000}))
    move = Move(ctx, await FactionBook.load(session), await RealmBook.load(session), await LawBook.load(session), profile, goal)
    assert await assassinate(move)
    killing = await session.scalar(select(KillingRow).where(KillingRow.victim_entity_id == sovereign.id))
    assert killing is not None and killing.killer_entity_id == band.id and killing.method is KillMethod.POISON
