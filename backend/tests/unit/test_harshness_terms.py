from aerona.domain.enums.mortal import HarshnessScale
from aerona.engine.primitives.harshness import harshness
from aerona.engine.recording.terms import explaining, rules_for
from aerona.rules.registry import Rules


def test_a_harshness_reading_explains_itself_by_the_profile_and_the_one_value_it_used() -> None:
    with explaining() as collector:
        reading = harshness(rules_for(Rules()), HarshnessScale.FAMINE_DEATH)
    keys = [term.key for term in collector.terms]
    assert reading > 0
    assert keys == ["rules.harshness.profile", "rules.harshness.realistic_famine_death_pct"]
