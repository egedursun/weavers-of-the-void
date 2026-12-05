import ast
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "backend" / "src" / "aerona"
KEEPER = PACKAGE / "db" / "repositories" / "entities.py"
ENDED = frozenset({"DEAD", "DESTROYED"})


@dataclass(frozen=True)
class Ending:
    path: Path
    line: int


def names_ended(value: ast.expr) -> bool:
    return any(
        isinstance(node, ast.Attribute)
        and node.attr in ENDED
        and isinstance(node.value, ast.Name)
        and node.value.id == "EntityStatus"
        for node in ast.walk(value)
    )


def endings(path: Path, tree: ast.AST) -> list[Ending]:
    found: list[Ending] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and names_ended(node.value):
            found.extend(
                Ending(path, node.lineno)
                for target in node.targets
                if isinstance(target, ast.Attribute) and target.attr == "status"
            )
    return found


def main() -> int:
    found = [
        ending
        for path in sorted(PACKAGE.rglob("*.py"))
        if path != KEEPER and "alembic" not in path.parts
        for ending in endings(path, ast.parse(path.read_text(encoding="utf-8")))
    ]
    for item in found:
        print(
            f"{item.path.relative_to(ROOT)}:{item.line}: sets an entity's status to an ended value by hand; end it through EntityRepository.set_status, which settles what it held and tells the ended guard"
        )
    print(f"hand-set endings: {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
