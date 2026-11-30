import re
from pathlib import Path

from aerona.catalog.life.domain import GONE_STATES, STANDING_STATES, UNFINISHED_STATES, WHOLE_STATES
from aerona.domain.enums.structure import ConstructionState

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
COMPLETE_ONLY = re.compile(r"(==|!=|\bis not\b|\bis\b)\s*ConstructionState\.COMPLETE\b|ConstructionState\.COMPLETE\s*(==|!=)")


def test_every_construction_state_is_standing_unfinished_or_gone_and_only_one_of_them() -> None:
    sets = (STANDING_STATES, UNFINISHED_STATES, GONE_STATES)
    placed = {state: [index for index, states in enumerate(sets) if state in states] for state in ConstructionState}
    assert {state: where for state, where in placed.items() if len(where) != 1} == {}


def test_a_restored_work_stands_and_is_whole() -> None:
    assert ConstructionState.RESTORED in STANDING_STATES and WHOLE_STATES <= STANDING_STATES


def test_no_query_takes_a_complete_work_for_the_only_whole_one() -> None:
    found = [
        f"{path.relative_to(SOURCE)}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if COMPLETE_ONLY.search(line)
    ]
    assert found == []
