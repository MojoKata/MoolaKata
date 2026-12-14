"""What a record can't be, the database refuses (docs/schema.md §5): each shape no save makes is
refused by a CHECK named for it, the same in the table declarations and in the database the
migrations make; a column every save sets is NOT NULL."""

import sqlite3

import pytest
from sqlalchemy import CheckConstraint

from moolakata.store.tables import metadata

# Each CHECK: (table, its name) -> (the columns it reads, rows a save makes, rows none makes).
SHAPES = {
    ("Projection", "ck_Projection_baseline"): (
        ("active", "baseline", "baselineAt"),
        [(0, None, None), (1, "{}", "2026-10-13T12:05:00.000000Z")],
        [(1, None, "t"), (1, "{}", None), (1, None, None), (0, "{}", None), (0, None, "t")],
    ),
    ("Link", "ck_Link_address"): (
        ("address", "role", "state"),
        [
            (None, "inviter", "invited"),
            (None, "inviter", "ended"),
            ("https://peer.test", "inviter", "requested"),
            ("https://peer.test", "joiner", "pending"),
            ("https://peer.test", "joiner", "ended"),
        ],
        [
            (None, "inviter", "requested"),
            (None, "inviter", "active"),
            (None, "inviter", "paused"),
            (None, "joiner", "pending"),
            (None, "joiner", "ended"),
        ],
    ),
    ("Link", "ck_Link_code"): (
        ("codeHash", "state"),
        [("h", "invited"), (None, "invited"), (None, "requested"), (None, "ended")],
        [("h", "requested"), ("h", "active"), ("h", "ended")],
    ),
    ("Link", "ck_Link_invited_kept"): (
        ("state", "deletedAt"),
        [("invited", None), ("ended", "t"), ("active", None)],
        [("invited", "t")],
    ),
    ("Connection", "ck_Connection_removed"): (
        ("state", "deletedAt"),
        [("ok", None), ("failing", None), ("removed", "t"), ("ok", "t")],
        [("removed", None)],
    ),
    ("Lot", "ck_Lot_basis"): (
        ("basisMissing", "costBasis"),
        [(1, None), (0, 0), (0, 12345)],
        [(1, 0), (1, 12345), (0, None)],
    ),
    ("Transaction", "ck_Transaction_sale_method"): (
        ("lotMethod", "kind"),
        [("fifo", "sell"), ("specific", "transfer-out"), (None, "buy"), ("hifo", "merger")],
        [(None, "sell"), (None, "transfer-out")],
    ),
}


def _check(table: str, name: str) -> CheckConstraint:
    (found,) = (
        c
        for c in metadata.tables[table].constraints
        if isinstance(c, CheckConstraint) and c.name == name
    )
    return found


@pytest.mark.parametrize(("table", "name"), SHAPES)
def test_a_shape_no_save_makes_is_refused_by_its_named_check(table, name):
    """Declared as written, the CHECK takes each row a save makes and refuses each other,
    naming itself in the refusal."""
    columns, made, never = SHAPES[table, name]
    listed = ", ".join(f'"{c}"' for c in columns)
    marks = ", ".join("?" for _ in columns)
    with sqlite3.connect(":memory:") as conn:
        conn.execute(
            f'CREATE TABLE t ({listed}, CONSTRAINT "{name}" CHECK ({_check(table, name).sqltext}))'
        )
        conn.executemany(f"INSERT INTO t VALUES ({marks})", made)
        assert conn.execute("SELECT count(*) FROM t").fetchone() == (len(made),)
        for row in never:
            with pytest.raises(sqlite3.IntegrityError, match=f"CHECK constraint failed: {name}$"):
                conn.execute(f"INSERT INTO t VALUES ({marks})", row)


def test_the_database_refuses_each_shape_as_declared(db):
    """The migrations' tables carry each of those CHECKs, by name, as declared, and a budget's
    start month is NOT NULL."""
    with db.engine.connect() as conn:
        for table, name in SHAPES:
            sql = conn.exec_driver_sql(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).scalar()
            assert f'CONSTRAINT "{name}" CHECK ({_check(table, name).sqltext})' in sql, name
        columns = conn.exec_driver_sql('PRAGMA table_info("Budget")').fetchall()
        assert [c[3] for c in columns if c[1] == "startMonth"] == [1]
