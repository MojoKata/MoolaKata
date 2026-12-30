"""Each field names the counter that governs it (docs/schema.md §2): the server's own writes of
fields a person's draft doesn't hold never make that draft stale, and a person's save is checked
against the counter governing what it writes (requirements S13.8.6)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in

from moolakata import alerts, clock, settings
from moolakata.ids import SYSTEM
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
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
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


def test_signing_in_elsewhere_never_makes_an_open_profile_stale(server, frozen):
    """S10.1, S10.1.9: a sign-in keeps when it was and the address it came from, fields no
    draft holds and nothing watches; a Profile read before it is saved as it was read."""
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    before = c.get("/ui/api/profile").json()["version"]
    with server.db.read(unscoped="test") as s:
        was = s.get(User, jane.id)
        signed, seen = was.lastSignInAt, was.recentAddresses
    clock.fix(T0 + dt.timedelta(minutes=5))
    sign_in(server, "jane")  # on another of her devices
    with server.db.read(unscoped="test") as s:
        now = s.get(User, jane.id)
        assert (now.lastSignInAt, now.recentAddresses) != (signed, seen)
    op = {"op": "update", "entity": "User", "id": jane.id, "version": before,
          "fields": {"displayName": "Jane Doe"}}  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 200, r.text


def test_what_signing_in_keeps_on_a_user_moves_no_counter(db):
    """schema.md §2: when they last signed in, the addresses they came from, the last code
    step used and a password hash made again at a sign-in are watched by none."""
    from test_store import new_user

    with db.tx(unscoped="test") as s:
        u = new_user(s)
    with db.tx(unscoped="sign-in") as s:
        row = s.get(User, u.id)
        row.lastSignInAt = T0
        row.recentAddresses = '{"192.0.2.7": "2026-10-13T12:00:00+00:00"}'
        row.totpLastStep = 59_000_000
        row.passwordHash = "rehashed"
    with db.read(unscoped="test") as s:
        assert s.get(User, u.id).version == 1


def test_a_write_that_sets_only_a_counter_stamps_nothing(db, frozen):
    """schema.md §2: a counter is no field; a write that sets one alone sets no field, so it
    neither stamps the record nor moves a counter of its own."""
    from test_store import new_user

    with db.tx(unscoped="test") as s:
        u = new_user(s)
        made = u.updatedAt
    clock.fix(T0 + dt.timedelta(minutes=5))
    with db.tx(unscoped="test") as s:
        s.get(User, u.id).version = 7
    with db.read(unscoped="test") as s:
        row = s.get(User, u.id)
        assert (row.version, row.updatedAt) == (7, made)


def test_a_counter_is_governed_by_none():
    """schema.md §2: a counter governs and is never governed, whichever table keeps it."""
    from moolakata.store.tables import metadata
    from moolakata.store.tables._base import COUNTER, counter_of

    counters = [c for t in metadata.tables.values() for c in t.c if c.name.startswith(COUNTER)]
    assert {f"{c.table.name}.{c.name}" for c in counters} >= {
        "User.version",
        "Document.versionBackEnd",
    }
    assert [c for c in counters if counter_of(c) is not None] == []


def _uploaded(server):
    from test_documents import png, upload

    make_user(server, "bart")
    c = sign_in(server, "bart")
    return c, upload(c, png((40, 50, 60))).json()["id"]


def _read(server, rid: str, lines: list[str]) -> None:
    """What the reader writes once its worker has read the document's file (S9.8.4)."""
    from moolakata.documents.reading import save_reading
    from moolakata.store.entities.documents import Document

    with server.db.tx(unscoped="documents.reading: read one") as s:
        save_reading(s, s.get(Document, rid), lines, "ocr", "test")


def _save(c, rid: str, version: int, **fields):
    op = {"op": "update", "entity": "Docmt", "id": rid, "version": version, "fields": fields}
    return c.post("/ui/api/save", json={"ops": [op]})


def test_a_reading_that_lands_while_a_document_is_open_never_makes_its_save_stale(server):
    """S9.8.4, S13.8.6: what the reader writes (its status, text and suggestions) is counted
    by `versionBackEnd`; the person's typed fields are kept, so their save, made against the
    `version` they read, goes in, and the document shows the reading."""
    c, rid = _uploaded(server)
    typed = c.get(f"/ui/api/documents/{rid}").json()
    r = _save(c, rid, typed["version"], date="2026-10-02", amount="12.50", payee="Blue Bottle")
    assert r.status_code == 200, r.text
    held = c.get(f"/ui/api/documents/{rid}").json()
    _read(server, rid, ["BLUE BOTTLE COFFEE #042", "10/02/2026", "TOTAL 12.50"])
    now = c.get(f"/ui/api/documents/{rid}").json()
    assert now["version"] == held["version"]
    assert now["versionBackEnd"] > held["versionBackEnd"]
    assert (now["readStatus"], now["readMethod"]) == ("read", "ocr")
    r = _save(c, rid, held["version"], notes="Coffee with Lisa")
    assert r.status_code == 200, r.text
    after = c.get(f"/ui/api/documents/{rid}").json()
    assert (after["notes"], after["payee"], after["readStatus"]) == (
        "Coffee with Lisa", "Blue Bottle", "read",
    )  # fmt: skip


def test_a_reading_that_fills_a_field_the_person_holds_makes_their_save_stale(server):
    """S9.8.1, S13.8.6: a field a person edits is governed by `version` whoever writes it, so a
    reading that fills one in tells whoever holds the document open: their save is refused with
    the document as it now is."""
    c, rid = _uploaded(server)
    held = c.get(f"/ui/api/documents/{rid}").json()
    _read(server, rid, ["BLUE BOTTLE COFFEE #042", "TOTAL 12.50"])
    r = _save(c, rid, held["version"], notes="Coffee with Lisa")
    assert r.status_code == 412, r.text
    (current,) = r.json()["current"]
    assert current["version"] == held["version"] + 1
    assert current["current"]["amount"] == "12.50"


def test_a_document_read_again_to_what_it_read_before_never_makes_its_save_stale(server):
    """S9.8.6, S13.8.6: read again, a document whose fields still hold what its last reading
    filled in is given them only where they differ, so a draft read since stays good."""
    c, rid = _uploaded(server)
    lines = ["BLUE BOTTLE COFFEE #042", "TOTAL 12.50"]
    _read(server, rid, lines)
    held = c.get(f"/ui/api/documents/{rid}").json()
    assert held["amount"] == "12.50"
    _read(server, rid, lines)
    assert c.get(f"/ui/api/documents/{rid}").json()["version"] == held["version"]
    r = _save(c, rid, held["version"], notes="Coffee with Lisa")
    assert r.status_code == 200, r.text
