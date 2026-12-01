from sqlalchemy import Enum as SqlEnum
from sqlalchemy import String

from aerona.core.grammar import fact_word
from aerona.db.base import Base
from aerona.db.tables.body import InjuryRow
from aerona.domain.enums.meta import LedgerOperation
from aerona.domain.enums.node import ActorKind
from aerona.services.books.records import MATERIAL_KEY_COLUMNS, ChangeLine, Ledger, enum_of


def test_a_changed_enum_value_is_told_in_words_for_every_enum_column() -> None:
    raw = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if isinstance(column.type, SqlEnum)
        and column.type.enum_class is not None
        and any("_" in fact_word(enum_of(table.name, column.name), str(member.value)) for member in column.type.enum_class)
    ]
    assert raw == []
    assert fact_word(enum_of(InjuryRow.__tablename__, "state"), "healed_scar") == "healed scar"


def test_a_changed_material_key_is_told_by_its_name() -> None:
    ledger = Ledger({}, materials={7: "Glassbone"})
    for key, told in (("calcified_tissue", "calcified tissue"), ("world:7", "Glassbone"), ("world:8", "a material of its own world")):
        change = ChangeLine(
            1,
            3,
            None,
            None,
            None,
            None,
            "item_profiles",
            "material",
            5,
            None,
            LedgerOperation.UPDATE,
            None,
            None,
            None,
            None,
            key,
            None,
            ActorKind.ENGINE,
            None,
            None,
            "5",
        )
        assert ledger.value_text(change, False) == told


def test_every_plain_text_material_column_is_told_by_its_name() -> None:
    plain = {
        (table.name, column.name)
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if "material" in column.name and isinstance(column.type, String) and not isinstance(column.type, SqlEnum)
    }
    assert plain <= MATERIAL_KEY_COLUMNS


def test_a_plain_text_key_is_told_in_words_and_a_name_is_kept() -> None:
    ledger = Ledger({})
    for key, told in (("steal_knowledge", "steal knowledge"), ("torture", "torture"), ("Old_Name", "Old_Name")):
        change = ChangeLine(
            1,
            3,
            None,
            None,
            None,
            None,
            "spy_networks",
            "last_operation",
            5,
            None,
            LedgerOperation.UPDATE,
            None,
            None,
            None,
            None,
            key,
            None,
            ActorKind.ENGINE,
            None,
            None,
            "5",
        )
        assert ledger.value_text(change, False) == told
