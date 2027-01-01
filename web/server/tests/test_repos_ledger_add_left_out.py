"""Add Them (requirements S1.9.3): the rows a loan's import left out, dated before the loan
starts, added once the start is moved on or before each, as the import would have added them,
and recorded in Activity as an import into the account (S10.8)."""

import datetime as dt
import json
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import saved, terms
from sqlalchemy import select
from test_accounts import add, new_account

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.importers.parsed import Row
from moolakata.store.entities.accounts import Import, ImportLeftOut, Transaction
from moolakata.store.entities.core import Activity
from moolakata.store.repos import ledger

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def _loan_with_rows_left_out(server):
    """Jane's checking and her mortgage starting Jan 1, 2026, with an OFX import of it that
    added two rows and left out two dated before the start: a payment with the file's id and a
    memo, and a draw with neither."""
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    bank = new_account(c, name="Checking")
    loan = new_account(c, name="Home", type="mortgage")
    saved(terms(c, loan["id"], principal="300000", startDate="2026-01-01", termMonths=360,
                rate="6"))  # fmt: skip
    payment = Row(dt.date(2025, 12, 15), "deposit", D("500.00"), "p1", "SERVICER", "December")
    draw = Row(dt.date(2025, 12, 20), "withdrawal", D("-25.00"), None, "SERVICER")
    with server.db.tx(unscoped="test") as s:
        imp = Import(id=ids.new_id("Imprt"), accountId=loan["id"], userId=jane.id, format="ofx",
                     fileName="home.ofx", fileHash="h", added=2)  # fmt: skip
        s.add(imp)
        s.flush()
        kept = [ledger.left_out(imp, r, dt.date(2026, 1, 1)) for r in (payment, draw)]
        s.add_all(kept)
    return c, jane.id, bank, loan, imp.id, [x.id for x in kept]


def test_rows_added_from_those_left_out_are_the_files_rows_by_who_added_them(server, frozen):
    """S1.9.3: a row left out names its place among those asked when it isn't one of them, in
    words counting the rows kept; one dated on the start day fits. Each row added is the file's
    row as the import would have added it (its id in the file, memo and payee), made by who
    added it, linked to its other half in the owner's checking (S1.7), and the kept row is let
    go by them; the import counts them on top of those it added. Activity records it as an
    import of them into the loan by its owner (S10.8)."""
    c, jane, bank, loan, imp, (payment, draw) = _loan_with_rows_left_out(server)
    debit = add(c, bank["id"], "-500.00", "2025-12-15", payee="Mortgage")
    path = f"/ui/api/imports/{imp}/left-out"
    r = c.post(path, json={"rows": [draw, "ImpLO_x"]})
    got = [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]
    assert (r.status_code, got) == (
        422,
        [("rows.1", "row-unknown", msg.text("row-unknown", {"kept_count": 2}))],
    )
    # The start moved to the payment's own day: both fit now.
    saved(terms(c, loan["id"], startDate="2025-12-15"))
    assert c.post(path, json={"rows": [draw, payment]}).json() == []
    with server.db.tx(unscoped="test") as s:
        on_loan = select(Transaction).where(Transaction.accountId == loan["id"])
        made = s.scalars(on_loan.order_by(Transaction.date)).all()
        rows = [(x.date, x.kind, x.amount, x.payeeRaw, x.memo, x.fitId) for x in made]
        assert rows == [
            (dt.date(2025, 12, 15), "deposit", D("500.00"), "SERVICER", "December", "p1"),
            (dt.date(2025, 12, 20), "withdrawal", D("-25.00"), "SERVICER", None, None),
        ]
        assert [(x.importId, x.createdById) for x in made] == [(imp, jane), (imp, jane)]
        assert (made[0].transferId, made[1].transferId) == (debit["id"], None)
        assert s.get(Transaction, debit["id"]).transferId == made[0].id
        let_go = [s.get(ImportLeftOut, i) for i in (payment, draw)]
        assert [(x.deleted, x.deletedById) for x in let_go] == [(True, jane), (True, jane)]
        assert s.get(Import, imp).added == 4
        [entry] = s.scalars(select(Activity).where(Activity.kind == "account.imported")).all()
        assert (entry.actorId, entry.subjectKind, entry.subjectId, entry.ownerId) == (
            jane, "account", loan["id"], jane
        )  # fmt: skip
        # Rows are only added here: none matched or changed, as an import's entry says.
        assert json.loads(entry.detail) == {"added": 2, "matched": 0, "changed": 0, "format": "ofx"}
    seen = c.get("/ui/api/activity", params={"account": loan["id"]}).json()["items"]
    assert [x["text"] for x in seen if x["kind"] == "account.imported"] == [
        "Jane imported 2 new transactions into Home"
    ]
