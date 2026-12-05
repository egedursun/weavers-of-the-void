from collections import defaultdict
from contextlib import nullcontext

from sqlalchemy import func, select

from aerona.catalog.life.powers import BINDABLE, FADE_POWER_ORIGINS, TRAIN_POWER_STATES
from aerona.catalog.life_traits import LIFE_STAGE_TRAITS, POWER_STATE_TRAITS, having
from aerona.constants.units import PERCENT
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.cosmography import PhenomenonFootprintRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.equipment import EquipmentModelRow, EquipmentStoreRow
from aerona.db.tables.minds import MindProfileRow
from aerona.db.tables.mortal import MortalProfileRow
from aerona.db.tables.powers import GiftedAttitudeRow, PowerRow, PowerSpanRow, PowerTriggerRow, SourceDensityRow
from aerona.db.tables.warfare import CaptiveRow
from aerona.db.write_guard import closing_the_ended, held
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.constructs import MindWill
from aerona.domain.enums.culture import RiteEffectKind
from aerona.domain.enums.entity import ENDED_STATUSES, EntityStatus, EntityType
from aerona.domain.enums.life_traits import LifeStageTrait, PowerStateTrait
from aerona.domain.enums.minds import MindOrigin, MindSeat
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.powers import GiftedAttitude, PowerDeviceEffect, PowerOrigin, PowerState, PowerTrigger, PowerVisibility
from aerona.domain.enums.records import InstrumentKind, StepAction, StepOutcome
from aerona.domain.enums.society import CreatureTrait
from aerona.domain.enums.war import CaptiveStatus
from aerona.engine.body.book import species_of, species_traits
from aerona.engine.body.customs import people_of
from aerona.engine.context import TickContext
from aerona.engine.interconnect.annotations import reads, writes
from aerona.engine.minds.profiles import profile_of
from aerona.engine.powers.backfill import keep_power_kinds, legacy_backfill
from aerona.engine.powers.devices import devices_of
from aerona.engine.powers.kinds import triggered
from aerona.engine.powers.sources import keep_density, keep_knowledge
from aerona.engine.powers.use import Outcome, use
from aerona.engine.powers.ways import grammar_of, keep_ways, take_bounds
from aerona.engine.primitives.distance import RegionAtlas
from aerona.engine.primitives.folk import present_among
from aerona.engine.primitives.numbers import clamp_int, clamp_percent
from aerona.engine.primitives.queries import canon, connect
from aerona.engine.primitives.stats import set_stats, stat_or
from aerona.engine.recording.record import StepDraft, record
from aerona.engine.recording.terms import explaining, term

E = RiteEffectKind
QUIET = having(POWER_STATE_TRAITS, PowerStateTrait.QUIET)
GROWN = having(LIFE_STAGE_TRAITS, LifeStageTrait.GROWN)


async def grown(ctx: TickContext, holder: EntityRow) -> bool:
    profile = await ctx.session.get(MortalProfileRow, holder.id)
    return profile is None or profile.life_stage in GROWN


async def trigger_present(ctx: TickContext, power: PowerRow, holder: EntityRow) -> bool:
    triggers = set(await ctx.session.scalars(select(PowerTriggerRow.trigger).where(PowerTriggerRow.power_id == power.id)))
    if not triggers:
        triggers = {PowerTrigger.STRESS}
    profile = await ctx.session.get(MortalProfileRow, holder.id)
    stress = profile.stress if profile is not None else 0
    if PowerTrigger.STRESS in triggers and stress >= PERCENT // 2:
        return True
    if PowerTrigger.DANGER in triggers and stat_or(holder, "hp", PERCENT) < PERCENT // 3:
        return True
    if await triggered(ctx, holder, triggers):
        return True
    if PowerTrigger.PLACE in triggers and holder.location_id is not None:
        dense = await ctx.session.scalar(
            select(SourceDensityRow.id).where(SourceDensityRow.region_entity_id == holder.location_id, SourceDensityRow.density >= PERCENT * 3 // 4).limit(1)
        )
        return dense is not None
    if PowerTrigger.CONTACT in triggers:
        near = select(EntityRow.id).where(EntityRow.location_id == holder.location_id, EntityRow.id != holder.id)
        other = await ctx.session.scalar(select(PowerRow.id).where(PowerRow.holder_node_id.in_(near), PowerRow.state == PowerState.ACTIVE).limit(1))
        return other is not None
    return PowerTrigger.TIME in triggers and await grown(ctx, holder)


async def awaken(ctx: TickContext, power: PowerRow, holder: EntityRow) -> None:
    table = ctx.rules.powers
    woken = PowerDeviceEffect.AWAKEN in await devices_of(ctx.session, [holder.id])
    present = woken or await trigger_present(ctx, power, holder)
    if power.state is PowerState.LATENT and present and ctx.rng(f"power.emerge.{power.id}.{ctx.epoch}").chance(table.emerge_chance * (2 if woken else 1)):
        power.state = PowerState.EMERGING
        await record(ctx, "power.emerged", roles={IncidentRole.OWNER: holder.id})
    if power.state is not PowerState.EMERGING:
        return
    rng = ctx.rng(f"power.wild.{power.id}.{ctx.epoch}")
    if power.control < table.misfire_below and rng.chance(table.wild_chance):
        near = await ctx.session.scalar(
            select(EntityRow)
            .where(await present_among(ctx.session, [holder.location_id]), EntityRow.id != holder.id, EntityRow.entity_type == EntityType.MORTAL)
            .limit(1)
        )
        outcome = await use(ctx, power, holder, near)
        if outcome.done is not None:
            with closing_the_ended() if holder.status in ENDED_STATUSES else nullcontext():
                await record(ctx, "power.wild", roles={IncidentRole.OWNER: holder.id}, facts={"done": outcome.done})
            ctx.count("wild_manifestations")
    if rng.chance(table.settle_chance):
        power.state = PowerState.ACTIVE


async def recover(ctx: TickContext, power: PowerRow) -> None:
    table = ctx.rules.powers
    if "strain" not in power.locked and power.last_used_epoch != ctx.epoch:
        power.strain = max(0, power.strain - table.rest_recovery)
    if power.state is PowerState.STRAINED and power.strain < power.strain_cap:
        power.state = PowerState.ACTIVE
    if power.state is PowerState.EXHAUSTED and ctx.rng(f"power.return.{power.id}.{ctx.epoch}").chance(table.burnout_recovery_chance):
        power.state, power.strain = PowerState.ACTIVE, 0
    stored = (await devices_of(ctx.session, [power.holder_node_id])).count(PowerDeviceEffect.STORE)
    if stored and "strain" not in power.locked:
        power.strain = max(0, power.strain - stored * table.store_recovery)


async def binding_of(ctx: TickContext, holder: EntityRow) -> bool:
    captive = await ctx.session.scalar(select(CaptiveRow.id).where(CaptiveRow.captive_entity_id == holder.id, CaptiveRow.status == CaptiveStatus.HELD).limit(1))
    if captive is not None:
        return True
    return holder.location_id is not None and PowerDeviceEffect.DAMPEN in await devices_of(ctx.session, [holder.location_id])


async def bind(ctx: TickContext, power: PowerRow, holder: EntityRow) -> None:
    if "state" in power.locked:
        return
    bound = await binding_of(ctx, holder)
    if bound and power.state in BINDABLE:
        power.state = PowerState.BOUND
        await record(ctx, "power.bound", roles={IncidentRole.SUBJECT: holder.id}, facts={"strength": power.strength})
    elif not bound and power.state is PowerState.BOUND:
        power.state = PowerState.ACTIVE


async def envied(ctx: TickContext, holder: EntityRow) -> bool:
    town = await ctx.session.get(EntityRow, holder.location_id) if holder.location_id is not None else None
    folk = await people_of(ctx.session, town) if town is not None else None
    row = await ctx.session.get(GiftedAttitudeRow, folk.id) if folk is not None else None
    return row is not None and row.attitude is GiftedAttitude.ENVIED


async def take_powers(ctx: TickContext) -> int:
    table = ctx.rules.powers
    takers = await ctx.session.scalars(
        select(EquipmentStoreRow.holder_node_id)
        .join(EquipmentModelRow, EquipmentModelRow.id == EquipmentStoreRow.model_id)
        .where(EquipmentModelRow.power_effect == PowerDeviceEffect.TRANSFER, EquipmentStoreRow.count > 0)
        .distinct()
        .order_by(EquipmentStoreRow.holder_node_id)
    )
    taken = 0
    for taker_id in list(takers):
        taker = await ctx.session.get(EntityRow, taker_id)
        if taker is None or taker.status is not EntityStatus.CANON or held(taker.id) or taker.location_id is None:
            continue
        near = select(EntityRow.id).where(EntityRow.location_id == taker.location_id, EntityRow.id != taker.id, EntityRow.status == EntityStatus.CANON)
        for power in list(
            await ctx.session.scalars(select(PowerRow).where(PowerRow.holder_node_id.in_(near), PowerRow.state == PowerState.ACTIVE).order_by(PowerRow.id))
        ):
            victim = await ctx.session.get(EntityRow, power.holder_node_id)
            if victim is None or held(victim.id) or "holder_node_id" in power.locked:
                continue
            chance = table.transfer_device_pct * (PERCENT + (ctx.rules.gifted.envy_theft_pct if await envied(ctx, victim) else 0)) / PERCENT
            if ctx.rng(f"power.transfer.{taker.id}.{power.id}.{ctx.epoch}").chance(chance):
                await transfer_power(ctx, power, victim, taker)
                taken += 1
                break
    return taken


async def transfer_power(ctx: TickContext, power: PowerRow, victim: EntityRow, taker: EntityRow) -> None:
    kept = max(1, power.strength * (PERCENT - ctx.rules.powers.transfer_loss_pct) // PERCENT)
    power.holder_node_id = taker.id
    power.origin = PowerOrigin.TRANSFER
    power.gained_epoch = ctx.epoch
    if "strength" not in power.locked:
        with explaining():
            term("powers.transfer_loss_pct", kept - power.strength, source_node_id=victim.id)
            power.strength = kept
    await record(ctx, "power.transferred", roles={IncidentRole.ACTOR: taker.id, IncidentRole.VICTIM: victim.id}, facts={"strength": power.strength})


async def fade(ctx: TickContext, power: PowerRow, holder: EntityRow) -> None:
    span = stat_or(holder, "lifespan", 0)
    if not span or power.origin in FADE_POWER_ORIGINS:
        return
    if stat_or(holder, "age", 0) * PERCENT >= span * ctx.rules.powers.fade_age_pct and "strength" not in power.locked and power.strength > 1:
        power.strength -= 1


async def live_with(ctx: TickContext, power: PowerRow, holder: EntityRow) -> None:
    if power.state is not PowerState.ACTIVE or not ctx.rng(f"power.life.{power.id}.{ctx.epoch}").chance(ctx.rules.powers.use_chance):
        return
    target = None
    if power.on_others:
        target = await ctx.session.scalar(
            select(EntityRow)
            .where(EntityRow.location_id == holder.location_id, EntityRow.id != holder.id, EntityRow.status == EntityStatus.CANON)
            .order_by(EntityRow.id)
            .limit(1)
        )
    outcome = await use(ctx, power, holder, target)
    if outcome.done is not None:
        ctx.count("powers_used")
        if power.visibility is PowerVisibility.OVERT:
            with closing_the_ended() if holder.status in ENDED_STATUSES else nullcontext():
                await record(
                    ctx,
                    "power.used",
                    roles={IncidentRole.OWNER: holder.id, IncidentRole.TARGET: target.id if target is not None else None},
                    facts={"done": outcome.done},
                    steps=power_steps(power, holder, target, outcome),
                )


def power_steps(power: PowerRow, holder: EntityRow, target: EntityRow | None, outcome: Outcome) -> tuple[StepDraft, ...]:
    used = StepDraft(
        StepAction.USE_POWER,
        actor=holder.id,
        target=target.id if target is not None else None,
        instrument_kind=InstrumentKind.POWER,
        instrument_key=power.technique.value,
        record_table=PowerRow.__tablename__,
        record_key=str(power.id),
        outcome=StepOutcome.FAILURE if outcome.resisted else StepOutcome.SUCCESS,
    )
    if not outcome.misfired:
        return (used,)
    return (
        used,
        StepDraft(StepAction.BACKLASH, actor=holder.id, target=holder.id, instrument_kind=InstrumentKind.POWER, instrument_key=power.form.value, parent=0),
    )


async def end_span(ctx: TickContext, row: PowerSpanRow) -> None:
    target_id = row.target_node_id or row.user_node_id
    if row.effect is E.POSSESS:
        mine = await ctx.session.get(MindProfileRow, row.user_node_id)
        theirs = await ctx.session.get(MindProfileRow, target_id)
        if mine is not None and "seat" not in mine.locked and mine.seat is MindSeat.HOST:
            mine.seat, mine.seat_node_id = MindSeat.BODY, row.user_node_id
        if theirs is not None and "dormant" not in theirs.locked:
            theirs.dormant = bool(row.prior)
    elif row.effect is E.PROJECT_SELF:
        mind = await ctx.session.get(MindProfileRow, row.user_node_id)
        if mind is not None and "dormant" not in mind.locked:
            mind.dormant = bool(row.prior)
    elif row.effect is E.NULLIFY:
        for power in await ctx.session.scalars(select(PowerRow).where(PowerRow.holder_node_id == target_id, PowerRow.state == PowerState.SUPPRESSED)):
            if "state" not in power.locked:
                power.state = PowerState.ACTIVE
    elif row.effect in {E.HASTEN, E.SLOW}:
        mind = await ctx.session.get(MindProfileRow, target_id)
        if mind is not None and "speed_pct" not in mind.locked:
            mind.speed_pct = row.prior
    elif row.effect is E.CHANGE_FORM:
        user = await ctx.session.get(EntityRow, row.user_node_id)
        if user is not None and not held(user.id):
            set_stats(user, might=row.prior)
    await ctx.session.delete(row)


async def end_spans(ctx: TickContext) -> int:
    ended = 0
    for row in list(await ctx.session.scalars(select(PowerSpanRow).where(PowerSpanRow.until_epoch <= ctx.epoch).order_by(PowerSpanRow.id))):
        if row.locked or held(row.user_node_id) or (row.target_node_id is not None and held(row.target_node_id)):
            continue
        await end_span(ctx, row)
        ended += 1
    return ended


async def exposed(ctx: TickContext) -> int:
    table = ctx.rules.powers
    atlas = await RegionAtlas.load(ctx.session)
    marked = set(await ctx.session.scalars(select(PhenomenonFootprintRow.region_entity_id)))
    marked |= set(await ctx.session.scalars(select(SourceDensityRow.region_entity_id).where(SourceDensityRow.density >= PERCENT * 9 // 10)))
    marked |= {region.id for region in await canon(ctx.session, [EntityType.REGION]) if stat_or(region, "magic", 0) >= table.exposure_magic}
    if not marked:
        return 0
    gained = 0
    powered = select(PowerRow.holder_node_id)
    mortals = await ctx.session.scalars(
        select(EntityRow)
        .where(EntityRow.entity_type == EntityType.MORTAL, EntityRow.status == EntityStatus.CANON, EntityRow.id.not_in(powered))
        .order_by(EntityRow.id)
    )
    for mortal in list(mortals):
        if held(mortal.id) or atlas.top_region(mortal.id) not in marked:
            continue
        rng = ctx.rng(f"power.exposure.{mortal.id}.{ctx.epoch}")
        if not rng.chance(table.exposure_chance):
            continue
        techniques, forms = await grammar_of(ctx, mortal.world_id)
        ctx.session.add(
            PowerRow(
                holder_node_id=mortal.id,
                technique=rng.pick(techniques),
                form=rng.pick(forms),
                strength=1 + rng.die(3),
                control=rng.die(40),
                origin=PowerOrigin.EXPOSURE,
                state=PowerState.LATENT,
                visibility=PowerVisibility.SUBTLE,
                strain=0,
                strain_cap=30,
                uses=0,
                gained_epoch=ctx.epoch,
                locked=[],
            )
        )
        gained += 1
    return gained


async def link_kindred(ctx: TickContext) -> int:
    table = ctx.rules.powers
    linked_to: dict[int, set[int]] = defaultdict(set)
    for first, second in (
        await ctx.session.execute(
            select(BondRow.source_node_id, BondRow.target_node_id).where(BondRow.kind == BondKind.LINKED_WITH, BondRow.state == BondState.ACTIVE)
        )
    ).all():
        linked_to[first].add(second)
        linked_to[second].add(first)
    awake = select(PowerRow.holder_node_id).where(PowerRow.state == PowerState.ACTIVE)
    holders = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.id.in_(awake), EntityRow.status == EntityStatus.CANON, EntityRow.location_id.is_not(None)).order_by(EntityRow.id)
    )
    by_place: dict[int, list[EntityRow]] = defaultdict(list)
    for holder in holders:
        if holder.location_id is not None and not held(holder.id):
            by_place[holder.location_id].append(holder)
    made = 0
    for place, folk in sorted(by_place.items()):
        for holder in folk:
            partners = [other for other in folk if other.id != holder.id and other.id not in linked_to[holder.id]]
            rng = ctx.rng(f"powers.link.{holder.id}.{ctx.epoch}")
            if not partners or not rng.chance(table.kindred_link_pct):
                continue
            partner = rng.pick(partners)
            await connect(ctx.session, holder.id, partner.id, BondKind.LINKED_WITH, ctx.epoch, description="linked by their powers")
            linked_to[holder.id].add(partner.id)
            linked_to[partner.id].add(holder.id)
            await record(ctx, "power.minds_linked", roles={IncidentRole.SUBJECT: [holder.id, partner.id]}, place=place)
            made += 1
    return made


async def gestalts(ctx: TickContext) -> int:
    table = ctx.rules.powers
    links: dict[int, set[int]] = defaultdict(set)
    rows = await ctx.session.execute(
        select(BondRow.source_node_id, BondRow.target_node_id).where(BondRow.kind == BondKind.LINKED_WITH, BondRow.state == BondState.ACTIVE)
    )
    for first, second in rows.all():
        links[first].add(second)
        links[second].add(first)
    formed = 0
    seen: set[int] = set()
    for start in sorted(links):
        if start in seen:
            continue
        group, frontier = {start}, [start]
        while frontier:
            for other in links[frontier.pop()]:
                if other not in group:
                    group.add(other)
                    frontier.append(other)
        seen |= group
        powered = await ctx.session.scalar(select(func.count(func.distinct(PowerRow.holder_node_id))).where(PowerRow.holder_node_id.in_(group)))
        if int(powered or 0) < table.gestalt_members or any(held(member) for member in group):
            continue
        anchor = min(group)
        mind = await profile_of(ctx.session, ctx.rules, anchor, ctx.epoch)
        if mind.seat is MindSeat.BODIES or "seat" in mind.locked:
            continue
        mind.seat, mind.seat_node_id, mind.origin = MindSeat.BODIES, anchor, MindOrigin.MERGED
        mind.capacity = clamp_percent(mind.capacity + len(group) * 2)
        mind.will = MindWill.FULL
        await record(ctx, "power.gestalt", roles={IncidentRole.SUBJECT: [*sorted(group)]})
        formed += 1
    return formed


async def hive_minds(ctx: TickContext) -> int:
    formed = 0
    peoples = await ctx.session.scalars(
        select(EntityRow).where(EntityRow.entity_type == EntityType.PEOPLE, EntityRow.status == EntityStatus.CANON).order_by(EntityRow.id)
    )
    for people in list(peoples):
        if held(people.id) or await ctx.session.get(MindProfileRow, people.id) is not None:
            continue
        species = await species_of(ctx.session, people)
        if species is None or CreatureTrait.HIVE_MIND not in await species_traits(ctx.session, species.id):
            continue
        mind = await profile_of(ctx.session, ctx.rules, people.id, ctx.epoch)
        mind.seat, mind.seat_node_id, mind.origin, mind.will = MindSeat.BODIES, people.id, MindOrigin.BORN, MindWill.FULL
        await record(ctx, "power.hive_mind", roles={IncidentRole.SUBJECT: people.id}, facts={"people": people.name})
        formed += 1
    return formed


async def train(ctx: TickContext, power: PowerRow) -> None:
    if power.origin is not PowerOrigin.DISCIPLINE or power.state not in TRAIN_POWER_STATES:
        return
    if "control" not in power.locked:
        power.control = clamp_int(power.control + ctx.rules.powers.control_gain, 0, PERCENT)
    gain = ctx.rules.powers.discipline_gain
    if "strength" not in power.locked and ctx.rng(f"power.discipline.{power.id}.{ctx.epoch}").chance(gain * 10):
        power.strength = min(10, power.strength + 1)
    if power.state is PowerState.LATENT:
        power.state = PowerState.ACTIVE


@reads(
    "item.protection",
    "mortal.age",
    "mortal.agility",
    "mortal.charisma",
    "mortal.creativity",
    "mortal.death_year",
    "mortal.endurance",
    "mortal.hp",
    "mortal.intellect",
    "mortal.lifespan",
    "mortal.perception",
    "mortal.strength",
    "mortal.willpower",
    "mortal.wisdom",
    "region.magic",
    "settlement.population",
    "table.afflictions",
    "table.appeals",
    "table.armies",
    "table.army_officers",
    "table.augment_effects",
    "table.augments",
    "table.beliefs",
    "table.bodies",
    "table.bonds",
    "table.captives",
    "table.case_witnesses",
    "table.charms",
    "table.child_standing",
    "table.community_relations",
    "table.conditions",
    "table.constructs",
    "table.cosmos",
    "table.creator",
    "table.crime_cases",
    "table.cult_doctrines",
    "table.cult_tenets",
    "table.culture_ethics",
    "table.culture_values",
    "table.deep_passages",
    "table.dimensional_events",
    "table.dimensions",
    "table.divine_wounds",
    "table.entities",
    "table.entity_flags",
    "table.entity_tags",
    "table.entity_traits",
    "table.equipment_models",
    "table.equipment_stores",
    "table.estate_privileges",
    "table.estate_profiles",
    "table.evidence",
    "table.faction_memberships",
    "table.faction_profiles",
    "table.foreign_gods",
    "table.galactic_structures",
    "table.galaxies",
    "table.galaxy_clusters",
    "table.gatherings",
    "table.geasa",
    "table.genomes",
    "table.gifts",
    "table.grave_goods",
    "table.griefs",
    "table.held_identities",
    "table.hero_quests",
    "table.hidden_truths",
    "table.holder_levels",
    "table.holder_techniques",
    "table.honours_held",
    "table.hooks",
    "table.house_members",
    "table.household_members",
    "table.identities",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.incorporeal_rights",
    "table.incubating_ideas",
    "table.indentures",
    "table.injuries",
    "table.insurance_policies",
    "table.insurers",
    "table.item_profiles",
    "table.jurisdictions",
    "table.law_jurisdictions",
    "table.law_profiles",
    "table.legal_systems",
    "table.lexemes",
    "table.ley_lines",
    "table.magic_sites",
    "table.magic_system_grammar",
    "table.magic_system_links",
    "table.magic_system_restrictions",
    "table.magic_system_sources",
    "table.magic_systems",
    "table.mandates",
    "table.marriages",
    "table.memories",
    "table.messages",
    "table.mind_attributes",
    "table.mind_facets",
    "table.mind_profiles",
    "table.mobs",
    "table.mortal_profiles",
    "table.name_registry",
    "table.natural_law_profiles",
    "table.node_births",
    "table.node_materials",
    "table.nodes",
    "table.oaths",
    "table.offices",
    "table.org_governance",
    "table.org_seats",
    "table.outlaws",
    "table.passions",
    "table.patronage_ties",
    "table.people_biology",
    "table.personality_values",
    "table.persuasions",
    "table.phenomenon_footprints",
    "table.polity_members",
    "table.polity_profiles",
    "table.power_restrictions",
    "table.power_source_costs",
    "table.power_source_hazards",
    "table.power_source_interactions",
    "table.power_source_knowledge",
    "table.power_source_resistances",
    "table.power_sources",
    "table.power_spans",
    "table.power_triggers",
    "table.powers",
    "table.prisoners",
    "table.professions_of_value",
    "table.prostheses",
    "table.relationships",
    "table.reputations",
    "table.routes",
    "table.sanctuaries",
    "table.secrets",
    "table.sense_profiles",
    "table.sentences",
    "table.skills",
    "table.sons",
    "table.source_density",
    "table.source_laws",
    "table.source_stances",
    "table.source_tides",
    "table.speaker_cohorts",
    "table.species_ranges",
    "table.spirit_offices",
    "table.stars",
    "table.state_changes",
    "table.structure_profiles",
    "table.thoughts",
    "table.tradition_profiles",
    "table.traits",
    "table.transform_prospects",
    "table.transport_fleets",
    "table.world_domain_hooks",
    "table.world_seasons",
    "table.worlds",
)
@writes(
    "mortal.age",
    "mortal.death_year",
    "mortal.hp",
    "table.appeals",
    "table.applied_fixups",
    "table.bodies",
    "table.body_customs",
    "table.bonds",
    "table.case_witnesses",
    "table.chronicle",
    "table.chronicle_entities",
    "table.community_relations",
    "table.crime_cases",
    "table.designated_heirs",
    "table.entities",
    "table.forced_weather",
    "table.foresights",
    "table.grave_goods",
    "table.griefs",
    "table.hidden_truths",
    "table.household_members",
    "table.incident_facts",
    "table.incident_participants",
    "table.incident_steps",
    "table.incidents",
    "table.injuries",
    "table.magic_system_grammar",
    "table.magic_system_restrictions",
    "table.magic_system_sources",
    "table.magic_systems",
    "table.memories",
    "table.mind_profiles",
    "table.mortal_profiles",
    "table.name_registry",
    "table.node_births",
    "table.oaths",
    "table.offices",
    "table.outlaws",
    "table.patronage_ties",
    "table.persuasions",
    "table.polity_profiles",
    "table.power_restrictions",
    "table.power_source_costs",
    "table.power_source_hazards",
    "table.power_source_knowledge",
    "table.power_source_resistances",
    "table.power_sources",
    "table.power_spans",
    "table.power_triggers",
    "table.powers",
    "table.reputations",
    "table.sentences",
    "table.settlement_profiles",
    "table.sons",
    "table.source_density",
    "table.source_laws",
    "table.source_stances",
    "table.source_tides",
    "table.structure_profiles",
    "table.thoughts",
    "table.truth_keepers",
)
async def keep_powers(ctx: TickContext) -> None:
    ctx.count("powers_backfilled", await legacy_backfill(ctx))
    ctx.count("power_kinds_kept", await keep_power_kinds(ctx))
    ctx.count("source_lands_kept", await keep_density(ctx))
    ctx.count("source_knowledge_changed", await keep_knowledge(ctx))
    for key, value in (await keep_ways(ctx)).items():
        ctx.count(key, value)
    ctx.count("power_spans_ended", await end_spans(ctx))
    for power in list(await ctx.session.scalars(select(PowerRow).where(PowerRow.state != PowerState.LOST).order_by(PowerRow.id))):
        holder = await ctx.session.get(EntityRow, power.holder_node_id)
        if holder is None or holder.status is not EntityStatus.CANON or held(holder.id):
            continue
        await bind(ctx, power, holder)
        await recover(ctx, power)
        await awaken(ctx, power, holder)
        if power.state is not PowerState.LATENT:
            ctx.count("power_bounds_taken", await take_bounds(ctx, power))
        await train(ctx, power)
        await fade(ctx, power, holder)
        if power.state not in QUIET:
            await live_with(ctx, power, holder)
        ctx.count("powers_kept")
    ctx.count("powers_by_exposure", await exposed(ctx))
    ctx.count("powers_taken", await take_powers(ctx))
    ctx.count("minds_linked", await link_kindred(ctx))
    ctx.count("gestalts_formed", await gestalts(ctx))
    ctx.count("hive_minds_formed", await hive_minds(ctx))
    await ctx.session.flush()
