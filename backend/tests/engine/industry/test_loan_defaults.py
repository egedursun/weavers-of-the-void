from sqlalchemy import select

from aerona.db.tables.economy import LoanRow
from aerona.db.tables.entities import EntityRow
from aerona.db.tables.factions import FactionProfileRow
from aerona.db.tables.governance import InsolvencyCaseRow, OrgGovernanceRow
from aerona.db.tables.interconnect import IncidentRow
from aerona.db.tables.lore import ChronicleRow
from aerona.domain.enums.economy import LoanStatus
from aerona.domain.enums.entity import EngineKind, EntityStatus, EntityType
from aerona.domain.enums.faction import FactionKind
from aerona.domain.enums.governance import OrgStrategy
from aerona.domain.enums.polity import LawKind
from aerona.domain.models.entity_stats import FactionStats
from aerona.engine.economy.book import EconomyBook
from aerona.engine.economy.money import MoneyTally, collapse, collect, defaulted_before, lend_to_organisations
from aerona.engine.polity.laws import enact
from aerona.engine.primitives.stats import stat
from tests.engine.society.factories import Realm, context, make, people, tuned


async def overdue(realm: Realm, *, bank_wealth: int, lender_kind: FactionKind = FactionKind.FINANCIERS) -> tuple[LoanRow, EntityRow, EntityRow]:
    borrower = await people(realm, "Reed Folk", wealth=0, prosperity=0)
    bank = await make(realm.session, "Salt Bank", EntityType.FACTION, FactionStats(wealth=bank_wealth), world_id=realm.world.id)
    bank.engine_kind = EngineKind.MERCHANT_GUILD
    realm.session.add(FactionProfileRow(faction_entity_id=bank.id, kind=lender_kind, locked=[]))
    loan = LoanRow(
        lender_entity_id=bank.id,
        borrower_entity_id=borrower.id,
        principal=40,
        interest_pct=10,
        repaid=0,
        issued_epoch=1,
        due_epoch=1,
        status=LoanStatus.OPEN,
        purpose="trade",
    )
    realm.session.add(loan)
    await realm.session.flush()
    return loan, borrower, bank


async def test_an_unpaid_loan_defaults_and_a_poor_bank_collapses(realm: Realm) -> None:
    ctx = context(realm.session, tuned(banking={"collapse_wealth": 100, "repay_wealth_floor": 0}))
    loan, borrower, bank = await overdue(realm, bank_wealth=10)
    assert not await defaulted_before(ctx, borrower.id)
    tally = MoneyTally()
    await collect(ctx, await EconomyBook.load(ctx), tally)
    assert loan.status is LoanStatus.DEFAULTED and tally.defaulted == 1 and tally.collapsed == 1
    assert stat(bank, "wealth") == 0 and await defaulted_before(ctx, borrower.id)


async def test_a_jubilee_forgives_the_debt_at_the_banks_cost(realm: Realm) -> None:
    ctx = context(realm.session, tuned(banking={"collapse_wealth": 0, "repay_wealth_floor": 0}))
    loan, borrower, bank = await overdue(realm, bank_wealth=80)
    await enact(ctx, borrower, LawKind.DEBT_LAW, {"remedy": "jubilee"})
    await collect(ctx, await EconomyBook.load(ctx), MoneyTally())
    assert loan.status is LoanStatus.FORGIVEN and (stat(bank, "wealth") or 0) < 80


async def test_a_poor_organisation_set_on_research_borrows_and_its_unpaid_loan_lands_it_in_insolvency(realm: Realm) -> None:
    ctx = context(realm.session, tuned(banking={"enterprise_lend_chance": 100, "collapse_wealth": 0, "repay_wealth_floor": 100}))
    org = await make(realm.session, "The Lantern Works", EntityType.FACTION, FactionStats(wealth=5), world_id=realm.world.id)
    bank = await make(realm.session, "Salt Bank", EntityType.FACTION, FactionStats(wealth=80), world_id=realm.world.id)
    bank.engine_kind = EngineKind.MERCHANT_GUILD
    realm.session.add(OrgGovernanceRow(org_node_id=org.id, strategy=OrgStrategy.RESEARCH, locked=[]))
    await realm.session.flush()
    tally = MoneyTally()
    await lend_to_organisations(ctx, await EconomyBook.load(ctx), [bank], tally)
    loan = await realm.session.scalar(select(LoanRow).where(LoanRow.borrower_entity_id == org.id))
    assert loan is not None and loan.purpose == "enterprise" and tally.lent == 1
    loan.due_epoch = ctx.epoch
    await realm.session.flush()
    await collect(ctx, await EconomyBook.load(ctx), MoneyTally())
    case = await realm.session.scalar(select(InsolvencyCaseRow).where(InsolvencyCaseRow.debtor_node_id == org.id))
    assert loan.status is LoanStatus.OPEN and case is not None and case.creditors == [bank.id]


async def test_a_bank_collapses_once_ends_and_its_other_loans_are_written_off(realm: Realm) -> None:
    ctx = context(realm.session, tuned(banking={"collapse_wealth": 100, "repay_wealth_floor": 0}))
    loan, _borrower, bank = await overdue(realm, bank_wealth=10)
    second_borrower = await people(realm, "Fen Folk", wealth=0, prosperity=0)
    second = LoanRow(
        lender_entity_id=bank.id,
        borrower_entity_id=second_borrower.id,
        principal=40,
        interest_pct=10,
        repaid=0,
        issued_epoch=1,
        due_epoch=1,
        status=LoanStatus.OPEN,
        purpose="trade",
    )
    realm.session.add(second)
    await realm.session.flush()
    tally = MoneyTally()
    await collect(ctx, await EconomyBook.load(ctx), tally)
    told = list(await realm.session.scalars(select(ChronicleRow).where(ChronicleRow.template_key == "banking.collapse")))
    assert tally.collapsed == 1 and len(told) == 1
    assert bank.status is EntityStatus.DEAD and loan.status is LoanStatus.DEFAULTED and second.status is LoanStatus.FORGIVEN


async def test_a_bank_collapses_once_however_many_of_its_loans_fail(realm: Realm) -> None:
    ctx = context(realm.session, tuned(banking={"collapse_wealth": 100, "repay_wealth_floor": 0}))
    _, _, bank = await overdue(realm, bank_wealth=10)
    book = await EconomyBook.load(ctx)
    await collapse(ctx, book, bank)
    await collapse(ctx, book, bank)
    told = list(await realm.session.scalars(select(ChronicleRow.id).where(ChronicleRow.text.like("%collapsed under its bad loans%"))))
    assert bank.status is not EntityStatus.CANON and len(told) == 1


async def test_a_merchant_guild_ruined_by_its_loans_loses_its_wealth_but_lives_on(realm: Realm) -> None:
    ctx = context(realm.session, tuned(banking={"collapse_wealth": 100, "repay_wealth_floor": 0}))
    _, _, guild = await overdue(realm, bank_wealth=10, lender_kind=FactionKind.MERCHANT_GUILD)
    tally = MoneyTally()
    await collect(ctx, await EconomyBook.load(ctx), tally)
    told = set(await realm.session.scalars(select(IncidentRow.kind).where(IncidentRow.kind.like("banking.%"))))
    assert guild.status is EntityStatus.CANON and stat(guild, "wealth") == 0 and tally.collapsed == 1
    assert "banking.ruined" in told and "banking.collapse" not in told
