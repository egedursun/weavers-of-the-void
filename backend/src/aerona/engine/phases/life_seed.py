from sqlalchemy import func, select

from aerona.constants.units import PERCENT
from aerona.core.errors import NotFoundError
from aerona.db.tables.celestial import WorldRow
from aerona.db.tables.entities import EntityRow
from aerona.db.write_guard import held
from aerona.domain.enums.ecology import Diet, SizeClass, SpeciesClass
from aerona.domain.enums.entity import EntityFlag, EntityStatus, EntityType
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.physics import LifeComplexity
from aerona.domain.enums.world import Discovery
from aerona.domain.models.entity_stats import PeopleStats, SpeciesStats
from aerona.engine.context import TickContext
from aerona.engine.cosmos.lifeforms import life_of, may_arise, raise_life, rank
from aerona.engine.ecology.profiles import SpeciesSpec, profile_of
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.primitives.first_bonds import bind_language_and_faith
from aerona.engine.primitives.numbers import clamp_int
from aerona.engine.primitives.queries import canon
from aerona.engine.primitives.records import RecordSpec, open_record
from aerona.engine.primitives.stats import stat, stat_or
from aerona.engine.recording.record import record

NATIVE_PEOPLE_SUBTYPE = "native people"
NATIVE_SPECIES_SUBTYPE = "native creature"


def fertility_of(ctx: TickContext, region: EntityRow) -> int:
    value = stat(region, "fertility")
    return value if value is not None else ctx.rules.society.default_stat


async def fertile_regions(ctx: TickContext, world: WorldRow) -> list[EntityRow]:
    minimum = ctx.rules.deep_life.life_min_fertility
    regions = [region for region in await canon(ctx.session, [EntityType.REGION], world.id) if not region.is_water and fertility_of(ctx, region) >= minimum]
    return sorted(regions, key=lambda region: (-fertility_of(ctx, region), region.id))


async def harshest_hold(ctx: TickContext, world: WorldRow) -> list[EntityRow]:
    if not await may_arise(ctx.session, ctx.rules, world, people=False):
        return []
    regions = list(await canon(ctx.session, [EntityType.REGION], world.id))
    return sorted(regions, key=lambda region: (-fertility_of(ctx, region), region.id))[: ctx.rules.deep_life.life_region_pick]


async def empty_for(ctx: TickContext, world: WorldRow) -> int:
    last_people: int | None = await ctx.session.scalar(
        select(func.max(EntityRow.end_epoch)).where(EntityRow.world_id == world.id, EntityRow.entity_type == EntityType.PEOPLE)
    )
    since = last_people if last_people is not None else world.created_epoch
    return max(0, ctx.epoch - since)


async def native_people(ctx: TickContext, world: WorldRow, region: EntityRow) -> EntityRow:
    life = ctx.rules.deep_life
    rng = ctx.rng(f"native_people.{world.id}")

    def rolled() -> int:
        return clamp_int(life.native_people_stat + rng.die(life.native_people_stat_die), 0, PERCENT)

    people = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.PEOPLE,
            name=f"Natives of {region.name}",
            body=(f"In {world.name}, on the lands of {region.name}, a people no one created appeared of its own accord."),
            stats=PeopleStats(
                population=life.native_people_population + rng.die(life.native_people_population_die),
                martiality=rolled(),
                magic=rolled(),
                craft=rolled(),
                piety=clamp_int(life.native_people_piety + rng.die(life.native_people_piety_die), 0, PERCENT),
            ),
            power=life.native_people_power,
            location_id=region.id,
            world_id=world.id,
            subtype=NATIVE_PEOPLE_SUBTYPE,
            flags=(EntityFlag.NATIVE,),
        ),
    )
    await record(
        ctx,
        "life.native_people",
        roles={IncidentRole.PRODUCT: people.id, IncidentRole.PLACE: region.id},
        facts={"world": world.id, "power": people.power_level},
        place=region.id,
    )
    await bind_language_and_faith(ctx, people)
    ctx.count("native_peoples")
    return people


async def native_species(ctx: TickContext, world: WorldRow, region: EntityRow, *, plant: bool = False) -> EntityRow:
    life = ctx.rules.deep_life
    rng = ctx.rng(f"native_species.{world.id}.{region.id}")
    great = not plant and rng.chance(life.native_great_pct)
    strength = (
        life.native_great_strength + rng.die(life.native_great_strength_die)
        if great
        else life.native_species_strength + rng.die(life.native_species_strength_die)
    )
    danger = life.native_great_danger + rng.die(life.native_great_danger_die) if great else life.native_species_danger + rng.die(life.native_species_danger_die)
    species = await open_record(
        ctx.session,
        ctx.epoch,
        RecordSpec(
            entity_type=EntityType.SPECIES,
            name=f"{'Plants' if plant else 'Creatures'} of {region.name}",
            body=f"A native {'plant' if plant else 'species'} of the lands of {region.name} in {world.name}.",
            stats=SpeciesStats(
                hp=life.native_species_hp + rng.die(life.native_species_hp_die),
                strength=clamp_int(strength, 0, PERCENT),
                agility=clamp_int(life.native_species_agility + rng.die(life.native_species_agility_die), 0, PERCENT),
                intelligence=clamp_int(life.native_species_intelligence + rng.die(life.native_species_intelligence_die), 0, PERCENT),
                danger=0 if plant else clamp_int(danger, 0, PERCENT),
            ),
            power=life.native_great_power if great else life.native_species_power,
            location_id=region.id,
            world_id=world.id,
            subtype=NATIVE_SPECIES_SUBTYPE,
            flags=(EntityFlag.NATIVE,),
        ),
    )
    if plant:
        await profile_of(ctx, species, SpeciesSpec(species_class=SpeciesClass.PLANT, diet=Diet.PHOTOSYNTHETIC))
    elif great:
        await profile_of(ctx, species, SpeciesSpec(size_class=SizeClass.HUGE if strength >= life.native_huge_strength else SizeClass.LARGE))
    await record(
        ctx,
        "life.native_species",
        roles={IncidentRole.PRODUCT: species.id, IncidentRole.PLACE: region.id},
        facts={"world": world.id, "danger": stat_or(species, "danger", 0)},
        place=region.id,
    )
    ctx.count("native_species")
    return species


@reads(
    "region.fertility",
    "species.danger",
    "species.intelligence",
    "species.might",
    "species.strength",
    "table.bonds",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.lexemes",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.sons",
    "table.species_uses",
    "table.state_changes",
    "table.world_biochemistries",
    "table.world_life",
    "table.worlds",
)
@writes(
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.entity_flags",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.language_profiles",
    "table.lexemes",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.plant_profiles",
    "table.species_products",
    "table.species_profiles",
    "table.species_uses",
)
async def life_seed(ctx: TickContext) -> None:
    rules = ctx.rules
    rng = ctx.rng()
    for world in await ctx.session.scalars(select(WorldRow).where(WorldRow.discovery != Discovery.FORGOTTEN).order_by(WorldRow.id)):
        regions = await fertile_regions(ctx, world) or await harshest_hold(ctx, world)
        if not regions:
            continue
        top = regions[: rules.deep_life.life_region_pick]
        has_people = bool(await canon(ctx.session, [EntityType.PEOPLE], world.id))
        guarantee = rules.empty_world.native_guarantee_epochs
        life = await life_of(ctx.session, ctx.rules, world)
        promised = guarantee > 0 and rank(life.complexity) >= rank(LifeComplexity.COMPLEX) and await empty_for(ctx, world) >= guarantee
        if not has_people and ((rng.chance(rules.deep_world.native_people_chance) and await may_arise(ctx.session, rules, world, people=True)) or promised):
            await native_people(ctx, world, rng.pick(top))
            await raise_life(ctx.session, ctx.rules, world, LifeComplexity.SAPIENT)
        native = await native_counts(ctx, world)
        for region in regions:
            if native.get(region.id, 0) >= rules.deep_world.native_species_per_region or held(region.id):
                continue
            if not rng.chance(rules.deep_world.native_species_chance) or not await may_arise(ctx.session, rules, world, people=False):
                continue
            await native_species(ctx, world, region, plant=rng.chance(rules.deep_world.native_plant_share_pct))
            await raise_life(ctx.session, ctx.rules, world, LifeComplexity.COMPLEX)


async def native_counts(ctx: TickContext, world: WorldRow) -> dict[int, int]:
    statement = (
        select(EntityRow.location_id, func.count())
        .where(EntityRow.entity_type == EntityType.SPECIES, EntityRow.status == EntityStatus.CANON, EntityRow.world_id == world.id)
        .group_by(EntityRow.location_id)
    )
    return {int(place): int(count) for place, count in (await ctx.session.execute(statement)).all() if place is not None}


async def seed_life(ctx: TickContext, world_id: int, people: bool) -> EntityRow:
    world = await ctx.session.get(WorldRow, world_id)
    if world is None:
        raise NotFoundError("No such world.")
    regions = await fertile_regions(ctx, world) or [region for region in await canon(ctx.session, [EntityType.REGION], world.id) if not region.is_water]
    if not regions:
        raise NotFoundError(f"{world.name} has no land where life could take hold.")
    region = ctx.rng(f"seed_life.{world.id}").pick(regions[: ctx.rules.deep_life.life_region_pick])
    await raise_life(ctx.session, ctx.rules, world, LifeComplexity.SAPIENT if people else LifeComplexity.COMPLEX)
    return await native_people(ctx, world, region) if people else await native_species(ctx, world, region)


PHASES = (Phase("life_seed", life_seed),)
