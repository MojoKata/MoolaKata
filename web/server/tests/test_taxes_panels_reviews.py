"""The possible wash sales the tax panels flag for the preparer (requirements S3.8.5), each
rule on its own: which trade is a sale's own and never its match, however the database orders
the rows it isn't asked to order; shares bought back through a put assigned; another short
sale and a cover nearest the loss; one review a sale. Trades are written straight into the
store where the reviews read them, and the 8949 rows passed as the panel makes them."""

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

from sqlalchemy import text
from test_accounts import add, new_account
from test_taxpanels import book, trade
from test_taxpanels import panels as read_panels
from test_taxpanels_sales import jane, short_sale  # noqa: F401
from test_taxpanels_savings import _acct, _txn, _user, db  # noqa: F401

from moolakata import ids, people
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Instrument, OptionContract
from moolakata.store.entities.education import Relationship
from moolakata.taxes import panels

d = dt.date


class Desk:
    """A user's accounts trading XYZ and options on it, written straight into the store."""

    def __init__(self, s):
        self.s = s
        self.user = _user(s, "Ann", 1980)
        self.xyz = self.instrument("XYZ", "equity")

    def instrument(self, symbol: str, cls: str) -> Instrument:
        # The database is the module's: a symbol of this desk's own.
        i = Instrument(id=ids.new_id("Instr"), symbol=f"{symbol}.{ids.new_id('Instr')[-8:]}",
                       instrumentClass=cls)  # fmt: skip
        self.s.add(i)
        self.s.flush()
        return i

    def option(self, right: str, strike: str) -> Instrument:
        """An option on XYZ."""
        i = self.instrument(f"XYZ {right} {strike}", "option")
        self.s.add(OptionContract(id=ids.new_id("OptCt"), instrumentId=i.id,
                                  underlyingId=self.xyz.id, right=right, strike=D(strike),
                                  expiry=d(2026, 12, 18)))  # fmt: skip
        self.s.flush()
        return i

    def account(self, name: str) -> Account:
        return self.s.get(Account, _acct(self.s, self.user, name, "brokerage"))

    def trade(self, account: Account, day, kind: str, inst: Instrument, qty="1", **kw):
        return _txn(self.s, account.id, day, kind, "0", instrumentId=inst.id, quantity=D(qty),
                    **kw)  # fmt: skip

    def ended(self, account: Account, day, how: str, option: Instrument, kind: str, qty="100"):
        """An option assigned or exercised, and the XYZ trade its end made."""
        end = self.trade(account, day, how, option)
        return self.trade(account, day, kind, self.xyz, qty, optionTransactionId=end.id)


def loss(account: Account, inst: Instrument, acquired, sold, sale_id=None, short=False):
    """An 8949 row of a sale at a 900 loss, as the panel makes it."""
    return panels.Row(
        description="x", acquired=acquired, sold=sold, proceeds=D(5100), basis=D(6000),
        code="", adjustment=D(0), longTerm=False, box="A", account=account.name,
        accountId=account.id, saleId=sale_id, instrumentId=inst.id, short=short,
    )  # fmt: skip


def in_both_orders(s, read):
    """What `read` gives with the rows the database isn't asked to order as stored, then
    turned round (SQLite's reverse_unordered_selects)."""
    got = []
    try:
        for on in ("OFF", "ON"):
            s.execute(text(f"PRAGMA reverse_unordered_selects = {on}"))
            got.append(read())
    finally:
        s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
    return got


def rules(reviews) -> list:
    return [(w.rules, w.replacedOn, w.replacementAccount) for w in reviews]


def test_an_options_own_opening_is_its_own_accounts_and_an_opening(db):  # noqa: F811
    """S3.8.5.2: the trade that opened the option sold is never its own match. It is the
    opening in the sale's own account on the day bought: the same option opened that day in an
    account the book doesn't count, or a close of it that day in its own, is not it, so the
    opening is never taken for its match, in either order the rows come."""
    with db.tx(unscoped="test") as s:
        k = Desk(s)
        mine, theirs = k.account("Mine"), k.account("Not counted")
        call = k.option("call", "500")
        k.trade(theirs, d(2026, 2, 2), "buy-to-open", call)
        # An earlier one closed the day the one sold was opened.
        k.trade(mine, d(2026, 1, 5), "buy-to-open", call)
        k.trade(mine, d(2026, 2, 2), "sell-to-close", call)
        k.trade(mine, d(2026, 2, 2), "buy-to-open", call)
        sold = loss(mine, call, d(2026, 2, 2), d(2026, 3, 2))
        got = in_both_orders(s, lambda: panels._option_reviews(s, [sold], [mine], {call.id: call}))
    assert got == [[], []]


def test_a_stock_bought_back_through_a_put_assigned_is_flagged(db):  # noqa: F811
    """S3.8.5.3: shares bought through a put assigned to the user within 30 days of a loss
    sale; the put written long before, so it flags nothing of its own."""
    with db.tx(unscoped="test") as s:
        k = Desk(s)
        a = k.account("Brokerage")
        put = k.option("put", "60")
        k.trade(a, d(2026, 3, 1), "sell-to-open", put)
        k.ended(a, d(2026, 6, 15), "assign", put, "buy")
        sold = loss(a, k.xyz, d(2026, 1, 5), d(2026, 6, 1))
        got = panels._option_reviews(s, [sold], [a], {k.xyz.id: k.xyz})
    assert rules(got) == [(("through-option",), d(2026, 6, 15), "Brokerage")]


def test_a_put_assigned_the_day_a_short_opened_is_not_the_option_that_opened_it(db):  # noqa: F811
    """S3.8.5.4: the option that opened the short sale a loss closes is the trade itself, and
    only that one: a put assigned the same day, before two calls sold the 100 shares it bought
    and shorted 100 more, is not. The put written again within 30 days of the cover is an
    option on the stock."""
    with db.tx(unscoped="test") as s:
        k = Desk(s)
        a = k.account("Brokerage")
        call, put = k.option("call", "50"), k.option("put", "60")
        opened = d(2026, 7, 1)
        k.ended(a, opened, "assign", put, "buy")
        k.ended(a, opened, "assign", call, "sell", qty="200")
        k.trade(a, d(2026, 8, 22), "sell-to-open", put)
        cover = k.trade(a, d(2026, 8, 25), "buy", k.xyz, "100")
        sold = loss(a, k.xyz, opened, d(2026, 8, 25), sale_id=cover.id, short=True)
        got = panels._option_reviews(s, [sold], [a], {k.xyz.id: k.xyz})
    assert rules(got) == [(("option",), d(2026, 8, 22), "Brokerage")]


def test_another_accounts_call_assigned_that_day_is_not_the_option_that_opened_a_short(db):  # noqa: F811
    """S3.8.5.4: a call on XYZ assigned in another account the day the short sale opened is
    not the trade itself: bought within 30 days of the cover in the short's own account, it is
    an option on the stock."""
    with db.tx(unscoped="test") as s:
        k = Desk(s)
        a, other = k.account("Brokerage"), k.account("Other")
        call, call55 = k.option("call", "50"), k.option("call", "55")
        opened = d(2026, 7, 1)
        k.ended(a, opened, "assign", call, "sell")
        k.ended(other, opened, "assign", call55, "sell")
        k.trade(a, d(2026, 8, 20), "buy-to-open", call55)
        cover = k.trade(a, d(2026, 8, 25), "buy", k.xyz, "100")
        sold = loss(a, k.xyz, opened, d(2026, 8, 25), sale_id=cover.id, short=True)
        got = panels._option_reviews(s, [sold], [a], {k.xyz.id: k.xyz})
    assert rules(got) == [(("option",), d(2026, 8, 20), "Brokerage")]


def test_a_short_covered_through_a_call_exercised_is_not_its_own_replacement(db):  # noqa: F811
    """S3.8.2, S3.8.5.4: a short sale's loss closed by shares a call exercised bought: those
    shares close it, never replace it, and the call whose exercise made the cover is the trade
    itself. With nothing else near, nothing is flagged."""
    with db.tx(unscoped="test") as s:
        k = Desk(s)
        a = k.account("Brokerage")
        written, bought = k.option("call", "50"), k.option("call", "45")
        opened = d(2026, 7, 1)
        k.trade(a, d(2026, 6, 1), "sell-to-open", written)
        k.ended(a, opened, "assign", written, "sell")
        k.trade(a, d(2026, 8, 10), "buy-to-open", bought)
        cover = k.ended(a, d(2026, 8, 25), "exercise", bought, "buy")
        sold = loss(a, k.xyz, opened, d(2026, 8, 25), sale_id=cover.id, short=True)
        got = panels._option_reviews(s, [sold], [a], {k.xyz.id: k.xyz})
    assert rules(got) == []


# ---------- Another short sale, and a cover, near a loss (S3.8.5.1, S3.8.5.5) ----------

A1, A2 = SimpleNamespace(id="a1", name="One"), SimpleNamespace(id="a2", name="Two")
XYZ = {"XYZ": SimpleNamespace(symbol="XYZ")}


def closed(gain="-900", sale_id="S1", short=True):
    """A row of 100 XYZ sold or covered in account a1 on Aug 25, a short one opened Aug 1."""
    return panels.Row(
        description="x", acquired=d(2026, 8, 1), sold=d(2026, 8, 25), proceeds=D(5100),
        basis=D(5100) - D(gain), code="", adjustment=D(0), longTerm=False, box="A",
        account="One", accountId="a1", saleId=sale_id, instrumentId="XYZ", short=short,
    )  # fmt: skip


def test_a_short_sales_review_names_the_other_short_sale_nearest_its_cover():
    # 29 days before against 7 after: the nearest, not the first.
    shorts = [
        (A2, "XYZ", d(2026, 7, 27), D(100)),
        (A2, "XYZ", d(2026, 9, 1), D(40)),
    ]
    got = panels._short_reviews(None, [closed()], shorts, [], XYZ)
    assert [(w.replacedOn, w.replacementQty) for w in got] == [(d(2026, 9, 1), D(40))]


def test_a_spouses_accounts_add_to_the_books_short_sales_never_replace_them(server, jane):  # noqa: F811
    """S3.8.5.1, S10.10.4: a spouse's account with no short sale of its own takes nothing from
    those of the book's accounts: the other short sale is still near the loss."""
    from moolakata.store.entities.taxes import TaxBook

    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "100000.00", "2026-01-02", kind="deposit")
    short_sale(jane, brk["id"], "2026-06-01", "2026-07-01")
    short_sale(jane, brk["id"], "2026-07-02", "2026-07-26", strike="55")
    trade(jane, brk["id"], "2026-08-25", "buy", "100", "60", "XYZ")  # covers the first
    with server.db.tx(unscoped="test: a spouse's account") as s:
        spouse = _acct(s, _user(s, "John", 1980), "John's", "brokerage")
    with server.db.read(unscoped="test") as s:
        _, washes = panels.form_8949(s, s.get(TaxBook, book(jane)), [s.get(Account, spouse)])
    assert [(w.rules, w.replacedOn) for w in washes] == [(("short-sale",), d(2026, 7, 26))]


def test_another_short_sale_in_another_of_the_books_accounts_flags_the_loss(jane):  # noqa: F811
    """S3.8.5.1: the short sales near a loss are those of every account the book counts, not
    only the last one read: Alpha's, read before Beta's, is near Beta's loss."""
    alpha = new_account(jane, name="Alpha", type="brokerage")
    beta = new_account(jane, name="Beta", type="brokerage", mask="2222")
    for a in (alpha, beta):
        add(jane, a["id"], "100000.00", "2026-01-02", kind="deposit")
    short_sale(jane, beta["id"], "2026-06-01", "2026-07-01")
    short_sale(jane, alpha["id"], "2026-07-02", "2026-07-26", strike="55")
    trade(jane, beta["id"], "2026-08-25", "buy", "100", "60", "XYZ")  # 900 lost
    got = [w for w in read_panels(jane, book(jane))["washes"] if w["review"]]
    assert [(w["account"], w["replacedOn"], w["replacementAccount"], w["rules"])
            for w in got] == [("Beta", "2026-07-26", "Alpha", ["short-sale"])]  # fmt: skip


def test_each_loss_sale_near_a_cover_is_a_review_of_its_own():
    """S3.8.5.5, S3.8.5: two sales at a loss near shares bought to close a short are two
    possible wash sales, one a sale, each carrying its own row."""
    made = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    buy = SimpleNamespace(instrumentId="XYZ", date=d(2026, 8, 20), createdAt=made, id="Txn_1")
    covers = [(A2, buy, D(5))]
    rows = [closed(sale_id="S1", short=False), closed(sale_id="S2", short=False)]
    got = panels._one_per_sale(panels._cover_reviews(rows, covers, XYZ))
    assert [(w.rules, w.row) for w in got] == [
        (("short-cover",), panels._row_key(rows[0])),
        (("short-cover",), panels._row_key(rows[1])),
    ]


def test_of_two_covers_as_near_a_loss_its_review_names_the_earlier():
    """S3.8.5.5: of two covers as near a loss sale, one before it and one after, its review
    names the earlier; of two on one day, the one made first, whatever order they came in."""
    made = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)

    def cover(day: int, n: int, qty: int):
        t = SimpleNamespace(instrumentId="XYZ", date=d(2026, 8, day), id=f"Txn_{n}",
                            createdAt=made + dt.timedelta(minutes=n))  # fmt: skip
        return (A2, t, D(qty))

    def named(*covers) -> list:
        got = panels._cover_reviews([closed(short=False)], list(covers), XYZ)
        return [(w.replacedOn, w.replacementQty) for w in got]

    assert named(cover(30, 1, 7), cover(20, 2, 3)) == [(d(2026, 8, 20), D(3))]
    assert named(cover(20, 2, 7), cover(20, 1, 3)) == [(d(2026, 8, 20), D(3))]


def test_the_days_a_marriage_began_in_the_year_are_the_two_users_own(db):  # noqa: F811
    """S3.8, S10.10.4: the days in a year a marriage between two users began, the year's first
    and last days included, are tried for whether they were married that year; a marriage of
    one of them to someone else never adds its day."""
    with db.tx(unscoped="test") as s:
        ann, bob = _user(s, "Ann", 1980), _user(s, "Bob", 1980)
        a, b = people.of_user(s, ann), people.of_user(s, bob)
        # Made after Bob, so Bob's id sorts first and he is person1 of their marriage: the one
        # a relationship not Ann's names as hers (`people.other`), were it read.
        cat = people.make(s, "Cat", "female", birth_date=dt.date(1980, 1, 1), owner_id=SYSTEM)
        assert b.id < cat.id
        for one, two, began, ended in (
            (a, b, d(2026, 1, 1), d(2026, 3, 1)),
            (b, cat, d(2026, 6, 1), d(2026, 12, 1)),
            (a, b, d(2026, 12, 31), None),  # married again
        ):
            first, second = sorted((one.id, two.id))  # a marriage's two are kept in order
            s.add(Relationship(id=ids.new_id("Rltn"), person1Id=first, person2Id=second,
                               relation="spouse", fromDate=began, toDate=ended))  # fmt: skip
        s.flush()
        got = panels._marriage_days(s, ann, bob, d(2026, 1, 1), d(2026, 12, 31))
    assert sorted(got) == [d(2026, 1, 1), d(2026, 12, 31)]
