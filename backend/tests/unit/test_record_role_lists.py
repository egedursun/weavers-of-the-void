import ast
from pathlib import Path

from aerona.catalog.incident_kinds.registry import INCIDENT_KINDS

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
RECORDERS = frozenset({"record", "record_incident"})
LISTERS = frozenset({"list", "sorted"})


def listed(value: ast.expr) -> bool:
    return isinstance(value, ast.List | ast.ListComp | ast.Tuple) or (isinstance(value, ast.Call) and getattr(value.func, "id", "") in LISTERS)


def role_dicts(function: ast.AST) -> dict[str, ast.Dict]:
    found: dict[str, ast.Dict] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Dict):
            found[node.targets[0].id] = node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and isinstance(node.value, ast.Dict):
            found[node.target.id] = node.value
    return found


def single_roles_given_lists(path: Path) -> list[str]:
    found: list[str] = []
    for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        named = role_dicts(function)
        for node in ast.walk(function):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            kind = node.args[1]
            if name not in RECORDERS or not isinstance(kind, ast.Constant) or not isinstance(kind.value, str) or kind.value not in INCIDENT_KINDS:
                continue
            roles = next((keyword.value for keyword in node.keywords if keyword.arg == "roles"), None)
            if isinstance(roles, ast.Name):
                roles = named.get(roles.id)
            if not isinstance(roles, ast.Dict):
                continue
            for key, value in zip(roles.keys, roles.values, strict=True):
                role = getattr(key, "attr", None)
                spec = next((item for item in INCIDENT_KINDS[kind.value].roles if item.role.name == role), None)
                if listed(value) and spec is not None and not spec.many:
                    found.append(f"{path.relative_to(SOURCE)}:{node.lineno} {kind.value} {role}")
    return found


def test_a_role_given_several_nodes_is_declared_as_many() -> None:
    assert [line for path in sorted(SOURCE.rglob("*.py")) for line in single_roles_given_lists(path)] == []
