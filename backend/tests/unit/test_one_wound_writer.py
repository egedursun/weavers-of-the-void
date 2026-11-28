import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
WOUND_WRITER = SOURCE / "engine" / "lifecycle" / "wounds.py"
WOUND_TABLE = SOURCE / "db" / "tables" / "body.py"


def makers_of(name: str) -> list[str]:
    found = []
    for path in sorted(SOURCE.rglob("*.py")):
        if path in (WOUND_WRITER, WOUND_TABLE):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name:
                found.append(f"{path.relative_to(SOURCE)}:{node.lineno}")
    return found


def test_every_wound_is_made_where_a_part_already_wholly_lost_is_spared() -> None:
    assert makers_of("InjuryRow") == []
