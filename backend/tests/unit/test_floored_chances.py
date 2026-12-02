import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]

SOURCE = """
def slips(rng, table, truth):
    return rng.chance(table.accident * (PERCENT - truth.strength) // PERCENT)


def caught(rng, table, town):
    odds = town.crime * table.offence // PERCENT
    return rng.chance(odds)


def kept(rng, table, truth):
    half = PERCENT // 2
    return rng.chance(table.accident * (PERCENT - truth.strength) / PERCENT) or rng.chance(half)
"""


def checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_floored_chances", REPOSITORY_ROOT / "scripts" / "check_floored_chances.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_floored_chances"] = module
    spec.loader.exec_module(module)
    return module


def test_a_scaled_chance_cut_by_floor_division_is_flagged() -> None:
    assert [item.line for item in checker().floored({Path("module.py"): SOURCE})] == [3, 7]


def test_the_engine_never_cuts_a_scaled_chance_to_nothing() -> None:
    module = checker()
    assert module.floored({path: path.read_text(encoding="utf-8") for path in sorted(module.SOURCE.rglob("*.py"))}) == []
