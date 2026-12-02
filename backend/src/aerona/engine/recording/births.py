from collections.abc import Iterable, Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.catalog.incident_kinds.onlookers import ONLOOKER_ROLES
from aerona.constants.schema import SINGLETON_ID
from aerona.db.fast_session import rows_by_id
from aerona.db.read_memo import memo_of, table_names
from aerona.db.repositories.cosmos import rules_from_snapshot
from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.cosmos import CosmosRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.node import NodeBirthRow, NodeRow
from aerona.domain.enums.entity import EntityOrigin, EntityType
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.models.calendar import epoch_end_year
from aerona.domain.models.moment import Moment, latest
from aerona.rules.registry import Rules

CREATION_ROLES = frozenset({IncidentRole.PRODUCT, IncidentRole.CHILD})
HEARSAY_ROLES = ONLOOKER_ROLES


BIRTHS_MEMO = "aerona.recording.births"
BIRTH_TABLES = table_names([NodeBirthRow])
MADE_TABLES = sorted(table_names([NodeRow, EntityRow]))
GENESIS = Moment(0)
GENESIS_EPOCH = 1


async def birth_moments(session: AsyncSession, nodes: Iterable[int]) -> dict[int, Moment | None]:
    ids = sorted({node for node in nodes if node is not None})
    if not ids:
        return {}
    memo = memo_of(session, BIRTHS_MEMO, BIRTH_TABLES)
    known: dict[int, Moment | None] = {node: memo[node] for node in ids if memo is not None and node in memo}
    missing = [node for node in ids if node not in known]
    if missing:
        found: dict[int, Moment | None] = dict.fromkeys(missing)
        rows = await session.execute(
            select(NodeBirthRow.node_id, NodeBirthRow.year, NodeBirthRow.season, NodeBirthRow.day, NodeBirthRow.hour).where(NodeBirthRow.node_id.in_(missing))
        )
        for node, year, season, day, hour in rows:
            found[node] = Moment(year, season, day, hour)
        after = memo_of(session, BIRTHS_MEMO, BIRTH_TABLES)
        if after is not None:
            for node, moment in found.items():
                after[node] = moment
        known.update(found)
    return known


APPEARED_MEMO = "aerona.recording.appeared"


async def appeared(session: AsyncSession, node: int) -> Moment | None:
    known: dict[int, Moment] = session.sync_session.info.setdefault(APPEARED_MEMO, {})
    if node in known:
        return known[node]
    row = await session.get(EntityRow, node)
    if row is None or row.entity_type is not EntityType.MORTAL or not getattr(row.stats, "age", None):
        return None
    found = await made_at(session, node, row.birth_epoch) or await first_dated(session, node, row.birth_epoch)
    if found is not None:
        known[node] = found
    return found


async def first_dated(session: AsyncSession, node: int, epoch: int) -> Moment | None:
    found = (
        await session.execute(
            select(StateChangeRow.year, StateChangeRow.season, StateChangeRow.day, StateChangeRow.hour)
            .where(StateChangeRow.node_id == node, StateChangeRow.epoch == epoch, StateChangeRow.year.is_not(None))
            .order_by(StateChangeRow.year, StateChangeRow.season, StateChangeRow.day, StateChangeRow.hour, StateChangeRow.id)
            .limit(1)
        )
    ).first()
    return Moment(found.year, found.season, found.day, found.hour) if found is not None and found.year is not None else None


async def born_floor(session: AsyncSession, nodes: Iterable[int]) -> Moment | None:
    wanted = sorted({node for node in nodes if node is not None})
    births = await birth_moments(session, wanted)
    return latest(*births.values(), *[await appeared(session, node) for node in wanted])


def date_born(session: AsyncSession, node: int, moment: Moment) -> None:
    session.add(NodeBirthRow(node_id=node, year=moment.year, season=moment.season, day=moment.day, hour=moment.hour, locked=[]))


def born_now(row: NodeRow | None, created: bool, epoch: int) -> bool:
    if isinstance(row, EntityRow):
        return row.birth_epoch == epoch
    return created


async def mark_born(session: AsyncSession, participants: Iterable[tuple[int, IncidentRole]], moment: Moment, epoch: int, known: Mapping[int, NodeRow]) -> None:
    named = [(node, role) for node, role in participants if role not in HEARSAY_ROLES]
    if not named:
        return
    created = {node for node, role in named if role in CREATION_ROLES}
    made = {node for node, role in named if role is IncidentRole.PRODUCT}
    births = await birth_moments(session, [node for node, _ in named])
    for node in sorted(births):
        if births[node] is None and born_now(known.get(node), node in created, epoch):
            first = GENESIS if await made_in_genesis(session, node, known.get(node)) else earliest(moment, await made_at(session, node, epoch))
            date_born(session, node, first if node in made else lived_since(known.get(node), first))


async def made_at(session: AsyncSession, node: int, epoch: int | None = None) -> Moment | None:
    rows = await session.execute(
        select(StateChangeRow.year, StateChangeRow.season, StateChangeRow.day, StateChangeRow.hour, StateChangeRow.epoch)
        .where(
            StateChangeRow.node_id == node,
            StateChangeRow.epoch == epoch if epoch is not None else StateChangeRow.epoch.is_not(None),
            StateChangeRow.operation == LedgerOperation.INSERT,
            StateChangeRow.table_name.in_(MADE_TABLES),
        )
        .order_by(StateChangeRow.id)
    )
    return min((Moment(year, season, day, hour) for year, season, day, hour, _ in rows.all() if year is not None), key=Moment.key, default=None)


async def made_by(session: AsyncSession, node: int) -> Moment | None:
    rows = await session.execute(
        select(StateChangeRow.year, StateChangeRow.season, StateChangeRow.day, StateChangeRow.hour, StateChangeRow.epoch)
        .where(StateChangeRow.node_id == node, StateChangeRow.operation == LedgerOperation.INSERT, StateChangeRow.table_name.in_(MADE_TABLES))
        .order_by(StateChangeRow.id)
    )
    found = rows.all()
    years = await years_per_epoch(session)
    moments = [
        Moment(year, season, day, hour) if year is not None else Moment(epoch_end_year(made_epoch, years) - 1)
        for year, season, day, hour, made_epoch in found
        if year is not None or (made_epoch is not None and made_epoch > GENESIS_EPOCH)
    ]
    return min(moments, key=Moment.key, default=None)


async def years_per_epoch(session: AsyncSession) -> int:
    cosmos = await session.get(CosmosRow, SINGLETON_ID)
    return (rules_from_snapshot(cosmos.rules_snapshot) if cosmos is not None else Rules()).time.years_per_epoch


def made_at_genesis(row: NodeRow | None) -> bool:
    return isinstance(row, EntityRow) and row.origin is EntityOrigin.CREATOR and row.birth_epoch == GENESIS_EPOCH


async def made_in_genesis(session: AsyncSession, node: int, row: NodeRow | None) -> bool:
    if made_at_genesis(row):
        return True
    if isinstance(row, EntityRow):
        return False
    inserted = await session.scalar(
        select(StateChangeRow.id)
        .where(
            StateChangeRow.node_id == node,
            StateChangeRow.table_name == NodeRow.__tablename__,
            StateChangeRow.operation == LedgerOperation.INSERT,
            StateChangeRow.epoch == GENESIS_EPOCH,
            StateChangeRow.phase.is_(None),
        )
        .limit(1)
    )
    return inserted is not None


def earliest(moment: Moment, made: Moment | None) -> Moment:
    return made if made is not None and made.before(moment) else moment


def lived_since(row: NodeRow | None, moment: Moment) -> Moment:
    if not isinstance(row, EntityRow) or row.entity_type is not EntityType.MORTAL:
        return moment
    age = getattr(row.stats, "age", None)
    return Moment(max(0, moment.year - age)) if isinstance(age, int) and age > 0 else moment


async def birth_year(session: AsyncSession, node: int) -> int | None:
    moment = (await birth_moments(session, [node])).get(node)
    return moment.year if moment is not None else None


async def mark_born_at(session: AsyncSession, participants: Sequence[tuple[int, IncidentRole]], incident_id: int) -> None:
    incident = await session.get(IncidentRow, incident_id)
    if incident is None or incident.year is None:
        return
    known = await rows_by_id(session, NodeRow, sorted({node for node, _ in participants}))
    await mark_born(session, participants, Moment(incident.year, incident.season, incident.day, incident.hour), incident.epoch, known)
