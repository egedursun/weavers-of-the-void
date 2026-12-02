from aerona.services.books.records import CROWD_NAMED_UP_TO, TOLD_TRUE, rumours_part_text


def test_a_happening_heard_in_a_crowd_of_places_is_counted_in_each_entry() -> None:
    told = [f"Place {number} heard it in epoch 2 after 0 hops, fidelity 80%{TOLD_TRUE}" for number in range(CROWD_NAMED_UP_TO)]
    told.append("Far Place heard it in epoch 2 after 3 hops, fidelity 40%, changed: place changed")
    assert rumours_part_text(told) == f" · rumours: {CROWD_NAMED_UP_TO + 1} places heard it, {CROWD_NAMED_UP_TO} told it true"
    assert rumours_part_text(told[:2]) == f" · rumours: {told[0]}; {told[1]}"
    assert rumours_part_text([]) == ""
