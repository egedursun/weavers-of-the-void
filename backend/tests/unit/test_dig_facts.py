import ast
from pathlib import Path

from aerona.catalog.incident_kinds.registry import INCIDENT_KINDS
from aerona.domain.enums.site import ExcavationStage

DIGS = Path(__file__).resolve().parents[2] / "src" / "aerona" / "engine" / "sites" / "digs.py"


def told_keys() -> set[str]:
    tree = ast.parse(DIGS.read_text())
    keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and (node.name == "unearth" or node.name.startswith("suffer")):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Dict):
                    keys |= {key.value for key in inner.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)}
    return keys


def test_every_fact_a_dig_stage_can_tell_is_declared_on_every_stage_kind() -> None:
    keys = told_keys()
    assert keys
    for stage in ExcavationStage:
        declared = {fact.key for fact in INCIDENT_KINDS[f"excavation.{stage.value}"].facts}
        assert keys <= declared, f"excavation.{stage.value} lacks {sorted(keys - declared)}"
