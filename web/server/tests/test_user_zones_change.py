"""A change of a user's time zone from a date (requirements S14.9.2): what it keeps and replaces,
the one moment it replaces at, the Activity it logs (S10.8), and the bitcoin transactions it
dates again from 00:00 of that date in the new time zone (S1.6.2.6.1)."""

import datetime as dt
import itertools
import json
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import create, make, saved
from sqlalchemy import select
from test_bitcoin_sync import deep

from moolakata import clock, ids, timezones, user_zones, valuation
from moolakata.bitcoin import sync
from moolakata.ids import SYSTEM
from moolakata.prices import refresh as pricing
from moolakata.store.entities.accounts import Account, Transaction
from moolakata.store.entities.core import Activity
from moolakata.store.entities.prices import Price
from moolakata.store.entities.users import User
from moolakata.store.repos import ledger as repo

NOW = dt.datetime(2027, 3, 1, 15, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def chicago(monkeypatch):
    # The server's time zone is Chicago, unlike every one these tests choose, so a time zone
    # taken as Auto (the server's) in place of the one chosen gives other days.
    monkeypatch.setenv("TZ", "America/Chicago")
    timezones.host_zone.cache_clear()
    clock.fix(NOW)
    yield
    clock.fix(None)
    timezones.host_zone.cache_clear()


def _own(server, user_id: str, zone: str) -> None:
    """The user's time zone as one they never changed: no entry, theirs at every moment."""
    with server.db.tx(unscoped="test: the user's time zone") as s:
        s.get(User, user_id).timeZone = zone


def _since(c, zone: str, since: str):
    return saved(create(c, "UsrTz", timeZone=zone, since=since))


def _kept(server, user_id: str) -> list[tuple[str, dt.date]]:
    with server.db.read(unscoped="test") as s:
        return [(e.timeZone, e.since) for e in user_zones.entries(s, user_id)]


def test_a_first_change_from_the_earliest_date_is_the_users_one_entry(server):
    """From 1 January 1900 the new time zone covers every moment: the one had before keeps
    no entry of its own."""
    jane = make_user(server, "jane").id
    _own(server, jane, "America/Los_Angeles")
    _since(sign_in(server, "jane"), "America/New_York", "1900-01-01")
    assert _kept(server, jane) == [("America/New_York", dt.date(1900, 1, 1))]


def test_a_correction_replaces_the_entries_from_its_date_on_at_one_moment_by_their_user(
    server, monkeypatch
):
    """An entry from the very date of the correction is replaced too, as is a later one; each
    is deleted by the user, at the one moment of the change (one save, one instant), with a
    clock that moves on at every reading so a second reading can't pass for the first."""
    jane = make_user(server, "jane")
    _own(server, jane.id, "America/Los_Angeles")
    with server.db.tx(unscoped="test: a user's earlier changes") as s:
        u = s.get(User, jane.id)
        user_zones.change(s, u, ids.new_id("UsrTz"), "America/Denver", dt.date(2027, 2, 1))
        user_zones.change(s, u, ids.new_id("UsrTz"), "Asia/Tokyo", dt.date(2027, 2, 15))
    with server.db.tx(unscoped="test: the correction") as s:
        u = s.get(User, jane.id)
        covered = {e.timeZone: e for e in user_zones.entries(s, jane.id)}
        ticks = itertools.count()
        monkeypatch.setattr(clock, "now", lambda: NOW + dt.timedelta(seconds=next(ticks)))
        user_zones.change(s, u, ids.new_id("UsrTz"), "America/New_York", dt.date(2027, 2, 1))
        s.flush()
        replaced = {
            zone: (e.deleted, e.deletedById, e.deletedAt)
            for zone, e in covered.items()
            if zone != "America/Los_Angeles"
        }
        assert replaced == {
            "America/Denver": (True, jane.id, NOW),
            "Asia/Tokyo": (True, jane.id, NOW),
        }
        assert not covered["America/Los_Angeles"].deleted, "from before its date: kept"
    assert _kept(server, jane.id) == [
        ("America/Los_Angeles", dt.date(1900, 1, 1)),
        ("America/New_York", dt.date(2027, 2, 1)),
    ]


def test_a_change_of_time_zone_is_logged_as_the_users_own_profile_change(server):
    """S10.8: one Activity entry, the user's doing about themselves, theirs, naming the field."""
    jane = make_user(server, "jane").id
    c = sign_in(server, "jane")
    with server.db.read(unscoped="test") as s:
        before = set(s.scalars(select(Activity.id)))
    _since(c, "America/New_York", "2027-02-01")
    with server.db.read(unscoped="test") as s:
        rows = [
            (a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId, a.forAdmins, a.detail)
            for a in s.scalars(select(Activity))
            if a.id not in before
        ]
    detail = json.dumps({"fields": ["timeZone"]})
    assert rows == [("profile.updated", jane, "user", jane, jane, False, detail)]


def test_a_correction_dates_again_from_00_00_of_its_date_in_the_new_time_zone(server):
    """Jane, in Los Angeles all along, was in Tokyo from Dec 31: Tokyo's Dec 31 began at 15:00
    UTC on Dec 30, so coins received at 01:00 UTC on Dec 31 (17:00 on Dec 30 in Los Angeles,
    19:00 in Chicago, the server's) are dated again to Tokyo's Dec 31."""
    jane = make_user(server, "jane").id
    _own(server, jane, "America/Los_Angeles")
    c = sign_in(server, "jane")
    w = make(c, "Acct", name="Cold storage", type="crypto-wallet").json()["id"]
    got = deep("b" * 64, dt.datetime(2026, 12, 31, 1, 0, tzinfo=dt.UTC), 5_000, 0)
    with server.db.tx(unscoped="test: a read") as s:
        sync.record(s, w, [got])

    def dated() -> dt.date:
        with server.db.read(unscoped="test") as s:
            return s.scalars(select(Transaction.date).where(Transaction.accountId == w)).one()

    assert dated() == dt.date(2026, 12, 30)
    with server.db.tx(unscoped="test: the correction") as s:
        u = s.get(User, jane)
        assert (
            user_zones.change(s, u, ids.new_id("UsrTz"), "Asia/Tokyo", dt.date(2026, 12, 31)) == 1
        )
    assert dated() == dt.date(2026, 12, 31)


# ---------- what a correction dates again


def _utc(*parts: int) -> dt.datetime:
    return dt.datetime(*parts, tzinfo=dt.UTC)


def _wallet(c) -> str:
    return make(c, "Acct", name="Cold storage", type="crypto-wallet").json()["id"]


def _record(server, account_id: str, *txs) -> None:
    with server.db.tx(unscoped="test: a read") as s:
        sync.record(s, account_id, list(txs))


def _correct(server, user_id: str, zone: str, since: dt.date) -> int:
    """The time zone saved from `since`, as Profile's save makes it; how many it dated again."""
    with server.db.tx(unscoped="test: the correction") as s:
        return user_zones.change(s, s.get(User, user_id), ids.new_id("UsrTz"), zone, since)


def _rows(server, account_id: str) -> dict[str, tuple]:
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Transaction).where(Transaction.accountId == account_id))
        return {t.fitId: (t.date, t.price, t.amount, t.deleted) for t in rows}


def _dates(server, account_id: str) -> dict[str, dt.date]:
    return {fit: row[0] for fit, row in _rows(server, account_id).items()}


DEC30, DEC31 = dt.date(2026, 12, 30), dt.date(2026, 12, 31)
JAN1, JAN2 = dt.date(2027, 1, 1), dt.date(2027, 1, 2)


def test_a_correction_dates_again_from_the_instant_it_starts_each_counted_once(server):
    """Jane, in Los Angeles all along by her one entry, was in Tokyo from Dec 31, whose 00:00
    is 15:00 UTC on Dec 30: coins received at that very instant and after are dated again to
    Tokyo's day, each counted once. One whose date was typed by hand stays, as does one whose
    day is the same in both; each lies between ones dated again, so whichever order the rows
    are read in, stopping at it leaves one undone."""
    jane = make_user(server, "jane").id
    assert _correct(server, jane, "America/Los_Angeles", user_zones.ALL_ALONG) == 0
    w = _wallet(sign_in(server, "jane"))
    _record(server, w,
            deep("1" * 64, _utc(2026, 12, 30, 15, 0), 1_000, 0),  # Dec 30 07:00 in LA
            deep("2" * 64, _utc(2026, 12, 30, 20, 0), 2_000, 0),  # typed Dec 20 below
            deep("3" * 64, _utc(2026, 12, 31, 3, 0), 3_000, 0),  # Dec 30 19:00 in LA
            deep("4" * 64, _utc(2027, 1, 1, 9, 0), 4_000, 0),  # Jan 1 in both
            deep("5" * 64, _utc(2027, 1, 1, 20, 0), 5_000, 0))  # fmt: skip
    with server.db.tx(unscoped="test: the owner types a date") as s:
        typed = s.scalars(select(Transaction).where(Transaction.fitId == "btc:" + "2" * 64))
        typed.one().date = dt.date(2026, 12, 20)
    assert _dates(server, w) == {
        "btc:" + "1" * 64: DEC30,
        "btc:" + "2" * 64: dt.date(2026, 12, 20),
        "btc:" + "3" * 64: DEC30,
        "btc:" + "4" * 64: JAN1,
        "btc:" + "5" * 64: JAN1,
    }
    assert _correct(server, jane, "Asia/Tokyo", DEC31) == 3
    assert _dates(server, w) == {
        "btc:" + "1" * 64: DEC31,
        "btc:" + "2" * 64: dt.date(2026, 12, 20),
        "btc:" + "3" * 64: DEC31,
        "btc:" + "4" * 64: JAN1,
        "btc:" + "5" * 64: JAN2,
    }


def test_a_correction_dates_again_its_users_live_wallet_records_alone(server):
    """Bob paid Jane in one transaction: his send and its fee's sale and cash are his, in his
    wallet, and keep their date when Jane corrects her time zone. So do her deleted record, and
    two made by hand with a moment that no read of a wallet made: one in her checking account,
    one typed in her wallet."""
    jane, bob = make_user(server, "jane").id, make_user(server, "bob").id
    for u in (jane, bob):
        _own(server, u, "America/Los_Angeles")
    hers, his = _wallet(sign_in(server, "jane")), _wallet(sign_in(server, "bob"))
    paid = _utc(2026, 12, 31, 1, 0)  # Dec 30 17:00 in Los Angeles, Dec 31 10:00 in Tokyo
    _record(server, his, deep("a" * 64, paid, -(50_000 + 2_000), 2_000))
    _record(server, hers, deep("a" * 64, paid, 50_000, 0), deep("b" * 64, paid, 7_000, 0))
    with server.db.tx(unscoped="test: rows made by hand") as s:
        gone = s.scalars(select(Transaction).where(Transaction.fitId == "btc:" + "b" * 64))
        gone.one().mark_deleted(jane)
        checking = Account(id=ids.new_id("Acct"), ownerId=jane, name="Checking", type="checking")
        s.add(checking)
        s.flush()
        other = checking.id
        for account_id, fit in ((other, "btc:" + "c" * 64), (hers, None)):
            s.add(Transaction(createdById=SYSTEM,
                              id=ids.new_id("Txn"), accountId=account_id, date=DEC30,
                              kind="transfer-in", amount=D(0), fitId=fit,
                              confirmedAt=paid))  # fmt: skip
    assert _correct(server, jane, "Asia/Tokyo", DEC31) == 1
    assert _dates(server, hers) == {
        "btc:" + "a" * 64: DEC31,
        "btc:" + "b" * 64: DEC30,
        None: DEC30,
    }
    assert _dates(server, other) == {"btc:" + "c" * 64: DEC30}
    assert _dates(server, his) == dict.fromkeys(
        ("btc:" + "a" * 64, "btcfee:" + "a" * 64, "btcfeecash:" + "a" * 64), DEC30
    )


def test_a_fee_dated_again_to_a_day_without_bitcoins_price_waits_at_0_without_one(
    server, monkeypatch
):
    """S8.19: a fee's sale is valued at its own day's price alone. Sent at 22:30 on Dec 31 in
    Los Angeles, 01:30 on Jan 1 in New York: dated again to Jan 1, which has no price, the
    fee's sale and cash wait at 0 and the sale keeps no price, Dec 31's least of all. A deleted
    row of the fee stays as it was."""
    monkeypatch.setattr(valuation, "_closes", [])
    monkeypatch.setattr(valuation, "_history", [])
    pricing.install()  # stored closes value the fee, as the running server reads them
    jane = make_user(server, "jane").id
    _own(server, jane, "America/Los_Angeles")
    w = _wallet(sign_in(server, "jane"))
    with server.db.tx(unscoped="test: bitcoin's price on Dec 31 alone") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(Price(instrumentId=btc.id, date=DEC31, close=D("60000"), source="test"))
    _record(server, w, deep("a" * 64, _utc(2027, 1, 1, 6, 30), -(10_000_000 + 12_000), 12_000))
    with server.db.tx(unscoped="test: a row deleted by hand") as s:
        cash = s.scalars(select(Transaction).where(Transaction.fitId == "btcfeecash:" + "a" * 64))
        cash.one().mark_deleted(jane)
    sale, cash = "btcfee:" + "a" * 64, "btcfeecash:" + "a" * 64
    assert {k: v for k, v in _rows(server, w).items() if k != "btc:" + "a" * 64} == {
        sale: (DEC31, D("60000"), D("7.20"), False),
        cash: (DEC31, None, D("-7.20"), True),
    }
    assert _correct(server, jane, "America/New_York", dt.date(2026, 12, 1)) == 1
    assert _rows(server, w) == {
        "btc:" + "a" * 64: (JAN1, None, D(0), False),
        sale: (JAN1, None, D(0), False),
        cash: (DEC31, None, D("-7.20"), True),
    }
