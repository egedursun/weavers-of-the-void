import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.mind import CAREER_SKILLS
from aerona.db.tables.economy import WorkshopDesignRow, WorkshopRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.mind import SkillRow
from aerona.db.tables.renown import ReputationRow
from aerona.domain.enums.entity import EntityStatus, MortalRole
from aerona.domain.enums.mind import SkillSource
from aerona.domain.enums.mortal import LifeStage
from aerona.domain.enums.renown import ReputationAxis
from aerona.domain.models.calendar import epoch_end_year
from aerona.engine.economy.workshop_designs import DESIGN_SKILLS, devise_designs
from aerona.engine.mind.skills import level_cost
from aerona.engine.mortal.course import work_at_trade
from aerona.engine.mortal.profile import ensure_profile
from aerona.engine.primitives.manual import manual_context
from aerona.engine.primitives.stats import set_stats
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, mortal, settlement, tuned_rules


async def test_a_master_of_a_workshops_craft_draws_it_a_better_design(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "designs", tuned_rules(refining={"design_pct": 100}))
    kind, skill = next(iter(DESIGN_SKILLS.items()))
    skilled = await settlement(session, "Masterford", world, world.regions[0])
    unskilled = await settlement(session, "Plainford", world, world.regions[1])
    master = await mortal(session, "Brannoc", world, skilled.id)
    novice = await mortal(session, "Tilde", world, unskilled.id)
    for holder, level in ((master, 80), (novice, 10)):
        session.add(SkillRow(holder_node_id=holder.id, skill=skill, level=level, peak=level, last_used_epoch=1, source=SkillSource.PRACTICE))
    good = WorkshopRow(community_entity_id=skilled.id, kind=kind, level=1, built_epoch=0)
    plain = WorkshopRow(community_entity_id=unskilled.id, kind=kind, level=1, built_epoch=0)
    session.add_all([good, plain])
    await session.flush()
    assert await devise_designs(ctx) == 1
    assert plain.design_id is None and good.design_id is not None
    design = await session.get(WorkshopDesignRow, good.design_id)
    assert design is not None and design.output_pct > 100 and design.quality_bonus > 0 and design.base_kind is kind
    assert await devise_designs(ctx) == 0


async def test_an_artisan_who_works_an_epoch_at_the_trade_can_draw_a_design(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "work", tuned_rules(refining={"design_pct": 100}))
    kind, skill = next((kind, skill) for kind, skill in DESIGN_SKILLS.items() if skill in CAREER_SKILLS[MortalRole.ARTISAN])
    town = await settlement(session, "Workford", world, world.regions[0])
    artisan = await mortal(session, "Orrin", world, town.id, age=30)
    artisan.mortal_role = MortalRole.ARTISAN
    session.add(SkillRow(holder_node_id=artisan.id, skill=skill, level=25, peak=25, last_used_epoch=0, source=SkillSource.PRACTICE))
    session.add(WorkshopRow(community_entity_id=town.id, kind=kind, level=1, built_epoch=0))
    profile, _ = await ensure_profile(session, artisan.id, ctx.epoch)
    profile.life_stage = LifeStage.ADULT
    await session.flush()
    assert await devise_designs(ctx) == 0
    assert await work_at_trade(ctx, artisan, profile) > 0
    level = await session.scalar(select(SkillRow.level).where(SkillRow.holder_node_id == artisan.id, SkillRow.skill == skill))
    assert level is not None and level >= ctx.rules.refining.design_skill
    assert await devise_designs(ctx) == 1


@pytest.mark.parametrize("role", sorted(role for role, trade in CAREER_SKILLS.items() if trade))
async def test_every_trade_is_practised_by_the_work_of_a_year(session: AsyncSession, world: CoreWorld, role: MortalRole) -> None:
    ctx = await manual_context(session, f"work.{role}")
    town = await settlement(session, "Tradeford", world, world.regions[0])
    worker = await mortal(session, "Hale", world, town.id, age=30)
    worker.mortal_role = role
    profile, _ = await ensure_profile(session, worker.id, ctx.epoch)
    profile.life_stage = LifeStage.ADULT
    await session.flush()
    assert await work_at_trade(ctx, worker, profile) > 0


async def test_a_worker_practises_the_trade_of_a_workshop_in_their_own_town(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "worked")
    trade = CAREER_SKILLS[MortalRole.ARTISAN]
    (kind, here), (_, elsewhere) = [(kind, skill) for kind, skill in DESIGN_SKILLS.items() if skill in trade][:2]
    town = await settlement(session, "Anvilmere", world, world.regions[0])
    artisan = await mortal(session, "Brede", world, town.id, age=30)
    artisan.mortal_role = MortalRole.ARTISAN
    session.add(SkillRow(holder_node_id=artisan.id, skill=elsewhere, level=60, peak=60, last_used_epoch=0, source=SkillSource.PRACTICE))
    session.add(SkillRow(holder_node_id=artisan.id, skill=here, level=10, peak=10, last_used_epoch=0, source=SkillSource.PRACTICE))
    session.add(WorkshopRow(community_entity_id=town.id, kind=kind, level=1, built_epoch=0))
    profile, _ = await ensure_profile(session, artisan.id, ctx.epoch)
    profile.life_stage = LifeStage.ADULT
    await session.flush()
    await work_at_trade(ctx, artisan, profile)
    levels = {skill: level for skill, level in await session.execute(select(SkillRow.skill, SkillRow.level).where(SkillRow.holder_node_id == artisan.id))}
    assert levels[here] > 10 and levels[elsewhere] == 60


def test_a_working_life_at_a_trade_makes_a_master_who_can_draw_a_design() -> None:
    rules = Rules()
    worked = rules.skills.per_epoch(rules.skills.work_xp)
    for threshold in (rules.refining.design_skill, rules.research.master_skill):
        assert sum(level_cost(rules, level) for level in range(threshold)) <= worked


async def test_a_master_who_dies_in_the_age_draws_a_design_in_the_years_lived_and_none_after(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "late", tuned_rules(refining={"design_pct": 100}))
    kind, skill = next(iter(DESIGN_SKILLS.items()))
    start = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - ctx.rules.time.years_per_epoch
    shops = []
    for index, lived in enumerate((40, 0)):
        town = await settlement(session, f"Lastford {index}", world, world.regions[index])
        master = await mortal(session, f"Elder Maker {index}", world, town.id)
        set_stats(master, death_year=start + lived)
        master.status, master.end_epoch = EntityStatus.DEAD, ctx.epoch
        session.add(SkillRow(holder_node_id=master.id, skill=skill, level=80, peak=80, last_used_epoch=1, source=SkillSource.PRACTICE))
        shop = WorkshopRow(community_entity_id=town.id, kind=kind, level=1, built_epoch=0)
        session.add(shop)
        shops.append(shop)
    await session.flush()
    assert await devise_designs(ctx) == 1
    drawn = await session.scalar(select(IncidentRow.year).where(IncidentRow.kind == "workshop.designed"))
    assert shops[0].design_id is not None and shops[1].design_id is None and drawn is not None and start <= drawn <= start + 40


async def test_a_master_who_works_at_the_trade_becomes_known_for_it_in_the_town(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "work")
    _kind, skill = next((kind, skill) for kind, skill in DESIGN_SKILLS.items() if skill in CAREER_SKILLS[MortalRole.ARTISAN])
    town = await settlement(session, "Fameford", world, world.regions[0])
    master = await mortal(session, "Tamsin", world, town.id, age=40)
    master.mortal_role = MortalRole.ARTISAN
    session.add(SkillRow(holder_node_id=master.id, skill=skill, level=60, peak=60, last_used_epoch=0, source=SkillSource.PRACTICE))
    profile, _ = await ensure_profile(session, master.id, ctx.epoch)
    profile.life_stage = LifeStage.ADULT
    await session.flush()
    await work_at_trade(ctx, master, profile)
    known = await session.scalar(
        select(ReputationRow.value).where(
            ReputationRow.subject_node_id == master.id, ReputationRow.axis == ReputationAxis.SKILL_RENOWN, ReputationRow.skill == skill
        )
    )
    assert known is not None and known >= 10
