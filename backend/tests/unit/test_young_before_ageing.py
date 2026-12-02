from aerona.engine.pipeline import describe_order

BORN = "couple_births"
AGED = "mortal_aging"
READ_THE_YOUNG = ("childhood", "youth")


def test_the_steps_that_read_the_young_run_after_the_epochs_births_and_before_its_ageing() -> None:
    order = [row["phase"] for row in describe_order()]
    for step in READ_THE_YOUNG:
        assert order.index(BORN) < order.index(step) < order.index(AGED), f"{step} must run between {BORN} and {AGED}"
