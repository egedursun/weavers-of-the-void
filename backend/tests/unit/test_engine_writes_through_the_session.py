import ast
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "src" / "aerona" / "engine"


def raw_connections() -> list[str]:
    found = []
    for path in sorted(ENGINE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "connection":
                found.append(f"{path.relative_to(ENGINE)}:{node.lineno}")
    return found


def test_engine_code_writes_through_the_session_so_every_kept_read_sees_it() -> None:
    assert raw_connections() == []
