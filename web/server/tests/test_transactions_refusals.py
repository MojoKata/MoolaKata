"""A transaction's typed values refused in their own words (requirements S1.9.3, S2.1)."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import make
from test_accounts import new_account
from test_loans_routes import _mortgage_and_checking, _refused_at

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.store.entities.accounts import Loan

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def test_a_symbol_is_kept_in_capitals_and_its_32_characters_counted_so(server):
    """S2.1: a typed symbol is kept in capitals, at most 32 characters as kept: a letter that
    capitalizes to two counts as two."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Brokerage", type="brokerage")["id"]

    def buy(symbol: str):
        return make(c, "Txn", accountId=a, date="2026-09-04", kind="buy", amount="-10.00",
                    symbol=symbol, quantity="1", price="10", fees="0")  # fmt: skip

    r = buy("ß" * 17)
    assert _refused_at(r) == (
        422,
        [("symbol", "symbol-too-long", msg.text("symbol-too-long", {"most": 32}))],
    )
    r = buy("ß" * 16)
    assert r.status_code == 200, r.text
    assert r.json()["symbol"] == "SS" * 16


def test_a_loan_payment_under_a_dollar_before_the_start_is_refused_as_a_payment(server, frozen):
    """S1.9.3: money in to a loan is a payment, however small: 50 cents dated before the loan
    starts is refused in a payment's words, not a draw's."""
    c, _, loan = _mortgage_and_checking(server)
    r = make(c, "Txn", accountId=loan["id"], date="2025-12-31", amount="0.50", payee="Extra")
    words = msg.text("date-before-loan", {"what": "payment", "start": "2026-01-01"})
    assert _refused_at(r) == (422, [("date", "date-before-loan", words)])


def test_only_a_loan_accounts_terms_date_its_payments(server, frozen):
    """S1.9.3: only a loan's payments and draws are refused before its start. An account keeps
    its type, and terms are saved only for a loan, so a checking account never has terms; one
    given them by hand still takes money dated before them (the account's type is asked first)."""
    c, bank, _ = _mortgage_and_checking(server)
    with server.db.tx(unscoped="test: terms on an account that is no loan") as s:
        s.add(Loan(id=ids.new_id("Loan"), accountId=bank["id"], principal=D(1000),
                   startDate=dt.date(2026, 1, 1), termMonths=12, rate=D(6)))  # fmt: skip
    r = make(c, "Txn", accountId=bank["id"], date="2025-12-31", amount="-25.00", payee="Grocer")
    assert r.status_code == 200, r.text


def test_who_owes_spending_not_marked_to_be_paid_back_is_refused_with_every_other_refusal(
    server,
):
    """S2.9, R3.7, R3.11: who owes it is spending's to be paid back: sent without that, it is
    refused as no field of the kind, beside every other refusal of it (one too long too)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Checking")["id"]
    r = make(c, "Txn", accountId=a, date="2026-03-02", amount="-10.00", owedBy="x" * 81)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("owedBy", "owed-by-too-long"),
        ("owedBy", "field-not-of-kind"),
    ]
