from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy import ColumnElement, true
from sqlalchemy.orm import InstrumentedAttribute

WRITE_GUARD: ContextVar[Callable[[int, str], bool] | None] = ContextVar("write_guard", default=None)


@dataclass(frozen=True)
class HeldScope:
    only: int | None
    nodes: frozenset[int]
    inside: set[int] | None = None


HELD_SCOPE: ContextVar[HeldScope | None] = ContextVar("held_scope", default=None)


@dataclass(frozen=True)
class EndedGuard:
    ended: set[int]
    lasting: frozenset[str]
    restored: list[str]
    refused: list[str] = field(default_factory=list)


ENDED_GUARD: ContextVar[EndedGuard | None] = ContextVar("ended_guard", default=None)
CLOSING: ContextVar[bool] = ContextVar("closing_the_ended", default=False)
ENDED_REFUSALS: ContextVar[list[str] | None] = ContextVar("ended_refusals", default=None)
RESTORED: ContextVar[list[str] | None] = ContextVar("restored", default=None)


def ended_guard() -> EndedGuard | None:
    return None if CLOSING.get() else ENDED_GUARD.get()


@contextmanager
def closing_the_ended() -> Iterator[None]:
    token = CLOSING.set(True)
    try:
        yield
    finally:
        CLOSING.reset(token)


def note_ended(node_id: int, *, ended: bool) -> None:
    guard = ENDED_GUARD.get()
    if guard is None:
        return
    if ended:
        guard.ended.add(node_id)
    else:
        guard.ended.discard(node_id)


def refuse_ended(guard: EndedGuard, what: str) -> None:
    guard.refused.append(what)
    found = ENDED_REFUSALS.get()
    if found is not None:
        found.append(what)


BOND_DOWNGRADES: ContextVar[list[str] | None] = ContextVar("bond_downgrades", default=None)


@contextmanager
def chosen_bonds() -> Iterator[None]:
    token = BOND_DOWNGRADES.set(None)
    try:
        yield
    finally:
        BOND_DOWNGRADES.reset(token)


NodeColumn = ColumnElement[int] | InstrumentedAttribute[int] | InstrumentedAttribute[int | None]


def guard_idle() -> bool:
    guard = WRITE_GUARD.get()
    return guard is None or getattr(getattr(guard, "__self__", None), "blocks_nothing", False) is True


def write_blocked(node_id: int, key: str) -> bool:
    guard = WRITE_GUARD.get()
    return guard is not None and guard(node_id, key)


def held(*node_ids: int | None) -> bool:
    scope = HELD_SCOPE.get()
    if scope is None:
        return False
    if scope.inside is not None:
        return any(node_id is not None and node_id not in scope.inside for node_id in node_ids)
    return any(node_id is not None and (node_id != scope.only if scope.only is not None else node_id in scope.nodes) for node_id in node_ids)


def free_rows(column: NodeColumn) -> ColumnElement[bool]:
    scope = HELD_SCOPE.get()
    if scope is None:
        return true()
    if scope.inside is not None:
        return column.in_(sorted(scope.inside))
    if scope.only is not None:
        return column == scope.only
    return column.notin_(sorted(scope.nodes)) if scope.nodes else true()


class Identified(Protocol):
    id: int


def unheld[T: Identified](rows: Iterable[T]) -> list[T]:
    return [row for row in rows if not held(row.id)]
