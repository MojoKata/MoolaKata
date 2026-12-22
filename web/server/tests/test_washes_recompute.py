"""Wash sales worked out again (requirements S3.8, S10.10.4): from the trades of the user's
household alone, in its live accounts, with a reinvestment a replacement as a buy is, a loss
in an IRA none, and no trace of a marriage once it is removed."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import make, remove
from sqlalchemy import select
from test_accounts import add, new_account
from test_people import me, relate
from test_positions import trade
from test_taxpanels import lots_on

from moolakata import clock, ids, washes
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Lot, Transaction, WashSale

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def user_id(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def rows(server, owner: str) -> list[tuple]:
    """An owner's stored wash sales: the sale, the replacement, shares and loss disallowed."""
    with server.db.read(unscoped="test: the wash sales read") as s:
        got = s.scalars(select(WashSale).where(WashSale.ownerId == owner))
        return sorted((w.saleId, w.replacementId, w.quantity, w.disallowed) for w in got)


def txn_ids(server, account_id: str, kind: str) -> list[str]:
    with server.db.read(unscoped="test: the trades read") as s:
        got = s.scalars(
            select(Transaction).where(Transaction.accountId == account_id, Transaction.kind == kind)
        )
        return [t.id for t in sorted(got, key=lambda t: t.date)]


def loss_sale(c, account_id: str, symbol: str = "AAPL") -> None:
    """Ten shares bought at $200 and sold on 2026-06-01 at $150: a $500 long-term loss."""
    trade(c, account_id, "2025-03-01", "buy", "10", "200", symbol)
    trade(c, account_id, "2026-06-01", "sell", "10", "150", symbol)


def test_a_households_wash_sales_are_its_own_from_its_live_accounts_and_counted(server, frozen):
    """S3.8: the wash sales worked out for a user are their household's alone, another user's
    stored ones left as they are, and a buy in an account deleted since replaces nothing; the
    count is of those stored, none for a user without accounts."""
    make_user(server, "jane")
    make_user(server, "bob")
    make_user(server, "carol")
    jane, bob, carol = (sign_in(server, n) for n in ("jane", "bob", "carol"))
    j, b, k = user_id(jane), user_id(bob), user_id(carol)
    # Bob's own wash sale, stored when his buy was saved.
    his = new_account(bob, name="Bob's brokerage", type="brokerage")["id"]
    loss_sale(bob, his, "MSFT")
    trade(bob, his, "2026-06-10", "buy", "10", "155", "MSFT")
    bobs = rows(server, b)
    assert [(q, d) for *_, q, d in bobs] == [(D(10), D("500.00"))]
    # Jane's loss, replaced by four shares in an account deleted later: a plain loss then.
    mine = new_account(jane, name="Brokerage", type="brokerage")["id"]
    old = new_account(jane, name="Old", type="brokerage")["id"]
    loss_sale(jane, mine)
    trade(jane, old, "2026-06-10", "buy", "4", "155", "AAPL")
    [sale] = txn_ids(server, mine, "sell")
    [buy] = txn_ids(server, old, "buy")
    assert rows(server, j) == [(sale, buy, D(4), D("200.00"))]
    assert rows(server, b) == bobs, "Jane's trades leave Bob's wash sale as it was"
    with server.db.tx(unscoped="test: the account deleted, its trades kept") as s:
        s.get(Account, old).mark_deleted(SYSTEM)
        s.flush()
        assert washes.recompute(s, j) == 0
        assert washes.recompute(s, k) == 0, "no accounts: none"
        assert washes.recompute(s, b) == 1, "Bob's one, counted alone"
    assert rows(server, j) == []
    assert rows(server, b) == bobs


def test_a_reinvested_dividend_replaces_a_loss_as_a_buy_does(server, frozen):
    """S3.8.1: shares reinvested within 30 days of a loss sale replace it: 2 of the 10 sold
    disallow 2/10 of the $500 loss."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    loss_sale(jane, a)
    add(jane, a, "-310.00", "2026-06-10", kind="reinvest", symbol="AAPL", quantity="2",
        price="155")  # fmt: skip
    [sale] = txn_ids(server, a, "sell")
    [again] = txn_ids(server, a, "reinvest")
    assert rows(server, user_id(jane)) == [(sale, again, D(2), D("100.00"))]


def test_a_loss_sale_in_an_ira_is_no_wash_sale(server, frozen):
    """S3.8.1: a wash sale is a loss sale in a taxable account; shares sold at a loss in an IRA
    and bought again in a brokerage account keep the price paid."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    ira = new_account(jane, name="IRA", type="ira")["id"]
    brk = new_account(jane, name="Brokerage", type="brokerage")["id"]
    loss_sale(jane, ira)
    trade(jane, brk, "2026-06-10", "buy", "10", "155", "AAPL")
    assert rows(server, user_id(jane)) == []
    held = next(r for r in jane.get("/ui/api/positions").json()["open"] if r["symbol"] == "AAPL")
    assert held["cost"] == "1550.00"


@pytest.fixture
def married(server, frozen):
    """Jane and John, married since 2009 by Jane's entry (her side confirms it, S10.10.4),
    and the marriage."""
    make_user(server, "jane")
    make_user(server, "john", sex="male")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    wed = relate(jane, me(jane), me(john), "spouse", fromDate="2009-06-14")
    return jane, john, wed


def test_a_marriage_removed_leaves_its_wash_sales_off_shares_moved_since(server, married):
    """S3.8, S10.10.4: while married, the first spouse's buy replaces the other's loss; the
    marriage removed, those shares, moved since to another of the first spouse's accounts and
    sold there at a loss, carry no part of it: the loss on them is the price paid less the
    proceeds, $150, all of it washed by their buy back. The spouses are worked out again one
    after the other, the first while the other's wash sale is still stored."""
    jane, john, wed = married
    first, second = sorted((jane, john), key=user_id)
    theirs = new_account(second, name="Theirs", type="brokerage")["id"]
    here = new_account(first, name="Here", type="brokerage")["id"]
    there = new_account(first, name="There", type="brokerage")["id"]
    loss_sale(second, theirs)
    trade(first, here, "2026-06-10", "buy", "10", "155", "AAPL")
    [bought] = txn_ids(server, here, "buy")
    assert [(q, d) for _, r, q, d in rows(server, user_id(second)) if r == bought] == [
        (D(10), D("500.00"))
    ]
    # The ten shares moved from one account to the other, a pair of transfers (S1.7).
    with server.db.tx(unscoped="test: the shares moved") as s:
        stock = s.get(Transaction, bought).instrumentId
        day = dt.date(2026, 7, 1)
        out = Transaction(createdById=SYSTEM,
                          id=ids.new_id("Txn"), accountId=here, date=day, kind="transfer-out",
                          lotMethod="fifo",
                          amount=D(0), instrumentId=stock, quantity=D(-10))  # fmt: skip
        into = Transaction(createdById=SYSTEM,
                           id=ids.new_id("Txn"), accountId=there, date=day, kind="transfer-in",
                           amount=D(0), instrumentId=stock, quantity=D(10))  # fmt: skip
        s.add_all([out, into])
        s.flush()
        out.transferId, into.transferId = into.id, out.id
    trade(first, there, "2026-08-01", "sell", "10", "140", "AAPL")
    trade(first, there, "2026-08-10", "buy", "10", "145", "AAPL")
    assert remove(jane, "Rltn", wed).status_code == 200
    [sale] = txn_ids(server, there, "sell")
    [back] = txn_ids(server, there, "buy")
    assert rows(server, user_id(first)) == [(sale, back, D(10), D("150.00"))]
    assert rows(server, user_id(second)) == []


def _wash(lot: str | None) -> WashSale:
    return WashSale(id=ids.new_id("WashS"), ownerId="u", saleId="S", replacementId="R",
                    quantity=D(1), disallowed=D(5), heldFrom=dt.date(2026, 1, 2),
                    createdAt=T0, lotId=lot)  # fmt: skip


def test_two_rounds_wash_sales_are_the_same_by_their_lots_in_any_order():
    """S3.8.2: a wash sale is its sold lot's, so rounds that differ in the lot alone differ;
    one without a lot sits beside one with, in either order."""
    assert washes._same([_wash("A"), _wash(None)], [_wash(None), _wash("A")])
    assert not washes._same([_wash("A")], [_wash("B")])


def _moved(server, here: str, there: str, bought: str, day: dt.date) -> None:
    """The ten shares of a buy moved from one account to another, a pair of transfers (S1.7)."""
    with server.db.tx(unscoped="test: the shares moved") as s:
        stock = s.get(Transaction, bought).instrumentId
        out = Transaction(createdById=SYSTEM,
                          id=ids.new_id("Txn"), accountId=here, date=day, kind="transfer-out",
                          lotMethod="fifo",
                          amount=D(0), instrumentId=stock, quantity=D(-10))  # fmt: skip
        into = Transaction(createdById=SYSTEM,
                           id=ids.new_id("Txn"), accountId=there, date=day, kind="transfer-in",
                           amount=D(0), instrumentId=stock, quantity=D(10))  # fmt: skip
        s.add_all([out, into])
        s.flush()
        out.transferId, into.transferId = into.id, out.id


def test_a_deferred_loss_follows_its_shares_moved_in_kind_to_another_account(server, frozen):
    """S3.8.3, S3.8.4: the $500 loss washed by a buy back of ten shares in A makes their basis
    $2,050; moved in kind to B and sold there for $1,400, the loss is $650, all of it washed by
    the buy back in B: that sale realizes $0 and the new lot costs $1,450 + $650 = $2,100."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="A", type="brokerage")["id"]
    b = new_account(jane, name="B", type="brokerage")["id"]
    loss_sale(jane, a)
    trade(jane, a, "2026-06-10", "buy", "10", "155", "AAPL")
    [first] = txn_ids(server, a, "sell")
    _, bought = txn_ids(server, a, "buy")  # the buy back, after the shares sold
    _moved(server, a, b, bought, dt.date(2026, 7, 1))
    trade(jane, b, "2026-08-01", "sell", "10", "140", "AAPL")
    trade(jane, b, "2026-08-10", "buy", "10", "145", "AAPL")
    [second] = txn_ids(server, b, "sell")
    [back] = txn_ids(server, b, "buy")
    assert rows(server, user_id(jane)) == sorted(
        [(first, bought, D(10), D("500.00")), (second, back, D(10), D("650.00"))]
    )
    v = jane.get("/ui/api/positions").json()
    assert [r["realized"] for r in v["closed"] if r["symbol"] == "AAPL"] == ["0.00", "0.00"]
    [held] = [r for r in v["open"] if r["symbol"] == "AAPL"]
    assert held["cost"] == "2100.00"


def _trade(c, account_id: str, day: str, kind: str, qty: str, price: str, symbol="AAPL") -> str:
    """A trade saved through the API; its transaction's id."""
    amount = D(qty) * D(price)
    return add(c, account_id, f"{-amount if kind == 'buy' else amount:.2f}", day, kind=kind,
               symbol=symbol, quantity=qty, price=price)["id"]  # fmt: skip


def test_shares_the_sale_sold_never_replace_it_and_what_is_left_of_their_buy_does(server, frozen):
    """S3.8.2: a sale of 15 takes the 10 bought long ago at $200 and 5 of the 10 bought a week
    before at $150; the 5 still held of that buy replace 5 of the older lot's shares, 5/10 of
    its $600 loss, and nothing replaces the newer lot's own $50 loss."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _trade(jane, a, "2025-03-01", "buy", "10", "200")
    week = _trade(jane, a, "2026-05-25", "buy", "10", "150")
    sale = _trade(jane, a, "2026-06-01", "sell", "15", "140")
    assert rows(server, user_id(jane)) == [(sale, week, D(5), D("300.00"))]


def test_a_buy_whose_shares_the_sale_sold_in_two_parts_replaces_none_of_it(server, frozen):
    """S3.8.2, S3.8.3: a buy a week before an earlier loss replaces 4 of its shares, split into
    their own lot; a later sale of all that buy's shares, both parts, and of what is left of the
    oldest lot leaves nothing of it to replace that sale: the buy after it does, nearest first,
    the oldest lot's 6 shares ($360 of loss) and then 4 of the 6 of the buy's rest ($40 of its
    $60); the replacing part's own loss, $40 at the sale's price and the $200 it took, stays."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _trade(jane, a, "2025-03-01", "buy", "10", "200")
    first = _trade(jane, a, "2026-05-20", "sell", "4", "150")
    week = _trade(jane, a, "2026-05-25", "buy", "10", "150")
    then = _trade(jane, a, "2026-06-01", "sell", "16", "140")
    after = _trade(jane, a, "2026-06-10", "buy", "10", "150")
    assert rows(server, user_id(jane)) == sorted(
        [
            (first, week, D(4), D("200.00")),
            (then, after, D(6), D("360.00")),
            (then, after, D(4), D("40.00")),
        ]
    )


def test_another_buy_on_the_day_the_sold_lot_was_bought_replaces_it(server, frozen):
    """S3.8.2: only the shares bought in the lot that was sold are never its replacement: a
    second buy of 5 the same day, in the same account, replaces 5 of the 10 sold, $250 of the
    $500 loss. The account takes the highest cost first, so the sale takes the $200 lot."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage", lotMethod="hifo")["id"]
    _trade(jane, a, "2026-05-20", "buy", "10", "200")
    same_day = _trade(jane, a, "2026-05-20", "buy", "5", "190")
    sale = _trade(jane, a, "2026-06-01", "sell", "10", "150")
    assert rows(server, user_id(jane)) == [(sale, same_day, D(5), D("250.00"))]


def test_shares_moved_in_and_sold_at_a_loss_with_none_bought_are_no_wash_sale(server, frozen):
    """S3.8.1: a loss on shares moved in from elsewhere (S2.2), with none of them bought or
    reinvested in the household, has no replacement: the sale is saved and nothing is stored."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    moved = [{"acquiredOn": "2024-03-04", "quantity": "10", "costBasis": "2000"}]
    add(jane, a, "0.00", "2026-05-01", kind="transfer-in", symbol="KO", quantity="10",
        transferLots=moved)  # fmt: skip
    _trade(jane, a, "2026-06-01", "sell", "10", "150", "KO")
    assert rows(server, user_id(jane)) == []


def test_one_share_bought_back_on_the_thirtieth_day_after_is_a_wash_sale(server, frozen):
    """S3.8.1: within 30 days either side, the 30th included: one share sold at a $50 loss on
    June 1 and one bought on July 1 disallow all $50; one bought 31 days before replaces
    nothing."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _trade(jane, a, "2025-03-01", "buy", "1", "200")
    _trade(jane, a, "2026-05-01", "buy", "1", "210")
    sale = _trade(jane, a, "2026-06-01", "sell", "1", "150")
    back = _trade(jane, a, "2026-07-01", "buy", "1", "155")
    assert rows(server, user_id(jane)) == [(sale, back, D(1), D("50.00"))]


def _two_losses(server) -> tuple:
    """Jane's two $500 losses, May 20 and June 1, and two buy backs: May 28's nearer both."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _trade(jane, a, "2025-03-01", "buy", "20", "200")
    may = _trade(jane, a, "2026-05-20", "sell", "10", "150")
    near = _trade(jane, a, "2026-05-28", "buy", "10", "155")
    june = _trade(jane, a, "2026-06-01", "sell", "10", "150")
    later = _trade(jane, a, "2026-06-15", "buy", "10", "155")
    return jane, a, (may, near, june, later)


def test_a_buy_another_loss_used_up_leaves_the_next_nearest_to_replace(server, frozen):
    """S3.8.2: each replacement share counts against one sale only, the sales in the order
    made: May 28's buy replaces May 20's loss, so June 1's is replaced by June 15's."""
    jane, _, (may, near, june, later) = _two_losses(server)
    assert rows(server, user_id(jane)) == sorted(
        [(may, near, D(10), D("500.00")), (june, later, D(10), D("500.00"))]
    )


def test_an_accounts_wash_sales_between_two_days_are_those_of_its_sales_on_them(server, frozen):
    """S8.4: a tax book's wash sales are those of the sales from its first day to its last,
    both included."""
    _, a, (may, _, june, _) = _two_losses(server)
    with server.db.read(unscoped="test: the wash sales read") as s:

        def sales(first: dt.date, last: dt.date) -> list[str]:
            return [w.saleId for w in washes.for_accounts(s, {a}, first, last)]

        assert sales(dt.date(2026, 5, 20), dt.date(2026, 5, 20)) == [may]
        assert sales(dt.date(2026, 6, 1), dt.date(2026, 6, 1)) == [june]
        assert sales(dt.date(2026, 5, 21), dt.date(2026, 5, 31)) == []


def test_a_former_spouses_buy_nearer_the_sale_leaves_the_sellers_own_to_replace_it(server):
    """S3.8, S10.10.4: a spouse's buy counts only while married on the day of the sale: John's
    buy two days after Jane's loss, after their marriage ended, replaces none of it, and her own
    nine days after replaces it all."""
    clock.fix(T0)
    try:
        make_user(server, "jane")
        make_user(server, "john", sex="male")
        jane, john = sign_in(server, "jane"), sign_in(server, "john")
        relate(jane, me(jane), me(john), "spouse", fromDate="2009-06-14", toDate="2026-05-01")
        hers = new_account(jane, name="Hers", type="brokerage")["id"]
        his = new_account(john, name="His", type="brokerage")["id"]
        _trade(jane, hers, "2025-03-01", "buy", "10", "200")
        sale = _trade(jane, hers, "2026-06-01", "sell", "10", "150")
        _trade(john, his, "2026-06-03", "buy", "10", "152")
        back = _trade(jane, hers, "2026-06-10", "buy", "10", "155")
        assert rows(server, user_id(jane)) == [(sale, back, D(10), D("500.00"))]
        assert rows(server, user_id(john)) == []
    finally:
        clock.fix(None)


def test_the_rest_of_the_sold_lots_own_buy_never_replaces_it_a_later_buy_does(server, frozen):
    """S3.8.2: 4 of 10 shares bought May 25 sold June 1 at a $200 loss: the 6 left of that buy,
    nearer the sale, are the sold lot's and never its replacement; June 10's 4 are."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    _trade(jane, a, "2026-05-25", "buy", "10", "200")
    sale = _trade(jane, a, "2026-06-01", "sell", "4", "150")
    back = _trade(jane, a, "2026-06-10", "buy", "4", "155")
    assert rows(server, user_id(jane)) == [(sale, back, D(4), D("200.00"))]


def test_shares_sold_from_a_buy_without_a_lot_are_that_buy_never_its_replacement(server, frozen):
    """S3.8.2: shares of a buy with no lot of its own (a hand-made row: every trade saved makes
    its lots) are the lot the sale sold, known by the day and account they were bought in: that
    buy, nearer the sale, never replaces it; June 10's buy back does."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")["id"]
    lotless = _trade(jane, a, "2026-05-25", "buy", "10", "200")
    with server.db.tx(unscoped="test: the buy's lot taken away") as s:
        for lot in s.scalars(select(Lot).where(Lot.transactionId == lotless)):
            s.delete(lot)
    sale = _trade(jane, a, "2026-06-01", "sell", "10", "150")
    back = _trade(jane, a, "2026-06-10", "buy", "10", "155")
    assert rows(server, user_id(jane)) == [(sale, back, D(10), D("500.00"))]


def test_a_household_runs_through_every_marriage_ever_of_each_in_it(server, frozen):
    """S3.8, S10.10.4: a household is the user and everyone ever married to them, and to those
    in turn: Ann's former husband Bo, and Cy, whom Bo married since, are all one household."""
    from moolakata.store.entities.education import Relationship

    ann, bo, cy = (make_user(server, n) for n in ("ann", "bo", "cy"))
    with server.db.tx(unscoped="test: two marriages, one after the other") as s:
        for one, two, start, end in ((ann, bo, 2000, 2010), (bo, cy, 2012, None)):
            s.add(Relationship(id=ids.new_id("Rltn"), person1Id=one.personId,
                               person2Id=two.personId, relation="spouse",
                               fromDate=dt.date(start, 1, 1),
                               toDate=dt.date(end, 1, 1) if end else None,
                               confirmed1At=T0))  # fmt: skip
        s.flush()
        assert washes.household(s, ann.id) == sorted([ann.id, bo.id, cy.id])


def test_of_two_buys_as_near_a_loss_the_earlier_replaces_it(server, frozen):
    """S3.8.2: of two buys as near the loss sale, five days before it and five after, the
    earlier replaces it."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="A", type="brokerage")["id"]
    loss_sale(jane, a)
    trade(jane, a, "2026-06-06", "buy", "10", "150", "AAPL")
    trade(jane, a, "2026-05-27", "buy", "10", "160", "AAPL")
    [sale] = txn_ids(server, a, "sell")
    _, before, _later = txn_ids(server, a, "buy")
    assert rows(server, user_id(jane)) == [(sale, before, D(10), D("500.00"))]


def test_a_deferred_loss_follows_its_shares_through_two_moves_in_kind(server, frozen):
    """S3.8.3, S3.8.4: the $500 loss washed by a buy back in A makes its ten shares' basis
    $2,050; moved to Z and on to M, each with money in first, and sold in M for $1,400, the
    loss is $650, all of it washed by the buy back in M. The accounts are worked out by name,
    M before Z, so M's shares are carried from Z only once Z's are carried from A."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a, z, m = (new_account(jane, name=n, type="brokerage")["id"] for n in "AZM")
    loss_sale(jane, a)
    trade(jane, a, "2026-06-10", "buy", "10", "155", "AAPL")
    [first] = txn_ids(server, a, "sell")
    _, bought = txn_ids(server, a, "buy")
    for account in (z, m):
        add(jane, account, "100.00", "2026-06-20", kind="deposit")
    _moved(server, a, z, bought, dt.date(2026, 7, 1))
    [moved_in] = txn_ids(server, z, "transfer-in")
    _moved(server, z, m, moved_in, dt.date(2026, 7, 15))
    trade(jane, m, "2026-08-01", "sell", "10", "140", "AAPL")
    trade(jane, m, "2026-08-10", "buy", "10", "145", "AAPL")
    [second] = txn_ids(server, m, "sell")
    [back] = txn_ids(server, m, "buy")
    assert rows(server, user_id(jane)) == sorted(
        [(first, bought, D(10), D("500.00")), (second, back, D(10), D("650.00"))]
    )


def test_a_wash_sale_rests_on_what_a_partial_pick_left_to_the_accounts_method(server, frozen):
    """S2.3, S3.8: in a LIFO account a sale of 15 picks 5 of the oldest lot (a gain); its other
    10 go newest first, the lot bought at $300, a $1,500 loss, which the 10 bought back nine
    days later replace whole. Taken oldest first instead, the loss would be $250 on 5."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage", lotMethod="lifo")["id"]
    _trade(jane, a, "2025-01-02", "buy", "10", "100")
    _trade(jane, a, "2026-01-02", "buy", "10", "200")
    _trade(jane, a, "2026-04-01", "buy", "10", "300")
    oldest = lots_on(jane, a, "2026-06-01")[("AAPL", "2025-01-02")]["lotId"]
    r = make(jane, "Txn", accountId=a, date="2026-06-01", kind="sell", symbol="AAPL",
             quantity="15", price="150", amount="2250.00",
             picks=[{"lotId": oldest, "quantity": "5"}])  # fmt: skip
    assert r.status_code == 200, r.text
    back = _trade(jane, a, "2026-06-10", "buy", "10", "155")
    assert rows(server, user_id(jane)) == [(r.json()["id"], back, D(10), D("1500.00"))]


def test_a_share_transfers_pairing_let_go_works_the_wash_sales_out_again(server, frozen):
    """S3.8.4 (#952): shares moved in kind carry their lots, and a wash sale resting on them,
    across the pair; the pairing let go, the moved-in shares have no basis, and the household's
    wash sales are worked out again at once, as a fresh round would: B's sale washes nothing."""
    from edits import change

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="A", type="brokerage")["id"]
    b = new_account(jane, name="B", type="brokerage")["id"]
    loss_sale(jane, a)
    trade(jane, a, "2026-06-10", "buy", "10", "155", "AAPL")
    [first] = txn_ids(server, a, "sell")
    _, bought = txn_ids(server, a, "buy")
    _moved(server, a, b, bought, dt.date(2026, 7, 1))
    trade(jane, b, "2026-08-01", "sell", "10", "140", "AAPL")
    trade(jane, b, "2026-08-10", "buy", "10", "145", "AAPL")
    assert len(rows(server, user_id(jane))) == 2
    [into] = txn_ids(server, b, "transfer-in")
    r = change(jane, "Txn", jane.get(f"/ui/api/transactions/{into}").json(), transferWithId=None)
    assert r.status_code == 200, r.text
    stored = rows(server, user_id(jane))
    with server.db.tx(unscoped="test: a fresh round") as s:
        washes.recompute(s, user_id(jane))
    assert stored == rows(server, user_id(jane))
    assert [(s_, q, d) for s_, _, q, d in stored] == [(first, D(10), D("500.00"))]
