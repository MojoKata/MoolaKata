"""The data version (docs/schema.md §8) and the budget months kept under it (requirements
S7.3.10)."""

import datetime as dt

import pytest
from sqlalchemy import update
from test_accounts import add
from test_budgets import month, plan, row, setup_budget

from moolakata import budgets, clock
from moolakata.budgets import cache
from moolakata.store import data_version
from moolakata.store.entities.accounts import Transaction
from moolakata.store.entities.budgets import Budget
from moolakata.store.tables import metadata

T0 = dt.datetime(2026, 10, 20, 15, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def _triggers(s) -> dict[str, str]:
    rows = s.connection().exec_driver_sql(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'"
    )
    return {name: sql for name, sql in rows}


def test_every_table_moves_the_version_or_says_why(server):
    """A write to any table but those declared otherwise moves the version: three triggers
    each, as the declarations make them, and none on a table declared not an input."""
    wanted = set(data_version.create_all_sql(metadata))
    with server.db.read(unscoped="test") as s:
        have = _triggers(s)
    made = {sql for name, sql in have.items() if name.startswith(data_version.PREFIX)}
    assert made == wanted
    inputs = {t.name for t in data_version.inputs(metadata)}
    for t in metadata.sorted_tables:
        ours = {n for n in have if n.startswith(f"{data_version.PREFIX}{t.name}_")}
        if t.name in inputs:
            assert len(ours) == 3, t.name
        else:
            assert t.info["notFigures"].strip(), t.name
            assert not ours, t.name


def test_only_the_generated_triggers_are_dropped(tmp_path):
    """schema.md §8.4: the triggers dropped before a migration are the generated ones, named
    by their prefix as written; a trigger whose name differs from it anywhere is left."""
    from moolakata.store.db import make_engine

    engine = make_engine(tmp_path / "plain.db", None)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE t (x)")
            for name in ("dataVersion_t_insert", "dataVersionXt_mine"):
                conn.exec_driver_sql(
                    f'CREATE TRIGGER "{name}" AFTER INSERT ON t BEGIN SELECT 1; END'
                )
            assert data_version.drop_all_sql(conn) == [
                'DROP TRIGGER IF EXISTS "dataVersion_t_insert"'
            ]
    finally:
        engine.dispose()


def test_a_write_moves_the_version_when_it_commits(server, frozen):
    c, acct, _, _ = setup_budget(server)
    t = add(c, acct["id"], "-50.00", "2026-10-03", payee="Kroger")
    with server.db.read(unscoped="test") as s:
        before = data_version.read(s)
    with server.db.tx(unscoped="test") as w:
        w.execute(update(Transaction).where(Transaction.id == t["id"]).values(amount=-80))
        with server.db.read(unscoped="test") as s:
            assert data_version.read(s) == before  # not committed: no one else sees it
        assert data_version.read(w) == before + 1
    with server.db.read(unscoped="test") as s:
        assert data_version.read(s) == before + 1


def test_a_month_worked_out_during_a_write_is_kept_under_the_older_version(server, frozen):
    """The race the generation had: a read between a write's flush and its commit worked the
    month out without the write and kept it as if after it."""
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    t = add(
        c, acct["id"], "-50.00", "2026-10-03", payee="Kroger", categoryId=cat["Food › Groceries"]
    )
    jane = c.get("/ui/api/session").json()["user"]["id"]
    cache.clear()
    with server.db.tx(unscoped="test") as w:
        w.execute(update(Transaction).where(Transaction.id == t["id"]).values(amount=-80))
        w.flush()
        with server.db.read(unscoped="test") as s:
            m = budgets.month_view(s, s.get(Budget, b["id"]), dt.date(2026, 10, 1), T0.date(), jane)
            assert [r.actual for r in m.rows if r.label == "Food"] == [50]
    assert row(month(c, b, "2026-10"), "Food")["actual"] == "80.00"


def test_writes_outside_the_orm_are_seen_and_refresh_works_again(server, frozen):
    c, acct, cat, b = setup_budget(server)
    plan(c, b, "2026-10-01", [{"categoryId": cat["Food"], "amount": "300.00"}])
    t = add(
        c, acct["id"], "-50.00", "2026-10-03", payee="Kroger", categoryId=cat["Food › Groceries"]
    )
    assert row(month(c, b, "2026-10"), "Food")["actual"] == "50.00"
    with server.db.tx(unscoped="test") as s:
        s.execute(update(Transaction).where(Transaction.id == t["id"]).values(amount=-80))
    assert row(month(c, b, "2026-10"), "Food")["actual"] == "80.00"
    r = c.post(f"/ui/api/budgets/{b['id']}/refresh", params={"month": "2026-10"})
    assert r.status_code == 200, r.text
    assert row(r.json(), "Food")["actual"] == "80.00"


def test_only_a_reads_months_are_kept(server, frozen):
    c, _, _, b = setup_budget(server)
    jane = c.get("/ui/api/session").json()["user"]["id"]
    cache.clear()
    with server.db.tx(unscoped="test") as w:
        budgets.month_view(w, w.get(Budget, b["id"]), dt.date(2026, 10, 1), T0.date(), jane)
    assert len(cache._months) == 0
    with server.db.read(unscoped="test") as s:
        budgets.month_view(s, s.get(Budget, b["id"]), dt.date(2026, 10, 1), T0.date(), jane)
    assert len(cache._months) == 1


def test_a_month_is_never_worked_out_in_a_users_session(server, frozen):
    """S7.1.1: the viewer decides only which accounts count, so a month kept under them is
    the same whoever's session asked; one scoped to a user, which would drop the owner's
    accounts not shared with them, is refused."""
    from moolakata.store.scoping import Unscoped

    c, _, _, b = setup_budget(server)
    jane = c.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=jane) as s, pytest.raises(Unscoped):
        budgets.month_view(s, s.get(Budget, b["id"]), dt.date(2026, 10, 1), T0.date(), jane)


def test_a_kept_month_that_differs_from_its_data_is_caught(server, frozen):
    """CHECK, on in every test, works a kept month out again and fails on a difference."""
    c, _, _, b = setup_budget(server)
    jane = c.get("/ui/api/session").json()["user"]["id"]
    cache.clear()
    month(c, b, "2026-10")
    ((key, kept),) = list(cache._months.items())
    cache._months[key] = type(kept)(**{**kept.__dict__, "spent": kept.spent + 1})
    with server.db.read(unscoped="test") as s, pytest.raises(cache.Stale):
        budgets.month_view(s, s.get(Budget, b["id"]), dt.date(2026, 10, 1), T0.date(), jane)


# ---------- changeSeq (schema.md §8.6) ----------


def _stamp(s, table: str, key: str) -> int:
    return (
        s.connection()
        .exec_driver_sql(
            f'SELECT "changeSeq" FROM "{table}" WHERE id = ?',
            (key,),
        )
        .scalar_one()
    )


def test_every_table_that_crosses_a_link_has_its_stamp_and_index_and_no_other_does():
    """schema.md §8.6: `changeSeq` on each table a link sends, indexed, an input of the
    figures, never governed by a counter; on no other table."""
    from moolakata.store.tables._base import counter_of

    for t in metadata.sorted_tables:
        if t.name not in data_version.CROSSES:
            assert data_version.STAMP not in t.c, t.name
            continue
        col = t.c[data_version.STAMP]
        assert not col.nullable and counter_of(col) is None, t.name
        assert not t.info.get("notFigures"), t.name
        assert any(list(ix.columns) == [col] for ix in t.indexes), t.name
    assert {t.name for t in data_version.stamped(metadata)} == data_version.CROSSES
    data_version.stamp_columns(metadata)  # made once: a second call adds nothing
    assert [c.name for c in metadata.tables["Account"].c].count(data_version.STAMP) == 1


def test_the_database_has_each_stamps_index(server):
    with server.db.read(unscoped="test") as s:
        made = {
            r[0]
            for r in s.connection().exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
    assert {f"ix_{t}_changeSeq" for t in data_version.CROSSES} <= made


def test_a_row_is_stamped_with_the_version_its_write_moved_to_and_moves_it_once(server, frozen):
    """An insert and an update each stamp the row with the version they moved to, through the
    ORM or not; the stamp itself moves nothing again."""
    c, acct, _, _ = setup_budget(server)
    with server.db.read(unscoped="test") as s:
        before = data_version.read(s)
    t = add(c, acct["id"], "-50.00", "2026-10-03", payee="Kroger")
    with server.db.read(unscoped="test") as s:
        made, after = _stamp(s, "Transaction", t["id"]), data_version.read(s)
    assert before < made <= after
    with server.db.tx(unscoped="test") as w:
        w.execute(update(Transaction).where(Transaction.id == t["id"]).values(amount=-80))
    with server.db.read(unscoped="test") as s:
        assert data_version.read(s) == after + 1
        assert _stamp(s, "Transaction", t["id"]) == after + 1
    with server.db.tx(unscoped="test") as w:
        w.connection().exec_driver_sql(
            'UPDATE "Transaction" SET payee = ? WHERE id = ?', ("Aldi", t["id"])
        )
    with server.db.read(unscoped="test") as s:
        assert data_version.read(s) == after + 2
        assert _stamp(s, "Transaction", t["id"]) == after + 2


def test_an_insert_moves_the_version_once(server, frozen):
    """A row made outside the ORM is stamped too, and the stamp moves nothing again."""
    setup_budget(server)
    t = metadata.tables["Category"]
    cols = [c.name for c in t.c if c.name not in ("id", "changeSeq") and not c.computed]
    listed = ", ".join(f'"{c}"' for c in cols)
    # A copy of any row but for its name, which is unique beside its siblings: whichever row the
    # read finds first (CI's reversed run finds another), the copy breaks no constraint.
    copied = ", ".join("'Made outside the ORM'" if c == "name" else f'"{c}"' for c in cols)
    new_id = "Cat_00000000000000000000000000"
    with server.db.tx(unscoped="test") as w:
        before = data_version.read(w)
        w.connection().exec_driver_sql(
            f'INSERT INTO "Category" (id, {listed}) '
            f"SELECT '{new_id}', {copied} FROM \"Category\" LIMIT 1"
        )
        assert data_version.read(w) == before + 1
        assert _stamp(w, "Category", new_id) == before + 1


def test_a_soft_delete_is_a_write_its_row_is_stamped_with(server, frozen):
    """schema.md §8.6: a deletion crosses as its row's change."""
    from moolakata.ids import SYSTEM

    c, acct, _, _ = setup_budget(server)
    t = add(c, acct["id"], "-50.00", "2026-10-03", payee="Kroger")
    with server.db.tx(unscoped="test") as w:
        w.execute(
            update(Transaction)
            .where(Transaction.id == t["id"])
            .values(deletedAt=T0, deletedById=SYSTEM)
        )
    with server.db.read(unscoped="test") as s:
        assert _stamp(s, "Transaction", t["id"]) == data_version.read(s)


def test_a_relation_row_is_stamped_by_its_pair_of_keys():
    """A table with no id of its own (schema.md §1.2) is stamped by its primary key; a delete
    only moves the version."""
    sql = data_version._trigger(metadata.tables["TransactionTags"], "INSERT")
    assert '"transactionId" = NEW."transactionId" AND "tagId" = NEW."tagId"' in sql
    assert data_version._trigger(metadata.tables["TransactionTags"], "DELETE").count("UPDATE") == 1


def test_the_orm_never_reads_or_writes_the_stamp():
    from sqlalchemy import inspect

    from moolakata.store import mapping

    mapping.map_all()
    assert "changeSeq" not in inspect(Transaction).attrs
