import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "backend" / "src" / "aerona" / "engine"


def population_writes(function: ast.AST) -> list[tuple[str, bool, int]]:
    found: list[tuple[str, bool, int]] = []
    for node in ast.walk(function):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
        if name != "set_stats":
            continue
        for keyword in node.keywords:
            if keyword.arg == "population":
                adds = any(isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Add) for inner in ast.walk(keyword.value))
                found.append((ast.unparse(node.args[0]), adds, node.lineno))
    return found


def calls(function: ast.AST, wanted: str) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name == wanted:
                return True
    return False


def problems(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        writes = population_writes(function)
        targets = {target for target, _, _ in writes}
        adding = [(target, line) for target, adds, line in writes if adds]
        if len(targets) >= 2 and adding and not calls(function, "take_in"):
            found.append(
                f"{path.relative_to(ROOT)}:{adding[0][1]}: {function.name} moves people from one community into {adding[0][0]} "
                "without counting them as its foreigners; call take_in from engine/demography/foreigners.py"
            )
    return found


def main() -> int:
    found = [line for path in sorted(ENGINE.rglob("*.py")) for line in problems(path)]
    for line in found:
        print(line)
    print(f"people moved without their origin: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
