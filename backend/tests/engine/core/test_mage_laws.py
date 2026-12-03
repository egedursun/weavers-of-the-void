from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.arcana import LawUpkeepRow, VisStockRow
from aerona.db.tables.divine import NaturalLawProfileRow
from aerona.db.tables.law_grammar import LawExceptionRow
from aerona.db.tables.mind import SkillRow
from aerona.domain.enums.arcana import SpellForm
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import EntityFlag
from aerona.domain.enums.mind import SkillKind, SkillSource
from aerona.domain.enums.society import Commodity, NaturalLaw
from aerona.engine.arcana.mage_laws import mages_enchant
from aerona.engine.divine.law_grammar import spare_chosen
from aerona.engine.phases.society_economy import default_society, save_society
from aerona.engine.primitives.manual import manual_context
from aerona.rules.registry import Rules
from tests.engine.core.factories import CoreWorld, add_flag, bond, mortal, settlement, tuned_rules


async def test_a_mage_of_a_hungry_town_lays_an_enchantment_of_bounty_over_its_land(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Thinharrow", world, world.regions[0])
    society = default_society(Rules())
    society.stocks[Commodity.FOOD] = 5
    await save_society(session, town.id, society)
    mage = await mortal(session, "Orla", world, town.id)
    await add_flag(session, mage.id, EntityFlag.WIZARD)
    session.add(SkillRow(holder_node_id=mage.id, skill=SkillKind.SPELLCRAFT, level=40, peak=40, last_used_epoch=1, source=SkillSource.PRACTICE))
    session.add(VisStockRow(holder_node_id=mage.id, form=next(iter(SpellForm)), amount=40, locked=[]))
    await session.flush()
    ctx = await manual_context(session, "arcana", rules=tuned_rules(global_enchantments={"mage_lay_pct": 100}))
    assert await mages_enchant(ctx) == 1
    law = await session.scalar(select(NaturalLawProfileRow).where(NaturalLawProfileRow.author_node_id == mage.id))
    assert law is not None and law.effect is NaturalLaw.BOUNTY and law.region_entity_id == world.regions[0].id
    upkeep = await session.scalar(select(LawUpkeepRow).where(LawUpkeepRow.caster_node_id == mage.id))
    assert upkeep is not None and upkeep.vis_upkeep > 0
    assert await mages_enchant(ctx) == 0


async def test_a_mage_without_the_vis_to_keep_it_lays_nothing(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Drybrook", world, world.regions[0])
    mage = await mortal(session, "Pell", world, town.id)
    await add_flag(session, mage.id, EntityFlag.WIZARD)
    session.add(SkillRow(holder_node_id=mage.id, skill=SkillKind.SPELLCRAFT, level=40, peak=40, last_used_epoch=1, source=SkillSource.PRACTICE))
    await session.flush()
    ctx = await manual_context(session, "arcana", rules=tuned_rules(global_enchantments={"mage_lay_pct": 100}))
    assert await mages_enchant(ctx) == 0


async def test_a_mage_draws_on_the_vis_its_people_keeps(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Saltwell", world, world.regions[0])
    await bond(session, town.id, world.people.id, BondKind.DESCENDS_FROM)
    society = default_society(Rules())
    society.stocks[Commodity.FOOD] = 5
    await save_society(session, town.id, society)
    mage = await mortal(session, "Ivo", world, town.id)
    await add_flag(session, mage.id, EntityFlag.WIZARD)
    session.add(SkillRow(holder_node_id=mage.id, skill=SkillKind.SPELLCRAFT, level=40, peak=40, last_used_epoch=1, source=SkillSource.PRACTICE))
    session.add(VisStockRow(holder_node_id=world.people.id, form=next(iter(SpellForm)), amount=40, locked=[]))
    await session.flush()
    ctx = await manual_context(session, "arcana", rules=tuned_rules(global_enchantments={"mage_lay_pct": 100}))
    assert await mages_enchant(ctx) == 1


async def test_a_mage_stands_outside_the_law_it_laid(session: AsyncSession, world: CoreWorld) -> None:
    town = await settlement(session, "Ashwell", world, world.regions[0])
    society = default_society(Rules())
    society.stocks[Commodity.FOOD] = 5
    await save_society(session, town.id, society)
    mage = await mortal(session, "Sera", world, town.id)
    await add_flag(session, mage.id, EntityFlag.WIZARD)
    session.add(SkillRow(holder_node_id=mage.id, skill=SkillKind.SPELLCRAFT, level=40, peak=40, last_used_epoch=1, source=SkillSource.PRACTICE))
    session.add(VisStockRow(holder_node_id=mage.id, form=next(iter(SpellForm)), amount=40, locked=[]))
    await session.flush()
    ctx = await manual_context(session, "arcana", rules=tuned_rules(global_enchantments={"mage_lay_pct": 100}, natural_laws={"spare_pct": 100}))
    assert await mages_enchant(ctx) == 1
    law = await session.scalar(select(NaturalLawProfileRow).where(NaturalLawProfileRow.author_node_id == mage.id))
    assert law is not None and await spare_chosen(ctx, law)
    spared = await session.scalar(select(LawExceptionRow).where(LawExceptionRow.law_entity_id == law.law_entity_id))
    assert spared is not None and spared.node_id == mage.id
