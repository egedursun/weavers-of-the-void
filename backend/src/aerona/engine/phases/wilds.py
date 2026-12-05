from aerona.db.write_guard import held
from aerona.engine.context import TickContext
from aerona.engine.ecology.anatomy import ensure_anatomy
from aerona.engine.ecology.beast_acts import rob_hoards
from aerona.engine.ecology.beast_ways import backfill_grudges
from aerona.engine.ecology.beasts import champions, deify, fallen, lair_cycle, living_beasts
from aerona.engine.ecology.biochemistry import seed_world_life
from aerona.engine.ecology.domestication import husbandry
from aerona.engine.ecology.flora import CropBook, blight, breed_cultivars, flora_backfill, gather_wild, link_pests, plant_backfill, sow
from aerona.engine.ecology.monsters import emerge_from_deep, roam_void
from aerona.engine.ecology.necromancy import necromancy
from aerona.engine.ecology.pets import adopt_pets, tend_pets
from aerona.engine.ecology.profiles import typed_nature_backfill
from aerona.engine.ecology.totems import adopt_totems, totem_gods
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.records import retire_in


@reads(
    "species.danger",
    "species.intelligence",
    "species.might",
    "table.applied_fixups",
    "table.bodies",
    "table.bonds",
    "table.community_methods",
    "table.community_stocks",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.goods_flows",
    "table.herds",
    "table.lexemes",
    "table.lineage_marks",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.skills",
    "table.sons",
    "table.species_custom_uses",
    "table.species_products",
    "table.species_profiles",
    "table.species_ranges",
    "table.species_traits",
    "table.species_use_kinds",
    "table.species_uses",
    "table.state_changes",
    "table.tradition_profiles",
    "table.world_biochemistries",
    "table.world_maps",
)
@writes(
    "table.applied_fixups",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_stocks",
    "table.entities",
    "table.entity_traits",
    "table.goods_flows",
    "table.herds",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.name_registry",
    "table.node_births",
    "table.settlement_profiles",
    "table.species_custom_uses",
    "table.species_products",
    "table.species_profiles",
    "table.species_use_kinds",
    "table.species_uses",
    "table.tradition_profiles",
)
async def husbandry_cycles(ctx: TickContext) -> None:
    ctx.count("typed_nature", await typed_nature_backfill(ctx))
    for key, value in (await husbandry(ctx)).items():
        ctx.count(key, value)
    ctx.count("totems", await adopt_totems(ctx))
    ctx.count("animal_gods", await totem_gods(ctx))


@reads(
    "beast.agility",
    "beast.cunning",
    "beast.danger",
    "beast.hp",
    "beast.renown",
    "beast.strength",
    "beast.terror",
    "region.danger",
    "settlement.defense",
    "settlement.population",
    "settlement.prosperity",
    "species.abundance",
    "species.agility",
    "species.danger",
    "species.hp",
    "species.intelligence",
    "species.strength",
    "table.accounts",
    "table.afflictions",
    "table.applied_fixups",
    "table.augments",
    "table.beast_grudges",
    "table.beast_profiles",
    "table.bodies",
    "table.bonds",
    "table.captives",
    "table.community_societies",
    "table.community_stocks",
    "table.conditions",
    "table.creature_anatomy",
    "table.creature_attacks",
    "table.currencies",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.gatherings",
    "table.gifts",
    "table.goods_flows",
    "table.herds",
    "table.hero_quests",
    "table.holder_levels",
    "table.house_members",
    "table.household_members",
    "table.incident_participants",
    "table.incidents",
    "table.incorporeal_rights",
    "table.incubating_ideas",
    "table.indentures",
    "table.injuries",
    "table.item_profiles",
    "table.lineage_marks",
    "table.mandates",
    "table.memories",
    "table.messages",
    "table.mobs",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.oaths",
    "table.offices",
    "table.org_governance",
    "table.org_seats",
    "table.patronage_ties",
    "table.powers",
    "table.prophecy_conditions",
    "table.prostheses",
    "table.region_environment",
    "table.resource_profiles",
    "table.secrets",
    "table.species_products",
    "table.species_profiles",
    "table.species_ranges",
    "table.spirit_offices",
    "table.state_changes",
    "table.teachings",
    "table.traits",
    "table.transform_prospects",
    "table.transport_fleets",
    "table.treaty_clauses",
    "table.treaty_parties",
    "table.treaty_profiles",
    "table.true_names",
    "table.war_sides",
    "table.world_maps",
)
@writes(
    "beast.hp",
    "beast.renown",
    "beast.terror",
    "region.danger",
    "settlement.defense",
    "settlement.population",
    "settlement.prosperity",
    "table.afflictions",
    "table.applied_fixups",
    "table.beast_profiles",
    "table.bodies",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_stocks",
    "table.conditions",
    "table.creature_anatomy",
    "table.creature_attacks",
    "table.currencies",
    "table.entities",
    "table.goods_flows",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.item_history",
    "table.item_profiles",
    "table.memories",
    "table.name_registry",
    "table.node_births",
    "table.species_ranges",
    "table.transformations",
    "table.treaty_breaches",
    "table.treaty_clauses",
    "table.treaty_parties",
    "table.treaty_profiles",
)
async def beast_cycles(ctx: TickContext) -> None:
    ctx.count("beasts_risen", await champions(ctx))
    ctx.count("anatomies", await ensure_anatomy(ctx))
    atlas = await RegionAtlas.load(ctx.session)
    ctx.count("monsters_emerged", await emerge_from_deep(ctx, atlas))
    ctx.count("hoards_robbed", await rob_hoards(ctx, atlas))
    ctx.count("grudges_backfilled", await backfill_grudges(ctx))
    for beast, row in await living_beasts(ctx):
        if held(beast.id):
            continue
        if await deify(ctx, atlas, beast, row):
            ctx.count("beasts_worshipped")
        if await lair_cycle(ctx, atlas, beast, row):
            await retire_in(ctx, beast, "died of great age in its lair")
            ctx.count("beasts_aged_out")
    ctx.count("beasts_fallen", len(await fallen(ctx)))
    ctx.count("void_roamed", await roam_void(ctx, atlas))


@reads(
    "people.population",
    "settlement.population",
    "table.applied_fixups",
    "table.crop_pests",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.holder_levels",
    "table.node_births",
    "table.nodes",
    "table.outbreaks",
    "table.plant_profiles",
    "table.region_crops",
    "table.region_environment",
    "table.skills",
    "table.species_hosts",
    "table.species_products",
    "table.species_profiles",
    "table.species_ranges",
    "table.world_biochemistries",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "table.applied_fixups",
    "table.chronicle",
    "table.chronicle_entities",
    "table.crop_pests",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.plant_profiles",
    "table.region_crops",
    "table.world_biochemistries",
)
async def flora_cycles(ctx: TickContext) -> None:
    ctx.count("world_life", await seed_world_life(ctx.session))
    for key, value in (await flora_backfill(ctx)).items():
        ctx.count(f"backfill_{key}", value)
    ctx.count("plant_profiles", await plant_backfill(ctx))
    atlas = await RegionAtlas.load(ctx.session)
    book = await CropBook.load(ctx.session, ctx.rules)
    for key, value in (await gather_wild(ctx, book, atlas)).items():
        ctx.count(key, value)
    for key, value in (await sow(ctx, book, atlas)).items():
        ctx.count(key, value)
    ctx.count("cultivars", await breed_cultivars(ctx, book, atlas))
    ctx.count("pests_linked", await link_pests(ctx, book))
    ctx.count("crops_blighted", await blight(ctx, book))


HUSBANDRY_PHASES = (Phase("husbandry", husbandry_cycles), Phase("flora_cycles", flora_cycles))


@reads(
    "beast.agility",
    "beast.cunning",
    "beast.danger",
    "beast.hp",
    "beast.strength",
    "species.agility",
    "species.hp",
    "species.intelligence",
    "species.strength",
    "table.afflictions",
    "table.augments",
    "table.beast_profiles",
    "table.bonds",
    "table.conditions",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.entity_traits",
    "table.herds",
    "table.holder_levels",
    "table.injuries",
    "table.item_profiles",
    "table.lineage_marks",
    "table.mind_facets",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.prostheses",
    "table.species_uses",
    "table.state_changes",
    "table.thoughts",
    "table.traits",
)
@writes(
    "beast.strength",
    "table.afflictions",
    "table.beast_profiles",
    "table.bodies",
    "table.bonds",
    "table.chronicle",
    "table.chronicle_entities",
    "table.conditions",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.memories",
    "table.name_registry",
    "table.node_births",
    "table.thoughts",
)
async def pet_cycles(ctx: TickContext) -> None:
    ctx.count("pets_taken", await adopt_pets(ctx))
    tally = await tend_pets(ctx)
    for key in ("mourned", "orphaned", "comforted", "hunted"):
        ctx.count(f"pets_{key}", getattr(tally, key))


@reads("table.bonds", "table.deep_passages")
async def necromancy_cycles(ctx: TickContext) -> None:
    tally = await necromancy(ctx)
    for key in ("towers", "hosts", "sieges"):
        ctx.count(f"necromancy_{key}", getattr(tally, key))


BEAST_PHASES = (Phase("beast_cycles", beast_cycles), Phase("pet_cycles", pet_cycles), Phase("necromancy_cycles", necromancy_cycles))
PHASES = HUSBANDRY_PHASES + BEAST_PHASES
