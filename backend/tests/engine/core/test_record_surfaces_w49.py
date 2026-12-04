import importlib.util
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aerona.api.views.scoped_lines import scoped_lines
from aerona.catalog.incident_kinds.spec import FactSpec, IncidentKindSpec, RoleSpec
from aerona.db.book_marks import ledger_folder, renew_past
from aerona.db.tables.changes import StateChangeRow
from aerona.db.tables.cosmos import AppliedFixupRow
from aerona.db.tables.culture import RumourRow
from aerona.db.tables.customs import NameFormRow
from aerona.db.tables.interconnect import IncidentParticipantRow, IncidentRow
from aerona.db.tables.lore import ChronicleRow
from aerona.db.tables.records import IncidentFactRow, IncidentStepRow, IncidentStepStateRow
from aerona.db.tables.tellings import IncidentNameRow, RumourDistortionRow
from aerona.domain.enums.chronicle import ChronicleKind, ChronicleScope
from aerona.domain.enums.customs import NameForm
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.enums.modifier import IncidentRole
from aerona.domain.enums.node import ActorKind
from aerona.domain.enums.records import FactUnit, FactValue, InstrumentKind, ProcessGroup, RumourDistortion, StepAction, StepOutcome, StepState
from aerona.engine.recording import accounts, legacy, search
from aerona.engine.recording.accounts import account_of, history_of
from aerona.engine.recording.legacy import LEGACY_FIXUP, upgrade_records
from aerona.engine.recording.moments import told_no_earlier
from aerona.engine.recording.search import RecordQuery, search_records
from aerona.services.books import ledger_parts
from aerona.services.books.ledger_parts import add_history_sections, record_tables
from aerona.services.books.records import CROWD_NAMED_UP_TO, Ledger
from aerona.services.books.typed import TypedIndex
from tests.engine.core.factories import CoreWorld, mortal

SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
DUEL = "duel.honour"
CROWD = 30
DUEL_KIND = IncidentKindSpec(
    key=DUEL,
    group=ProcessGroup.SINGLE_COMBAT,
    template="{actor} fought {target} for {stake}.",
    roles=(RoleSpec(IncidentRole.ACTOR), RoleSpec(IncidentRole.TARGET)),
    facts=(FactSpec("stake", FactValue.NAME), FactSpec("target", FactValue.NODE, required=False)),
    steps=frozenset({StepAction.STRIKE, StepAction.FALL}),
)
KINDS = {DUEL: DUEL_KIND}


@pytest.fixture(autouse=True)
def kinds(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (accounts, legacy, ledger_parts):
        monkeypatch.setattr(module, "INCIDENT_KINDS", KINDS)


async def duel(session: AsyncSession, world: CoreWorld) -> tuple[IncidentRow, int, int]:
    first = await mortal(session, "Arem", world, world.regions[0].id)
    second = await mortal(session, "Bessa", world, world.regions[0].id)
    line = ChronicleRow(epoch=1, year=12, kind=ChronicleKind.WORLD, template_key=DUEL, world_id=world.world.id, text="Arem fought Bessa for honour.")
    session.add(line)
    await session.flush()
    incident = IncidentRow(
        kind=DUEL, epoch=1, year=12, world_id=world.world.id, place_entity_id=world.regions[0].id, chronicle_id=line.id, magnitude=3, locked=[]
    )
    session.add(incident)
    await session.flush()
    session.add_all(
        [
            IncidentParticipantRow(incident_id=incident.id, node_id=first.id, role=IncidentRole.ACTOR, position=0),
            IncidentParticipantRow(incident_id=incident.id, node_id=second.id, role=IncidentRole.TARGET, position=1),
            IncidentFactRow(incident_id=incident.id, key="stake", name="honour"),
        ]
    )
    strike = IncidentStepRow(
        incident_id=incident.id,
        position=0,
        round=0,
        year=12,
        actor_node_id=first.id,
        target_node_id=second.id,
        action=StepAction.STRIKE,
        instrument_kind=InstrumentKind.ITEM,
        instrument_key="mace",
        amount=14.0,
        unit=FactUnit.HP,
        outcome=StepOutcome.WOUNDED,
    )
    session.add(strike)
    await session.flush()
    session.add(IncidentStepStateRow(step_id=strike.id, node_id=second.id, state=StepState.PRONE))
    session.add(
        StateChangeRow(
            epoch=1,
            year=12,
            table_name="entities",
            row_key=f'{{"id": {second.id}}}',
            node_id=second.id,
            operation=LedgerOperation.UPDATE,
            field="power_level",
            before_number=3.0,
            after_number=2.0,
            actor_kind=ActorKind.ENGINE,
            phase="vendettas",
            incident_id=incident.id,
        )
    )
    await session.flush()
    session.add(IncidentNameRow(incident_id=incident.id, name="The Honour Fight", language_entity_id=world.language.id, epoch=1, locked=[]))
    rumour = RumourRow(incident_id=incident.id, carrier_entity_id=first.id, source_entity_id=second.id, fidelity=60, hops=1, epoch=1)
    session.add(rumour)
    await session.flush()
    session.add(
        RumourDistortionRow(
            rumour_id=rumour.id,
            position=0,
            distortion=RumourDistortion.ROLE_CHANGED,
            role=IncidentRole.INSTRUMENT,
            step_id=strike.id,
            told_enum_value="axe",
            epoch=1,
            locked=[],
        )
    )
    await session.flush()
    return incident, first.id, second.id


async def test_an_account_serves_every_tier_and_a_node_history_pages_it(session: AsyncSession, world: CoreWorld) -> None:
    incident, first, second = await duel(session, world)
    account = await account_of(session, incident.id)
    assert account.line == "Arem fought Bessa for honour." and account.retold == "Arem fought Bessa for honour."
    assert [(item.role, item.name) for item in account.participants] == [(IncidentRole.ACTOR, "Arem"), (IncidentRole.TARGET, "Bessa")]
    assert account.facts[0].name == "honour" and account.place_id == world.regions[0].id
    assert account.steps[0].instrument_key == "mace" and account.steps[0].states[0].state is StepState.PRONE
    assert account.changes[0].after_number == 2.0 and account.changes[0].node_name == "Bessa"
    assert account.name == "The Honour Fight" and account.name_language_id == world.language.id
    told = account.rumours[0].distortions[0]
    assert told.distortion is RumourDistortion.ROLE_CHANGED and told.told_enum_value == "axe" and told.step_id == account.steps[0].id
    page = await history_of(session, second, offset=0, limit=1)
    assert page.total_incidents == 1 and page.incidents[0].roles == (IncidentRole.TARGET,) and page.incidents[0].steps == 1
    assert page.total_steps == 1 and page.total_changes >= 1 and page.kinds == (DUEL,)
    assert any(change.field == "power_level" and change.after_number == 2.0 for change in (await history_of(session, second, limit=200)).changes)
    only_actors = await history_of(session, second, role=IncidentRole.ACTOR)
    assert only_actors.total_incidents == 0
    assert (await history_of(session, first, kind="duel")).total_incidents == 1


async def test_records_are_found_by_their_facts_and_steps(session: AsyncSession, world: CoreWorld) -> None:
    incident, _, _ = await duel(session, world)
    total, hits = await search_records(session, RecordQuery(fact_key="stake"))
    assert total == 1 and hits[0].incident_id == incident.id and hits[0].name == "honour"
    total, hits = await search_records(session, RecordQuery(instrument_kind=InstrumentKind.ITEM))
    assert total == 1 and hits[0].step_action is StepAction.STRIKE and hits[0].enum_value == "mace"
    assert (await search_records(session, RecordQuery(action=StepAction.FALL)))[0] == 0
    assert search.RecordQuery(action=StepAction.FALL).by_step


async def test_legacy_records_gain_roles_years_and_restored_lines_once(session: AsyncSession, world: CoreWorld) -> None:
    first = await mortal(session, "Old One", world, world.regions[0].id)
    second = await mortal(session, "Old Two", world, world.regions[0].id)
    line = ChronicleRow(epoch=1, year=30, kind=ChronicleKind.ENGINE_RAW, visible=False, template_key=DUEL, text="Old One fought Old Two for land.")
    summary = ChronicleRow(
        epoch=1, year=30, kind=ChronicleKind.WORLD, visible=True, template_key=f"{DUEL}.folded", text="4 more events of the same kind happened this epoch."
    )
    session.add_all([line, summary])
    await session.flush()
    incident = IncidentRow(kind=DUEL, epoch=1, chronicle_id=line.id, magnitude=0, locked=[])
    session.add(incident)
    await session.flush()
    session.add_all(
        [
            IncidentParticipantRow(incident_id=incident.id, node_id=first.id, role=IncidentRole.SUBJECT, position=0),
            IncidentParticipantRow(incident_id=incident.id, node_id=second.id, role=IncidentRole.SUBJECT, position=1),
        ]
    )
    await session.flush()
    assert await upgrade_records(session) > 0
    roles = dict(
        (
            await session.execute(select(IncidentParticipantRow.node_id, IncidentParticipantRow.role).where(IncidentParticipantRow.incident_id == incident.id))
        ).all()
    )
    assert roles == {first.id: IncidentRole.ACTOR, second.id: IncidentRole.TARGET}
    facts = list(await session.scalars(select(IncidentFactRow).where(IncidentFactRow.incident_id == incident.id)))
    assert [(fact.key, fact.node_id) for fact in facts] == [("target", second.id)]
    assert incident.year == 30 and line.visible and line.kind is ChronicleKind.WORLD and not summary.visible
    assert await session.get(AppliedFixupRow, LEGACY_FIXUP) is not None
    assert await upgrade_records(session) == 0


async def test_previews_page_their_chronicle_with_a_total(session: AsyncSession, world: CoreWorld) -> None:
    for number in range(5):
        session.add(
            ChronicleRow(epoch=1, year=number, kind=ChronicleKind.WORLD, world_id=world.world.id, son_id=world.son.id, text=f"Line {number + 1} was written.")
        )
    await session.flush()
    first, total = await scoped_lines(session, ChronicleScope.WORLD, world.world.id, offset=0, limit=2)
    older, again = await scoped_lines(session, ChronicleScope.WORLD, world.world.id, offset=2, limit=10)
    assert total == again >= 5 and len(first) == 2 and len(older) == total - 2
    assert not {line.id for line in first} & {line.id for line in older}
    sons, son_total = await scoped_lines(session, ChronicleScope.SON, world.son.id, offset=0, limit=100)
    assert son_total == len(sons) >= 5


async def test_the_book_tells_every_tier_of_a_happening_in_each_entry(session: AsyncSession, world: CoreWorld) -> None:
    incident, first, second = await duel(session, world)
    names = {first: "Arem", second: "Bessa", world.regions[0].id: world.regions[0].name}
    index = TypedIndex(names)
    ledger = await add_history_sections(session, index)
    history = next(section for section in index.of(second) if section.title == "History")
    told = history.lines[0]
    assert "Arem fought Bessa for honour." in told and "as target" in told and "stake honour" in told
    assert "Arem strike Bessa with mace" in told or ("strike" in told and "mace" in told)
    assert "named The Honour Fight" in told and "role changed (instrument) told as axe" in told
    assert "Bessa prone" in told and "power level of entities of Bessa: 3 → 2" not in told
    changes = next(section for section in index.of(second) if section.title == "Changes")
    assert any("power level of entities of Bessa: 3 → 2" in row and "during: Arem fought Bessa for honour." in row for row in changes.lines)
    tables = await record_tables(session, ledger)
    ages = [table for table in tables if table.title.startswith("Happenings")]
    rows = [row for table in ages for row in table.rows if row[2] == "Arem fought Bessa for honour."]
    assert len(rows) == 1 and "stake honour" in rows[0][6] and rows[0][8] == "1 change, each told under the record it changed"
    assert incident.id


async def test_a_crowded_happening_is_told_once_and_its_witnesses_only_named_there(session: AsyncSession, world: CoreWorld) -> None:
    incident, first, second = await duel(session, world)
    names = {first: "Arem", second: "Bessa", world.regions[0].id: world.regions[0].name}
    crowd = []
    for number in range(CROWD):
        onlooker = await mortal(session, f"Onlooker {number:02d}", world, world.regions[0].id)
        names[onlooker.id] = onlooker.name
        crowd.append(onlooker.id)
        role = IncidentRole.TELLER if number == 0 else IncidentRole.WITNESS
        session.add(IncidentParticipantRow(incident_id=incident.id, node_id=onlooker.id, role=role, position=number + 2))
    await session.flush()
    index = TypedIndex(names)
    ledger = await add_history_sections(session, index)
    taker = next(section for section in index.of(second) if section.title == "History").lines[0]
    assert f"{CROWD - 1} witnesses" in taker and "1 teller" in taker and "stake honour" in taker
    assert not any(names[onlooker] in taker for onlooker in crowd)
    seen = [next(section for section in index.of(onlooker) if section.title == "History").lines[0] for onlooker in crowd]
    reader = Ledger(names)
    await reader.load_incidents(session)
    await reader.load_happening_records(session, incident.id, incident.id)
    head = reader.account_head(incident)
    assert head.endswith("Arem fought Bessa for honour. · named The Honour Fight (in an unnamed record)")
    assert seen[0] == f"{head} · as teller · at {world.regions[0].name}"
    assert set(seen[1:]) == {f"{head} · as witness · at {world.regions[0].name}"}
    tables = await record_tables(session, ledger)
    told = [row[5] for table in tables if table.title.startswith("Happenings") for row in table.rows if row[2] == "Arem fought Bessa for honour."]
    assert len(told) == 1 and all(names[onlooker] in told[0] for onlooker in crowd)


def test_the_record_cuts_guard_finds_a_record_read_cut_short() -> None:
    spec = importlib.util.spec_from_file_location("check_record_cuts", SCRIPTS / "check_record_cuts.py")
    assert spec is not None and spec.loader is not None
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    cut = "rows = await session.scalars(select(IncidentRow).order_by(IncidentRow.id).limit(40))\n"
    paged = "rows = await session.scalars(select(IncidentRow).order_by(IncidentRow.id).offset(start).limit(40))\n"
    single = "row = await session.scalar(select(IncidentRow).order_by(IncidentRow.id).limit(1))\n"
    assert guard.cuts({Path("a.py"): cut}) and not guard.cuts({Path("b.py"): paged}) and not guard.cuts({Path("c.py"): single})
    assert guard.cuts({Path("d.py"): "shown = incidents[:8]\n"})


async def test_a_happening_is_told_no_earlier_than_the_first_record_of_what_it_names(session: AsyncSession, world: CoreWorld) -> None:
    incident, first_id, second_id = await duel(session, world)
    assert await told_no_earlier(session, 5, [first_id, None]) == incident.year
    assert await told_no_earlier(session, 30, [first_id, second_id]) == 30
    assert await told_no_earlier(session, 5, []) == 5


async def test_a_renamed_one_is_named_in_a_line_as_it_was_called_when_the_line_was_told(session: AsyncSession, world: CoreWorld) -> None:
    dead = await mortal(session, "Dorar", world, world.regions[0].id)
    session.add(NameFormRow(holder_node_id=dead.id, form=NameForm.BIRTH, name="Sordir", given_epoch=1, locked=[]))
    await session.flush()
    ledger = Ledger({dead.id: "Dorar"})
    await ledger.load_former_names(session)
    assert ledger.name_in(dead.id, "Ilsaren gave Sordir a gift worth 10.") == "Dorar (then Sordir)"
    assert ledger.name_in(dead.id, "Dorar was laid to rest.") == "Dorar"
    assert ledger.name_in(dead.id, "A storm came.") == "Dorar"


def url_of(session: AsyncSession) -> str:
    return session.sync_session.get_bind().engine.url.render_as_string(hide_password=False)


async def told_book(session: AsyncSession, names: dict[int, str]) -> tuple[object, ...]:
    index = TypedIndex(dict(names))
    book = await add_history_sections(session, index)
    sections = sorted((node, section.title, tuple(section.lines)) for node, found in index.sections.items() for section in found)
    tables = [(table.title, tuple(tuple(row) for row in table.rows)) for table in await record_tables(session, book)]
    return sections, tables, book.by_incident, book.phase_counts


async def later_happening(session: AsyncSession, world: CoreWorld, target: int) -> int:
    actor = await mortal(session, "Corin", world, world.regions[0].id)
    line = ChronicleRow(epoch=2, year=60, kind=ChronicleKind.WORLD, template_key=DUEL, world_id=world.world.id, text="Corin fought Arem for land.")
    session.add(line)
    await session.flush()
    incident = IncidentRow(kind=DUEL, epoch=2, year=60, world_id=world.world.id, chronicle_id=line.id, magnitude=1, locked=[])
    session.add(incident)
    await session.flush()
    session.add_all(
        [
            IncidentParticipantRow(incident_id=incident.id, node_id=actor.id, role=IncidentRole.ACTOR, position=0),
            IncidentParticipantRow(incident_id=incident.id, node_id=target, role=IncidentRole.TARGET, position=1),
            StateChangeRow(
                epoch=2,
                year=60,
                table_name="entities",
                row_key=f'{{"id": {target}}}',
                node_id=target,
                operation=LedgerOperation.UPDATE,
                field="power_level",
                before_number=5.0,
                after_number=6.0,
                actor_kind=ActorKind.ENGINE,
                phase="vendettas",
                incident_id=incident.id,
            ),
        ]
    )
    await session.flush()
    return actor.id


async def test_kept_slices_tell_the_book_a_fresh_build_tells(session: AsyncSession, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ledger_parts, "CHANGE_GRID", 8)
    monkeypatch.setattr(ledger_parts, "HAPPENING_GRID", 1)
    incident, first, second = await duel(session, world)
    names = {first: "Arem", second: "Bessa", world.regions[0].id: world.regions[0].name}
    await told_book(session, names)
    folder = ledger_folder(url_of(session))
    kept = {path.name: path.stat().st_mtime_ns for path in folder.glob("*.meta")}
    third = await later_happening(session, world, first)
    names.update({third: "Corin", first: "Arem the Bold"})
    rumour = await session.scalar(select(RumourRow).where(RumourRow.incident_id == incident.id))
    assert rumour is not None
    rumour.fidelity = 7
    await session.flush()
    again = await told_book(session, names)
    reused = {path.name for path in folder.glob("*.meta") if kept.get(path.name) == path.stat().st_mtime_ns}
    assert any(name.startswith(f"happenings-{incident.id - 1}-{incident.id}-") for name in reused)
    assert any(name.startswith("changes-") for name in reused)
    shutil.rmtree(folder)
    assert again == await told_book(session, names)
    sections = again[0]
    assert isinstance(sections, list)
    told = [line for node, title, lines in sections if node == second and title == "History" for line in lines]
    assert any("Arem the Bold" in line and "fidelity 7%" in line for line in told)


async def test_a_rewritten_past_retells_every_kept_change(session: AsyncSession, world: CoreWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ledger_parts, "CHANGE_GRID", 8)
    _incident, first, second = await duel(session, world)
    names = {first: "Arem", second: "Bessa", world.regions[0].id: world.regions[0].name}
    before = await told_book(session, names)
    folder = ledger_folder(url_of(session))
    kept = {path.name for path in folder.glob("changes-*.meta")}
    renew_past(url_of(session))
    assert await told_book(session, names) == before
    assert kept and not kept & {path.name for path in folder.glob("changes-*.meta")}


async def test_a_happening_with_a_crowd_of_victims_counts_them_in_each_entry_and_names_them_once(session: AsyncSession, world: CoreWorld) -> None:
    incident, first, second = await duel(session, world)
    names = {first: "Arem", second: "Bessa", world.regions[0].id: world.regions[0].name}
    victims = []
    for number in range(CROWD_NAMED_UP_TO + 3):
        victim = await mortal(session, f"Fallen {number:02d}", world, world.regions[0].id)
        names[victim.id] = victim.name
        victims.append(victim.id)
        session.add(IncidentParticipantRow(incident_id=incident.id, node_id=victim.id, role=IncidentRole.VICTIM, position=number + 2))
    await session.flush()
    index = TypedIndex(names)
    book = await add_history_sections(session, index)
    line = next(section for section in index.of(victims[0]) if section.title == "History").lines[0]
    assert f"{CROWD_NAMED_UP_TO + 2} victims" in line and not any(names[victim] in line for victim in victims[1:])
    rows = [row for table in await record_tables(session, book) for row in table.rows if len(row) > 2 and row[2] == "Arem fought Bessa for honour."]
    assert rows and all(names[victim] in " ".join(rows[0]) for victim in victims)


async def test_a_happening_told_by_its_steps_only_is_named_by_its_first_party(session: AsyncSession, world: CoreWorld) -> None:
    leader = await mortal(session, "Delver", world, world.regions[0].id)
    incident = IncidentRow(kind="expedition.delve", epoch=1, year=12, world_id=world.world.id, magnitude=1, locked=[])
    session.add(incident)
    await session.flush()
    session.add(IncidentParticipantRow(incident_id=incident.id, node_id=leader.id, role=IncidentRole.LEADER, position=0))
    await session.flush()
    bindings = await ledger_parts.bindings_of(session, {leader.id: leader.name})
    assert bindings.line(incident.id) == "The delve of Delver (movement)"
