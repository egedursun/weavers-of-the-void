from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.polity.seats import SeatTally, tend_seats
from aerona.engine.polity.titles import TitleTally, tend_titles


@reads(
    "cult.followers",
    "table.bonds",
    "table.claims",
    "table.creator",
    "table.de_jure_links",
    "table.deep_passages",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.incident_participants",
    "table.incidents",
    "table.item_profiles",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.polity_map_knowledge",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.ruler_currencies",
    "table.sons",
    "table.stars",
    "table.state_changes",
    "table.title_holders",
    "table.title_profiles",
    "table.transform_prospects",
    "table.vassalages",
    "table.world_maps",
    "table.worlds",
)
@writes(
    "table.chronicle",
    "table.chronicle_entities",
    "table.claims",
    "table.de_jure_links",
    "table.entities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.name_registry",
    "table.node_births",
    "table.offices",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.ruler_currencies",
    "table.title_holders",
    "table.title_profiles",
    "table.transformations",
    "table.vassalages",
    "title.territory",
)
async def titles(ctx: TickContext) -> None:
    tally = TitleTally()
    await tend_titles(ctx, tally)
    for key, value in vars(tally).items():
        ctx.count(f"titles_{key}", value)
    seats = SeatTally()
    await tend_seats(ctx, seats)
    for key, value in vars(seats).items():
        ctx.count(f"seats_{key}", value)


PHASES = (Phase("titles", titles),)
