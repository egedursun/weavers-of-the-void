import importlib

from aerona.catalog.ended_columns import EXPLICIT, Settlement, column_rule
from aerona.db.base import Base
from aerona.db.profile_guard import NODE_TABLES


def node_columns() -> list[tuple[str, str, bool]]:
    importlib.import_module("aerona.db.tables")
    found: list[tuple[str, str, bool]] = []
    for table in Base.metadata.sorted_tables:
        keys = [column.name for column in table.primary_key.columns]
        for column in table.columns:
            if any(foreign.column.table.name in NODE_TABLES for foreign in column.foreign_keys):
                found.append((table.name, column.name, keys == [column.name]))
    return found


def test_every_node_column_of_every_table_says_whether_it_may_name_the_ended() -> None:
    unclassified = [f"{table}.{column}" for table, column, sole in node_columns() if column_rule(table, column, primary=sole) is None]
    assert unclassified == []


def test_every_settlement_names_a_column_that_exists_and_can_take_it() -> None:
    tables = Base.metadata.tables
    wrong: list[str] = []
    for (table, column), rule in EXPLICIT.items():
        found = tables.get(table)
        if found is None or column not in found.columns:
            wrong.append(f"{table}.{column} does not exist")
            continue
        if rule.settlement is Settlement.VACATE and not found.columns[column].nullable:
            wrong.append(f"{table}.{column} cannot be vacated")
        if rule.settlement is Settlement.CLOSE and (rule.closing is None or rule.closing.column not in found.columns):
            wrong.append(f"{table}.{column} closes no column of its table")
    assert wrong == []
