"""The accounts tables' enumerated columns (docs/schema.md): each takes only the values of its
list, refused by a CHECK named for it, the same in the table declarations and in the database
the migrations make."""

import sqlite3

import pytest
from sqlalchemy import CheckConstraint

from moolakata.store.tables import accounts, metadata

# Each enumerated column of `tables/accounts.py`: (table, column) -> (its CHECK's name, values).
ENUMERATED = {
    ("Category", "kind"): ("ck_Category_kind", ("expense", "income", "savings", "transfer")),
    ("Account", "type"): ("ck_Account_type", accounts.ACCOUNT_TYPES),
    ("Account", "lotMethod"): ("ck_Account_lot_method", accounts.LOT_METHODS),
    ("Instrument", "instrumentClass"): (
        "ck_Instrument_instrument_class",
        accounts.INSTRUMENT_CLASSES,
    ),
    ("Import", "format"): ("ck_Import_format", ("ofx", "csv", "statement", "kept")),
    ("CorporateAction", "kind"): (
        "ck_CorporateAction_kind",
        ("split", "symbol-change", "spin-off", "merger"),
    ),
    ("Transaction", "kind"): ("ck_Transaction_kind", accounts.TXN_KINDS),
    ("Anchor", "source"): (
        "ck_Anchor_source",
        ("running-balance", "ofx", "statement", "typed", "statement-value"),
    ),
    ("TransferMatch", "state"): ("ck_TransferMatch_state", ("proposed", "confirmed", "rejected")),
}


def _check(table: str, name: str) -> CheckConstraint:
    (found,) = (
        c
        for c in metadata.tables[table].constraints
        if isinstance(c, CheckConstraint) and c.name == name
    )
    return found


@pytest.mark.parametrize(("table", "column"), ENUMERATED)
def test_an_enumerated_column_takes_only_its_values_refused_by_its_named_check(table, column):
    """Declared as written, the CHECK accepts each listed value and refuses any other (another
    case included), naming itself in the refusal."""
    name, values = ENUMERATED[table, column]
    check = _check(table, name)
    with sqlite3.connect(":memory:") as conn:
        conn.execute(
            f'CREATE TABLE t ("{column}" TEXT, CONSTRAINT "{name}" CHECK ({check.sqltext}))'
        )
        conn.executemany("INSERT INTO t VALUES (?)", [(v,) for v in values])
        assert [r[0] for r in conn.execute("SELECT * FROM t")] == list(values)
        for other in ("unlisted", values[0].upper(), f"{values[0]} "):
            with pytest.raises(sqlite3.IntegrityError, match=f"CHECK constraint failed: {name}$"):
                conn.execute("INSERT INTO t VALUES (?)", (other,))


def test_the_database_checks_each_enumerated_column_as_declared(db):
    """The migrations' tables carry each of those CHECKs, by name, with the declared list."""
    with db.engine.connect() as conn:
        for (table, _), (name, _) in ENUMERATED.items():
            sql = conn.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).scalar()
            assert f'CONSTRAINT "{name}" CHECK ({_check(table, name).sqltext})' in sql, name
