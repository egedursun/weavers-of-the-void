from itertools import combinations

from sqlalchemy import func, select

from aerona.catalog.power_ways import LOCUS_BOUNDS, ORIGIN_LOCI, PLACED_BOUNDS, RENEWAL_BOUNDS, RENEWAL_TIDES, SKY_TIDE, STANCE_LAWS, TENET_STANCES, WIELDING
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.environment import WorldSeasonRow
from aerona.db.tables.faith import CultDoctrineRow, CultTenetRow
from aerona.db.tables.polity import PolityProfileRow
from aerona.db.tables.powers import (
    MagicSystemGrammarRow,
    MagicSystemRow,
    MagicSystemSourceRow,
    PowerRestrictionRow,
    PowerRow,
    PowerSourceInteractionRow,
    PowerSourceRow,
    SourceDensityRow,
    SourceLawRow,
    SourceStanceRow,
    SourceTideRow,
    SystemRestrictionRow,
)
from aerona.db.write_guard import held
from aerona.domain.enums.arcana import SpellForm, SpellTechnique
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.powers import GiftedStance, PowerState, PowerVisibility, SourceAccess, SourceLocus, SourceRelation, SourceRenewal
from aerona.engine.context import TickContext
from aerona.engine.powers.control import SourceDraft, create_source
from aerona.engine.powers.society import BORN_ORIGINS
from aerona.engine.powers.sources import density_row, know
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.queries import canon
from aerona.engine.primitives.stats import stat_or


async def take_bounds(ctx: TickContext, power: PowerRow) -> int:
    source = await ctx.session.get(PowerSourceRow, power.source_id) if power.source_id is not None else None
    if source is None:
        return 0
    kinds = {kind for kind in (RENEWAL_BOUNDS[source.renewal], LOCUS_BOUNDS[source.drawn_from]) if kind is not None}
    known = set(await ctx.session.scalars(select(PowerRestrictionRow.kind).where(PowerRestrictionRow.power_id == power.id)))
    holder = await ctx.session.get(EntityRow, power.holder_node_id)
    made = 0
    for kind in sorted(kinds - known):
        ref = holder.location_id if holder is not None and kind in PLACED_BOUNDS else None
        ctx.session.add(PowerRestrictionRow(power_id=power.id, kind=kind, ref_node_id=ref, detail=None, broken=False, locked=[]))
        made += 1
    return made


async def keep_tides(ctx: TickContext) -> int:
    tided = set(await ctx.session.scalars(select(SourceTideRow.source_id)))
    made = 0
    for source in list(await ctx.session.scalars(select(PowerSourceRow).order_by(PowerSourceRow.id))):
        cycle = RENEWAL_TIDES[source.renewal] or (SKY_TIDE if source.drawn_from is SourceLocus.SKY else None)
        if cycle is None or source.id in tided or held(source.scope_node_id):
            continue
        phase = ctx.rng(f"source.tide.{source.id}").below(4)
        ctx.session.add(SourceTideRow(source_id=source.id, cycle=cycle, period=4, amplitude=ctx.rules.power_sources.tide_amplitude, phase=phase, locked=[]))
        made += 1
    return made


async def renewal_of_land(ctx: TickContext, region: EntityRow) -> SourceRenewal:
    choices = [SourceRenewal.RETURN_TO_PLACE]
    growth = list(await ctx.session.scalars(select(WorldSeasonRow.growth).where(WorldSeasonRow.world_id == region.world_id)))
    if growth and max(growth) - min(growth) >= ctx.rules.power_sources.seasonal_swing:
        choices.append(SourceRenewal.SEASON)
    moons = await ctx.session.scalar(select(func.count()).select_from(WorldRow).where(WorldRow.parent_world_id == region.world_id))
    if moons:
        choices.append(SourceRenewal.SKY_CYCLE)
    return ctx.rng(f"source.renewal.{region.id}").pick(choices)


async def raise_local_sources(ctx: TickContext) -> int:
    table = ctx.rules.power_sources
    seated = set(await ctx.session.scalars(select(PowerSourceRow.scope_node_id).where(PowerSourceRow.scope_node_id.is_not(None))))
    raised = 0
    for region in await canon(ctx.session, [EntityType.REGION]):
        if region.id in seated or held(region.id) or stat_or(region, "magic", 0) < table.local_source_magic:
            continue
        if not ctx.rng(f"source.local.{region.id}.{ctx.epoch}").chance(table.local_source_chance):
            continue
        draft = SourceDraft(
            name=f"Source of {region.name}",
            scope_id=region.id,
            locus=SourceLocus.PLACE,
            renewal=await renewal_of_land(ctx, region),
            access=SourceAccess.ANYONE,
            visibility=PowerVisibility.SUBTLE,
            stability=stat_or(region, "magic", 0),
        )
        source = await create_source(ctx, draft)
        await density_row(ctx, source, region.id)
        raised += 1
    return raised


async def keep_interactions(ctx: TickContext) -> int:
    drawn: dict[int, set[int]] = {}
    for source_id, region_id in (await ctx.session.execute(select(SourceDensityRow.source_id, SourceDensityRow.region_entity_id))).all():
        drawn.setdefault(region_id, set()).add(source_id)
    known = {
        frozenset(pair)
        for pair in (await ctx.session.execute(select(PowerSourceInteractionRow.first_source_id, PowerSourceInteractionRow.second_source_id))).all()
    }
    sources = {row.id: row for row in await ctx.session.scalars(select(PowerSourceRow))}
    made = 0
    for region_id, here in sorted(drawn.items()):
        if held(region_id):
            continue
        for first, second in combinations(sorted(here), 2):
            if frozenset((first, second)) in known or first not in sources or second not in sources:
                continue
            if sources[first].drawn_from is not sources[second].drawn_from:
                continue
            ctx.session.add(
                PowerSourceInteractionRow(
                    first_source_id=first,
                    second_source_id=second,
                    relation=SourceRelation.CONFLICTS,
                    strength=ctx.rules.power_sources.shared_land_strength,
                    locked=[],
                )
            )
            known.add(frozenset((first, second)))
            made += 1
    return made


async def learn_by_use(ctx: TickContext) -> int:
    gain = ctx.rules.power_sources.wielding_gain
    learned = 0
    wielded = select(PowerRow).where(PowerRow.source_id.is_not(None), PowerRow.state.in_(sorted(WIELDING))).order_by(PowerRow.id)
    for power in list(await ctx.session.scalars(wielded)):
        holder = await ctx.session.get(EntityRow, power.holder_node_id)
        if holder is None or holder.status is not EntityStatus.CANON or held(holder.id) or power.source_id is None:
            continue
        await know(ctx, power.source_id, holder.id, gain)
        if holder.location_id is not None and not held(holder.location_id) and (power.last_used_epoch or -1) >= ctx.epoch - 1:
            await know(ctx, power.source_id, holder.location_id, max(1, gain // 2))
        learned += 1
    return learned


async def take_stances(ctx: TickContext) -> int:
    sources = list(await ctx.session.scalars(select(PowerSourceRow).order_by(PowerSourceRow.id)))
    tenets: dict[int, set[TenetKind]] = {}
    for cult_id, tenet in (await ctx.session.execute(select(CultTenetRow.cult_entity_id, CultTenetRow.tenet))).all():
        tenets.setdefault(cult_id, set()).add(tenet)
    worshipping = set(await ctx.session.scalars(select(BondRow.source_node_id).where(BondRow.kind == BondKind.WORSHIPS, BondRow.state == BondState.ACTIVE)))
    cults = await ctx.session.scalars(
        select(EntityRow.id).where(EntityRow.entity_type == EntityType.CULT, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    taken = 0
    for cult_id in list(cults):
        if held(cult_id):
            continue
        held_tenets = tenets.get(cult_id, set())
        doctrine = await ctx.session.get(CultDoctrineRow, cult_id)
        general = doctrine.power_stance if doctrine is not None and doctrine.power_stance is not GiftedStance.SILENT else None
        ruling = next((TENET_STANCES[tenet] for tenet in sorted(TENET_STANCES, key=lambda item: item.value) if tenet in held_tenets), general)
        for source in sources:
            stance = GiftedStance.SACRED if source.drawn_from is SourceLocus.PATRON and cult_id in worshipping else ruling
            if stance is None:
                continue
            taken += await set_stance(ctx, cult_id, source.id, stance)
    return taken


async def set_stance(ctx: TickContext, cult_id: int, source_id: int, stance: GiftedStance) -> int:
    row = await ctx.session.scalar(select(SourceStanceRow).where(SourceStanceRow.cult_entity_id == cult_id, SourceStanceRow.source_id == source_id))
    if row is None:
        ctx.session.add(SourceStanceRow(cult_entity_id=cult_id, source_id=source_id, stance=stance, locked=[]))
        return 1
    if "stance" in row.locked or row.stance is stance:
        return 0
    row.stance = stance
    return 1


async def name_sources_in_law(ctx: TickContext) -> int:
    named = 0
    realms = select(PolityProfileRow).where(PolityProfileRow.state_religion_id.is_not(None)).order_by(PolityProfileRow.polity_entity_id)
    for profile in list(await ctx.session.scalars(realms)):
        if held(profile.polity_entity_id) or profile.state_religion_id is None:
            continue
        stances = await ctx.session.scalars(
            select(SourceStanceRow).where(SourceStanceRow.cult_entity_id == profile.state_religion_id).order_by(SourceStanceRow.id)
        )
        for stance in list(stances):
            level = STANCE_LAWS[stance.stance]
            if level is None:
                continue
            row = await ctx.session.scalar(
                select(SourceLawRow).where(SourceLawRow.polity_entity_id == profile.polity_entity_id, SourceLawRow.source_id == stance.source_id)
            )
            if row is None:
                ctx.session.add(SourceLawRow(polity_entity_id=profile.polity_entity_id, source_id=stance.source_id, level=level, locked=[]))
                named += 1
            elif "level" not in row.locked and row.level is not level:
                row.level = level
                named += 1
    return named


async def place_powers(ctx: TickContext) -> int:
    systems = {row.scope_node_id: row for row in await ctx.session.scalars(select(MagicSystemRow).order_by(MagicSystemRow.id))}
    drawn: dict[int, list[PowerSourceRow]] = {}
    for system_id, kept in (
        await ctx.session.execute(
            select(MagicSystemSourceRow.system_id, PowerSourceRow)
            .join(PowerSourceRow, PowerSourceRow.id == MagicSystemSourceRow.source_id)
            .order_by(MagicSystemSourceRow.id)
        )
    ).all():
        drawn.setdefault(system_id, []).append(kept)
    unplaced = select(PowerRow).where((PowerRow.system_id.is_(None)) | (PowerRow.source_id.is_(None))).order_by(PowerRow.id)
    placed = 0
    for power in list(await ctx.session.scalars(unplaced)):
        holder = await ctx.session.get(EntityRow, power.holder_node_id)
        if holder is None or holder.status is not EntityStatus.CANON or held(holder.id) or holder.world_id is None:
            continue
        system = systems.get(holder.world_id)
        if system is None:
            continue
        if power.system_id is None and "system_id" not in power.locked:
            power.system_id = system.id
            placed += 1
        source = await gift_source(ctx, power, holder, drawn.get(system.id, []))
        if power.source_id is None and source is not None and "source_id" not in power.locked:
            power.source_id = source.id
            placed += 1
    return placed


async def gift_source(ctx: TickContext, power: PowerRow, holder: EntityRow, sources: list[PowerSourceRow]) -> PowerSourceRow | None:
    if power.origin not in BORN_ORIGINS:
        locus = ORIGIN_LOCI[power.origin]
        return next((row for row in sources if row.drawn_from is locus), None)
    if not sources:
        return None
    region = (await RegionAtlas.load(ctx.session)).top_region(holder.id)
    dense = {
        source: density
        for source, density in await ctx.session.execute(
            select(SourceDensityRow.source_id, SourceDensityRow.density).where(SourceDensityRow.region_entity_id == region).order_by(SourceDensityRow.source_id)
        )
    }
    if dense:
        return max(sources, key=lambda row: (dense.get(row.id, 0), -row.id))
    return ctx.rng(f"power.gift_source.{power.id}").pick(sources)


async def grammar_of(ctx: TickContext, world_id: int | None) -> tuple[list[SpellTechnique], list[SpellForm]]:
    system = await ctx.session.scalar(select(MagicSystemRow.id).where(MagicSystemRow.scope_node_id == world_id).order_by(MagicSystemRow.id).limit(1))
    rows = (
        await ctx.session.execute(select(MagicSystemGrammarRow.technique, MagicSystemGrammarRow.form).where(MagicSystemGrammarRow.system_id == system))
    ).all()
    techniques = sorted({technique for technique, _ in rows if technique is not None}, key=lambda item: item.value)
    forms = sorted({form for _, form in rows if form is not None}, key=lambda item: item.value)
    return techniques or list(SpellTechnique), forms or list(SpellForm)


async def keep_grammar(ctx: TickContext) -> int:
    spoken = {row.system_id for row in await ctx.session.scalars(select(MagicSystemGrammarRow))}
    made = 0
    for system in list(await ctx.session.scalars(select(MagicSystemRow).order_by(MagicSystemRow.id))):
        if system.id in spoken or held(system.scope_node_id):
            continue
        used = (await ctx.session.execute(select(PowerRow.technique, PowerRow.form).where(PowerRow.system_id == system.id))).all()
        for technique in sorted({technique for technique, _ in used}, key=lambda item: item.value):
            ctx.session.add(MagicSystemGrammarRow(system_id=system.id, technique=technique, form=None, locked=[]))
            made += 1
        for form in sorted({form for _, form in used}, key=lambda item: item.value):
            ctx.session.add(MagicSystemGrammarRow(system_id=system.id, technique=None, form=form, locked=[]))
            made += 1
    return made


async def keep_system_bounds(ctx: TickContext) -> int:
    bounded = {row.system_id for row in await ctx.session.scalars(select(SystemRestrictionRow))}
    made = 0
    for system in list(await ctx.session.scalars(select(MagicSystemRow).order_by(MagicSystemRow.id))):
        if system.id in bounded or held(system.scope_node_id):
            continue
        used = select(PowerRow.source_id).where(PowerRow.system_id == system.id, PowerRow.state != PowerState.LOST, PowerRow.source_id.is_not(None))
        sources = list(
            await ctx.session.scalars(
                select(PowerSourceRow)
                .join(MagicSystemSourceRow, MagicSystemSourceRow.source_id == PowerSourceRow.id)
                .where(MagicSystemSourceRow.system_id == system.id, PowerSourceRow.id.in_(used))
            )
        )
        shared = (
            set.intersection(*({kind for kind in (RENEWAL_BOUNDS[row.renewal], LOCUS_BOUNDS[row.drawn_from]) if kind is not None} for row in sources))
            if sources
            else set()
        )
        for kind in sorted(shared, key=lambda item: item.value):
            ctx.session.add(SystemRestrictionRow(system_id=system.id, kind=kind, detail=None, locked=[]))
            made += 1
    return made


async def keep_ways(ctx: TickContext) -> dict[str, int]:
    counts = {
        "local_sources_raised": await raise_local_sources(ctx),
        "powers_placed_in_their_ways": await place_powers(ctx),
        "source_tides_set": await keep_tides(ctx),
        "source_interactions_found": await keep_interactions(ctx),
        "sources_learned_by_use": await learn_by_use(ctx),
        "source_stances_taken": await take_stances(ctx),
    }
    await ctx.session.flush()
    counts["sources_named_in_law"] = await name_sources_in_law(ctx)
    counts["system_grammars_spoken"] = await keep_grammar(ctx)
    counts["system_bounds_set"] = await keep_system_bounds(ctx)
    await ctx.session.flush()
    return counts
