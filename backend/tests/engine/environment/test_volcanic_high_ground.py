from aerona.db.tables.environment import RegionEnvironmentRow
from aerona.domain.enums.environment import SoilKind, TerrainKind
from aerona.engine.environment.geomorph import is_volcanic


def test_high_ground_of_a_restless_world_is_volcanic_and_of_a_quiet_one_is_not() -> None:
    peaks = RegionEnvironmentRow(dominant_terrain=TerrainKind.MOUNTAINS, soil=SoilKind.LOAM)
    fen = RegionEnvironmentRow(dominant_terrain=TerrainKind.MARSH, soil=SoilKind.LOAM)
    assert is_volcanic(peaks, None, restless=True)
    assert not is_volcanic(peaks, None, restless=False)
    assert not is_volcanic(fen, None, restless=True)
