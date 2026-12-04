from dataclasses import asdict

from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.referendums.tend import tend_referendums


@reads(
    "cult.followers",
    "people.population",
    "settlement.population",
    "table.bonds",
    "table.canon_facts",
    "table.chronicle",
    "table.creator",
    "table.culture_values",
    "table.deep_passages",
    "table.dimensions",
    "table.entities",
    "table.entity_flags",
    "table.epoch_world_narratives",
    "table.epochs",
    "table.faction_profiles",
    "table.folk_beliefs",
    "table.foreign_gods",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.historian_views",
    "table.holder_levels",
    "table.incident_collections",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.lexemes",
    "table.membership_categories",
    "table.memberships",
    "table.movement_profiles",
    "table.name_registry",
    "table.node_births",
    "table.nodes",
    "table.offices",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.public_opinion",
    "table.referendums",
    "table.sons",
    "table.stars",
    "table.threads",
    "table.vassalages",
    "table.worlds",
)
@writes(
    "polity.legitimacy",
    "polity.stability",
    "polity.subjects",
    "polity.territory",
    "table.chronicle",
    "table.chronicle_entities",
    "table.entities",
    "table.incident_collections",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.movement_profiles",
    "table.name_registry",
    "table.office_history",
    "table.offices",
    "table.order_transitions",
    "table.polity_members",
    "table.polity_profiles",
    "table.polity_territories",
    "table.referendums",
    "table.treaty_profiles",
)
async def referendums(ctx: TickContext) -> None:
    for key, value in asdict(await tend_referendums(ctx)).items():
        ctx.count(f"referendums_{key}", value)


PHASES = (Phase("referendums", referendums),)
