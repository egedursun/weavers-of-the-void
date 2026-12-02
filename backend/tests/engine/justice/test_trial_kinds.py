from aerona.db.tables.entities import EntityRow
from aerona.db.tables.justice import CaseWitnessRow, CrimeCaseRow
from aerona.domain.enums.entity import EntityStatus
from aerona.domain.enums.justice import CaseStage, Deposition, TrialKind, Verdict
from aerona.domain.enums.mortal import CrimeKind
from aerona.engine.polity.trials import TRIALS, TrialTally, report_crime, tend_cases
from aerona.engine.primitives.stats import set_stats, stat
from aerona.engine.settlement.book import Town
from tests.engine.justice.test_trials import court, thief
from tests.engine.society.factories import Realm, context, mortal, tuned


async def raw_case(realm: Realm, town: Town, culprit: EntityRow) -> CrimeCaseRow:
    case = CrimeCaseRow(
        settlement_entity_id=town.entity.id,
        crime=CrimeKind.THEFT,
        culprit_entity_id=culprit.id,
        stage=CaseStage.INVESTIGATION,
        evidence=0,
        forged=False,
        opened_epoch=1,
        locked=[],
    )
    realm.session.add(case)
    await realm.session.flush()
    return case


async def test_a_jury_weighs_evidence_and_accusing_witnesses(realm: Realm) -> None:
    ctx = context(realm.session, tuned(trials={"standard": 60}))
    town, _, _ = await court(realm, "Saltmere")
    culprit = await thief(realm, town, "Rask")
    case = await raw_case(realm, town, culprit)
    case.evidence = 10
    assert not await TRIALS[TrialKind.JURY](ctx, case, culprit)
    witness = await mortal(realm, "Ilsa", location_id=town.entity.id)
    realm.session.add(CaseWitnessRow(case_id=case.id, witness_entity_id=witness.id, testimony=Deposition.ACCUSES, reliability=100))
    case.evidence = 59
    await realm.session.flush()
    assert await TRIALS[TrialKind.JURY](ctx, case, culprit)


async def test_a_trial_by_combat_wounds_the_loser_and_convicts_a_beaten_accused(realm: Realm) -> None:
    ctx = context(realm.session, tuned(trials={"combat_hp": 10}))
    town, _, _ = await court(realm, "Saltmere")
    accused = await thief(realm, town, "Rask")
    case = await raw_case(realm, town, accused)
    assert not await TRIALS[TrialKind.COMBAT](ctx, case, accused)
    case.investigator_entity_id = (await mortal(realm, "Ivo", location_id=town.entity.id)).id
    champion = await mortal(realm, "Bram", location_id=town.entity.id)
    set_stats(champion, strength=100)
    set_stats(accused, strength=0)
    realm.session.add(CaseWitnessRow(case_id=case.id, witness_entity_id=champion.id, testimony=Deposition.ACCUSES, reliability=50))
    await realm.session.flush()
    hp = stat(accused, "hp") or 0
    assert await TRIALS[TrialKind.COMBAT](ctx, case, accused)
    assert (stat(accused, "hp") or 0) < hp


async def test_an_ordeal_burns_and_spares_the_innocent_more_often(realm: Realm) -> None:
    town, _, _ = await court(realm, "Saltmere")
    culprit = await thief(realm, town, "Rask")
    innocent = await mortal(realm, "Ilsa", location_id=town.entity.id)
    sure = context(realm.session, tuned(trials={"ordeal_pct": 100}))
    case = await raw_case(realm, town, culprit)
    hp = stat(innocent, "hp") or 0
    assert not await TRIALS[TrialKind.ORDEAL](sure, case, innocent)
    assert (stat(innocent, "hp") or 0) < hp
    assert await TRIALS[TrialKind.ORDEAL](sure, case, culprit)


async def test_a_reported_crime_is_brought_to_court_at_once_and_a_case_against_the_dead_is_dropped(realm: Realm) -> None:
    ctx = context(realm.session, tuned(trials={"standard": 60}))
    town, _, _ = await court(realm, "Saltmere")
    culprit = await thief(realm, town, "Rask")
    case = await report_crime(ctx, town.entity.id, culprit.id, CrimeKind.THEFT)
    assert case is not None and case.stage is not CaseStage.INVESTIGATION
    gone = await thief(realm, town, "Vell")
    lost = await raw_case(realm, town, gone)
    gone.status, gone.end_epoch = EntityStatus.DEAD, ctx.epoch
    await realm.session.flush()
    await tend_cases(ctx, TrialTally())
    assert lost.stage is not CaseStage.INVESTIGATION and lost.verdict is Verdict.DROPPED
