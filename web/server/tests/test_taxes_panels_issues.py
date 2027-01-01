"""What the tax panels list to look at before a return is prepared (requirements S8.4), each
rule on its own: an option expired in the book's year with no end recorded (S3.6). Records are
written straight into the store where the panels read them."""

import datetime as dt
from decimal import Decimal as D

import pytest
from test_taxpanels_savings import _acct, _book, _txn, _user, db  # noqa: F401

from moolakata import clock, ids
from moolakata.store.entities.accounts import Instrument, OptionContract
from moolakata.taxes import panels

d = dt.date


# ---------- An option expired with no end recorded (S8.4, S3.6) ----------


@pytest.mark.parametrize(
    ("today", "listed"),
    [
        # Its expiry is still today: it may yet be exercised, so it isn't waiting on its end.
        (d(2026, 12, 31), [d(2026, 1, 1), d(2026, 12, 30)]),
        (d(2027, 1, 5), [d(2026, 1, 1), d(2026, 12, 30), d(2026, 12, 31)]),
    ],
)
def test_an_option_expired_in_the_year_and_before_today_is_listed(db, today, listed):  # noqa: F811
    """S3.6: an option still held whose expiry falls in the book's year, its first and last
    days included, and is past (not today) waits on its end being recorded; one expiring
    the year before or after is not this book's."""
    clock.fix(dt.datetime.combine(today, dt.time(12), dt.UTC))
    try:
        with db.tx(unscoped="test") as s:
            u = _user(s, "Ann", 1980)
            brk = _acct(s, u, "Brokerage", "brokerage")
            xyz = Instrument(id=ids.new_id("Instr"), symbol=f"XYZ.{ids.new_id('Instr')[-8:]}",
                             instrumentClass="equity")  # fmt: skip
            s.add(xyz)
            s.flush()
            symbol = {}
            for expiry in (d(2025, 12, 31), d(2026, 1, 1), d(2026, 12, 30), d(2026, 12, 31),
                           d(2027, 1, 1)):  # fmt: skip
                put = Instrument(id=ids.new_id("Instr"), symbol=f"{xyz.symbol} {expiry} P",
                                 instrumentClass="option")  # fmt: skip
                s.add(put)
                s.add(OptionContract(id=ids.new_id("OptCt"), instrumentId=put.id,
                                     underlyingId=xyz.id, right="put", strike=D(50),
                                     expiry=expiry))  # fmt: skip
                s.flush()
                symbol[expiry] = put.symbol
                _txn(s, brk, d(2025, 12, 1), "buy-to-open", "-100", instrumentId=put.id,
                     quantity=D(1))  # fmt: skip
            got = [(i.text if isinstance(i.text, str) else i.text.plain(), i.link)
                   for i in panels.issues(s, _book(s, u), [])
                   if i.kind == "option-unresolved"]  # fmt: skip
    finally:
        clock.fix(None)
    # Listed in the order the positions come; which are listed is the rule here.
    assert sorted(got) == sorted(
        (f"Brokerage: {symbol[day]} expired on {day:%b %-d} with no end recorded: expired, "
         "assigned or exercised", "/ui/positions/open")
        for day in listed
    )  # fmt: skip
