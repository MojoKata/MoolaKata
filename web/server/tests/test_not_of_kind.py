"""R3.11's sweep: a save that sends a field its chosen kind doesn't have is refused at that
field, never taken and dropped, in the words every such refusal says; the same field left out
or sent empty is no field at all. Kind by kind, each of its foreign fields: an account's type, an
item's acquisition, valuation and account, a loan's type, a giving plan's target and income, an
organization's pledge, a transaction's kind and what it pays back."""

import datetime as dt
from decimal import Decimal as D

import pytest
from test_loans_routes import _body as loan_terms

from moolakata import ids, words
from moolakata import words as msg
from moolakata.errors import FieldError, Problem, not_of_kind
from moolakata.ui import accounts as UA
from moolakata.ui import giving as UG
from moolakata.ui import items as UI
from moolakata.ui import loans as UL
from moolakata.ui import transactions as UT

WORDS = msg.text("field-not-of-kind")

# A today no closing date here passes (S14.9.5).
TODAY = dt.date(2026, 10, 20)


def refused(field: str) -> list[tuple[str, str, str]]:
    return [(field, "field-not-of-kind", WORDS)]


def got(errors: list[FieldError], code: str = "field-not-of-kind") -> list[tuple[str, str, str]]:
    return [(e.field, e.code, e.message) for e in errors if e.code == code]


def raised(fn) -> list[FieldError]:
    try:
        fn()
    except Problem as p:
        return p.errors
    return []


# errors.not_of_kind


def test_the_words_are_moolakatas_own_for_every_field_not_of_its_kind():
    assert words.text("field-not-of-kind") == WORDS


@pytest.mark.parametrize("empty", [None, "", []])
def test_a_field_left_empty_is_not_sent(empty):
    assert not_of_kind({"place": empty}) == []


@pytest.mark.parametrize("value", ["Utah", 0, D(0), False, ["x"], " "])
def test_a_field_with_a_value_is_sent_and_refused_unless_its_kind_has_it(value):
    """0, a zero amount and off are values, never read as nothing sent."""
    errors = not_of_kind({"place": value, "form": value}, has=["form"])
    assert got(errors) == refused("place")


# An account's type (S1.2, S8.6, S1.6.1)


@pytest.mark.parametrize(
    ("type_", "field", "value"),
    [
        ("checking", "withdrawalsAMonth", 6),
        ("brokerage", "withdrawalsAMonth", 1),
        ("checking", "hsaCoverage", "self"),
        ("ira", "hsaCoverage", "family"),
        ("brokerage", "walletKeys", "xpub"),
        ("crypto-exchange", "gapLimit", 30),
    ],
)
def test_a_field_only_another_account_type_has_is_refused_at_it(type_, field, value):
    body = UA.AccountRecord(name="A", type=type_, **{field: value})
    assert got(UA._check(body, TODAY)) == refused(field)


@pytest.mark.parametrize(
    ("type_", "fields"),
    [
        ("savings", {"withdrawalsAMonth": 6}),
        ("money-market", {"withdrawalsAMonth": 6}),
        ("hsa", {"hsaCoverage": "self"}),
        ("crypto-wallet", {"gapLimit": 30}),
        ("checking", {"withdrawalsAMonth": None, "hsaCoverage": None, "walletKeys": ""}),
        ("checking", {"gapLimit": 20}),  # the gap limit every account has unsaid
    ],
)
def test_a_types_own_fields_and_empty_others_are_taken(type_, fields):
    assert got(UA._check(UA.AccountRecord(name="A", type=type_, **fields), TODAY)) == []


def test_a_change_is_refused_only_the_foreign_fields_it_sends():
    """A change's checks read what it sends (`sent`): one it leaves isn't judged."""
    body = UA.AccountRecord(name="A", type="checking", withdrawalsAMonth=6)
    assert got(UA._check(body, TODAY, {"name"})) == []
    assert got(UA._check(body, TODAY, {"withdrawalsAMonth"})) == refused("withdrawalsAMonth")


# An item's acquisition, valuation and account (S1.10.1, S1.10.2)


def _item(account_type: str = "collectibles", **kw) -> list[FieldError]:
    body = UI.ItemIn(name="Cup", acquiredOn=dt.date(2024, 1, 10), costBasis=D(1), **kw)
    return raised(lambda: UI._values(body, account_type))


@pytest.mark.parametrize(
    ("kw", "field"),
    [
        ({"heldFrom": dt.date(2001, 5, 1)}, "heldFrom"),
        ({"acquiredHow": "inherited", "heldFrom": dt.date(2001, 5, 1)}, "heldFrom"),
        ({"metal": "gold"}, "metal"),
        ({"unitWeight": D(1)}, "unitWeight"),
        ({"weightUnit": "ozt"}, "weightUnit"),
        ({"purity": ".999"}, "purity"),
        ({"sellPremium": D(2)}, "sellPremium"),
        ({"depreciationRate": D(12)}, "depreciationRate"),
        ({"valuation": "spot", "metal": "gold", "unitWeight": D(1), "weightUnit": "ozt",
          "purity": ".999", "depreciationRate": D(12)}, "depreciationRate"),
        ({"address": "1 Elm St"}, "address"),
        ({"closingCosts": D(0)}, "closingCosts"),
    ],
)  # fmt: skip
def test_a_field_another_item_has_is_refused_at_it(kw, field):
    assert got(_item(**kw)) == refused(field)


@pytest.mark.parametrize(
    ("account_type", "kw"),
    [
        ("collectibles", {"acquiredHow": "gift", "heldFrom": dt.date(2001, 5, 1)}),
        ("vehicle", {"valuation": "depreciation", "depreciationRate": D(12)}),
        ("precious-metals", {"valuation": "spot", "metal": "gold", "unitWeight": D(1),
                             "weightUnit": "ozt", "purity": ".999", "sellPremium": D(2)}),
        ("real-estate", {"address": "1 Elm St", "closingCosts": D(900)}),
        ("collectibles", {"sellPremium": D(0), "address": "", "heldFrom": None}),
    ],
)  # fmt: skip
def test_an_items_own_fields_and_empty_others_are_taken(account_type, kw):
    assert _item(account_type, **kw) == []


@pytest.mark.parametrize("field", ["proceeds", "saleFees"])
@pytest.mark.parametrize("value", [D(0), D(100)])
def test_proceeds_or_fees_without_a_sale_are_refused_at_them(field, value):
    """S1.10.5: they are a sale's, nothing without its day."""
    body = UI.ItemRecord(name="Cup", acquiredOn=dt.date(2024, 1, 10), costBasis=D(1),
                         accountId=ids.new_id("Acct"), **{field: value})  # fmt: skip
    assert got(raised(lambda: UI._sale_values(body))) == refused(field)


# A loan's type (S1.9)


@pytest.mark.parametrize(
    ("type_", "field", "value"),
    [
        *[("auto-loan", f, v) for f, v in (("escrowTax", D(0)), ("escrowInsurance", D(10)),
                                          ("pmi", D(5)), ("originalValue", D(300000)))],
        ("heloc", "pmi", D(5)),
        ("mortgage", "drawMonths", 120),
        ("auto-loan", "drawMonths", 0),
        ("student-loan", "securedById", "Item_x"),
        ("personal-loan", "securedById", "Item_x"),
    ],
)  # fmt: skip
def test_a_field_only_another_loan_type_has_is_refused_at_it(type_, field, value):
    assert got(UL._check(loan_terms(**{field: value}), type_)) == refused(field)


@pytest.mark.parametrize(
    ("type_", "field", "value"),
    [
        ("mortgage", "escrowTax", D(300)),
        ("mortgage", "originalValue", D(300000)),
        ("heloc", "drawMonths", 6),
        ("auto-loan", "securedById", "Item_x"),
        ("loan", "securedById", "Item_x"),
    ],
)
def test_a_loan_types_own_fields_are_taken(type_, field, value):
    assert got(UL._check(loan_terms(**{field: value}), type_)) == []


def test_points_on_another_loan_are_refused_each_at_its_field():
    sent = {"points": D(10), "pointsPaidOn": dt.date(2026, 1, 1), "pointsPurpose": "purchase"}
    errors = UL._check(loan_terms(**sent), "heloc")
    assert got(errors) == [x for f in sent for x in refused(f)]


# A giving plan's target and income, an organization's pledge (S7.9.1, S7.9.5)


@pytest.mark.parametrize(
    ("kw", "field"),
    [
        ({"targetKind": "amount", "amount": D(5000), "percent": D(10)}, "percent"),
        ({"targetKind": "percent", "percent": D(10), "amount": D(0)}, "amount"),
        ({"incomeBasis": "take-home", "income": D(90000)}, "income"),
    ],
)
def test_a_figure_the_giving_plan_doesnt_read_is_refused_at_it(kw, field):
    body = UG.PlanIn(year=2026, **kw)
    assert got(raised(lambda: UG._plan_checked(body))) == refused(field)


def test_an_amounts_plan_leaving_the_percentage_unsaid_is_taken():
    """The default percentage is a percentage plan's: one not sent is no field at all."""
    body = UG.PlanIn(year=2026, targetKind="amount", amount=D(5000))
    assert UG._plan_checked(body)["amount"] == D(5000)


def test_how_often_without_a_pledge_is_refused_at_it():
    body = UG.OrganizationIn(name="Food bank", pledgeEvery="month")
    assert got(raised(lambda: UG._org_values(body))) == refused("pledgeEvery")
    assert UG._org_values(UG.OrganizationIn(name="Food bank"))["pledgeEvery"] is None


# A transaction's kind, and what it pays back (S2.2, S2.5, S2.9, S8.6)


def _txn(kind: str, **kw) -> UT.TxnRecord:
    return UT.TxnRecord(accountId=ids.new_id("Acct"), date=dt.date(2026, 3, 2), kind=kind,
                        amount=D("-10"), **kw)  # fmt: skip


LOT = UT.TransferLot(acquiredOn=dt.date(2020, 1, 2), quantity=D(1))


@pytest.mark.parametrize(
    ("kind", "field", "value"),
    [
        ("withdrawal", "quantity", D(2)),
        ("dividend", "price", D(10)),
        ("interest", "fees", D(0)),
        ("buy", "costBasis", D(100)),
        ("sell", "transferLots", [LOT]),
        ("interest", "dividendType", "qualified"),
        ("buy", "contributionYear", 2026),
        ("withdrawal", "contributionSource", "employee"),
        ("buy", "splitRatio", D(2)),
        ("deposit", "right", "call"),
        ("deposit", "strike", D(100)),
        ("deposit", "expiry", dt.date(2026, 6, 19)),
        ("deposit", "multiplier", 100),
    ],
)
def test_a_field_another_kind_of_transaction_has_is_refused_at_it(kind, field, value):
    errors = UT._check(None, _txn(kind, **{field: value}), kind, "brokerage", fees_sent=False)
    assert got(errors) == refused(field)


@pytest.mark.parametrize(
    ("kind", "kw"),
    [
        ("transfer-in", {"symbol": "VTI", "quantity": D(1), "costBasis": D(10),
                         "transferLots": [LOT], "fees": D(0)}),
        ("reinvest", {"symbol": "VTI", "quantity": D(1), "price": D(10), "fees": D(0),
                      "dividendType": "qualified"}),
        ("deposit", {"contributionYear": 2025, "contributionSource": "employer"}),
        ("transfer", {"contributionYear": 2025}),
        ("withdrawal", {"quantity": None, "price": None, "transferLots": []}),
    ],
)  # fmt: skip
def test_a_kinds_own_fields_and_empty_others_are_taken(kind, kw):
    assert got(UT._check(None, _txn(kind, **kw), kind, "brokerage")) == []


def test_a_change_judges_the_fields_it_sends_and_every_one_once_its_kind_changes():
    """An import's field another kind has stays while the kind does (`sent`); a kind changed
    is judged whole, as a new transaction is."""
    body = _txn("dividend", quantity=D(2))
    check = lambda sent: got(UT._check(None, body, "dividend", "brokerage", sent=sent))  # noqa: E731
    assert check({"memo"}) == []
    assert check({"quantity"}) == refused("quantity")
    assert check({"kind"}) == refused("quantity")


@pytest.mark.parametrize("record", [_txn, lambda k, **kw: UT.SplitRecord(
    transactionId=ids.new_id("Txn"), amount=D("-10"), **kw)])  # fmt: skip
def test_who_owes_it_without_an_amount_to_pay_back_is_refused_at_it(record):
    body = record("withdrawal", owedBy="Acme")
    assert got(UT._check_reimbursable(body)) == refused("owedBy")
    body = record("withdrawal", owedBy="Acme", reimbursable=D(5))
    assert got(UT._check_reimbursable(body)) == []


# A connection's driver (S18.7)


def test_a_setting_another_driver_reads_is_refused_at_it_and_one_none_reads_too():
    from moolakata.ui import connections as UC

    errors = raised(lambda: UC._check_settings("schwab", {"appKey": "k", "url": "https://x"}))
    assert got(errors) == refused("settings.url")
    errors = raised(lambda: UC._check_settings("schwab", {"appKey": "k", "color": "red"}))
    assert [(e.field, e.code) for e in errors] == [("settings.color", "input.field-unknown")]
    assert UC._check_settings("schwab", {"appKey": " k ", "url": None}) == {"appKey": "k"}
