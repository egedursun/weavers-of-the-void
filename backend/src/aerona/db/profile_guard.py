import re
from dataclasses import dataclass
from functools import cache
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Mapper, Session, UOWTransaction, object_mapper, object_session
from sqlalchemy.orm.attributes import get_history, set_committed_value
from sqlalchemy.orm.base import instance_state
from sqlalchemy.orm.util import identity_key

from aerona.catalog.ended_columns import END_COLUMNS, GUEST_RULES, ROLE_RULES, ColumnRule, EndedRule, bond_end_rule, column_rule
from aerona.db.base import Base
from aerona.db.write_guard import RESTORED, WRITE_GUARD, EndedGuard, ended_guard, guard_idle, refuse_ended, write_blocked
from aerona.domain.enums.bond import BondKind, BondState
from aerona.domain.enums.entity import ENDED_STATUSES
from aerona.domain.enums.gathering import GuestRole
from aerona.domain.enums.modifier import IncidentRole

ENTITY_TABLE = "entities"
NODE_TABLES = frozenset({"nodes", ENTITY_TABLE, "sons", "worlds", "stars", "foreign_gods", "creator"})
LOCK_COLUMN = "locked"
KEY_SEPARATOR = "."
EXPLICIT_NODE_COLUMNS: dict[str, str] = {}
UNGUARDED_TABLES: set[str] = set()


@dataclass(frozen=True)
class ProfileShape:
    table: str
    node_column: str
    columns: tuple[str, ...]
    lockable: bool


SHAPES: dict[str, ProfileShape | None] = {}


@dataclass(frozen=True)
class OwnedShape:
    table: str
    owners: tuple[str, ...]
    columns: tuple[str, ...]


OWNED: dict[str, OwnedShape | None] = {}


def profile_key(table: str, column: str) -> str:
    return f"{table}{KEY_SEPARATOR}{column}"


def register_profile_table(table: str, node_column: str) -> None:
    EXPLICIT_NODE_COLUMNS[table] = node_column
    SHAPES.pop(table, None)


def table_name(mapper: Mapper[Any]) -> str:
    return str(getattr(mapper.class_, "__tablename__", ""))


def _auto_node_column(mapper: Mapper[Any]) -> str | None:
    keys = list(mapper.primary_key)
    if len(keys) != 1:
        return None
    column = keys[0]
    if any(foreign.column.table.name == ENTITY_TABLE for foreign in column.foreign_keys):
        return mapper.get_property_by_column(column).key
    return None


def _shape(mapper: Mapper[Any]) -> ProfileShape | None:
    table = table_name(mapper)
    if table in SHAPES:
        return SHAPES[table]
    shape: ProfileShape | None = None
    if table not in UNGUARDED_TABLES:
        node_column = EXPLICIT_NODE_COLUMNS.get(table) or _auto_node_column(mapper)
        if node_column is not None:
            columns = tuple(attribute.key for attribute in mapper.column_attrs if attribute.key not in {node_column, LOCK_COLUMN})
            shape = ProfileShape(table, node_column, columns, LOCK_COLUMN in mapper.column_attrs)
    SHAPES[table] = shape
    return shape


def shape_of_table(table: str) -> ProfileShape | None:
    for mapper in Base.registry.mappers:
        if table_name(mapper) == table:
            return _shape(mapper)
    return None


def profile_mapper(table: str) -> Mapper[Any] | None:
    return next((mapper for mapper in Base.registry.mappers if table_name(mapper) == table), None)


def owned_shape(mapper: Mapper[Any]) -> OwnedShape | None:
    table = table_name(mapper)
    if table in OWNED:
        return OWNED[table]
    owners = tuple(
        mapper.get_property_by_column(column).key
        for column in mapper.local_table.columns
        if any(foreign.column.table.name in NODE_TABLES for foreign in column.foreign_keys)
    )
    keys = {mapper.get_property_by_column(column).key for column in mapper.primary_key}
    columns = tuple(attribute.key for attribute in mapper.column_attrs if attribute.key not in keys and attribute.key != LOCK_COLUMN)
    shape = OwnedShape(table, owners, columns) if owners and table not in UNGUARDED_TABLES else None
    OWNED[table] = shape
    return shape


def owner_ids(row: object, shape: OwnedShape) -> list[int]:
    found: list[int] = []
    for key in shape.owners:
        history = get_history(row, key)
        value = history.deleted[0] if history.deleted else getattr(row, key)
        if isinstance(value, int):
            found.append(value)
    return found


def held_columns(row: object) -> frozenset[str]:
    value = getattr(row, LOCK_COLUMN, None)
    return frozenset(item for item in value if isinstance(item, str)) if isinstance(value, list | tuple | set | frozenset) else frozenset()


def standing_locks(row: object) -> frozenset[str]:
    state = instance_state(row)
    if LOCK_COLUMN not in state.mapper.column_attrs:
        return frozenset()
    if LOCK_COLUMN not in state.committed_state:
        return held_columns(row)
    history = get_history(row, LOCK_COLUMN)
    if not history.has_changes():
        return held_columns(row)
    before = history.deleted[0] if history.deleted else None
    return frozenset(item for item in before if isinstance(item, str)) if isinstance(before, list | tuple | set | frozenset) else frozenset()


def profile_held(row: object, column: str) -> bool:
    shape = _shape(object_mapper(row))
    if shape is None:
        return False
    if column in held_columns(row):
        return True
    return write_blocked(int(getattr(row, shape.node_column)), profile_key(shape.table, column))


def column_frozen(row: object, column: str) -> bool:
    if column in held_columns(row):
        return True
    mapper = object_mapper(row)
    shape = _shape(mapper)
    if shape is not None:
        node_id = getattr(row, shape.node_column)
        return node_id is not None and write_blocked(int(node_id), profile_key(shape.table, column))
    owned = owned_shape(mapper)
    return owned is not None and any(write_blocked(node_id, profile_key(owned.table, column)) for node_id in owner_ids(row, owned))


HOLDER_COLUMNS: dict[str, str] = {}


def register_holder_column(table: str, column: str) -> None:
    HOLDER_COLUMNS[table] = column


def holder_ended(row: object, shape: OwnedShape) -> bool:
    column = HOLDER_COLUMNS.get(shape.table)
    holder = getattr(row, column, None) if column is not None else None
    return isinstance(holder, int) and still_ended(row, holder)


def restore_owned(row: object) -> list[str]:
    state = instance_state(row)
    shape = owned_shape(state.mapper)
    if shape is None or state.pending:
        return []
    ended = holder_ended(row, shape)
    if guard_idle() and not standing_locks(row) and not ended:
        return []
    changed = [column for column in shape.columns if column in state.committed_state]
    if not changed:
        return []
    owners: list[int] | None = None
    held = standing_locks(row)
    guard = ended_guard()
    restored: list[str] = []
    for column in changed:
        key = profile_key(shape.table, column)
        lapsed = ended and guard is not None and key not in guard.lasting
        if column not in held and not lapsed:
            owners = owner_ids(row, shape) if owners is None else owners
            if not any(write_blocked(node_id, key) for node_id in owners):
                continue
        history = get_history(row, column)
        if history.deleted and history.has_changes():
            set_committed_value(row, column, history.deleted[0])
            restored.append(column)
            if lapsed and guard is not None:
                guard.restored.append(key)
    return restored


def still_ended(row: object, node_id: int) -> bool:
    guard = ended_guard()
    if guard is None or node_id not in guard.ended:
        return False
    session = object_session(row)
    kind = entity_class()
    entity = session.identity_map.get(identity_key(kind, node_id)) if session is not None else None
    return not isinstance(entity, kind) or entity.status in ENDED_STATUSES


@cache
def entity_class() -> type[Any]:
    return next(mapper.class_ for mapper in Base.registry.mappers if getattr(mapper.class_, "__tablename__", None) == ENTITY_TABLE)


def restore_held(row: object) -> list[str]:
    state = instance_state(row)
    shape = _shape(state.mapper)
    if shape is None or state.pending:
        return restore_owned(row)
    node_id = getattr(row, shape.node_column)
    ended = node_id is not None and still_ended(row, int(node_id))
    if guard_idle() and not standing_locks(row) and not ended:
        return []
    changed = [column for column in shape.columns if column in state.committed_state]
    if not changed or node_id is None:
        return []
    held = standing_locks(row)
    guard = ended_guard()
    restored: list[str] = []
    for column in changed:
        key = profile_key(shape.table, column)
        lapsed = ended and guard is not None and key not in guard.lasting
        if column not in held and not lapsed and not write_blocked(int(node_id), key):
            continue
        history = get_history(row, column)
        if history.deleted and history.has_changes():
            set_committed_value(row, column, history.deleted[0])
            restored.append(column)
            if lapsed and guard is not None:
                guard.restored.append(key)
    return restored


@event.listens_for(Session, "before_flush")
def hold_profile_columns(session: Session, flush_context: UOWTransaction, instances: object) -> None:
    if WRITE_GUARD.get() is None and ended_guard() is None:
        return
    restored = RESTORED.get()
    for state in list(session.identity_map._modified):
        if state not in session._deleted:
            columns = restore_held(state.obj())
            if restored is not None:
                restored.extend(profile_key(table_name(state.mapper), column) for column in columns)


@dataclass(frozen=True)
class EndedShape:
    table: str
    columns: tuple[tuple[str, ColumnRule], ...]
    relation: bool


ENDED_SHAPES: dict[str, EndedShape | None] = {}
RECORD_TABLES = frozenset({"incident_participants"})
RELATION_TABLE = re.compile(r"(_ties|_members|_memberships|_links|_relations|_adherents|_supporters|_seats|_guests|_parties)$")
WATCHED_RULES = frozenset({EndedRule.LIVING, EndedRule.KEEP, EndedRule.BY_ROW})


def ended_shape(mapper: Mapper[Any]) -> EndedShape | None:
    table = table_name(mapper)
    if table in ENDED_SHAPES:
        return ENDED_SHAPES[table]
    keys = list(mapper.primary_key)
    sole = keys[0].name if len(keys) == 1 and any(foreign.column.table.name in NODE_TABLES for foreign in keys[0].foreign_keys) else None
    found: list[tuple[str, ColumnRule]] = []
    for column in mapper.local_table.columns:
        if not any(foreign.column.table.name in NODE_TABLES for foreign in column.foreign_keys):
            continue
        rule = column_rule(table, column.name, primary=column.name == sole)
        if rule is not None and rule.rule in WATCHED_RULES:
            found.append((mapper.get_property_by_column(column).key, rule))
    relation = table not in RECORD_TABLES and (len(keys) > 1 or RELATION_TABLE.search(table) is not None)
    shape = EndedShape(table, tuple(found), relation=relation) if found else None
    ENDED_SHAPES[table] = shape
    return shape


def row_living(table: str, row: Any, key: str) -> bool:
    if table == "incident_participants":
        return ROLE_RULES[IncidentRole(row.role)] is EndedRule.LIVING
    if table == "gathering_guests":
        return GUEST_RULES[GuestRole(row.role)] is EndedRule.LIVING
    if table == "bonds":
        return bond_end_rule(BondKind(row.kind), key) is EndedRule.LIVING and row.state is BondState.ACTIVE
    return key != ""


def names_ended(row: object, value: object, guard: EndedGuard) -> bool:
    return isinstance(value, int) and value in guard.ended and still_ended(row, value)


def new_row_refused(row: object, shape: EndedShape, guard: EndedGuard) -> str | None:
    for key, rule in shape.columns:
        if rule.rule is EndedRule.BY_ROW and not row_living(shape.table, row, key):
            continue
        if names_ended(row, getattr(row, key), guard):
            return f"{shape.table}.{key}"
    return None


def before_of(row: object, key: str) -> object:
    history = get_history(row, key)
    return history.deleted[0] if history.deleted else getattr(row, key)


def changed_row_refused(row: object, shape: EndedShape, guard: EndedGuard) -> list[str]:
    state = instance_state(row)
    changed = [key for key in state.committed_state if key in state.mapper.column_attrs]
    if not changed:
        return []
    refused: list[str] = []
    frozen = False
    for key, rule in shape.columns:
        living = rule.rule is not EndedRule.BY_ROW or row_living(shape.table, row, key)
        if not living:
            continue
        now = getattr(row, key)
        if key in changed and names_ended(row, now, guard) and not names_ended(row, before_of(row, key), guard):
            set_committed_value(row, key, before_of(row, key))
            refused.append(f"{shape.table}.{key}")
            continue
        if shape.relation and rule.rule is not EndedRule.KEEP and names_ended(row, now, guard):
            frozen = True
    if frozen:
        for key in changed:
            if key in END_COLUMNS or key == LOCK_COLUMN:
                continue
            history = get_history(row, key)
            if history.has_changes():
                set_committed_value(row, key, history.deleted[0] if history.deleted else None)
                refused.append(f"{shape.table}.{key}")
    return refused


@event.listens_for(Session, "before_flush")
def keep_the_ended(session: Session, flush_context: UOWTransaction, instances: object) -> None:
    guard = ended_guard()
    if guard is None or not guard.ended:
        return
    for row in list(session.new):
        shape = ended_shape(object_mapper(row))
        what = new_row_refused(row, shape, guard) if shape is not None else None
        if what is not None:
            session.expunge(row)
            refuse_ended(guard, f"insert {what}")
    for state in list(session.identity_map._modified):
        row = state.obj()
        if row is None or state.pending or row in session.deleted:
            continue
        shape = ended_shape(state.mapper)
        if shape is not None:
            for what in changed_row_refused(row, shape, guard):
                refuse_ended(guard, f"update {what}")
