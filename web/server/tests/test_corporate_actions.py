"""Corporate actions as recorded (requirements S2.4): what each is refused for, field by field
(R3.7, R3.11), and the transactions it makes, named for it and by who recorded it."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import create, saved
from test_accounts import add, new_account

from moolakata import clock

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def _holding(c, symbol="FB", qty="10", **account):
    """An account holding `qty` shares of `symbol`, bought on Jan 2, 2025 at $100: the
    account and the shares' instrument."""
    a = new_account(c, name="Brokerage", type="brokerage", **account)["id"]
    t = add(c, a, f"-{int(qty) * 100}.00", "2025-01-02", kind="buy", symbol=symbol,
            quantity=qty, price="100")  # fmt: skip
    return a, t["instrumentId"]


def _action(c, a, inst, kind, day="2026-06-09", **fields):
    return create(c, "CorpA", accountId=a, instrumentId=inst, kind=kind, date=day, **fields)


def _refused(r) -> list[tuple]:
    assert r.status_code == 422, r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_an_action_on_a_day_nothing_was_held_is_refused_at_its_instrument(jane):
    """S2.4.1: an action reaches what was held on its day; the day before the shares were
    bought, nothing was. The refusal as a whole is its first one's code and words (R3.7)."""
    a, fb = _holding(jane)
    r = _action(jane, a, fb, "symbol-change", day="2025-01-01", newSymbol="META")
    assert _refused(r) == [("instrumentId", "nothing-held", "Nothing of it is held here.")]


def test_a_refused_action_is_its_first_refusals_code_and_words(server, jane):
    """A refusal of several fields answers, as a whole, with the first one's code and words,
    each at its field beside it (R3.7), as every refusal does; the save wraps it in its own,
    so the action's checks are asked directly."""
    from moolakata import corporate
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Account, Instrument

    a, fb = _holding(jane)
    with server.db.read(unscoped="test") as s:
        acct, inst = s.get(Account, a), s.get(Instrument, fb)
        with pytest.raises(Problem) as refused:
            corporate.record(s, "User_x", acct, inst, "spin-off", dt.date(2025, 1, 1), None, None)
    p = refused.value
    assert (p.status, p.code, p.detail) == (422, "nothing-held", "Nothing of it is held here.")
    assert [e.code for e in p.errors] == [
        "nothing-held", "ratio-invalid", "symbol-missing", "share-invalid"
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("spin-off", {"newSymbol": "GEHC", "basisShare": "13.65"}),
        ("merger", {"newSymbol": "MSFT", "cashPerShare": "0"}),
    ],
)
def test_a_spin_off_or_a_merger_into_shares_is_refused_without_its_ratio(jane, kind, fields):
    """S2.4, R3.11: the new shares for each one held are asked of a spin-off and of a merger
    paid in shares, never read as one for one."""
    a, fb = _holding(jane)
    assert _refused(_action(jane, a, fb, kind, **fields)) == [
        ("ratio", "ratio-invalid", "New shares for each one held: 2, 0.5.")
    ]


def test_a_new_symbol_of_12_letters_is_taken(jane):
    """S2.4: a new symbol is of at most 12 letters; one of exactly 12 is taken."""
    a, fb = _holding(jane)
    act = saved(_action(jane, a, fb, "symbol-change", newSymbol="ABCDEFGHIJKL"))
    assert act["newSymbol"] == "ABCDEFGHIJKL"
    assert [t["symbol"] for t in act["transactions"]] == ["FB", "ABCDEFGHIJKL"]


@pytest.mark.parametrize(("share", "taken"), [("0", False), ("0.5", True), ("99.99", True),
                                              ("100", False)])  # fmt: skip
def test_a_spin_offs_basis_share_is_more_than_0_and_less_than_100_percent(jane, share, taken):
    """S2.4: the share of the basis that moves to the new shares is some, never none or all;
    half a percent is taken."""
    a, fb = _holding(jane)
    r = _action(jane, a, fb, "spin-off", newSymbol="GEHC", ratio="0.5", basisShare=share)
    if taken:
        assert saved(r)["basisShare"] == share
    else:
        assert _refused(r) == [
            ("basisShare", "share-invalid", "The basis that moves, in percent: 13.65.")
        ]


@pytest.mark.parametrize(("price", "taken"), [("0", False), ("0.01", True)])
def test_a_merger_paid_in_cash_and_shares_asks_a_new_shares_price_above_0(jane, price, taken):
    """S2.4, IRC §356: the cash is a gain only as far as the gain goes, which takes the new
    shares' value that day; a price of nothing is refused, a cent taken."""
    a, fb = _holding(jane)
    r = _action(jane, a, fb, "merger", newSymbol="MSFT", ratio="0.2", cashPerShare="10.00",
                newPrice=price)  # fmt: skip
    if taken:
        assert saved(r)["newPrice"] == price
    else:
        assert _refused(r) == [
            ("newPrice", "price-missing", "A new share's price that day, for the gain.")
        ]


def _made(server, act) -> list[tuple]:
    """Each transaction an action made: its kind, symbol, payee and who recorded it."""
    from moolakata.store.entities.accounts import Transaction

    with server.db.read(unscoped="test") as s:
        made = [s.get(Transaction, t["id"]) for t in act["transactions"]]
        return [(t.kind, t.payee, t.createdById) for t in made]


@pytest.mark.parametrize(
    ("kind", "fields", "payees"),
    [
        ("split", {"ratio": "2"}, ["Split 2 for 1"]),
        ("split", {"ratio": "0.5"}, ["Split 0.5 for 1"]),
        ("symbol-change", {"newSymbol": "META"},
         ["Symbol change: FB", "Symbol change: FB to META"]),
        ("spin-off", {"newSymbol": "GEHC", "ratio": "0.5", "basisShare": "10"},
         ["Spin-off: FB", "Spin-off: FB to GEHC"]),
        ("merger", {"newSymbol": "MSFT", "ratio": "0.2", "cashPerShare": "0"},
         ["Merger: FB", "Merger: FB to MSFT"]),
        ("merger", {"cashPerShare": "54.20"}, ["Merger: FB"]),
    ],
)  # fmt: skip
def test_an_actions_transactions_are_named_for_it_and_by_who_recorded_it(
    server, jane, kind, fields, payees
):
    """S2.4: each transaction an action makes says what it was (a split its ratio, a move
    the symbols it moved between), and is created by who recorded the action."""
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    a, fb = _holding(jane)
    act = saved(_action(jane, a, fb, kind, **fields))
    with server.db.read(unscoped="test") as s:
        jane_id = s.scalars(select(User.id).where(User.username == "jane")).one()
    assert _made(server, act) == [(kind, p, jane_id) for p in payees]


def test_an_all_cash_merger_records_the_lot_method_in_force(server, jane):
    """S2.3: the method in force at a sale is recorded on it, however the sale arrives; a
    merger paid all in cash is a sale of every lot."""
    from moolakata.store.entities.accounts import Transaction

    a, fb = _holding(jane, lotMethod="hifo")
    act = saved(_action(jane, a, fb, "merger", cashPerShare="54.20"))
    [old] = act["transactions"]
    with server.db.read(unscoped="test") as s:
        assert s.get(Transaction, old["id"]).lotMethod == "hifo"


def test_an_all_cash_merger_sells_by_the_accounts_lot_method_average_cost_included(server, jane):
    """S2.3: a merger paid all in cash sells every lot by the method in force: in an account
    at average cost, a fund's shares each take the pool's average ($1,500 for 10 of 20 bought
    at $100 and $200), as a sale of them would; a listed share still goes first in."""
    from decimal import Decimal

    from moolakata.store.entities.accounts import Account
    from moolakata.store.repos import ledger as repo

    a = new_account(jane, name="Brokerage", type="brokerage", lotMethod="average")["id"]
    held = {}
    for symbol in ("VTSAX", "IBM"):
        for day, price in (("2025-01-06", "100"), ("2025-02-03", "200")):
            t = add(jane, a, f"-{int(price) * 10}.00", day, kind="buy", symbol=symbol,
                    quantity="10", price=price)  # fmt: skip
        held[symbol] = t["instrumentId"]
        saved(_action(jane, a, held[symbol], "merger", cashPerShare="250.00"))
    with server.db.read(unscoped="test") as s:
        sold = repo.load(s, s.get(Account, a)).replay().disposals
    got = sorted((d.instrumentId == held["IBM"], d.basis, d.method) for d in sold)
    assert got == [
        (False, Decimal("1500.00"), "average"),
        (False, Decimal("1500.00"), "average"),
        (True, Decimal("1000.00"), "fifo"),
        (True, Decimal("2000.00"), "fifo"),
    ]


@pytest.mark.parametrize(
    ("kind", "fields"),
    [
        ("split", {"ratio": "2"}),
        ("symbol-change", {"newSymbol": "META"}),
        ("spin-off", {"newSymbol": "GEHC", "ratio": "0.5", "basisShare": "10"}),
    ],
)
def test_cash_sent_with_an_action_that_pays_none_is_refused_at_it(jane, kind, fields):
    """R3.11 (GH #755): a save sending a field its kind doesn't have is refused at that field;
    only a merger pays cash for each share (S2.4)."""
    a, fb = _holding(jane)
    r = _action(jane, a, fb, kind, cashPerShare="5.00", **fields)
    assert [e[0] for e in _refused(r)] == ["cashPerShare"]


@pytest.mark.parametrize(
    ("kind", "fields", "extra"),
    [
        ("symbol-change", {"newSymbol": "META"}, {"ratio": "2"}),
        ("merger", {"cashPerShare": "54.20"}, {"ratio": "0.2"}),
        ("spin-off", {"newSymbol": "GEHC", "ratio": "0.5", "basisShare": "10"},
         {"newPrice": "40"}),
        ("merger", {"newSymbol": "MSFT", "ratio": "0.2", "cashPerShare": "0"},
         {"newPrice": "40"}),
        ("merger", {"cashPerShare": "54.20"}, {"newPrice": "40"}),
        ("merger", {"newSymbol": "MSFT", "ratio": "0.2", "cashPerShare": "0"},
         {"basisShare": "10"}),
        ("split", {"ratio": "2"}, {"newSymbol": "META"}),
    ],
)  # fmt: skip
def test_a_field_the_actions_kind_doesnt_have_is_refused_at_it(jane, kind, fields, extra):
    """R3.11 (GH #755), S2.4: a ratio with a symbol change or an all-cash merger, a new
    share's price with anything but a merger paid in cash and shares, the basis share with
    anything but a spin-off, a new symbol with a split: each refused at its field, in the
    words every field not of its record's kind has, never taken and dropped."""
    a, fb = _holding(jane)
    r = _action(jane, a, fb, kind, **fields, **extra)
    [field] = extra
    assert _refused(r) == [(field, "not-of-kind", "Not a field of the kind chosen.")]


def test_undoing_an_action_deletes_its_live_leg_and_no_other_row_pointing_at_it(server, jane):
    """S2.4: deleting either leg of an action deletes the other, by who deleted it. A row of
    another kind pointing at the leg, or a leg deleted already (by someone else, earlier), is
    left as it is: no save makes either, so both are made by hand."""
    from moolakata import corporate, ids
    from moolakata.store.entities.accounts import Transaction

    bob = make_user(server, "bob").id
    a, fb = _holding(jane)
    act = saved(_action(jane, a, fb, "symbol-change", newSymbol="META"))
    old_id, leg_id = [t["id"] for t in act["transactions"]]
    earlier = T0 - dt.timedelta(days=1)
    with server.db.tx(unscoped="test") as s:
        old = s.get(Transaction, old_id)

        def pointing(kind):
            return Transaction(id=ids.new_id("Txn"), accountId=a, date=old.date, kind=kind,
                               amount=old.amount, instrumentId=fb, createdById=old.createdById,
                               transferId=old_id)  # fmt: skip

        other, gone = pointing("buy"), pointing("symbol-change")
        gone.mark_deleted(bob, earlier)
        s.add_all([other, gone])
        s.flush()
        jane_id = old.createdById
        corporate.undo(s, jane_id, old)
        after = {t: (s.get(Transaction, t).deletedById, s.get(Transaction, t).deletedAt)
                 for t in (leg_id, other.id, gone.id)}  # fmt: skip
        s.rollback()  # the hand-made rows never kept
    assert after == {leg_id: (jane_id, T0), other.id: (None, None), gone.id: (bob, earlier)}


@pytest.mark.xfail(
    strict=True,
    reason="mutation bug: a corporate action's leg is let go of its other leg when "
    "transferWithId is sent empty, though an action's transaction keeps its figures",
)
def test_an_actions_leg_is_never_let_go_of_its_other_leg(server, jane):
    """S2.4: a corporate action's transaction changes only its memo, category, tags and mark;
    its legs stay one action, so letting the new symbol's leg go of the old one is refused,
    as any other change to its figures is, and the two stay paired."""
    from edits import change
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Transaction

    a, fb = _holding(jane)
    saved(_action(jane, a, fb, "symbol-change", newSymbol="META"))
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Transaction).where(Transaction.kind == "symbol-change")).all()
        [(leg, old)] = [(t.id, t.transferId) for t in rows if t.transferId]
    r = change(jane, "Txn", jane.get(f"/ui/api/transactions/{leg}").json(), transferWithId=None)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(None, "made-by-an-action")]
    with server.db.read(unscoped="test") as s:
        assert s.get(Transaction, leg).transferId == old
