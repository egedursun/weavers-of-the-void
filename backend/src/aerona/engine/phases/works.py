from sqlalchemy import select

from aerona.catalog.eras import ERA_FLOORS
from aerona.catalog.life.domain import GONE_STATES, STANDING_STATES
from aerona.catalog.structures import ENGINE_KIND_STRUCTURES
from aerona.constants.units import PERCENT
from aerona.core.errors import ValidationFailedError
from aerona.core.grammar import spoken
from aerona.db.fixups import marker
from aerona.db.tables.cosmos import AppliedFixupRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.settlement import SettlementProfileRow
from aerona.db.tables.structures import ConstructionRow, StructureProfileRow
from aerona.db.write_guard import held
from aerona.domain.enums.bond import BondKind
from aerona.domain.enums.entity import COMMUNITY_TYPES, EngineKind, EntityType
from aerona.domain.enums.mind import ActKind
from aerona.domain.enums.society import KnowledgeBranch, SocialClass
from aerona.domain.enums.structure import ConstructionStatus, StructureKind
from aerona.engine.context import TickContext
from aerona.engine.environment.years import world_years
from aerona.engine.eras.effects import world_start
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.mind.hooks import judged
from aerona.engine.phase import Phase
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.folk import towns_of_people
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.numbers import clamp_int, round_half_up
from aerona.engine.primitives.queries import active_bonds, canon, living_entity
from aerona.engine.primitives.society import class_shares
from aerona.engine.primitives.stats import set_stats, stat, stat_or
from aerona.engine.structures.construction import Commission, active_at, advance, begin, finish
from aerona.engine.structures.needs import GROWING, commission_level, facts_for, founding_order, plan_weights, wanted
from aerona.engine.structures.spec import resolve, slots_for, tier_allows, works_at_once
from aerona.rules.registry import Rules

BUILDER_TYPES = (EntityType.SETTLEMENT, EntityType.PEOPLE)
FOUNDED_FIXUP = "works.founded_in_age"
OWNER_BOND_KINDS = (BondKind.BUILT, BondKind.OWNS, BondKind.RULES)


def prosperity_of(rules: Rules, community: EntityRow) -> int:
    prosperity = stat(community, "prosperity")
    if prosperity is not None:
        return prosperity
    if community.entity_type is EntityType.PEOPLE:
        life = rules.deep_life
        return life.structure_people_prosperity_base + round_half_up((stat(community, "craft") or 0) / life.structure_people_craft_divisor)
    return 0


async def craft_ready(ctx: TickContext, community: EntityRow, knowledge: KnowledgeMap) -> bool:
    life = ctx.rules.deep_life
    shares = await class_shares(ctx.session, ctx.rules, community.id)
    return (
        shares[SocialClass.ARTISAN] >= life.structure_min_artisan_pct
        or (stat(community, "craft") or 0) >= life.structure_min_craft
        or knowledge.knows(community.id, KnowledgeBranch.ARCHITECTURE)
    )


def can_build(rules: Rules, community: EntityRow) -> bool:
    life = rules.deep_life
    population = stat(community, "population") or 0
    minimum = life.structure_settlement_min_population if community.entity_type is EntityType.SETTLEMENT else life.structure_people_min_population
    return population >= minimum


def building_means(rules: Rules, community: EntityRow) -> float:
    floor = rules.deep_world.structure_min_prosperity
    return min(1.0, prosperity_of(rules, community) / floor) if floor else 1.0


async def used_slots(ctx: TickContext, host_id: int) -> int:
    rows = await ctx.session.scalars(
        select(StructureProfileRow.structure_entity_id).where(
            StructureProfileRow.host_entity_id == host_id,
            StructureProfileRow.construction_state.not_in(list(GONE_STATES)),
            StructureProfileRow.kind.not_in(sorted(GROWING)),
        )
    )
    return len(list(rows))


async def free_slots(ctx: TickContext, site: EntityRow) -> int:
    town = await ctx.session.get(SettlementProfileRow, site.id)
    return slots_for(ctx.rules, town.size_tier if town is not None else None, stat_or(site, "population", 0)) - await used_slots(ctx, site.id)


async def plan_work(ctx: TickContext, site: EntityRow, knowledge: KnowledgeMap, atlas: RegionAtlas) -> EntityRow | None:
    if len(await active_at(ctx, site.id)) >= works_at_once(ctx.rules, stat_or(site, "population", 0)):
        return None
    full = await free_slots(ctx, site) <= 0
    facts = await facts_for(ctx, site, knowledge, atlas)
    tier = facts.town.size_tier if facts.town is not None else None
    viable = [kind for kind in wanted(ctx.rules, facts) if not ((full and kind not in GROWING) or (tier is not None and not tier_allows(tier, resolve(kind))))]
    growing = [kind for kind in viable if kind in GROWING]
    if not viable:
        return None
    rng = ctx.rng(f"plan_work.{site.id}.{ctx.epoch}")
    kind = growing[0] if growing else rng.weighted(viable, plan_weights(ctx.rules, facts, viable))
    work, _ = await begin(ctx, Commission(site=site, kind=kind, level=commission_level(ctx.rules, facts, kind)))
    if kind is StructureKind.TEMPLE:
        await judged(ctx, site.id, site.id, ActKind.BUILDING_TEMPLES, note=work.name)
    return work


async def site_of(ctx: TickContext, builder: EntityRow) -> EntityRow | None:
    if builder.entity_type is EntityType.SETTLEMENT:
        return builder
    home = await living_entity(ctx.session, builder.location_id)
    if home is not None and home.entity_type is EntityType.SETTLEMENT:
        return home
    towns = await towns_of_people(ctx.session, builder.id)
    if towns:
        return await living_entity(ctx.session, towns[0])
    return builder if builder.entity_type is EntityType.PEOPLE else None


async def stand_in_age(ctx: TickContext, site: EntityRow, knowledge: KnowledgeMap, atlas: RegionAtlas) -> int:
    raised: list[StructureKind] = []
    for _slot in range(max(0, await free_slots(ctx, site) - works_at_once(ctx.rules, stat_or(site, "population", 0)))):
        facts = await facts_for(ctx, site, knowledge, atlas)
        tier = facts.town.size_tier if facts.town is not None else None
        kinds = [
            kind
            for kind in founding_order(wanted(ctx.rules, facts))
            if (kind not in raised or kind in GROWING) and (tier is None or tier_allows(tier, resolve(kind)))
        ]
        if not kinds:
            break
        level = commission_level(ctx.rules, facts, kinds[0])
        _work, construction = await begin(ctx, Commission(site=site, kind=kinds[0], standing=True, level=level))
        await finish(ctx, construction)
        raised.append(kinds[0])
    return len(raised)


async def stand_power(ctx: TickContext, site: EntityRow, knowledge: KnowledgeMap, atlas: RegionAtlas) -> int:
    raised = 0
    for _slot in range(max(0, await free_slots(ctx, site))):
        facts = await facts_for(ctx, site, knowledge, atlas)
        if StructureKind.POWER_PLANT not in wanted(ctx.rules, facts):
            break
        level = commission_level(ctx.rules, facts, StructureKind.POWER_PLANT)
        _work, construction = await begin(ctx, Commission(site=site, kind=StructureKind.POWER_PLANT, standing=True, level=level))
        await finish(ctx, construction)
        raised += 1
    return raised


async def found_in_age(ctx: TickContext, knowledge: KnowledgeMap, atlas: RegionAtlas) -> int:
    floors = ERA_FLOORS[await world_start(ctx.session)]
    if not floors:
        return 0
    row = await marker(ctx.session, FOUNDED_FIXUP)
    founded = {int(item) for item in (row.result or {}).get("founded", [])} if row is not None else set()
    powered = {int(item) for item in (row.result or {}).get("powered", [])} if row is not None else set()
    raised = 0
    for builder in await canon(ctx.session, BUILDER_TYPES):
        site = await site_of(ctx, builder)
        if site is None or held(builder.id, site.id) or not set(floors) <= knowledge.branches(site.id):
            continue
        if site.id not in founded:
            founded.add(site.id)
            powered.add(site.id)
            raised += await stand_in_age(ctx, site, knowledge, atlas)
        elif site.id not in powered:
            powered.add(site.id)
            raised += await stand_power(ctx, site, knowledge, atlas)
    result = {"founded": sorted(founded), "powered": sorted(powered)}
    if row is None:
        ctx.session.add(AppliedFixupRow(key=FOUNDED_FIXUP, result=result))
    else:
        row.result = result
    return raised


async def advance_all(ctx: TickContext, knowledge: KnowledgeMap) -> int:
    rows = list(await ctx.session.scalars(select(ConstructionRow).where(ConstructionRow.status == ConstructionStatus.ACTIVE).order_by(ConstructionRow.id)))
    sites: dict[int | None, int] = {}
    for row in rows:
        sites[row.site_entity_id] = sites.get(row.site_entity_id, 0) + 1
    advanced = 0
    for row in rows:
        if any(held(node) for node in (row.site_entity_id, row.structure_entity_id) if node is not None):
            continue
        advanced += 1 if await advance(ctx, row, active=sites[row.site_entity_id], knowledge=knowledge) else 0
    return advanced


WORKS_READS = (
    "people.craft",
    "people.piety",
    "people.population",
    "people.prosperity",
    "settlement.defense",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "structure.durability",
    "structure.function",
    "structure.splendor",
    "table.applied_fixups",
    "table.blueprints",
    "table.bonds",
    "table.camps",
    "table.community_cohorts",
    "table.community_industry",
    "table.community_labour",
    "table.community_societies",
    "table.community_stocks",
    "table.company_profiles",
    "table.constructions",
    "table.cosmos",
    "table.creator",
    "table.creator_taboos",
    "table.cuisines",
    "table.culture_ethics",
    "table.culture_values",
    "table.currencies",
    "table.custom_kinds",
    "table.deed_claims",
    "table.deeds",
    "table.deep_passages",
    "table.designs",
    "table.dimensional_events",
    "table.dimensions",
    "table.dishes",
    "table.districts",
    "table.divine_wounds",
    "table.drink_kinds",
    "table.entities",
    "table.entity_flags",
    "table.equipment_models",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.geasa",
    "table.goods_flows",
    "table.holder_custom_techniques",
    "table.holder_levels",
    "table.holder_techniques",
    "table.incident_participants",
    "table.incidents",
    "table.item_profiles",
    "table.language_profiles",
    "table.lexemes",
    "table.memories",
    "table.minds",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.node_births",
    "table.node_materials",
    "table.nodes",
    "table.number_systems",
    "table.offices",
    "table.outbreaks",
    "table.people_culture",
    "table.polity_members",
    "table.polity_profiles",
    "table.professions_of_value",
    "table.region_environment",
    "table.region_geology",
    "table.reputations",
    "table.resource_profiles",
    "table.settlement_profiles",
    "table.skills",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.tradition_profiles",
    "table.traits",
    "table.unit_designs",
    "table.vessel_profiles",
    "table.workshops",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.world_materials",
    "table.worlds",
)
WORKS_WRITES = (
    "people.piety",
    "people.prosperity",
    "settlement.defense",
    "settlement.piety",
    "settlement.prosperity",
    "structure.durability",
    "structure.splendor",
    "table.applied_fixups",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_societies",
    "table.community_stocks",
    "table.constructions",
    "table.deed_claims",
    "table.deeds",
    "table.districts",
    "table.entities",
    "table.entity_flags",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.language_profiles",
    "table.memories",
    "table.name_registry",
    "table.node_births",
    "table.node_materials",
    "table.professions_of_value",
    "table.reputations",
    "table.settlement_profiles",
    "table.settlement_treasury",
    "table.structure_designs",
    "table.structure_profiles",
    "table.structure_staff",
    "table.workshops",
)


@reads(*WORKS_READS)
@writes(*WORKS_WRITES)
async def works_in_age(ctx: TickContext) -> None:
    knowledge = await KnowledgeMap.load(ctx.session)
    atlas = await RegionAtlas.load(ctx.session)
    ctx.count("founded", await found_in_age(ctx, knowledge, atlas))


@reads(*WORKS_READS)
@writes(*WORKS_WRITES)
async def engine_works(ctx: TickContext) -> None:
    rules = ctx.rules
    knowledge = await KnowledgeMap.load(ctx.session)
    ctx.count("advanced", await advance_all(ctx, knowledge))
    atlas = await RegionAtlas.load(ctx.session)
    ctx.count("founded", await found_in_age(ctx, knowledge, atlas))
    for builder in await canon(ctx.session, BUILDER_TYPES):
        if not can_build(rules, builder) or not await craft_ready(ctx, builder, knowledge):
            continue
        site = await site_of(ctx, builder)
        if site is None or held(builder.id, site.id):
            continue
        means = building_means(rules, builder)
        for year in world_years(ctx.environment, site.world_id or 0, "works"):
            if not ctx.rng(f"works.{builder.id}.{year.year}").chance(min(PERCENT, rules.deep_world.structure_chance * year.weight * means)):
                continue
            if await plan_work(ctx, site, knowledge, atlas) is not None:
                ctx.count("built")


async def owner_of(ctx: TickContext, work: EntityRow) -> EntityRow | None:
    location = await living_entity(ctx.session, work.location_id)
    if location is not None and location.entity_type in COMMUNITY_TYPES:
        return location
    bonds = sorted(await active_bonds(ctx.session, OWNER_BOND_KINDS, targets=[work.id]), key=lambda bond: bond.id)
    owner = await living_entity(ctx.session, bonds[0].source_node_id) if bonds else None
    return owner if owner is not None and owner.entity_type in COMMUNITY_TYPES else None


@reads(
    "people.craft",
    "people.prosperity",
    "settlement.prosperity",
    "structure.splendor",
    "table.bonds",
    "table.community_societies",
    "table.entities",
    "table.holder_levels",
    "table.nodes",
    "table.polity_profiles",
    "table.structure_profiles",
)
@writes("structure.splendor", "table.entities")
async def splendor_growth(ctx: TickContext) -> None:
    rules = ctx.rules
    life = rules.deep_life
    knowledge = await KnowledgeMap.load(ctx.session)
    for work in await canon(ctx.session, [EntityType.STRUCTURE]):
        profile = await ctx.session.get(StructureProfileRow, work.id)
        if profile is not None and profile.construction_state not in STANDING_STATES:
            continue
        splendor = stat(work, "splendor")
        if splendor is not None and splendor >= PERCENT:
            continue
        owner = await owner_of(ctx, work)
        if owner is None or prosperity_of(rules, owner) < life.adorn_min_prosperity:
            continue
        shares = await class_shares(ctx.session, rules, owner.id)
        gain = rules.deep_world.splendor_gain
        gain += life.adorn_artisan_bonus if shares[SocialClass.ARTISAN] >= life.adorn_min_artisan_pct else 0
        gain += round_half_up(life.adorn_architecture_bonus * knowledge.effect(rules, owner.id, KnowledgeBranch.ARCHITECTURE))
        set_stats(work, splendor=clamp_int((splendor if splendor is not None else life.adorn_default_splendor) + gain, 0, PERCENT))


async def commission_work(ctx: TickContext, community_id: int, kind: EngineKind | None = None) -> EntityRow:
    builder = await living_entity(ctx.session, community_id)
    if builder is None or builder.entity_type not in BUILDER_TYPES:
        raise ValidationFailedError("Only a living people or settlement can raise a work.")
    knowledge = await KnowledgeMap.load(ctx.session)
    if kind is not None:
        if kind not in ENGINE_KIND_STRUCTURES:
            raise ValidationFailedError(f"{spoken(kind)} is not a kind of work.")
        work, _ = await begin(ctx, Commission(site=builder, kind=ENGINE_KIND_STRUCTURES[kind], player=True))
        return work
    planned = await plan_work(ctx, builder, knowledge, await RegionAtlas.load(ctx.session))
    if planned is None:
        raise ValidationFailedError(f"{builder.name} has nothing it needs to build, or no room to build it.")
    return planned


AGE_PHASES = (Phase("works_in_age", works_in_age),)
BUILD_PHASES = (Phase("engine_works", engine_works),)
SPLENDOR_PHASES = (Phase("splendor_growth", splendor_growth),)
PHASES = AGE_PHASES + BUILD_PHASES + SPLENDOR_PHASES
