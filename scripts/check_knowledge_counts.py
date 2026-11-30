import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "backend" / "src" / "aerona"
COUNTERS = {"count", "sum", "len"}
LEVEL_NAMES = {"HolderLevelRow", "branches", "levels_of", "holder_levels", "KnowledgeBook", "knows_branch"}


def names(function: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
    return found


READERS = {"active_bonds", "where", "outgoing", "incoming", "select", "load"}


def reads_knows(function: ast.AST) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name in READERS and any(isinstance(inner, ast.Attribute) and inner.attr == "KNOWS" for inner in ast.walk(node)):
                return True
    return False


def counts(function: ast.AST) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            if name in COUNTERS:
                return True
    return False


def problems(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        used = names(function)
        if not reads_knows(function) or not ({"KNOWLEDGE", "knowledge_ids", "knowledge_branch"} & used) or not counts(function):
            continue
        if used & LEVEL_NAMES:
            continue
        found.append(
            f"{path.relative_to(ROOT)}:{function.lineno}: {function.name} counts what a holder knows by its ties to knowledge records only; "
            "count the branches it holds (HolderLevelRow) as well"
        )
    return found


def main() -> int:
    found = [line for path in sorted(SOURCE.rglob("*.py")) for line in problems(path)]
    for line in found:
        print(line)
    print(f"knowledge counts without levels: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
