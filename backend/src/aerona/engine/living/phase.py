from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.living.backfill import bred_lines, keep_kinds_alive, legacy_backfill
from aerona.engine.living.disease import loose_designed
from aerona.engine.living.kin import keep_banks, keep_symbionts
from aerona.engine.living.line_works import trait_works
from aerona.engine.living.lines import keep_lines
from aerona.engine.living.production import blight_monocultures, heal_living_links, keep_living_works, seed_dues
from aerona.engine.living.profiles import keep_profiles
from aerona.engine.living.society import keep_standing
from aerona.engine.living.world import clone_peoples, designed_sapience, shape_lands


@reads(
    "table.bonds",
    "table.breeding_plans",
    "table.community_methods",
    "table.community_stocks",
    "table.cult_doctrines",
    "table.culture_values",
    "table.deep_passages",
    "table.disease_profiles",
    "table.dishes",
    "table.entities",
    "table.entity_flags",
    "table.gene_banks",
    "table.holder_techniques",
    "table.house_members",
    "table.living_line_traits",
    "table.living_lines",
    "table.living_profiles",
    "table.network_outages",
    "table.nodes",
    "table.perennials",
    "table.species_profiles",
    "table.structure_profiles",
    "table.symbionts",
    "table.vessel_profiles",
)
@writes(
    "table.applied_fixups",
    "table.community_stocks",
    "table.cult_doctrines",
    "table.goods_flows",
    "table.living_line_sources",
    "table.living_line_traits",
    "table.living_lines",
    "table.living_profiles",
    "table.structure_profiles",
)
async def keep_living(ctx: TickContext) -> None:
    ctx.count("living_backfilled", await legacy_backfill(ctx))
    ctx.count("living_things_kept", await keep_profiles(ctx))
    ctx.count("kinds_brought_to_life", await keep_kinds_alive(ctx))
    ctx.count("living_lines_kept", await keep_lines(ctx))
    ctx.count("bred_lines_kept", await bred_lines(ctx))
    ctx.count("bank_samples_lost", await keep_banks(ctx))
    ctx.count("symbionts_spread", await keep_symbionts(ctx))
    ctx.count("living_works_lapsed", await keep_living_works(ctx))
    ctx.count("monocultures_blighted", await blight_monocultures(ctx))
    ctx.count("seed_dues_paid", await seed_dues(ctx))
    ctx.count("living_links_healed", await heal_living_links(ctx))
    ctx.count("designed_diseases_loosed", await loose_designed(ctx))
    ctx.count("species_risen", await designed_sapience(ctx))
    ctx.count("clone_peoples", await clone_peoples(ctx))
    ctx.count("living_risings", await keep_standing(ctx))
    ctx.count("lands_shaped_by_life", await shape_lands(ctx))
    ctx.count("line_traits_at_work", await trait_works(ctx))
    await ctx.session.flush()
