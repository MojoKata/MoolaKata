"""A user's time zones over time (requirements S14.9.2): the entries read back are the user's
live ones, oldest first, whatever order the database gives its rows in."""

import datetime as dt

import pytest
from conftest import make_user

from moolakata import ids, user_zones
from moolakata.store.entities.users import UserTimeZone


@pytest.mark.parametrize("reverse", [False, True], ids=["as-stored", "reversed"])
def test_a_users_live_time_zones_are_read_oldest_first_in_any_row_order(server, reverse):
    """Written newest first, with one deleted and another user's between; SQLite's
    `reverse_unordered_selects` turns the order rows come in round, and the rule holds both
    ways (the time zone in effect at a moment is the latest started by then)."""
    from sqlalchemy import event

    jane = make_user(server, "jane").id
    john = make_user(server, "john").id
    rows = (
        (jane, "Asia/Tokyo", dt.date(2024, 5, 1), False),
        (jane, "Europe/Berlin", dt.date(1900, 1, 1), False),
        (john, "America/Denver", dt.date(2010, 1, 1), False),
        (jane, "America/Chicago", dt.date(2015, 3, 1), True),
        (jane, "America/New_York", dt.date(2018, 7, 1), False),
    )
    with server.db.tx(unscoped="test") as s:
        for user, zone, since, deleted in rows:
            e = UserTimeZone(id=ids.new_id("UsrTz"), userId=user, timeZone=zone, since=since)
            s.add(e)
            if deleted:
                e.mark_deleted(user)

    def order(conn):
        conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {'ON' if reverse else 'OFF'}")

    event.listen(server.db.engine, "begin", order)
    try:
        with server.db.read(unscoped="test") as s:
            read = [(e.timeZone, e.since) for e in user_zones.entries(s, jane)]
    finally:
        event.remove(server.db.engine, "begin", order)
    assert read == [
        ("Europe/Berlin", dt.date(1900, 1, 1)),
        ("America/New_York", dt.date(2018, 7, 1)),
        ("Asia/Tokyo", dt.date(2024, 5, 1)),
    ]
