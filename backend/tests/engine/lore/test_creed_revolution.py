from sqlalchemy import select

from aerona.db.tables.culture import IdeologyAdherentRow, IdeologyProfileRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.polity import OfficeRow, PolityMemberRow, PolityProfileRow
from aerona.db.tables.society import CommunitySocietyRow
from aerona.db.write_guard import HELD_SCOPE, HeldScope
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.culture import IdeologyTenet
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.polity import OfficeKind
from aerona.engine.lore.control import create_lore
from aerona.engine.lore.ideology import adopt, revolution, spread
from tests.engine.society.factories import Realm, bonded, context, link, mortal, settlement, tuned
from tests.engine.statecraft.crowns import crown
from tests.engine.warfare.factories import society

RIPE = tuned(ideologies={"revolution_chance": 100})


async def ripe_realm(realm: Realm) -> tuple[int, int, int]:
    ctx = context(realm.session, RIPE)
    polity, core = await crown(realm, "Velmar")
    town = await settlement(realm, "Lowtown")
    realm.session.add(PolityMemberRow(polity_entity_id=polity.id, member_entity_id=town.id))
    await society(realm.session, town.id)
    await realm.session.flush()
    held_society = await realm.session.get(CommunitySocietyRow, town.id)
    assert held_society is not None
    held_society.satisfaction_farmer = 5
    profile = await realm.session.get(PolityProfileRow, polity.id)
    assert profile is not None
    profile.stability = 5
    creed = await create_lore(
        ctx,
        EntityType.IDEOLOGY,
        name="The Levelling",
        description="",
        world_id=realm.world.id,
        location_id=None,
        power=3,
        values={"tenets": [IdeologyTenet.EGALITARIANISM.value]},
    )
    realm.session.add(IdeologyAdherentRow(ideology_entity_id=creed.id, adherent_entity_id=town.id, strength=90))
    await realm.session.flush()
    return creed.id, town.id, core.id


async def test_a_suffering_town_moved_by_an_equal_creed_rises_against_its_realm(realm: Realm) -> None:
    creed_id, town_id, core_id = await ripe_realm(realm)
    creed = await realm.session.get(EntityRow, creed_id)
    assert creed is not None
    told = await revolution(context(realm.session, RIPE), creed)
    assert told is not None and "rose against their rulers" in told
    assert await bonded(realm.session, town_id, core_id, BondKind.ENEMY)


async def test_a_held_town_does_not_rise(realm: Realm) -> None:
    creed_id, town_id, core_id = await ripe_realm(realm)
    creed = await realm.session.get(EntityRow, creed_id)
    assert creed is not None
    token = HELD_SCOPE.set(HeldScope(None, frozenset({town_id})))
    try:
        assert await revolution(context(realm.session, RIPE), creed) is None
    finally:
        HELD_SCOPE.reset(token)
    assert not await bonded(realm.session, town_id, core_id, BondKind.ENEMY)


async def test_a_creed_never_spreads_into_a_held_town(realm: Realm) -> None:
    creed_id, town_id, _ = await ripe_realm(realm)
    creed = await realm.session.get(EntityRow, creed_id)
    profile = await realm.session.get(IdeologyProfileRow, creed_id)
    assert creed is not None and profile is not None
    neighbour = await settlement(realm, "Nearby")
    await link(realm.session, town_id, neighbour.id, BondKind.TRADES_WITH)
    sure = tuned(ideologies={"spread_chance": 100})
    token = HELD_SCOPE.set(HeldScope(None, frozenset({neighbour.id})))
    try:
        assert await spread(context(realm.session, sure), creed, profile) == 0
    finally:
        HELD_SCOPE.reset(token)
    assert await realm.session.get(IdeologyAdherentRow, (creed_id, neighbour.id)) is None
    assert await spread(context(realm.session, sure), creed, profile) == 1


async def test_a_creed_reaches_a_partner_whose_trade_runs_toward_its_adherent(realm: Realm) -> None:
    creed_id, town_id, _ = await ripe_realm(realm)
    creed = await realm.session.get(EntityRow, creed_id)
    profile = await realm.session.get(IdeologyProfileRow, creed_id)
    assert creed is not None and profile is not None
    partner = await settlement(realm, "Farmarket")
    await link(realm.session, partner.id, town_id, BondKind.TRADES_WITH)
    assert await spread(context(realm.session, tuned(ideologies={"spread_chance": 100})), creed, profile) == 1
    assert await realm.session.get(IdeologyAdherentRow, (creed_id, partner.id)) is not None


async def test_a_ruler_takes_up_a_creed_rooted_in_the_realm_and_the_realm_takes_it_as_its_own(realm: Realm) -> None:
    creed_id, town_id, _core_id = await ripe_realm(realm)
    row = await realm.session.get(IdeologyAdherentRow, (creed_id, town_id))
    assert row is not None
    row.strength = 40
    polity_id = await realm.session.scalar(select(PolityMemberRow.polity_entity_id).where(PolityMemberRow.member_entity_id == town_id))
    ruler = await mortal(realm, "Orsel", location_id=town_id)
    realm.session.add(OfficeRow(polity_entity_id=polity_id, kind=OfficeKind.RULER, holder_entity_id=ruler.id, powers=[], locked=[]))
    await realm.session.flush()
    creed = await realm.session.get(EntityRow, creed_id)
    assert creed is not None
    await adopt(context(realm.session, tuned(ideologies={"ruler_embrace_pct": 300})), creed)
    profiles = list(await realm.session.scalars(select(PolityProfileRow)))
    assert any(profile.ideology_entity_id == creed_id for profile in profiles)
    kinds = set(await realm.session.scalars(select(IncidentRow.kind)))
    assert {"lore.creed_embraced", "lore.state_creed"} <= kinds


async def test_a_creed_takes_root_toward_the_share_of_a_town_it_appeals_to(realm: Realm) -> None:
    creed_id, town_id, _core_id = await ripe_realm(realm)
    row = await realm.session.get(IdeologyAdherentRow, (creed_id, town_id))
    profile = await realm.session.get(IdeologyProfileRow, creed_id)
    creed = await realm.session.get(EntityRow, creed_id)
    assert row is not None and profile is not None and creed is not None
    profile.appeal = {"farmer": 100}
    row.strength = 0
    await realm.session.flush()
    await spread(context(realm.session, tuned(ideologies={"rooting_pct": 50})), creed, profile)
    assert row.strength > 10
