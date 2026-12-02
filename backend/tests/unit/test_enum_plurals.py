import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "aerona"
BARE_PLURAL = re.compile(r"\)\}s\b")


def test_a_spoken_word_is_made_plural_through_the_grammar_not_by_a_bare_s() -> None:
    found = [
        f"{path.relative_to(SOURCE)}:{number}"
        for path in sorted(SOURCE.rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if BARE_PLURAL.search(line)
    ]
    assert found == []
