import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
WHOLE_ONLY = frozenset({"engine/structures/upkeep.py", "engine/lore/blueprints.py", "engine/environment/works.py"})


def test_a_damaged_structure_that_still_stands_keeps_working_wherever_structures_are_used() -> None:
    users = set()
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(isinstance(node, ast.Name) and node.id == "WHOLE_STATES" for node in ast.walk(tree)):
            users.add(path.relative_to(SOURCE).as_posix())
    assert users - {"catalog/life/domain.py"} <= WHOLE_ONLY
