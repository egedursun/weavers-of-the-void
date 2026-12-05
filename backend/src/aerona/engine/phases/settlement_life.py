from aerona.db.tables.environment import RegionEnvironmentRow
from aerona.db.tables.society import CommunitySocietyRow
from aerona.db.write_guard import unheld
from aerona.domain.enums.entity import EntityType
from aerona.domain.enums.mind import ValueAxis
from aerona.domain.enums.modifier import IncidentRole
from aerona.engine.body.customs import culture_of, people_of
from aerona.engine.context import TickContext
from aerona.engine.death_work.handling import remains_of, uses_grounds
from aerona.engine.environment.book import EnvironmentBook
from aerona.engine.faith.spirit_bonds import keep_bound_spirits
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.means.water import lifted_water
from aerona.engine.phase import Phase
from aerona.engine.phases.society_support.community import CommunityBook
from aerona.engine.polity.laws import LawBook
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.knowledge import KnowledgeMap
from aerona.engine.primitives.queries import canon
from aerona.engine.primitives.stats import stat_or
from aerona.engine.recording.record import record
from aerona.engine.recording.terms import explaining
from aerona.engine.services.war import ongoing_war_count
from aerona.engine.settlement.book import town_of
from aerona.engine.settlement.life import (
    administer,
    band_pressure,
    bandits_near,
    build,
    capacities,
    collect_taxes,
    endure_siege,
    festivals_and_alms,
    fires,
    foreigners,
    hallow,
    invest,
    keep_order,
    keep_walls,
    literacy_of,
    pay_soldiers,
    prestige,
    punish,
    remember,
    retier,
    sanitation,
    stir_unrest,
    towns_by_region,
    urban_drift,
    warded,
    wear,
)
from aerona.engine.settlement.quarters import backfill_camps, keep_quarters
from aerona.engine.structures.own_effects import act_own_effects
from aerona.engine.structures.settlement import serve_town

JUSTICE_FULL = 100


@reads(
    "faction.strength",
    "law.justice",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.creativity",
    "mortal.endurance",
    "mortal.intellect",
    "mortal.perception",
    "mortal.strength",
    "mortal.willpower",
    "mortal.wisdom",
    "people.population",
    "people.wealth",
    "settlement.defense",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "structure.function",
    "structure.splendor",
    "table.appeals",
    "table.armies",
    "table.army_profiles",
    "table.augment_effects",
    "table.augments",
    "table.beliefs",
    "table.bonds",
    "table.calendars",
    "table.case_witnesses",
    "table.castings",
    "table.central_places",
    "table.charms",
    "table.claims",
    "table.community_cohorts",
    "table.community_labour",
    "table.community_societies",
    "table.cosmos",
    "table.creator",
    "table.crime_cases",
    "table.culture_values",
    "table.custom_kinds",
    "table.deep_passages",
    "table.dimensional_events",
    "table.dimensions",
    "table.district_designs",
    "table.district_services",
    "table.districts",
    "table.divine_wounds",
    "table.entities",
    "table.entity_flags",
    "table.estate_privileges",
    "table.estate_profiles",
    "table.event_casualties",
    "table.event_footprints",
    "table.event_profiles",
    "table.evidence",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.forced_weather",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gardens",
    "table.holder_custom_techniques",
    "table.holder_levels",
    "table.holder_techniques",
    "table.honours_held",
    "table.hooks",
    "table.identities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incidents",
    "table.incubating_ideas",
    "table.irregular_seasons",
    "table.jurisdictions",
    "table.land_use_rules",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.legal_systems",
    "table.memories",
    "table.mind_attributes",
    "table.mind_facets",
    "table.mortal_profiles",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.network_outages",
    "table.node_births",
    "table.nodes",
    "table.occupation_regimes",
    "table.occupations",
    "table.offices",
    "table.outbreaks",
    "table.outlaws",
    "table.passions",
    "table.people_culture",
    "table.persuasions",
    "table.place_environment",
    "table.plague_responses",
    "table.polity_members",
    "table.polity_profiles",
    "table.poor_relief",
    "table.precedents",
    "table.preparedness",
    "table.pressures",
    "table.public_opinion",
    "table.quarantines",
    "table.reconstructions",
    "table.region_environment",
    "table.reputations",
    "table.role_norms",
    "table.sanctuaries",
    "table.secrets",
    "table.settlement_history",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
    "table.sieges",
    "table.skills",
    "table.sky_events",
    "table.sons",
    "table.speaker_cohorts",
    "table.spirit_profiles",
    "table.stars",
    "table.state_changes",
    "table.structure_design_sections",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.thoughts",
    "table.trade_flows",
    "table.traits",
    "table.tributes",
    "table.turf",
    "table.war_sides",
    "table.wars",
    "table.water_lifts",
    "table.workshops",
    "table.world_domain_hooks",
    "table.world_maps",
    "table.world_materials",
    "table.world_seasons",
    "table.worlds",
    "table.written_works",
)
@writes(
    "faction.strength",
    "people.wealth",
    "settlement.defense",
    "settlement.piety",
    "settlement.population",
    "settlement.prosperity",
    "settlement.wealth",
    "table.appeals",
    "table.applied_fixups",
    "table.army_profiles",
    "table.bonds",
    "table.case_witnesses",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_stocks",
    "table.crime_cases",
    "table.culture_values",
    "table.district_designs",
    "table.districts",
    "table.entities",
    "table.entity_flags",
    "table.event_casualties",
    "table.event_footprints",
    "table.event_profiles",
    "table.goods_flows",
    "table.hooks",
    "table.house_profiles",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incident_terms",
    "table.incidents",
    "table.injuries",
    "table.mortal_profiles",
    "table.name_registry",
    "table.network_outages",
    "table.node_births",
    "table.people_culture",
    "table.persuasions",
    "table.polity_profiles",
    "table.precedents",
    "table.reconstructions",
    "table.region_environment",
    "table.reputations",
    "table.research_progress",
    "table.secrets",
    "table.sentences",
    "table.settlement_history",
    "table.settlement_infrastructure",
    "table.settlement_profiles",
    "table.settlement_treasury",
    "table.skills",
    "table.structure_profiles",
    "table.structure_sections",
    "table.structure_staff",
    "table.thoughts",
    "table.workshops",
    "table.written_works",
)
async def settlement_life(ctx: TickContext) -> None:
    knowledge = await KnowledgeMap.load(ctx.session)
    atlas = await RegionAtlas.load(ctx.session)
    community = await CommunityBook.load(ctx.session)
    statutes = await LawBook.load(ctx.session)
    weather = await EnvironmentBook.load(ctx.session, ctx.rules, ctx.epoch, atlas)
    ctx.count("camps_backfilled", await backfill_camps(ctx))
    prey = towns_by_region(atlas, settlements := await canon(ctx.session, [EntityType.SETTLEMENT]))
    for settlement in unheld(settlements):
        town = await town_of(ctx, settlement, knowledge)
        region = atlas.top_region(settlement.id)
        ground = await ctx.session.get(RegionEnvironmentRow, region) if region is not None else None
        people = await people_of(ctx.session, settlement)
        values = await culture_of(ctx.session, people.id) if people is not None else {}
        society = await ctx.session.get(CommunitySocietyRow, settlement.id)
        at_war = bool(await ongoing_war_count(ctx.session, settlement.id))
        await capacities(ctx, town, knowledge)
        ctx.count("invested", await invest(ctx, town))
        await administer(ctx, town, knowledge, await literacy_of(ctx, town))
        ctx.count("taxed", await collect_taxes(ctx, town))
        if not await pay_soldiers(ctx, town) and "public_order" not in town.profile.locked:
            town.profile.public_order = max(0, town.profile.public_order - 5)
        await keep_walls(ctx, town)
        await wear(ctx, town)
        foreign = await foreigners(ctx, town)
        ctx.count("built", await build(ctx, town, knowledge, at_war=at_war, foreign=foreign, ground=ground))
        ctx.count("quarters", await keep_quarters(ctx, town))
        justice = max(community.justice_values(settlement.id), default=0) / JUSTICE_FULL
        bands = await bandits_near(ctx, atlas, town)
        pressure = band_pressure(ctx.rules, atlas, town, bands, prey)
        await keep_order(ctx, town, justice=justice, bands=bands, hierarchy=values.get(ValueAxis.HIERARCHY, 0), pressure=pressure)
        ctx.count("punished", 1 if await punish(ctx, town, statutes) else 0)
        festival = festivals_and_alms(ctx, town, society)
        tension = await urban_drift(ctx, town)
        await stir_unrest(ctx, town, tension=tension, festival=festival, region=region)
        burned = await fires(ctx, town, ground, knowledge, weather)
        ctx.count("fires", burned)
        sanitation(ctx, town, knowledge, lifted=await lifted_water(ctx, town.entity.id))
        hallow(ctx, town, grounds=uses_grounds(await remains_of(ctx.session, town.entity)))
        await warded(ctx, town)
        ctx.count("structure_effects", await act_own_effects(ctx, town.entity, town.profile))
        await endure_siege(ctx, town, values)
        await prestige(ctx, town)
        ctx.count("structures_serving", await serve_town(ctx, settlement, town.profile, town.infrastructure, fires=burned))
        before = town.profile.size_tier
        with explaining():
            tier = await retier(ctx, town)
            told = (
                await record(
                    ctx,
                    "settlement.tier",
                    roles={IncidentRole.SUBJECT: settlement.id},
                    facts={"tier": tier, "before": before, "population": stat_or(settlement, "population", 0)},
                )
                if tier is not None
                else None
            )
        town.profile.updated_epoch = ctx.epoch
        await remember(ctx, town, told.incident_id if told is not None else None)
    ctx.count("bound_spirits_kept", await keep_bound_spirits(ctx))
    await ctx.session.flush()


PHASES = (Phase("settlement_life", settlement_life),)
