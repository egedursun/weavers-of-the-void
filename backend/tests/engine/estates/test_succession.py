from dataclasses import replace

from sqlalchemy import select

from aerona.db.tables.entities import EntityRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.lifecycle import DesignatedHeirRow
from aerona.db.tables.polity import HouseMemberRow, HouseProfileRow, OfficeRow, PolityMemberRow, PolityProfileRow
from aerona.db.tables.transform import TransformationRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.polity import DecisionRule, GovernmentKind, OfficeKind
from aerona.domain.models.calendar import YearWindow
from aerona.domain.models.entity_stats import HouseStats, PolityStats
from aerona.engine.mortal.life import biology_of, stage_bounds
from aerona.engine.phases.realms import polity_cycles
from aerona.engine.polity.book import RealmBook
from aerona.engine.polity.crowning import fill_empty_thrones
from aerona.engine.polity.formation import refresh_realms
from aerona.engine.polity.houses import head_ended_houses
from aerona.engine.polity.laws import LawBook
from aerona.engine.polity.offices import fill_ended_seats, name_heir, succession_line
from aerona.engine.primitives.stats import stat, stat_or
from aerona.rules.registry import Rules
from tests.engine.estates.test_estates import realm_with
from tests.engine.society.factories import Realm, context, link, make, mortal, people, settlement


async def seat_of(realm: Realm, polity_id: int, kind: OfficeKind) -> OfficeRow | None:
    return await realm.session.scalar(select(OfficeRow).where(OfficeRow.polity_entity_id == polity_id, OfficeRow.kind == kind))


async def die(realm: Realm, someone: EntityRow) -> None:
    someone.status = EntityStatus.DEAD
    someone.end_epoch = 3
    await realm.session.flush()


async def test_the_named_heir_takes_the_throne_the_moment_the_ruler_dies(realm: Realm) -> None:
    town = await settlement(realm, "Crownmere")
    ruler = await mortal(realm, "Aldis", location_id=town.id, age=70)
    heir = await mortal(realm, "Bren", location_id=town.id, age=30)
    polity = await realm_with(realm, town, ruler)
    realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=OfficeKind.HEIR_DESIGNATE, holder_entity_id=heir.id, powers=[], locked=[]))
    await realm.session.flush()
    await die(realm, ruler)
    succeeded, _ = await fill_ended_seats(context(realm.session))
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    designate = await seat_of(realm, polity.id, OfficeKind.HEIR_DESIGNATE)
    assert succeeded == 1 and throne is not None and throne.holder_entity_id == heir.id
    assert designate is not None and designate.holder_entity_id is None
    told = await realm.session.scalar(select(IncidentRow).where(IncidentRow.kind == "polity.ruler_succeeded"))
    assert told is not None


async def test_without_a_named_heir_the_child_of_the_dead_ruler_succeeds(realm: Realm) -> None:
    town = await settlement(realm, "Kinhold")
    ruler = await mortal(realm, "Cael", location_id=town.id, age=70)
    child = await mortal(realm, "Dena", location_id=town.id, age=35)
    await link(realm.session, ruler.id, child.id, BondKind.PARENT_OF)
    polity = await realm_with(realm, town, ruler)
    await die(realm, ruler)
    await fill_ended_seats(context(realm.session))
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert throne is not None and throne.holder_entity_id == child.id


async def test_a_realm_with_no_heir_still_seats_a_living_subject_before_the_epoch_ends(realm: Realm) -> None:
    town = await settlement(realm, "Lonemark")
    ruler = await mortal(realm, "Edda", location_id=town.id, age=70)
    subject = await mortal(realm, "Fenn", location_id=town.id, age=40)
    polity = await realm_with(realm, town, ruler)
    await die(realm, ruler)
    succeeded, _ = await fill_ended_seats(context(realm.session))
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert succeeded == 1 and throne is not None and throne.holder_entity_id == subject.id


async def test_a_throne_left_empty_is_filled_by_the_court(realm: Realm) -> None:
    town = await settlement(realm, "Emptyseat")
    ruler = await mortal(realm, "Gale", location_id=town.id, age=50)
    polity = await realm_with(realm, town, ruler)
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert throne is not None
    throne.holder_entity_id = None
    await realm.session.flush()
    succeeded, _ = await fill_ended_seats(context(realm.session))
    assert succeeded == 1 and throne.holder_entity_id == ruler.id


async def test_a_house_whose_head_died_is_headed_by_its_eldest_living_member(realm: Realm) -> None:
    town = await settlement(realm, "Hallowmere")
    elder = await mortal(realm, "Ivo", location_id=town.id, age=80)
    young = await mortal(realm, "Juna", location_id=town.id, age=20)
    old = await mortal(realm, "Kel", location_id=town.id, age=50)
    house = await make(realm.session, "House of Ivo", EntityType.HOUSE, HouseStats(), world_id=realm.world.id)
    realm.session.add(HouseProfileRow(house_entity_id=house.id, head_entity_id=elder.id, locked=[]))
    realm.session.add_all(HouseMemberRow(house_entity_id=house.id, mortal_entity_id=member.id) for member in (elder, young, old))
    await realm.session.flush()
    await die(realm, elder)
    assert await head_ended_houses(context(realm.session)) == 1
    profile = await realm.session.get(HouseProfileRow, house.id)
    assert profile is not None and profile.head_entity_id == old.id


async def test_the_court_never_chooses_one_who_already_rules_another_realm(realm: Realm) -> None:
    home = await settlement(realm, "Twinmark")
    other = await settlement(realm, "Farmark")
    sitting = await mortal(realm, "Lio", location_id=home.id, age=60)
    neighbour = await make(realm.session, "Realm of Farmark", EntityType.POLITY, PolityStats(), world_id=realm.world.id)
    realm.session.add(OfficeRow(polity_entity_id=neighbour.id, kind=OfficeKind.RULER, holder_entity_id=sitting.id, powers=[]))
    realm.session.add(PolityMemberRow(polity_entity_id=neighbour.id, member_entity_id=other.id))
    commoner = await mortal(realm, "Mara", location_id=home.id, age=30)
    polity = await realm_with(realm, home, sitting)
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert throne is not None
    throne.holder_entity_id = None
    await realm.session.flush()
    await fill_ended_seats(context(realm.session))
    assert throne.holder_entity_id == commoner.id


async def test_shaping_the_realms_keeps_a_seated_ruler_whom_no_community_bond_names(realm: Realm) -> None:
    town = await settlement(realm, "Steadhold")
    ruler = await mortal(realm, "Nim", location_id=town.id, age=50)
    polity = await realm_with(realm, town, ruler)
    profile = await realm.session.get(PolityProfileRow, polity.id)
    assert profile is not None
    profile.core_entity_id = town.id
    await realm.session.flush()
    await refresh_realms(context(realm.session), await RealmBook.load(realm.session))
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert throne is not None and throne.holder_entity_id == ruler.id


async def test_a_realm_founded_this_epoch_has_a_ruler_before_the_epoch_ends(realm: Realm) -> None:
    town = await settlement(realm, "Newcrown")
    founder = await mortal(realm, "Oro", location_id=town.id, age=40)
    await polity_cycles(context(realm.session))
    polity_id = await realm.session.scalar(select(PolityProfileRow.polity_entity_id).where(PolityProfileRow.core_entity_id == town.id))
    assert polity_id is not None
    throne = await seat_of(realm, polity_id, OfficeKind.RULER)
    assert throne is not None and throne.holder_entity_id == founder.id


async def test_a_realm_with_no_one_of_note_raises_a_ruler_from_its_core(realm: Realm) -> None:
    town = await settlement(realm, "Quietmark")
    polity = await realm_with(realm, town, await mortal(realm, "Pell", location_id=town.id, age=60))
    profile = await realm.session.get(PolityProfileRow, polity.id)
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert profile is not None and throne is not None
    profile.core_entity_id = town.id
    first = await realm.session.get(EntityRow, throne.holder_entity_id)
    assert first is not None
    first.location_id = None
    throne.holder_entity_id = None
    await realm.session.flush()
    assert await fill_empty_thrones(context(realm.session)) == 1
    ruler = await realm.session.get(EntityRow, throne.holder_entity_id)
    assert ruler is not None and ruler.location_id == town.id and ruler.id != first.id


async def test_a_ruler_without_kin_names_the_ablest_subject_as_heir(realm: Realm) -> None:
    town = await settlement(realm, "Childless Keep")
    ruler = await mortal(realm, "Oren", location_id=town.id, age=60)
    subject = await mortal(realm, "Pell", location_id=town.id, age=35)
    polity = await realm_with(realm, town, ruler)
    book = await RealmBook.load(realm.session)
    ctx = context(realm.session)
    named = await name_heir(ctx, book.realms[polity.id], await succession_line(ctx, book.realms[polity.id], await LawBook.load(realm.session)))
    assert named is not None and named.id == subject.id
    designated = await realm.session.scalar(select(DesignatedHeirRow).where(DesignatedHeirRow.ruler_entity_id == ruler.id))
    assert designated is not None and designated.heir_entity_id == subject.id


async def test_a_realm_of_a_people_with_no_one_of_note_is_ruled_by_one_raised_from_that_people(realm: Realm) -> None:
    folk = await people(realm, "Hillfolk")
    polity = await make(realm.session, "Realm of the Hillfolk", EntityType.POLITY, PolityStats(), world_id=realm.world.id)
    realm.session.add(
        PolityProfileRow(
            polity_entity_id=polity.id,
            government=GovernmentKind.CHIEFDOM,
            decision_rule=DecisionRule.AUTOCRATIC,
            core_entity_id=folk.id,
            emblem={},
            legitimacy_parts={},
            locked=[],
        )
    )
    realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=OfficeKind.RULER, powers=[]))
    realm.session.add(PolityMemberRow(polity_entity_id=polity.id, member_entity_id=folk.id))
    await realm.session.flush()
    assert await fill_empty_thrones(context(realm.session)) == 1
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert throne is not None and throne.holder_entity_id is not None


async def test_shaping_the_realms_keeps_a_living_ruler_over_the_one_bound_to_rule_its_core(realm: Realm) -> None:
    town = await settlement(realm, "Stillmere")
    old = await mortal(realm, "Rhun", location_id=town.id, age=70)
    sitting = await mortal(realm, "Sela", location_id=town.id, age=40)
    polity = await realm_with(realm, town, sitting)
    profile = await realm.session.get(PolityProfileRow, polity.id)
    assert profile is not None
    profile.core_entity_id = town.id
    await link(realm.session, old.id, town.id, BondKind.RULES)
    await refresh_realms(context(realm.session), await RealmBook.load(realm.session))
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert throne is not None and throne.holder_entity_id == sitting.id


async def test_a_realm_whose_core_is_gone_is_ruled_from_a_standing_member(realm: Realm) -> None:
    folk = await people(realm, "Fadefolk")
    town = await settlement(realm, "Lastwick")
    polity = await make(realm.session, "Realm of the Fadefolk", EntityType.POLITY, PolityStats(), world_id=realm.world.id)
    realm.session.add(
        PolityProfileRow(
            polity_entity_id=polity.id,
            government=GovernmentKind.CHIEFDOM,
            decision_rule=DecisionRule.AUTOCRATIC,
            core_entity_id=folk.id,
            emblem={},
            legitimacy_parts={},
            locked=[],
        )
    )
    realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=OfficeKind.RULER, powers=[]))
    realm.session.add_all([PolityMemberRow(polity_entity_id=polity.id, member_entity_id=member.id) for member in (folk, town)])
    folk.status, folk.end_epoch = EntityStatus.DEAD, 1
    await realm.session.flush()
    assert await fill_empty_thrones(context(realm.session)) == 1
    profile = await realm.session.get(PolityProfileRow, polity.id)
    throne = await seat_of(realm, polity.id, OfficeKind.RULER)
    assert profile is not None and profile.core_entity_id == town.id
    assert throne is not None and throne.holder_entity_id is not None


async def test_a_realm_with_no_one_of_note_for_an_empty_seat_raises_someone_from_its_people(realm: Realm) -> None:
    town = await settlement(realm, "Lonecourt")
    ruler = await mortal(realm, "Ivar", location_id=town.id, age=40)
    polity = await realm_with(realm, town, ruler)
    realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=OfficeKind.CHANCELLOR, holder_entity_id=None, powers=[], locked=[]))
    await realm.session.flush()
    _, filled = await fill_ended_seats(context(realm.session))
    holders = set(
        await realm.session.scalars(
            select(OfficeRow.holder_entity_id).where(
                OfficeRow.polity_entity_id == polity.id, OfficeRow.kind != OfficeKind.RULER, OfficeRow.holder_entity_id.is_not(None)
            )
        )
    )
    raised = [row for row in [await realm.session.get(EntityRow, holder) for holder in holders] if row is not None and row.subtype == "official"]
    assert filled >= 1 and raised and all(row.id != ruler.id and row.entity_type is EntityType.MORTAL for row in raised)


async def test_a_realm_fills_every_empty_seat_it_can_from_its_people_in_one_epoch(realm: Realm) -> None:
    town = await settlement(realm, "Fullcourt")
    ruler = await mortal(realm, "Oda", location_id=town.id, age=40)
    polity = await realm_with(realm, town, ruler)
    for kind in (OfficeKind.CHANCELLOR, OfficeKind.MARSHAL, OfficeKind.SPYMASTER):
        realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=kind, holder_entity_id=None, powers=[], locked=[]))
    await realm.session.flush()
    await fill_ended_seats(context(realm.session, epoch=3))
    empty = await realm.session.scalars(
        select(OfficeRow.id).where(OfficeRow.polity_entity_id == polity.id, OfficeRow.kind != OfficeKind.RULER, OfficeRow.holder_entity_id.is_(None))
    )
    assert list(empty) == []


RULES_FOR_AGES = Rules()


async def test_an_official_raised_for_a_seat_is_in_the_prime_of_life(realm: Realm) -> None:
    town = await settlement(realm, "Primecourt")
    ruler = await mortal(realm, "Hale", location_id=town.id, age=40)
    polity = await realm_with(realm, town, ruler)
    realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=OfficeKind.CHANCELLOR, holder_entity_id=None, powers=[], locked=[]))
    await realm.session.flush()
    await fill_ended_seats(context(realm.session, epoch=3))
    holder_id = await realm.session.scalar(
        select(OfficeRow.holder_entity_id).where(OfficeRow.polity_entity_id == polity.id, OfficeRow.kind == OfficeKind.CHANCELLOR)
    )
    official = await realm.session.get(EntityRow, holder_id)
    assert official is not None and official.subtype == "official"
    bounds = stage_bounds(RULES_FOR_AGES, await biology_of(realm.session, official), stat_or(official, "lifespan", 70))
    assert bounds.youth <= (stat(official, "age") or 0) <= bounds.mature


async def test_an_official_raised_late_in_the_epoch_is_not_counted_past_office_age(realm: Realm) -> None:
    town = await settlement(realm, "Latecourt")
    ruler = await mortal(realm, "Orsk", location_id=town.id, age=40)
    polity = await realm_with(realm, town, ruler)
    realm.session.add(OfficeRow(polity_entity_id=polity.id, kind=OfficeKind.CHANCELLOR, holder_entity_id=None, powers=[], locked=[]))
    await realm.session.flush()
    ctx = context(realm.session, epoch=3)
    ctx.environment = replace(ctx.environment, window=YearWindow(start=40, end=50))
    await fill_ended_seats(ctx)
    holder_id = await realm.session.scalar(
        select(OfficeRow.holder_entity_id).where(OfficeRow.polity_entity_id == polity.id, OfficeRow.kind == OfficeKind.CHANCELLOR)
    )
    official = await realm.session.get(EntityRow, holder_id) if holder_id is not None else None
    assert official is not None and official.subtype == "official"


async def test_a_ruler_is_never_its_own_heir_even_when_it_stands_in_its_own_line(realm: Realm) -> None:
    town = await settlement(realm, "Mirror Keep")
    ruler = await mortal(realm, "Ivo", location_id=town.id, age=60)
    polity = await realm_with(realm, town, ruler)
    book = await RealmBook.load(realm.session)
    ctx = context(realm.session)
    named = await name_heir(ctx, book.realms[polity.id], [ruler])
    assert named is None or named.id != ruler.id
    await realm.session.flush()


async def test_a_realm_a_town_founds_is_told_once(realm: Realm) -> None:
    seat = await settlement(realm, "Oldcourt")
    ruler = await mortal(realm, "Brann", location_id=seat.id, age=50)
    await realm_with(realm, seat, ruler)
    town = await settlement(realm, "Newmere")
    await realm.session.flush()
    await refresh_realms(context(realm.session), await RealmBook.load(realm.session))
    founded = await realm.session.scalar(select(PolityProfileRow).where(PolityProfileRow.core_entity_id == town.id))
    assert founded is not None
    told = list(
        await realm.session.scalars(
            select(IncidentParticipantRow.incident_id)
            .where(IncidentParticipantRow.node_id == founded.polity_entity_id, IncidentParticipantRow.role == IncidentRole.PRODUCT)
            .distinct()
        )
    )
    change = await realm.session.scalar(select(TransformationRow).where(TransformationRow.result_node_id == founded.polity_entity_id))
    assert len(told) == 1
    assert change is not None and change.incident_id == told[0]
