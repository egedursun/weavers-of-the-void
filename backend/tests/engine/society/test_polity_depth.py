from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy import select

from aerona.catalog.life.domain import REVOLT_CAUSES
from aerona.core.random import SeededRandom
from aerona.db.repositories.bonds import BondRepository
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionMembershipRow, FactionProfileRow
from aerona.db.tables.justice import CrimeCaseRow
from aerona.db.tables.military import OccupationRow
from aerona.db.tables.mind import MemoryRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.polity import HouseMemberRow, HouseProfileRow, OathRow, PolityMemberRow
from aerona.db.tables.settlement import SettlementProfileRow, SettlementTreasuryRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.justice import CaseStage
from aerona.domain.enums.mind import MemoryKind, ValueAxis
from aerona.domain.enums.mortal import CrimeKind, LifeStage, PunishmentKind
from aerona.domain.enums.polity import DecisionRule, HouseEnd, LawKind, OathBreach, OathKind, OathStatus, OfficeKind
from aerona.domain.enums.settlement import SizeTier, TreasuryEntry
from aerona.domain.enums.society import SocialClass
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.context import TickContext
from aerona.engine.military.aims import cede
from aerona.engine.mortal.justice import code_punishment
from aerona.engine.phases.warfare import incite_uprising
from aerona.engine.polity import governance
from aerona.engine.polity.book import Realm as PolityRealm
from aerona.engine.polity.book import RealmBook
from aerona.engine.polity.formation import found_polity, set_ruler, sync_members
from aerona.engine.polity.governance import collect, keep_bans
from aerona.engine.polity.houses import HouseBook, close_emptied_houses, extinguish, found_house, join, seed_houses, settle_house_stats
from aerona.engine.polity.justice import offenders
from aerona.engine.polity.laws import LawBook, enact
from aerona.engine.polity.oaths import break_oath, lapse, swear
from aerona.engine.polity.standing import legitimacy, secede
from aerona.engine.polity.trials import accuse_case, report_crime
from aerona.engine.primitives.queries import connect, has_flag
from aerona.engine.primitives.stats import set_stats, stat
from aerona.engine.services.war import WarBlock, can_open_war
from aerona.engine.settlement.book import Town
from aerona.engine.settlement.life import punish
from tests.engine.core.factories import tuned_rules
from tests.engine.society.factories import Realm, context, make, mortal, settlement, son

LAWLESS_TOWNS = 5


async def town_with_purse(realm: Realm, name: str, treasury: int = 200) -> EntityRow:
    town = await settlement(realm, name)
    realm.session.add(SettlementProfileRow(settlement_entity_id=town.id, size_tier=SizeTier.TOWN, treasury=treasury, unrest=10, locked=[], foreigners={}))
    await realm.session.flush()
    return town


async def test_the_law_finds_traitors_murderers_and_thieves_in_a_town(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await settlement(realm, "Lawford")
    plotter = await mortal(realm, "Ivo", location_id=town.id)
    killer = await mortal(realm, "Rask", location_id=town.id)
    outcast = await mortal(realm, "Lune", location_id=town.id)
    honest = await mortal(realm, "Mira", location_id=town.id)
    outcast.social_class = SocialClass.OUTCAST
    band = await make(realm.session, "The Unbowed", EntityType.FACTION, FactionStats(), world_id=realm.world.id, location_id=town.id)
    realm.session.add(FactionProfileRow(faction_entity_id=band.id, kind=FactionKind.SECRET_SOCIETY, home_entity_id=town.id, influence_over={}, locked=[]))
    realm.session.add(FactionMembershipRow(faction_entity_id=band.id, mortal_entity_id=plotter.id, locked=[]))
    realm.session.add(MemoryRow(holder_node_id=honest.id, subject_node_id=killer.id, kind=MemoryKind.KILLED_KIN, magnitude=-40, epoch=ctx.epoch, decay_pct=10))
    await realm.session.flush()
    found = await offenders(ctx, town.id, await LawBook.load(realm.session))
    assert [person.id for person in found[CrimeKind.TREASON]] == [plotter.id]
    assert [person.id for person in found[CrimeKind.MURDER]] == [killer.id]
    assert [person.id for person in found[CrimeKind.THEFT]] == [outcast.id]
    assert honest.id not in {person.id for people in found.values() for person in people}


async def test_a_broken_oath_marks_the_swearer_and_its_recipient_remembers(realm: Realm) -> None:
    ctx = context(realm.session)
    lord = await mortal(realm, "Lord Avel")
    vassal = await mortal(realm, "Brann")
    oath = await swear(ctx, vassal, OathKind.FEALTY, recipient_id=lord.id)
    assert await swear(ctx, vassal, OathKind.FEALTY, recipient_id=lord.id) is oath
    await break_oath(ctx, oath, OathBreach.THRONE_SEIZED)
    assert oath.status is OathStatus.BROKEN and oath.ended_epoch == ctx.epoch
    assert await has_flag(realm.session, vassal.id, EntityFlag.OATHBREAKER)
    remembered = await realm.session.scalar(select(MemoryRow).where(MemoryRow.holder_node_id == lord.id, MemoryRow.subject_node_id == vassal.id))
    assert remembered is not None and remembered.kind is MemoryKind.BROKE_OATH


async def test_an_oath_of_the_dead_is_kept_when_oaths_lapse(realm: Realm) -> None:
    ctx = context(realm.session)
    pilgrim = await mortal(realm, "Seren")
    oath = await swear(ctx, pilgrim, OathKind.PILGRIMAGE, recipient_id=None)
    pilgrim.status, pilgrim.end_epoch = EntityStatus.DEAD, ctx.epoch
    await realm.session.flush()
    kept, broken = await lapse(ctx)
    assert (kept, broken) == (1, 0)
    stored = await realm.session.get(OathRow, oath.id)
    assert stored is not None and stored.status is OathStatus.FULFILLED


async def test_a_house_is_founded_takes_in_kin_and_dies_out(realm: Realm) -> None:
    ctx = context(realm.session)
    founder = await mortal(realm, "Edda Vane")
    child = await mortal(realm, "Orrin Vane")
    book = await HouseBook.load(ctx)
    house = await found_house(ctx, book, founder)
    await join(ctx, book, house.id, child, by_marriage=False)
    await realm.session.flush()
    members = set(await realm.session.scalars(select(HouseMemberRow.mortal_entity_id).where(HouseMemberRow.house_entity_id == house.id)))
    assert members == {founder.id, child.id}
    await extinguish(ctx, book, house.id, HouseEnd.LAST_MEMBER_DIED)
    profile = await realm.session.get(HouseProfileRow, house.id)
    assert profile is not None and profile.extinct_epoch == ctx.epoch
    assert house.status is EntityStatus.DESTROYED


async def test_a_realm_gathers_taxes_from_its_towns_and_reads_its_legitimacy(realm: Realm) -> None:
    ctx = context(realm.session)
    capital = await town_with_purse(realm, "Crownhold")
    market = await town_with_purse(realm, "Tollbridge")
    ruler = await mortal(realm, "Queen Ysolde", location_id=capital.id)
    book = await RealmBook.load(realm.session)
    state = await found_polity(ctx, book, capital)
    await sync_members(ctx, book, state, {capital.id, market.id})
    set_ruler(ctx, state, ruler.id, "crowned")
    for town in (capital, market):
        realm.session.add(SettlementTreasuryRow(settlement_entity_id=town.id, epoch=ctx.epoch, entry=TreasuryEntry.TAX, amount=100, balance=200, note="taxes"))
    await realm.session.flush()
    before = state.profile.treasury
    gathered = await collect(ctx, book, state)
    assert gathered > 0 and state.profile.treasury > before
    purse = await realm.session.get(SettlementProfileRow, market.id)
    assert purse is not None and purse.treasury < 200
    assert state.office(OfficeKind.RULER) is not None
    parts = await legitimacy(ctx, book, state, await LawBook.load(realm.session))
    assert parts["base"] == ctx.rules.legitimacy.base and "no ruler" not in parts


async def test_a_town_that_breaks_away_leaves_the_realm_as_its_enemy(realm: Realm) -> None:
    ctx = context(realm.session)
    capital = await town_with_purse(realm, "Highseat")
    rebel = await town_with_purse(realm, "Farwatch")
    book = await RealmBook.load(realm.session)
    state = await found_polity(ctx, book, capital)
    await sync_members(ctx, book, state, {capital.id, rebel.id})
    await realm.session.flush()
    await secede(ctx, book, state, rebel)
    await realm.session.flush()
    assert rebel.id not in state.members
    assert await realm.session.scalar(select(PolityMemberRow).where(PolityMemberRow.member_entity_id == rebel.id)) is None


async def test_a_subject_may_rise_against_its_ruler_but_not_wage_an_ordinary_war_on_it(realm: Realm) -> None:
    ctx = context(realm.session)
    lord = await settlement(realm, "Highcrown")
    subject = await settlement(realm, "Lowmarch")
    await connect(realm.session, lord.id, subject.id, BondKind.RULES, 1)
    assert await can_open_war(realm.session, ctx.rules, subject.id, lord.id, ctx.epoch, world_cap=False) is WarBlock.SUBJECT
    for cause in REVOLT_CAUSES:
        assert await can_open_war(realm.session, ctx.rules, subject.id, lord.id, ctx.epoch, world_cap=False, cause=cause) is None
    assert await incite_uprising(ctx, subject.id)


async def test_a_house_counts_only_its_living_and_shows_the_standing_its_profile_holds(realm: Realm) -> None:
    ctx = context(realm.session)
    founder = await mortal(realm, "Brann Holt")
    child = await mortal(realm, "Ysa Holt")
    book = await HouseBook.load(ctx)
    house = await found_house(ctx, book, founder)
    await join(ctx, book, house.id, child, by_marriage=False)
    founder.status, founder.end_epoch = EntityStatus.DEAD, ctx.epoch
    profile = await realm.session.get(HouseProfileRow, house.id)
    assert profile is not None
    profile.prestige, profile.wealth = 47, 13
    await realm.session.flush()
    assert await settle_house_stats(ctx) == 1
    assert (stat(house, "members"), stat(house, "prestige"), stat(house, "wealth")) == (1, 47, 13)


async def test_a_house_whose_last_known_member_dies_passes_to_kin_of_that_member_unless_its_line_ends(realm: Realm) -> None:
    for line_ends, carried in ((0, True), (100, False)):
        ctx = context(realm.session, tuned_rules(houses={"line_ends_pct": line_ends}))
        founder = await mortal(realm, f"Last Of Line {line_ends}")
        book = await HouseBook.load(ctx)
        house = await found_house(ctx, book, founder)
        await realm.session.flush()
        founder.status, founder.end_epoch = EntityStatus.DEAD, ctx.epoch
        await realm.session.flush()
        await close_emptied_houses(ctx)
        members = set(await realm.session.scalars(select(HouseMemberRow.mortal_entity_id).where(HouseMemberRow.house_entity_id == house.id)))
        assert (house.status is EntityStatus.CANON) is carried
        assert (len(members) == 2) is carried


async def test_a_noble_whose_parent_holds_a_house_joins_it_and_one_without_founds_a_new_one(realm: Realm) -> None:
    ctx = context(realm.session)
    parent = await mortal(realm, "Ilse Harrow")
    heir = await mortal(realm, "Tamsin Harrow")
    stranger = await mortal(realm, "Corin Vell")
    book = await HouseBook.load(ctx)
    house = await found_house(ctx, book, parent)
    await connect(realm.session, parent.id, heir.id, BondKind.PARENT_OF, ctx.epoch)
    heir.social_class = stranger.social_class = SocialClass.NOBLE
    await realm.session.flush()
    founded = await seed_houses(ctx, book, await RealmBook.load(realm.session))
    await realm.session.flush()
    homes = dict((await realm.session.execute(select(HouseMemberRow.mortal_entity_id, HouseMemberRow.house_entity_id))).all())
    assert homes[heir.id] == house.id
    assert homes[stranger.id] != house.id
    assert founded == 1


async def test_a_ruler_argues_with_the_council_once_a_sitting_whatever_the_agenda(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    async def council(_ctx: object, _speaker: int, polity_id: int) -> float:
        calls.append(polity_id)
        return 1.0

    async def wants(*_args: object, **_kwargs: object) -> list[tuple[LawKind, dict[str, str]]]:
        return [(LawKind.TAX_RATE, {}), (LawKind.LAND_TENURE, {}), (LawKind.SERFDOM, {})]

    async def plain(*_args: object, **_kwargs: object) -> object:
        return {}

    async def no_war(*_args: object, **_kwargs: object) -> tuple[int, int, bool]:
        return 0, 0, False

    async def full(*_args: object, **_kwargs: object) -> float:
        return 1.0

    async def plain_list(*_args: object, **_kwargs: object) -> list[str]:
        return []

    monkeypatch.setattr(governance, "council_lift", council)
    monkeypatch.setattr(governance, "wanted_laws", wants)
    monkeypatch.setattr(governance, "will", plain)
    monkeypatch.setattr(governance, "war_record", no_war)
    monkeypatch.setattr(governance, "spend_prestige", full)
    for after in ("taxes", "temples", "works"):
        monkeypatch.setattr(governance, after, plain_list)
    realm = SimpleNamespace(entity=SimpleNamespace(id=7), ruler_id=3, profile=SimpleNamespace(decision_rule=DecisionRule.COUNCIL))
    ctx = SimpleNamespace(rules=tuned_rules(legislation={"enact_chance": 0}), epoch=2, rng=lambda key: SeededRandom.for_epoch(1, 2, key))
    await governance.agenda(
        cast(TickContext, ctx), cast(RealmBook, None), cast(PolityRealm, realm), cast(LawBook, SimpleNamespace(in_force=lambda *_args: None))
    )
    assert calls == [7]


async def test_a_known_thief_of_a_lawless_town_is_brought_to_court_within_the_epoch(realm: Realm) -> None:
    ctx = context(realm.session)
    laws = await LawBook.load(realm.session)
    brought = 0
    for index in range(LAWLESS_TOWNS):
        town = await town_with_purse(realm, f"Lawless {index}")
        profile = await realm.session.get(SettlementProfileRow, town.id)
        assert profile is not None
        profile.crime = 100
        thief = await mortal(realm, f"Thief {index}", location_id=town.id)
        thief.social_class = SocialClass.OUTCAST
        await realm.session.flush()
        brought += await punish(ctx, cast(Town, SimpleNamespace(entity=town, profile=profile)), laws)
    assert brought == LAWLESS_TOWNS


async def test_a_case_opened_after_the_courts_sat_is_judged_in_the_same_epoch(realm: Realm) -> None:
    ctx = context(realm.session)
    laws = await LawBook.load(realm.session)
    town = await town_with_purse(realm, "Latecourt")
    thief = await mortal(realm, "Late Thief", location_id=town.id)
    await realm.session.flush()
    reported = await report_crime(ctx, town.id, thief.id, CrimeKind.THEFT)
    town_profile = await realm.session.get(SettlementProfileRow, town.id)
    assert town_profile is not None
    town_profile.crime = 100
    outcast = await mortal(realm, "Late Outcast", location_id=town.id)
    outcast.social_class = SocialClass.OUTCAST
    await realm.session.flush()
    await punish(ctx, cast(Town, SimpleNamespace(entity=town, profile=town_profile)), laws)
    cases = list(await realm.session.scalars(select(CrimeCaseRow).where(CrimeCaseRow.settlement_entity_id == town.id)))
    assert reported is not None and cases and all(case.stage is CaseStage.CLOSED and case.verdict is not None for case in cases)


async def test_a_member_of_a_robber_band_is_charged_with_robbery_and_owes_prison(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await settlement(realm, "Roadford")
    robber = await mortal(realm, "Kestrel", location_id=town.id)
    band = await make(realm.session, "The Road Knives", EntityType.FACTION, FactionStats(), world_id=realm.world.id, location_id=town.id)
    realm.session.add(FactionProfileRow(faction_entity_id=band.id, kind=FactionKind.BANDITS, home_entity_id=town.id, influence_over={}, locked=[]))
    realm.session.add(FactionMembershipRow(faction_entity_id=band.id, mortal_entity_id=robber.id, locked=[]))
    await realm.session.flush()
    found = await offenders(ctx, town.id, await LawBook.load(realm.session))
    assert [person.id for person in found[CrimeKind.ROBBERY]] == [robber.id]
    assert robber.id not in {person.id for person in found[CrimeKind.THEFT]}
    assert await code_punishment(ctx, town.id, CrimeKind.ROBBERY) is PunishmentKind.IMPRISONMENT


async def test_a_hierarchical_realm_wishes_for_censorship_once_its_ruler_is_mildly_disapproved(realm: Realm, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = context(realm.session)

    async def disapproved(*_args: object) -> float:
        return -10.0

    monkeypatch.setattr(governance, "mean_approval", disapproved)
    town = await town_with_purse(realm, "Hushford")
    book = await RealmBook.load(realm.session)
    state = await found_polity(ctx, book, town)
    wish = await governance.wants_censorship(ctx, state, await LawBook.load(realm.session), {ValueAxis.HIERARCHY: 30})
    assert wish


async def test_a_realm_leaning_to_hierarchy_over_mercy_allows_bondage_without_being_extreme_in_both(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await town_with_purse(realm, "Chainford")
    book = await RealmBook.load(realm.session)
    state = await found_polity(ctx, book, town)
    leaning = {ValueAxis.HIERARCHY: 20, ValueAxis.MERCY: -10}
    wanted = dict(await governance.wanted_laws(ctx, state, await LawBook.load(realm.session), leaning, lost=False, fighting=False))
    assert wanted[LawKind.SLAVERY] == {"status": "allowed"}


async def test_a_strongly_hierarchical_realm_wishes_for_censorship_even_when_its_ruler_is_approved(realm: Realm, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = context(realm.session)

    async def approved(*_args: object) -> float:
        return 10.0

    monkeypatch.setattr(governance, "mean_approval", approved)
    town = await town_with_purse(realm, "Stillford")
    state = await found_polity(ctx, await RealmBook.load(realm.session), town)
    laws = await LawBook.load(realm.session)
    assert await governance.wants_censorship(ctx, state, laws, {ValueAxis.HIERARCHY: 60})
    assert not await governance.wants_censorship(ctx, state, laws, {ValueAxis.HIERARCHY: 30})


async def test_a_child_of_a_robber_band_is_not_brought_before_the_law(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await settlement(realm, "Cubford")
    child = await mortal(realm, "Wren", location_id=town.id)
    set_stats(child, age=10)
    band = await make(realm.session, "The Cub Knives", EntityType.FACTION, FactionStats(), world_id=realm.world.id, location_id=town.id)
    realm.session.add(FactionProfileRow(faction_entity_id=band.id, kind=FactionKind.BANDITS, home_entity_id=town.id, influence_over={}, locked=[]))
    realm.session.add(FactionMembershipRow(faction_entity_id=band.id, mortal_entity_id=child.id, locked=[]))
    await realm.session.flush()
    found = await offenders(ctx, town.id, await LawBook.load(realm.session))
    assert child.id not in {person.id for people in found.values() for person in people}


async def test_a_realm_that_bans_a_gods_worship_forbids_that_god_until_the_ban_is_lifted(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await town_with_purse(realm, "Banford")
    state = await found_polity(ctx, await RealmBook.load(realm.session), town)
    banned = await son(realm.session, "Vey", realm.world.id)
    await enact(ctx, state.entity, LawKind.WORSHIP_BAN, {"son_id": banned.id})
    await keep_bans(ctx, state, await LawBook.load(realm.session))
    assert await BondRepository(realm.session).exists_between(state.entity.id, banned.id, BondKind.FORBIDS)


async def test_a_second_report_of_the_same_crime_joins_the_case_already_open(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await town_with_purse(realm, "Twicetold")
    thief = await mortal(realm, "Twice Thief", location_id=town.id)
    await realm.session.flush()
    first = await report_crime(ctx, town.id, thief.id, CrimeKind.THEFT)
    second = await report_crime(ctx, town.id, thief.id, CrimeKind.THEFT)
    assert first is not None and second is not None and first.id == second.id
    accuser = await mortal(realm, "Loud Neighbour", location_id=town.id)
    accused = await accuse_case(ctx, accuser, thief, CrimeKind.THEFT)
    assert accused is not None and accused.id == first.id
    other = await report_crime(ctx, town.id, thief.id, CrimeKind.MURDER)
    assert other is not None and other.id != first.id


async def test_no_child_is_brought_to_court_for_a_crime(realm: Realm) -> None:
    ctx = context(realm.session)
    town = await town_with_purse(realm, "Youngford")
    child = await mortal(realm, "Small Thief", location_id=town.id)
    realm.session.add(MortalProfileRow(entity_id=child.id, life_stage=LifeStage.CHILD, locked=[]))
    await realm.session.flush()
    assert await report_crime(ctx, town.id, child.id, CrimeKind.THEFT) is None


async def test_a_region_ceded_twice_in_one_peace_is_left_unoccupied_once(realm: Realm) -> None:
    ctx = context(realm.session)
    winner = await town_with_purse(realm, "Wonhold")
    loser = await town_with_purse(realm, "Losford")
    realm.session.add(OccupationRow(region_entity_id=realm.region.id, occupier_entity_id=winner.id, since_epoch=ctx.epoch, locked=[]))
    await realm.session.flush()
    beaten = SimpleNamespace(entity=loser)
    book = cast(RealmBook, SimpleNamespace(realm_of=lambda node: beaten if node == loser.id else None))
    await cede(ctx, book, winner, loser, realm.region.id)
    await cede(ctx, book, winner, loser, realm.region.id)
    await realm.session.flush()
    assert await realm.session.get(OccupationRow, realm.region.id) is None
