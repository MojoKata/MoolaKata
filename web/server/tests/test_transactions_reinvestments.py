"""A typed reinvestment's income row follows the reinvestment's figures, each one changed
alone, and nothing else of it (requirements S2.4.8, S2.5, S2.7)."""

import pytest
from edits import asked, change, make, reconcile, saved
from test_accounts import _reinvesting, _rows, add
from test_loans_routes import _refused_at

from moolakata import ids
from moolakata import words as msg
from moolakata.store.entities.accounts import Instrument, Transaction


def _reinvested(c, a: str) -> dict:
    return add(c, a, "-50.00", "2026-09-04", kind="reinvest", symbol="VXUS", quantity="1",
               price="50", fees="0")  # fmt: skip


def _me(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def _income(c, a: str) -> dict:
    items = c.get(f"/ui/api/transactions?account={a}").json()["items"]
    return next(x for x in items if x["reinvestmentId"])


@pytest.mark.parametrize(
    ("field", "value", "row"),
    [
        ("amount", "-60.00", ("2026-09-04", "dividend", "60.00", "VXUS", None)),
        ("date", "2026-09-05", ("2026-09-05", "dividend", "50.00", "VXUS", None)),
        ("dividendType", "qualified", ("2026-09-04", "dividend", "50.00", "VXUS", "qualified")),
    ],
)
def test_a_reinvestments_income_follows_each_of_its_figures_changed_alone(
    server, field, value, row
):
    """S2.4.8: the income row is of the reinvestment's day, amount and dividend type, so a
    change of any one of them alone moves it too."""
    c, a = _reinvesting(server)
    t = _reinvested(c, a)
    saved(change(c, "Txn", t, **{field: value}))
    assert [r[:5] for r in _rows(c, a) if r[1] == "dividend"] == [row]


def test_a_reinvestment_changed_in_its_notes_leaves_its_income_row_alone(server):
    """S2.4.8, S2.7: a memo changed on the buy changes nothing its income row follows, so the
    row's own reconciled period is not asked about; the buy's isn't reconciled."""
    c, a = _reinvesting(server)
    t = _reinvested(c, a)
    saved(change(c, "Txn", _income(c, a), cleared=True))
    saved(change(c, "Recon", reconcile(c, a, "2026-09-30", "50.00"), finished=True))
    assert asked(change(c, "Txn", _income(c, a), memo="Sep")) == ["question.reconciled-changed"]
    t = c.get(f"/ui/api/transactions/{t['id']}").json()
    assert saved(change(c, "Txn", t, memo="Sep"))["memo"] == "Sep"


def test_a_reinvestments_income_row_is_made_with_its_payee_memo_and_cleared_mark_by_its_maker(
    server,
):
    """S2.4.8, S2.5.1: the one entry saves its income row with the buy's payee, memo and
    cleared mark (its notes, its own from then on), made by whoever typed the entry."""
    c, a = _reinvesting(server)
    add(c, a, "-50.00", "2026-09-04", kind="reinvest", symbol="VXUS", quantity="1", price="50",
        fees="0", payee="Vanguard", memo="Q3", cleared=True)  # fmt: skip
    income = _income(c, a)
    fields = ("payee", "payeeRaw", "memo", "cleared")
    assert {k: income[k] for k in fields} == {
        "payee": "Vanguard",
        "payeeRaw": "Vanguard",
        "memo": "Q3",
        "cleared": True,
    }
    with server.db.read(unscoped="test: who made the income row") as s:
        assert s.get(Transaction, income["id"]).createdById == _me(c)


def test_a_sweeps_reinvested_income_is_interest(server):
    """S2.5: interest reinvested, a sweep's (cash), is interest, not a dividend."""
    c, a = _reinvesting(server)
    with server.db.tx(unscoped="test: a sweep") as s:
        sweep = Instrument(id=ids.new_id("Instr"), symbol="SWEEP", instrumentClass="cash")
        s.add(sweep)
    add(c, a, "-3.10", "2026-09-30", kind="reinvest", instrumentId=sweep.id, quantity="3.1",
        price="1", fees="0")  # fmt: skip
    assert [r[1:5] for r in _rows(c, a) if r[1] != "deposit"] == [
        ("interest", "3.10", "SWEEP", None),
        ("reinvest", "-3.10", "SWEEP", None),
    ]
    # Its figures are the reinvestment's, refused in the words of the row it is (R3.11).
    r = change(c, "Txn", _income(c, a), amount="4.00")
    assert [e["message"] for e in r.json()["errors"]] == [
        msg.text(
            "row-from-reinvestment-fixed",
            {
                "row": "interest",
                "what": "figures",
                "with": "the reinvestment of SWEEP on Sep 30, 2026",
            },
        )
    ]


def test_a_reinvestment_is_refused_from_a_cent_in_and_kept_at_none(server):
    """R3.11: the buy is money out, the income what it spent; a cent in would be income below
    none, refused at the amount in its words. One of none is income of none, kept."""
    c, a = _reinvesting(server)
    r = make(c, "Txn", accountId=a, date="2026-09-04", amount="0.01", kind="reinvest",
             symbol="VXUS", quantity="1", price="50", fees="0")  # fmt: skip
    words = msg.text("reinvestment-amount-not-negative")
    assert _refused_at(r) == (422, [("amount", "reinvestment-amount-not-negative", words)])
    add(c, a, "0.00", "2026-09-04", kind="reinvest", symbol="VXUS", quantity="1", price="0",
        fees="0")  # fmt: skip
    assert [r[1:4] for r in _rows(c, a) if r[1] != "deposit"] == [
        ("dividend", "0.00", "VXUS"),
        ("reinvest", "0.00", "VXUS"),
    ]


def test_a_reinvestment_changed_or_retyped_asks_first_about_its_income_rows_reconciled_period(
    server,
):
    """S2.7, S2.4.8: the income row follows the buy, so a change of the buy's amount, or the
    buy typed as a plain buy (its income row then goes), asks about the row's reconciled
    period first; confirmed, the row is deleted by the one who changed the buy."""
    c, a = _reinvesting(server)
    t = _reinvested(c, a)
    saved(change(c, "Txn", _income(c, a), cleared=True))
    saved(change(c, "Recon", reconcile(c, a, "2026-09-30", "50.00"), finished=True))
    assert asked(change(c, "Txn", t, amount="-60.00")) == ["question.reconciled-changed"]
    assert asked(change(c, "Txn", t, kind="buy")) == ["question.reconciled-changed"]
    income = _income(c, a)
    saved(change(c, "Txn", t, confirm=True, kind="buy"))
    assert [r[1] for r in _rows(c, a)] == ["deposit", "buy"]
    with server.db.read(unscoped="test: who deleted the income row") as s:
        assert s.get(Transaction, income["id"]).deletedById == _me(c)
