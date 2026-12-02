import ast
import importlib
import pkgutil
from pathlib import Path

from aerona.db import tables
from aerona.db.base import Base

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
PLACE_WORDS = ("town", "member", "settlement", "community", "city", "home", "seat", "place", "location")


def people_keyed() -> frozenset[str]:
    for module in pkgutil.iter_modules(tables.__path__):
        importlib.import_module(f"{tables.__name__}.{module.name}")
    return frozenset(mapper.class_.__name__ for mapper in Base.registry.mappers if [column.name for column in mapper.primary_key] == ["people_entity_id"])


def checked_for_people(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.IfExp | ast.If) and "PEOPLE" in ast.unparse(node.test):
            return True
    return False


def place_reads(text: str, keyed: frozenset[str]) -> list[int]:
    tree = ast.parse(text)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and len(node.args) == 2):
            continue
        row, key = node.args
        placed = isinstance(row, ast.Name) and row.id in keyed and any(word in ast.unparse(key).lower() for word in PLACE_WORDS)
        if placed and not checked_for_people(node, parents):
            found.append(node.lineno)
    return found


def test_a_row_kept_per_people_is_never_read_by_the_id_of_a_place() -> None:
    keyed = people_keyed()
    found = [f"{path.relative_to(SOURCE)}:{line}" for path in sorted(SOURCE.rglob("*.py")) for line in place_reads(path.read_text(encoding="utf-8"), keyed)]
    assert found == []


def test_a_read_by_a_place_id_is_flagged() -> None:
    text = "async def f(session, town):\n    return await session.get(PeopleCultureRow, town.id)\n"
    assert place_reads(text, frozenset({"PeopleCultureRow"})) == [2]
