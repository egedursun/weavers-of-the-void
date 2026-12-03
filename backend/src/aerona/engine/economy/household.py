from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.commodities import COMMODITIES, FOOD_KINDS
from aerona.catalog.good_builtins import SEED_STOCK
from aerona.catalog.goods_tables import COMMONS_MATERIAL, EATING_ORDER
from aerona.catalog.goods_traits import commodities_with
from aerona.catalog.methods import FUEL_FAMILY, FUEL_HEAT, worked_output_pct
from aerona.constants.units import PERCENT
from aerona.db.read_memo import memoized
from aerona.db.tables.body import MaimedCohortRow
from aerona.db.tables.economy import ProductionRunRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.environment import RegionEnvironmentRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.records import IncidentFactRow
from aerona.db.tables.settlement import SettlementInfrastructureRow
from aerona.db.tables.society import CommunitySocietyRow
from aerona.db.write_guard import held
from aerona.domain.enums.demography import Job
from aerona.domain.enums.divine import DomainHook
from aerona.domain.enums.economy import CommodityKind, GoodsFlow
from aerona.domain.enums.environment import CoastKind, TemperatureBand
from aerona.domain.enums.folk_knowledge import FolkDomain
from aerona.domain.enums.goods_traits import CommodityTrait
from aerona.domain.enums.industry import ProcessKind
from aerona.domain.enums.kinds import GoodCategory
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.society import Commodity, SocialClass
from aerona.engine.body.variants import folk_biology
from aerona.engine.context import TickContext
from aerona.engine.cosmos.world_views import view_of
from aerona.engine.ecology.flora import split_fields
from aerona.engine.economy.book import EconomyBook
from aerona.engine.economy.extraction import tools_factor
from aerona.engine.economy.good_kinds import good_book
from aerona.engine.economy.stocks import DEFAULT_QUALITY, aggregate_need, epoch_need, goods_of, holdings, nourishment_need
from aerona.engine.environment.harvest_harm import shift_harvest
from aerona.engine.environment.profile import CropMix, crop_mix
from aerona.engine.folk_knowledge.factor import folk_factor
from aerona.engine.industry.energy import warm_from_power, worked_by_hand
from aerona.engine.industry.methods import feed, method_for, outdated
from aerona.engine.industry.pollution import fish_factor, region_id_of
from aerona.engine.mind.preferences import demand_factor, market_fit
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.numbers import round_half_up
from aerona.engine.primitives.stats import headcount
from aerona.engine.recording.record import record
from aerona.engine.recording.terms import explaining_alone, term
from aerona.engine.settlement.storage import capacity_of, storage_room, store_kind
from aerona.engine.structures.readers import upkeep_claims
from aerona.rules.registry import Rules

THOUSAND = 1000
HARVEST_STEP = "harvest"
TENTH = 10
COLD_LAND = frozenset({TemperatureBand.FROZEN, TemperatureBand.COLD})
ORCHARD_LAND = frozenset({TemperatureBand.TEMPERATE, TemperatureBand.WARM, TemperatureBand.HOT})
WOODY = frozenset(commodities_with(CommodityTrait.WOODY))

FIRST_TRADED = "trade.product_first_traded"


@dataclass(frozen=True)
class Meal:
    fed_pct: int
    eaten: dict[CommodityKind, int] = field(default_factory=dict)
    short: dict[CommodityKind, int] = field(default_factory=dict)
    wanted: dict[CommodityKind, int] = field(default_factory=dict)
    quality: int = DEFAULT_QUALITY


@dataclass(frozen=True)
class Wear:
    wanted: dict[CommodityKind, int] = field(default_factory=dict)
    got: dict[CommodityKind, int] = field(default_factory=dict)

    @property
    def short(self) -> dict[CommodityKind, int]:
        return {kind: amount - self.got.get(kind, 0) for kind, amount in self.wanted.items() if amount > self.got.get(kind, 0)}


def mix_of(ctx: TickContext, book: EconomyBook, community: EntityRow, sea: int | None = None) -> CropMix:
    region = book.ground.region_of(community.id)
    if region is None:
        return CropMix(1.0, 0.0, 0.0)
    coastal = region.coast_kind is not CoastKind.NONE
    return crop_mix(ctx.rules, farmed=region.farmed, grazed=region.grazed, coastal=coastal, river=region.river_class, sea=sea)


async def fertilise(ctx: TickContext, book: EconomyBook, community: EntityRow, farmers: float) -> float:
    table = ctx.rules.goods
    want = round_half_up(farmers * table.fertiliser_per_1000_farmers / THOUSAND)
    if want <= 0 or held(community.id):
        return 1.0
    goods = await good_book(ctx.session)
    ledger = goods_of(ctx.session, ctx.epoch)
    spread = 0
    for kind in sorted(goods.of_category(GoodCategory.FERTILISER)):
        if spread >= want:
            break
        spread += sum(lot.quantity for lot in await ledger.take(community.id, kind, want - spread, GoodsFlow.INPUT, best_first=False))
    share = min(1.0, spread / want)
    if share <= 0:
        return 1.0
    region_id = region_id_of(book, community.id)
    row = book.pollution.get(region_id) if region_id is not None else None
    if row is not None and not held(region_id or 0) and "water" not in row.locked:
        with explaining_alone():
            term("goods.fertiliser_water_pollution", round_half_up(table.fertiliser_water_pollution * share), source_node_id=community.id)
            row.water = min(PERCENT, row.water + round_half_up(table.fertiliser_water_pollution * share))
    return 1 + table.fertiliser_yield_pct / PERCENT * share


async def harvest_goods(
    ctx: TickContext, book: EconomyBook, community: EntityRow, rate: float, farmer_share: float, *, labour: float = 1.0
) -> dict[CommodityKind, int]:
    table = ctx.rules.economy
    hands = book.hands(community.id, Job.FARMING, Job.HERDING, Job.FISHING, Job.GATHERING)
    farmers = hands if hands is not None else round_half_up(headcount(community) * farmer_share / PERCENT)
    tools = await tools_factor(ctx, community.id, farmers)
    units = farmers * table.farm_units_per_1000_farmers / THOUSAND * rate * tools
    mix = mix_of(ctx, book, community, (await view_of(ctx.session, ctx.rules, community.world_id)).sea_pct)
    farming = method_for(book, community.id, ProcessKind.FARMING)
    fishing = method_for(book, community.id, ProcessKind.FISHING)
    crews = round_half_up(farmers * ctx.rules.energy.extraction_per_100_workers / PERCENT)
    powered = worked_by_hand(book, ctx.rules, community.id, farming.energy, need=farming.energy_need * crews, workers=farmers)
    land = units * worked_output_pct(farming, powered) / PERCENT
    land *= outdated(book, ctx.rules, community.id, ProcessKind.FARMING)
    land *= await feed(ctx, community.id, farming, crews)
    land *= await folk_factor(ctx.session, ctx.rules, community, FolkDomain.WEATHER)
    catch = farmers * table.farm_units_per_1000_farmers / THOUSAND * table.sea_catch_pct / PERCENT * labour * tools
    sea = catch * fish_factor(ctx.rules, book.pollution.get(region_id_of(book, community.id) or -1))
    sea *= outdated(book, ctx.rules, community.id, ProcessKind.FISHING)
    sea *= await ctx.hook_factor(community.id, DomainHook.CATCH)
    sea *= await folk_factor(ctx.session, ctx.rules, community, FolkDomain.WATERS)
    hauled = (
        worked_by_hand(book, ctx.rules, community.id, fishing.energy, need=round_half_up(fishing.energy_need * crews * mix.fish), workers=farmers)
        if mix.fish > 0
        else 1.0
    )
    sea *= worked_output_pct(fishing, hauled) / PERCENT
    fodder = round_half_up(land * mix.pasture * table.fodder_share_pct / PERCENT)
    chain = ctx.rules.food_chain
    herds = round_half_up(land * mix.pasture * await folk_factor(ctx.session, ctx.rules, community, FolkDomain.ANIMALS)) - fodder
    milk = round_half_up(herds * chain.milk_pct / PERCENT)
    fields = land * mix.grain * await fertilise(ctx, book, community, farmers)
    split: dict[CommodityKind, int] = dict(field_goods(ctx, book, community, fields))
    split[CommodityKind.LIVESTOCK] = herds - milk
    split[CommodityKind.MILK] = milk
    split[CommodityKind.DUNG] = round_half_up(herds * chain.dung_per_10 / TENTH)
    split[CommodityKind.FODDER] = fodder
    split[CommodityKind.FISH] = round_half_up(sea * mix.fish)
    for kind, amount in split.items():
        bonus = fishing.quality_bonus if kind is CommodityKind.FISH else farming.quality_bonus
        await goods_of(ctx.session, ctx.epoch).add(community.id, kind, max(0, amount), GoodsFlow.HARVEST, quality=DEFAULT_QUALITY + bonus)
    await first_harvests(ctx, book, community)
    ctx.session.add(
        ProductionRunRow(
            epoch=ctx.epoch,
            community_entity_id=community.id,
            step=HARVEST_STEP,
            output=CommodityKind.GRAIN,
            quantity=max(0, split.get(CommodityKind.GRAIN, 0) + split[CommodityKind.LIVESTOCK]),
            quality=DEFAULT_QUALITY + farming.quality_bonus,
            inputs={},
            workers=farmers,
            method=farming.kind,
        )
    )
    return split


async def first_harvests(ctx: TickContext, book: EconomyBook, community: EntityRow) -> None:
    region = book.ground.region_of(community.id)
    crops = book.crops.fields(region.entity_id) if book.crops is not None and region is not None else []
    grown = sorted({product.product for crop in crops for product, rate in crop.products if rate > 0})
    if not grown or held(community.id):
        return
    statement = (
        select(IncidentFactRow.enum_value)
        .join(IncidentRow, IncidentRow.id == IncidentFactRow.incident_id)
        .join(IncidentParticipantRow, IncidentParticipantRow.incident_id == IncidentFactRow.incident_id)
        .where(IncidentRow.kind == FIRST_TRADED, IncidentParticipantRow.node_id == community.id, IncidentFactRow.key == "product")
    )
    known = set(await ctx.session.scalars(statement))
    for product in grown:
        if product.value not in known:
            await record(ctx, FIRST_TRADED, roles={IncidentRole.SUBJECT: community.id}, facts={"product": product})


def field_goods(ctx: TickContext, book: EconomyBook, community: EntityRow, fields: float) -> dict[CommodityKind, int]:
    region = book.ground.region_of(community.id)
    crops = book.crops.fields(region.entity_id) if book.crops is not None and region is not None else []
    if crops:
        return {kind: round_half_up(amount) for kind, amount in split_fields(ctx.rules, fields, crops).items()}
    tuber_share, fruit_share = field_shares(ctx, book, community)
    shares: dict[CommodityKind, int] = {}
    shares[CommodityKind.GRAIN] = round_half_up(fields * (1 - tuber_share - fruit_share))
    shares[CommodityKind.TUBERS] = round_half_up(fields * tuber_share)
    shares[CommodityKind.FRUIT] = round_half_up(fields * fruit_share)
    return shares


def field_shares(ctx: TickContext, book: EconomyBook, community: EntityRow) -> tuple[float, float]:
    chain = ctx.rules.food_chain
    region = book.ground.region_of(community.id)
    if region is None:
        return chain.tuber_pct / PERCENT, 0.0
    poor = region.temperature_band in COLD_LAND or region.soil_fertility < chain.poor_soil_at
    tubers = (chain.tuber_cold_pct if poor else chain.tuber_pct) / PERCENT
    orchards = region.temperature_band in ORCHARD_LAND and region.moisture >= chain.fruit_moisture_at
    return tubers, (chain.fruit_pct / PERCENT if orchards else 0.0)


def eating_order(staples: tuple[CommodityKind, ...]) -> tuple[CommodityKind, ...]:
    return (*staples, *(kind for kind in EATING_ORDER if kind not in staples))


def diet_demand(rules: Rules, population: int, staples: tuple[CommodityKind, ...], need: int) -> dict[CommodityKind, int]:
    base = {kind: epoch_need(rules, population, kind) for kind in EATING_ORDER}
    weight = {kind: base[kind] * (rules.consumption.staple_demand_pct if kind in staples else PERCENT) / PERCENT for kind in base}
    weighted = sum(weight[kind] * COMMODITIES[kind].nourishment for kind in base)
    scale = need / weighted if weighted > 0 else 0.0
    return {kind: round_half_up(weight[kind] * scale) for kind in base}


async def substitute_order(ctx: TickContext, community: EntityRow, order: tuple[CommodityKind, ...]) -> tuple[CommodityKind, ...]:
    table = ctx.rules.substitution
    society = await ctx.session.get(CommunitySocietyRow, community.id)
    tastes = await market_fit(ctx.session, community.id)

    def cost(kind: CommodityKind) -> float:
        spec = COMMODITIES[kind]
        price = spec.base_price * (society.price(spec.aggregate) / PERCENT if society is not None else 1.0)
        per_meal = price / max(1, spec.nourishment) * table.price_pct / PERCENT
        liking = float(demand_factor(ctx.rules, tastes, kind.value) ** (table.liking_pct / PERCENT))
        return per_meal / max(0.1, liking)

    return tuple(sorted(order, key=lambda kind: (cost(kind), order.index(kind))))


async def seed_reserve(ctx: TickContext, community_id: int) -> dict[CommodityKind, int]:
    goods = await good_book(ctx.session)
    kinds = SEED_STOCK | goods.of_category(GoodCategory.SEED_AND_STOCK)
    stock = await holdings(ctx.session, community_id)
    return {kind: stock.get(kind, 0) * ctx.rules.goods.seed_reserve_pct // PERCENT for kind in sorted(kinds) if stock.get(kind, 0) > 0}


async def eat_seed(
    ctx: TickContext, community: EntityRow, reserve: dict[CommodityKind, int], left: int, *, eaten: dict[CommodityKind, int], tasted: list[tuple[int, int]]
) -> int:
    if left <= 0 or not reserve or held(community.id):
        return left
    ledger = goods_of(ctx.session, ctx.epoch)
    kept = sum(reserve.values())
    gone = 0
    for kind, amount in sorted(reserve.items()):
        value = COMMODITIES[kind].nourishment
        if left <= 0 or value <= 0:
            break
        lots = await ledger.take(community.id, kind, min(amount, -(-left // value)), GoodsFlow.CONSUMPTION, best_first=False)
        taken = sum(lot.quantity for lot in lots)
        tasted.extend((lot.quality, lot.quantity) for lot in lots)
        eaten[kind] = eaten.get(kind, 0) + taken
        gone += taken
        left = max(0, left - taken * value)
    if gone <= 0:
        return left
    cut = round_half_up(ctx.rules.goods.seed_harvest_cut * gone / max(1, kept))
    atlas = await RegionAtlas.load(ctx.session)
    top = atlas.top_region(community.id)
    region = await ctx.session.get(RegionEnvironmentRow, top) if top is not None else None
    if region is not None and not held(region.entity_id) and "harvest_pct" not in region.locked:
        with explaining_alone():
            term("goods.seed_harvest_cut", -cut, source_node_id=community.id)
            shift_harvest(region, -cut)
    await record(ctx, "goods.seed_eaten", roles={IncidentRole.VICTIM: community.id}, facts={"eaten": gone, "cut": cut}, place=community.id)
    return left


async def eat(ctx: TickContext, community: EntityRow, staples: tuple[CommodityKind, ...] = ()) -> Meal:
    population = headcount(community)
    view = await view_of(ctx.session, ctx.rules, community.world_id)
    nature = await folk_biology(ctx.session, community)
    need = round_half_up(nourishment_need(ctx.rules, population) * view.food_need_pct / PERCENT * nature.factor("food_need_pct"))
    if need <= 0:
        return Meal(PERCENT)
    ledger = goods_of(ctx.session, ctx.epoch)
    order = eating_order(staples)
    wanted = diet_demand(ctx.rules, population, staples, need)
    eaten: dict[CommodityKind, int] = {}
    tasted: list[tuple[int, int]] = []
    left = need
    reserve = await seed_reserve(ctx, community.id)
    held_back = await holdings(ctx.session, community.id)
    for kind in order:
        spare = max(0, held_back.get(kind, 0) - reserve.get(kind, 0))
        lots = await ledger.take(community.id, kind, min(wanted.get(kind, 0), spare), GoodsFlow.CONSUMPTION, best_first=False)
        taken = sum(lot.quantity for lot in lots)
        tasted.extend((lot.quality, lot.quantity) for lot in lots)
        eaten[kind] = taken
        left = max(0, left - taken * COMMODITIES[kind].nourishment)
    stock = await holdings(ctx.session, community.id)
    for kind in await substitute_order(ctx, community, order):
        if left <= 0:
            break
        value = COMMODITIES[kind].nourishment
        units = min(stock.get(kind, 0), -(-left // value))
        if units <= 0:
            continue
        lots = await ledger.take(community.id, kind, units, GoodsFlow.CONSUMPTION, best_first=False)
        taken = sum(lot.quantity for lot in lots)
        tasted.extend((lot.quality, lot.quantity) for lot in lots)
        eaten[kind] = eaten.get(kind, 0) + taken
        left = max(0, left - taken * value)
    left = await eat_seed(ctx, community, reserve, left, eaten=eaten, tasted=tasted)
    fed = round_half_up((need - left) * PERCENT / need)
    short = {kind: amount - min(amount, eaten.get(kind, 0)) for kind, amount in wanted.items() if amount > eaten.get(kind, 0)}
    portions = sum(quantity for _, quantity in tasted)
    quality = round_half_up(sum(value * quantity for value, quantity in tasted) / portions) if portions else DEFAULT_QUALITY
    return Meal(fed, eaten, short, wanted, quality)


async def gather_commons(ctx: TickContext, book: EconomyBook, community: EntityRow, farmer_share: float) -> dict[CommodityKind, int]:
    table = ctx.rules.economy
    region = book.ground.region_of(community.id)
    if region is None:
        return {}
    farmers = headcount(community) * farmer_share / PERCENT * await folk_factor(ctx.session, ctx.rules, community, FolkDomain.PLANTS)
    gathered: dict[CommodityKind, int] = {}
    gathered[CommodityKind.TIMBER] = round_half_up(farmers * table.commons_timber_per_1000_farmers / THOUSAND * region.forest_cover / PERCENT)
    gathered[CommodityKind.STONE] = round_half_up(farmers * table.commons_stone_per_1000_farmers / THOUSAND * region.roughness / PERCENT)
    gathered[CommodityKind.PEAT] = round_half_up(farmers * ctx.rules.food_chain.peat_per_1000 / THOUSAND * region.wetland / PERCENT)
    gathered[CommodityKind.HERBS] = round_half_up(
        farmers * table.commons_herbs_per_1000_farmers / THOUSAND * max(region.forest_cover, region.wetland, region.soil_fertility) / PERCENT
    )
    ledger = goods_of(ctx.session, ctx.epoch)
    for kind, amount in gathered.items():
        material = COMMONS_MATERIAL.get(kind)
        await ledger.add(community.id, kind, amount, GoodsFlow.HARVEST, material=material)
    return gathered


@memoized(MaimedCohortRow)
async def maimed_counts(session: AsyncSession) -> dict[int, int]:
    found: dict[int, int] = {}
    for community_id, count in await session.execute(select(MaimedCohortRow.community_entity_id, MaimedCohortRow.count)):
        found[community_id] = found.get(community_id, 0) + count
    return found


async def prosthetic_demand(ctx: TickContext, community: EntityRow) -> int:
    maimed = (await maimed_counts(ctx.session)).get(community.id, 0)
    return round_half_up(maimed * ctx.rules.economy.prosthetic_tools_per_1000_maimed / THOUSAND)


async def wear(ctx: TickContext, community: EntityRow) -> Wear:
    population = headcount(community)
    wanted: dict[CommodityKind, int] = {}
    got: dict[CommodityKind, int] = {}
    claimed = (await upkeep_claims(ctx.session)).get(community.id, {})
    stock = await holdings(ctx.session, community.id) if claimed else {}
    for kind in COMMODITIES:
        if kind in FOOD_KINDS:
            continue
        need = epoch_need(ctx.rules, population, kind)
        if kind is CommodityKind.TOOLS:
            need += await prosthetic_demand(ctx, community)
        if need <= 0:
            continue
        wanted[kind] = need
        spare = need if kind not in claimed else max(0, stock.get(kind, 0) - claimed[kind])
        taken = min(need, spare)
        got[kind] = (
            sum(lot.quantity for lot in await goods_of(ctx.session, ctx.epoch).take(community.id, kind, taken, GoodsFlow.CONSUMPTION, best_first=False))
            if taken > 0
            else 0
        )
    if CommodityKind.FUEL in wanted and got.get(CommodityKind.FUEL, 0) < wanted[CommodityKind.FUEL]:
        got[CommodityKind.FUEL] += await burn_substitutes(ctx, community, wanted[CommodityKind.FUEL] - got[CommodityKind.FUEL])
    return Wear(wanted, got)


def warmed(rules: Rules, book: EconomyBook, community_id: int, worn: Wear) -> Wear:
    got = dict(worn.got)
    heat_of = {kind: int(getattr(rules.energy, FUEL_HEAT[kind])) for kind in FUEL_FAMILY} | {CommodityKind.CLOTH: rules.energy.heat_per_cloth}
    for kind, heat in heat_of.items():
        short = worn.wanted.get(kind, 0) - got.get(kind, 0)
        if short > 0 and heat > 0:
            got[kind] = got.get(kind, 0) + warm_from_power(rules, book, community_id, short * heat) // heat
    return Wear(dict(worn.wanted), got)


async def burn_substitutes(ctx: TickContext, community: EntityRow, short: int) -> int:
    table = ctx.rules.energy
    society = await ctx.session.get(CommunitySocietyRow, community.id)
    fuel_heat = max(1, table.heat_per_fuel)

    def cost(kind: CommodityKind) -> float:
        spec = COMMODITIES[kind]
        price = spec.base_price * (society.price(spec.aggregate) / PERCENT if society is not None else 1.0)
        return price / max(1, int(getattr(table, FUEL_HEAT[kind])))

    covered = 0
    heat = short * fuel_heat
    claimed = (await upkeep_claims(ctx.session)).get(community.id, {})
    stock = await holdings(ctx.session, community.id) if claimed else {}
    for kind in sorted((kind for kind in FUEL_FAMILY if kind not in WOODY), key=lambda item: (cost(item), item.value)):
        per = int(getattr(table, FUEL_HEAT[kind]))
        if heat <= 0 or per <= 0:
            continue
        wanted = -(-heat // per)
        units = wanted if kind not in claimed else min(wanted, max(0, stock.get(kind, 0) - claimed[kind]))
        if units <= 0:
            continue
        burned = sum(lot.quantity for lot in await goods_of(ctx.session, ctx.epoch).take(community.id, kind, units, GoodsFlow.CONSUMPTION, best_first=False))
        heat -= burned * per
        covered += burned * per // fuel_heat
    return min(short, covered)


async def enforce_storage(ctx: TickContext, book: EconomyBook, community: EntityRow) -> int:
    population = headcount(community)
    spilled = 0
    stock = await holdings(ctx.session, community.id)
    infrastructure = await ctx.session.get(SettlementInfrastructureRow, community.id)
    for aggregate in Commodity:
        family = {kind: quantity for kind, quantity in stock.items() if COMMODITIES[kind].aggregate is aggregate and quantity > 0}
        stocked = sum(family.values())
        need = aggregate_need(ctx.rules, population, aggregate)
        store = book.workshop(community.id, store_kind(aggregate))
        room = storage_room(ctx.rules, capacity_of(ctx.rules, infrastructure, store, aggregate, book.design_of(store)), need)
        excess = stocked - room
        if excess <= 0:
            continue
        for kind, quantity in sorted(family.items(), key=lambda item: (-item[1], item[0].value)):
            part = min(quantity, round_half_up(excess * quantity / stocked))
            spilled += sum(lot.quantity for lot in await goods_of(ctx.session, ctx.epoch).take(community.id, kind, part, GoodsFlow.OVERFLOW, best_first=False))
    return spilled


def farmer_share(book: EconomyBook, community: EntityRow) -> float:
    row = book.societies.get(community.id)
    return row.share(SocialClass.FARMER) if row is not None else PERCENT / len(SocialClass)
