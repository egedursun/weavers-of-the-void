from sqlalchemy import or_, select

from aerona.constants.units import PERCENT
from aerona.core.grammar import spoken
from aerona.db.tables.arcana import LawUpkeepRow
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.entities import EntityFlagRow, EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.arcana import SpellForm
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.mind import SkillKind
from aerona.domain.enums.society import Commodity, NaturalLaw
from aerona.engine.arcana.enchantments import lay_enchantment
from aerona.engine.arcana.vis import purse_of, richest_forms
from aerona.engine.context import TickContext
from aerona.engine.gods.queries import community_of
from aerona.engine.mind.book import skill_level
from aerona.engine.phases.society_economy import society_of
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.numbers import clamp_int


async def needs_of_home(ctx: TickContext, home: EntityRow) -> list[NaturalLaw]:
    needs: list[NaturalLaw] = []
    if (await society_of(ctx.session, ctx.rules, home.id)).stocks[Commodity.FOOD] < ctx.rules.world_effects.hungry_food:
        needs.append(NaturalLaw.BOUNTY)
    foe = await ctx.session.scalar(
        select(BondRow.id)
        .where(BondRow.kind == BondKind.ENEMY, BondRow.state == BondState.ACTIVE, or_(BondRow.source_node_id == home.id, BondRow.target_node_id == home.id))
        .limit(1)
    )
    if foe is not None:
        needs.append(NaturalLaw.WAR_BAN)
    return needs


async def kept_vis(ctx: TickContext, mage: EntityRow, amount: int) -> SpellForm | None:
    for holder in await purse_of(ctx, mage):
        forms = await richest_forms(ctx, holder, amount)
        if forms:
            return forms[0]
    return None


async def mages_enchant(ctx: TickContext) -> int:
    table = ctx.rules.global_enchantments
    keeping = select(LawUpkeepRow.caster_node_id).where(LawUpkeepRow.caster_node_id.is_not(None))
    wizards = select(EntityFlagRow.entity_id).where(EntityFlagRow.flag == EntityFlag.WIZARD)
    mages = await ctx.session.scalars(
        select(EntityRow)
        .where(
            EntityRow.entity_type == EntityType.MORTAL,
            EntityRow.status == EntityStatus.CANON,
            EntityRow.id.in_(wizards),
            EntityRow.id.not_in(keeping),
        )
        .order_by(EntityRow.id)
    )
    atlas = await RegionAtlas.load(ctx.session)
    laid = 0
    for mage in list(mages):
        if held(mage.id):
            continue
        skill = await skill_level(ctx.session, mage.id, SkillKind.SPELLCRAFT)
        home = await community_of(ctx.session, mage) if skill >= table.home_law_skill else None
        if home is None or held(home.id):
            continue
        needs = await needs_of_home(ctx, home)
        if not needs or not ctx.rng(f"mage.enchant.{mage.id}").chance(table.mage_lay_pct):
            continue
        form = await kept_vis(ctx, mage, table.vis_upkeep * table.mage_reserve_epochs)
        if form is None:
            continue
        effect = ctx.rng(f"mage.enchant.effect.{mage.id}").pick(needs)
        await lay_enchantment(
            ctx,
            mage.id,
            name=f"{spoken(effect).capitalize()} of {mage.name}",
            effect=effect,
            world_id=mage.world_id,
            region_id=atlas.top_region(home.id),
            strength=clamp_int(table.mage_strength + skill - table.home_law_skill, 0, PERCENT),
            vis_form=form,
        )
        laid += 1
    return laid
