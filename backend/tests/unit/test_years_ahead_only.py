from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
HOME = SOURCE / "engine" / "mortal" / "life.py"


def test_the_years_a_mortal_has_lived_into_the_epoch_are_counted_from_when_it_appeared() -> None:
    found = sorted(str(path.relative_to(SOURCE)) for path in SOURCE.rglob("*.py") if path != HOME and "years_to_step" in path.read_text(encoding="utf-8"))
    assert found == []
