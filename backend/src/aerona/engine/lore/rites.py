from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.arcana import COMMANDING_TECHNIQUES, SCHOOL_GRAMMAR, TARGETS
from aerona.catalog.life.domain import STANDING_STATES
from aerona.catalog.lore import DESPERATE_SCHOOLS, DOMAIN_SCHOOLS, RITE_TEMPLATES
from aerona.catalog.mythic import GEAS_ACTS
from aerona.constants.units import PERCENT
from aerona.core.errors import ValidationFailedError
from aerona.core.grammar import an, several, spoken
from aerona.db.fixups import fixup_due
from aerona.db.tables.arcana import RiteGrammarRow
from aerona.db.tables.body import InjuryRow
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.celestial import SkyEventRow, WorldRow
from aerona.db.tables.cosmos import AppliedFixupRow
from aerona.db.tables.culture import CastingRow, ItemEnchantmentRow, RiteEffectRow, RiteProfileRow
from aerona.db.tables.ecology import BeastProfileRow
from aerona.db.tables.entities import EntityFlagRow, EntityRow
from aerona.db.tables.environment import ForcedWeatherRow, LeyLineRow
from aerona.db.tables.faith import PossessionRow, SpiritProfileRow
from aerona.db.tables.foreign_gods import ForeignGodRow
from aerona.db.tables.genetics import GenomeRow
from aerona.db.tables.military import ArmyProfileRow, ArmyUnitRow, CaptiveCohortRow
from aerona.db.tables.mind import SkillRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.db.tables.sons import SonRow
from aerona.db.tables.structures import StructureProfileRow
from aerona.db.tables.warfare import BattleRow, WarSideRow
from aerona.db.write_guard import held
from aerona.domain.enums.affliction import PackageKind, Transmission
from aerona.domain.enums.body import DamageType, HarmCause, InjuryState
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.cosmography import PhenomenonCause, PhenomenonKind, RiftCause
from aerona.domain.enums.couplings import RiteComponent
from aerona.domain.enums.culture import (
    BacklashKind,
    CalendarSlot,
    CustomCatalog,
    MagicSchool,
    MagicSource,
    RiteEffectKind,
    SummonForm,
    Technique,
)
from aerona.domain.enums.discovery import TheoryDomain
from aerona.domain.enums.divine import DomainHook
from aerona.domain.enums.domain import Domain
from aerona.domain.enums.dominion import DivineScale, MagicSiteKind
from aerona.domain.enums.ecology import BeastTemper
from aerona.domain.enums.economy import CommodityKind, GoodsFlow
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.environment import WeatherEffect, WeatherKind
from aerona.domain.enums.eras import EraChannel
from aerona.domain.enums.faith import AfterlifeState, BindingKind, SpiritAlignment, TenetKind
from aerona.domain.enums.lifecycle_end import LifecycleState
from aerona.domain.enums.military import UnitKind
from aerona.domain.enums.mind import ActKind, SkillKind, SkillSource, ValueAxis
from aerona.domain.enums.modifier import IncidentRole, ModifierOp, ModifierSource
from aerona.domain.enums.mythic import GeasLayer, GeasMode
from aerona.domain.enums.polity import LawKind
from aerona.domain.enums.records import FactUnit, InstrumentKind, StepAction, StepOutcome
from aerona.domain.enums.settlement import TreasuryEntry
from aerona.domain.enums.society import NaturalLaw
from aerona.domain.enums.world import SkyEventKind
from aerona.domain.models.entity_stats import RiteStats, SpiritStats
from aerona.engine.arcana.casting import corrupted_effect, shape_casting
from aerona.engine.arcana.grammar import Shape, ensure_grammar, link_factor, members_cost, power_suffices, reaches, window_of, worlds_joined, write_grammar
from aerona.engine.arcana.grammar import cost_factor as grammar_cost
from aerona.engine.arcana.labs import write_lab_text
from aerona.engine.arcana.longevity import begin_longevity
from aerona.engine.arcana.resistance import dispel_force
from aerona.engine.arcana.warping import expose
from aerona.engine.body.afflictions import afflict
from aerona.engine.body.hits import Harm
from aerona.engine.context import TickContext
from aerona.engine.cosmos.beings import banish_near, bind_near
from aerona.engine.cosmos.omens import celestial_rite_pct
from aerona.engine.cosmos.phenomena import form_phenomenon
from aerona.engine.cosmos.rifts import seal_near, tear_toward
from aerona.engine.cosmos.sanity import shift_sanity
from aerona.engine.couplings.rite_body import component_bar, components_of
from aerona.engine.crafts.haunting import bind_spirit
from aerona.engine.crafts.linking import affinity_boost, link_boost, link_strength, true_named
from aerona.engine.divine.decrees import outlawed_schools
from aerona.engine.divine.laws import binds
from aerona.engine.dominion.book import DominionBook
from aerona.engine.dominion.effects import divine_power
from aerona.engine.dominion.sites import found_sites_in
from aerona.engine.ecology.control import commonest_species, spawn_beast
from aerona.engine.economy.stocks import GoodsLedger, holding
from aerona.engine.environment.control import force_weather
from aerona.engine.environment.knowledge import polity_of
from aerona.engine.environment.local import weather_here
from aerona.engine.eras.effects import tech_relief
from aerona.engine.faith.book import faith_tenets, patron_node
from aerona.engine.faith.souls import exorcise, house_of, seal_with, soul_near, unseal_with
from aerona.engine.faith.spirit_bonds import wider_binding
from aerona.engine.folkways.purity import unclean
from aerona.engine.genetics.genome import aptitude, gift_factors
from aerona.engine.gods.interventions import apply_abundance
from aerona.engine.industry.pollution import void_scar
from aerona.engine.interconnect.flows import FlowCategory, flowing
from aerona.engine.intrigue.names import name_power
from aerona.engine.intrigue.sources import hidden_rites
from aerona.engine.lifecycle.states import ended_ids, state_of
from aerona.engine.lifecycle.wounds import apply_hits
from aerona.engine.lore.calendar_slots import slot_open
from aerona.engine.lore.intel import gain_intel
from aerona.engine.lore.kinds import RiteEffectParams, kind_of, params_of
from aerona.engine.lore.research import has_technique
from aerona.engine.lore.truth import theory_factor
from aerona.engine.military.control import add_stack
from aerona.engine.mind.book import set_skill, values_for
from aerona.engine.mind.hooks import judged
from aerona.engine.mortal.kin import children_of
from aerona.engine.mortal.learning import practise_subject, school_level
from aerona.engine.mythic.geasa import lay_geas
from aerona.engine.mythic.offices import office_power
from aerona.engine.mythic.servitors import bind_summoned
from aerona.engine.numbers.book import towns_in
from aerona.engine.polity.book import RealmBook
from aerona.engine.polity.governance import spend
from aerona.engine.polity.laws import law_param
from aerona.engine.powers import effects as power_effects
from aerona.engine.powers.sources import patron_pays, rite_draw
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.maturity import of_age_query
from aerona.engine.primitives.modifiers import ModifierDraft, add_modifier
from aerona.engine.primitives.numbers import clamp_int, round_half_up, scaled_cap
from aerona.engine.primitives.queries import add_flag, connect, count_societies, living_entity, partners_of, remove_flag
from aerona.engine.primitives.records import RecordSpec, create_record
from aerona.engine.primitives.stats import headcount, headcount_key, put_stat, set_stats, stat
from aerona.engine.recording.record import StepDraft, record
from aerona.engine.tongues.divine import rite_factor

S = MagicSchool
E = RiteEffectKind
SCHOOL_TECHNIQUES = {S.WARDING: Technique.WARDING, S.SUMMONING: Technique.SUMMONING, S.DEATH: Technique.NECROMANCY, S.BINDING: Technique.SUMMONING}
SCHOOL_WEATHER = {S.ELEMENTAL_WATER: WeatherKind.RAIN, S.STORM: WeatherKind.STORM, S.ILLUSION: WeatherKind.FOG, S.ELEMENTAL_FIRE: WeatherKind.HEAT_WAVE}
SCHOOL_DAMAGE = {
    S.ELEMENTAL_FIRE: DamageType.FIRE,
    S.ELEMENTAL_WATER: DamageType.COLD,
    S.VOID: DamageType.VOID,
    S.STORM: DamageType.MAGIC,
    S.DEATH: DamageType.VOID,
}
SOURCE_BACKLASH = {
    MagicSource.LEY: BacklashKind.INJURY,
    MagicSource.DIVINE: BacklashKind.INJURY,
    MagicSource.BLOOD: BacklashKind.INJURY,
    MagicSource.SOUL: BacklashKind.ESCAPE,
    MagicSource.REAGENT: BacklashKind.INJURY,
    MagicSource.VOID: BacklashKind.LEAK,
}
HOSTILE = frozenset({E.DAMAGE, E.CURSE, E.SCRY})
MADDENING = frozenset({S.MIND, S.ILLUSION, S.DIVINATION})
DARK_SCHOOLS = frozenset({S.BLOOD, S.VOID})
DARK_SOURCES = frozenset({MagicSource.BLOOD, MagicSource.VOID})
DEFAULT_SCHOOLS = (S.DIVINATION, S.EARTH, S.LIFE)
ROW_FIXUP = "lore.rite_profiles"
RITE_POWER_MAX = 10
PHENOMENON_KEY = "region.danger"


class RiteRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    technique: Technique | None = None
    skill: int | None = Field(default=None, ge=0, le=PERCENT)
    place: EntityType | None = None
    ley: bool = False
    war: bool = False
    slot: CalendarSlot | None = None
    sky: SkyEventKind | None = None
    participants: int | None = Field(default=None, ge=0)


def requirements_of(row: RiteProfileRow) -> RiteRequirements:
    try:
        return RiteRequirements.model_validate(row.requirements or {})
    except ValidationError as error:
        raise ValidationFailedError(f"Those are not the requirements of a rite: {error.errors()[0]['msg']}.") from error


def checked_requirements(values: dict[str, int | str | bool]) -> dict[str, int | str | bool]:
    try:
        return RiteRequirements.model_validate(values).model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    except ValidationError as error:
        raise ValidationFailedError(f"Those are not the requirements of a rite: {error.errors()[0]['msg']}.") from error


async def spellcraft(session: AsyncSession, mortal_id: int) -> int:
    level = await session.scalar(
        select(SkillRow.level).where(SkillRow.holder_node_id == mortal_id, SkillRow.skill == SkillKind.SPELLCRAFT).order_by(SkillRow.level.desc()).limit(1)
    )
    return int(level or 0)


async def patron_of(ctx: TickContext, caster: EntityRow) -> int | None:
    found = await patron_node(ctx.session, caster.id)
    if found is None and caster.location_id is not None:
        found = await patron_node(ctx.session, caster.location_id)
    return found


async def patron_domains(ctx: TickContext, caster: EntityRow) -> list[Domain]:
    patron = await patron_of(ctx, caster)
    son = await ctx.session.get(SonRow, patron) if patron is not None else None
    if son is not None:
        return list(son.domains)
    god = await ctx.session.get(ForeignGodRow, patron) if patron is not None else None
    return [domain for domain in (god.domain_primary, god.domain_secondary) if domain is not None] if god is not None else []


async def schools_for(ctx: TickContext, caster: EntityRow) -> list[MagicSchool]:
    found: list[MagicSchool] = []
    for domain in await patron_domains(ctx, caster):
        found.extend(DOMAIN_SCHOOLS.get(domain, ()))
    values = await values_for(ctx.session, caster.id)
    if values.get(ValueAxis.MERCY, 0) <= ctx.rules.rites.desperate_mercy:
        found.extend(sorted(DESPERATE_SCHOOLS))
    allowed = []
    for school in dict.fromkeys([*found, *DEFAULT_SCHOOLS]):
        technique = SCHOOL_TECHNIQUES.get(school)
        if technique is None or await has_technique(ctx.session, caster.location_id, technique):
            allowed.append(school)
    return allowed


async def rite_of(ctx: TickContext, school: MagicSchool) -> tuple[EntityRow, RiteProfileRow] | None:
    rows = await ctx.session.scalars(select(RiteProfileRow).where(RiteProfileRow.school == school).order_by(RiteProfileRow.rite_entity_id))
    gone = await ended_ids(ctx.session)
    for row in rows:
        rite = await living_entity(ctx.session, row.rite_entity_id) if row.rite_entity_id not in gone else None
        if rite is not None:
            return rite, row
    return None


def profile_for(ctx: TickContext, rite: EntityRow, school: MagicSchool, inventor_id: int | None) -> RiteProfileRow:
    template = RITE_TEMPLATES[school]
    row = RiteProfileRow(
        rite_entity_id=rite.id,
        school=school,
        source=template.source,
        requirements={"technique": SCHOOL_TECHNIQUES[school].value} if school in SCHOOL_TECHNIQUES else {},
        cost={},
        power=template.power,
        backlash_chance=clamp_int(template.power * ctx.rules.backlash.per_power_pct, 0, PERCENT),
        backlash=BacklashKind.MADNESS if school in MADDENING else SOURCE_BACKLASH[template.source],
        holy=template.source is MagicSource.DIVINE,
        heretical=school in DESPERATE_SCHOOLS,
        inventor_entity_id=inventor_id,
        forbidden_by=[],
        locked=[],
    )
    row.cost = cost_of(ctx, row, priced=False)
    ctx.session.add(row)
    for effect, magnitude in template.effects:
        ctx.session.add(
            RiteEffectRow(rite_entity_id=rite.id, effect=effect, magnitude=magnitude, damage_type=SCHOOL_DAMAGE.get(school) if effect is E.DAMAGE else None)
        )
    return row


async def devise(ctx: TickContext, school: MagicSchool, inventor: EntityRow) -> tuple[EntityRow, RiteProfileRow]:
    template = RITE_TEMPLATES[school]
    rite = await create_record(
        ctx,
        RecordSpec(
            name=template.name,
            entity_type=EntityType.RITE,
            stats=RiteStats(power=template.power, castings=0),
            body=f"A rite of the {spoken(school)} school, first worked by {inventor.name}.",
            power=template.power,
            world_id=inventor.world_id,
            location_id=inventor.location_id,
        ),
    )
    row = profile_for(ctx, rite, school, inventor.id)
    await connect(ctx.session, inventor.id, rite.id, BondKind.OWNS, ctx.epoch, description="devised")
    if inventor.entity_type is EntityType.MORTAL:
        level = await spellcraft(ctx.session, inventor.id)
        ctx.session.add(
            SkillRow(
                holder_node_id=inventor.id,
                skill=SkillKind.SPELLCRAFT,
                subject_node_id=rite.id,
                level=level,
                peak=level,
                last_used_epoch=ctx.epoch,
                source=SkillSource.PRACTICE,
            )
        )
        await ctx.session.flush()
        await write_lab_text(ctx, rite, inventor)
    return rite, row


def cost_of(ctx: TickContext, row: RiteProfileRow, *, priced: bool) -> dict[str, int]:
    table = ctx.rules.rites
    scale = table.magic_price_pct / PERCENT if priced else 1
    per = {
        MagicSource.DIVINE: ("essence", table.essence_per_power),
        MagicSource.BLOOD: ("blood", table.hp_per_power),
        MagicSource.SOUL: ("souls", 1),
        MagicSource.REAGENT: ("reagents", table.reagents_per_power),
        MagicSource.VOID: ("sanity", table.sanity_per_power),
    }
    if row.source is MagicSource.LEY:
        return {"ley": row.power}
    key, amount = per[row.source]
    return {key: max(1, round_half_up(amount * (1 if row.source is MagicSource.SOUL else row.power) * scale))}


async def priced(ctx: TickContext, caster: EntityRow) -> bool:
    laws = await ctx.laws()
    return laws.has(NaturalLaw.MAGIC_PRICE, caster.world_id)


async def pay_divine(ctx: TickContext, caster: EntityRow, amount: int) -> bool:
    return await patron_pays(ctx, caster, amount)


async def captives_of(ctx: TickContext, caster: EntityRow) -> CaptiveCohortRow | None:
    keepers = [caster.id, *([caster.location_id] if caster.location_id is not None else [])]
    return await ctx.session.scalar(
        select(CaptiveCohortRow).where(CaptiveCohortRow.captor_entity_id.in_(keepers), CaptiveCohortRow.count > 0).order_by(CaptiveCohortRow.id).limit(1)
    )


async def pay_blood(ctx: TickContext, caster: EntityRow, amount: int) -> bool:
    cohort = await captives_of(ctx, caster)
    if cohort is not None:
        taken = min(cohort.count, max(1, amount // ctx.rules.rites.hp_per_captive))
        cohort.count -= taken
        if cohort.origin_entity_id is not None:
            await judged(ctx, caster.id, cohort.origin_entity_id, ActKind.SACRIFICE_OF_PEOPLE, note="captives killed for a rite")
        return True
    harm = Harm(damage=amount, cause=HarmCause.SACRIFICE, death_cause="bled out working a blood rite", source_node_id=caster.id)
    await apply_hits(ctx, caster, harm, lethal=False)
    return True


async def pay_souls(ctx: TickContext, caster: EntityRow, amount: int) -> bool:
    rows = list(
        await ctx.session.scalars(
            select(SpiritProfileRow)
            .where(SpiritProfileRow.state == AfterlifeState.WANDERING, SpiritProfileRow.binding == BindingKind.NONE)
            .order_by(SpiritProfileRow.spirit_entity_id)
            .limit(amount)
        )
    )
    if len(rows) < amount:
        return False
    for row in rows:
        row.state = AfterlifeState.CONSUMED
        spirit = await ctx.session.get(EntityRow, row.spirit_entity_id)
        if spirit is not None:
            spirit.status, spirit.end_epoch = EntityStatus.DESTROYED, ctx.epoch
    return True


async def reagent_sources(ctx: TickContext, home: int) -> list[int]:
    realm = await polity_of(ctx.session, home)
    kin = await towns_in(ctx.session, realm) if realm is not None else []
    partners = (await partners_of(ctx.session, [BondKind.TRADES_WITH], [home]))[home]
    return [town for town in dict.fromkeys([*kin, *sorted(partners)]) if town != home]


async def pay_reagents(ctx: TickContext, caster: EntityRow, amount: int) -> bool:
    home = caster.location_id
    if home is None:
        return False
    ledger = GoodsLedger(ctx.session, ctx.epoch)
    short = amount - await holding(ctx.session, home, CommodityKind.MAGICAL_REAGENTS)
    for source in await reagent_sources(ctx, home) if short > 0 else []:
        short -= await ledger.move(source, home, CommodityKind.MAGICAL_REAGENTS, short, flow=GoodsFlow.TRADE)
        if short <= 0:
            break
    taken = await ledger.take_units(home, CommodityKind.MAGICAL_REAGENTS, amount, GoodsFlow.CONSUMPTION)
    return taken >= amount


async def pay_sanity(ctx: TickContext, caster: EntityRow, amount: int) -> bool:
    shift_sanity(ctx.rules, caster, -amount)
    return True


async def pay_ley(ctx: TickContext, caster: EntityRow, amount: int) -> bool:
    atlas = await RegionAtlas.load(ctx.session)
    region = await ctx.session.get(EntityRow, atlas.top_region(caster.id) or 0)
    return region is not None and (stat(region, "magic") or 0) >= amount


PAYMENTS: dict[str, Callable[[TickContext, EntityRow, int], Awaitable[bool]]] = {
    "ley": pay_ley,
    "essence": pay_divine,
    "blood": pay_blood,
    "souls": pay_souls,
    "reagents": pay_reagents,
    "sanity": pay_sanity,
}


async def licence(ctx: TickContext, caster: EntityRow, realms: RealmBook) -> bool:
    fee = await law_param(ctx.session, caster.location_id or 0, LawKind.LICENSED_MAGIC, "fee")
    if fee is None:
        return True
    town = await ctx.session.get(SettlementProfileRow, caster.location_id or 0)
    realm = realms.realm_of(caster.location_id)
    if town is None or realm is None or town.treasury < int(fee):
        return False
    town.treasury -= int(fee)
    spend(ctx, realm, int(fee), TreasuryEntry.TAX, f"licence of the mage {caster.name}")
    return True


async def forbidders(ctx: TickContext, caster: EntityRow, realms: RealmBook) -> set[int]:
    found = {caster.id, *([caster.location_id] if caster.location_id is not None else [])}
    realm = realms.realm_of(caster.location_id or caster.id)
    if realm is not None:
        found.add(realm.profile.polity_entity_id)
    patron = await patron_of(ctx, caster)
    if patron is not None:
        found.add(patron)
    cults = await ctx.session.scalars(
        select(BondRow.target_node_id).where(BondRow.source_node_id.in_(list(found)), BondRow.kind == BondKind.MEMBER_OF, BondRow.state == BondState.ACTIVE)
    )
    found.update(cults)
    return found


async def lawful(ctx: TickContext, caster: EntityRow, row: RiteProfileRow, realms: RealmBook) -> str | None:
    home = caster.location_id or 0
    tenets = await faith_tenets(ctx.session, home)
    if row.forbidden_by and set(row.forbidden_by) & await forbidders(ctx, caster, realms):
        return "it is forbidden here"
    if TenetKind.ANTI_MAGIC in tenets and not row.holy:
        return "the faith forbids it"
    level = await law_param(ctx.session, home, LawKind.RITE_RESTRICTIONS, "level")
    if level is not None and row.power * 10 > PERCENT - int(level):
        return "the law restricts so strong a rite"
    if row.heretical and TenetKind.SANCTIFIED_MAGIC in tenets:
        return "the church brands it heresy"
    if row.school in await outlawed_schools(ctx):
        return "the council of the gods outlawed it"
    return None if await licence(ctx, caster, realms) else "no licence"


async def on_ley(ctx: TickContext, caster: EntityRow) -> bool:
    region = (await RegionAtlas.load(ctx.session)).top_region(caster.id)
    if region is None:
        return False
    line = await ctx.session.scalar(
        select(LeyLineRow.id).where((LeyLineRow.region_a_id == region) | (LeyLineRow.region_b_id == region), LeyLineRow.severed.is_(False)).limit(1)
    )
    return line is not None


async def gathering(ctx: TickContext, caster: EntityRow) -> int:
    if caster.entity_type is EntityType.MORTAL:
        return 1
    return headcount(caster) or int(stat(caster, "followers") or 0)


async def at_war(ctx: TickContext, caster: EntityRow) -> bool:
    sides = [caster.id, *([caster.location_id] if caster.location_id is not None else [])]
    return await ctx.session.scalar(select(WarSideRow.war_id).where(WarSideRow.entity_id.in_(sides), WarSideRow.left_epoch.is_(None)).limit(1)) is not None


async def slot_closed(ctx: TickContext, caster: EntityRow, slot: CalendarSlot | None) -> str | None:
    if slot is None:
        return None
    return (await slot_open(ctx, caster.world_id, slot, caster.id)).reason


async def sky_shows(ctx: TickContext, kind: str) -> bool:
    return await ctx.session.scalar(select(SkyEventRow.id).where(SkyEventRow.kind == kind, SkyEventRow.epoch == ctx.epoch).limit(1)) is not None


async def unmet(ctx: TickContext, caster: EntityRow, row: RiteProfileRow) -> str | None:
    need = requirements_of(row)
    home = await living_entity(ctx.session, caster.location_id)
    mortal = caster.entity_type is EntityType.MORTAL
    checks = (
        (
            need.technique is not None and not await has_technique(ctx.session, caster.location_id or caster.id, Technique(need.technique)),
            "the technique is unknown here",
        ),
        (need.skill is not None and mortal and await spellcraft(ctx.session, caster.id) < need.skill, "the caster's spellcraft is too weak"),
        (need.place is not None and (home is None or home.entity_type is not EntityType(need.place)), "it must be worked in another kind of place"),
        (need.ley and not await on_ley(ctx, caster), "it needs a ley line"),
        (need.sky is not None and not await sky_shows(ctx, str(need.sky)), "the sky does not show the sign it needs"),
        (need.war and not await at_war(ctx, caster), "it is worked only in a time of war"),
        (need.participants is not None and await gathering(ctx, caster) < need.participants, "too few take part"),
        (mortal and await unclean(ctx.session, caster.id), "the caster is unclean in the eyes of their people"),
        (await state_of(ctx.session, row.rite_entity_id) is LifecycleState.LOST, "no one living knows that rite and no text of it survives"),
    )
    reason = next((reason for failed, reason in checks if failed), None)
    if reason is None:
        reason = await slot_closed(ctx, caster, CalendarSlot(need.slot) if need.slot is not None else None)
    return reason if reason is not None else (await component_bar(ctx, caster, row.rite_entity_id)).reason


async def dominion_price(ctx: TickContext, caster: EntityRow, row: RiteProfileRow) -> float:
    atlas = await RegionAtlas.load(ctx.session)
    region = atlas.top_region(caster.id)
    book = await DominionBook.load(ctx.session)
    patron = await patron_of(ctx, caster)
    factor = book.cost_factor(ctx.rules, patron, region) if patron is not None else 1.0
    death = max(0, -book.scale_at(ctx.rules, region, DivineScale.GROWTH))
    if row.school is MagicSchool.DEATH and death:
        factor *= max(0.0, 1 - death * ctx.rules.dominion.necromancy_per_step_pct / PERCENT)
    return factor


async def pay(ctx: TickContext, caster: EntityRow, row: RiteProfileRow) -> bool:
    factor = await dominion_price(ctx, caster, row) * grammar_cost(ctx.rules, await ensure_grammar(ctx.session, ctx.rules, row))
    for key, amount in cost_of(ctx, row, priced=await priced(ctx, caster)).items():
        if not await PAYMENTS[key](ctx, caster, max(1, round_half_up(amount * factor))):
            return False
    bloodless = not await binds(ctx, NaturalLaw.MAGIC_REQUIRES_BLOOD, caster)
    return bloodless or await pay_blood(ctx, caster, row.power * ctx.rules.natural_laws.blood_per_power)


async def victim_in(ctx: TickContext, place_id: int) -> EntityRow | None:
    statement = select(EntityRow).where(
        await present_among(ctx.session, [place_id]), EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON
    )
    return await ctx.session.scalar(statement.order_by(EntityRow.id).limit(1))


async def wandering_near(ctx: TickContext, place_id: int) -> SpiritProfileRow | None:
    mortals = select(EntityRow.id).where(await present_among(ctx.session, [place_id]), EntityRow.entity_type == EntityType.MORTAL)
    statement = select(SpiritProfileRow).where(
        SpiritProfileRow.state == AfterlifeState.WANDERING, SpiritProfileRow.binding == BindingKind.NONE, SpiritProfileRow.origin_mortal_id.in_(mortals)
    )
    return await ctx.session.scalar(statement.order_by(SpiritProfileRow.spirit_entity_id).limit(1))


@dataclass(frozen=True)
class Working:
    caster: EntityRow
    target: EntityRow | None
    effect: RiteEffectRow
    magnitude: int
    row: RiteProfileRow


async def do_damage(ctx: TickContext, work: Working) -> str | None:
    target = work.target
    victim = target if target is not None and target.entity_type is EntityType.MORTAL else (await victim_in(ctx, target.id) if target is not None else None)
    if victim is None:
        return None
    kind = work.effect.damage_type or SCHOOL_DAMAGE.get(work.row.school, DamageType.MAGIC)
    harm = Harm(
        damage=work.magnitude * ctx.rules.rites.damage_per_power,
        cause=HarmCause.CURSE,
        death_cause="struck down by a rite",
        damage_type=kind,
        killer_id=work.caster.id,
        source_node_id=work.caster.id,
    )
    await apply_hits(ctx, victim, harm)
    return f"struck {victim.name} with {spoken(kind)}"


async def do_heal(ctx: TickContext, work: Working) -> str | None:
    place = work.caster.location_id or 0
    mortals = select(EntityRow.id).where(
        await present_among(ctx.session, [place]), EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON
    )
    wounds = list(
        await ctx.session.scalars(
            select(InjuryRow)
            .where(InjuryRow.bearer_node_id.in_(mortals), InjuryRow.state != InjuryState.LETHAL, InjuryRow.function_loss > 0)
            .order_by(InjuryRow.id)
        )
    )
    restore = work.magnitude * ctx.rules.rites.heal_per_power
    regrow = work.row.power >= ctx.rules.rites.regrow_power
    regrown = 0
    for wound in wounds[: work.magnitude]:
        if regrow and wound.state is InjuryState.PERMANENT:
            wound.function_loss, wound.state = 0, InjuryState.HEALED_SCAR
            regrown += 1
        else:
            wound.function_loss = max(0, wound.function_loss - restore)
    if not wounds:
        return None
    return f"mended {several(min(len(wounds), work.magnitude), 'wound', 'wounds')}" + (
        f" and made {several(regrown, 'lost limb', 'lost limbs')} whole" if regrown else ""
    )


async def lasting(ctx: TickContext, casting: CastingRow) -> bool:
    return casting.ended_epoch is None and casting.epoch >= ctx.epoch - max(1, window_of(await ctx.session.get(RiteGrammarRow, casting.rite_entity_id)))


async def countered(ctx: TickContext, region_id: int, caster_id: int | None, power: int) -> EntityRow | None:
    wards = select(RiteEffectRow.rite_entity_id).where(RiteEffectRow.effect == E.WARD)
    found = await ctx.session.scalars(
        select(CastingRow).where(CastingRow.rite_entity_id.in_(wards), CastingRow.succeeded.is_(True), CastingRow.caster_entity_id != (caster_id or 0))
    )
    castings = [casting for casting in found if await lasting(ctx, casting)]
    atlas = await RegionAtlas.load(ctx.session)
    for casting in castings:
        warder = await living_entity(ctx.session, casting.caster_entity_id)
        ward = await ctx.session.get(RiteProfileRow, casting.rite_entity_id)
        if warder is not None and ward is not None and atlas.top_region(warder.id) == region_id and ward.power >= power:
            return warder
    return None


async def do_weather(ctx: TickContext, work: Working) -> str | None:
    if work.row.power < ctx.rules.rites.weather_power:
        return None
    atlas = await RegionAtlas.load(ctx.session)
    region = await ctx.session.get(EntityRow, atlas.top_region(work.target.id if work.target is not None else work.caster.id) or 0)
    kind = SCHOOL_WEATHER.get(work.row.school, WeatherKind.RAIN)
    if region is None or region.entity_type is not EntityType.REGION:
        return None
    warder = await countered(ctx, region.id, work.caster.id, work.row.power)
    if warder is not None:
        return f"the wards of {warder.name} turned the weather aside"
    await force_weather(ctx.session, region, kind, from_epoch=ctx.epoch, epochs=1, season_position=None)
    return f"called {spoken(kind)} over {region.name}"


async def do_curse(ctx: TickContext, work: Working) -> str | None:
    if work.target is None:
        return None
    await add_flag(ctx.session, work.target.id, EntityFlag.CURSED, ctx.epoch)
    await connect(ctx.session, work.caster.id, work.target.id, BondKind.CURSED, ctx.epoch, description=f"by the rite {spoken(work.row.school)}")
    return f"cursed {work.target.name}"


async def do_bless(ctx: TickContext, work: Working) -> str | None:
    home = await living_entity(ctx.session, work.caster.location_id)
    if home is None:
        return None
    await connect(ctx.session, work.caster.id, home.id, BondKind.BLESSED, ctx.epoch, description="by a rite")
    if stat(home, "prosperity") is not None:
        set_stats(home, prosperity=clamp_int((stat(home, "prosperity") or 0) + work.magnitude, 0, PERCENT))
    return f"blessed {home.name}"


async def do_ward(ctx: TickContext, work: Working) -> str | None:
    home = await living_entity(ctx.session, work.caster.location_id)
    if home is None:
        return None
    defense = stat(home, "defense")
    if defense is not None:
        set_stats(home, defense=clamp_int(defense + ctx.rules.intervention_effects.protection_defense_gain, 0, PERCENT))
    await add_flag(ctx.session, home.id, EntityFlag.PROTECTED, ctx.epoch)
    if work.row.power < ctx.rules.cosmic_beings.rite_banish_power:
        return f"warded {home.name}"
    atlas = await RegionAtlas.load(ctx.session)
    region = atlas.top_region(work.caster.id)
    done = [f"warded {home.name}"]
    driven = await banish_near(ctx, region, work.caster.name)
    if driven is not None:
        done.append(f"drove {driven} back to its dimension")
    sealed = await seal_near(ctx, region, work.caster.id)
    if sealed is not None:
        done.append("sealed the rift there")
    return " and ".join(done)


async def do_scry(ctx: TickContext, work: Working) -> str | None:
    if work.target is None or work.caster.location_id is None:
        return None
    region = (await RegionAtlas.load(ctx.session)).top_region(work.target.id)
    warder = await countered(ctx, region, work.caster.id, work.row.power) if region is not None else None
    if warder is not None:
        return f"the wards of {warder.name} hid {work.target.name} from sight"
    await gain_intel(ctx, work.caster.location_id, work.target.id, work.magnitude * ctx.rules.rites.scry_intel)
    return f"scried the secrets of {work.target.name}"


async def bind_by_geas(ctx: TickContext, work: Working) -> str | None:
    target = work.target
    if target is None or target.id == work.caster.id or target.entity_type is not EntityType.MORTAL or held(target.id):
        return None
    rng = ctx.rng(f"rite.geas.{work.caster.id}.{target.id}.{ctx.epoch}")
    if not rng.chance(ctx.rules.geasa.bind_pct):
        return None
    witness = await patron_of(ctx, work.caster)
    await lay_geas(ctx, target, layer_node_id=witness, layer=GeasLayer.RITE, mode=GeasMode.TABOO, act=rng.pick(list(GEAS_ACTS[GeasMode.TABOO])))
    return f"laid a geas on {target.name}"


async def do_bind(ctx: TickContext, work: Working) -> str | None:
    geas = await bind_by_geas(ctx, work)
    if geas is not None:
        return geas
    if work.row.power >= ctx.rules.cosmic_beings.rite_bind_power:
        region = (await RegionAtlas.load(ctx.session)).top_region(work.caster.id)
        bound = await bind_near(ctx, region, work.caster.id, work.caster.name)
        if bound is not None:
            return f"bound {bound} to serve"
    spirit = await wandering_near(ctx, work.caster.location_id or 0)
    if spirit is None or "binding" in spirit.locked:
        return None
    return await bind_wandering(ctx, work, spirit)


async def named_by(ctx: TickContext, spirit: SpiritProfileRow, caster: EntityRow) -> bool:
    if spirit.origin_mortal_id is None:
        return False
    line = await house_of(ctx.session, spirit.origin_mortal_id)
    own = await house_of(ctx.session, caster.id)
    return line is not None and own is not None and line.house_entity_id == own.house_entity_id


async def bind_wandering(ctx: TickContext, work: Working, spirit: SpiritProfileRow) -> str:
    keep = await ctx.session.scalar(
        select(StructureProfileRow.structure_entity_id)
        .where(StructureProfileRow.host_entity_id == work.caster.location_id, StructureProfileRow.construction_state.in_(sorted(STANDING_STATES)))
        .order_by(StructureProfileRow.level.desc(), StructureProfileRow.structure_entity_id)
        .limit(1)
    )
    wider = await wider_binding(ctx, work.caster.id) if work.row.power >= ctx.rules.spirits.wide_bind_power else None
    if await named_by(ctx, spirit, work.caster):
        spirit.binding, spirit.bound_entity_id, spirit.alignment = BindingKind.NAME, work.caster.id, SpiritAlignment.GUARDIAN
        return "bound a spirit of its own line by name"
    if wider is not None:
        spirit.binding, spirit.bound_entity_id, spirit.alignment = wider[0], wider[1], SpiritAlignment.GUARDIAN
        return f"bound a wandering spirit to keep {an(spoken(wider[0]))}"
    if keep is not None:
        spirit.binding, spirit.bound_entity_id, spirit.alignment = BindingKind.STRUCTURE, keep, SpiritAlignment.GUARDIAN
        return "bound a wandering spirit to guard a building"
    spirit.binding, spirit.bound_entity_id, spirit.alignment = BindingKind.PLACE, work.caster.location_id, SpiritAlignment.GUARDIAN
    return "bound a wandering spirit as a guardian"


async def summon_beast(ctx: TickContext, work: Working) -> str | None:
    region = (await RegionAtlas.load(ctx.session)).top_region(work.caster.id)
    species = await commonest_species(ctx, region)
    if species is None:
        return None
    beast = await spawn_beast(ctx, species)
    profile = await ctx.session.get(BeastProfileRow, beast.id)
    if profile is not None:
        profile.temper, profile.bound_to_node_id = BeastTemper.BOUND, work.caster.id
    await connect(ctx.session, work.caster.id, beast.id, BondKind.COMMANDS, ctx.epoch, description="summoned")
    return f"called up {beast.name}"


async def do_summon(ctx: TickContext, work: Working) -> str | None:
    if work.effect.summon_form is SummonForm.BEAST:
        found = await summon_beast(ctx, work)
        if found is not None:
            return found
    if work.effect.summon_form is SummonForm.UNDEAD:
        return await do_raise(ctx, work)
    servant = await create_record(
        ctx,
        RecordSpec(
            name=f"Servant of {work.caster.name}",
            entity_type=EntityType.SPIRIT,
            stats=SpiritStats(),
            body=f"A spirit called across the veil by {work.caster.name}.",
            power=max(1, work.magnitude),
            world_id=work.caster.world_id,
            location_id=work.caster.location_id,
        ),
    )
    ctx.session.add(
        SpiritProfileRow(
            spirit_entity_id=servant.id,
            origin_mortal_id=work.caster.id,
            binding=BindingKind.PERSON,
            bound_entity_id=work.caster.id,
            alignment=SpiritAlignment.GUARDIAN,
            state=AfterlifeState.WANDERING,
        )
    )
    await connect(ctx.session, work.caster.id, servant.id, BondKind.COMMANDS, ctx.epoch, description="summoned")
    if work.row.source is MagicSource.DIVINE:
        await bind_summoned(ctx, servant.id, await patron_of(ctx, work.caster))
    return f"summoned {servant.name}"


async def army_of(ctx: TickContext, caster: EntityRow) -> int | None:
    if caster.entity_type is EntityType.ARMY:
        return caster.id
    armies = select(EntityRow.id).where(EntityRow.entity_type == EntityType.ARMY, EntityRow.status == EntityStatus.CANON)
    return await ctx.session.scalar(
        select(BondRow.target_node_id)
        .where(BondRow.source_node_id == caster.id, BondRow.kind == BondKind.COMMANDS, BondRow.state == BondState.ACTIVE, BondRow.target_node_id.in_(armies))
        .limit(1)
    )


async def claim_battle_dead(ctx: TickContext, wanted: int) -> int:
    battles = await ctx.session.scalars(select(BattleRow).where(BattleRow.epoch >= ctx.epoch - 1).order_by(BattleRow.id))
    claimed = 0
    for battle in battles:
        if claimed >= wanted:
            break
        raised = (battle.magic or {}).get("raised", 0)
        fallen = (battle.winner_losses + battle.loser_losses) * ctx.rules.rites.raise_dead_pct // PERCENT
        free = max(0, fallen - raised)
        take = min(free, wanted - claimed)
        if take > 0:
            battle.magic = {**(battle.magic or {}), "raised": raised + take}
            claimed += take
    return claimed


async def do_raise(ctx: TickContext, work: Working) -> str | None:
    army = await army_of(ctx, work.caster)
    if army is not None:
        count = await claim_battle_dead(ctx, work.magnitude * ctx.rules.rites.undead_per_power)
        if count > 0:
            await add_stack(ctx, army, UnitKind.SUMMONED_HOST, count)
            return f"raised {count} of the battle dead to march again"
    spirit = await wandering_near(ctx, work.caster.location_id or 0)
    if spirit is None:
        return None
    if "binding" in spirit.locked:
        return None
    spirit.binding, spirit.bound_entity_id, spirit.alignment = BindingKind.PERSON, work.caster.id, SpiritAlignment.VENGEFUL
    await connect(ctx.session, work.caster.id, spirit.spirit_entity_id, BondKind.COMMANDS, ctx.epoch, description="raised from the dead")
    return "raised a dead soul to serve"


async def do_fertility(ctx: TickContext, work: Working) -> str | None:
    home = await living_entity(ctx.session, work.caster.location_id)
    if home is None or not headcount(home):
        return None
    born = round_half_up(headcount(home) * work.magnitude / PERCENT / 10)
    if born <= 0:
        return None
    with flowing(FlowCategory.BIRTH):
        put_stat(ctx.rules, home, headcount_key(home), headcount(home) + born)
    return f"quickened {several(born, 'birth', 'births')}"


async def do_harvest(ctx: TickContext, work: Working) -> str | None:
    home = await living_entity(ctx.session, work.caster.location_id)
    if home is None:
        return None
    await apply_abundance(ctx, home)
    return f"blessed the fields of {home.name}"


async def do_seal(ctx: TickContext, work: Working) -> str | None:
    caster, target, row = work.caster, work.target, work.row
    spirit_id = target.id if target is not None and target.entity_type is EntityType.SPIRIT else None
    if spirit_id is None:
        found = await soul_near(ctx, caster.location_id, sealed=False)
        spirit_id = found.spirit_entity_id if found is not None else None
    if spirit_id is None or not await seal_with(ctx, spirit_id, row.power):
        return None
    spirit = await ctx.session.get(EntityRow, spirit_id)
    return f"sealed {spirit.name if spirit is not None else 'a soul'} against return"


async def do_unseal(ctx: TickContext, work: Working) -> str | None:
    caster, target, row = work.caster, work.target, work.row
    spirit_id = target.id if target is not None and target.entity_type is EntityType.SPIRIT else None
    if spirit_id is None:
        found = await soul_near(ctx, caster.location_id, sealed=True)
        spirit_id = found.spirit_entity_id if found is not None else None
    if spirit_id is None:
        return None
    if not await unseal_with(ctx, spirit_id, row.power):
        return "the seal on the soul held"
    spirit = await ctx.session.get(EntityRow, spirit_id)
    return f"broke the seal on {spirit.name if spirit is not None else 'a soul'}"


async def do_exorcise(ctx: TickContext, work: Working) -> str | None:
    caster, target, row = work.caster, work.target, work.row
    host = target if target is not None and target.entity_type is EntityType.MORTAL else await possessed_near(ctx, caster.location_id)
    if host is None:
        return None
    if not await exorcise(ctx, host, row.power):
        return f"the spirit in {host.name} would not go"
    return f"drove the spirit out of {host.name}"


async def possessed_near(ctx: TickContext, place_id: int | None) -> EntityRow | None:
    if place_id is None:
        return None
    hosts = select(PossessionRow.host_entity_id)
    statement = select(EntityRow).where(await present_among(ctx.session, [place_id]), EntityRow.status == EntityStatus.CANON, EntityRow.id.in_(hosts))
    return await ctx.session.scalar(statement.order_by(EntityRow.id).limit(1))


async def do_dispel(ctx: TickContext, work: Working) -> str | None:
    power = max(1, round_half_up(work.magnitude / PERCENT * work.row.power * RITE_POWER_MAX))
    aim = work.target if work.target is not None else work.caster
    ended = 0
    found = await ctx.session.scalars(
        select(CastingRow).where(CastingRow.target_entity_id == aim.id, CastingRow.succeeded.is_(True), CastingRow.caster_entity_id != work.caster.id)
    )
    for casting in list(found):
        other = await ctx.session.get(RiteProfileRow, casting.rite_entity_id)
        if other is not None and other.power < power and await lasting(ctx, casting) and await dispel(ctx, casting.rite_entity_id) is not None:
            ended += 1
    text = await dispel_force(ctx, work.caster, work.target, power)
    return f"{text}; ended {several(ended, 'lasting rite', 'lasting rites')}" if ended else text


async def do_longevity(ctx: TickContext, work: Working) -> str | None:
    target = work.target if work.target is not None and work.target.entity_type is EntityType.MORTAL else work.caster
    grammar = await ensure_grammar(ctx.session, ctx.rules, work.row)
    row = await begin_longevity(ctx, target, grammar.form)
    return f"slowed the ageing of {target.name}" if row is not None else None


async def by_power(ctx: TickContext, work: Working) -> str | None:
    return await power_effects.apply(ctx, work.effect.effect, power_effects.Act(work.caster, work.target, work.magnitude))


EFFECTS: dict[RiteEffectKind, Callable[[TickContext, Working], Awaitable[str | None]]] = {
    E.DAMAGE: do_damage,
    E.HEAL: do_heal,
    E.WEATHER_CHANGE: do_weather,
    E.CURSE: do_curse,
    E.BLESS: do_bless,
    E.WARD: do_ward,
    E.SCRY: do_scry,
    E.BIND: do_bind,
    E.SUMMON: do_summon,
    E.RAISE_DEAD: do_raise,
    E.FERTILITY: do_fertility,
    E.HARVEST_BLESSING: do_harvest,
    E.SEAL_SOUL: do_seal,
    E.UNSEAL_SOUL: do_unseal,
    E.EXORCISE: do_exorcise,
    E.DISPEL: do_dispel,
    E.LONGEVITY: do_longevity,
    E.MOVE_TARGET: by_power,
    E.MOVE_SELF: by_power,
    E.PUSH: by_power,
    E.SHAPE_MATTER: by_power,
    E.READ_RECORD: by_power,
    E.SEIZE_MACHINE: by_power,
    E.ALTER_RECORD: by_power,
    E.SENSE_EMOTION: by_power,
    E.SWAY_EMOTION: by_power,
    E.TURN_FORTUNE: by_power,
    E.DRAIN_LIFE: by_power,
    E.DRAIN_POWER: by_power,
    E.COPY_POWER: by_power,
    E.PROJECT_SELF: by_power,
    E.POSSESS: by_power,
    E.CHANGE_FORM: by_power,
    E.CONCEAL: by_power,
    E.NULLIFY: by_power,
    E.HASTEN: by_power,
    E.SLOW: by_power,
    E.AGE: by_power,
    E.RENEW: by_power,
    E.FORESEE: by_power,
}


def replace_effect(effect: RiteEffectRow, kind: RiteEffectKind) -> RiteEffectRow:
    return RiteEffectRow(
        rite_entity_id=effect.rite_entity_id,
        effect=kind,
        magnitude=effect.magnitude,
        detail=effect.detail,
        damage_type=effect.damage_type,
        summon_form=effect.summon_form,
    )


async def effects_of(ctx: TickContext, rite_id: int) -> list[RiteEffectRow]:
    return list(await ctx.session.scalars(select(RiteEffectRow).where(RiteEffectRow.rite_entity_id == rite_id).order_by(RiteEffectRow.effect)))


async def working(ctx: TickContext, caster: EntityRow, target: EntityRow | None, effect: RiteEffectRow, row: RiteProfileRow) -> Working:
    shaped = await shaped_working(ctx, caster, target, effect, row)
    boost = await celestial_rite_pct(ctx, caster.world_id, row.school)
    return replace(shaped, magnitude=round_half_up(shaped.magnitude * boost)) if boost != 1.0 else shaped


async def shaped_working(ctx: TickContext, caster: EntityRow, target: EntityRow | None, effect: RiteEffectRow, row: RiteProfileRow) -> Working:
    custom = await kind_of(ctx.session, effect.custom_kind_id, CustomCatalog.RITE_EFFECT)
    if custom is None:
        return Working(caster, target, effect, effect.magnitude, row)
    params = params_of(custom, RiteEffectParams)
    shaped_effect = RiteEffectRow(
        rite_entity_id=effect.rite_entity_id,
        effect=effect.effect,
        magnitude=effect.magnitude,
        detail=effect.detail,
        damage_type=DamageType(params.damage_type) if params.damage_type is not None else effect.damage_type,
        summon_form=SummonForm(params.summon_form) if params.summon_form is not None else effect.summon_form,
    )
    return replace(Working(caster, target, shaped_effect, effect.magnitude, row), magnitude=round_half_up(effect.magnitude * params.magnitude_pct / PERCENT))


async def phenomenon(ctx: TickContext, region: EntityRow, cause_id: int | None) -> None:
    table = ctx.rules.backlash
    await force_weather(ctx.session, region, WeatherKind.MAGIC_STORM, from_epoch=ctx.epoch, epochs=table.phenomenon_epochs, season_position=None)
    await add_modifier(
        ctx.session,
        ModifierDraft(
            target_node_id=region.id,
            target_key=PHENOMENON_KEY,
            op=ModifierOp.ADD,
            magnitude=table.phenomenon_danger,
            source_kind=ModifierSource.PHENOMENON,
            reason_key="eternal_storm",
            start_epoch=ctx.epoch,
            end_epoch=ctx.epoch + table.phenomenon_epochs,
            stacking_group="eternal_storm",
            source_node_id=cause_id,
        ),
    )
    await record(ctx, "magic.lasting_storm", roles={IncidentRole.PLACE: region.id}, place=region.id)
    await form_phenomenon(ctx, PhenomenonKind.LASTING_STORM, region, PhenomenonCause.RITE_BACKLASH, cause_node_id=cause_id)


async def backlash(ctx: TickContext, caster: EntityRow, row: RiteProfileRow) -> BacklashKind:
    table = ctx.rules.backlash
    kind = row.backlash
    if row.power >= table.phenomenon_power:
        kind = BacklashKind.PHENOMENON
    if row.school is MagicSchool.BLOOD and ctx.rng(f"blood_backlash.{caster.id}.{ctx.epoch}").chance(ctx.rules.effect_packages.backlash_blood_pct):
        await afflict(ctx, caster, PackageKind.VAMPIRISM, Transmission.RITE)
    if kind is BacklashKind.INJURY:
        await apply_hits(ctx, caster, Harm(damage=table.injury_hp, cause=HarmCause.MAGIC_BACKLASH, death_cause="consumed by a rite gone wrong"))
    elif kind is BacklashKind.MADNESS:
        shift_sanity(ctx.rules, caster, -table.injury_hp)
    elif kind is BacklashKind.LEAK:
        world = await ctx.session.get(WorldRow, caster.world_id or 0)
        if world is not None:
            world.leakage = clamp_int(world.leakage + table.leak_gain, 0, PERCENT)
        region = await ctx.session.get(EntityRow, caster.location_id) if caster.location_id is not None else None
        if (
            region is not None
            and region.entity_type is EntityType.REGION
            and ctx.rng(f"backlash_wound.{caster.id}").chance(ctx.rules.phenomena.backlash_chance)
        ):
            await form_phenomenon(ctx, PhenomenonKind.OUTSIDE_OPENING, region, PhenomenonCause.RITE_BACKLASH)
        if world is not None and ctx.rng(f"backlash_rift.{caster.id}.{ctx.epoch}").chance(ctx.rules.rifts.backlash_chance):
            torn = region if region is not None and region.entity_type is EntityType.REGION else None
            await tear_toward(ctx, world, torn, RiftCause.RITE_BACKLASH, by_node_id=caster.id)
    elif kind is BacklashKind.ESCAPE:
        bound = await ctx.session.scalar(select(SpiritProfileRow).where(SpiritProfileRow.bound_entity_id == caster.id).limit(1))
        if bound is not None:
            bound.binding, bound.bound_entity_id, bound.alignment = BindingKind.NONE, None, SpiritAlignment.VENGEFUL
    else:
        atlas = await RegionAtlas.load(ctx.session)
        region = await ctx.session.get(EntityRow, atlas.top_region(caster.id) or 0)
        if region is not None and region.entity_type is EntityType.REGION:
            await phenomenon(ctx, region, row.rite_entity_id)
    return kind


async def infamy(ctx: TickContext, caster: EntityRow, row: RiteProfileRow, target: EntityRow | None) -> bool:
    if row.school not in DARK_SCHOOLS and row.source not in DARK_SOURCES:
        return False
    caster.importance = max(0, (caster.importance or 0) - ctx.rules.rites.dark_infamy)
    victim = target.id if target is not None else caster.location_id
    if victim is not None and victim != caster.id:
        await judged(ctx, caster.id, victim, ActKind.SACRIFICE_OF_PEOPLE, note="a rite that took a life")
    school, source = spoken(row.school), spoken(row.source)
    await record(
        ctx,
        "magic.dark_rite",
        roles={IncidentRole.ACTOR: caster.id, IncidentRole.SUBJECT: [*[caster.id, *([victim] if victim else [])]]},
        facts={"school": str(school), "source": str(source)},
    )
    return True


def wanted(row: RiteProfileRow, effects: list[RiteEffectRow], target: EntityRow | None) -> bool:
    if target is None:
        return not all(effect.effect in HOSTILE for effect in effects)
    return any(effect.effect in HOSTILE for effect in effects) or row.school in DESPERATE_SCHOOLS


async def dampening(ctx: TickContext, caster: EntityRow, row: RiteProfileRow) -> float:
    if row.school is not S.ELEMENTAL_FIRE:
        return 1.0
    weather = await weather_here(ctx, caster.id, f"rite.{caster.id}")
    wet = weather.effect(WeatherEffect.WET) if weather is not None else 0
    return max(0.0, 1 - wet / PERCENT * ctx.rules.rites.fire_wet_pct / PERCENT)


SCHOOL_ACTS = {MagicSchool.BLOOD: ActKind.BLOOD_MAGIC, MagicSchool.VOID: ActKind.VOID_MAGIC, MagicSchool.DEATH: ActKind.NECROMANCY}


async def site_factor(ctx: TickContext, caster: EntityRow, row: RiteProfileRow) -> float:
    atlas = await RegionAtlas.load(ctx.session)
    region = atlas.top_region(caster.id)
    if region is None:
        return 1.0
    table = ctx.rules.magic_sites
    factor = 1.0
    for site in await found_sites_in(ctx, atlas, region):
        if site.kind is MagicSiteKind.SCHOOL_SEAT and site.school is row.school:
            factor += table.school_pct * site.strength / PERCENT / PERCENT
        if site.kind is MagicSiteKind.WARD and row.school is MagicSchool.WARDING:
            factor += table.ward_pct * site.strength / PERCENT / PERCENT
    drain = max(0, -(await DominionBook.load(ctx.session)).scale_at(ctx.rules, region, DivineScale.MAGIC))
    if row.school is MagicSchool.WARDING:
        factor += drain * ctx.rules.dominion.ward_per_step_pct / PERCENT
    return factor


async def magic_factor(ctx: TickContext, caster: EntityRow) -> float:
    atlas = await RegionAtlas.load(ctx.session)
    region = await ctx.session.get(EntityRow, atlas.top_region(caster.id) or 0)
    magic = stat(region, "magic") if region is not None else None
    if magic is None:
        return 1.0
    return max(0.0, 1 + (magic - PERCENT // 2) / PERCENT * ctx.rules.rites.magic_strength_pct / PERCENT)


async def drawn_power(
    ctx: TickContext, atlas: RegionAtlas, caster: EntityRow, target: EntityRow | None, *, row: RiteProfileRow, genome: GenomeRow | None
) -> float:
    gift = aptitude(ctx.rules, genome.genes, row.school) / PERCENT if genome is not None else 0.0
    linked = await link_boost(ctx.session, ctx.rules, caster.id, target.id if target is not None else None)
    return linked * await affinity_boost(ctx.session, ctx.rules, atlas.top_region(caster.id), row.school, gift)


async def cast(
    ctx: TickContext,
    caster: EntityRow,
    rite: EntityRow,
    row: RiteProfileRow,
    *,
    target: EntityRow | None,
    realms: RealmBook,
    forced: bool = False,
    paid: bool = False,
) -> CastingRow | None:
    if not forced and (await lawful(ctx, caster, row, realms) is not None or await unmet(ctx, caster, row) is not None):
        return None
    if not forced and not paid and not await pay(ctx, caster, row):
        return None
    rng = ctx.rng(f"rite.{rite.id}.{caster.id}.{ctx.epoch}")
    casting = CastingRow(
        rite_entity_id=rite.id,
        caster_entity_id=caster.id,
        target_entity_id=target.id if target is not None else None,
        epoch=ctx.epoch,
        succeeded=True,
        effect="",
    )
    mastery = await school_level(ctx.session, caster.id, rite.id)
    effects = await effects_of(ctx, rite.id)
    patron = await patron_of(ctx, caster)
    shield = await warded(ctx, target.location_id or target.id) if target is not None else 1.0
    shaping = await shape_casting(ctx, caster, target, row, effects=[item.effect for item in effects], mastery=mastery, caster_god=patron, warded=shield)
    atlas = await RegionAtlas.load(ctx.session)
    reach = await reach_factor(ctx, atlas, caster, target, grammar=shaping.grammar, row=row, forced=forced)
    if reach is None:
        return None
    genome = await ctx.session.get(GenomeRow, caster.id)
    steadiness, strength = gift_factors(ctx.rules, genome, row.school)
    strength *= await drawn_power(ctx, atlas, caster, target, row=row, genome=genome)
    strength *= shaping.strength * await office_power(ctx, patron, shaping.grammar.form)
    strength *= await rite_factor(ctx.session, ctx.rules.divine_tongues.rite_pct, caster.id, patron)
    strength *= await name_power(ctx, caster.id, target) * (await component_bar(ctx, caster, rite.id)).factor
    strength *= await ctx.hook_factor(caster.id, DomainHook.BLOOD_RITE)
    strength *= await magic_factor(ctx, caster) * await tech_relief(ctx.session, ctx.rules, caster.id, EraChannel.RITES)
    strength *= await site_factor(ctx, caster, row) * await rite_draw(ctx, caster, row.source, row.power)
    strength *= await divine_power(ctx, patron, caster.id, ctx.rules.dominion.rite_power_pct) * reach
    await practise_subject(ctx.session, ctx.rules, caster.id, SkillKind.SPELLCRAFT, subject_id=rite.id, xp=ctx.rules.skills.spellcraft_xp, epoch=ctx.epoch)
    understood = await theory_factor(ctx.session, ctx.rules, caster.location_id or caster.id, TheoryDomain.MAGIC)
    await expose(ctx, caster.id, round_half_up(ctx.rules.warping.per_cast * row.power / RITE_POWER_MAX))
    if rng.chance(row.backlash_chance * shaping.backlash * steadiness * (1 - mastery / PERCENT * ctx.rules.skills.school_backlash_pct / PERCENT) / understood):
        casting.succeeded, casting.backlash = False, await backlash(ctx, caster, row)
        casting.effect = f"the rite turned on {caster.name} ({spoken(casting.backlash)})"
    else:
        damp = await dampening(ctx, caster, row)
        works = [await working(ctx, caster, aim, effect, row) for aim in await aims_of(ctx, shaping.grammar, target) for effect in effects]
        if shaping.resisted:
            works = [work for work in works if work.effect.effect not in HOSTILE]
        if shaping.corrupted:
            works = [replace(work, effect=replace_effect(work.effect, corrupted_effect(work.effect.effect))) for work in works]
        done = [await EFFECTS[work.effect.effect](ctx, replace(work, magnitude=round_half_up(work.magnitude * damp * strength))) for work in works]
        if damp < 1:
            done.append("the wet weather smothered its fire")
        done.extend(shaping.notes)
        casting.effect = "; ".join(text for text in done if text) or "the rite was worked to no end"
        await infamy(ctx, caster, row, target)
    await judged(ctx, caster.id, target.id if target is not None else caster.id, SCHOOL_ACTS.get(row.school, ActKind.MAGIC_USE))
    await hidden_rites(ctx, caster, rite, row)
    if row.school is MagicSchool.VOID:
        await void_scar(ctx, target.id if target is not None else caster.id)
    if row.school is MagicSchool.BINDING and casting.succeeded:
        await bind_spirit(ctx.session, caster.id, atlas.top_region(caster.id))
    set_stats(rite, castings=(stat(rite, "castings") or 0) + 1)
    ctx.session.add(casting)
    await ctx.session.flush()
    return casting


@dataclass(frozen=True)
class Design:
    name: str
    school: MagicSchool
    source: MagicSource | None
    power: int
    workings: tuple[tuple[RiteEffectKind, int, DamageType | None, SummonForm | None], ...]
    shape: Shape | None = None
    paradigm_id: int | None = None
    myth_id: int | None = None


async def design(ctx: TickContext, plan: Design, holder: EntityRow) -> tuple[EntityRow, RiteProfileRow]:
    rite = await create_record(
        ctx,
        RecordSpec(
            name=plan.name.strip() or RITE_TEMPLATES[plan.school].name,
            entity_type=EntityType.RITE,
            stats=RiteStats(power=plan.power, castings=0),
            body=f"A rite of the {spoken(plan.school)} school, devised for {holder.name}.",
            power=plan.power,
            world_id=holder.world_id,
            location_id=holder.location_id if holder.entity_type is EntityType.MORTAL else holder.id,
        ),
    )
    row = profile_for(ctx, rite, plan.school, holder.id if holder.entity_type is EntityType.MORTAL else None)
    row.power = clamp_int(plan.power, 1, 10)
    if plan.source is not None:
        row.source, row.holy = plan.source, plan.source is MagicSource.DIVINE
    row.backlash_chance = clamp_int(row.power * ctx.rules.backlash.per_power_pct, 0, PERCENT)
    row.cost = cost_of(ctx, row, priced=False)
    await ctx.session.flush()
    await ctx.session.execute(delete(RiteEffectRow).where(RiteEffectRow.rite_entity_id == rite.id))
    workings: dict[RiteEffectKind, RiteEffectRow] = {}
    for effect, magnitude, damage, form in plan.workings:
        working = workings.get(effect)
        if working is not None:
            working.magnitude = clamp_int(working.magnitude + magnitude, 1, PERCENT)
            working.damage_type = working.damage_type or damage
            working.summon_form = working.summon_form or form
            continue
        strength = clamp_int(magnitude, 1, PERCENT)
        workings[effect] = RiteEffectRow(rite_entity_id=rite.id, effect=effect, magnitude=strength, damage_type=damage, summon_form=form)
    ctx.session.add_all(workings.values())
    await connect(ctx.session, holder.id, rite.id, BondKind.OWNS, ctx.epoch, description="devised")
    await ctx.session.flush()
    technique, spell_form = SCHOOL_GRAMMAR[plan.school]
    await write_grammar(ctx.session, ctx.rules, row, plan.shape or Shape(technique, spell_form), paradigm_id=plan.paradigm_id, myth_id=plan.myth_id)
    await write_lab_text(ctx, rite, holder)
    return rite, row


async def reach_factor(
    ctx: TickContext, atlas: RegionAtlas, caster: EntityRow, target: EntityRow | None, *, grammar: RiteGrammarRow, row: RiteProfileRow, forced: bool
) -> float | None:
    target_id = target.id if target is not None else None
    linked = await link_strength(ctx.session, caster.id, target_id)
    joined = await worlds_joined(ctx.session, caster.world_id, target.world_id if target is not None else caster.world_id)
    if not forced and not linked and not reaches(atlas, grammar, caster, target, linked=linked, joined=joined):
        return None
    if not forced and not power_suffices(ctx.rules, grammar, row.power):
        return None
    factor = link_factor(ctx.rules, grammar, linked)
    if RiteComponent.COMMUNAL in await components_of(ctx, row.rite_entity_id) and caster.location_id is not None:
        workers = await ctx.session.scalar(
            select(func.count())
            .select_from(EntityRow)
            .where(await present_among(ctx.session, [caster.location_id]), EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON)
        )
        factor *= 1 + max(0, min(int(workers or 0), ctx.rules.arcana.line_reach) - 1) * ctx.rules.arcana.communal_power_per_worker / PERCENT
    if target is not None and TARGETS[grammar.target].members:
        factor /= 1 + members_cost(ctx.rules, grammar, len(await members_of_kind(ctx, target))) / PERCENT
    if grammar.technique in COMMANDING_TECHNIQUES and await true_named(ctx.session, caster.id, target_id):
        factor *= ctx.rules.links.true_name_command_pct / PERCENT
    return factor


async def members_of_kind(ctx: TickContext, target: EntityRow) -> list[EntityRow | None]:
    kin = select(BondRow.source_node_id).where(BondRow.target_node_id == target.id, BondRow.kind == BondKind.DESCENDS_FROM, BondRow.state == BondState.ACTIVE)
    species = target.entity_type is EntityType.SPECIES
    kind: ColumnElement[bool] = or_(EntityRow.affiliated_entity_id.in_(kin), EntityRow.id.in_(kin)) if species else EntityRow.affiliated_entity_id == target.id
    reach = ctx.rules.arcana.line_reach * PERCENT
    statement = select(EntityRow).where(kind, EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON)
    return [row for row in await ctx.session.scalars(statement.order_by(EntityRow.id).limit(reach)) if not held(row.id)]


async def aims_of(ctx: TickContext, grammar: RiteGrammarRow, target: EntityRow | None) -> list[EntityRow | None]:
    spec = TARGETS[grammar.target]
    if target is not None and spec.members:
        return [target, *await members_of_kind(ctx, target)]
    if target is None or not spec.line or target.entity_type is not EntityType.MORTAL:
        return [target]
    line: list[EntityRow | None] = [target]
    frontier = [target.id]
    while frontier and len(line) <= ctx.rules.arcana.line_reach:
        child_ids = [child for parent in frontier for child in await children_of(ctx.session, parent)]
        frontier = []
        for child_id in child_ids:
            child = await living_entity(ctx.session, child_id)
            if child is not None and child not in line and len(line) <= ctx.rules.arcana.line_reach:
                line.append(child)
                frontier.append(child.id)
    return line


async def beyond_reach(ctx: TickContext, caster: EntityRow, row: RiteProfileRow, target: EntityRow | None) -> str | None:
    grammar = await ensure_grammar(ctx.session, ctx.rules, row)
    if not power_suffices(ctx.rules, grammar, row.power):
        return f"a rite of power {row.power} cannot touch a whole world"
    if target is None:
        return None
    if TARGETS[grammar.target].item and target.entity_type is not EntityType.ITEM:
        return f"{target.name} is not a thing the rite is shaped for"
    linked = await link_strength(ctx.session, caster.id, target.id)
    joined = await worlds_joined(ctx.session, caster.world_id, target.world_id)
    if linked or reaches(await RegionAtlas.load(ctx.session), grammar, caster, target, linked=linked, joined=joined):
        return None
    return f"{target.name} lies beyond its range ({spoken(grammar.range)})"


async def cast_by_son(ctx: TickContext, son: SonRow, rite: EntityRow, row: RiteProfileRow, *, vessel: EntityRow, target: EntityRow | None) -> CastingRow:
    cost = max(1, row.power * ctx.rules.rites.essence_per_power)
    if son.essence < cost:
        raise ValidationFailedError(f"{son.name} lacks the {cost} essence the rite asks.")
    son.essence -= cost
    casting = await cast(ctx, vessel, rite, row, target=target, realms=await RealmBook.load(ctx.session), forced=True)
    if casting is None:
        raise ValidationFailedError("The rite would not answer.")
    return casting


async def enchant(ctx: TickContext, caster: EntityRow, rite: EntityRow, row: RiteProfileRow) -> ItemEnchantmentRow | None:
    kept = select(BondRow.target_node_id).where(BondRow.source_node_id == caster.id, BondRow.kind == BondKind.OWNS, BondRow.state == BondState.ACTIVE)
    owned = await ctx.session.scalar(
        select(EntityRow)
        .where(
            EntityRow.entity_type == EntityType.ITEM,
            EntityRow.status == EntityStatus.CANON,
            or_(EntityRow.maker_entity_id == caster.id, EntityRow.id.in_(kept)),
        )
        .order_by(EntityRow.maker_entity_id != caster.id, EntityRow.id)
        .limit(1)
    )
    effects = await effects_of(ctx, rite.id)
    if owned is None or held(owned.id) or not effects:
        return None
    effect = effects[0]
    found = await ctx.session.get(ItemEnchantmentRow, (owned.id, effect.effect))
    if found is None:
        capacity = ctx.rules.enchanted_items.capacity
        found = ItemEnchantmentRow(
            item_entity_id=owned.id, effect=effect.effect, strength=0, rite_entity_id=rite.id, since_epoch=ctx.epoch, charges=capacity, capacity=capacity
        )
        ctx.session.add(found)
    drawn = await rite_draw(ctx, caster, row.source, row.power)
    found.strength = clamp_int(found.strength + round_half_up(effect.magnitude * row.power * drawn), 0, PERCENT)
    set_stats(owned, might=clamp_int((stat(owned, "might") or 0) + effect.magnitude, 0, PERCENT))
    return found


async def casting_steps(ctx: TickContext, casting: CastingRow) -> tuple[StepDraft, ...]:
    steps: list[StepDraft] = []
    if RiteComponent.INSCRIBED in await components_of(ctx, casting.rite_entity_id):
        steps.append(
            StepDraft(
                StepAction.INSCRIBE,
                actor=casting.caster_entity_id,
                target=casting.target_entity_id,
                instrument_kind=InstrumentKind.RITE,
                instrument_node=casting.rite_entity_id,
                instrument_key=RiteComponent.INSCRIBED.value,
            )
        )
    worked = len(steps)
    steps.append(
        StepDraft(
            StepAction.CAST,
            actor=casting.caster_entity_id,
            target=casting.target_entity_id,
            instrument_kind=InstrumentKind.RITE,
            instrument_node=casting.rite_entity_id,
            record_table=CastingRow.__tablename__,
            record_key=str(casting.id),
            outcome=StepOutcome.SUCCESS if casting.succeeded else StepOutcome.FAILURE,
        )
    )
    if casting.backlash is not None:
        steps.append(
            StepDraft(
                StepAction.BACKLASH,
                actor=casting.caster_entity_id,
                target=casting.caster_entity_id,
                instrument_kind=InstrumentKind.RITE,
                instrument_node=casting.rite_entity_id,
                instrument_key=casting.backlash.value,
                parent=worked,
            )
        )
    return tuple(steps)


async def warded(ctx: TickContext, settlement_id: int) -> float:
    rites = select(RiteEffectRow.rite_entity_id).where(RiteEffectRow.effect == E.WARD)
    statement = select(CastingRow).where(CastingRow.rite_entity_id.in_(rites), CastingRow.succeeded.is_(True), CastingRow.caster_entity_id.is_not(None))
    total = 0
    for casting in [found for found in await ctx.session.scalars(statement) if await lasting(ctx, found)]:
        caster = await ctx.session.get(EntityRow, casting.caster_entity_id)
        row = await ctx.session.get(RiteProfileRow, casting.rite_entity_id)
        if caster is not None and row is not None and caster.location_id == settlement_id:
            total += row.power * ctx.rules.rites.ward_pct
    return 1 + min(PERCENT, total) / PERCENT


GENTLE = {
    True: frozenset({E.WARD, E.BLESS, E.HEAL, E.BIND, E.EXORCISE, E.SEAL_SOUL}),
    False: frozenset({E.HARVEST_BLESSING, E.FERTILITY, E.WEATHER_CHANGE, E.SUMMON}),
}


def fits(school: MagicSchool, *, hostile: bool, protective: bool) -> int:
    kinds = {effect for effect, _ in RITE_TEMPLATES[school].effects}
    if hostile:
        return 2 if kinds & HOSTILE else 0
    if kinds <= HOSTILE:
        return 0
    return 2 if kinds & GENTLE[protective] else 1


async def choose(ctx: TickContext, caster: EntityRow, *, hostile: bool, protective: bool) -> tuple[EntityRow, RiteProfileRow] | None:
    schools = [school for school in await schools_for(ctx, caster) if fits(school, hostile=hostile, protective=protective)]
    schools.sort(key=lambda school: -fits(school, hostile=hostile, protective=protective))
    rng = ctx.rng(f"rite.choose.{caster.id}.{ctx.epoch}")
    for school in schools:
        found = await rite_of(ctx, school)
        if found is not None:
            return found
        if rng.chance(ctx.rules.rites.invention_chance) and caster.entity_type is EntityType.MORTAL:
            return await devise(ctx, school, caster)
    return None


async def casting_limit(ctx: TickContext) -> int:
    return scaled_cap(ctx.rules.rites.cap, ctx.rules.rites.cap_community_divisor, await count_societies(ctx.session))


async def cult_rites(ctx: TickContext, realms: RealmBook) -> int:
    table = ctx.rules.rites
    worked = 0
    limit = await casting_limit(ctx)
    cults = ctx.rng("rite.cult.order").shuffled(
        await ctx.session.scalars(
            select(EntityRow).where(EntityRow.entity_type == EntityType.CULT, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
        )
    )
    for cult in cults:
        if worked >= limit or not ctx.rng(f"rite.cult.{cult.id}.{ctx.epoch}").chance(table.cult_chance):
            continue
        holy = [school for school in await schools_for(ctx, cult) if RITE_TEMPLATES[school].source is MagicSource.DIVINE]
        found = next(iter([await rite_of(ctx, school) for school in holy]), None)
        if found is None:
            continue
        rite, row = found
        if await cast(ctx, cult, rite, row, target=None, realms=realms) is not None:
            worked += 1
    return worked


async def war_mages(ctx: TickContext, realms: RealmBook) -> int:
    table = ctx.rules.rites
    armies = await ctx.session.execute(
        select(ArmyProfileRow)
        .join(ArmyUnitRow, ArmyUnitRow.army_entity_id == ArmyProfileRow.army_entity_id)
        .where(ArmyUnitRow.kind == UnitKind.BATTLE_CASTERS, ArmyUnitRow.count > 0, ArmyProfileRow.target_entity_id.is_not(None))
        .order_by(ArmyProfileRow.army_entity_id)
    )
    worked = 0
    limit = await casting_limit(ctx)
    for (profile,) in ctx.rng("rite.army.order").shuffled(armies.unique().all()):
        army = await living_entity(ctx.session, profile.army_entity_id)
        target = await living_entity(ctx.session, profile.target_entity_id)
        if army is None or target is None or worked >= limit:
            continue
        if not ctx.rng(f"rite.army.{army.id}.{ctx.epoch}").chance(table.army_chance):
            continue
        chosen = await choose(ctx, army, hostile=True, protective=False)
        if chosen is None:
            continue
        rite, row = chosen
        casting = await cast(ctx, army, rite, row, target=target, realms=realms)
        if casting is not None:
            worked += 1
            await record(
                ctx,
                "magic.war_mages",
                roles={IncidentRole.ACTOR: army.id, IncidentRole.INSTRUMENT: rite.id, IncidentRole.TARGET: target.id},
                facts={"effect": casting.effect},
                steps=await casting_steps(ctx, casting),
            )
    return worked


async def enchantments(ctx: TickContext) -> int:
    bound = 0
    wizards = select(EntityFlagRow.entity_id).where(EntityFlagRow.flag == EntityFlag.WIZARD)
    for caster in await ctx.session.scalars(
        select(EntityRow).where(EntityRow.id.in_(wizards), EntityRow.status == EntityStatus.CANON, of_age_query()).order_by(EntityRow.id)
    ):
        if held(caster.id) or not ctx.rng(f"rite.enchant.{caster.id}.{ctx.epoch}").chance(ctx.rules.rites.enchant_chance):
            continue
        owned = await ctx.session.scalar(
            select(BondRow.target_node_id)
            .where(BondRow.source_node_id == caster.id, BondRow.kind == BondKind.OWNS)
            .join(RiteProfileRow, RiteProfileRow.rite_entity_id == BondRow.target_node_id)
            .limit(1)
        )
        rite = await living_entity(ctx.session, owned)
        row = await ctx.session.get(RiteProfileRow, owned) if owned is not None else None
        if rite is None or row is None:
            practised = [found for school in await schools_for(ctx, caster) if (found := await rite_of(ctx, school)) is not None]
            rite, row = practised[0] if practised else (None, None)
        laid = await enchant(ctx, caster, rite, row) if rite is not None and row is not None else None
        if laid is None or rite is None:
            continue
        bound += 1
        await record(
            ctx,
            "magic.item_enchanted",
            roles={IncidentRole.MAKER: caster.id, IncidentRole.SUBJECT: laid.item_entity_id, IncidentRole.INSTRUMENT: rite.id},
            facts={"effect": laid.effect, "strength": laid.strength},
            steps=(
                StepDraft(
                    StepAction.ENCHANT,
                    actor=caster.id,
                    target=laid.item_entity_id,
                    instrument_kind=InstrumentKind.RITE,
                    instrument_node=rite.id,
                    amount=laid.strength,
                    unit=FactUnit.PERCENT,
                    record_table=ItemEnchantmentRow.__tablename__,
                    record_key=f"{laid.item_entity_id}.{laid.effect.value}",
                ),
            ),
        )
    return bound


async def heresies(ctx: TickContext) -> int:
    marked = 0
    for row in await ctx.session.scalars(select(RiteProfileRow).order_by(RiteProfileRow.rite_entity_id)):
        if "heretical" in row.locked:
            continue
        rite = await living_entity(ctx.session, row.rite_entity_id)
        tenets = await faith_tenets(ctx.session, rite.location_id or 0) if rite is not None else set()
        heretical = row.school in DESPERATE_SCHOOLS or (TenetKind.ANTI_MAGIC in tenets and not row.holy)
        if heretical != row.heretical:
            row.heretical = heretical
            marked += 1
    return marked


async def school_of(ctx: TickContext, rite: EntityRow) -> MagicSchool:
    holder = await living_entity(ctx.session, rite.location_id)
    schools = await schools_for(ctx, holder) if holder is not None else []
    return schools[0] if schools else DEFAULT_SCHOOLS[0]


async def backfill(ctx: TickContext) -> int:
    if not await fixup_due(ctx.session, ROW_FIXUP):
        return 0
    made = 0
    profiled = select(RiteProfileRow.rite_entity_id)
    for rite in list(
        await ctx.session.scalars(
            select(EntityRow).where(EntityRow.entity_type == EntityType.RITE, EntityRow.status != EntityStatus.REJECTED, EntityRow.id.not_in(profiled))
        )
    ):
        profile_for(ctx, rite, await school_of(ctx, rite), rite.maker_entity_id)
        made += 1
    wizards = select(EntityFlagRow.entity_id).where(EntityFlagRow.flag == EntityFlag.WIZARD)
    for mortal in list(await ctx.session.scalars(select(EntityRow).where(EntityRow.id.in_(wizards)).order_by(EntityRow.id))):
        if (
            await ctx.session.scalar(
                select(SkillRow.holder_node_id).where(SkillRow.holder_node_id == mortal.id, SkillRow.skill == SkillKind.SPELLCRAFT).limit(1)
            )
            is None
        ):
            await set_skill(ctx.session, mortal.id, SkillKind.SPELLCRAFT, ctx.rules.rites.wizard_skill, epoch=ctx.epoch, source=SkillSource.BACKFILL)
            made += 1
    ctx.session.add(AppliedFixupRow(key=ROW_FIXUP, result={"rites": made}))
    await ctx.session.flush()
    return made


async def dispel(ctx: TickContext, rite_id: int) -> CastingRow | None:
    casting = await ctx.session.scalar(
        select(CastingRow)
        .where(CastingRow.rite_entity_id == rite_id, CastingRow.succeeded.is_(True))
        .order_by(CastingRow.epoch.desc(), CastingRow.id.desc())
        .limit(1)
    )
    if casting is None:
        return None
    caster = await ctx.session.get(EntityRow, casting.caster_entity_id) if casting.caster_entity_id is not None else None
    atlas = await RegionAtlas.load(ctx.session)
    for effect in await effects_of(ctx, rite_id):
        if effect.effect is E.WEATHER_CHANGE and caster is not None:
            region = atlas.top_region(casting.target_entity_id or caster.id)
            await ctx.session.execute(delete(ForcedWeatherRow).where(ForcedWeatherRow.region_entity_id == region, ForcedWeatherRow.from_epoch >= casting.epoch))
        if effect.effect is E.WARD and caster is not None and caster.location_id is not None:
            await remove_flag(ctx.session, caster.location_id, EntityFlag.PROTECTED)
        if effect.effect is E.CURSE and casting.target_entity_id is not None:
            await remove_flag(ctx.session, casting.target_entity_id, EntityFlag.CURSED)
    casting.succeeded = False
    casting.effect = f"{casting.effect} (dispelled)"
    await ctx.session.flush()
    return casting
