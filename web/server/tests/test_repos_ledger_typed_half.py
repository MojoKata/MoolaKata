"""A transfer's half typed by hand is the row a bank's file brings later under the bank's
payee and day: the same amount in cents, within the days transfers pair across (requirements
S1.7), the closest; none when two are as close."""

import datetime as dt
from decimal import Decimal as D

from moolakata.ids import SYSTEM
from moolakata.importers.parsed import Row
from moolakata.ledger import transfers
from moolakata.store.entities.accounts import Transaction
from moolakata.store.repos import ledger

DAY = dt.date(2026, 10, 10)


def _half(name: str, days: int, amount: str = "-250.00") -> Transaction:
    return Transaction(createdById=SYSTEM, id=name, accountId="Acct_home", kind="transfer",
                       date=DAY + dt.timedelta(days=days), amount=D(amount))  # fmt: skip


def _row(amount: str = "-250.004") -> Row:
    # A file's sub-cent digits change nothing: compared in cents.
    return Row(DAY, "withdrawal", D(amount), payee="ONLINE TRANSFER")


def _found(halves: list[Transaction], row: Row) -> str | None:
    got = ledger._typed_half(halves, row)
    return got.id if got is not None else None


def test_a_files_row_is_the_closest_typed_half_of_its_amount_within_the_days():
    """Another amount on the day itself and the same amount past the days are not it; of two
    within them, the nearer is, whichever comes first."""
    halves = [
        _half("three days after", 3),
        _half("other amount that day", 0, "-25.00"),
        _half("past the days", -(transfers.DAYS + 1)),
        _half("a day before", -1),
    ]
    assert _found(halves, _row()) == "a day before"


def test_a_typed_half_exactly_the_days_away_is_the_files_row():
    assert transfers.DAYS == 4
    assert _found([_half("four days before", -4)], _row()) == "four days before"
    assert _found([_half("four days after", 4)], _row()) == "four days after"
    assert _found([_half("five days after", 5)], _row()) is None


def test_two_typed_halves_as_close_are_neither_and_none_is_none():
    halves = [_half("two days before", -2), _half("two days after", 2), _half("three", 3)]
    assert _found(halves, _row()) is None
    assert _found([], _row()) is None
