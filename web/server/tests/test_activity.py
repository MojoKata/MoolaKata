"""Activity (requirements S10.8, S12.1.3): filtered by who did it, the +N new pill, and what
its entries name."""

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


def test_the_new_count_after_an_entry_not_found_is_zero(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    new_account(c, name="First")
    before = c.get("/ui/api/activity").json()["items"]
    new_account(c, name="Second", mask="1111")
    after = c.get("/ui/api/activity").json()["items"]
    got = c.get("/ui/api/activity/newer", params={"since": before[0]["id"]}).json()["count"]
    assert got == len(after) - len(before) > 0
    gone = {"since": "Actvt_00000000000000000000000000"}
    assert c.get("/ui/api/activity/newer", params=gone).json() == {"count": 0}


def test_the_new_count_of_a_filtered_list_counts_what_the_filter_keeps(server):
    """S12.1.3: filtered by an account or a person, the +N new pill counts the entries that
    list would show, not every entry since."""
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c = sign_in(server, "jane")
    hers = new_account(c, name="Hers")
    first = c.get("/ui/api/activity", params={"account": hers["id"]}).json()["items"][0]["id"]
    new_account(c, name="Other", mask="2222")
    assert c.get("/ui/api/activity/newer", params={"since": first}).json()["count"] > 0
    only = {"since": first, "account": hers["id"]}
    assert c.get("/ui/api/activity/newer", params=only).json() == {"count": 0}
    by = {"since": first, "person": john.id}
    assert c.get("/ui/api/activity/newer", params=by).json() == {"count": 0}
    by = {"since": first, "person": jane.id}
    assert c.get("/ui/api/activity/newer", params=by).json()["count"] > 0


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
