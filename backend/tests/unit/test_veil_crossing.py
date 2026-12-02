from aerona.db.tables.cosmography import DimensionRow
from aerona.domain.enums.cosmography import DimensionKind
from aerona.engine.cosmos.placement import PullTally
from aerona.rules.registry import Rules

LEAK = 15


def realm(veil: int) -> DimensionRow:
    return DimensionRow(dimension_kind=DimensionKind.FAR_REALM, veil=veil, stability=10, time_factor=1.0, magic=0, hostility=0, sanity_drain=0, leak=LEAK)


def crossing(veil: int) -> int:
    tally = PullTally()
    tally.dimension(Rules(), realm(veil), None)
    return tally.leak


def test_a_dimension_whose_veil_is_gone_bleeds_its_leak_into_its_worlds_and_a_whole_veil_holds_it_back() -> None:
    assert crossing(0) == LEAK
    assert 0 < crossing(50) < LEAK
    assert crossing(100) == 0
