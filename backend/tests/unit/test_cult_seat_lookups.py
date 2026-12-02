import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
SCANNED = ("engine", "agents", "services")


def names_in(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for inner in ast.walk(node):
        if isinstance(inner, ast.Attribute):
            found.add(inner.attr)
        elif isinstance(inner, ast.Name):
            found.add(inner.id)
    return found


def cult_by_membership_target(function: ast.AsyncFunctionDef | ast.FunctionDef) -> bool:
    asks_members = False
    for inner in ast.walk(function):
        if isinstance(inner, ast.Call) and getattr(inner.func, "id", getattr(inner.func, "attr", "")) == "active_bonds":
            keywords = {keyword.arg for keyword in inner.keywords}
            if "MEMBER_OF" in names_in(inner) and "targets" in keywords and "sources" not in keywords:
                asks_members = True
    if not asks_members:
        return False
    return any(isinstance(inner, ast.Compare) and "CULT" in names_in(inner) and "entity_type" in names_in(inner) for inner in ast.walk(function))


def offenders() -> list[str]:
    found: list[str] = []
    for folder in SCANNED:
        for path in sorted((SOURCE / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and cult_by_membership_target(node):
                    found.append(f"{path.relative_to(SOURCE)}:{node.lineno} {node.name}")
    return found


def test_no_code_finds_the_cults_of_a_place_through_membership_bonds_aimed_at_it() -> None:
    assert offenders() == [], "a cult sits in its town by location and an INSIDE bond; find it with cults_at from engine/primitives/faith.py"
