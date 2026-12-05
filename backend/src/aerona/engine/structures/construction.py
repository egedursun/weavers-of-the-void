from contextlib import nullcontext
from dataclasses import dataclass, replace

from sqlalchemy import func, select

from aerona.catalog.peoples import STYLE_AXES, Style
from aerona.catalog.structures import STRUCTURE_ENGINE_KINDS, STRUCTURES, function_kind
from aerona.constants.units import PERCENT
from aerona.core.errors import ValidationFailedError
from aerona.core.grammar import an, spoken
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.demography import LabourRow
from aerona.db.tables.economy import CommunityStockRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.mind import SkillRow
from aerona.db.tables.settlement import DistrictRow, SettlementProfileRow, SettlementTreasuryRow
from aerona.db.tables.sons import SonRow
from aerona.db.tables.structures import ConstructionRow, StructureDesignRow, StructureProfileRow
from aerona.db.write_guard import closing_the_ended, held
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.demography import Job
from aerona.domain.enums.discovery import BlueprintKind
from aerona.domain.enums.divine import DomainHook
from aerona.domain.enums.economy import CommodityKind, GoodsFlow, MaterialFamily
from aerona.domain.enums.entity import COMMUNITY_TYPES, EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.material import MaterialKind
from aerona.domain.enums.mind import SkillKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.records import FactUnit, StepAction, StepOutcome
from aerona.domain.enums.settlement import BuildMaterial, DistrictKind, TreasuryEntry
from aerona.domain.enums.society import Commodity, KnowledgeBranch, NaturalLaw
from aerona.domain.enums.structure import AbandonCause, BuildScale, ConstructionState, ConstructionStatus, StructureKind
from aerona.domain.enums.world import Gravity
from aerona.domain.models.entity_stats import LegendStats, StructureStats
from aerona.engine.body.customs import people_id_of
from aerona.engine.context import TickContext
from aerona.engine.crafts.reckoning import reckoned
from aerona.engine.economy.materials import sanctity_splendour
from aerona.engine.economy.stocks import goods_of
from aerona.engine.industry.energy import drawers_at
from aerona.engine.lore.blueprints import design_factor
from aerona.engine.lore.style import axis_of
from aerona.engine.primitives.folk import present_in
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.naming import Namer, seed_of
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.physics import gravity_build_pct
from aerona.engine.primitives.queries import add_flag, connect, ended_node
from aerona.engine.primitives.records import RecordSpec, open_record
from aerona.engine.primitives.society import shift_stock
from aerona.engine.primitives.stats import set_stats, shift_stat, stat, stat_or
from aerona.engine.recording.record import StepDraft, record
from aerona.engine.structures.profiles import durability_from, ensure_profile, fire_resistance_from, host_for, kept_style, material_props, refresh, style_for
from aerona.engine.structures.spec import build_cost, resolve, scale_index
from aerona.engine.structures.types import builders_type
from aerona.engine.structures.workshops import link_workshop
from aerona.language.generator import NameKind
from aerona.rules.registry import Rules

LEGEND_POWER = 3


@dataclass(frozen=True)
class Commission:
    site: EntityRow
    kind: StructureKind
    level: int = 1
    design: StructureDesignRow | None = None
    builder: EntityRow | SonRow | None = None
    architect_id: int | None = None
    son_id: int | None = None
    material: MaterialKind | None = None
    world_material_id: int | None = None
    name: str | None = None
    player: bool = False
    funds: int = 0
    standing: bool = False


def power_of(rules: Rules, builder: EntityRow | SonRow) -> int:
    life = rules.deep_life
    base = builder.power_level if isinstance(builder, EntityRow) else life.structure_max_power
    return clamp_int(round_half_up(base * life.structure_power_share_pct / PERCENT) + 1, life.derived_min_power, life.structure_max_power)


async def charge_builder(ctx: TickContext, builder: EntityRow | SonRow) -> None:
    if not isinstance(builder, EntityRow) or builder.entity_type not in COMMUNITY_TYPES:
        return
    life = ctx.rules.deep_life
    if stat(builder, "prosperity") is not None:
        shift_stat(builder, "prosperity", -life.structure_prosperity_cost)
    await shift_stock(ctx.session, ctx.rules, builder.id, Commodity.GOODS, -life.structure_goods_cost, epoch=ctx.epoch, flow=GoodsFlow.CONSTRUCTION)


def completion_gift(rules: Rules, kind: StructureKind, host: EntityRow | None) -> None:
    if host is None:
        return
    if kind is StructureKind.TEMPLE and stat(host, "piety") is not None:
        shift_stat(host, "piety", rules.deep_life.temple_piety_gain)
    if kind is StructureKind.WALL and host.entity_type is EntityType.SETTLEMENT:
        shift_stat(host, "defense", rules.deep_life.wall_defense_gain, rules.deep_life.wall_default_defense)


async def held_units(ctx: TickContext, site_id: int, commodity: CommodityKind) -> int:
    found = await ctx.session.scalar(
        select(func.coalesce(func.sum(CommunityStockRow.quantity), 0)).where(
            CommunityStockRow.community_entity_id == site_id, CommunityStockRow.commodity == commodity
        )
    )
    return int(found or 0)


async def default_material(ctx: TickContext, site: EntityRow, knowledge: KnowledgeMap | None = None) -> MaterialKind:
    knowledge = knowledge or await KnowledgeMap.load(ctx.session)
    if knowledge.level(site.id, KnowledgeBranch.ARCHITECTURE) < ctx.rules.construction.stone_architecture:
        return MaterialKind.WOOD
    stone = await held_units(ctx, site.id, material_commodity(MaterialFamily.STONE))
    timber = await held_units(ctx, site.id, material_commodity(MaterialFamily.ORGANIC))
    return MaterialKind.STONE if stone >= timber else MaterialKind.WOOD


async def best_architect(ctx: TickContext, site: EntityRow) -> EntityRow | None:
    row = await ctx.session.execute(
        select(EntityRow, SkillRow.level)
        .join(SkillRow, SkillRow.holder_node_id == EntityRow.id)
        .where(
            EntityRow.entity_type == EntityType.MORTAL,
            EntityRow.status == EntityStatus.CANON,
            await present_in(ctx.session, site),
            SkillRow.skill == SkillKind.ENGINEERING,
            SkillRow.subject_node_id.is_(None),
        )
        .order_by(SkillRow.level.desc(), EntityRow.id)
        .limit(1)
    )
    found = row.first()
    return found[0] if found is not None else None


async def begin(ctx: TickContext, order: Commission) -> tuple[EntityRow, ConstructionRow]:
    if order.design is None:
        order = replace(order, design=await builders_type(ctx, order.builder, order.site, order.kind))
    resolved = resolve(order.kind, order.design)
    rules = ctx.rules
    world = await ctx.session.get(WorldRow, order.site.world_id) if order.site.world_id is not None else None
    if world is not None and world.gravity is Gravity.CRUSHING:
        order = replace(order, level=min(order.level, rules.physics.crushing_height_cap))
    builder = order.builder or order.site
    rng = ctx.rng(seed_of("construction", order.site.id, order.kind.value, ctx.epoch))
    if order.name:
        name = order.name
    else:
        speaker = builder.id if isinstance(builder, EntityRow) else order.site.id
        place = await Namer(ctx.session, rules).from_speaker(speaker, seed_of(order.site.id, ctx.epoch, order.kind.value), NameKind.PLACE)
        name = f"{place or order.site.name} {resolved.label}"
    work = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.STRUCTURE,
            name=name,
            body=f"{order.site.name} began to raise {an(resolved.label.lower())}.",
            stats=StructureStats(
                splendor=0, function=clamp_int(rules.deep_life.structure_function_base + rng.die(rules.deep_life.structure_function_die), 0, PERCENT)
            ),
            power=power_of(rules, builder),
            location_id=order.site.id,
            world_id=order.site.world_id,
            subtype=resolved.label.lower(),
            engine_kind=STRUCTURE_ENGINE_KINDS.get(order.kind),
            creator_son_id=builder.id if isinstance(builder, SonRow) else None,
            maker_entity_id=builder.id if isinstance(builder, EntityRow) else None,
            pending=not order.player,
        ),
    )
    architect = await ctx.session.get(EntityRow, order.architect_id) if order.architect_id is not None else await best_architect(ctx, order.site)
    material = order.material if order.material is not None or order.world_material_id is not None else await default_material(ctx, order.site)
    profile = await ensure_profile(
        ctx.session,
        rules,
        ctx.epoch,
        work,
        order.kind,
        state=ConstructionState.BUILDING,
        level=order.level,
        design_id=order.design.id if order.design is not None else None,
        builder=builder,
        architect_id=architect.id if architect is not None else None,
        son_id=order.son_id,
        material=material,
        world_material_id=order.world_material_id,
    )
    profile.progress = 0
    construction = ConstructionRow(
        structure_entity_id=work.id,
        site_entity_id=order.site.id,
        builder_entity_id=builder.id,
        kind=order.kind,
        design_id=order.design.id if order.design is not None else None,
        status=ConstructionStatus.ACTIVE,
        cost=round(build_cost(rules, resolved, order.level) * gravity_build_pct(rules, world) / PERCENT),
        progress=0,
        funds=max(0, order.funds),
        workers=0,
        materials_pct=0,
        stalled_epochs=0,
        generations=0,
        player=order.player,
        started_epoch=ctx.epoch,
        finished_epoch=None,
        locked=[],
    )
    ctx.session.add(construction)
    if not order.standing:
        await charge_builder(ctx, builder)
    if isinstance(builder, EntityRow):
        await connect(ctx.session, builder.id, work.id, BondKind.BUILT, ctx.epoch)
    if order.son_id is not None:
        await connect(ctx.session, work.id, order.son_id, BondKind.WORSHIPS, ctx.epoch, description="dedicated to")
    await ctx.session.flush()
    await record(
        ctx,
        "structures.begun",
        roles={
            IncidentRole.OWNER: order.site.id,
            IncidentRole.PRODUCT: work.id,
            IncidentRole.MAKER: builder.id if isinstance(builder, EntityRow) else None,
            IncidentRole.PATRON: order.son_id,
            IncidentRole.LEADER: architect.id if architect is not None else None,
        },
        facts={"structure": order.kind, "level": order.level, "cost": construction.cost, "funds": construction.funds, "material": material},
        steps=(StepDraft(StepAction.LAY_FOUNDATION, actor=builder.id if isinstance(builder, EntityRow) else order.site.id, target=work.id),),
        place=order.site.id,
    )
    ctx.count("constructions_begun")
    return work, construction


async def builders_at(ctx: TickContext, site_id: int, active: int) -> int:
    table = ctx.rules.construction
    hands = 0.0
    for drawer, weight in (await drawers_at(ctx.session, site_id)).items():
        workers = await ctx.session.scalar(
            select(func.coalesce(func.sum(LabourRow.workers), 0)).where(LabourRow.community_entity_id == drawer, LabourRow.job == Job.BUILDING)
        )
        hands += int(workers or 0) * weight
    site = await ctx.session.get(EntityRow, site_id)
    heavy = ctx.rules.natural_laws.heavy_build_pct / PERCENT if site is not None and (await ctx.laws()).has(NaturalLaw.GRAVITY_SHIFT, site.world_id) else 1.0
    share = round_half_up(int(hands or 0) * table.worker_share_pct / PERCENT / max(1, active) * await ctx.hook_factor(site_id, DomainHook.STONEWORK) * heavy)
    return max(table.builder_floor, share)


def material_commodity(family: MaterialFamily | None) -> CommodityKind:
    return CommodityKind.TIMBER if family is MaterialFamily.ORGANIC else CommodityKind.STONE


async def spend_treasury(ctx: TickContext, site_id: int, amount: int, label: str) -> int:
    town = await ctx.session.get(SettlementProfileRow, site_id)
    if town is None or amount <= 0 or held(site_id):
        return 0
    paid = min(amount, max(0, town.treasury))
    if paid:
        town.treasury -= paid
        ctx.session.add(
            SettlementTreasuryRow(settlement_entity_id=site_id, epoch=ctx.epoch, entry=TreasuryEntry.BUILDING, amount=-paid, balance=town.treasury, note=label)
        )
    return paid


async def purse_of(ctx: TickContext, construction: ConstructionRow) -> int:
    town = await ctx.session.get(SettlementProfileRow, construction.site_entity_id) if construction.site_entity_id is not None else None
    held_back = town is None or held(construction.site_entity_id)
    return construction.funds + (0 if held_back or town is None else max(0, town.treasury))


async def pay(ctx: TickContext, construction: ConstructionRow, amount: int, label: str) -> int:
    from_funds = min(construction.funds, amount)
    construction.funds -= from_funds
    rest = await spend_treasury(ctx, construction.site_entity_id, amount - from_funds, label) if construction.site_entity_id is not None else 0
    return from_funds + rest


async def engineering(ctx: TickContext, site_id: int, profile: StructureProfileRow, knowledge: KnowledgeMap) -> float:
    table = ctx.rules.construction
    architect = 0
    if profile.architect_entity_id is not None:
        row = await ctx.session.scalar(
            select(SkillRow.level).where(
                SkillRow.holder_node_id == profile.architect_entity_id, SkillRow.skill == SkillKind.ENGINEERING, SkillRow.subject_node_id.is_(None)
            )
        )
        architect = int(row or 0)
    level = knowledge.level(site_id, KnowledgeBranch.ARCHITECTURE)
    plain = 1 + level * table.engineering_pct_per_level / PERCENT + architect * table.architect_pct_per_level / PERCENT
    return plain * await reckoned(ctx.session, ctx.rules, site_id, ctx.rules.numeracy.build_pct)


async def materials_for(ctx: TickContext, site: EntityRow, commodity: CommodityKind, needed: int) -> int:
    goods = goods_of(ctx.session, ctx.epoch)
    delivered = await goods.take_units(site.id, commodity, needed, GoodsFlow.CONSTRUCTION)
    folk = await people_id_of(ctx.session, site)
    if delivered < needed and folk is not None and folk != site.id and not held(folk):
        delivered += await goods.take_units(folk, commodity, needed - delivered, GoodsFlow.CONSTRUCTION)
    return delivered


async def advance(ctx: TickContext, construction: ConstructionRow, *, active: int, knowledge: KnowledgeMap) -> int:
    table = ctx.rules.construction
    work = await ctx.session.get(EntityRow, construction.structure_entity_id)
    profile = await ctx.session.get(StructureProfileRow, construction.structure_entity_id)
    site = await ctx.session.get(EntityRow, construction.site_entity_id) if construction.site_entity_id is not None else None
    if work is None or profile is None:
        return 0
    if site is None or site.status is not EntityStatus.CANON:
        await abandon(ctx, construction, AbandonCause.BUILDERS_GONE)
        return 0
    if "progress" in construction.locked:
        return 0
    workers = await builders_at(ctx, site.id, active)
    planned = await design_factor(ctx.session, ctx.rules, site.id, BlueprintKind.STRUCTURE, construction.kind.value)
    capacity = round_half_up(workers * table.worker_output * await engineering(ctx, site.id, profile, knowledge) * planned)
    wanted = min(capacity, max(0, construction.cost - construction.progress))
    props = await material_props(ctx.session, work)
    commodity = material_commodity(props.family if props is not None else None)
    needed = round_half_up(wanted * table.materials_per_100_work / PERCENT)
    delivered = await materials_for(ctx, site, commodity, needed) if needed else 0
    short = needed - delivered
    coin = round_half_up(wanted * table.funds_per_100_work / PERCENT)
    buying = short * table.funds_buy_materials if table.funds_buy_materials > 0 else 0
    afford = min(1.0, await purse_of(ctx, construction) / (buying + coin)) if buying + coin > 0 else 1.0
    if buying > 0:
        bought = await pay(ctx, construction, int(buying * afford), f"materials for {work.name}") // table.funds_buy_materials
        delivered += bought
    paid = await pay(ctx, construction, int(coin * afford) if buying > 0 else coin, f"wages for {work.name}") if coin else 0
    communal = table.unpaid_work_pct / PERCENT
    supplied = min(max(delivered / needed, communal) if needed else 1.0, max(paid / coin, communal) if coin else 1.0)
    added = min(wanted, round_half_up(capacity * supplied))
    construction.workers = workers
    construction.materials_pct = clamp_int(supplied * PERCENT, 0, PERCENT)
    if added <= 0:
        construction.stalled_epochs += 1
        limit = table.wonder_stall_epochs if resolve(construction.kind).scale is BuildScale.WONDER else table.stall_epochs
        if construction.stalled_epochs >= limit and "status" not in construction.locked and not held(construction.site_entity_id, work.id):
            await abandon(ctx, construction, AbandonCause.STOOD_STILL)
        return 0
    construction.stalled_epochs = 0
    construction.progress = min(construction.cost, construction.progress + added)
    profile.progress = clamp_int(construction.progress * PERCENT / construction.cost, 0, PERCENT)
    generations = (ctx.epoch - construction.started_epoch) // max(1, table.generation_epochs)
    if generations > construction.generations:
        construction.generations = generations
        await record(
            ctx,
            "structures.generation",
            roles={IncidentRole.OWNER: site.id, IncidentRole.PRODUCT: work.id},
            facts={"generation": generations, "progress": profile.progress, "workers": construction.workers},
            steps=(StepDraft(StepAction.RAISE, actor=site.id, target=work.id, amount=profile.progress, unit=FactUnit.PERCENT),),
            place=site.id,
        )
    if construction.progress >= construction.cost:
        await finish(ctx, construction)
    return added


async def splendor_for(ctx: TickContext, work: EntityRow, profile: StructureProfileRow, site: EntityRow | None, knowledge: KnowledgeMap) -> int:
    table = ctx.rules.construction
    rng = ctx.rng(seed_of("splendor", work.id))
    props = await material_props(ctx.session, work)
    value = props.base_value * table.splendor_value_pct / PERCENT + sanctity_splendour(ctx.rules, props) if props is not None else 0
    architect = 0
    if profile.architect_entity_id is not None:
        level = await ctx.session.scalar(
            select(SkillRow.level).where(
                SkillRow.holder_node_id == profile.architect_entity_id, SkillRow.skill == SkillKind.ENGINEERING, SkillRow.subject_node_id.is_(None)
            )
        )
        architect = int(level or 0) * table.splendor_architect_per_level
    builder = profile.builder_entity_id if profile.builder_entity_id is not None else site.id if site is not None else None
    craft = knowledge.effect(ctx.rules, builder, KnowledgeBranch.ARCHITECTURE) * ctx.rules.deep_life.structure_architecture_bonus if builder is not None else 0
    fit = style_splendour(ctx.rules, kept_style(profile), await style_for(ctx.session, await host_for(ctx.session, work)))
    return clamp_int(
        ctx.rules.deep_life.structure_splendor_base + rng.die(ctx.rules.deep_life.structure_splendor_die) + value + architect + craft + fit, 0, PERCENT
    )


def style_splendour(rules: Rules, work: Style | None, onlookers: Style | None) -> int:
    if work is None or onlookers is None:
        return 0
    table = rules.construction
    gap = sum(abs(axis_of(work, axis) - axis_of(onlookers, axis)) for axis in STYLE_AXES) // len(STYLE_AXES)
    return table.aesthetic_fit if gap <= table.style_match_gap else -table.aesthetic_clash


async def open_district(ctx: TickContext, host_id: int, kind: DistrictKind) -> None:
    host = await ctx.session.get(EntityRow, host_id)
    if host is None or host.entity_type is not EntityType.SETTLEMENT or held(host_id):
        return
    found = await ctx.session.scalar(select(DistrictRow.id).where(DistrictRow.settlement_entity_id == host_id, DistrictRow.kind == kind).limit(1))
    if found is None:
        ctx.session.add(DistrictRow(settlement_entity_id=host_id, kind=kind, level=1, material=BuildMaterial.TIMBER, built_epoch=ctx.epoch, locked=[]))


async def finish(ctx: TickContext, construction: ConstructionRow, *, by_hand: bool = False) -> EntityRow | None:
    work = await ctx.session.get(EntityRow, construction.structure_entity_id)
    profile = await ctx.session.get(StructureProfileRow, construction.structure_entity_id)
    if work is None or profile is None:
        return None
    site = await ctx.session.get(EntityRow, construction.site_entity_id) if construction.site_entity_id is not None else None
    knowledge = await KnowledgeMap.load(ctx.session)
    props = await material_props(ctx.session, work)
    construction.progress = construction.cost
    construction.status = ConstructionStatus.FINISHED
    construction.finished_epoch = ctx.epoch
    durability = clamp_int(
        durability_from(ctx.rules, props) + ctx.rng(seed_of("durability", work.id)).die(ctx.rules.deep_life.structure_durability_die), 1, PERCENT
    )
    set_stats(work, durability=durability, splendor=await splendor_for(ctx, work, profile, site, knowledge))
    if "construction_state" not in profile.locked:
        profile.construction_state = ConstructionState.COMPLETE
    profile.progress = PERCENT
    if "condition" not in profile.locked:
        profile.condition = durability
    if "fire_resistance" not in profile.locked:
        profile.fire_resistance = fire_resistance_from(ctx.rules, props)
    profile.built_epoch = ctx.epoch
    resolved = await refresh(ctx.session, ctx.rules, work, profile)
    completion_gift(ctx.rules, construction.kind, site)
    if resolved.workshop is not None and profile.host_entity_id is not None:
        await link_workshop(ctx, profile.host_entity_id, resolved.workshop, work.id)
    district = STRUCTURES[function_kind(resolved.kind)].district
    if district is not None and profile.host_entity_id is not None:
        await open_district(ctx, profile.host_entity_id, district)
    await record(
        ctx,
        "structures.finished_by_hand" if by_hand else "structures.finished",
        roles={IncidentRole.PRODUCT: work.id, IncidentRole.OWNER: site.id if site is not None else None},
        facts={
            "structure": construction.kind,
            "durability": durability,
            "splendor": stat_or(work, "splendor", 0),
            "years": ctx.epoch - construction.started_epoch,
            "cost": construction.cost,
        },
        steps=(StepDraft(StepAction.COMPLETE, actor=site.id if site is not None else None, target=work.id, outcome=StepOutcome.SUCCESS),),
        place=work.location_id,
    )
    ctx.count("constructions_finished")
    return work


async def abandon(ctx: TickContext, construction: ConstructionRow, cause: AbandonCause, *, reason: str | None = None) -> None:
    work = await ctx.session.get(EntityRow, construction.structure_entity_id)
    profile = await ctx.session.get(StructureProfileRow, construction.structure_entity_id)
    construction.status = ConstructionStatus.ABANDONED
    construction.finished_epoch = ctx.epoch
    if work is None:
        return
    if profile is not None:
        profile.construction_state = ConstructionState.ABANDONED
        profile.effect_pct = 0
    await add_flag(ctx.session, work.id, EntityFlag.RUIN, ctx.epoch)
    resolved = resolve(construction.kind)
    percent = clamp_int(construction.progress * PERCENT / max(1, construction.cost), 0, PERCENT)
    legend = None
    if scale_index(resolved.scale) >= ctx.rules.construction.legend_scale:
        legend = await open_record(
            ctx.session,
            ctx.epoch,
            RecordSpec(
                entity_type=EntityType.LEGEND,
                name=f"The Unfinished {resolved.label} of {work.name}",
                body=f"They say {work.name} was left {f'{percent}% raised' if percent > 0 else 'before any of it was raised'}: {reason or spoken(cause)}.",
                stats=LegendStats(spread=clamp_int(percent // 2 + scale_index(resolved.scale) * 10, 0, PERCENT)),
                power=LEGEND_POWER,
                location_id=work.location_id,
                world_id=work.world_id,
                subtype="legend of a ruin",
            ),
        )
        await connect(ctx.session, legend.id, work.id, BondKind.TELLS_OF, ctx.epoch, description="tells of the unfinished work")
    with closing_the_ended() if await ended_node(ctx.session, construction.site_entity_id) else nullcontext():
        await abandon_told(ctx, work, construction, legend=legend, cause=cause, reason=reason, percent=percent)


async def abandon_told(
    ctx: TickContext, work: EntityRow, construction: ConstructionRow, *, legend: EntityRow | None, cause: AbandonCause, reason: str | None, percent: int
) -> None:
    begun = percent > 0
    await record(
        ctx,
        "structures.abandoned" if begun else "structures.abandoned_unbegun",
        roles={IncidentRole.SUBJECT: work.id, IncidentRole.OWNER: construction.site_entity_id, IncidentRole.PRODUCT: legend.id if legend is not None else None},
        facts={"cause": cause, "structure": construction.kind, "reason": reason, **({"progress": percent} if begun else {})},
        steps=(
            StepDraft(StepAction.ABANDON, actor=construction.site_entity_id, target=work.id, amount=percent, unit=FactUnit.PERCENT)
            if begun
            else StepDraft(StepAction.ABANDON, actor=construction.site_entity_id, target=work.id),
        ),
        place=work.location_id,
    )
    ctx.count("constructions_abandoned")


async def active_at(ctx: TickContext, site_id: int) -> list[ConstructionRow]:
    return list(
        await ctx.session.scalars(
            select(ConstructionRow)
            .where(ConstructionRow.site_entity_id == site_id, ConstructionRow.status == ConstructionStatus.ACTIVE)
            .order_by(ConstructionRow.id)
        )
    )


async def construction_of(ctx: TickContext, structure_id: int) -> ConstructionRow:
    row = await ctx.session.scalar(
        select(ConstructionRow)
        .where(ConstructionRow.structure_entity_id == structure_id, ConstructionRow.status == ConstructionStatus.ACTIVE)
        .order_by(ConstructionRow.id.desc())
        .limit(1)
    )
    if row is None:
        raise ValidationFailedError("That structure is not under construction.")
    return row


async def hasten(ctx: TickContext, site_id: int, share_pct: float) -> int:
    raised = 0
    for construction in await active_at(ctx, site_id):
        if "progress" in construction.locked or held(construction.site_entity_id, construction.structure_entity_id):
            continue
        added = round_half_up(construction.cost * share_pct / PERCENT)
        if added <= 0:
            continue
        construction.progress = min(construction.cost, construction.progress + added)
        profile = await ctx.session.get(StructureProfileRow, construction.structure_entity_id)
        if profile is not None:
            profile.progress = clamp_int(construction.progress * PERCENT / construction.cost, 0, PERCENT)
        raised += added
        if construction.progress >= construction.cost:
            await finish(ctx, construction)
    return raised
