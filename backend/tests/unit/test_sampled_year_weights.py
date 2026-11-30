import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"


def rolls_per_sampled_year(function: ast.AST) -> bool:
    for loop in ast.walk(function):
        if not isinstance(loop, ast.For):
            continue
        if not any(isinstance(item, ast.Call) and getattr(item.func, "id", None) in {"world_years", "fire_years"} for item in ast.walk(loop.iter)):
            continue
        if any(isinstance(item, ast.Attribute) and item.attr == "chance" for item in ast.walk(loop)):
            return True
    return False


def weighs_its_years(function: ast.AST) -> bool:
    return any(isinstance(item, ast.Attribute) and item.attr == "weight" for item in ast.walk(function))


def test_every_chance_rolled_per_sampled_year_is_weighted_by_the_years_it_stands_for() -> None:
    unweighted: list[str] = []
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and rolls_per_sampled_year(node) and not weighs_its_years(node):
                unweighted.append(f"{path.relative_to(SOURCE)}:{node.lineno} {node.name}")
    assert unweighted == []
