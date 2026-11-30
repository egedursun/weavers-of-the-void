import re
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "src" / "aerona" / "engine"
ENDED_NOW = re.compile(r"end_epoch == ctx\.epoch(?! -)(?=[\s,)])")


def test_no_engine_step_reads_what_ended_this_epoch_before_the_epoch_is_over() -> None:
    found = [
        f"{path.relative_to(ENGINE)}:{number}"
        for path in sorted(ENGINE.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if ENDED_NOW.search(line)
    ]
    assert found == []


def test_the_pattern_catches_a_read_of_this_epochs_ends_and_spares_the_last_epochs() -> None:
    assert ENDED_NOW.search("select(EntityRow).where(EntityRow.end_epoch == ctx.epoch)")
    assert ENDED_NOW.search("EntityRow.end_epoch == ctx.epoch,")
    assert not ENDED_NOW.search("EntityRow.end_epoch == ctx.epoch - 1,")
