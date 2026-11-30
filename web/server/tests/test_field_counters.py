"""Each field names the counter that governs it (docs/schema.md §2): the server's own writes of
fields a person's draft doesn't hold never make that draft stale, and a person's save is checked
against the counter governing what it writes (requirements S13.8.6)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in

from moolakata import alerts, clock, settings
from moolakata.store.entities.users import User

T0 = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)  # 08:00 in New York, past 07:00


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def test_the_daily_summary_never_makes_an_open_profile_stale(server, frozen):
    """S12.11.5: the summary marks when it last ran for each user, a field no draft holds and
    nothing watches; a Profile read before it is saved as it was read."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", None)
        s.get(User, jane.id).timeZone = "America/New_York"
    c = sign_in(server, "jane")
    version = c.get("/ui/api/profile").json()["version"]
    alerts.daily_summaries(server)
    with server.db.read(unscoped="test") as s:
        assert s.get(User, jane.id).alertSummaryAt == T0
    op = {"op": "update", "entity": "User", "id": jane.id, "version": version,
          "fields": {"displayName": "Jane Doe"}}  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 200, r.text
    assert c.get("/ui/api/profile").json()["displayName"] == "Jane Doe"
