import warnings
from dataclasses import replace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.medicine import MEDICINE, tier_of
from aerona.constants.units import PERCENT
from aerona.db.fixups import marker_key, settle
from aerona.db.repositories.bonds import BondRepository
from aerona.db.repositories.sons import SonRepository
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.culture import HolderLevelRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.lore import ChronicleRow
from aerona.db.tables.mind import GriefRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.node import NodeBirthRow
from aerona.db.tables.polity import PolityMemberRow, PolityProfileRow
from aerona.db.tables.transform import TransformationRow
from aerona.domain.enums.body import HarmCause
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.domain import Domain
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType, MortalRole
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import LifeStage
from aerona.domain.enums.node import ActorKind
from aerona.domain.enums.polity import DecisionRule, GovernmentKind
from aerona.domain.enums.society import KnowledgeBranch, NaturalLaw
from aerona.domain.models.entity_stats import ItemStats, PolityStats, RegionStats
from aerona.engine.body.hits import Harm
from aerona.engine.context import AgingState, TickContext
from aerona.engine.gods.mortality import ProtectorKind, kill_chance
from aerona.engine.lifecycle.aging import JUDGED_MARK, Outlived, effective_lifespan, is_notable, life_info
from aerona.engine.lifecycle.mortal_death import die, force_death
from aerona.engine.lifecycle.succession import designate_heir, dynasty_root, heir_age
from aerona.engine.lifecycle.wounds import WoundOutcome, apply_hits
from aerona.engine.mortal.life import age_to, of_age_only, refresh_life, sex_of_stats, window_end_pct
from aerona.engine.mortal.profile import ensure_profile
from aerona.engine.phases.mortals import mortal_aging, mortal_fates, mortal_wounds, old_age_fates
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.queries import has_flag
from aerona.engine.primitives.stats import set_stats, stat
from aerona.engine.recording.scope import phase_scope
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, add_flag, bond, entity, knowledge, mortal, natural_law, settlement, son_draft, tuned_rules

HERB_LORE_LEVEL = 2
MEDICINE_LEVELS = 10
HOSPITAL_LEVEL = 6
ANCIENT_RULER_AGE = 140
YOUNG_RULER_AGE = 45
HEIR_WANTED = 20
LATE_IN_EPOCH = 42
RULER_LIFESPAN = 80


SHORT_SPAN = 12


async def test_single_death_path_records_fate_killer_and_heir(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Brookhold", world, world.regions[1])
    king = await mortal(session, "Hadric", world, town.id, age=60)
    await bond(session, king.id, town.id, BondKind.RULES)
    await bond(session, king.id, world.language.id, BondKind.SPEAKS)
    await bond(session, king.id, world.son.id, BondKind.WORSHIPS)
    result = await die(ctx, king, cause="was slain by a rival", killer_id=world.species.id)
    assert result is not None and result.heir is not None
    assert king.status is EntityStatus.DEAD
    assert king.end_epoch == ctx.epoch
    assert "was slain by a rival" in (king.fate_note or "")
    assert stat(king, "death_year") is not None
    heir = result.heir
    assert heir.mortal_role is MortalRole.RULER
    bonds = BondRepository(session)
    assert await bonds.exists_between(heir.id, town.id, BondKind.RULES)
    assert await bonds.exists_between(king.id, heir.id, BondKind.PARENT_OF)
    assert await bonds.exists_between(heir.id, world.son.id, BondKind.WORSHIPS)
    killed = await session.scalar(select(BondRow).where(BondRow.kind == BondKind.KILLED, BondRow.target_node_id == king.id))
    assert killed is not None and killed.source_node_id == world.species.id
    assert await die(ctx, king) is None


async def test_shared_throne_passes_without_an_heir(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Brookhold", world, world.regions[1])
    first = await mortal(session, "Ilsa", world, town.id)
    second = await mortal(session, "Oren", world, town.id)
    await bond(session, first.id, town.id, BondKind.RULES)
    session.add(BondRow(source_node_id=second.id, target_node_id=town.id, kind=BondKind.RULES, epoch=1))
    await session.flush()
    result = await die(ctx, first, natural=True)
    assert result is not None and result.heir is None


async def test_designated_heir_takes_the_throne(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Brookhold", world, world.regions[1])
    queen = await mortal(session, "Maelis", world, town.id)
    chosen = await mortal(session, "Tobin", world, town.id)
    await bond(session, queen.id, town.id, BondKind.RULES)
    await designate_heir(ctx, queen.id, chosen.id)
    result = await die(ctx, queen, natural=True)
    assert result is not None and result.heir == chosen
    assert await BondRepository(session).exists_between(chosen.id, town.id, BondKind.RULES)


def test_dynasty_root_strips_regnal_numbers() -> None:
    assert dynasty_root("Hadric III") == "Hadric"
    assert dynasty_root("Hadric") == "Hadric"


async def test_after_death_soul_items_and_death_gods(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(world_engine={"famous_spirit_chance": 100, "mourning_tradition_chance": 100})
    ctx = await manual_context(session, "after_death", rules)
    underworld = await entity(session, "Deepdark", EntityType.REGION, RegionStats(), world_id=world.world.id)
    underworld.is_underworld = True
    reaper = await SonRepository(session).create(son_draft("Morrow", world.world.id, (Domain.DEATH, Domain.ASH)))
    town = await settlement(session, "Brookhold", world, world.regions[1])
    hero = await mortal(session, "Selda", world, town.id, charisma=90)
    child = await mortal(session, "Pell", world, town.id)
    await bond(session, hero.id, child.id, BondKind.PARENT_OF)
    cup = await entity(session, "Silver Cup", EntityType.ITEM, ItemStats(), world_id=world.world.id, location_id=town.id)
    await bond(session, hero.id, cup.id, BondKind.OWNS)
    essence_before = reaper.essence
    await die(ctx, hero, natural=True)
    bonds = BondRepository(session)
    assert await bonds.exists_between(hero.id, underworld.id, BondKind.SOUL_DESCENDED_TO)
    assert await bonds.exists_between(child.id, cup.id, BondKind.OWNS)
    assert reaper.essence == essence_before + rules.world_effects.death_domain_essence
    spirits = [item for item in await session.scalars(select(BondRow).where(BondRow.target_node_id == hero.id, BondRow.kind == BondKind.DESCENDS_FROM))]
    assert len(spirits) >= 1
    texts = list(await session.scalars(select(ChronicleRow.template_key).where(ChronicleRow.epoch == ctx.epoch)))
    assert {"mortal.spirit", "mortal.spirit_restless"} & set(texts)
    assert "mortal.mourning" in texts


async def test_what_follows_a_death_is_told_as_its_outcome_and_never_before_it(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(world_engine={"famous_spirit_chance": 100, "mourning_tradition_chance": 100})
    ctx = await manual_context(session, "after_death", rules)
    town = await settlement(session, "Fernhold", world, world.regions[1])
    hero = await mortal(session, "Orla", world, town.id, charisma=90)
    await die(ctx, hero, natural=True)
    death = await session.scalar(select(IncidentRow).where(IncidentRow.kind.like("mortal.death%")))
    mourning = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "mortal.mourning"))
    assert death is not None and mourning is not None and mourning.cause_incident_id == death.id
    assert (mourning.year, mourning.season or 0, mourning.day or 0) >= (death.year, death.season or 0, death.day or 0)


async def test_a_spirit_that_rises_from_a_death_is_told_once(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(world_engine={"famous_spirit_chance": 100, "mourning_tradition_chance": 100})
    ctx = await manual_context(session, "after_death", rules)
    town = await settlement(session, "Aldmere", world, world.regions[1])
    hero = await mortal(session, "Tamsin", world, town.id, charisma=90)
    await die(ctx, hero, natural=True)
    spirit = await session.scalar(select(BondRow.source_node_id).where(BondRow.target_node_id == hero.id, BondRow.kind == BondKind.DESCENDS_FROM))
    assert spirit is not None
    telling = list(
        await session.scalars(
            select(IncidentParticipantRow.incident_id)
            .where(IncidentParticipantRow.node_id == spirit, IncidentParticipantRow.role == IncidentRole.PRODUCT)
            .distinct()
        )
    )
    assert len(telling) == 1
    change = await session.scalar(select(TransformationRow).where(TransformationRow.result_node_id == spirit))
    assert change is not None and change.incident_id == telling[0]


async def test_wounds_respect_immortality(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    sage = await mortal(session, "Ivo", world, world.regions[0].id, hp=10)
    assert (await apply_hits(ctx, sage, Harm(4, HarmCause.ACCIDENT, "was hurt"))).outcome is WoundOutcome.WOUNDED
    assert stat(sage, "hp") == 6
    await add_flag(session, sage.id, EntityFlag.IMMORTAL)
    assert (await apply_hits(ctx, sage, Harm(50, HarmCause.ACCIDENT, "was hurt"))).outcome is WoundOutcome.IMMORTAL
    mortal_one = await mortal(session, "Rhea", world, world.regions[0].id, hp=5)
    assert (await apply_hits(ctx, mortal_one, Harm(9, HarmCause.MONSTER, "bled out", killer_id=world.species.id))).outcome is WoundOutcome.DIED
    assert mortal_one.status is EntityStatus.DEAD
    assert (await apply_hits(ctx, world.species, Harm(5, HarmCause.ACCIDENT, "nothing"))).outcome is None


async def test_effective_lifespan_and_life_info(ctx: TickContext, world: CoreWorld, session: AsyncSession, rules: Rules) -> None:
    sage = await mortal(session, "Ivo", world, world.regions[0].id, charisma=90, lifespan=80)
    assert is_notable(rules, sage, set())
    healing = await knowledge(session, world, "Herb Lore", KnowledgeBranch.MEDICINE)
    await bond(session, world.people.id, healing.id, BondKind.KNOWS)
    span = await effective_lifespan(session, rules, sage)
    share = MEDICINE[tier_of(rules.healing, HERB_LORE_LEVEL, 0, False)].lifespan_pct
    assert span.medicine == round(80 * share / PERCENT)
    assert span.effective == 80 + span.medicine
    info = await life_info(session, rules, sage)
    assert info.years_per_epoch == rules.time.years_per_epoch and not info.immortal


async def test_mortal_phase_kills_wounded_and_ages(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    ctx = await manual_context(session, "aging")
    broken = await mortal(session, "Cass", world, world.regions[0].id, hp=0)
    old = await mortal(session, "Wren", world, world.regions[0].id, age=65, lifespan=70)
    young = await mortal(session, "Lio", world, world.regions[0].id, age=10, lifespan=300)
    await mortal_wounds(ctx)
    assert broken.status is EntityStatus.DEAD
    await mortal_aging(ctx)
    assert old.status is EntityStatus.DEAD
    start = world.cosmos.epoch_start_year
    assert stat(old, "age") == 65 + (stat(old, "death_year") or 0) - start
    assert stat(young, "age") == 10 + ctx.rules.time.years_per_epoch


async def test_laws_freeze_or_haunt_the_old(session: AsyncSession, world: CoreWorld) -> None:
    rules = tuned_rules(world_engine={"ghost_chance": 100})
    world.cosmos.epoch = 3
    ctx = await manual_context(session, "laws", rules)
    await natural_law(session, world, "The Returning", NaturalLaw.DEAD_RETURN)
    old = await mortal(session, "Wren", world, world.regions[0].id, age=65, lifespan=70)
    await mortal_aging(ctx)
    assert old.status is EntityStatus.CANON
    assert await has_flag(session, old.id, EntityFlag.GHOST)
    await natural_law(session, world, "Endless Days", NaturalLaw.IMMORTALITY)
    other = await mortal(session, "Ama", world, world.regions[0].id, age=65, lifespan=70)
    await mortal_aging(await manual_context(session, "laws", rules))
    assert stat(other, "age") == 65


async def test_newborn_too_old_is_rejuvenated(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "young")
    newborn = await mortal(session, "Faye", world, world.regions[0].id, age=69, lifespan=70)
    newborn.birth_epoch = ctx.epoch
    await mortal_aging(ctx)
    assert newborn.status is EntityStatus.CANON
    assert (stat(newborn, "age") or 0) < 69


async def test_death_options_and_forced_death(ctx: TickContext, world: CoreWorld, session: AsyncSession, rules: Rules) -> None:
    victim = await mortal(session, "Nell", world, world.regions[0].id)
    await bond(session, victim.id, world.son.id, BondKind.WORSHIPS)
    shield = await entity(session, "Tower Shield", EntityType.ITEM, ItemStats(protection=90), world_id=world.world.id, location_id=world.regions[0].id)
    await bond(session, victim.id, shield.id, BondKind.OWNS)
    chance = await kill_chance(session, rules, victim)
    assert {ProtectorKind.PATRON, ProtectorKind.ITEM} <= {protector.kind for protector in chance.protectors}
    assert rules.death.take_life_min_chance <= chance.percent <= rules.death.take_life_max_chance
    await add_flag(session, victim.id, EntityFlag.IMMORTAL)
    result = await force_death(ctx, victim.id, "was unmade by the Creator")
    assert result.entity.status is EntityStatus.DEAD


async def test_death_raises_a_lifespan_the_mortal_outlived(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    elder = await mortal(session, "Methuselah", world, world.regions[0].id, age=400)
    base = stat(elder, "lifespan") or ctx.rules.world_effects.default_lifespan
    assert base < 400
    await settle(session, marker_key(f"{JUDGED_MARK}{ctx.epoch}"), {"deaths": 0, "judged": []})
    with pytest.warns(Outlived):
        await die(ctx, elder, cause="was struck down", forced=True)
    assert (stat(elder, "lifespan") or 0) >= 400 - round(400 * max(spec.lifespan_pct for spec in MEDICINE.values()) / PERCENT)
    assert ctx.environment.stats.counters[f"{ctx.phase}.lifespans_raised"] == 1


async def test_a_death_in_an_epoch_whose_old_age_was_never_judged_raises_the_span_without_alarm(
    ctx: TickContext, world: CoreWorld, session: AsyncSession
) -> None:
    elder = await mortal(session, "Unjudged Elder", world, world.regions[0].id, age=400)
    with warnings.catch_warnings():
        warnings.simplefilter("error", Outlived)
        await die(ctx, elder, cause="was struck down", forced=True)
    assert ctx.environment.stats.counters[f"{ctx.phase}.lifespans_raised"] == 1


async def test_an_heir_raised_for_a_young_ruler_is_never_older_than_the_ruler_could_have_borne(
    ctx: TickContext, world: CoreWorld, session: AsyncSession
) -> None:
    town = await settlement(session, "Youngmoor", world, world.regions[1])
    king = await mortal(session, "Etsal", world, town.id, age=20)
    await bond(session, king.id, town.id, BondKind.RULES)
    result = await die(ctx, king, cause="was slain by a rival", killer_id=world.species.id)
    assert result is not None and result.heir is not None
    youngest_parent = (stat(king, "lifespan") or ctx.rules.world_effects.default_lifespan) * ctx.rules.fertility.window_start_pct // 100
    assert (stat(result.heir, "age") or 0) <= max(0, 20 - youngest_parent)


async def test_an_heir_raised_for_an_old_ruler_was_born_within_the_ruler_s_fertile_years(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Oldmoor", world, world.regions[1])
    king = await mortal(session, "Orgun", world, town.id, age=168, lifespan=192)
    await bond(session, king.id, town.id, BondKind.RULES)
    result = await die(ctx, king, cause="was slain by a rival", killer_id=world.species.id)
    assert result is not None and result.heir is not None
    oldest_parent = 192 * window_end_pct(ctx.rules, sex_of_stats(king)) // 100
    assert (stat(result.heir, "age") or 0) >= 168 - oldest_parent


async def test_a_land_that_knows_a_little_medicine_never_outlives_one_that_knows_much(world: CoreWorld, session: AsyncSession, rules: Rules) -> None:
    dweller = await mortal(session, "Ivo", world, world.regions[0].id, lifespan=80)
    atlas = await RegionAtlas.load(session)
    region = atlas.top_region(dweller.id)
    assert region is not None
    spans = [(await effective_lifespan(session, rules, dweller, atlas, {region: level})).medicine for level in range(MEDICINE_LEVELS)]
    assert spans == sorted(spans)
    assert spans[0] == 0
    assert spans[1] <= round(80 * max(MEDICINE[tier].lifespan_pct for tier in MEDICINE if tier_of(rules.healing, 1, 0, False) is tier) / PERCENT)


async def test_a_notable_reaches_the_best_medicine_of_its_realm_while_a_commoner_has_only_its_own_towns(
    world: CoreWorld, session: AsyncSession, rules: Rules
) -> None:
    capital = await settlement(session, "Hospital Seat", world, world.regions[0])
    village = await settlement(session, "Far Hamlet", world, world.regions[1])
    polity = await entity(session, "Crown of the Seat", EntityType.POLITY, PolityStats(), world_id=world.world.id)
    session.add(
        PolityProfileRow(
            polity_entity_id=polity.id,
            government=next(iter(GovernmentKind)),
            decision_rule=next(iter(DecisionRule)),
            capital_entity_id=capital.id,
            legitimacy=50,
            stability=50,
            treasury=0,
            debt=0,
            emblem={},
            legitimacy_parts={},
            locked=[],
        )
    )
    for town in (capital, village):
        session.add(PolityMemberRow(polity_entity_id=polity.id, member_entity_id=town.id))
    session.add(HolderLevelRow(holder_entity_id=capital.id, branch=KnowledgeBranch.MEDICINE, level=HOSPITAL_LEVEL, locked=[]))
    await session.flush()
    notable = await mortal(session, "Famed Envoy", world, village.id, charisma=95, lifespan=80)
    commoner = await mortal(session, "Plain Herder", world, village.id, charisma=10, lifespan=80)
    assert is_notable(rules, notable, set()) and not is_notable(rules, commoner, set())
    hospital = round(80 * MEDICINE[tier_of(rules.healing, HOSPITAL_LEVEL, 0, False)].lifespan_pct / PERCENT)
    assert hospital > 0
    assert (await effective_lifespan(session, rules, notable)).medicine == hospital
    assert (await effective_lifespan(session, rules, commoner)).medicine < hospital


async def test_the_heir_of_a_ruler_far_past_their_years_is_of_their_line_and_young_enough_to_live(
    ctx: TickContext, world: CoreWorld, session: AsyncSession
) -> None:
    town = await settlement(session, "Old Seat", world, world.regions[1])
    elder = await mortal(session, "Very Old Monarch", world, town.id, age=ANCIENT_RULER_AGE, lifespan=RULER_LIFESPAN)
    young = await mortal(session, "Young Monarch", world, town.id, age=YOUNG_RULER_AGE, lifespan=RULER_LIFESPAN)
    room = RULER_LIFESPAN - ctx.rules.world_effects.rejuvenate_years_left
    late = heir_age(ctx.rules, elder, HEIR_WANTED, RULER_LIFESPAN)
    assert not late.child and late.age < room
    early = heir_age(ctx.rules, young, HEIR_WANTED, RULER_LIFESPAN)
    assert early.child and early.age < room


async def test_one_who_dies_of_age_is_recorded_at_the_stage_of_their_death(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    ctx = await manual_context(session, "aging")
    young = await mortal(session, "Durr", world, world.regions[0].id, age=13, lifespan=40)
    profile, _ = await ensure_profile(session, young.id, ctx.epoch)
    profile.life_stage = LifeStage.YOUTH
    await mortal_aging(ctx)
    assert young.status is EntityStatus.DEAD and (stat(young, "age") or 0) > 30
    assert profile.life_stage is not LifeStage.YOUTH


async def test_one_fated_to_die_of_age_dies_before_the_epoch_acts_and_is_never_rolled_again(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    base = await manual_context(session, "fates")
    ctx = TickContext(replace(base.environment, aging=AgingState()), session, "fates")
    old = await mortal(session, "Ama", world, world.regions[0].id, age=22, lifespan=22)
    young = await mortal(session, "Pell", world, world.regions[0].id, age=10, lifespan=300)
    assert await old_age_fates(ctx) == 1
    start = world.cosmos.epoch_start_year
    assert old.status is EntityStatus.DEAD and (stat(old, "death_year") or 0) - start < 10 and (stat(old, "age") or 0) < 32
    await mortal_aging(ctx)
    assert young.status is EntityStatus.CANON and stat(young, "age") == 10 + ctx.rules.time.years_per_epoch


async def test_a_death_long_after_a_mortals_span_warns_when_old_age_is_rolled_after_it_acted(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    ctx = await manual_context(session, "late")
    old = await mortal(session, "Orr", world, world.regions[0].id, age=22, lifespan=22)
    await settle(session, marker_key(f"{JUDGED_MARK}{ctx.epoch}"), {"deaths": 0, "judged": []})
    start = world.cosmos.epoch_start_year
    session.add(
        StateChangeRow(
            epoch=ctx.epoch,
            phase="late",
            table_name="entities",
            row_key=str(old.id),
            operation=LedgerOperation.UPDATE,
            actor_kind=ActorKind.ENGINE,
            node_id=old.id,
            field="note",
            year=start + 45,
            before_text="",
            after_text="seen",
        )
    )
    await session.flush()
    with pytest.warns(Outlived):
        await mortal_aging(ctx)


async def test_one_raised_after_old_age_was_judged_this_epoch_dies_past_its_span_without_a_warning(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    ctx = await manual_context(session, "raised.late")
    await settle(session, marker_key(f"{JUDGED_MARK}{ctx.epoch}"), {"deaths": 0, "judged": [], "upto": 0})
    late = await mortal(session, "Ilse", world, world.regions[0].id, age=40, lifespan=22)
    with warnings.catch_warnings():
        warnings.simplefilter("error", Outlived)
        assert await die(ctx, late, cause="was struck down", forced=True) is not None


async def test_an_heir_raised_at_a_death_mourns_the_one_it_follows(world: CoreWorld, session: AsyncSession) -> None:
    ctx = await manual_context(session, "heir")
    town = await settlement(session, "Wakehold", world, world.regions[0])
    ruler = await mortal(session, "Old Ruler", world, town.id, age=60, lifespan=70)
    ruler.mortal_role = MortalRole.RULER
    await bond(session, ruler.id, town.id, BondKind.RULES)
    result = await die(ctx, ruler, cause="was struck down", forced=True)
    assert result is not None and result.heir is not None
    grief = await session.scalar(select(GriefRow).where(GriefRow.mourner_node_id == result.heir.id, GriefRow.deceased_node_id == ruler.id))
    assert grief is not None


async def test_one_who_survives_the_early_judgement_of_age_is_not_judged_again_in_the_same_epoch(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    base = await manual_context(session, "judged")
    early = TickContext(replace(base.environment, aging=AgingState()), session, "judged")
    elder = await mortal(session, "Tamsin", world, world.regions[0].id, age=60, lifespan=400)
    await mortal_fates(early)
    set_stats(elder, lifespan=62)
    later = TickContext(replace(base.environment, aging=AgingState()), session, "survey")
    assert await old_age_fates(later) == 0
    await mortal_aging(later)
    assert elder.status is EntityStatus.CANON


async def test_a_grown_mortal_whose_span_lengthens_stays_grown_and_grows_young_only_when_made_younger(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    ctx = await manual_context(session, "stages")
    elder = await mortal(session, "Veyra", world, world.regions[0].id, age=24, lifespan=70)
    elder.birth_epoch = 1
    profile, _ = await ensure_profile(session, elder.id, ctx.epoch)
    assert await refresh_life(session, ctx.rules, elder, profile) is LifeStage.ADULT
    set_stats(elder, lifespan=400)
    assert await refresh_life(session, ctx.rules, elder, profile) is LifeStage.ADULT
    await age_to(session, ctx.rules, elder, 4)
    assert profile.life_stage is not LifeStage.ADULT


async def test_one_born_this_epoch_whose_span_ends_in_it_is_judged_before_the_epoch_acts(world: CoreWorld, session: AsyncSession) -> None:
    world.cosmos.epoch = 3
    base = await manual_context(session, "fates")
    ctx = TickContext(replace(base.environment, aging=AgingState()), session, "fates")
    start = world.cosmos.epoch_start_year
    brief = await mortal(session, "Brief", world, world.regions[0].id, age=0, lifespan=SHORT_SPAN)
    brief.birth_epoch = world.cosmos.epoch
    session.add(NodeBirthRow(node_id=brief.id, year=start, locked=[]))
    await session.flush()
    assert await old_age_fates(ctx) == 1
    assert brief.status is EntityStatus.DEAD and (stat(brief, "age") or 0) <= SHORT_SPAN * 2


async def test_an_heir_is_born_its_own_age_before_the_death_that_made_it_heir(world: CoreWorld, session: AsyncSession) -> None:
    ctx = await manual_context(session, "heir")
    town = await settlement(session, "Latehold", world, world.regions[0])
    ruler = await mortal(session, "Late Ruler", world, town.id, age=60, lifespan=70)
    ruler.mortal_role = MortalRole.RULER
    await bond(session, ruler.id, town.id, BondKind.RULES)
    died = world.cosmos.epoch_start_year + LATE_IN_EPOCH
    with phase_scope(ctx.environment, "mortal_fates"):
        result = await die(ctx, ruler, natural=True, year=died)
    assert result is not None and result.heir is not None
    born = await session.get(NodeBirthRow, result.heir.id)
    assert stat(ruler, "death_year") == died
    assert born is not None and born.year == died - (stat(result.heir, "age") or 0)


async def test_an_heir_raised_at_a_ruler_s_death_is_made_in_the_year_of_that_death(ctx: TickContext, world: CoreWorld, session: AsyncSession) -> None:
    town = await settlement(session, "Latemoor", world, world.regions[1])
    queen = await mortal(session, "Ysolde", world, town.id, age=60, lifespan=80)
    await bond(session, queen.id, town.id, BondKind.RULES)
    death_year = ctx.epoch * 50 - 5
    result = await die(ctx, queen, natural=True, year=death_year)
    assert result is not None and result.heir is not None
    years = set(
        await session.scalars(
            select(StateChangeRow.year).where(
                StateChangeRow.table_name == "entities", StateChangeRow.operation == LedgerOperation.INSERT, StateChangeRow.node_id == result.heir.id
            )
        )
    )
    assert years == {death_year}


async def test_only_those_of_age_are_held_to_account(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Ward", world, world.regions[0])
    grown = await mortal(session, "Hale", world, town.id, age=40)
    child = await mortal(session, "Pip", world, town.id, age=8)
    session.add_all(
        [
            MortalProfileRow(entity_id=grown.id, life_stage=LifeStage.ADULT, locked=[]),
            MortalProfileRow(entity_id=child.id, life_stage=LifeStage.CHILD, locked=[]),
        ]
    )
    await session.flush()
    assert [row.id for row in await of_age_only(session, [grown, child])] == [grown.id]
