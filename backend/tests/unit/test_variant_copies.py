import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
VARIANT_ROWS = {"SkillRow": "skill", "TraitRow": "trait"}


def dropped_variants(text: str) -> list[int]:
    found: list[int] = []
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id not in VARIANT_ROWS:
            continue
        key = VARIANT_ROWS[node.func.id]
        copied = any(keyword.arg == key and isinstance(keyword.value, ast.Attribute) and keyword.value.attr == key for keyword in node.keywords)
        if copied and all(keyword.arg != "variant_id" for keyword in node.keywords):
            found.append(node.lineno)
    return found


def test_a_skill_or_trait_copied_from_another_keeps_its_variant() -> None:
    misses = [f"{path.relative_to(SOURCE)}:{line}" for path in sorted(SOURCE.rglob("*.py")) for line in dropped_variants(path.read_text(encoding="utf-8"))]
    assert misses == []


def test_a_copy_that_drops_its_variant_is_caught() -> None:
    assert dropped_variants("SkillRow(holder_node_id=1, skill=old.skill, level=2)") == [1]
    assert dropped_variants("SkillRow(holder_node_id=1, skill=old.skill, variant_id=old.variant_id)") == []
    assert dropped_variants("SkillRow(holder_node_id=1, skill=SkillKind.FARMING)") == []
