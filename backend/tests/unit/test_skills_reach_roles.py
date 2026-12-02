from aerona.catalog.life.constructs import MAKING_SKILLS
from aerona.catalog.mind import CAREER_SKILLS, ROLE_SKILLS
from aerona.domain.enums.mind import SkillKind

LEARNED_BY_THEIR_OWN_PATHS = frozenset({SkillKind.SPELLCRAFT, SkillKind.SHIPWRIGHT})


def test_every_skill_is_seeded_in_the_mortals_whose_work_it_is() -> None:
    seeded = {skill for skills in ROLE_SKILLS.values() for skill in skills}
    assert {skill for skill in SkillKind if skill not in seeded} == LEARNED_BY_THEIR_OWN_PATHS


def test_a_farmer_farms_and_herds() -> None:
    farming = {SkillKind.FARMING, SkillKind.HERDING}
    assert any(farming <= set(skills) for skills in CAREER_SKILLS.values())
    assert any(farming <= set(skills) for skills in ROLE_SKILLS.values())


def test_a_construct_can_be_made_by_one_who_works_its_magic() -> None:
    assert SkillKind.SPELLCRAFT in MAKING_SKILLS
