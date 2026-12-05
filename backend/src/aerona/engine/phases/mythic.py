from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.mythic.geasa import GeasTally, tend_geasa
from aerona.engine.mythic.heroquests import QuestTally, quest_world
from aerona.engine.mythic.mantling import MantleTally, mantle_world
from aerona.engine.mythic.offices import OfficeTally, tend_offices
from aerona.engine.mythic.servitors import ServitorTally, tend_servitors
from aerona.engine.phase import Phase
from aerona.engine.phases.dominion import count


@reads(
    "settlement.piety",
    "table.afflictions",
    "table.bonds",
    "table.collection_members",
    "table.collection_places",
    "table.creator",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.heroquests",
    "table.legend_profiles",
    "table.mortal_profiles",
    "table.node_births",
    "table.nodes",
    "table.realm_kinds",
    "table.reputations",
    "table.sons",
    "table.stars",
    "table.worlds",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.collection_members",
    "table.heroquest_members",
    "table.heroquests",
    "table.incident_collections",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
)
async def heroquests(ctx: TickContext) -> None:
    tally = QuestTally()
    await quest_world(ctx, tally)
    count(ctx, "heroquest", tally)


@reads("table.bonds", "table.entities", "table.foreign_gods", "table.mantlings", "table.mortal_profiles", "table.nodes", "table.reputations", "table.sons")
@writes("table.mantlings")
async def mantling(ctx: TickContext) -> None:
    tally = MantleTally()
    await mantle_world(ctx, tally)
    count(ctx, "mantling", tally)


@reads(
    "table.divine_standing",
    "table.entities",
    "table.entity_flags",
    "table.incidents",
    "table.node_births",
    "table.nodes",
    "table.servitors",
    "table.spirit_profiles",
    "table.state_changes",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.node_births",
    "table.servitors",
)
async def servitors(ctx: TickContext) -> None:
    tally = ServitorTally()
    await tend_servitors(ctx, tally)
    count(ctx, "servitor", tally)


@reads("table.deep_passages", "table.geasa")
@writes("table.divine_standing", "table.dominions", "table.geasa")
async def geasa(ctx: TickContext) -> None:
    tally = GeasTally()
    await tend_geasa(ctx, tally)
    count(ctx, "geas", tally)


@reads(
    "beast.strength",
    "settlement.piety",
    "spirit.unrest",
    "table.cosmic_offices",
    "table.entities",
    "table.nodes",
    "table.routes",
    "table.settlement_profiles",
    "table.spirit_profiles",
)
@writes("beast.strength", "settlement.piety", "spirit.unrest", "table.cosmic_offices", "table.entities", "table.routes", "table.settlement_profiles")
async def cosmic_offices(ctx: TickContext) -> None:
    tally = OfficeTally()
    await tend_offices(ctx, tally)
    count(ctx, "office", tally)


PHASES = (
    Phase("heroquests", heroquests),
    Phase("mantling", mantling),
    Phase("servitors", servitors),
    Phase("geasa", geasa),
    Phase("cosmic_offices", cosmic_offices),
)
