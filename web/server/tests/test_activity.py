"""Activity (requirements S10.8, S12.1.3): filtered by who did it, a result read in blocks and
its out-of-date check (S13.8.5), and what its entries name."""

from conftest import make_user, sign_in
from test_accounts import new_account

from moolakata import activity, clock
from moolakata.ids import SYSTEM


def test_activity_filtered_by_person_lists_only_what_they_did(server):
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c = sign_in(server, "jane")
    new_account(c, name="Hers")
    got = c.get("/ui/api/activity", params={"person": jane.id}).json()["items"]
    assert got and {x["actorId"] for x in got} == {jane.id}
    assert c.get("/ui/api/activity", params={"person": john.id}).json()["items"] == []


def test_a_results_later_blocks_hold_what_its_first_read_found(server):
    """S13.8.5: entries that arrive while a result is read don't shift its later blocks; its
    out-of-date check says they came."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    new_account(c, name="First")
    first = c.get("/ui/api/activity", params={"limit": 1}).json()
    token = first["cursorToken"]
    assert token and first["total"] > 1
    assert c.get("/ui/api/activity/newer", params={"cursorToken": token}).json() == {
        "outOfDate": False
    }
    before = c.get("/ui/api/activity", params={"offset": 1, "cursorToken": token}).json()
    new_account(c, name="Second", mask="1111")
    later = c.get("/ui/api/activity", params={"offset": 1, "cursorToken": token}).json()
    assert later["total"] == first["total"] and later["items"] == before["items"]
    assert later["cursorToken"] == token
    assert c.get("/ui/api/activity/newer", params={"cursorToken": token}).json() == {
        "outOfDate": True
    }
    # Read again, the result has them.
    again = c.get("/ui/api/activity", params={"limit": 1}).json()
    assert again["total"] > first["total"] and again["cursorToken"] != token


def test_the_out_of_date_check_of_a_filtered_list_looks_at_what_the_filter_keeps(server):
    """S12.20.1.1: filtered by an account or a person, the reload tool shows for entries that
    list would show, not for every entry since."""
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c = sign_in(server, "jane")
    hers = new_account(c, name="Hers")
    token = c.get("/ui/api/activity", params={"account": hers["id"]}).json()["cursorToken"]
    new_account(c, name="Other", mask="2222")

    def stale(**filters):
        params = {"cursorToken": token, **filters}
        return c.get("/ui/api/activity/newer", params=params).json()["outOfDate"]

    assert stale() is True
    assert stale(account=hers["id"]) is False
    assert stale(person=john.id) is False
    assert stale(person=jane.id) is True


def test_a_cursor_the_server_didnt_give_is_refused_and_an_empty_ones_reads_nothing(server):
    make_user(server, "jane")
    john = make_user(server, "john")
    c = sign_in(server, "jane")
    new_account(c, name="First")
    for bad in ["Actvt_00000000000000000000000000", "c1.Txn_00000000000000000000000000", "c1.x"]:
        r = c.get("/ui/api/activity", params={"cursorToken": bad})
        assert r.status_code == 400 and r.json()["code"] == "cursor-invalid", bad
        r = c.get("/ui/api/activity/newer", params={"cursorToken": bad})
        assert r.status_code == 400, bad
    # A result empty at its first read stays empty; anything its filter keeps since is new.
    empty = c.get("/ui/api/activity", params={"person": john.id}).json()
    assert empty["total"] == 0 and empty["cursorToken"] == "c1.-"
    params = {"cursorToken": "c1.-", "person": john.id}
    assert c.get("/ui/api/activity", params=params).json()["items"] == []
    assert c.get("/ui/api/activity/newer", params=params).json()["outOfDate"] is False
    params = {"cursorToken": "c1.-"}
    assert c.get("/ui/api/activity/newer", params=params).json()["outOfDate"] is True


def test_an_entry_names_a_person_until_they_are_deleted(server):
    """A person an entry is about is named while they stand, and not once deleted."""
    from moolakata import people
    from moolakata.store.entities.core import Activity
    from moolakata.ui.activity import _names

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        kept = people.make(s, "Kept", "female", owner_id=SYSTEM)
        gone = people.make(s, "Gone", "male", owner_id=SYSTEM)
        for p in (kept, gone):
            activity.record(s, "person.share-asked", actor=jane.id, subject_kind="person",
                            subject_id=p.id, owner=jane.id)  # fmt: skip
        gone.mark_deleted(SYSTEM, clock.now())
    with server.db.read(unscoped="test") as s:
        names = _names(s, list(s.query(Activity).filter(Activity.subjectKind == "person")))
    assert names[("person", kept.id)] == "Kept"
    assert ("person", gone.id) not in names


def test_an_entry_is_its_peoples_and_reaches_admins_only_when_recorded_for_them(server):
    """S10.8: an entry is read by who made it and whose it is; one about no record reaches
    admins only when it is recorded for them (a sign-in's or a backup's, S11.8)."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.users import User

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        admin = s.scalars(select(User.id).where(User.username == "admin")).one()
        hers = activity.record(s, "profile.changed", actor=jane.id, owner=jane.id)
        theirs = activity.record(s, "db.backup", actor=SYSTEM, for_admins=True)
    assert (hers.forAdmins, theirs.forAdmins) == (False, True)
    with server.db.read(user=admin) as s:
        assert set(s.scalars(select(Activity.id))) >= {theirs.id}
        assert hers.id not in set(s.scalars(select(Activity.id)))
    with server.db.read(user=jane.id) as s:
        assert hers.id in set(s.scalars(select(Activity.id)))


def test_an_entry_names_what_it_affected_or_nothing(server):
    """The Activity screen's Affected column: an entry names what it affected as it is named
    now: an account, the user who signed in; an entry about no record names nothing."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = new_account(c, name="Hers")
    items = c.get("/ui/api/activity").json()["items"]
    made = next(x for x in items if x["kind"] == "account.created")
    assert (made["subjectKind"], made["subjectId"], made["subjectName"]) == (
        "account",
        a["id"],
        "Hers",
    )
    signin = next(x for x in items if x["kind"] == "signin")
    assert signin["subjectName"] == "Jane"
    assert all(x["subjectName"] is None for x in items if x["subjectKind"] is None)


def test_an_entry_keeps_its_words_and_reads_them_once_its_kind_is_retired(server, monkeypatch):
    """S17.3.11, docs/schema.md §11: an entry keeps the words its kind makes as it is recorded,
    in the server's language; once the table no longer has its kind, the list reads those."""
    from moolakata import ids
    from moolakata.store.entities.core import Activity
    from moolakata.ui import activity as screen

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    with server.db.tx(unscoped="test") as s:
        added = activity.record(s, "prices.source-added", actor=jane.id, owner=jane.id,
                                detail={"source": "Tiingo"})  # fmt: skip
        mended = activity.record(s, "ledger.mended", actor=jane.id, owner=jane.id)
        # As an older release recorded them: its words then, and a value its template lacks.
        older = Activity(id=ids.new_id("Actv"), kind="prices.source-added", actorId=jane.id,
                         ownerId=jane.id, detail='{"source": "Tiingo"}',
                         text="Jane added Tiingo")  # fmt: skip
        lacking = Activity(id=ids.new_id("Actv"), kind="prices.source-added", actorId=jane.id,
                           ownerId=jane.id, text="Jane added a price source")  # fmt: skip
        s.add_all([older, lacking])
    assert (added.text, mended.text) == (
        "Jane added the price source Tiingo",
        "Jane: ledger.mended",
    )

    def listed() -> dict:
        items = c.get("/ui/api/activity", params={"person": jane.id}).json()["items"]
        return {x["id"]: x["text"] for x in items}

    assert {k: v for k, v in listed().items() if k in (older.id, lacking.id, mended.id)} == {
        older.id: "Jane added the price source Tiingo",
        lacking.id: "Jane added a price source",
        mended.id: "Jane: ledger.mended",
    }, "the table's words while it makes them; else the words kept"
    monkeypatch.delitem(screen.TEXT, "prices.source-added")
    assert listed()[older.id] == "Jane added Tiingo", "its kind retired: the words kept"
