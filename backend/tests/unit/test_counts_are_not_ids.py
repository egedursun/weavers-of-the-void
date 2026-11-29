import ast
from pathlib import Path

import aerona

COUNTERS = frozenset({"several", "agree", "plural"})


def counted_ids(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else None
        first = node.args[0]
        named = first.attr if isinstance(first, ast.Attribute) else first.id if isinstance(first, ast.Name) else None
        if name in COUNTERS and named is not None and (named == "id" or named.endswith("_id")):
            found.append(f"{path}:{node.lineno}")
    return found


def test_no_id_is_counted_as_a_number_of_things() -> None:
    root = Path(aerona.__file__).parent
    assert [hit for path in sorted(root.rglob("*.py")) for hit in counted_ids(path)] == []
