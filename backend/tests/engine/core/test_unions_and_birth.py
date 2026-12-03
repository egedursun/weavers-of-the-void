from dataclasses import replace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.life.collective import CAREER_ROLES
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.faith import CultTenetRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.intimacy import ChildRecognitionRow, IntimacyNormRow, LegitimacyRuleRow, ReproductiveCourseRow, RestraintCustomRow
from aerona.db.tables.mind import CultureEthicRow, CultureValueRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.node import NodeBirthRow
from aerona.db.tables.polity import HouseProfileRow, OathRow
from aerona.db.tables.relations import RelationshipRow
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.collective import RoleKind
from aerona.domain.enums.demography import SexKind
from aerona.domain.enums.entity import EntityStatus, EntityType, MortalRole
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.intimacy import (
    BirthAttendant,
    ChildLegitimacy,
    LegitimacyPath,
    NormEnforcer,
    NormSanction,
    NormStance,
    ParentUnion,
    PostnatalCustom,
    RelationContext,
    RestraintOccasion,
    RestraintRole,
)
from aerona.domain.enums.mind import ActKind, EthicalStance, ValueAxis
from aerona.domain.enums.mortal import LifeStage
from aerona.domain.enums.polity import OathKind, OathStatus
from aerona.domain.enums.relations import RelationType
from aerona.domain.models.calendar import epoch_start_year
from aerona.domain.models.entity_stats import CultStats, HouseStats, revised
from aerona.domain.models.moment import Moment
from aerona.engine.collective.roles import career_open
from aerona.engine.context import AgingState, TickContext
from aerona.engine.intimacy.course import birth_course
from aerona.engine.intimacy.legitimacy import legitimacy_of, legitimate_heirs, parent_union
from aerona.engine.intimacy.norms import NormTally, keep_norms, lover_pairs, outside_union_weight
from aerona.engine.intimacy.recognition import recognise_heirs
from aerona.engine.intimacy.restraint import RestraintTally, break_vows, vow_customs
from aerona.engine.intimacy.seed import seed_intimacy
from aerona.engine.lifecycle.aging import effective_lifespan
from aerona.engine.mortal.kin import partners_of
from aerona.engine.phases.births import couple_chance, deliver, fertile_after, pushed_past_its_slot, spouse_from_the_folk, wed_within_the_community
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.naming import Namer
from aerona.engine.primitives.stats import set_stats, stat
from aerona.engine.recording.moments import epoch_span
from aerona.engine.recording.scope import phase_moment
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, bond, entity, mortal, settlement, tuned_rules


async def home_town(session: AsyncSession, world: CoreWorld) -> int:
    if "town" not in world.extra:
        world.extra["town"] = await settlement(session, "Ardun", world, world.regions[0])
        await bond(session, world.extra["town"].id, world.people.id, BondKind.DESCENDS_FROM)
    return world.extra["town"].id


async def folk(session: AsyncSession, world: CoreWorld, name: str, role: MortalRole | None = None, **profile: object) -> EntityRow:
    being = await mortal(session, name, world, await home_town(session, world))
    being.mortal_role = role
    session.add(MortalProfileRow(entity_id=being.id, locked=[], **profile))
    await session.flush()
    return being


async def lovers(session: AsyncSession, first: EntityRow, second: EntityRow) -> None:
    for holder, subject in ((first, second), (second, first)):
        session.add(
            RelationshipRow(holder_node_id=holder.id, subject_node_id=subject.id, romance=90, kinds=[RelationType.LOVER.value], since_epoch=0, last_epoch=0)
        )
    await session.flush()


async def kinds_of(session: AsyncSession, prefix: str) -> list[str]:
    return list(await session.scalars(select(IncidentRow.kind).where(IncidentRow.kind.startswith(prefix)).order_by(IncidentRow.id)))


def tuned(ctx: TickContext, **values: int) -> TickContext:
    return replace(ctx, environment=replace(ctx.environment, rules=tuned_rules(unions_and_birth=values)))


async def test_a_relation_against_a_forbidden_norm_comes_out_and_is_sanctioned(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    session.add(
        IntimacyNormRow(
            people_entity_id=world.people.id,
            context=RelationContext.BEFORE_UNION,
            stance=NormStance.DISCOURAGED,
            enforcer=NormEnforcer.KIN,
            sanction=NormSanction.FINE,
            locked=[],
        )
    )
    first = await folk(session, world, "Ama", honour=50, wealth=50)
    second = await folk(session, world, "Kel", honour=50, wealth=50)
    await lovers(session, first, second)
    tally = NormTally()
    await keep_norms(tuned(ctx, scandal_pct=100, norm_drift_pct=0), tally)
    shamed = await session.get(MortalProfileRow, first.id)
    assert shamed is not None and shamed.honour < 50 and shamed.wealth < 50
    assert tally.scandals == 1 and tally.sanctions == 1
    assert await kinds_of(session, "unions.") == ["unions.scandal", "unions.sanction"]


async def test_norms_move_toward_the_values_of_their_people(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    session.add_all(CultureValueRow(entity_id=world.people.id, axis=axis, value=90) for axis in (ValueAxis.TRADITION, ValueAxis.PIETY, ValueAxis.HONOUR))
    norm = IntimacyNormRow(people_entity_id=world.people.id, context=RelationContext.WITH_OTHER_KINDS, stance=NormStance.ACCEPTED, locked=[])
    session.add(norm)
    await session.flush()
    await keep_norms(tuned(ctx, norm_drift_pct=100), NormTally())
    assert norm.stance is NormStance.TOLERATED
    assert "unions.norm_changed" in await kinds_of(session, "unions.")


async def test_a_child_without_standing_neither_inherits_nor_holds_office_until_recognised(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    session.add(LegitimacyRuleRow(people_entity_id=world.people.id, parent_union=ParentUnion.UNWED, standing=ChildLegitimacy.NONE, locked=[]))
    first, second = await folk(session, world, "Dun"), await folk(session, world, "Iro")
    child = await folk(session, world, "Pell")
    for parent in (first, second):
        await bond(session, parent.id, child.id, BondKind.PARENT_OF)
    assert await parent_union(session, child.id) is ParentUnion.UNWED
    assert await legitimacy_of(session, child) is ChildLegitimacy.NONE
    assert await legitimate_heirs(session, [child]) == []
    office = next(path for path, role in CAREER_ROLES.items() if role is RoleKind.OFFICE)
    assert not await career_open(session, ctx.rules, child, office)
    session.add(ChildRecognitionRow(child_node_id=child.id, locked=[]))
    await session.flush()
    assert await legitimate_heirs(session, [child]) == [child]


async def test_a_birth_may_go_wrong_and_the_care_after_it_restores(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    session.add(
        ReproductiveCourseRow(people_entity_id=world.people.id, attendant=BirthAttendant.NONE, postnatal=PostnatalCustom.KIN_CARE, rest_months=12, locked=[])
    )
    bearer = await folk(session, world, "Sora", health=80)
    child = await folk(session, world, "Nim")
    await birth_course(tuned(ctx, complication_base_pct=100, complication_harm=30, recovery_health=10), bearer, [child], None)
    profile = await session.get(MortalProfileRow, bearer.id)
    assert profile is not None and profile.health == 61
    assert await kinds_of(session, "birth.") == ["birth.complication", "birth.recovered"]


async def test_customs_of_restraint_bring_vows_and_a_lover_breaks_them(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    session.add(RestraintCustomRow(people_entity_id=world.people.id, role=RestraintRole.CLERGY, strength=100, locked=[]))
    priest = await folk(session, world, "Vael", role=MortalRole.PRIEST)
    await session.flush()
    tally = RestraintTally()
    tight = tuned(ctx, restraint_vow_pct=100)
    await vow_customs(tight, tally)
    assert tally.vowed == 1
    await lovers(session, priest, await folk(session, world, "Orin"))
    await break_vows(tight, await lover_pairs(tight), tally)
    oath = await session.scalar(select(OathRow).where(OathRow.swearer_entity_id == priest.id, OathRow.kind == OathKind.CELIBACY))
    assert oath is not None and oath.status is OathStatus.BROKEN and tally.broken == 1
    assert await kinds_of(session, "unions.vow") == ["unions.vow_taken", "unions.vow_broken"]


async def test_the_standing_of_a_child_born_outside_a_union_follows_how_much_its_people_hold_to_tradition(
    session: AsyncSession, world: CoreWorld, ctx: TickContext
) -> None:
    value = CultureValueRow(entity_id=world.people.id, axis=ValueAxis.TRADITION, value=30)
    session.add(value)
    await session.flush()
    await seed_intimacy(ctx)
    rule = await session.get(LegitimacyRuleRow, (world.people.id, ParentUnion.OUTSIDE_UNION))
    assert rule is not None and rule.standing is ChildLegitimacy.PARTIAL and rule.path is LegitimacyPath.RECOGNITION
    value.value = 0
    await session.flush()
    await seed_intimacy(ctx)
    settled = await session.get(LegitimacyRuleRow, (world.people.id, ParentUnion.OUTSIDE_UNION))
    assert settled is not None and settled.standing is ChildLegitimacy.FULL and settled.path is LegitimacyPath.NONE


async def test_a_people_whose_faith_teaches_asceticism_keeps_a_custom_of_restraint_for_its_ascetics(
    session: AsyncSession, world: CoreWorld, ctx: TickContext
) -> None:
    church = await entity(session, "The Bare Way", EntityType.CULT, CultStats(), world_id=world.world.id)
    await bond(session, church.id, world.son.id, BondKind.WORSHIPS)
    await bond(session, world.people.id, world.son.id, BondKind.WORSHIPS)
    session.add(CultTenetRow(cult_entity_id=church.id, tenet=TenetKind.ASCETICISM, since_epoch=0))
    await session.flush()
    await seed_intimacy(ctx)
    await seed_intimacy(ctx)
    customs = list(await session.scalars(select(RestraintCustomRow).where(RestraintCustomRow.people_entity_id == world.people.id)))
    assert [(row.role, row.occasion) for row in customs] == [(RestraintRole.ASCETIC, RestraintOccasion.ALWAYS)]


async def test_seeding_reads_the_ethics_of_a_people_and_weighs_affairs(session: AsyncSession, world: CoreWorld, ctx: TickContext) -> None:
    session.add(CultureEthicRow(holder_entity_id=world.people.id, act=ActKind.ADULTERY, stance=EthicalStance.UNTHINKABLE, locked=[]))
    await session.flush()
    await seed_intimacy(ctx)
    outside = await session.get(IntimacyNormRow, (world.people.id, RelationContext.OUTSIDE_UNION))
    before = await session.get(IntimacyNormRow, (world.people.id, RelationContext.BEFORE_UNION))
    assert outside is not None and outside.stance is NormStance.FORBIDDEN
    assert before is not None and before.stance is NormStance.TOLERATED
    spouse = await folk(session, world, "Lir")
    assert await outside_union_weight(session, spouse) == 2.0


async def test_a_parent_with_no_child_of_full_standing_has_one_recognised_by_the_way_its_people_allow(
    session: AsyncSession, world: CoreWorld, ctx: TickContext
) -> None:
    session.add(
        LegitimacyRuleRow(
            people_entity_id=world.people.id, parent_union=ParentUnion.UNWED, standing=ChildLegitimacy.NONE, path=LegitimacyPath.PAYMENT, cost=5, locked=[]
        )
    )
    first, second = await folk(session, world, "Avo", wealth=80), await folk(session, world, "Bel", wealth=0)
    child = await folk(session, world, "Cai")
    for parent in (first, second):
        await bond(session, parent.id, child.id, BondKind.PARENT_OF)
    tally = await recognise_heirs(ctx)
    row = await session.get(ChildRecognitionRow, child.id)
    assert tally.recognised == 1 and row is not None and row.sponsor_node_id == first.id and row.path is LegitimacyPath.PAYMENT
    assert await legitimacy_of(session, child) is ChildLegitimacy.FULL
    assert (await recognise_heirs(ctx)).recognised == 0


async def test_an_unwed_head_of_a_house_with_no_lover_weds_someone_of_its_own_community(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "community_wed", tuned_rules(kinship={"community_marriage_chance": 100}))
    heads = [await folk(session, world, name, life_stage=LifeStage.ADULT) for name in ("Ivo Larch", "Mira Sel", "Tobin Ash", "Edda Fenn")]
    for index, head in enumerate(heads):
        house = await entity(session, f"House {index}", EntityType.HOUSE, HouseStats(), world_id=world.world.id)
        session.add(HouseProfileRow(house_entity_id=house.id, founder_entity_id=head.id, head_entity_id=head.id, emblem={}, traits=[], seats=[], locked=[]))
    await session.flush()
    wed = await wed_within_the_community(ctx)
    married = [head for head in heads if await partners_of(session, head.id)]
    assert wed >= 1 and wed <= len(married) <= 2 * wed
    marriages = await session.scalar(select(func.count()).select_from(IncidentRow).where(IncidentRow.kind == "kin.marriage"))
    assert marriages == wed
    assert await wed_within_the_community(ctx) <= len(heads) - wed


async def test_an_unwed_grown_mortal_who_heads_nothing_also_weds_within_its_community(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "community_wed_grown", tuned_rules(kinship={"community_marriage_chance": 100}))
    grown = [await folk(session, world, name, life_stage=LifeStage.ADULT) for name in ("Ivo Larch", "Mira Sel", "Tobin Ash", "Edda Fenn")]
    await session.flush()
    wed = await wed_within_the_community(ctx)
    assert wed >= 1
    married = [being for being in grown if await partners_of(session, being.id)]
    assert len(married) >= 2


async def test_once_the_epoch_has_aged_its_mortals_a_birth_slot_counts_their_age_at_that_year(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "fertile_slot", tuned_rules(kinship={"community_marriage_chance": 100}))
    young = await folk(session, world, "Ivo Larch", life_stage=LifeStage.ADULT)
    set_stats(young, age=30)
    slot = ctx.rules.time.years_per_epoch - 1 - 5
    aged = TickContext(replace(ctx.environment, aging=AgingState(done=True)), session, ctx.phase)
    unaged = TickContext(replace(ctx.environment, aging=AgingState(done=False)), session, ctx.phase)
    assert await fertile_after(aged, young, slot)
    assert not await fertile_after(unaged, young, slot)


async def test_a_mortal_weds_someone_near_its_own_age_before_an_elder(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "community_wed_age", tuned_rules(kinship={"community_marriage_chance": 100}))
    elders = [await folk(session, world, name, life_stage=LifeStage.ADULT) for name in ("Ivo Larch", "Mira Sel", "Tobin Ash", "Edda Fenn")]
    for elder in elders:
        set_stats(elder, age=90)
    young = [await folk(session, world, name, life_stage=LifeStage.ADULT) for name in ("Pia Rook", "Alon Drey")]
    for youth in young:
        set_stats(youth, age=24)
    await session.flush()
    await wed_within_the_community(ctx)
    first, second = young
    assert await partners_of(session, first.id) == [second.id]


async def test_a_mortal_alone_in_its_town_weds_someone_of_its_people_from_another_town(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "community_wed_people", tuned_rules(kinship={"community_marriage_chance": 100}))
    lone = await folk(session, world, "Pia Rook", life_stage=LifeStage.ADULT)
    far_town = await settlement(session, "Brin", world, world.regions[1])
    await bond(session, far_town.id, world.people.id, BondKind.DESCENDS_FROM)
    far = await mortal(session, "Alon Drey", world, far_town.id)
    session.add(MortalProfileRow(entity_id=far.id, locked=[], life_stage=LifeStage.ADULT))
    for being in (lone, far):
        set_stats(being, age=24)
    await session.flush()
    await wed_within_the_community(ctx)
    assert await partners_of(session, lone.id) == [far.id]


async def test_a_couple_bears_by_the_bodies_they_have_now_not_by_a_stale_mark_of_fertility(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "fertility_now", tuned_rules())
    bearer = await folk(session, world, "Pia Rook", life_stage=LifeStage.ADULT, fertility=0)
    begetter = await folk(session, world, "Alon Drey", life_stage=LifeStage.ADULT, fertility=0)
    bearer.stats = revised(bearer.stats, {"age": 24, "sex": SexKind.BEARER.value})
    begetter.stats = revised(begetter.stats, {"age": 26, "sex": SexKind.BEGETTER.value})
    await session.flush()
    assert await couple_chance(ctx, bearer, begetter, BondKind.SPOUSE_OF) > 0


async def test_a_grown_mortal_living_out_in_the_land_weds_within_the_community_there(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "community_wed_land", tuned_rules(kinship={"community_marriage_chance": 100}))
    await home_town(session, world)
    roamer = await folk(session, world, "Wide Walker", life_stage=LifeStage.ADULT)
    roamer.location_id = world.regions[0].id
    match = await folk(session, world, "Hearth Keeper", life_stage=LifeStage.ADULT)
    await session.flush()
    await wed_within_the_community(ctx)
    assert match.id in await partners_of(session, roamer.id)


async def test_one_who_finds_no_suitor_of_note_weds_one_of_the_common_folk(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "folk_wed", tuned_rules(kinship={"community_marriage_chance": 100, "folk_spouse_pct": 100}))
    alone = await folk(session, world, "Sela Brook", life_stage=LifeStage.ADULT)
    assert await wed_within_the_community(ctx) == 1
    partners = await partners_of(session, alone.id)
    assert len(partners) == 1
    spouse = await session.get(EntityRow, partners[0])
    assert spouse is not None and spouse.entity_type is EntityType.MORTAL and stat(spouse, "age") == stat(alone, "age")


def test_a_grown_mortal_with_no_one_of_note_weds_within_an_age_almost_surely() -> None:
    table = Rules().kinship
    wed = table.over_epoch(table.community_marriage_chance) * table.folk_spouse_pct / 100
    assert wed >= 0.75


def test_a_healthy_young_couple_bears_two_children_or_more_in_the_fertile_years_of_an_age() -> None:
    rules = Rules()
    fertile_slots = 20 // rules.fertility.birth_spacing_years
    assert rules.world_engine.birth_chance * fertile_slots / 100 >= 2


async def test_a_spouse_from_the_folk_is_born_when_the_one_it_weds_was(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "folk", tuned_rules(kinship={"folk_spouse_pct": 100}))
    town = await settlement(session, "Weddingford", world, world.regions[0])
    head = await mortal(session, "Olun", world, town.id, age=30)
    session.add(NodeBirthRow(node_id=head.id, year=7, locked=[]))
    await session.flush()
    spouse = await spouse_from_the_folk(ctx, head, town)
    assert spouse is not None
    born = await session.get(NodeBirthRow, spouse.id)
    assert born is not None and born.year == phase_moment(ctx.environment).year - (stat(head, "age") or 0) and stat(spouse, "age") == stat(head, "age")


async def test_a_spouse_of_a_shorter_lived_folk_weds_at_the_same_stage_of_its_own_life(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "folk", tuned_rules(kinship={"folk_spouse_pct": 100}))
    town = await settlement(session, "Shortspan", world, world.regions[0])
    head = await mortal(session, "Elder Varo", world, town.id, age=120, lifespan=150)
    session.add(NodeBirthRow(node_id=head.id, year=7, locked=[]))
    await session.flush()
    spouse = await spouse_from_the_folk(ctx, head, town)
    assert spouse is not None
    own_span = (await effective_lifespan(session, ctx.rules, spouse)).effective
    age = stat(spouse, "age") or 0
    born = await session.get(NodeBirthRow, spouse.id)
    assert own_span < 150 and age <= own_span and age == round(120 * own_span / 150)
    assert born is not None and born.year == phase_moment(ctx.environment).year - age


async def test_a_spouse_from_the_folk_late_in_the_epoch_weds_before_its_own_old_age(session: AsyncSession, world: CoreWorld) -> None:
    opened = await manual_context(session, "folk", tuned_rules(kinship={"folk_spouse_pct": 100}))
    ctx = TickContext(replace(opened.environment, step=0.95), session, opened.phase)
    town = await settlement(session, "Lateford", world, world.regions[0])
    head = await mortal(session, "Old Marn", world, town.id, age=46, lifespan=200)
    session.add(NodeBirthRow(node_id=head.id, year=epoch_start_year(ctx.epoch, ctx.rules.time.years_per_epoch) - 46, locked=[]))
    await session.flush()
    spouse = await spouse_from_the_folk(ctx, head, town)
    assert spouse is not None
    span = (await effective_lifespan(session, ctx.rules, spouse)).effective
    born = await session.get(NodeBirthRow, spouse.id)
    wedding = phase_moment(ctx.environment).year
    assert born is not None and wedding - born.year >= 0 and (wedding - born.year) * 100 < span * ctx.rules.aging.hazard_start_pct


async def test_a_couple_one_of_whom_has_died_bears_no_child(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "births")
    town = await settlement(session, "Widowmere", world, world.regions[0])
    living_one, gone = await mortal(session, "Aldra", world, town.id, age=30), await mortal(session, "Brenn", world, town.id, age=30)
    gone.status, gone.end_epoch = EntityStatus.DEAD, ctx.epoch
    await session.flush()
    assert await deliver(ctx, living_one, gone, Namer(session, ctx.rules), 0.5) == []


async def test_a_birth_pushed_years_past_its_slot_by_an_earlier_one_waits_for_another_epoch(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "births")
    start, span = epoch_span(ctx, whole=True)
    spacing = ctx.rules.fertility.birth_spacing_years
    assert not pushed_past_its_slot(ctx, Moment(start + span // 2), 0.5)
    assert pushed_past_its_slot(ctx, Moment(start + span // 2 + spacing), 0.5)
