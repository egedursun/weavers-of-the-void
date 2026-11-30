import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "backend" / "src" / "aerona" / "engine"
SCALED = {"life_years"}


def reads_age(node: ast.AST) -> bool:
    for item in ast.walk(node):
        if isinstance(item, ast.Call) and getattr(item.func, "id", "") in {"stat", "stat_or"}:
            if any(isinstance(arg, ast.Constant) and arg.value == "age" for arg in item.args) or any(
                isinstance(arg, ast.Name) and arg.id == "AGE_KEY" for arg in item.args
            ):
                return True
    return False


def raw_age_rule(node: ast.AST) -> bool:
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") in SCALED:
        return False
    return any(isinstance(item, ast.Attribute) and item.attr.endswith("_age") and item.attr not in {"default_hero_age"} for item in ast.walk(node)) and not any(
        isinstance(item, ast.Call) and getattr(item.func, "id", "") in SCALED for item in ast.walk(node)
    )


def problems(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Compare):
            continue
        sides = [node.left, *node.comparators]
        if any(reads_age(side) for side in sides) and any(raw_age_rule(side) for side in sides if not reads_age(side)):
            found.append(f"{path.relative_to(ROOT)}:{node.lineno}: a mortal's age is held against an age in human years; scale it with life_years")
    return found


def main() -> int:
    found = [line for path in sorted(ENGINE.rglob("*.py")) for line in problems(path)]
    for line in found:
        print(line)
    print(f"ages held against human years: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
