import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCOPES = (ROOT / "backend" / "src" / "aerona" / "engine", ROOT / "backend" / "src" / "aerona" / "agents")
SYMMETRIC = {"TRADES_WITH", "ALLY"}


def kinds_in(node: ast.AST) -> set[str]:
    return {item.attr for item in ast.walk(node) if isinstance(item, ast.Attribute) and item.attr in SYMMETRIC}


def sides(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for item in ast.walk(node):
        if isinstance(item, ast.keyword) and item.arg in {"sources", "targets"}:
            found.add(item.arg)
        if isinstance(item, ast.Attribute) and item.attr in {"source_node_id", "target_node_id"}:
            found.add("sources" if item.attr == "source_node_id" else "targets")
    return found


def problems(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        reads: list[tuple[int, set[str]]] = []
        for call in ast.walk(function):
            if not isinstance(call, ast.Call):
                continue
            name = call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id if isinstance(call.func, ast.Name) else ""
            if name in {"active_bonds", "where"} and kinds_in(call):
                reads.append((call.lineno, sides(call)))
        seen = set().union(*(found_sides for _, found_sides in reads)) if reads else set()
        for line, found_sides in reads:
            if found_sides and seen in ({"sources"}, {"targets"}):
                found.append(f"{path.relative_to(ROOT)}:{line}: a trade or alliance tie is read from one end only in {function.name}; read both ends or use partners_of")
                break
    return found


def main() -> int:
    found = [line for scope in SCOPES for path in sorted(scope.rglob("*.py")) for line in problems(path)]
    for line in found:
        print(line)
    print(f"one-sided ties: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
