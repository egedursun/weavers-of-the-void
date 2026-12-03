import ast
from pathlib import Path

from aerona.domain.enums.bond import DERIVED_BOND_KINDS, BondKind

ENGINE = Path(__file__).resolve().parents[2] / "src" / "aerona" / "engine"
MAKERS = frozenset({"connect", "BondDraft"})
MOVED_INTO_TABLES = frozenset({BondKind.SPY_NETWORK})


def lever_module(path: Path) -> bool:
    return "control" in path.stem.split("_")


def made_kinds(text: str) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
        if name not in MAKERS:
            continue
        for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
            if isinstance(argument, ast.Attribute) and isinstance(argument.value, ast.Name) and argument.value.id == "BondKind":
                found.add(argument.attr)
    return found


def test_every_kind_of_bond_is_made_by_the_engine_from_the_world_s_own_state() -> None:
    made = set().union(*(made_kinds(path.read_text(encoding="utf-8")) for path in sorted(ENGINE.rglob("*.py")) if not lever_module(path)))
    unmade = {kind for kind in BondKind if kind.name not in made} - DERIVED_BOND_KINDS - MOVED_INTO_TABLES
    assert unmade == set()


def test_a_bond_only_named_in_a_read_is_not_counted_as_made() -> None:
    assert made_kinds("select(BondRow).where(BondRow.kind == BondKind.FEARS)") == set()
    assert made_kinds("await connect(session, a, b, BondKind.FEARS, 1)") == {"FEARS"}
