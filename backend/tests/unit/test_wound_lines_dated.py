import ast
from pathlib import Path

from aerona.engine.lifecycle import wounds

WOUND_ROW_FUNCTIONS = ("body_plan_harm",)


def record_calls(function: ast.AsyncFunctionDef) -> list[ast.Call]:
    return [node for node in ast.walk(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "record"]


def test_every_line_told_of_a_wound_row_follows_its_cause_through_one_teller() -> None:
    tree = ast.parse(Path(wounds.__file__).read_text())
    functions = {node.name: node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)}
    direct = [f"{name}:{call.lineno}" for name in WOUND_ROW_FUNCTIONS for call in record_calls(functions[name])]
    teller = record_calls(functions["tell_wound"])
    assert direct == []
    assert teller and all(any(keyword.arg == "cause" for keyword in call.keywords) for call in teller)
