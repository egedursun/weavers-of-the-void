from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.anatomy import SIGHT_PARTS
from aerona.catalog.conditions import OPEN_INJURY_STATES
from aerona.catalog.kinds.harm import HONOURED_CAUSES, SHAMEFUL_CAUSES
from aerona.catalog.lore import SEER_RITES
from aerona.constants.units import PERCENT
from aerona.db.read_memo import memo_of, table_names
from aerona.db.tables.body import BodyCustomRow, ConditionRow, InjuryRow
from aerona.db.tables.bonds import BondRow
from aerona.db.tables.culture import TraditionProfileRow
from aerona.db.tables.demography import PeopleCultureRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.mind import CultureValueRow
from aerona.domain.enums.body import BodyReading, ConditionKind, HarmCause, InjuryKind
from aerona.domain.enums.bond import BondKind, BondRole
from aerona.domain.enums.domain import Domain
from aerona.domain.enums.entity import EntityStatus, EntityType, MortalRole
from aerona.domain.enums.faith import TenetKind
from aerona.domain.enums.mind import ValueAxis
from aerona.engine.body.hits import TOTAL_LOSS_KINDS
from aerona.engine.body.marks import leaves_mark
from aerona.engine.faith.book import faith_tenets
from aerona.engine.gods.queries import community_of
from aerona.engine.primitives.faith import living_patron
from aerona.engine.primitives.folk import KIN_DEPTH
from aerona.engine.primitives.numbers import round_half_up
from aerona.engine.primitives.queries import active_bonds, living_entity
from aerona.engine.primitives.stats import stat
from aerona.rules.registry import Rules

PURITY_DOMAINS = frozenset({Domain.LIGHT, Domain.SUN, Domain.GLASS, Domain.SALT, Domain.OATH})
SUFFERING_DOMAINS = frozenset({Domain.BLOOD, Domain.PLAGUE, Domain.HUNGER, Domain.BONE, Domain.MADNESS})
MARTIAL_DOMAINS = frozenset({Domain.WAR, Domain.HUNT})
SEER_DOMAINS = frozenset({Domain.DREAM, Domain.STAR, Domain.MOON, Domain.TIME, Domain.KNOWLEDGE, Domain.MEMORY})
PEOPLE_TABLES = table_names((BondRow, EntityRow))
CUSTOM_FIELDS = ("reading", "wholeness_required", "seer_eye", "scar_festivals", "pension")


async def people_of(session: AsyncSession, entity: EntityRow) -> EntityRow | None:
    if entity.entity_type is EntityType.PEOPLE:
        return entity
    memo = memo_of(session, "people_of", PEOPLE_TABLES)
    if memo is not None and entity.id in memo:
        known: EntityRow | None = memo[entity.id]
        return known
    found = await _people_of(session, entity)
    after = memo_of(session, "people_of", PEOPLE_TABLES)
    if after is not None:
        after[entity.id] = found
    return found


async def people_id_of(session: AsyncSession, entity: EntityRow | None) -> int | None:
    folk = await people_of(session, entity) if entity is not None else None
    return folk.id if folk is not None else None


async def folk_culture(session: AsyncSession, entity: EntityRow | None) -> PeopleCultureRow | None:
    folk = await people_of(session, entity) if entity is not None else None
    return await session.get(PeopleCultureRow, folk.id) if folk is not None else None


async def _people_of(session: AsyncSession, entity: EntityRow) -> EntityRow | None:
    community = entity if entity.entity_type is EntityType.SETTLEMENT else await community_of(session, entity)
    if community is None:
        return await unhoused_people(session, entity) if entity.entity_type is EntityType.MORTAL else None
    return await people_of_community(session, community)


async def unhoused_people(session: AsyncSession, mortal: EntityRow) -> EntityRow | None:
    seen = {mortal.id}
    frontier = [mortal.id]
    for _ in range(KIN_DEPTH):
        rows = await session.execute(
            select(BondRow.source_node_id, BondRow.target_node_id, BondRow.kind)
            .where(
                ((BondRow.kind == BondKind.DESCENDS_FROM) & BondRow.source_node_id.in_(frontier))
                | ((BondRow.kind == BondKind.PARENT_OF) & BondRow.target_node_id.in_(frontier))
            )
            .order_by(BondRow.id)
        )
        kin = sorted({source if kind is BondKind.PARENT_OF else target for source, target, kind in rows.all()} - seen)
        for kin_id in kin:
            relative = await session.get(EntityRow, kin_id)
            if relative is None or relative.entity_type is not EntityType.MORTAL:
                continue
            community = await community_of(session, relative)
            found = await people_of_community(session, community) if community is not None else None
            if found is not None:
                return found
        seen.update(kin)
        frontier = kin
        if not frontier:
            break
    if mortal.location_id is None:
        return None
    for bond in await active_bonds(session, [BondKind.INSIDE], targets=[mortal.location_id]):
        source = await living_entity(session, bond.source_node_id)
        if source is not None and source.entity_type is EntityType.PEOPLE:
            return source
    return None


async def people_of_community(session: AsyncSession, community: EntityRow) -> EntityRow | None:
    if community.entity_type is EntityType.PEOPLE:
        return community
    seen = {community.id}
    frontier = [community]
    for _ in range(KIN_DEPTH):
        founders: list[EntityRow] = []
        for place in frontier:
            for bond in await active_bonds(session, [BondKind.LIVES_IN], targets=[place.id]):
                source = await living_entity(session, bond.source_node_id)
                if bond.role is BondRole.HOMELAND and source is not None and source.entity_type is EntityType.PEOPLE:
                    return source
            for bond in await active_bonds(session, [BondKind.DESCENDS_FROM], sources=[place.id]):
                ancestor = await session.get(EntityRow, bond.target_node_id)
                if ancestor is not None and ancestor.entity_type is EntityType.PEOPLE and ancestor.status is EntityStatus.CANON:
                    return ancestor
                if ancestor is not None and ancestor.entity_type is EntityType.SETTLEMENT and ancestor.id not in seen:
                    seen.add(ancestor.id)
                    founders.append(ancestor)
        frontier = founders
        if not frontier:
            break
    return None


async def culture_of(session: AsyncSession, people_id: int) -> dict[ValueAxis, int]:
    rows = await session.execute(select(CultureValueRow.axis, CultureValueRow.value).where(CultureValueRow.entity_id == people_id))
    return {axis: value for axis, value in rows}


async def domain_reading(session: AsyncSession, rules: Rules, people: EntityRow) -> tuple[BodyReading, bool]:
    table = rules.body_customs
    patron = await living_patron(session, people)
    domains = set(patron.domains) if patron is not None else set()
    if domains & PURITY_DOMAINS:
        return BodyReading.PURITY, True
    if domains & SUFFERING_DOMAINS:
        return BodyReading.SANCTIFIED_SUFFERING, False
    martiality = stat(people, "martiality") or 0
    if domains & MARTIAL_DOMAINS or martiality >= table.martial_martiality:
        return BodyReading.MARTIAL_HONOUR, False
    return BodyReading.NEUTRAL, False


async def derived_reading(session: AsyncSession, rules: Rules, people: EntityRow) -> tuple[BodyReading, bool]:
    table = rules.body_customs
    tenets = await faith_tenets(session, people.id)
    if TenetKind.SACRED_SUFFERING in tenets:
        return BodyReading.SANCTIFIED_SUFFERING, False
    if TenetKind.PURITY_OF_BODY in tenets:
        return BodyReading.PURITY, True
    values = await culture_of(session, people.id)
    if not values:
        return await domain_reading(session, rules, people)
    purity = values.get(ValueAxis.PURITY, 0)
    suffering = (values.get(ValueAxis.PIETY, 0) + values.get(ValueAxis.DEATH, 0)) / 2
    martial = (values.get(ValueAxis.MARTIAL, 0) + values.get(ValueAxis.HONOUR, 0)) / 2
    leanings = [
        (purity - table.purity_value, BodyReading.PURITY),
        (suffering - table.suffering_value, BodyReading.SANCTIFIED_SUFFERING),
        (martial - table.martial_value, BodyReading.MARTIAL_HONOUR),
    ]
    margin, reading = max(leanings, key=lambda item: item[0])
    if margin < 0:
        return BodyReading.NEUTRAL, False
    return reading, reading is BodyReading.PURITY and purity >= table.wholeness_value


async def seer_tradition(session: AsyncSession, people: EntityRow) -> int | None:
    patron = await living_patron(session, people)
    if patron is None or not set(patron.domains) & SEER_DOMAINS:
        return None
    for bond in await active_bonds(session, [BondKind.CELEBRATES], sources=[people.id]):
        profile = await session.get(TraditionProfileRow, bond.target_node_id)
        if profile is not None and profile.kind in SEER_RITES:
            return profile.tradition_entity_id
    return None


async def ensure_customs(session: AsyncSession, rules: Rules, people: EntityRow) -> BodyCustomRow:
    row = await session.get(BodyCustomRow, people.id)
    seer = await seer_tradition(session, people)
    if row is not None:
        reading, wholeness = await derived_reading(session, rules, people)
        locked = set(row.locked or [])
        if "reading" not in locked:
            row.reading = reading
        if "wholeness_required" not in locked:
            row.wholeness_required = wholeness
        if "seer_eye" not in locked:
            row.seer_eye = seer is not None
            if seer is not None and "tradition_entity_id" not in locked:
                row.tradition_entity_id = seer
        return row
    reading, wholeness = await derived_reading(session, rules, people)
    row = BodyCustomRow(
        people_entity_id=people.id, reading=reading, wholeness_required=wholeness, seer_eye=seer is not None, tradition_entity_id=seer, locked=[]
    )
    session.add(row)
    await session.flush()
    return row


async def customs_of(session: AsyncSession, rules: Rules, entity: EntityRow) -> BodyCustomRow | None:
    people = await people_of(session, entity)
    return await ensure_customs(session, rules, people) if people is not None else None


def missing(row: InjuryRow) -> bool:
    return row.visible and row.kind in TOTAL_LOSS_KINDS and row.state not in OPEN_INJURY_STATES


def scarred(row: InjuryRow) -> bool:
    return row.visible and leaves_mark(row)


def presence_pct(
    rules: Rules,
    custom: BodyCustomRow | None,
    injuries: list[InjuryRow],
    conditions: list[ConditionRow],
    *,
    role: MortalRole | None,
    patron_id: int | None,
    beauty: int | None = None,
) -> int:
    table = rules.body_customs
    reading = custom.reading if custom is not None else BodyReading.NEUTRAL
    rite = [row for row in injuries if row.cause_kind is HarmCause.RITUAL and scarred(row)]
    ordinary = [row for row in injuries if row.cause_kind is not HarmCause.RITUAL]
    lost = sum(1 for row in ordinary if missing(row))
    marks = [row for row in ordinary if scarred(row)]
    shift = min(rules.traditions.ritual_presence_cap, len(rite) * rules.traditions.ritual_presence_pct)
    if reading is BodyReading.MARTIAL_HONOUR:
        honoured = sum(1 for row in marks if row.cause_kind in HONOURED_CAUSES)
        shameful = sum(1 for row in marks if row.cause_kind in SHAMEFUL_CAUSES)
        shift += min(table.martial_scar_cap, honoured * table.martial_scar_pct) - shameful * table.martial_mutilation_pct
    elif reading is BodyReading.PURITY:
        shift -= lost * table.purity_missing_pct + len(marks) * table.purity_scar_pct
    elif reading is BodyReading.SANCTIFIED_SUFFERING:
        shift += min(table.suffering_cap, len(marks) * table.suffering_pct)
    else:
        shift -= lost * table.neutral_missing_pct
    seer_lost_eye = any(row.kind is InjuryKind.GOUGED or (row.kind is InjuryKind.DESTROYED and row.part in SIGHT_PARTS) for row in injuries)
    if custom is not None and custom.seer_eye and role is MortalRole.SEER and seer_lost_eye:
        shift += table.seer_eye_pct
    for row in injuries:
        if row.kind is InjuryKind.DIVINE_BRAND:
            shift += table.brand_blessed_pct if row.cause_node_id is not None and row.cause_node_id == patron_id else -table.brand_damned_pct
    for condition in conditions:
        if condition.kind is ConditionKind.CHOSEN_MARK and reading is BodyReading.PURITY:
            shift += table.purity_chosen_pct
    if beauty is not None:
        shift += round_half_up((beauty - rules.genetics.beauty_base) * rules.genetics.presence_beauty_pct / PERCENT)
    return max(table.reading_floor_pct, min(table.reading_cap_pct, PERCENT + shift))


def maimed_for_rule(custom: BodyCustomRow | None, injuries: list[InjuryRow]) -> bool:
    return custom is not None and custom.wholeness_required and any(missing(row) for row in injuries)
