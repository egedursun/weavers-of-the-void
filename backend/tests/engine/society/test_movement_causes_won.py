from aerona.catalog.movement_causes import CARRIED_LAWS
from aerona.db.tables.estates import MovementProfileRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.faction import MovementCause
from aerona.domain.enums.polity import LawKind
from aerona.domain.enums.settlement import SizeTier
from aerona.domain.models.entity_stats import CultStats
from aerona.engine.factions.movements import win_cause
from aerona.engine.polity.book import Realm as PolityRealm
from aerona.engine.polity.book import RealmBook
from aerona.engine.polity.formation import found_polity
from aerona.engine.polity.laws import LawBook, enact
from aerona.engine.primitives.queries import connect
from tests.engine.society.factories import Realm, context, make, settlement, son

WON_WITHOUT_LAW = frozenset({MovementCause.INDEPENDENCE, MovementCause.PEACE, MovementCause.FAITH_REFORM, MovementCause.REVIVAL})


async def founded(realm: Realm, name: str) -> tuple[PolityRealm, RealmBook]:
    town = await settlement(realm, name)
    realm.session.add(SettlementProfileRow(settlement_entity_id=town.id, size_tier=SizeTier.TOWN, treasury=200, unrest=10, locked=[], foreigners={}))
    await realm.session.flush()
    book = await RealmBook.load(realm.session)
    return await found_polity(context(realm.session), book, town), book


def movement(state: PolityRealm, cause: MovementCause) -> MovementProfileRow:
    return MovementProfileRow(faction_entity_id=state.entity.id, cause=cause, polity_entity_id=state.entity.id, support=70, locked=[])


def test_every_cause_has_a_lawful_effect() -> None:
    assert {cause for cause in MovementCause if cause not in CARRIED_LAWS} == WON_WITHOUT_LAW


async def test_a_won_cause_for_public_health_lays_down_a_sanitation_law(realm: Realm) -> None:
    state, book = await founded(realm, "Cleanwell")
    home = await realm.session.get(type(state.entity), state.profile.core_entity_id)
    assert home is not None
    assert await win_cause(context(realm.session), state, movement(state, MovementCause.HEALTH), home, book)
    law = (await LawBook.load(realm.session)).in_force(state.entity.id, LawKind.SANITATION)
    assert law is not None and law.params["works"] == CARRIED_LAWS[MovementCause.HEALTH].terms["works"]


async def test_a_won_cause_for_learning_repeals_censorship_and_one_for_the_franchise_widens_it(realm: Realm) -> None:
    ctx = context(realm.session)
    state, book = await founded(realm, "Openford")
    home = await realm.session.get(type(state.entity), state.profile.core_entity_id)
    assert home is not None
    await enact(ctx, state.entity, LawKind.CENSORSHIP, {"strictness": 70})
    await enact(ctx, state.entity, LawKind.FRANCHISE, {"voters": "nobles"})
    await realm.session.flush()
    assert await win_cause(ctx, state, movement(state, MovementCause.LEARNING), home, book)
    assert await win_cause(ctx, state, movement(state, MovementCause.FRANCHISE), home, book)
    await realm.session.flush()
    laws = await LawBook.load(realm.session)
    franchise = laws.in_force(state.entity.id, LawKind.FRANCHISE)
    assert laws.in_force(state.entity.id, LawKind.CENSORSHIP) is None and franchise is not None and franchise.params["voters"] == "landholders"


async def test_a_won_cause_for_made_minds_and_equal_standing_raises_their_standing_in_law(realm: Realm) -> None:
    ctx = context(realm.session)
    state, book = await founded(realm, "Fairhold")
    home = await realm.session.get(type(state.entity), state.profile.core_entity_id)
    assert home is not None
    await enact(ctx, state.entity, LawKind.MIND_STATUS, {"status": "property"})
    await realm.session.flush()
    assert await win_cause(ctx, state, movement(state, MovementCause.MIND_RIGHTS), home, book)
    assert await win_cause(ctx, state, movement(state, MovementCause.EQUAL_STANDING), home, book)
    await realm.session.flush()
    laws = await LawBook.load(realm.session)
    minds, strangers = laws.in_force(state.entity.id, LawKind.MIND_STATUS), laws.in_force(state.entity.id, LawKind.FOREIGNER_RIGHTS)
    assert minds is not None and minds.params["status"] == "citizen" and strangers is not None and strangers.params["level"] == "citizenship"


async def test_a_won_revival_makes_the_faith_of_its_home_the_faith_of_the_realm(realm: Realm) -> None:
    ctx = context(realm.session)
    state, book = await founded(realm, "Hallowmere")
    home = await realm.session.get(type(state.entity), state.profile.core_entity_id)
    assert home is not None
    god = await son(realm.session, "Avel", realm.world.id)
    cult = await make(realm.session, "The Hallow Rite", EntityType.CULT, CultStats(followers=50), world_id=realm.world.id, location_id=home.id)
    await connect(realm.session, home.id, god.id, BondKind.WORSHIPS, 1)
    await connect(realm.session, cult.id, god.id, BondKind.WORSHIPS, 1)
    await realm.session.flush()
    assert await win_cause(ctx, state, movement(state, MovementCause.REVIVAL), home, book)
    assert state.profile.state_religion_id == cult.id


async def test_won_abolition_and_land_reform_end_bondage_and_serfdom_in_law(realm: Realm) -> None:
    ctx = context(realm.session)
    state, book = await founded(realm, "Freeholm")
    home = await realm.session.get(type(state.entity), state.profile.core_entity_id)
    assert home is not None
    await enact(ctx, state.entity, LawKind.SLAVERY, {"status": "allowed"})
    await enact(ctx, state.entity, LawKind.SERFDOM, {"allowed": True})
    await realm.session.flush()
    assert await win_cause(ctx, state, movement(state, MovementCause.ABOLITION), home, book)
    assert await win_cause(ctx, state, movement(state, MovementCause.LAND_REFORM), home, book)
    await realm.session.flush()
    laws = await LawBook.load(realm.session)
    bound, serfs = laws.in_force(state.entity.id, LawKind.SLAVERY), laws.in_force(state.entity.id, LawKind.SERFDOM)
    assert bound is not None and bound.params["status"] == "banned" and serfs is not None and serfs.params["allowed"] is False
