"""The tax panels' figures and words, each rule on its own: a network fee's sale (S8.19), the
Roth IRA's phase-out raised to the next $10 (S8.6), a mortgage's points read from its loan's
own terms (S1.9.6, S8.12), every sold home lived in listed however the database orders them
(S8.13), and words in a sentence. Records are written straight into the store where the
panels read them."""

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text
from test_taxpanels_savings import _acct, _book, _txn, _user, db  # noqa: F401

from moolakata import clock, ids, people
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Loan
from moolakata.store.entities.assets import Item, ResidencePeriod
from moolakata.taxes import panels

d = dt.date


# ---------- A network fee's sale on a move between one's own accounts (S8.19) ----------


def test_a_sale_is_a_transfers_network_fee_only_when_its_marked_one(db):  # noqa: F811
    """A sale is the network fee of a move between the owner's own accounts only when it is a
    fee's (its fitId says so) and names the move: another sale naming a transfer is not one,
    and no sale, or one not there, is none."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        wallet, cold = _acct(s, u, "Wallet", "crypto-wallet"), _acct(s, u, "Cold", "crypto-wallet")
        out = _txn(s, wallet, d(2026, 5, 1), "transfer", "0")
        into = _txn(s, cold, d(2026, 5, 1), "transfer", "0", transferId=out.id)
        out.transferId = into.id
        fee = _txn(s, wallet, d(2026, 5, 1), "sell", "1", fitId="btcfee:abc",
                   optionTransactionId=out.id)  # fmt: skip
        other = _txn(s, wallet, d(2026, 5, 1), "sell", "1", fitId="ofx:1",
                     optionTransactionId=out.id)  # fmt: skip
        unmarked = _txn(s, wallet, d(2026, 5, 1), "sell", "1", optionTransactionId=out.id)
        got = [panels._own_transfer_fee(s, x) for x in (fee.id, other.id, unmarked.id, None,
                                                        "Txn_not_there")]  # fmt: skip
    assert got == [True, False, False, False, False]


# ---------- The Roth IRA's phase-out (S8.6) ----------


@pytest.mark.parametrize(
    ("magi", "allowed"),
    [
        ("160019", "4000"),  # 3,990.50: raised to the next $10, never to the nearest
        ("160021", "3990"),  # 3,989.50
    ],
)
def test_a_roth_iras_cut_in_the_phase_out_is_raised_to_the_next_10(magi, allowed):
    # IRS Pub. 590-A worksheet 2-2: 2026's single phase-out, $153,000 to $168,000.
    assert panels.roth_allowed(D("7500"), D(magi), D("153000"), D("168000")) == D(allowed)


def test_a_roth_iras_amount_allowed_never_exceeds_its_limit():
    """IRS Pub. 590-A worksheet 2-2: an amount allowed is never more than the limit, here one
    an admin's correction made no multiple of $10: the whole of it at the phase-out's start,
    and just inside it, the amount raised to the next $10 stops at the limit."""
    got = [panels.roth_allowed(D("7505"), D(magi), D("153000"), D("168000"))
           for magi in ("153000", "153001")]  # fmt: skip
    assert got == [D("7505"), D("7505")]


# ---------- A mortgage's points (S1.9.6, S8.12) ----------


def test_a_mortgages_points_are_read_from_its_own_loans_terms(db):  # noqa: F811
    """A purchase's points, on a mortgage secured by the home it bought with no value typed
    for PMI (its terms read that from the home's basis): all in the year paid."""
    clock.fix(dt.datetime(2026, 12, 20, 12, tzinfo=dt.UTC))
    try:
        with db.tx(unscoped="test") as s:
            u = _user(s, "Ann", 1980)
            house = _acct(s, u, "House", "real-estate")
            home = Item(createdById=SYSTEM,
                        id=ids.new_id("Item"), accountId=house, name="12 Elm St",
                        acquiredOn=d(2026, 1, 1), costBasis=D(400000))  # fmt: skip
            s.add(home)
            mortgage = _acct(s, u, "Mortgage", "mortgage")
            s.add(Loan(id=ids.new_id("Loan"), accountId=mortgage, principal=D(300000),
                       startDate=d(2026, 1, 1), termMonths=360, rate=D(6),
                       points=D(2400), pointsPaidOn=d(2026, 1, 1), pointsPurpose="purchase",
                       securedById=home.id))  # fmt: skip
            s.flush()
            [row] = panels.loans_panel(s, _book(s, u))
    finally:
        clock.fix(None)
    assert (row.account, row.securedBy, row.points, row.pointsPurpose) == (
        "Mortgage", "12 Elm St", D(2400), "purchase"
    )  # fmt: skip


# ---------- Homes sold (S8.13) ----------


def test_every_sold_home_lived_in_is_listed_past_one_never_lived_in(db):  # noqa: F811
    """A home sold in the year with no residence periods is passed over, never the end of the
    list: the one lived in, after it by name, is listed, whichever the database reads first."""
    with db.tx(unscoped="test") as s:
        u = _user(s, "Ann", 1980)
        homes = _acct(s, u, "Homes", "real-estate")
        for name in ("Barn", "Elm St"):
            s.add(Item(createdById=SYSTEM,
                       id=ids.new_id("Item"), accountId=homes, name=name, acquiredOn=d(2020, 1, 1),
                       costBasis=D(100000), soldOn=d(2026, 6, 1), proceeds=D(150000)))  # fmt: skip
        s.flush()
        elm = s.scalars(
            panels.select(Item).where(Item.accountId == homes, Item.name == "Elm St")
        ).one()
        me = people.make(s, "Ann Doe", "female", birth_date=dt.date(1980, 1, 1), owner_id=SYSTEM).id
        s.add(ResidencePeriod(createdById=SYSTEM,
                              id=ids.new_id("RsPrd"), itemId=elm.id, personId=me,
                              fromDate=d(2020, 1, 1)))  # fmt: skip
        s.flush()
        book = _book(s, u)
        got = []
        try:
            for on in ("OFF", "ON"):
                s.execute(text(f"PRAGMA reverse_unordered_selects = {on}"))
                got.append([(r.name, r.gain) for r in panels.residences(s, book)])
        finally:
            s.execute(text("PRAGMA reverse_unordered_selects = OFF"))
    assert got == [[("Elm St", D(50000))]] * 2


# ---------- Words in a sentence ----------


def test_words_in_a_sentence_are_joined_by_commas_and_the_last_by_and():
    """A list value's entries (S17.3.11), as the table's `list` type joins them."""
    from moolakata import words

    assert words.joined_list(["a"], None) == "a"
    assert words.joined_list(["a", "b"], None) == "a and b"
    assert words.joined_list(["a", "b", "c", "d"], None) == "a, b, c and d"
    assert words.joined_list(["a", "b"], "semicolon") == "a; b"
