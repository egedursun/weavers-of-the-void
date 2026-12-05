import ast
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ended_status", REPOSITORY_ROOT / "scripts" / "check_ended_status.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ended_status"] = module
    spec.loader.exec_module(module)
    return module


def test_an_ending_set_by_hand_is_caught() -> None:
    code = (
        "avatar.status = EntityStatus.DESTROYED\nroute.entity.status = EntityStatus.DEAD if gone else EntityStatus.CANON\nrow.status = OutbreakStatus.ENDED\n"
    )
    assert [item.line for item in checker().endings(Path("step.py"), ast.parse(code))] == [1, 2]


def test_no_code_ends_an_entity_by_hand() -> None:
    assert checker().main() == 0
