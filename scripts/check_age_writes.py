import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "backend" / "src" / "aerona"
STAGE_KEEPERS = {"age_to", "grow_into_stage", "refresh_life"}


def writes_age(call: ast.Call) -> bool:
    name = call.func.id if isinstance(call.func, ast.Name) else call.func.attr if isinstance(call.func, ast.Attribute) else ""
    return name == "set_stats" and any(keyword.arg == "age" for keyword in call.keywords)


def called(function: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            found.add(node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else "")
    return found


def problems(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef) or function.name == "age_to":
            continue
        if called(function) & STAGE_KEEPERS:
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.Call) and writes_age(node):
                found.append(f"{path.relative_to(ROOT)}:{node.lineno}: {function.name} sets an age without its life stage; use age_to from engine/mortal/life.py")
    return found


def main() -> int:
    found = [line for path in sorted(SOURCE.rglob("*.py")) for line in problems(path)]
    for line in found:
        print(line)
    print(f"age writes without a stage: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
