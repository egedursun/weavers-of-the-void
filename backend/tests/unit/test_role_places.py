import pytest

from aerona.catalog.incident_kinds.registry import INCIDENT_KINDS
from aerona.catalog.incident_kinds.role_places import CROWD_ROLES, named_in, named_whole, told_as_written
from aerona.core.errors import ValidationFailedError
from aerona.domain.enums.modifier import IncidentRole as R
from aerona.engine.recording.record import typed_roles
from aerona.engine.recording.render import indexed, render_incident


def test_every_role_a_happening_declares_is_named_in_its_line() -> None:
    left_out = [
        f"{key}: {declared.role.value}"
        for key, spec in INCIDENT_KINDS.items()
        if not told_as_written(spec)
        for declared in spec.roles
        if declared.role not in CROWD_ROLES and declared.role.value not in named_in(spec.template)
    ]
    assert left_out == []


def test_a_role_of_many_named_only_in_part_is_never_given_more_than_its_line_names() -> None:
    spec = INCIDENT_KINDS["transform.star_god_death"]
    assert indexed(spec.template).get(R.SUBJECT.value) == 2 and not named_whole(spec.template, R.SUBJECT)
    assert len(typed_roles(spec, {R.SUBJECT: [1, 2]})) == 2
    with pytest.raises(ValidationFailedError):
        typed_roles(spec, {R.SUBJECT: [1, 2, 3]})


def test_a_trial_names_its_judge_and_advocate() -> None:
    text = render_incident(
        INCIDENT_KINDS["trials.acquitted_judge"],
        {R.ACCUSED: ["Ilna"], R.JUDGE: ["Ostreven"], R.ADVOCATE: ["Teo"]},
        {"crime": "theft", "evidence": 40},
    )
    assert "Ostreven" in text and "Teo" in text


def test_a_tending_names_its_healer_and_a_coronation_names_the_crowned() -> None:
    tended = render_incident(INCIDENT_KINDS["healing.tended"], {R.PATIENT: ["Mira"], R.HEALER: ["Doran"]}, {"wounds": 2, "medicine": "herbs"})
    crowned = render_incident(INCIDENT_KINDS["event.coronation"], {R.SUBJECT: ["Zemurin"], R.PLACE: ["Kamar"], R.ACTOR: ["Risiryd"]}, {})
    assert "Doran" in tended and "Risiryd" in crowned


def test_a_tournament_names_its_contender_and_a_battle_its_leaders() -> None:
    tournament = render_incident(INCIDENT_KINDS["gathering.tournament"], {R.HOST: ["Harrow"], R.OPPONENT: ["Sela"]}, {"gathering": "tournament", "guests": 12})
    battle = render_incident(
        INCIDENT_KINDS["war.battle.great_victory"],
        {R.ACTOR: ["Ardmoor"], R.OPPONENT: ["Velk"], R.LEADER: ["Captain Oren"]},
        {"war": "the Border War", "winner_lost": 10, "loser_lost": 40, "captured": 3},
    )
    assert "Sela" in tournament and "Captain Oren" in battle


def test_a_happening_of_three_names_all_three() -> None:
    text = render_incident(INCIDENT_KINDS["diplomacy.alliance"], {R.SUBJECT: ["Arn", "Bel", "Cyr"]}, {"relation": 60})
    assert all(name in text for name in ("Arn", "Bel", "Cyr"))
