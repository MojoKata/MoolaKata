"""Activity filtered by its grid's columns (requirements S12.2.13, S13.8.5.3): When by the day
in the reader's time zone, Affected by what an entry is about, a kind or one of it, and Action
by its kind's own words or the name of what it is about; Affected's choices."""

import datetime as dt
import json

from conftest import make_user, sign_in
from test_accounts import new_account

from moolakata import activity
from moolakata.store.entities.users import User


def _read(c, query) -> list[dict]:
    r = c.get("/ui/api/activity", params={"filter": json.dumps(query), "limit": 200})
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_affected_keeps_a_kind_or_one_of_it_and_lists_its_choices(server):
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        activity.record(s, "profile.changed", actor=jane.id, owner=jane.id)  # about nothing
    c = sign_in(server, "jane")
    hers = new_account(c, name="Hers")
    spare = new_account(c, name="Spare", mask="3333")
    subjects = c.get("/ui/api/activity/subjects").json()["items"]
    assert {(x["kind"], x["id"], x["name"]) for x in subjects} >= {
        ("account", hers["id"], "Hers"),
        ("account", spare["id"], "Spare"),
    }
    one = _read(c, {"affected": {"$in": [f"account:{hers['id']}"]}})
    assert one and {x["subjectId"] for x in one} == {hers["id"]}
    every = _read(c, {"affected": {"$in": ["account"]}})
    assert {x["subjectId"] for x in every} == {hers["id"], spare["id"]}
    # About nothing: no value; and the rest by Negate.
    none = _read(c, {"affected": {"$eq": None}})
    assert none and all(x["subjectKind"] is None for x in none)
    rest = _read(c, {"affected": {"$not": {"$in": [f"account:{hers['id']}"]}}})
    assert hers["id"] not in {x["subjectId"] for x in rest}


def test_action_matches_its_kinds_words_or_the_name_of_what_it_is_about(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    hers = new_account(c, name="Café Hers")
    by_name = _read(c, {"action": {"$contains": "cafe"}})
    assert by_name and {x["subjectId"] for x in by_name} == {hers["id"]}
    assert _read(c, {"action": {"$contains": "cafe", "$exactCase": True}}) == []
    signed = _read(c, {"action": {"$contains": "signed in"}})
    assert signed and {x["kind"] for x in signed} == {"signin"}
    assert _read(c, {"action": {"$eq": "no such words"}}) == []
    # Never without a value: no value keeps nothing, and Negate everything.
    assert _read(c, {"action": {"$eq": None}}) == []
    total = c.get("/ui/api/activity", params={"limit": 200}).json()["total"]
    assert len(_read(c, {"action": {"$not": {"$eq": None}}})) == total


def test_action_matches_a_retired_kinds_words_as_recorded_and_no_other_kinds(server):
    """S12.2.13, S17.3.11: a kind the table no longer has reads as it was recorded, so Action
    matches those words; a kind the table still words is matched by its words now, never by
    the words it keeps."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        gone = activity.record(s, "ledger.mended", actor=jane.id, owner=jane.id)
        gone.text = "Jane mended the ledger of Checking"
        kept = activity.record(s, "profile.assumptions", actor=jane.id, owner=jane.id)
        kept.text = "Jane mended the ledger of Savings"  # words the table no longer makes
    c = sign_in(server, "jane")
    found = _read(c, {"action": {"$contains": "MENDED the ledger"}})
    assert [(x["id"], x["text"]) for x in found] == [(gone.id, gone.text)]
    assert _read(c, {"action": {"$contains": "MENDED", "$exactCase": True}}) == []
    assert [x["id"] for x in _read(c, {"action": {"$endsWith": "of Checking"}})] == [gone.id]
    assert _read(c, {"action": {"$eq": "no such words"}}) == []


def test_when_is_the_day_in_the_readers_time_zone(server):
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        s.get(User, jane.id).timeZone = "America/Chicago"
        late = activity.record(s, "profile.changed", actor=jane.id, owner=jane.id)
        # 03:00 UTC on the 11th is the evening of the 10th in Chicago.
        late.at = dt.datetime(2026, 10, 11, 3, 0, tzinfo=dt.UTC)
    c = sign_in(server, "jane")

    def kept(query) -> bool:
        return late.id in {x["id"] for x in _read(c, {"at": query})}

    assert kept({"$eq": "2026-10-10"})
    assert not kept({"$eq": "2026-10-11"})
    assert kept({"$lte": "2026-10-10"}) and not kept({"$lt": "2026-10-10"})
    assert kept({"$gte": "2026-10-10"}) and not kept({"$gt": "2026-10-10"})
    assert kept({"$in": ["2026-10-01", "2026-10-10"]})


def test_who_is_not_filtered_and_a_list_with_a_filter_checks_alike(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    r = c.get("/ui/api/activity", params={"filter": json.dumps({"who": "x"})})
    assert (r.status_code, r.json()["errors"][0]["code"]) == (400, "filter-invalid")
    query = json.dumps({"affected": {"$in": ["account"]}})
    token = c.get("/ui/api/activity", params={"filter": query}).json()["cursorToken"]
    newer = {"filter": query, "cursorToken": token}
    assert c.get("/ui/api/activity/newer", params=newer).json() == {"outOfDate": False}
    new_account(c, name="Later", mask="4444")
    assert c.get("/ui/api/activity/newer", params=newer).json() == {"outOfDate": True}
