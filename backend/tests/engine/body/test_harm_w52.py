from sqlalchemy import select

from aerona.catalog.kinds.harm import HARM_CAUSES, HARM_DEATHS
from aerona.db.tables.body import InjuryRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.lore import ChronicleRow
from aerona.domain.enums.body import DamageType, HarmCause, InjuryKind
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.mortal import DeathCause
from aerona.domain.models.calendar import epoch_end_year
from aerona.domain.models.moment import Moment
from aerona.engine.body.hits import Harm
from aerona.engine.lifecycle.wounds import apply_hits
from aerona.engine.recording.record import record
from tests.engine.society.factories import Realm, context, mortal


def test_the_three_new_causes_lead_to_their_deaths() -> None:
    assert set(HARM_CAUSES) == set(HarmCause) and {HarmCause.CHILDBIRTH, HarmCause.CRIME, HarmCause.SPORT} <= set(HarmCause)
    assert HARM_DEATHS[HarmCause.CHILDBIRTH] is DeathCause.CHILDBIRTH
    assert HARM_DEATHS[HarmCause.CRIME] is DeathCause.MURDER
    assert all(HARM_CAUSES[cause].noted for cause in (HarmCause.CHILDBIRTH, HarmCause.CRIME, HarmCause.SPORT))


SMOTHERING_DAMAGE = 60


async def test_harm_by_a_new_cause_is_told_with_its_cause(realm: Realm) -> None:
    victim = await mortal(realm, "Ivo")
    await apply_hits(context(realm.session), victim, Harm(30, HarmCause.CRIME, "stabbed in an alley"), lethal=False)
    await realm.session.flush()
    assert "body.harmed" in set(await realm.session.scalars(select(IncidentRow.kind)))


async def test_a_part_already_wholly_lost_takes_no_new_wound(realm: Realm) -> None:
    ctx = context(realm.session)
    victim = await mortal(realm, "Twice Struck")
    smothering = Harm(SMOTHERING_DAMAGE, HarmCause.DISASTER, "smothered by a fall of earth", damage_type=DamageType.ASPHYXIA)
    first = await apply_hits(ctx, victim, smothering, lethal=False)
    struck = {row.part for row in first.injuries}
    assert struck
    for row in first.injuries:
        row.kind = InjuryKind.DESTROYED
    await realm.session.flush()
    await apply_hits(ctx, victim, smothering, lethal=False)
    parts = list(await realm.session.scalars(select(InjuryRow.part).where(InjuryRow.bearer_node_id == victim.id)))
    assert sorted(parts) == sorted(row.part for row in first.injuries)


async def test_a_wound_and_the_lines_told_of_it_share_one_year_after_its_cause(realm: Realm) -> None:
    ctx = context(realm.session)
    victim = await mortal(realm, "Late Breath")
    dealt = epoch_end_year(ctx.epoch, ctx.rules.time.years_per_epoch) - ctx.rules.time.years_per_epoch + 2
    cause = await record(ctx, "body.harmed", roles={IncidentRole.SUBJECT: victim.id}, facts={"cause": HarmCause.DISASTER, "wounds": 1}, at_moment=Moment(dealt))
    smothering = Harm(SMOTHERING_DAMAGE, HarmCause.DISASTER, "smothered by a fall of earth", damage_type=DamageType.ASPHYXIA, incident_id=cause.incident_id)
    struck = await apply_hits(ctx, victim, smothering, lethal=False)
    await realm.session.flush()
    years = {row.year for row in struck.injuries if row.year is not None}
    told = set(await realm.session.scalars(select(IncidentRow.year).where(IncidentRow.kind == "body.asphyxiated")))
    lines = {
        year
        for row in struck.injuries
        for year in await realm.session.scalars(
            select(IncidentRow.year).where(IncidentRow.kind.in_(("body.asphyxiated", "body.injured")), IncidentRow.year == row.year)
        )
    }
    assert told == years and lines == years and min(years) >= dealt


async def test_a_smothering_that_strikes_many_parts_tells_each_line_once(realm: Realm) -> None:
    ctx = context(realm.session)
    victim = await mortal(realm, "Deep Breath")
    smothering = Harm(SMOTHERING_DAMAGE * 3, HarmCause.DISASTER, "smothered by a fall of earth", damage_type=DamageType.ASPHYXIA)
    struck = await apply_hits(ctx, victim, smothering, lethal=False)
    await apply_hits(ctx, victim, smothering, lethal=False)
    await realm.session.flush()
    told = list(
        await realm.session.scalars(
            select(ChronicleRow.text).join(IncidentRow, IncidentRow.chronicle_id == ChronicleRow.id).where(IncidentRow.kind == "body.asphyxiated")
        )
    )
    assert len(struck.injuries) > 1 and told and len(told) == len(set(told))
