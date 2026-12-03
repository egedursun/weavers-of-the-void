import pytest

from aerona.catalog.afterlife_leanings import AFTERLIFE_LEANINGS, HIGH
from aerona.domain.enums.mind import ValueAxis
from aerona.domain.enums.sacred import AfterlifeModel
from aerona.engine.sacred.rites import leaning_model
from aerona.rules.registry import Rules

FLOOR = Rules().doctrine.afterlife_leaning


@pytest.mark.parametrize("model", list(AfterlifeModel))
def test_every_belief_about_the_dead_follows_from_some_people(model: AfterlifeModel) -> None:
    values = {axis: 80 if sign == HIGH else -80 for axis, sign in AFTERLIFE_LEANINGS[model]}
    assert leaning_model(values, FLOOR) is model


def test_a_people_with_no_lean_takes_no_belief_from_its_values() -> None:
    assert leaning_model({ValueAxis.WEALTH: 90}, FLOOR) is None
