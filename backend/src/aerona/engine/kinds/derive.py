from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select

from aerona.catalog.commodities import COMMODITIES
from aerona.constants.units import PERCENT
from aerona.db.kind_concepts.crafts import SPECS as CRAFTS
from aerona.db.kind_concepts.registry import CONCEPTS
from aerona.db.kind_concepts.spec import ConceptSpec
from aerona.db.record_context import Term
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.kinds import GoodKindRow, KindHoldingRow, KindRow
from aerona.db.write_guard import held
from aerona.domain.enums.economy import CommodityKind
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.kinds import KindConcept, KindSpread, KindStance
from aerona.domain.enums.loops import BalanceLoop
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.context import TickContext
from aerona.engine.demography.prices import market_index
from aerona.engine.kinds.acts import filled
from aerona.engine.kinds.life import CARRIED
from aerona.engine.loops.delay import lagged
from aerona.engine.primitives.folk import towns_of_people
from aerona.engine.primitives.naming import Namer, seed_of
from aerona.engine.primitives.numbers import clamp_int, scaled_cap
from aerona.engine.primitives.queries import count_societies, ended_node
from aerona.engine.recording.record import record
from aerona.language.generator import NameKind

Tied = Callable[[TickContext, KindRow], Awaitable[set[CommodityKind]]]
Swap = Callable[[TickContext, KindRow, KindRow, CommodityKind, CommodityKind], Awaitable[None]]


LINEAGE_DEPTH = 12


@dataclass
class DeriveTally:
    substituted: int = 0
    fused: int = 0
    prestige_moved: int = 0
    invented: int = 0


async def good_ties(_ctx: TickContext, kind: KindRow) -> set[CommodityKind]:
    stocked = kind.stocked_as if isinstance(kind, GoodKindRow) else None
    return {stocked} if stocked is not None else set()


async def good_swap(_ctx: TickContext, _old: KindRow, new: KindRow, _scarce: CommodityKind, plenty: CommodityKind) -> None:
    if isinstance(new, GoodKindRow):
        new.stocked_as = plenty


TIES: Mapping[KindConcept, tuple[Tied, Swap]] = {KindConcept.GOOD: (good_ties, good_swap)}
OWN_DERIVATION = frozenset({KindConcept.DISH, KindConcept.DRINK, KindConcept.CUISINE})


PRICES = "kind_prices"


async def prices_of(ctx: TickContext, holder_id: int) -> dict[CommodityKind, int]:
    cache: dict[int, dict[CommodityKind, int]] = ctx.session.info.setdefault(PRICES, {})
    if holder_id not in cache:
        cache[holder_id] = await read_prices(ctx, holder_id)
    return cache[holder_id]


async def read_prices(ctx: TickContext, holder_id: int) -> dict[CommodityKind, int]:
    holder = await ctx.session.get(EntityRow, holder_id)
    if holder is None:
        return {}
    towns = [holder.id] if holder.entity_type is EntityType.SETTLEMENT else await towns_of_people(ctx.session, holder.id)
    found: dict[CommodityKind, int] = {}
    for town in towns:
        for commodity, index in (await market_index(ctx.session, town)).items():
            found[commodity] = max(found.get(commodity, 0), index)
    return found


def plentiful(prices: Mapping[CommodityKind, int], scarce: CommodityKind) -> CommodityKind | None:
    family = COMMODITIES[scarce].family
    options = [kind for kind, index in prices.items() if kind is not scarce and COMMODITIES[kind].family is family and index < prices[scarce]]
    return min(options, key=lambda kind: (prices[kind], kind.value), default=None)


def copied(spec: ConceptSpec, source: KindRow, target: KindRow) -> None:
    for item in spec.properties:
        setattr(target, item.column, getattr(source, item.column))


async def derived(ctx: TickContext, spec: ConceptSpec, source: KindRow, holder_id: int, salt: str) -> KindRow | None:
    if await ended_node(ctx.session, holder_id):
        return None
    name = await Namer(ctx.session, ctx.rules).from_speaker(holder_id, seed_of(salt, spec.concept.value, source.id, holder_id, ctx.epoch), NameKind.GENERAL)
    if name is None:
        return None
    row = spec.table(name=name, category=spec.category(source.category_key()), world_id=source.world_id, origin_node_id=holder_id)
    copied(spec, source, row)
    filled(spec, row)
    row.derived_from_id = source.id
    row.created_epoch = ctx.epoch
    row.locked = []
    ctx.session.add(row)
    await ctx.session.flush()
    ctx.session.add(
        KindHoldingRow(
            concept=spec.concept,
            kind_id=row.id,
            holder_node_id=holder_id,
            stance=KindStance.MAKES,
            strength=ctx.rules.kinds.founding_strength,
            spread=KindSpread.INVENTED,
            since_epoch=ctx.epoch,
            locked=[],
        )
    )
    await ctx.session.flush()
    return row


async def derivatives(ctx: TickContext, spec: ConceptSpec, source: KindRow) -> list[KindRow]:
    query = select(spec.table).where(spec.table.derived_from_id == source.id, spec.table.retired.is_(False)).order_by(spec.table.id)
    return [row for row in await ctx.session.scalars(query) if row.world_id == source.world_id]


async def holds_any(ctx: TickContext, concept: KindConcept, holder_id: int, kinds: list[KindRow]) -> bool:
    if not kinds:
        return False
    query = select(KindHoldingRow.id).where(
        KindHoldingRow.concept == concept, KindHoldingRow.holder_node_id == holder_id, KindHoldingRow.kind_id.in_([row.id for row in kinds])
    )
    return await ctx.session.scalar(query.limit(1)) is not None


async def lineage(ctx: TickContext, spec: ConceptSpec, kind: KindRow) -> list[KindRow]:
    found = [kind]
    while found[-1].derived_from_id is not None and len(found) < LINEAGE_DEPTH:
        parent = await ctx.session.get(spec.table, found[-1].derived_from_id)
        if parent is None or parent in found:
            break
        found.append(parent)
    return found


async def already_joined(ctx: TickContext, spec: ConceptSpec, holder_id: int, first: KindRow, second: KindRow) -> bool:
    first_line, second_line = await lineage(ctx, spec, first), await lineage(ctx, spec, second)
    if {row.id for row in first_line} & {row.id for row in second_line}:
        return True
    offspring = [child for row in (*first_line, *second_line) for child in await derivatives(ctx, spec, row)]
    return await holds_any(ctx, spec.concept, holder_id, offspring)


async def adopted(ctx: TickContext, concept: KindConcept, holder_id: int, kind: KindRow) -> None:
    if await ended_node(ctx.session, holder_id):
        return
    ctx.session.add(
        KindHoldingRow(
            concept=concept,
            kind_id=kind.id,
            holder_node_id=holder_id,
            stance=KindStance.USES,
            strength=ctx.rules.kinds.adoption_strength,
            spread=KindSpread.CONTACT,
            since_epoch=ctx.epoch,
            locked=[],
        )
    )
    await ctx.session.flush()


async def replacement(ctx: TickContext, spec: ConceptSpec, kind: KindRow, holding: KindHoldingRow, tally: DeriveTally) -> KindRow | None:
    known = await derivatives(ctx, spec, kind)
    if await holds_any(ctx, holding.concept, holding.holder_node_id, known):
        return None
    if not known:
        return await derived(ctx, spec, kind, holding.holder_node_id, "kind.substitute.name")
    await adopted(ctx, holding.concept, holding.holder_node_id, known[0])
    if "strength" not in holding.locked:
        holding.strength = clamp_int(holding.strength - ctx.rules.kinds.substitution_fade, 0, PERCENT)
    tally.substituted += 1
    return None


def lowered(row: KindRow, column: str, pct: int) -> None:
    value = getattr(row, column, None)
    if isinstance(value, int) and column not in row.locked:
        setattr(row, column, max(0, value * (PERCENT - pct) // PERCENT))


async def substitute(ctx: TickContext, holding: KindHoldingRow, tally: DeriveTally) -> None:
    table = ctx.rules.kinds
    ties = TIES.get(holding.concept)
    spec = CONCEPTS.get(holding.concept)
    if ties is None or spec is None:
        return
    kind = await ctx.session.get(spec.table, holding.kind_id)
    if kind is None or kind.retired:
        return
    tied, swap = ties
    prices = await prices_of(ctx, holding.holder_node_id)
    scarce = max((item for item in await tied(ctx, kind) if item in prices), key=lambda item: prices[item], default=None)
    if scarce is None:
        return
    felt = await lagged(ctx, BalanceLoop.KIND_SUBSTITUTION, holding.holder_node_id, prices[scarce], subject=kind.id)
    if felt < table.scarcity_index:
        return
    plenty = plentiful(prices, scarce)
    if plenty is None or not ctx.rng(seed_of("kind.substitute", holding.id, ctx.epoch)).chance(table.substitution_pct):
        return
    row = await replacement(ctx, spec, kind, holding, tally)
    if row is None:
        return
    await swap(ctx, kind, row, scarce, plenty)
    lowered(row, "base_value", table.substitute_value_pct)
    lowered(row, "prestige", table.substitute_value_pct)
    if "strength" not in holding.locked:
        holding.strength = clamp_int(holding.strength - table.substitution_fade, 0, PERCENT)
    tally.substituted += 1
    await record(
        ctx,
        "kinds.substituted",
        roles={IncidentRole.OWNER: holding.holder_node_id},
        facts={"concept": holding.concept, "kind": kind.name, "substitute": row.name, "scarce": scarce, "plenty": plenty, "price_index": felt},
        terms=(Term("market.price", prices[scarce], source_node_id=holding.holder_node_id), Term("kinds.scarcity_index", table.scarcity_index)),
    )


def averaged(spec: ConceptSpec, first: KindRow, second: KindRow, target: KindRow) -> None:
    for item in spec.properties:
        one, other = getattr(first, item.column), getattr(second, item.column)
        if item.options is None and isinstance(one, int) and isinstance(other, int):
            setattr(target, item.column, (one + other) // 2)


async def fuse(ctx: TickContext, holder_id: int, holdings: list[KindHoldingRow], tally: DeriveTally) -> None:
    table = ctx.rules.kinds
    strong = [row for row in holdings if row.stance in CARRIED and row.strength >= table.fusion_strength]
    by_concept: dict[KindConcept, list[tuple[KindHoldingRow, KindRow]]] = {}
    for holding in strong:
        if holding.concept in OWN_DERIVATION:
            continue
        spec = CONCEPTS.get(holding.concept)
        kind = await ctx.session.get(spec.table, holding.kind_id) if spec is not None else None
        if kind is not None and not kind.retired:
            by_concept.setdefault(holding.concept, []).append((holding, kind))
    for concept, pairs in sorted(by_concept.items()):
        spec = CONCEPTS[concept]
        for index, (first_holding, first) in enumerate(pairs):
            match = next(
                (
                    (other_holding, other)
                    for other_holding, other in pairs[index + 1 :]
                    if other.category_key() == first.category_key() and other.origin_node_id != first.origin_node_id and other.derived_from_id != first.id
                ),
                None,
            )
            if match is None:
                continue
            if not ctx.rng(seed_of("kind.fuse", holder_id, first.id, match[1].id, ctx.epoch)).chance(table.fusion_pct):
                continue
            stronger = first if first_holding.strength >= match[0].strength else match[1]
            weaker = match[1] if stronger is first else first
            if await already_joined(ctx, spec, holder_id, stronger, weaker):
                continue
            row = await derived(ctx, spec, stronger, holder_id, "kind.fuse.name")
            if row is None:
                return
            averaged(spec, stronger, weaker, row)
            tally.fused += 1
            await record(
                ctx,
                "kinds.fused",
                roles={IncidentRole.OWNER: holder_id},
                facts={"concept": concept, "kind": row.name, "stronger": stronger.name, "weaker": weaker.name},
            )
            return


async def tend_prestige(ctx: TickContext, tally: DeriveTally) -> None:
    table = ctx.rules.kinds
    saturation = scaled_cap(table.prestige_saturation, table.prestige_saturation_community_divisor, await count_societies(ctx.session))
    counts: dict[tuple[KindConcept, int], int] = {}
    for concept, kind_id in await ctx.session.execute(select(KindHoldingRow.concept, KindHoldingRow.kind_id).where(KindHoldingRow.stance.in_(sorted(CARRIED)))):
        counts[concept, kind_id] = counts.get((concept, kind_id), 0) + 1
    for concept, spec in CONCEPTS.items():
        if "prestige" not in {item.column for item in spec.properties}:
            continue
        for kind in list(await ctx.session.scalars(select(spec.table).where(spec.table.retired.is_(False)).order_by(spec.table.id))):
            prestige = getattr(kind, "prestige", None)
            if not isinstance(prestige, int) or "prestige" in kind.locked or (kind.origin_node_id is not None and held(kind.origin_node_id)):
                continue
            seen = await lagged(ctx, BalanceLoop.KIND_PRESTIGE, kind.origin_node_id, counts.get((concept, kind.id), 0), subject=kind.id)
            shift = -table.prestige_fade if seen >= saturation else table.prestige_gain * seen // saturation
            if shift:
                cast(Any, kind).prestige = clamp_int(prestige + shift, 0, PERCENT)
                tally.prestige_moved += 1


async def invent_missing(ctx: TickContext, tally: DeriveTally) -> None:
    held_concepts: dict[int, set[KindConcept]] = {}
    for holder_id, concept in await ctx.session.execute(select(KindHoldingRow.holder_node_id, KindHoldingRow.concept)):
        held_concepts.setdefault(holder_id, set()).add(concept)
    peoples = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.entity_type == EntityType.PEOPLE, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    for people in list(peoples):
        if held(people.id):
            continue
        for spec in CRAFTS:
            if spec.concept in held_concepts.get(people.id, set()):
                continue
            rng = ctx.rng(seed_of("kind.invent", spec.concept.value, people.id, ctx.epoch))
            if not rng.chance(ctx.rules.kinds.invent_pct):
                continue
            spoken = await Namer(ctx.session, ctx.rules).from_speaker(
                people.id, seed_of("kind.invent.name", spec.concept.value, people.id, ctx.epoch), NameKind.GENERAL
            )
            name = spoken or f"{spec.label} of {people.name}"
            row = spec.table(name=name, category=rng.pick(list(spec.category)), world_id=people.world_id, origin_node_id=people.id)
            filled(spec, row)
            row.created_epoch = ctx.epoch
            row.locked = []
            ctx.session.add(row)
            await ctx.session.flush()
            ctx.session.add(
                KindHoldingRow(
                    concept=spec.concept,
                    kind_id=row.id,
                    holder_node_id=people.id,
                    stance=KindStance.MAKES,
                    strength=ctx.rules.kinds.founding_strength,
                    spread=KindSpread.INVENTED,
                    since_epoch=ctx.epoch,
                    locked=[],
                )
            )
            tally.invented += 1
            await record(ctx, "kinds.invented", roles={IncidentRole.OWNER: people.id}, facts={"concept": spec.concept, "kind": row.name})


async def derive_kinds(ctx: TickContext) -> DeriveTally:
    tally = DeriveTally()
    await tend_prestige(ctx, tally)
    await invent_missing(ctx, tally)
    holdings = [row for row in await ctx.session.scalars(select(KindHoldingRow).order_by(KindHoldingRow.id)) if not held(row.holder_node_id)]
    by_holder: dict[int, list[KindHoldingRow]] = {}
    for holding in holdings:
        by_holder.setdefault(holding.holder_node_id, []).append(holding)
        if holding.stance in CARRIED:
            await substitute(ctx, holding, tally)
    for holder_id, rows in sorted(by_holder.items()):
        await fuse(ctx, holder_id, rows, tally)
    await ctx.session.flush()
    return tally
