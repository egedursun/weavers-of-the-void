from sqlalchemy import select

from aerona.db.tables.entities import EntityRow
from aerona.domain.enums.entity import EntityStatus, EntityType
from aerona.engine.communication.ciphers import CipherTally, tend_ciphers
from aerona.engine.communication.dispatches import DispatchTally, courtesies, orders_and_warnings, tend_dispatches
from aerona.engine.communication.opinion import OpinionTally, tend_opinion
from aerona.engine.communication.signals import SignalTally, build_links, fall_links, tend_stations
from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.phase import Phase
from aerona.engine.primitives.distance import RegionAtlas

OPINION_HOLDERS = (EntityType.SETTLEMENT, EntityType.PEOPLE)
CIPHER_OWNERS = (EntityType.POLITY, EntityType.SETTLEMENT, EntityType.FACTION, EntityType.CULT)


async def living(ctx: TickContext, kinds: tuple[EntityType, ...]) -> list[EntityRow]:
    rows = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.entity_type.in_(list(kinds)), EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    return list(rows)


@reads(
    "settlement.prosperity",
    "table.armies",
    "table.army_profiles",
    "table.beliefs",
    "table.bonds",
    "table.ciphers",
    "table.community_relations",
    "table.community_stocks",
    "table.cosmos",
    "table.creator_taboos",
    "table.custom_kinds",
    "table.deep_passages",
    "table.entities",
    "table.entity_flags",
    "table.faction_profiles",
    "table.favours",
    "table.geasa",
    "table.held_identities",
    "table.herds",
    "table.holder_custom_techniques",
    "table.holder_techniques",
    "table.memories",
    "table.messages",
    "table.network_profiles",
    "table.node_births",
    "table.nodes",
    "table.occupations",
    "table.offices",
    "table.polity_members",
    "table.polity_profiles",
    "table.preferences",
    "table.professions_of_value",
    "table.relationships",
    "table.reputations",
    "table.ruler_currencies",
    "table.signal_links",
    "table.skills",
    "table.source_trust",
    "table.speaker_cohorts",
    "table.spy_networks",
    "table.state_enterprises",
    "table.tradition_profiles",
    "table.traits",
    "table.world_maps",
    "table.world_seasons",
)
@writes(
    "table.beliefs",
    "table.chronicle",
    "table.chronicle_entities",
    "table.ciphers",
    "table.community_relations",
    "table.favours",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.memories",
    "table.messages",
    "table.secrets",
    "table.signal_links",
    "table.treaty_breaches",
)
async def correspondence(ctx: TickContext) -> None:
    atlas = await RegionAtlas.load(ctx.session)
    dispatches = DispatchTally()
    await courtesies(ctx, atlas, dispatches)
    await orders_and_warnings(ctx, atlas, dispatches)
    await tend_dispatches(ctx, dispatches)
    ciphers = CipherTally()
    await tend_ciphers(ctx, await living(ctx, CIPHER_OWNERS), ciphers)
    signals = SignalTally()
    await build_links(ctx, atlas, signals)
    await fall_links(ctx, signals)
    await tend_stations(ctx, signals)
    for key, value in (*vars(dispatches).items(),):
        ctx.count(f"dispatches_{key}", value)
    for key, value in vars(ciphers).items():
        ctx.count(f"ciphers_{key}", value)
    for key, value in vars(signals).items():
        ctx.count(f"signals_{key}", value)


@reads(
    "cult.zeal",
    "people.piety",
    "people.prosperity",
    "settlement.piety",
    "settlement.prosperity",
    "table.artwork_profiles",
    "table.bonds",
    "table.community_relations",
    "table.cult_holdings",
    "table.culture_ethics",
    "table.culture_values",
    "table.deed_claims",
    "table.deeds",
    "table.entities",
    "table.faction_profiles",
    "table.geasa",
    "table.held_identities",
    "table.holder_techniques",
    "table.ideology_adherents",
    "table.incident_participants",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.minds",
    "table.mortal_profiles",
    "table.nodes",
    "table.offices",
    "table.personality_values",
    "table.polity_members",
    "table.polity_profiles",
    "table.professions_of_value",
    "table.public_opinion",
    "table.relationships",
    "table.reputations",
    "table.ruler_currencies",
    "table.rumours",
    "table.satires",
    "table.settlement_profiles",
    "table.skills",
    "table.speaker_cohorts",
    "table.tradition_profiles",
    "table.traits",
    "table.war_sides",
    "table.wars",
)
@writes(
    "table.community_relations",
    "table.deed_claims",
    "table.deeds",
    "table.faction_profiles",
    "table.memories",
    "table.professions_of_value",
    "table.public_opinion",
    "table.reputations",
)
async def public_opinion(ctx: TickContext) -> None:
    tally = OpinionTally()
    await tend_opinion(ctx, await living(ctx, OPINION_HOLDERS), tally)
    ctx.count("opinions_formed", tally.formed)
    ctx.count("censorship_found", tally.censorship_found)


PHASES = (Phase("correspondence", correspondence), Phase("public_opinion", public_opinion))
