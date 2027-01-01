"""Options (requirements S3.2, S3.3): the four trades, short options as negative lots, and
their gains at close or expiry."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import change, create, make, option_trade, plain, remove, saved
from test_accounts import add, new_account

from moolakata import clock, money
from moolakata import words as msg
from moolakata import words as table
from moolakata.ids import SYSTEM

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def jane(server, frozen):
    make_user(server, "jane")
    return sign_in(server, "jane")


def opt(
    c,
    acct,
    action,
    day,
    premium,
    contracts="1",
    right="put",
    strike="480",
    expiry="2026-11-20",
    fees="0.65",
    **kw,
):
    return option_trade(c, acct, day, action, "msft", right, strike, expiry, contracts, premium,
                        fees, **kw)  # fmt: skip


def test_a_short_put_is_a_negative_lot_and_realizes_at_close(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    t = saved(opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", contracts="2"))
    assert t["amount"] == "1279.35", "2 × 100 × 6.40 less 0.65"
    v = jane.get("/ui/api/positions").json()
    row = v["open"][0]
    assert row["symbol"] == "MSFT 20NOV26 480 P" and row["side"] == "short"
    assert row["underlyingSymbol"] == "MSFT", "a split of it reaches the option (S3.10.1)"
    assert row["quantity"] == "-2.0" and row["cost"] == "-1279.35"
    r = opt(jane, brk["id"], "buy-to-close", "2026-10-01", "2.10", contracts="2")
    assert saved(r)["amount"] == "-420.65"
    v = jane.get("/ui/api/positions").json()
    assert v["open"] == []
    closed = v["closed"][0]
    assert closed["realized"] == "858.70" and closed["how"] == "bought back"


def test_a_long_call_closes_or_expires(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(
        jane,
        brk["id"],
        "buy-to-open",
        "2026-08-01",
        "3.00",
        right="call",
        strike="500",
        contracts="3",
        fees="0",
    )
    opt(
        jane,
        brk["id"],
        "sell-to-close",
        "2026-09-01",
        "5.00",
        right="call",
        strike="500",
        contracts="1",
        fees="0",
    )
    v = jane.get("/ui/api/positions").json()
    assert v["open"][0]["quantity"] == "2.0"
    assert v["closed"][0]["realized"] == "200.00"
    too_many = opt(
        jane,
        brk["id"],
        "sell-to-close",
        "2026-09-02",
        "5.00",
        right="call",
        strike="500",
        contracts="5",
    )
    assert too_many.status_code == 422
    assert too_many.json()["errors"][0]["code"] == "close-contracts-not-held"


def test_an_option_trade_is_made_with_its_contract_and_an_end_by_settling(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    r = create(jane, "Txn", accountId=brk["id"], date="2026-09-01", amount="100",
               kind="expire", symbol="MSFT", quantity="1")  # fmt: skip
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "kind-option-elsewhere"
    bad = opt(jane, brk["id"], "sell-to-open", "2026-09-02", "1", contracts="1.5", right="straddle")
    assert {e["field"] for e in bad.json()["errors"]} == {"quantity", "right"}
    r = create(jane, "Txn", accountId=brk["id"], date="2026-09-02", amount="100",
               kind="sell-to-open", symbol="MSFT", right="put", strike="480",
               expiry="2026-11-20", quantity="1", price="6.40")  # fmt: skip
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "amount-mismatch"


def _held(c, acct, symbol):
    return next(
        (r for r in c.get("/ui/api/positions").json()["open"] if r["symbol"] == symbol), None
    )


def test_a_short_put_assigned_folds_the_credit_into_the_stock_basis(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", contracts="1", fees="0")
    put = _held(jane, brk["id"], "MSFT 20NOV26 480 P")
    r = jane.post(
        f"/ui/api/accounts/{brk['id']}/options/{put['instrumentId']}/settle",
        json={"how": "assign", "date": "2026-11-20", "contracts": "1"},
    )
    assert r.status_code == 201, r.text
    end, stock = r.json()
    assert end["kind"] == "assign" and stock["amount"] == "-48000.00"
    msft = _held(jane, brk["id"], "MSFT")
    assert msft["quantity"] == "100.0" and msft["cost"] == "47360.00", "48,000 less the 640 credit"
    assert _held(jane, brk["id"], "MSFT 20NOV26 480 P") is None
    assert (
        jane.post(
            f"/ui/api/accounts/{brk['id']}/options/{put['instrumentId']}/settle",
            json={"how": "assign", "date": "2026-11-20", "contracts": "1"},
        ).status_code
        == 422
    )


def test_an_option_settled_in_a_filed_year_is_asked_first_and_kept_once_confirmed(jane):
    """S2.8.2: an expiry recorded in 2025, a year whose return is filed, moves its gains: it is
    refused with the filed year's question until the request confirms it."""
    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(jane, brk["id"], "sell-to-open", "2025-09-02", "6.40", expiry="2025-11-21", fees="0")
    put = _held(jane, brk["id"], "MSFT 21NOV25 480 P")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = make(jane, "TaxBk", year=2025, filers=[me]).json()
    r = make(jane, "Filng", bookId=book["id"], jurisdiction="federal", form="1040",
             progress="filed", filedOn="2026-04-10")  # fmt: skip
    assert r.status_code == 200, r.text
    url = f"/ui/api/accounts/{brk['id']}/options/{put['instrumentId']}/settle"
    body = {"how": "expired", "date": "2025-11-21", "contracts": "1"}
    r = jane.post(url, json=body)
    assert r.status_code == 409 and r.json()["code"] == "confirmation-needed", r.text
    assert _held(jane, brk["id"], "MSFT 21NOV25 480 P") is not None, "refused: as it was"
    r = jane.post(url, json=body, params={"confirm": "true"})
    assert r.status_code == 201, r.text
    assert _held(jane, brk["id"], "MSFT 21NOV25 480 P") is None


def test_an_assignment_follows_its_opening_trade_and_goes_with_its_stock_trade(server, jane):
    # The premium is folded in at replay, so a change to the opening trade (a re-import
    # with a corrected amount) follows through; deleting the assignment deletes its stock trade.
    from moolakata.store.entities.accounts import Transaction

    brk = new_account(jane, name="Brokerage", type="brokerage")
    sold = saved(opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", fees="0"))
    put = _held(jane, brk["id"], "MSFT 20NOV26 480 P")
    end, stock = jane.post(
        f"/ui/api/accounts/{brk['id']}/options/{put['instrumentId']}/settle",
        json={"how": "assign", "date": "2026-11-20", "contracts": "1"},
    ).json()
    with server.db.tx(unscoped="test") as s:
        s.get(Transaction, sold["id"]).amount = D("700.00")
    assert _held(jane, brk["id"], "MSFT")["cost"] == "47300.00"
    r = remove(jane, "Txn", end)
    assert r.status_code == 200, r.text
    assert _held(jane, brk["id"], "MSFT") is None
    assert _held(jane, brk["id"], "MSFT 20NOV26 480 P") is not None
    items = jane.get("/ui/api/transactions", params={"accountId": brk["id"]}).json()["items"]
    assert stock["id"] not in {t["id"] for t in items}
    assert end["id"] not in {t["id"] for t in items}


def test_a_short_call_assigned_adds_its_credit_to_the_proceeds(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(
        jane,
        brk["id"],
        "-40000.00",
        "2025-01-02",
        kind="buy",
        symbol="MSFT",
        quantity="100",
        price="400",
    )
    opt(jane, brk["id"], "sell-to-open", "2026-09-02", "5.00", right="call", strike="450", fees="0")
    call = _held(jane, brk["id"], "MSFT 20NOV26 450 C")
    jane.post(
        f"/ui/api/accounts/{brk['id']}/options/{call['instrumentId']}/settle",
        json={"how": "assign", "date": "2026-11-20", "contracts": "1"},
    )
    closed = next(
        r for r in jane.get("/ui/api/positions").json()["closed"] if r["symbol"] == "MSFT"
    )
    assert closed["proceeds"] == "45500.00" and closed["realized"] == "5500.00"
    assert closed["term"] == "long"


def test_a_long_call_exercised_adds_its_premium_to_the_basis(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(jane, brk["id"], "buy-to-open", "2026-09-02", "3.00", right="call", strike="450", fees="0")
    call = _held(jane, brk["id"], "MSFT 20NOV26 450 C")
    jane.post(
        f"/ui/api/accounts/{brk['id']}/options/{call['instrumentId']}/settle",
        json={"how": "exercise", "date": "2026-11-20", "contracts": "1"},
    )
    assert _held(jane, brk["id"], "MSFT")["cost"] == "45300.00"


@pytest.mark.parametrize(
    ("side", "right", "how", "word", "payee"),
    [
        ("sell-to-open", "put", "assign", "assignment", "MSFT 20 Nov 26 480 P"),
        ("buy-to-open", "call", "exercise", "exercise", "MSFT 20 Nov 26 480 C"),
    ],
)
def test_a_stock_trade_from_an_assignment_or_exercise_goes_only_with_it(
    server, jane, side, right, how, word, payee
):
    """S3.4: the stock trade alone isn't deleted, nor its figures changed, and says what it
    came with, by its contract and day; its notes change; deleting the assignment or exercise
    deletes it, both marked by who deleted them."""
    from moolakata.store.entities.accounts import Transaction

    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(jane, brk["id"], side, "2026-09-02", "6.40", right=right, fees="0")
    held = _held(jane, brk["id"], f"MSFT 20NOV26 480 {right[0].upper()}")
    r = jane.post(f"/ui/api/accounts/{brk['id']}/options/{held['instrumentId']}/settle",
                  json={"how": how, "date": "2026-11-20", "contracts": "1"})  # fmt: skip
    end, stock = r.json()
    told = msg.text(
        "trade-from-assignment-fixed", {"ending": f"the {word} of {payee} on Nov 20, 2026"}
    )
    assert _refused(remove(jane, "Txn", stock)) == [(None, "trade-from-assignment-fixed", told)]
    fixed = f"This trade came with the {word} of {payee} on Nov 20, 2026: change that."
    refused = msg.text(
        "trade-from-ending-fixed",
        {"what": "figures", "with": f"the {word} of {payee} on Nov 20, 2026"},
    )
    for field, value in (("quantity", "50"), ("amount", "-1.00"), ("date", "2026-11-21")):
        r = change(jane, "Txn", stock, **{field: value})
        assert _refused(r) == [(None, "trade-from-ending-fixed", refused)], field
    stock = saved(change(jane, "Txn", stock, memo="assigned early", cleared=True))
    assert (stock["memo"], stock["cleared"]) == ("assigned early", True)
    assert stock["figuresFixed"] == fixed, "the dialog shows why its figures are fixed"
    assert remove(jane, "Txn", end).status_code == 200
    assert _held(jane, brk["id"], "MSFT") is None
    with server.db.read(unscoped="test") as s:
        assert {s.get(Transaction, x["id"]).deletedById for x in (end, stock)} == {_me(jane)}


def test_a_stock_trade_from_an_assignment_is_never_paired_as_a_transfer(server, jane):
    """S3.4: an assignment's stock trade keeps what it came with as its figures: pairing it
    with another account's cash as a transfer is refused at `transferWithId`, in the words
    its figures are kept in."""
    brk = new_account(jane, name="Brokerage", type="brokerage")
    bank = new_account(jane, name="Bank", type="checking")
    opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", right="put", fees="0")
    held = _held(jane, brk["id"], "MSFT 20NOV26 480 P")
    r = jane.post(f"/ui/api/accounts/{brk['id']}/options/{held['instrumentId']}/settle",
                  json={"how": "assign", "date": "2026-11-20", "contracts": "1"})  # fmt: skip
    _, stock = r.json()
    cash = add(jane, bank["id"], "48000.00", "2026-11-20", kind="deposit")
    fixed = msg.text(
        "trade-from-ending-fixed",
        {"what": "pairing", "with": "the assignment of MSFT 20 Nov 26 480 P on Nov 20, 2026"},
    )
    r = change(jane, "Txn", stock, transferWithId=cash["id"])
    assert _refused(r) == [("transferWithId", "trade-from-ending-fixed", fixed)]


def test_out_of_the_money_expires_the_day_after(server, jane):
    from moolakata import options
    from moolakata.prices import refresh as pricing
    from moolakata.store.entities.accounts import Instrument

    pricing.install()
    from moolakata.store.entities.prices import Price

    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", expiry="2026-10-09", fees="0")
    opt(
        jane,
        brk["id"],
        "sell-to-open",
        "2026-09-02",
        "2.00",
        strike="530",
        expiry="2026-10-09",
        fees="0",
    )
    with server.db.tx(unscoped="test") as s:
        msft = s.query(Instrument).filter_by(symbol="MSFT").one()
        s.add(
            Price(
                instrumentId=msft.id,
                date=dt.date(2026, 10, 9),
                close=500,
                source="test",  # a price source's close
                fetchedAt=clock.now(),
                updatedAt=clock.now(),
            )
        )
    with server.db.tx(unscoped="test") as s:
        assert options.expire_due(s, dt.date(2026, 10, 13)) == 1, "the 480 put; the 530 is ITM"
    v = jane.get("/ui/api/positions").json()
    assert [r["symbol"] for r in v["open"]] == ["MSFT 09OCT26 530 P"]
    expired = next(r for r in v["closed"] if r["how"] == "expired")
    assert expired["realized"] == "640.00"
    from moolakata import alerts

    assert [(a.kind, a.titleCode, a.titleValues) for a in alerts.evaluate(server)] == [
        ("option-expired", "alert.option-expired-title", '{"symbol": "MSFT 09 Oct 26 530 P"}')
    ]


def test_each_option_trade_has_its_premium_pl_and_return(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], amount="100000.00", kind="deposit")
    # A short put: 2 sold at 5.00, 1 bought back at 2.00, the other expires.
    opt(jane, brk["id"], "sell-to-open", "2026-09-01", "5.00", contracts="2")
    opt(jane, brk["id"], "buy-to-close", "2026-09-15", "2.00")
    assert (
        opt(jane, brk["id"], "sell-to-open", "2026-09-02", "3.00", right="call").status_code == 200
    )
    r = jane.post(
        f"/ui/api/accounts/{brk['id']}/options/"
        + next(
            p["instrumentId"]
            for p in jane.get("/ui/api/positions").json()["open"]
            if p["symbol"].endswith("480 P")
        )
        + "/settle",
        json={"how": "expired", "date": "2026-10-01", "contracts": "1"},
    )
    assert r.status_code == 201, r.text
    rows = jane.get("/ui/api/positions/option-trades").json()["items"]
    put = next(x for x in rows if x["symbol"].endswith("480 P"))
    assert put["side"] == "short" and put["contracts"] == "2.0"
    assert (put["opened"], put["closed"], put["how"]) == ("2026-09-01", "2026-10-01", "expired")
    assert put["premiumIn"] == "999.35" and put["premiumOut"] == "200.65"
    assert put["pl"] == "798.70"
    assert put["capitalRequired"] == "96000.00", "480 a share on 200 shares, cash secured"
    assert put["returnPct"] == 0.83
    call = next(x for x in rows if x["symbol"].endswith("480 C"))
    assert call["closed"] is None and rows[0] is call, "open trades first"


def test_assigned_a_call_with_no_shares_opens_a_short_stock_lot(jane):
    # A short sale at the strike, not a sale without a lot; buying the shares closes it.
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2026-09-01", kind="deposit")
    opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", right="call", fees="0")
    call = _held(jane, brk["id"], "MSFT 20NOV26 480 C")
    r = jane.post(
        f"/ui/api/accounts/{brk['id']}/options/{call['instrumentId']}/settle",
        json={"how": "assign", "date": "2026-11-20", "contracts": "1"},
    )
    assert r.status_code == 201, r.text
    msft = _held(jane, brk["id"], "MSFT")
    assert msft["quantity"] == "-100.0" and msft["cost"] == "-48640.00"
    r = make(
        jane,
        "Txn",
        accountId=brk["id"],
        date="2026-11-23",
        amount="-47000.00",
        kind="buy",
        symbol="MSFT",
        quantity="100",
        price="470",
    )
    assert r.status_code == 200, r.text
    assert _held(jane, brk["id"], "MSFT") is None
    gains = jane.get("/ui/api/positions/gains", params={"by": "term"}).json()
    assert "1640.00" in str(gains), gains


def test_only_the_expiry_days_close_decides_an_expiry(server, jane):
    # S3.6: a close from before the expiry day decides nothing; the user is asked.
    from moolakata import options
    from moolakata.prices import refresh as pricing
    from moolakata.store.entities.accounts import Instrument
    from moolakata.store.entities.prices import Price

    pricing.install()
    brk = new_account(jane, name="Brokerage", type="brokerage")
    opt(jane, brk["id"], "sell-to-open", "2026-09-02", "6.40", expiry="2026-10-09", fees="0")
    with server.db.tx(unscoped="test") as s:
        msft = s.query(Instrument).filter_by(symbol="MSFT").one()
        s.add(
            Price(
                instrumentId=msft.id,
                date=dt.date(2026, 10, 8),
                close=500,
                source="test",  # a price source's close
                fetchedAt=clock.now(),
                updatedAt=clock.now(),
            )
        )
    with server.db.tx(unscoped="test") as s:
        assert options.expire_due(s, dt.date(2026, 10, 13)) == 0


def test_a_split_strike_is_rounded_to_the_thousandth():
    # S3.10.1: as the OCC prints it.
    from decimal import Decimal

    from moolakata.options.adjust import adjusted_strike

    assert adjusted_strike(Decimal("100"), Decimal("3")) == Decimal("33.333")
    assert adjusted_strike(Decimal("50"), Decimal("1.5")) == Decimal("33.333")
    assert adjusted_strike(Decimal("200"), Decimal("2")) == Decimal("100")


# ---------- each rule, with data that tells a wrong answer apart ----------


def test_a_symbol_is_upper_case_with_its_right_as_c_or_p():
    from moolakata import options

    day = dt.date(2026, 11, 20)
    assert options.symbol("msft", day, "call", D("482.50")) == "MSFT 20NOV26 482.5 C"
    assert options.symbol("msft", day, "put", D("480")) == "MSFT 20NOV26 480 P"


def test_an_occ_ticker_has_the_strike_in_thousandths_over_eight_digits():
    from types import SimpleNamespace as NS

    from moolakata import options

    day = dt.date(2026, 11, 20)
    put = NS(right="put", strike=D("480"), expiry=day)
    assert options.occ("MSFT", put) == "O:MSFT261120P00480000"
    call = NS(right="call", strike=D("33.333"), expiry=day)
    assert options.occ("MSFT1", call) == "O:MSFT1261120C00033333"


def test_in_the_money_is_past_the_strike_never_on_it():
    from types import SimpleNamespace as NS

    from moolakata import options

    prices = [D("479.99"), D("480"), D("480.01")]
    call, put = NS(right="call", strike=D("480")), NS(right="put", strike=D("480"))
    assert [options.in_the_money(call, p) for p in prices] == [False, False, True]
    assert [options.in_the_money(put, p) for p in prices] == [True, False, False]


def test_a_contract_is_made_once_with_its_terms_and_named_for_people(server):
    from moolakata import options

    day = dt.date(2026, 11, 20)
    with server.db.tx(unscoped="test") as s:
        call, cc = options.contract(s, "msft", "call", D("482.50"), day)
        assert call.symbol == "MSFT 20NOV26 482.5 C"
        assert call.name == "MSFT call 482.5, expiring Nov 20, 2026"
        assert (cc.right, cc.strike, cc.expiry, cc.multiplier) == ("call", D("482.50"), day, 100)
        put, pc = options.contract(s, "msft", "put", D("480"), day, multiplier=10)
        assert put.name == "MSFT put 480, expiring Nov 20, 2026" and pc.multiplier == 10
        put.name = "The hedge"  # a name given is kept
        again, same = options.contract(s, "MSFT", "put", D("480"), day)
        assert (again.id, same.id, again.name) == (put.id, pc.id, "The hedge")
        put_id = put.id
        pc.mark_deleted(SYSTEM)
    with server.db.tx(unscoped="test") as s:
        assert options.contract_of(s, put_id) is None, "a deleted contract is no contract"


def _plain(**kw):
    from types import SimpleNamespace as NS

    return NS(**({"deliverable": None, "deliverableCash": None, "underlyingId": "U",
                  "multiplier": 100} | kw))  # fmt: skip


def _parts(cash=None):
    """An adjusted contract: 100 shares of A, 50 of B, and its cash."""
    import json

    rows = [{"instrumentId": "A", "shares": "100"}, {"instrumentId": "B", "shares": 50}]
    return _plain(deliverable=json.dumps(rows), deliverableCash=cash)


def _book(monkeypatch, name, prices, *, owned, session=None):
    """valuation's `name` answered from `prices`, {(owner or None, instrument, day): Price},
    for the session given alone: the session to call with."""
    from moolakata import valuation

    session = session or object()

    def lookup(s, ids, day=None, **kw):
        assert s is session, "read in the caller's session"
        assert ("owner" in kw) == owned
        who = kw.get("owner")
        return {i: prices[who, i, day] for i in ids if (who, i, day) in prices}

    monkeypatch.setattr(valuation, name, lookup)
    return session


def test_the_market_close_is_the_underlyings_or_the_deliverables_worth_a_share(monkeypatch):
    # S3.6, S3.10.5: 100 A at 10 and 50 B at 3, and 25 in cash, over 100 shares: 11.75 a
    # share, as of the older of the two closes; a part without a close leaves it unknown.
    from moolakata import options
    from moolakata.valuation import Price

    day, before = dt.date(2026, 11, 20), dt.date(2026, 11, 19)
    closes = {
        (None, "U", day): Price(D("480.5"), before, "close"),
        (None, "A", day): Price(D("10"), day, "close"),
        (None, "B", day): Price(D("3"), before, "close"),
    }
    s = _book(monkeypatch, "closes", closes, owned=False)
    assert options.market_close(s, _plain(), day) == (D("480.5"), before)
    assert options.market_close(s, _plain(underlyingId="X"), day) is None
    assert options.market_close(s, _plain(), before) is None, "the day asked, no other"
    assert options.market_close(s, _parts(D("25")), day) == (D("11.75"), before)
    assert options.market_close(s, _parts(), day) == (D("11.5"), before), "no cash is none"
    del closes[None, "B", day]
    assert options.market_close(s, _parts(D("25")), day) is None


def test_a_contracts_worth_a_share_reads_its_owners_prices_that_day(monkeypatch):
    # S3.10.5, as the market close above, from the prices the owner sees on the day asked.
    from moolakata import options
    from moolakata.valuation import Price

    day, before = dt.date(2026, 11, 20), dt.date(2026, 11, 19)
    prices = {
        ("Usr_1", "U", day): Price(D("480.5"), before, "statement"),
        ("Usr_1", "A", day): Price(D("10"), day, "close"),
        ("Usr_1", "B", day): Price(D("3"), before, "trade"),
    }
    s = _book(monkeypatch, "prices", prices, owned=True)
    assert options.per_share(s, _plain(), day, "Usr_1") == (D("480.5"), before)
    assert options.per_share(s, _plain(), day, "Usr_2") is None
    assert options.per_share(s, _plain(), None, "Usr_1") is None
    assert options.per_share(s, _parts(D("25")), day, "Usr_1") == (D("11.75"), before)
    assert options.per_share(s, _parts(), day, "Usr_1") == (D("11.5"), before)
    assert options.per_share(s, _parts(), day, "Usr_2") is None
    assert options.per_share(s, _parts(), None, "Usr_1") is None


def test_a_deliverables_parts_are_weighed_by_value_or_by_shares_without_prices(monkeypatch):
    # S3.10.4: 100 A at 10 and 50 B at 30 weigh 1,000 to 1,500; with a price missing, 100
    # shares to 50. A contract never adjusted delivers its multiplier of the underlying.
    from types import SimpleNamespace as NS

    from moolakata import options
    from moolakata.store.entities.accounts import Instrument
    from moolakata.valuation import Price

    day = dt.date(2026, 11, 20)
    prices = {
        ("Usr_1", "A", day): Price(D("10"), day, "close"),
        ("Usr_1", "B", day): Price(D("30"), day, "close"),
    }
    s = NS(get=lambda kind, iid: NS(id=iid) if kind is Instrument else None)
    _book(monkeypatch, "prices", prices, owned=True, session=s)

    def weights(c, owner, when=day):
        return [(i.id, q, w) for i, q, w in options.deliverable(s, c, when, owner)]

    assert weights(_plain(multiplier=10), "Usr_1") == [("U", D(10), D(1))]
    assert weights(_parts(), "Usr_1") == [("A", D(100), D("0.4")), ("B", D(50), D("0.6"))]
    by_shares = [("A", D(100), D(100) / 150), ("B", D(50), D(50) / 150)]
    assert weights(_parts(), "Usr_2") == by_shares
    assert weights(_parts(), "Usr_1", None) == by_shares
    # Parts all worth nothing that day weigh nothing: the last part takes the strike.
    prices["Usr_1", "A", day] = prices["Usr_1", "B", day] = Price(D(0), day, "close")
    assert weights(_parts(), "Usr_1") == [("A", D(100), D(0)), ("B", D(50), D(0))]


def test_a_read_asks_for_each_contract_once(server):
    # A read over many accounts asks for an option's contract, or that a stock has none, once.
    from sqlalchemy import event

    from moolakata import options

    with server.db.tx(unscoped="test") as s:
        inst, c = options.contract(s, "msft", "put", D("480"), dt.date(2026, 11, 20))
        asked_for = [inst.id, c.underlyingId]
    with server.db.read(unscoped="test") as s:
        asked = []
        event.listen(s, "do_orm_execute", asked.append)
        first = [options.contract_of(s, i) for i in asked_for]
        again = [options.contract_of(s, i) for i in asked_for]
        assert len(asked) == 2 and first[1] is None
        assert [x and x.id for x in again] == [first[0].id, None]


def _ended(server, acct_id, symbol, how, contracts=None, terms=None):
    """options.settle as the route calls it, on Nov 20, 2026, after `terms` changes the
    contract: the account's owner, and each record made as its fields, with the basis of the
    lot it opened."""
    from types import SimpleNamespace as NS

    from moolakata import options
    from moolakata.store.entities.accounts import Account, Instrument, Lot

    keys = ("id", "kind", "amount", "payee", "instrumentId", "quantity", "price", "lotMethod",
            "proceedsAdjustment", "optionTransactionId", "createdById")  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        a = s.get(Account, acct_id)
        inst = s.query(Instrument).filter_by(symbol=symbol, deleted=False).one()
        if terms:
            terms(s, options.contract_of(s, inst.id))
        made = options.settle(s, a.ownerId, a, inst, how, dt.date(2026, 11, 20), contracts)
        s.flush()
        basis = {x.transactionId: x.costBasis for x in s.query(Lot).filter_by(accountId=a.id)}
        return a.ownerId, [
            NS(**{k: getattr(t, k) for k in keys}, basis=basis.get(t.id)) for t in made
        ]


def _adjusted(cash, *symbols):
    """Terms that adjust a contract to 10 shares of each of `symbols` and `cash` a contract."""

    def terms(s, c):
        import json

        from moolakata.store.repos import ledger as repo

        ids_ = [repo.instrument(s, x, None, "equity").id for x in symbols]
        c.deliverable = json.dumps([{"instrumentId": i, "shares": "10"} for i in ids_])
        c.deliverableCash = D(cash)

    return terms


@pytest.mark.parametrize(
    ("held", "how", "contracts", "error"),
    [
        ("shares", "assign", "1",
         ("instrumentId", "value-not-option", msg.text("value-not-option"))),
        ("closed", "expired", None,
         ("instrumentId", "instrument-not-open", msg.text("instrument-not-open"))),
        ("short", "assign", "3", ("contracts", "contracts-too-many",
         msg.text("contracts-too-many", {"held": 2}))),
        ("short", "assign", "0", ("contracts", "contracts-too-many",
         msg.text("contracts-too-many", {"held": 2}))),
        ("short", "exercise", "1",
         ("how", "short-option-exercise-refused", msg.text("short-option-exercise-refused"))),
        ("long", "assign", "1",
         ("how", "long-option-assign-refused", msg.text("long-option-assign-refused"))),
    ],
)  # fmt: skip
def test_a_settlement_refused_names_its_field_and_says_why(server, jane, held, how, contracts,
                                                          error):  # fmt: skip
    from moolakata.errors import Problem

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    symbol = "MSFT 20NOV26 480 P"
    if held == "shares":
        add(jane, brk, "-40000.00", "2026-08-03", kind="buy", symbol="MSFT", quantity="100",
            price="400")  # fmt: skip
        symbol = "MSFT"
    elif held == "long":  # one contract: a long position of 1 is long
        opt(jane, brk, "buy-to-open", "2026-09-02", "6.40", fees="0")
    else:
        opt(jane, brk, "sell-to-open", "2026-09-02", "6.40", contracts="2", fees="0")
        if held == "closed":
            opt(jane, brk, "buy-to-close", "2026-09-03", "6.40", contracts="2", fees="0")
    with pytest.raises(Problem) as e:
        _ended(server, brk, symbol, how, contracts and D(contracts))
    assert [(f.field, f.code, f.message) for f in e.value.errors] == [error]


def test_an_expiry_ends_every_contract_held_and_makes_nothing_else(server, jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "6.40", contracts="2", fees="0")
    owner, made = _ended(server, brk, "MSFT 20NOV26 480 P", "expired")
    assert [(t.kind, t.amount, t.quantity, t.payee, t.createdById) for t in made] == [
        ("expire", D(0), D(2), "Expired MSFT 20NOV26 480 P", owner)
    ]


def test_an_assignment_or_exercise_trades_the_shares_at_the_strike_and_says_which(server, jane):
    # S3.4: a short put assigned buys at the strike, opening a lot; a long put exercised sells
    # at it, by the account's lot method. Each names what it was, and is the user's.
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "6.40", strike="482.5", fees="0")
    opt(jane, brk, "buy-to-open", "2026-09-02", "3.00", strike="470", fees="0")
    owner, (end, buy) = _ended(server, brk, "MSFT 20NOV26 482.5 P", "assign")
    assert (end.kind, end.payee) == ("assign", "Assigned MSFT 20NOV26 482.5 P")
    assert (buy.kind, buy.amount, buy.quantity, buy.price) == ("buy", D("-48250"), 100, D("482.5"))
    assert (buy.payee, buy.lotMethod, buy.basis) == ("Buy MSFT at 482.5 (assigned)", None, D(48250))
    assert (buy.optionTransactionId, buy.proceedsAdjustment) == (end.id, None)
    assert (end.createdById, buy.createdById) == (owner, owner)
    owner, (end, sell) = _ended(server, brk, "MSFT 20NOV26 470 P", "exercise")
    assert (end.kind, end.payee) == ("exercise", "Exercised MSFT 20NOV26 470 P")
    assert (sell.kind, sell.amount, sell.quantity, sell.price) == ("sell", D(47000), 100, D(470))
    assert (sell.payee, sell.lotMethod, sell.basis) == (
        "Sell MSFT at 470 (exercised)",
        "fifo",
        None,
    )
    assert (sell.optionTransactionId, sell.proceedsAdjustment) == (end.id, None)
    assert (end.createdById, sell.createdById) == (owner, owner)


def test_an_adjusted_assignment_spreads_strike_and_cash_the_last_part_taking_the_rounding(
    server, jane
):
    # S3.10.4: 2 of 3 short puts at 100, adjusted to 10 shares each of three companies and
    # 0.50 a contract, without prices (a third each): the 20,000 paid is 6,666.67, 6,666.67
    # and 6,666.66, and the 1.00 of cash, which comes in as its own deposit, comes off the
    # bases as 0.33, 0.33 and 0.34, all of it.
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "1.00", contracts="3", strike="100", fees="0")
    terms = _adjusted("0.50", "AAA", "BBB", "CCC")
    owner, made = _ended(server, brk, "MSFT 20NOV26 100 P", "assign", D(2), terms)
    end, *buys, cash = made
    assert end.quantity == 2
    assert [(t.kind, t.amount, t.quantity, t.price, t.basis) for t in buys] == [
        ("buy", D("-6666.67"), 20, D("333.3335"), D("6666.34")),
        ("buy", D("-6666.67"), 20, D("333.3335"), D("6666.34")),
        ("buy", D("-6666.66"), 20, D("333.333"), D("6666.32")),
    ]
    assert [t.payee for t in buys] == [f"Buy {x} at 100 (assigned)" for x in ("AAA", "BBB", "CCC")]
    assert {(t.lotMethod, t.proceedsAdjustment, t.optionTransactionId) for t in buys} == {
        (None, None, end.id)
    }
    assert (cash.kind, cash.amount, cash.payee, cash.optionTransactionId) == (
        "deposit",
        D("1.00"),
        "Deliverable cash (assigned MSFT 20NOV26 100 P)",
        end.id,
    )
    assert {t.createdById for t in made} == {owner}


def test_an_adjusted_exercise_sells_each_part_its_cash_going_with_the_proceeds(server, jane):
    # S3.10.4: 2 long puts at 100 on the same three parts: each sold for a third of 20,000,
    # the 1.00 of cash delivered out of the account and off the proceeds, all of it.
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "buy-to-open", "2026-09-02", "1.00", contracts="2", strike="100", fees="0")
    terms = _adjusted("0.50", "AAA", "BBB", "CCC")
    owner, made = _ended(server, brk, "MSFT 20NOV26 100 P", "exercise", None, terms)
    end, *sells, cash = made
    assert [(t.kind, t.amount, t.proceedsAdjustment, t.lotMethod, t.basis) for t in sells] == [
        ("sell", D("6666.67"), D("-0.33"), "fifo", None),
        ("sell", D("6666.67"), D("-0.33"), "fifo", None),
        ("sell", D("6666.66"), D("-0.34"), "fifo", None),
    ]
    assert [t.payee for t in sells] == [
        f"Sell {x} at 100 (exercised)" for x in ("AAA", "BBB", "CCC")
    ]
    assert (cash.kind, cash.amount, cash.payee, cash.optionTransactionId, cash.createdById) == (
        "withdrawal",
        D("-1.00"),
        "Deliverable cash (exercised MSFT 20NOV26 100 P)",
        end.id,
        owner,
    )


def test_an_adjusted_assignment_weighs_its_parts_by_the_owners_prices_that_day(
    server, jane, monkeypatch
):
    # S3.10.4: 10 AAA at 30 and 10 BBB at 10 take three quarters and a quarter of the 10,000
    # paid; prices another day, or another owner's, would weigh them by shares, half each.
    from moolakata.store.entities.accounts import Account
    from moolakata.valuation import Price

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "1.00", strike="100", fees="0")
    with server.db.read(unscoped="test") as s:
        owner = s.get(Account, brk).ownerId
    adjust = _adjusted("0", "AAA", "BBB")

    def terms(s, c):
        from moolakata.store.repos import ledger as repo

        adjust(s, c)
        day = dt.date(2026, 11, 20)
        aaa, bbb = (repo.instrument(s, x, None, "equity").id for x in ("AAA", "BBB"))
        prices = {
            (owner, aaa, day): Price(D(30), day, "close"),
            (owner, bbb, day): Price(D(10), day, "close"),
        }
        _book(monkeypatch, "prices", prices, owned=True, session=s)

    _, (_, aaa, bbb) = _ended(server, brk, "MSFT 20NOV26 100 P", "assign", None, terms)
    assert [(t.amount, t.price) for t in (aaa, bbb)] == [(D(-7500), D(750)), (D(-2500), D(250))]


def test_expiring_what_is_due_passes_over_the_rest_and_counts_each(server, jane):
    # S3.6: on Oct 13, of what expired Oct 9 the 480 and 470 puts were out of the money at
    # that day's close of 500 and expire; the AAPL put without a close and the 530 put in the
    # money wait for the user, as does the 460 put expiring that day; the shares and the
    # checking account (not for investing) are passed over, not stopped at, and a deleted
    # account's 480 put is left as it is.
    from moolakata import options
    from moolakata.prices import refresh as pricing
    from moolakata.store.entities.accounts import Account, Instrument, Transaction
    from moolakata.store.entities.prices import Price

    pricing.install()
    new_account(jane, name="Checking")
    gone = new_account(jane, name="Closed", type="brokerage")["id"]
    opt(jane, gone, "sell-to-open", "2026-09-03", "1.00", expiry="2026-10-09", fees="0")
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    add(jane, brk, "-40000.00", "2026-08-03", kind="buy", symbol="MSFT", quantity="100",
        price="400")  # fmt: skip
    option_trade(jane, brk, "2026-09-01", "sell-to-open", "aapl", "put", "200", "2026-10-09",
                 "1", "1.00")  # fmt: skip
    for day, strike, expiry in [
        ("2026-09-02", "530", "2026-10-09"),
        ("2026-09-03", "480", "2026-10-09"),
        ("2026-09-04", "470", "2026-10-09"),
        ("2026-09-05", "460", "2026-10-13"),
    ]:
        opt(jane, brk, "sell-to-open", day, "1.00", strike=strike, expiry=expiry, fees="0")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, gone).mark_deleted(SYSTEM)
        msft = s.query(Instrument).filter_by(symbol="MSFT").one()
        for day in (dt.date(2026, 10, 9), dt.date(2026, 10, 13)):
            s.add(Price(instrumentId=msft.id, date=day, close=500, source="test",
                        fetchedAt=clock.now(), updatedAt=clock.now()))  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        assert options.expire_due(s, dt.date(2026, 10, 13)) == 2
    with server.db.read(unscoped="test") as s:
        owner = s.get(Account, brk).ownerId
        ended = {(t.accountId, t.payee, t.date, t.createdById) for t in s.query(Transaction)
                 .filter_by(kind="expire", deleted=False)}  # fmt: skip
    assert ended == {
        (brk, f"Expired MSFT 09OCT26 {k} P", dt.date(2026, 10, 9), owner) for k in ("480", "470")
    }


# ---- An option trade as its draft records it (S3.2) ----


def _trade(c, acct, **changed):
    """A sell-to-open of one MSFT 480 put for $6.40 with $0.65 fees, with `changed` in place of
    its fields, as the dialog's draft sends it."""
    fields = {"accountId": acct, "date": "2026-09-02", "kind": "sell-to-open", "symbol": "msft",
              "right": "put", "strike": "480", "expiry": "2026-11-20", "quantity": "1",
              "price": "6.40", "fees": "0.65", "amount": "639.35", **changed}  # fmt: skip
    return create(c, "Txn", **fields)


def _refused(r):
    assert r.status_code == 422, r.text
    return [(e["field"], e["code"], plain({"text": e["message"]}))
            for e in r.json()["errors"]]  # fmt: skip


@pytest.mark.parametrize(
    ("changed", "error"),
    [
        ({"right": "Call"}, ("right", "right-invalid", msg.text("right-invalid"))),
        ({"right": None}, ("right", "right-invalid", msg.text("right-invalid"))),
        ({"symbol": None}, ("symbol", "symbol-required", msg.text("symbol-required"))),
        ({"symbol": "   "}, ("symbol", "symbol-required", msg.text("symbol-required"))),
        ({"symbol": "ABCDEFGHIJKLM"},
         ("symbol", "symbol-too-long", msg.text("symbol-too-long", {"most": 12}))),
        ({"strike": "0"}, ("strike", "strike-not-positive", table.text("strike-not-positive"))),
        ({"strike": None}, ("strike", "strike-required", table.text("strike-required"))),
        ({"quantity": "0"}, ("quantity", "contracts-not-positive",
         table.text("contracts-not-positive"))),
        ({"quantity": "-1"}, ("quantity", "contracts-not-positive",
         table.text("contracts-not-positive"))),
        ({"quantity": None}, ("quantity", "contracts-required", table.text("contracts-required"))),
        ({"quantity": "1.5"}, ("quantity", "contracts-not-whole", msg.text("contracts-not-whole"))),
        ({"price": "-0.01"}, ("price", "premium-negative", msg.text("premium-negative"))),
        ({"price": None}, ("price", "premium-required", table.text("premium-required"))),
        ({"fees": "-0.01"}, ("fees", "fees-negative", msg.text("fees-negative"))),
        ({"fees": None}, ("fees", "option-fees-required", table.text("option-fees-required"))),
        ({"expiry": None}, ("expiry", "expiry-required", table.text("expiry-required"))),
        ({"expiry": "2026-09-01"}, ("expiry", "option-expired",
         msg.text("option-expired"))),
        ({"multiplier": 0}, ("multiplier", "multiplier-invalid",
                              msg.text("multiplier-invalid"))),
        ({"multiplier": 10001}, ("multiplier", "multiplier-invalid",
                              msg.text("multiplier-invalid"))),
    ],
)  # fmt: skip
def test_an_option_trade_refused_names_its_field_and_says_why(jane, changed, error):
    """R3.11: a blank, a zero or a value out of range is refused, never read as the default."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    assert _refused(_trade(jane, brk, **changed)) == [error]


def test_an_option_trade_says_each_field_wrong_in_the_forms_order(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    r = _trade(jane, brk, right="x", symbol="", strike="0", quantity="0", price="-1",
               fees="-1", expiry=None, multiplier=0)  # fmt: skip
    assert [e[:2] for e in _refused(r)] == [
        ("right", "right-invalid"), ("symbol", "symbol-required"),
        ("strike", "strike-not-positive"),
        ("quantity", "contracts-not-positive"), ("price", "premium-negative"),
        ("fees", "fees-negative"), ("expiry", "expiry-required"),
        ("multiplier", "multiplier-invalid")]  # fmt: skip


@pytest.mark.parametrize(
    ("changed", "symbol"),
    [
        ({"symbol": " abcdefghijkl "}, "ABCDEFGHIJKL 20NOV26 480 P"),
        ({"strike": "0.5", "amount": "639.35"}, "MSFT 20NOV26 0.5 P"),
        ({"price": "0", "amount": "-0.65"}, "MSFT 20NOV26 480 P"),
        ({"expiry": "2026-09-02"}, "MSFT 02SEP26 480 P"),
        ({"multiplier": 1, "amount": "5.75"}, "MSFT 20NOV26 480 P"),
        ({"multiplier": 10000, "amount": "63999.35"}, "MSFT 20NOV26 480 P"),
    ],
)
def test_an_option_trade_takes_each_field_on_its_bound(jane, changed, symbol):
    """An underlying of 12 letters, a strike above zero, a premium of zero, an expiry the day of
    the opening trade, and a multiplier from 1 to 10,000 are all taken."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    t = saved(_trade(jane, brk, **changed))
    assert (t["symbol"], t["amount"]) == (symbol, changed.get("amount", "639.35"))


def test_options_belong_in_an_investing_account(jane):
    chk = new_account(jane, name="Checking")["id"]
    assert _refused(_trade(jane, chk)) == [
        ("kind", "kind-needs-investing", msg.text("kind-needs-investing"))
    ]


@pytest.mark.parametrize(
    ("opened", "kind", "contracts", "holds"),
    [
        (None, "sell-to-close", "1", "0 long"),
        ("buy-to-open", "sell-to-close", "3", "2 long"),
        ("buy-to-open", "buy-to-close", "1", "2 long"),
        ("sell-to-open", "buy-to-close", "3", "2 short"),
        ("sell-to-open", "sell-to-close", "1", "2 short"),
    ],
)
def test_a_close_is_of_contracts_held_on_its_side(jane, opened, kind, contracts, holds):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    if opened:
        assert opt(jane, brk, opened, "2026-09-01", "6.40", contracts="2").status_code == 200
    r = opt(jane, brk, kind, "2026-09-02", "1.00", contracts=contracts)
    assert _refused(r) == [
        (
            "quantity",
            "close-contracts-not-held",
            msg.text(
                "close-contracts-not-held", dict(zip(("held", "side"), holds.split(), strict=True))
            ),
        )
    ]


@pytest.mark.parametrize(("opened", "kind"), [("buy-to-open", "sell-to-close"),
                                              ("sell-to-open", "buy-to-close")])  # fmt: skip
def test_every_contract_held_closes_even_after_its_expiry(jane, opened, kind):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    assert opt(jane, brk, opened, "2026-09-01", "6.40", contracts="2").status_code == 200
    t = saved(opt(jane, brk, kind, "2026-11-23", "0.10", contracts="2"))
    assert (t["kind"], t["quantity"]) == (kind, "2.0")
    assert jane.get("/ui/api/positions").json()["open"] == []


def test_an_option_trade_comes_to_its_cash_or_is_refused_saying_what(jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    r = _trade(jane, brk, quantity="20", amount="12799.00")
    assert _refused(r) == [
        ("amount", "amount-mismatch", msg.text("amount-mismatch", {"amount": D("12799.35")}))
    ]
    # Its amount is data beside the words, its own piece of them (S12.3, S17.3.11).
    (e,) = r.json()["errors"]
    assert (e["code"], e["values"]) == ("amount-mismatch", {"amount": 12799.35})
    assert e["parts"][-1] == {
        "value": "amount",
        "text": "$12,799.35",
        "type": "money",
        "style": None,
    }


def test_a_trade_in_a_contract_named_by_id_is_refused_for_anything_else(jane):
    """S3.2: a trade naming its contract by id (a position's Close…) names an option: a stock
    held, or an instrument never made, is refused at its field, saying so."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    add(jane, brk, "-1000.00", "2026-08-03", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    [vti] = jane.get("/ui/api/positions").json()["open"]
    for iid in (vti["instrumentId"], "Instr_01m4tj4gg0f02s596bvjcn26rw"):
        assert _refused(_trade(jane, brk, instrumentId=iid)) == [
            ("instrumentId", "value-not-option", msg.text("value-not-option"))], iid  # fmt: skip


@pytest.mark.parametrize(
    ("field", "value"),
    [("symbol", "msft"), ("right", "call"), ("strike", "500"), ("expiry", "2026-12-18"),
     ("multiplier", 100), ("costBasis", "10"), ("dividendType", "qualified")],
)  # fmt: skip
def test_a_contract_named_by_id_is_traded_as_it_is_its_terms_refused(jane, field, value):
    """S3.2, R3.11: a trade in a contract named by its id takes its terms as they are, and an
    option trade has nothing of another kind's: each sent is refused at it, never dropped."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    iid = saved(_trade(jane, brk))["instrumentId"]
    named = {"symbol": None, "right": None, "strike": None, "expiry": None,
             "kind": "buy-to-close", "instrumentId": iid, "amount": "-640.65"}  # fmt: skip
    r = _trade(jane, brk, **{**named, field: value})
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(field, "field-not-of-kind")]
    assert saved(_trade(jane, brk, **named))["instrumentId"] == iid


def test_an_option_trade_is_saved_with_its_contract_payee_and_who_made_it(server, jane):
    """Its payee the trade and contract unless typed, its fees none when there are none, the
    trade in the account's activity."""
    from moolakata.store.entities.accounts import Transaction

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    # No fees is a 0 typed, kept as typed.
    t = saved(_trade(jane, brk, fees="0", amount="640.00", memo="Wheel"))
    assert (t["payee"], t["memo"], t["fees"], t["quantity"], t["price"]) == (
        "Sell to open MSFT 20NOV26 480 P", "Wheel", "0.00", "1.0", "6.4")  # fmt: skip
    typed = saved(_trade(jane, brk, payee="  Schwab  ", amount="639.35"))
    assert (typed["payee"], typed["fees"]) == ("Schwab", "0.65")
    blank = saved(_trade(jane, brk, payee="  ", kind="buy-to-open", right="call",
                         amount="-640.65"))  # fmt: skip
    assert blank["payee"] == "Buy to open MSFT 20NOV26 480 C"
    with server.db.read(unscoped="test") as s:
        made = s.get(Transaction, t["id"])
        assert made.createdById == jane.get("/ui/api/session").json()["user"]["id"]
    texts = [e["text"] for e in jane.get("/ui/api/activity").json()["items"]]
    assert sum("recorded a trade in Brokerage" in x for x in texts) == 3


def _moved(c, acct, day, kind, iid, contracts):
    return create(c, "Txn", accountId=acct, date=day, amount="0.00", kind=kind,
                  instrumentId=iid, quantity=contracts, fees="0")  # fmt: skip


def test_contracts_move_whole_and_no_more_out_than_held_that_day(jane):
    """S3.9.1, S3.2: contracts moved in or out are whole, and no more move out than the
    account holds of them, long, at the end of that day: refused at the count, made or changed;
    shares move in parts as ever."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    assert opt(jane, brk, "buy-to-open", "2026-09-01", "1.00", contracts="2").status_code == 200
    assert opt(jane, brk, "sell-to-open", "2026-09-01", "1.00", right="call").status_code == 200
    held = {r["symbol"]: r["instrumentId"] for r in jane.get("/ui/api/positions").json()["open"]}
    put, call = held["MSFT 20NOV26 480 P"], held["MSFT 20NOV26 480 C"]
    whole = ("quantity", "contracts-not-whole", msg.text("contracts-not-whole"))
    assert _refused(_moved(jane, brk, "2026-09-02", "transfer-in", put, "1.5")) == [whole]
    assert _refused(_moved(jane, brk, "2026-09-02", "transfer-out", put, "0.5")) == [whole]
    for day, iid, count, holds in (("2026-09-02", put, "3", "2 long"),
                                   ("2026-08-31", put, "1", "0 long"),
                                   ("2026-09-02", call, "1", "1 short")):  # fmt: skip
        assert _refused(_moved(jane, brk, day, "transfer-out", iid, count)) == [
            (
                "quantity",
                "contracts-above-held",
                msg.text(
                    "contracts-above-held", dict(zip(("held", "side"), holds.split(), strict=True))
                ),
            )
        ], (day, count)
    out = saved(_moved(jane, brk, "2026-09-02", "transfer-out", put, "2"))
    assert _refused(change(jane, "Txn", out, quantity="2.5")) == [whole]
    assert _refused(change(jane, "Txn", out, quantity="3")) == [
        ("quantity", "contracts-above-held",
         msg.text("contracts-above-held", {"held": 2, "side": "long"}))]  # fmt: skip
    assert _refused(change(jane, "Txn", out, date="2026-08-31")) == [
        ("quantity", "contracts-above-held",
         msg.text("contracts-above-held", {"held": 0, "side": "long"}))]  # fmt: skip
    assert saved(change(jane, "Txn", out, quantity="1"))["quantity"] == "1.0"
    shares = saved(create(jane, "Txn", accountId=brk, date="2026-09-02", amount="0.00",
                          kind="transfer-in", symbol="VTI", quantity="1.5", fees="0"))  # fmt: skip
    assert shares["quantity"] == "1.5"


def test_a_file_that_opens_against_a_contract_held_the_other_way_is_refused(server, jane):
    """S3.2: the file's put sold to open meets the account long that put, a trade typed before
    it: the file is refused, naming the trade and the day, and nothing of it is kept."""
    from test_accounts import FIX, upload

    a = new_account(jane, name="Brokerage", type="brokerage",
                    institution="Example Brokerage")["id"]  # fmt: skip
    r = option_trade(jane, a, "2026-08-02", "buy-to-open", "aapl", "put", "150", "2026-09-18",
                     "1", "2.00", "0")  # fmt: skip
    assert r.status_code == 200, r.text
    job = upload(jane, a, "options.ofx", (FIX / "options.ofx").read_bytes())
    assert (job["state"], job["error"]["code"], job["error"]["values"]) == (
        "failed", "import-trade-side-other", {"symbol": "AAPL 18 Sep 26 150 P", "did": "sold",
        "date": "2026-08-03", "side": "long", "count": "1"})  # fmt: skip
    items = jane.get("/ui/api/transactions", params={"account": a}).json()["items"]
    assert [t["kind"] for t in items] == ["buy-to-open"]


# ---- Corporate actions as their dialog's draft records them (S2.4) ----


def _holding(c, symbol="FB", qty="10", account_type="brokerage"):
    """An account holding `qty` shares of `symbol` bought at $100: the account and the
    shares' instrument."""
    a = new_account(c, name="Brokerage", type=account_type)["id"]
    t = add(c, a, f"-{int(qty) * 100}.00", "2025-01-02", kind="buy", symbol=symbol,
            quantity=qty, price="100")  # fmt: skip
    return a, t["instrumentId"]


@pytest.mark.parametrize(
    ("changed", "error"),
    [
        ({"kind": "dividend"},
         ("kind", "corporate-action-kind-invalid",
          msg.text("corporate-action-kind-invalid"))),
        ({"instrumentId": "Instr_01m4tj4gg0f02s596bvjcn26rw"},
         ("instrumentId", "holding-not-listed", msg.text("holding-not-listed"))),
    ],
)  # fmt: skip
def test_a_corporate_action_refused_names_its_field_and_says_why(jane, changed, error):
    a, fb = _holding(jane)
    fields = {"accountId": a, "instrumentId": fb, "kind": "symbol-change", "date": "2026-06-09",
              "newSymbol": "META", **changed}  # fmt: skip
    assert _refused(create(jane, "CorpA", **fields)) == [error]


def test_a_corporate_action_is_of_shares_in_an_investing_account(jane):
    """An option is adjusted from the OCC's memo, never by a corporate action of its own."""
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    assert opt(jane, brk, "sell-to-open", "2026-09-02", "6.40").status_code == 200
    [put] = jane.get("/ui/api/positions").json()["open"]
    r = create(jane, "CorpA", accountId=brk, instrumentId=put["instrumentId"],
               kind="split", date="2026-10-01", ratio="2")  # fmt: skip
    assert _refused(r) == [("instrumentId", "holding-not-listed", msg.text("holding-not-listed"))]
    chk = new_account(jane, name="Checking")["id"]
    r = create(jane, "CorpA", accountId=chk, instrumentId=put["instrumentId"],
               kind="split", date="2026-10-01", ratio="2")  # fmt: skip
    assert _refused(r) == [
        (
            "kind",
            "kind-needs-investing-actions",
            msg.text("kind-needs-investing-actions"),
        )
    ]


def test_a_corporate_action_is_saved_as_typed_with_the_transactions_made_from_it(jane):
    a, fb = _holding(jane)
    act = saved(create(jane, "CorpA", accountId=a, instrumentId=fb, kind="symbol-change",
                       date="2026-06-09", newSymbol=" meta "))  # fmt: skip
    assert (act["accountId"], act["instrumentId"], act["symbol"], act["kind"], act["date"],
            act["newSymbol"], act["ratio"], act["basisShare"], act["cashPerShare"],
            act["newPrice"]) == (a, fb, "FB", "symbol-change", "2026-06-09", "META", None, None,
                                 None, None)  # fmt: skip
    assert [(t["kind"], t["symbol"], t["quantity"]) for t in act["transactions"]] == [
        ("symbol-change", "FB", "10.0"), ("symbol-change", "META", "10.0")]  # fmt: skip
    split = saved(create(jane, "CorpA", accountId=a, instrumentId=act["transactions"][1][
        "instrumentId"], kind="split", date="2026-07-01", ratio="2", newSymbol="  "))  # fmt: skip
    assert (split["ratio"], split["newSymbol"]) == ("2.0", None)
    assert [t["kind"] for t in split["transactions"]] == ["split"]
    texts = [e["text"] for e in jane.get("/ui/api/activity").json()["items"]]
    assert any("recorded a symbol change in Brokerage" in x for x in texts)
    assert any("recorded a split in Brokerage" in x for x in texts)


def test_a_corporate_action_is_deleted_and_recorded_again_never_changed(jane):
    a, fb = _holding(jane)
    act = saved(create(jane, "CorpA", accountId=a, instrumentId=fb, kind="split",
                       date="2026-06-09", ratio="2"))  # fmt: skip
    r = change(jane, "CorpA", act, accountId=a, instrumentId=fb, kind="split",
               date="2026-06-10", ratio="2")  # fmt: skip
    assert _refused(r) == [
        (
            None,
            "action-fixed",
            msg.text("action-fixed"),
        )
    ]
    assert remove(jane, "CorpA", {"id": "CorpA_01m4tj4gg0f02s596bvjcn26rw", "version": 1}
                  ).status_code == 404  # fmt: skip


def test_only_who_may_change_the_account_records_or_deletes_its_corporate_actions(server):
    from edits import share
    from test_sharing import setup

    u, c = setup(server)
    a, fb = _holding(c["jane"])
    assert share(c["jane"], "account", a, users={u["john"].id: "read"}).status_code == 200
    fields = {"accountId": a, "instrumentId": fb, "kind": "split", "date": "2026-06-09",
              "ratio": "2"}  # fmt: skip
    assert create(c["john"], "CorpA", **fields).status_code == 403
    act = saved(create(c["jane"], "CorpA", **fields))
    assert remove(c["john"], "CorpA", act).status_code == 403
    assert remove(c["jane"], "CorpA", act).status_code == 200


# ---- An option's end and an adjustment from the memo, through their routes (S3.4, S3.10.2) --


def _put(c, name="Brokerage", mask="4821"):
    """An account with two MSFT 480 puts sold: the account and the put's instrument."""
    a = new_account(c, name=name, type="brokerage", mask=mask)["id"]
    assert opt(c, a, "sell-to-open", "2026-09-02", "6.40", contracts="2").status_code == 200
    [put] = [x for x in c.get("/ui/api/positions").json()["open"] if x["accountId"] == a]
    return a, put["instrumentId"]


def test_an_end_is_expired_assigned_or_exercised_of_an_option_there(jane):
    a, put = _put(jane)
    r = jane.post(f"/ui/api/accounts/{a}/options/{put}/settle",
                   json={"how": "sold", "date": "2026-11-20", "contracts": "1"})  # fmt: skip
    assert _refused(r) == [("how", "option-close-invalid", msg.text("option-close-invalid"))]
    r = jane.post(f"/ui/api/accounts/{a}/options/Instr_01m4tj4gg0f02s596bvjcn26rw/settle",
                   json={"how": "expired", "date": "2026-11-20", "contracts": "1"})  # fmt: skip
    assert _refused(r) == [("instrumentId", "option-not-found", msg.text("option-not-found"))]
    r = jane.post(f"/ui/api/accounts/{a}/options/{put}/settle",
                   json={"how": "expired", "date": "2026-11-20", "contracts": "1"})  # fmt: skip
    assert r.status_code == 201, r.text
    assert [(t["kind"], t["quantity"], t["accountId"]) for t in r.json()] == [
        ("expire", "1.0", a)]  # fmt: skip
    texts = [e["text"] for e in jane.get("/ui/api/activity").json()["items"]]
    assert any("recorded an option's expiry, assignment or exercise in Brokerage" in x
               for x in texts)  # fmt: skip


def test_a_count_of_contracts_takes_a_quantitys_places_and_no_more(jane):
    """R3.11: a count with more places than a quantity takes doesn't read, so it is refused
    at its field as a blank or 0 is, never taken for the whole number it rounds to; one on
    the bound is taken."""
    a, put = _put(jane)
    url = f"/ui/api/accounts/{a}/options/{put}/settle"
    over, bound = "1." + "0" * (money.QUANTITY_PLACES + 1), "1." + "0" * money.QUANTITY_PLACES
    r = jane.post(url, json={"how": "expired", "date": "2026-11-20", "contracts": over})
    assert _refused(r) == [
        ("contracts", "contracts-too-many", msg.text("contracts-too-many", {"held": 2}))
    ]
    r = jane.post(url, json={"how": "expired", "date": "2026-11-20", "contracts": bound})
    assert r.status_code == 201, r.text
    assert [(t["kind"], t["quantity"]) for t in r.json()] == [("expire", "1.0")]


def _adjust(c, *contracts, day="2026-10-05"):
    return c.post("/ui/api/options/adjust", json={"date": day, "contracts": list(contracts)})


def _to(put, root="MSFT1", strike="480", deliverable=({"symbol": "MSFT", "shares": "150"},)):
    return {"instrumentId": put, "root": root, "strike": strike,
            "deliverable": list(deliverable)}  # fmt: skip


def test_an_adjustment_refused_names_its_contracts_field_and_says_why(jane):
    a, put = _put(jane)
    shares = add(jane, a, "-4000.00", "2026-09-01", kind="buy", symbol="MSFT", quantity="10",
                 price="400")["instrumentId"]  # fmt: skip
    assert _refused(_adjust(jane)) == [
        ("contracts", "contracts-missing", msg.text("contracts-missing"))]  # fmt: skip
    assert _refused(_adjust(jane, _to(put), _to(shares))) == [
        ("contracts.1.instrumentId", "contract-not-open",
         msg.text("contract-not-open"))]  # fmt: skip
    assert _refused(_adjust(jane, _to(put, root="MSFT"))) == [
        ("contracts.0.root", "root-invalid", msg.text("root-invalid"))]  # fmt: skip
    assert _refused(_adjust(jane, _to(put, strike="0"))) == [
        ("contracts.0.strike", "strike-not-above-zero",
         msg.text("strike-not-above-zero"))]  # fmt: skip
    assert _refused(_adjust(jane, _to(put, deliverable=()))) == [
        ("contracts.0.deliverable", "deliverable-missing",
         msg.text("deliverable-missing"))]  # fmt: skip


def test_an_adjustment_moves_each_contract_in_every_account_the_caller_may_change(server):
    """S3.10.2: the same contract held in two accounts moves in both, and is counted once; an
    account shared to read is left as it is; a root typed again in lower case is the root."""
    from edits import share
    from test_sharing import setup

    u, c = setup(server)
    jane, john = c["jane"], c["john"]
    a, put = _put(jane)
    b, _ = _put(jane, name="Second", mask="5150")
    theirs, _ = _put(john, name="John's", mask="5151")
    assert share(john, "account", theirs, users={u["jane"].id: "read"}).status_code == 200
    r = _adjust(jane, _to(put, root=" msft1 "))
    assert r.status_code == 200, r.text
    assert r.json() == {"contracts": 2, "accounts": 2}
    syms = {(x["accountId"], x["symbol"]) for x in jane.get("/ui/api/positions").json()["open"]}
    assert syms == {(a, "MSFT1 20NOV26 480 P"), (b, "MSFT1 20NOV26 480 P"),
                    (theirs, "MSFT 20NOV26 480 P")}  # fmt: skip
    [g] = jane.get("/ui/api/options/adjustable").json()["items"]
    [cn] = g["contracts"]
    assert (cn["root"], cn["held"]) == ("MSFT1", ["Short 2 in Brokerage", "Short 2 in Second"])
    r = _adjust(jane, _to(cn["instrumentId"], root="msft1", strike="490"))
    assert r.status_code == 200, r.text  # the root it has, typed again
    texts = [e["text"] for e in jane.get("/ui/api/activity").json()["items"]]
    assert sum("adjusted options in" in x for x in texts) == 4
    me = _me(jane)
    assert _logged(server, "option.adjusted") in {(me, "account", x, me, "{}") for x in (a, b)}


def _logged(server, kind):
    """The last activity of a kind, as stored: its actor, subject, owner and detail."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Activity).where(Activity.kind == kind)).all()
        x = sorted(rows, key=lambda r: r.id)[-1]
        return x.actorId, x.subjectKind, x.subjectId, x.ownerId, x.detail


def _me(c):
    return c.get("/ui/api/session").json()["user"]["id"]


def test_a_corporate_action_and_what_it_made_are_the_callers_and_logged(server, jane):
    """Who recorded an action and its transactions; the account's activity names it; read
    back, the pair's new leg names its other half's account to the caller."""
    from moolakata.store.entities.accounts import CorporateAction, Transaction

    a, fb = _holding(jane)
    act = saved(create(jane, "CorpA", accountId=a, instrumentId=fb, kind="symbol-change",
                       date="2026-06-09", newSymbol="META"))  # fmt: skip
    me = _me(jane)
    with server.db.read(unscoped="test") as s:
        assert s.get(CorporateAction, act["id"]).createdById == me
        assert {s.get(Transaction, t["id"]).createdById for t in act["transactions"]} == {me}
    assert _logged(server, "account.corporate-action") == (
        me, "account", a, me, '{"name": "symbol change"}')  # fmt: skip
    old, new = act["transactions"]
    assert (new["transferId"], new["transferAccountName"]) == (old["id"], "Brokerage")
    t = saved(_trade(jane, a))
    assert _logged(server, "option.traded") == (me, "account", a, me, "{}")
    r = jane.post(f"/ui/api/accounts/{a}/options/{t['instrumentId']}/settle",
                   json={"how": "expired", "date": "2026-11-20", "contracts": "1"})  # fmt: skip
    assert r.status_code == 201, r.text
    assert _logged(server, "option.settled") == (me, "account", a, me, "{}")


def test_a_corporate_action_deleted_is_marked_by_who_deleted_it(server, jane):
    from moolakata.store.entities.accounts import CorporateAction, Transaction

    a, fb = _holding(jane)
    act = saved(create(jane, "CorpA", accountId=a, instrumentId=fb, kind="symbol-change",
                       date="2026-06-09", newSymbol="META"))  # fmt: skip
    assert remove(jane, "CorpA", act).status_code == 200
    with server.db.read(unscoped="test") as s:
        gone = s.get(CorporateAction, act["id"])
        assert (gone.deleted, gone.deletedById) == (True, _me(jane))
        assert all(s.get(Transaction, t["id"]).deleted for t in act["transactions"])
    r = remove(jane, "CorpA", act)
    assert (r.status_code, _refused_as(r)) == (
        404,
        [(None, "resource-not-found", msg.text("resource-not-found"))],
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "symbol-change", "newSymbol": "META"},
        {"kind": "spin-off", "newSymbol": "META", "ratio": "0.5", "basisShare": "10"},
        {"kind": "merger", "newSymbol": "META", "ratio": "2", "cashPerShare": "0"},
    ],
)
def test_a_leg_of_a_corporate_action_deleted_takes_the_other_and_the_action(server, jane, fields):
    """S2.4: a pair goes together, and the action it was made from with it, each marked by who
    deleted it."""
    from moolakata.store.entities.accounts import CorporateAction, Transaction

    a, fb = _holding(jane)
    act = saved(create(jane, "CorpA", accountId=a, instrumentId=fb, date="2026-06-09", **fields))
    old, new = act["transactions"]
    assert remove(jane, "Txn", old).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert {s.get(Transaction, t["id"]).deletedById for t in (old, new)} == {_me(jane)}
        assert s.get(CorporateAction, act["id"]).deletedById == _me(jane)


def _refused_as(r):
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_a_corporate_action_is_deleted_only_by_who_may_change_the_account(server):
    from edits import share
    from test_sharing import setup

    u, c = setup(server)
    a, fb = _holding(c["jane"])
    act = saved(create(c["jane"], "CorpA", accountId=a, instrumentId=fb, kind="split",
                       date="2026-06-09", ratio="2"))  # fmt: skip
    assert share(c["jane"], "account", a, users={u["john"].id: "read"}).status_code == 200
    r = remove(c["john"], "CorpA", act)
    assert (r.status_code, [e["code"] for e in r.json()["errors"]]) == (403, ["share-read-only"])


def test_an_all_cash_merger_at_a_loss_is_a_wash_sale_with_shares_bought_elsewhere(jane):
    """S3.8: the merger's cash is a sale, at a loss; the same shares bought in the household's
    other account within 30 days replace them, so the loss is disallowed."""
    a, twtr = _holding(jane, symbol="TWTR")
    b = new_account(jane, name="Other", type="brokerage", mask="5150")["id"]
    add(jane, b, "-250.00", "2026-10-01", kind="buy", symbol="TWTR", quantity="5", price="50")
    saved(create(jane, "CorpA", accountId=a, instrumentId=twtr, kind="merger",
                 date="2026-10-12", cashPerShare="54.20"))  # fmt: skip
    [row] = [r for r in jane.get("/ui/api/positions").json()["closed"] if r["accountId"] == a]
    assert (row["how"], row["realized"], row["washDisallowed"]) == ("merger", "-229.00",
                                                                     "229.00")  # fmt: skip


# ---- A short sale of shares from an assignment, and its cover (S3.4) ----


def _assign_call(c, acct, contracts="1", strike="480"):
    opt(c, acct, "sell-to-open", "2026-09-02", "6.40", right="call", strike=strike,
        contracts=contracts, fees="0")  # fmt: skip
    call = _held(c, acct, f"MSFT 20NOV26 {strike} C")
    r = c.post(f"/ui/api/accounts/{acct}/options/{call['instrumentId']}/settle",
               json={"how": "assign", "date": "2026-11-20", "contracts": contracts})  # fmt: skip
    assert r.status_code == 201, r.text


def _stock_trade(c, acct, kind, qty, price, day="2026-11-23", symbol="MSFT"):
    amount = D(qty) * D(price)
    r = make(c, "Txn", accountId=acct, date=day, kind=kind, symbol=symbol, quantity=qty,
             price=price, amount=str(-amount if kind == "buy" else amount), fees="0")  # fmt: skip
    assert r.status_code == 200, r.text


def _shorts(server, acct):
    from moolakata.store.entities.accounts import Account
    from moolakata.store.repos import ledger as repo

    with server.db.read(unscoped="test") as s:
        rp = repo.load(s, s.get(Account, acct)).replay()
        return [(x.quantity, x.basis) for x in rp.open if x.quantity < 0], rp.shorts


def test_an_assignment_with_some_shares_held_sells_them_and_shorts_the_rest(server, jane):
    """S3.4: 50 held of the 100 assigned: those are sold, and the other 50 are a short lot whose
    basis is the rest of what the assignment brought in (48,640 less the held shares' 24,320)."""
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "100000.00", "2026-09-01", kind="deposit")
    _stock_trade(jane, brk["id"], "buy", "50", "400", day="2026-09-01")
    _assign_call(jane, brk["id"])
    lots_, opened = _shorts(server, brk["id"])
    assert lots_ == [(D(-50), D("-24320.00"))]
    assert [q for _, _, q in opened] == [D(50)]


def test_an_assignment_of_exactly_the_shares_held_opens_no_short(server, jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "100000.00", "2026-09-01", kind="deposit")
    _stock_trade(jane, brk["id"], "buy", "100", "400", day="2026-09-01")
    _assign_call(jane, brk["id"])
    assert _shorts(server, brk["id"]) == ([], [])


def test_a_fraction_of_a_share_left_unheld_is_shorted(server, jane):
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "100000.00", "2026-09-01", kind="deposit")
    _stock_trade(jane, brk["id"], "buy", "99.5", "400", day="2026-09-01")
    _assign_call(jane, brk["id"])
    lots_, opened = _shorts(server, brk["id"])
    assert [q for q, _ in lots_] == [D("-0.5")] and [q for _, _, q in opened] == [D("0.5")]


def test_a_cover_takes_its_own_shares_never_another_stocks_lots(server, jane):
    """S3.4: shares bought while short close the short from what that buy made: the lots of
    other stocks held stay whole, and one share bought covers one."""
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "100000.00", "2026-09-01", kind="deposit")
    _stock_trade(jane, brk["id"], "buy", "10", "50", day="2026-09-01", symbol="VTI")
    _stock_trade(jane, brk["id"], "buy", "10", "50", day="2026-09-01", symbol="KO")
    _assign_call(jane, brk["id"])
    _stock_trade(jane, brk["id"], "buy", "1", "470")
    assert _shorts(server, brk["id"])[0] == [(D(-99), D("-48153.60"))]
    _stock_trade(jane, brk["id"], "buy", "149", "470", day="2026-11-24")
    assert _shorts(server, brk["id"])[0] == []
    assert _held(jane, brk["id"], "MSFT")["quantity"] == "50.0"
    for symbol in ("VTI", "KO"):
        assert _held(jane, brk["id"], symbol)["quantity"] == "10.0"


def test_shares_moved_in_while_short_are_held_and_the_buy_covers_the_short_alone(server, jane):
    """S3.4, S2.2: half a share moved in while short stays held; the shares bought after cover
    the 100 short, no more."""
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "100000.00", "2026-09-01", kind="deposit")
    _assign_call(jane, brk["id"])
    r = make(jane, "Txn", accountId=brk["id"], date="2026-11-21", kind="transfer-in",
             symbol="MSFT", quantity="0.5", amount="0.00", fees="0")  # fmt: skip
    assert r.status_code == 200, r.text
    _stock_trade(jane, brk["id"], "buy", "100", "470")
    assert _shorts(server, brk["id"])[0] == []
    assert _held(jane, brk["id"], "MSFT")["quantity"] == "0.5"


def test_a_corporate_actions_transactions_keep_their_figures_and_take_their_notes(jane):
    """S2.4.7, S3.10: what an action made follows from it, so a pair's half never moves to
    another day (its new half always comes after its old) nor changes its shares; its memo,
    category, tags and cleared mark change as any transaction's."""
    from edits import split

    a, fb = _holding(jane)
    act = saved(create(jane, "CorpA", accountId=a, instrumentId=fb, kind="symbol-change",
                       date="2026-06-09", newSymbol="META"))  # fmt: skip
    saved(option_trade(jane, a, "2026-06-10", "sell-to-open", "meta", "put", "480",
                       "2026-11-20", "1", "6.40", "0"))  # fmt: skip
    made = split(jane, a, "2026-06-12", "2", symbol="META")
    assert made.status_code == 200, made.text
    words = msg.text("transaction-from-action-fixed", {"what": "figures"})
    with_split = [t for t in jane.get("/ui/api/transactions", params={"account": a}).json()[
        "items"] if t["kind"] in ("symbol-change", "split", "option-adjust")]  # fmt: skip
    assert {t["kind"] for t in with_split} == {"symbol-change", "split", "option-adjust"}
    for t in with_split:
        for field, value in (("date", "2026-06-01"), ("quantity", "3"), ("amount", "1.00")):
            assert _refused(change(jane, "Txn", t, **{field: value})) == [
                (None, "transaction-from-action-fixed", words)
            ], (t["kind"], field)
        t = saved(change(jane, "Txn", t, memo="as the broker wrote it", cleared=True))
        assert (t["memo"], t["cleared"]) == ("as the broker wrote it", True)
    assert act["transactions"][0]["kind"] == "symbol-change"


def test_an_option_symbol_is_shown_with_its_expiry_as_day_month_and_year():
    """S2.1: the server's own words name a contract as people are shown it; other symbols, and
    text around them, as they are."""
    from moolakata.options import shown

    assert shown("AAPL 18DEC26 250 C") == "AAPL 18 Dec 26 250 C"
    assert shown("Sold 1 MSFT1 20NOV26 2.5 P, then MSFT 20NOV26 480 C.") == (
        "Sold 1 MSFT1 20 Nov 26 2.5 P, then MSFT 20 Nov 26 480 C.")  # fmt: skip
    for same in ("AAPL", "BRK.B", "VTI 18DEC26", "X 18DEC26 250 Q", "X 18DXC26 250 C", ""):
        assert shown(same) == same


STORED = r"\b\d\d(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\d\d\b"


def test_no_server_message_names_a_contract_in_its_stored_form_but_the_exports_do(jane):
    """S2.1: refusals, Issues and the activity log name a contract as people are shown it; the
    API's symbols and the exports keep the stored form, as a broker's file does."""
    import re

    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    opt(jane, brk, "sell-to-open", "2026-09-02", "6.40", fees="0")  # assigned below
    opt(jane, brk, "buy-to-open", "2026-09-02", "1.00", strike="300", expiry="2026-10-09",
        fees="0")  # fmt: skip  # expired, its end not recorded
    opt(jane, brk, "buy-to-open", "2026-09-03", "2.00", strike="350", fees="0")
    opt(jane, brk, "sell-to-close", "2026-09-10", "3.00", strike="350", fees="0")  # sold
    put = _held(jane, brk, "MSFT 20NOV26 480 P")
    _, stock = jane.post(f"/ui/api/accounts/{brk}/options/{put['instrumentId']}/settle",
                           json={"how": "assign", "date": "2026-11-20",
                                 "contracts": "1"}).json()  # fmt: skip
    words = [m for _, _, m in _refused(remove(jane, "Txn", stock))]
    words += [m for _, _, m in _refused(change(jane, "Txn", stock, amount="-1.00"))]
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = make(jane, "TaxBk", year=2026, filers=[me]).json()["id"]
    panels = jane.get(f"/ui/api/tax-books/{book}/panels").json()
    issues = [i["text"] for i in panels["issues"]]
    assert any("MSFT 09 Oct 26 300 P expired on Oct 9" in x for x in issues), issues
    activity = [e["text"] for e in jane.get("/ui/api/activity").json()["items"]]
    assert words and activity
    assert [x for x in words + issues + activity if re.search(STORED, x)] == []
    # The API and the exports keep the stored form.
    assert "1 MSFT 20NOV26 350 P" in [r["description"] for r in panels["rows"]]
    csv = jane.get(f"/ui/api/tax-books/{book}/exports/8949.csv").text
    assert "1 MSFT 20NOV26 350 P" in csv
