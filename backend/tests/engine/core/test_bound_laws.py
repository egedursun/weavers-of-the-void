from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.society import CommunitySocietyRow
from aerona.domain.enums.mind import ValueAxis
from aerona.domain.enums.polity import DebtRemedy, LawKind
from aerona.domain.enums.society import SocialClass
from aerona.engine.demography.bound import BOUND, move_people
from aerona.engine.demography.cohorts import cohorts_of, seed
from aerona.engine.demography.mobility import class_mobility
from aerona.engine.polity.governance import debt_remedy, serfdom_wanted, slavery_wanted
from aerona.engine.polity.law_effects import tenure_and_serfdom
from aerona.engine.polity.laws import LawBook, enact
from aerona.engine.primitives.manual import manual_context
from tests.engine.core.factories import CoreWorld, settlement

LEANING = 30
FARMING_SHARE = 60.0
OTHER_SHARE = 2.5


def test_a_realm_whose_people_hold_bondage_lawful_allows_it_unless_its_mercy_strongly_forbids() -> None:
    neutral: dict[ValueAxis, int] = {}
    assert slavery_wanted(neutral, True) and not slavery_wanted(neutral, False)
    assert not slavery_wanted({ValueAxis.MERCY: LEANING}, True)
    assert slavery_wanted({ValueAxis.HIERARCHY: LEANING}, False)


def test_a_realm_in_debt_crisis_chooses_its_remedy_by_its_will_and_custom() -> None:
    assert debt_remedy({ValueAxis.MERCY: LEANING}, True) is DebtRemedy.JUBILEE
    assert debt_remedy({}, True) is DebtRemedy.BONDAGE
    assert debt_remedy({}, False) is DebtRemedy.PRISON
    assert serfdom_wanted({ValueAxis.HIERARCHY: LEANING}) and not serfdom_wanted({})


async def test_serfdom_allowed_binds_a_share_of_free_farmers_to_the_land(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "serfdom")
    town = await settlement(session, "Furrowby", world, world.regions[0], population=2000)
    shares = {f"share_{item.value}": OTHER_SHARE for item in SocialClass}
    shares["share_farmer"], shares["share_serf_or_slave"] = FARMING_SHARE, 0.0
    satisfaction = {f"satisfaction_{item.value}": 50 for item in SocialClass}
    society = CommunitySocietyRow(
        entity_id=town.id, **shares, **satisfaction, stock_food=0, stock_ore=0, stock_goods=0, price_food=300, price_ore=100, price_goods=100
    )
    session.add(society)
    await session.flush()
    await seed(session, ctx.rules, town, ctx.epoch)
    await enact(ctx, town, LawKind.SERFDOM, {"allowed": True})
    await tenure_and_serfdom(ctx, town.id, await LawBook.load(session))
    bound = sum(row.count for key, row in (await cohorts_of(session, town.id)).items() if key[2] is BOUND)
    told = await session.scalar(select(IncidentRow).where(IncidentRow.kind == "polity.enserfed"))
    assert bound > 0 and told is not None and society.share_serf_or_slave > 0


async def test_serfs_bound_under_an_allowing_law_are_kept_where_the_peoples_custom_is_silent(session: AsyncSession, world: CoreWorld) -> None:
    ctx = await manual_context(session, "serfs_kept")
    town = await settlement(session, "Holdfast", world, world.regions[0], population=2000)
    shares = {f"share_{item.value}": OTHER_SHARE for item in SocialClass}
    shares["share_farmer"], shares["share_serf_or_slave"] = FARMING_SHARE, 0.0
    satisfaction = {f"satisfaction_{item.value}": 50 for item in SocialClass}
    session.add(
        CommunitySocietyRow(
            entity_id=town.id, **shares, **satisfaction, stock_food=0, stock_ore=0, stock_goods=0, price_food=300, price_ore=100, price_goods=100
        )
    )
    await session.flush()
    rows = await seed(session, ctx.rules, town, ctx.epoch)
    await move_people(ctx, town, rows, source=SocialClass.FARMER, target=BOUND, share=0.5)
    await enact(ctx, town, LawKind.SERFDOM, {"allowed": True})
    await class_mobility(ctx, town)
    assert sum(row.count for key, row in (await cohorts_of(session, town.id)).items() if key[2] is BOUND) > 0
