from aerona.catalog.reproduction import SEX_SYSTEMS
from aerona.db.tables.demography import CohortRow
from aerona.domain.enums.cycles import ReproductiveSystem
from aerona.domain.enums.demography import AgeBand, CohortCondition, SexKind
from aerona.domain.enums.society import SocialClass
from aerona.engine.demography.vital import Pressures, easing, healed_share, one_year
from aerona.engine.disease.load import joined
from aerona.rules.registry import Rules


def cohorts() -> dict[tuple[AgeBand, SexKind, SocialClass, CohortCondition], CohortRow]:
    rows: dict[tuple[AgeBand, SexKind, SocialClass, CohortCondition], CohortRow] = {}
    for band, count in ((AgeBand.CHILD, 30000), (AgeBand.ADULT, 50000), (AgeBand.ELDER, 20000)):
        for sex in (SexKind.BEGETTER, SexKind.BEARER):
            key = (band, sex, SocialClass.FARMER, CohortCondition.NONE)
            rows[key] = CohortRow(
                community_entity_id=1, age_band=band, sex_kind=sex, social_class=SocialClass.FARMER, condition=CohortCondition.NONE, count=count
            )
    return rows


def deaths_at(hunger: float, disease: float = 0.0) -> int:
    year = one_year(
        Rules(),
        cohorts(),
        None,
        Pressures(fertility=1.0, hunger=hunger, crowding=0.0, disease=disease, stress=0.0, mortality=1.0),
        SEX_SYSTEMS[ReproductiveSystem.TWO_SEX],
    )
    return sum(year.deaths.values())


def test_a_lean_year_kills_few_while_a_true_famine_still_kills_many() -> None:
    rules = Rules()
    fed = deaths_at(0.0)
    lean = deaths_at(0.25)
    starved = deaths_at(1.0)
    assert lean < fed * (1 + 0.25 * rules.demography.hunger_death_pct / 100 / 2)
    assert starved >= fed * (1 + rules.demography.hunger_death_pct / 100) * 0.95


def test_a_crisis_presses_only_the_years_it_lasts_and_the_rest_of_the_epoch_eases() -> None:
    rules = Rules()
    spec = SEX_SYSTEMS[ReproductiveSystem.TWO_SEX]
    war = Pressures(fertility=1.0, hunger=0.0, crowding=0.0, disease=0.6, stress=1.0, mortality=1.0)
    passing = Pressures(fertility=1.0, hunger=0.0, crowding=0.0, disease=0.6, stress=1.0, mortality=1.0, calm_disease=0.1)
    assert easing(rules, cohorts(), None, war, spec) == 1.0
    assert easing(rules, cohorts(), None, passing, spec) > 1.0


def test_independent_sicknesses_join_rather_than_add_past_every_body() -> None:
    assert joined([50, 50]) == 75
    assert joined([60, 60, 60]) < 100
    assert joined([]) == 0 and joined([100, 10]) == 100


def test_medicine_spares_ordinary_deaths_down_to_a_floor() -> None:
    rules = Rules()
    assert healed_share(rules, 0) == 1.0
    assert healed_share(rules, 3) < 1.0
    assert healed_share(rules, 100) == rules.demography.medicine_death_floor_pct / 100
