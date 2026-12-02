import ast
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "backend" / "src" / "aerona"
ROLLS = frozenset({"chance"})


@dataclass(frozen=True)
class Floored:
    path: Path
    line: int
    text: str


def scaled(node: ast.AST) -> bool:
    return any(isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Mult) for inner in ast.walk(node))


def floors(node: ast.AST) -> bool:
    return any(isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.FloorDiv) and scaled(inner.left) for inner in ast.walk(node))


def rolled(node: ast.AST) -> ast.AST | None:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or node.func.attr not in ROLLS or len(node.args) != 1:
        return None
    return node.args[0]


def floored_names(function: ast.AST) -> dict[str, int]:
    found: dict[str, int] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and floors(node.value):
            found[node.targets[0].id] = node.lineno
    return found


def floored(files: dict[Path, str]) -> list[Floored]:
    found: list[Floored] = []
    for path, text in files.items():
        for function in ast.walk(ast.parse(text)):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            names = floored_names(function)
            for node in ast.walk(function):
                argument = rolled(node)
                if argument is None:
                    continue
                if floors(argument):
                    found.append(Floored(path, node.lineno, ast.unparse(argument)))
                elif isinstance(argument, ast.Name) and argument.id in names:
                    found.append(Floored(path, names[argument.id], ast.unparse(argument)))
    return sorted(set(found), key=lambda item: (item.path, item.line))


def main() -> int:
    found = floored({path: path.read_text(encoding="utf-8") for path in sorted(SOURCE.rglob("*.py"))})
    for item in found:
        print(f"{item.path.relative_to(ROOT)}:{item.line}: the chance {item.text} is a scaled share cut by floor division, so a small chance falls to nothing; a chance is a float, so divide with /")
    print(f"floored chances: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
