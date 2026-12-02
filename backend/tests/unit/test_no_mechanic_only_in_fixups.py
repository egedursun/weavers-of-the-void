import ast
from collections import defaultdict
from functools import cache
from pathlib import Path

from aerona.db.base import Base

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
SKIPPED = ("db/tables", "db/alembic", "migration")


def fixup_only(node: ast.AsyncFunctionDef | ast.FunctionDef) -> bool:
    first = node.body[0] if node.body else None
    return isinstance(first, ast.If) and isinstance(first.test, ast.UnaryOp) and "fixup_due(" in ast.unparse(first.test)


def called(node: ast.AST) -> set[str]:
    names = set()
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            target = call.func
            names.add(target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else "")
    return names


@cache
def index() -> tuple[dict[str, set[str]], dict[str, bool], dict[str, set[str]]]:
    makers: dict[str, set[str]] = defaultdict(set)
    gated: dict[str, bool] = defaultdict(lambda: True)
    callers: dict[str, set[str]] = defaultdict(set)
    for path in SOURCE.rglob("*.py"):
        if any(part in str(path) for part in SKIPPED):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                gated[node.name] = gated[node.name] and fixup_only(node)
                for name in called(node):
                    callers[name].add(node.name)
                    makers[name].add(node.name)
    return makers, gated, callers


def stranded(name: str, seen: frozenset[str]) -> bool:
    _, gated, callers = index()
    users = callers.get(name, set()) - {name}
    return bool(users) and all(gated[user] or (user not in seen and stranded(user, seen | {name})) for user in users)


def test_no_table_is_made_only_by_a_one_time_fixup_that_a_new_universe_never_runs() -> None:
    makers, gated, _ = index()
    found = []
    for mapper in Base.registry.mappers:
        made_by = makers.get(mapper.class_.__name__, set())
        if made_by and all(gated[maker] or stranded(maker, frozenset()) for maker in made_by):
            found.append(mapper.local_table.name)
    assert sorted(found) == []
