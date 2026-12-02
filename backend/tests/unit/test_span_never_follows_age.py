import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"


def reads_age(node: ast.AST) -> bool:
    return any(isinstance(inner, ast.Constant) and inner.value == "age" for inner in ast.walk(node))


def raised_spans(text: str) -> list[int]:
    found = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            value = keyword.value
            floored = isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "max" and any(reads_age(arg) for arg in value.args)
            if keyword.arg == "lifespan" and floored:
                found.append(node.lineno)
    return found


def test_no_span_is_floored_at_an_age_so_it_follows_the_age_up() -> None:
    found = [f"{path.relative_to(SOURCE)}:{line}" for path in sorted(SOURCE.rglob("*.py")) for line in raised_spans(path.read_text(encoding="utf-8"))]
    assert found == []


def test_a_span_floored_at_an_age_is_flagged() -> None:
    assert raised_spans('set_stats(bearer, lifespan=max(stat_or(bearer, "age", 0), span - cost))\n') == [1]
