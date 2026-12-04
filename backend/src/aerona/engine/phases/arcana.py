from aerona.engine.arcana.endings import EndingTally, end_rites
from aerona.engine.arcana.grammar import ensure_all
from aerona.engine.arcana.items import ChargeTally, recharge_all
from aerona.engine.arcana.labs import StudyTally, study, write_down_rites
from aerona.engine.arcana.longevity import LongevityTally, tend_longevity
from aerona.engine.arcana.vis import VisTally, flow_vis
from aerona.engine.arcana.warping import WarpTally, warp_world
from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.phases.dominion import count


@reads("table.bonds", "table.castings", "table.lab_texts", "table.rite_grammar", "table.rite_profiles", "table.skills")
@writes("table.rite_grammar", "table.skills")
async def spell_grammar(ctx: TickContext) -> None:
    ctx.count("grammar_shaped", await ensure_all(ctx))
    endings = EndingTally()
    await end_rites(ctx, endings)
    count(ctx, "rite", endings)
    tally = StudyTally()
    await write_down_rites(ctx, tally)
    await study(ctx, tally)
    count(ctx, "lab", tally)


@reads("table.entities", "table.entity_traits", "table.item_enchantments", "table.magic_sites", "table.nodes", "table.vis_stocks")
@writes("table.vis_stocks")
async def vis(ctx: TickContext) -> None:
    tally = VisTally()
    await flow_vis(ctx, tally)
    count(ctx, "vis", tally)
    charges = ChargeTally()
    await recharge_all(ctx, charges)
    count(ctx, "charges", charges)


@reads("table.ley_lines", "table.warping")
@writes("table.warping")
async def warping(ctx: TickContext) -> None:
    tally = WarpTally()
    await warp_world(ctx, tally)
    count(ctx, "warp", tally)


@reads(
    "item.protection",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.endurance",
    "mortal.hp",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.strength",
    "mortal.willpower",
    "table.afflictions",
    "table.augment_effects",
    "table.augments",
    "table.bonds",
    "table.conditions",
    "table.cult_tenets",
    "table.entities",
    "table.entity_tags",
    "table.holder_levels",
    "table.injuries",
    "table.item_profiles",
    "table.longevity",
    "table.nodes",
    "table.people_biology",
    "table.prostheses",
    "table.traits",
)
@writes(
    "mortal.lifespan",
    "table.afflictions",
    "table.bodies",
    "table.body_customs",
    "table.conditions",
    "table.entities",
    "table.longevity",
    "table.mortal_profiles",
)
async def longevity(ctx: TickContext) -> None:
    tally = LongevityTally()
    await tend_longevity(ctx, tally)
    count(ctx, "longevity", tally)


PHASES = (
    Phase("spell_grammar", spell_grammar),
    Phase("vis", vis),
    Phase("warping", warping),
    Phase("longevity", longevity),
)
