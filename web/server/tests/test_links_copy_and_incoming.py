"""Settings › Linked Servers as an admin sees each link (requirements S11.7, S11.9): its peer,
times, sync and people there, its copy's access key, size, items and whether it is unlocked,
the shares it brings in and sends, oldest first, and what an invitation or a join is refused."""

import datetime as dt
import json

import kept_words as kept
import pytest
from conftest import make_user, sign_in
from copyview import copy_engine
from sqlalchemy import event, select

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import copies
from moolakata.store.entities.links import Link, LinkedItem
from moolakata.store.entities.users import User

# A fixed moment, so the times a link shows are exactly the ones set.
T0 = dt.datetime(2026, 6, 15, 12, tzinfo=dt.UTC)

# A copy's release, for a peer that hasn't named one yet (S11.7.3, S11.10).
NO_RELEASE = {
    "release": None,
    "releaseState": "ready",
    "releaseMissing": None,
    "releaseNotice": None,
    "devBuild": None,
    "inboxFull": None,
    "workerBytes": 0,
    "workerLarge": False,
}


@pytest.fixture
def fixed(server):
    clock.fix(T0)
    yield
    clock.fix(None)


def _iso(at: dt.datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _id_of(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def _link(server, items: list[tuple[dt.datetime, list[str]]], state: str = "active") -> str:
    """A link bringing in one account per entry of `items`: shared then, naming those users,
    made in the order given."""
    link_id = ids.new_id("Link")
    with server.db.tx(unscoped="test") as s:
        s.add(Link(createdById=SYSTEM,
                   id=link_id, state=state, role="joiner", peerName=f"peer-{link_id[-6:]}",
                   householdName="Jeremy & Candace", address="https://parents.test",
                   peerKey=link_id[-26:].ljust(43, "k")))  # fmt: skip
        s.flush()
        for k, (shared, viewers) in enumerate(items):
            s.add(LinkedItem(id=ids.new_id("LItem"), linkId=link_id, remoteId=f"Acct_{k}",
                             kind="account", ownerName=f"Owner {k}", sharedAt=shared,
                             viewers=json.dumps(viewers), includeReceipts=k == 0,
                             createdAt=clock.now()))  # fmt: skip
    return link_id


def _links(admin) -> dict[str, dict]:
    r = admin.get("/ui/api/settings/links")
    assert r.status_code == 200, r.text
    return {x["id"]: x for x in r.json()["links"]}


def test_a_links_copy_shows_its_key_its_items_and_who_unlocked_it_until_it_locks(
    server, admin_client, fixed
):
    """S11.7, S11.9.4: each link's copy as its admin sees it: when its access key was made and
    by whom, its size and documents, the items it brought in (its own, not another link's),
    whether it is unlocked, by whom and when, and how long until it locks, unused. An admin
    looking is no use of the copy: it locks as it would have."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = _id_of(jane)
    keyed = _link(server, [(T0, [me]), (T0, [me])])
    bare = _link(server, [(T0, [me])])
    r = admin_client.post(f"/ui/api/settings/links/{keyed}/copy-key")
    assert r.status_code == 200, r.text
    now = [1000.0]
    server.copies.clock = lambda: now[0]
    r = jane.post(f"/ui/api/linked/{keyed}/unlock", json={"words": " ".join(r.json()["words"])})
    assert r.status_code == 200, r.text
    now[0] = 1600.0
    copy_engine(server, keyed)  # opened, as its worker opens it
    size, documents, worker = copies.size(server, keyed)
    assert size > 0

    for _ in range(2):
        got = _links(admin_client)
        assert got[keyed]["linkedCopy"] == {
            "keyMadeAt": _iso(T0),
            "keyMadeBy": "Ada Admin",
            "sizeBytes": size,
            "documents": documents,
            "items": 2,
            "waiting": 0,
            "unlocked": True,
            "unlockedBy": "Jane",
            "unlockedAt": _iso(T0),
            "locksInSeconds": 60 * 60 - 600,
            **NO_RELEASE,
            "workerBytes": worker,
        }
        assert got[bare]["linkedCopy"] == {
            "keyMadeAt": None,
            "keyMadeBy": None,
            "sizeBytes": 0,
            "documents": 0,
            "items": 1,
            "waiting": 0,
            "unlocked": False,
            "unlockedBy": None,
            "unlockedAt": None,
            "locksInSeconds": None,
            **NO_RELEASE,
        }


def test_a_links_copy_is_shown_while_it_is_active_or_paused(server, admin_client, fixed):
    """S11.7: an active or a paused link has its copy; a pending or an ended one has none."""
    made = {state: _link(server, [], state) for state in ("active", "paused", "pending", "ended")}
    got = _links(admin_client)
    shown = {state: got[link_id]["linkedCopy"] for state, link_id in made.items()}
    assert {state: copy is not None for state, copy in shown.items()} == {
        "active": True,
        "paused": True,
        "pending": False,
        "ended": False,
    }


def test_what_a_link_brings_in_is_listed_oldest_share_first_naming_its_people(
    server, admin_client, fixed
):
    """S11.7: the shares a link brings in, as an admin here sees them: each one's kind, owner,
    date, the people here it names (by name, in order) and whether it includes receipts, the
    oldest share first, whatever order the store gives them in."""
    make_user(server, "jane")
    make_user(server, "john")
    me, him = _id_of(sign_in(server, "jane")), _id_of(sign_in(server, "john"))
    day = dt.timedelta(days=1)
    link_id = _link(server, [(T0, [me, him]), (T0 - 2 * day, [me]), (T0 - day, [])])

    def incoming():
        return _links(admin_client)[link_id]["incoming"]

    want = [
        {"kind": "account", "ownerName": "Owner 1", "sharedAt": _iso(T0 - 2 * day),
         "names": ["Jane"], "includeReceipts": False, "includeDocuments": False},
        {"kind": "account", "ownerName": "Owner 2", "sharedAt": _iso(T0 - day),
         "names": [], "includeReceipts": False, "includeDocuments": False},
        {"kind": "account", "ownerName": "Owner 0", "sharedAt": _iso(T0),
         "names": ["Jane", "John"], "includeReceipts": True, "includeDocuments": False},
    ]  # fmt: skip
    for reverse in ("ON", "OFF"):
        # SQLite's rows turned round where a query asks no order, then as it gives them.
        def order(conn, reverse=reverse):
            conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")

        event.listen(server.db.engine, "begin", order)
        try:
            assert incoming() == want, reverse
        finally:
            event.remove(server.db.engine, "begin", order)


def _directory(s, link_id: str, *names: str) -> dict[str, User]:
    """The peer's users as its directory names them, kept here as remote users by name."""
    from moolakata.links import manage

    users = [{"id": n.lower(), "username": n.lower(), "displayName": n} for n in names]
    manage.apply_directory(s, s.get(Link, link_id), {"users": users})
    return {u.displayName: u for u in s.scalars(select(User).where(User.linkId == link_id))}


def _share(s, kind: str, target: str, user: User, at: dt.datetime, receipts=False) -> None:
    from moolakata.store.entities.sharing import SHARE_ENTITIES
    from moolakata.store.tables.shares import CLASSES, SHARES

    s.add(SHARE_ENTITIES[kind](id=ids.new_id(SHARES[kind].info["prefix"]), targetId=target,
                               accessClassId=CLASSES["read"], userId=user.id, createdAt=at,
                               includeReceipts=receipts, createdById=SYSTEM))  # fmt: skip


def test_what_a_link_sends_is_one_entry_per_item_naming_its_live_people_there(
    server, admin_client, fixed
):
    """S11.7, S11.3: what flows out over a link, as its admin sees it: one entry per item shared
    with the link's people who aren't removed there, its kind, its owner here (System for a person
    System made, as it crosses), when it was first shared with them, those people by name, and
    whether any of their shares includes receipts; the oldest share first. A share with
    someone here, with another link's people or with someone the peer removed isn't sent, nor
    one of an item since deleted, wherever it falls among the others."""
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.education import Person

    make_user(server, "jane")
    make_user(server, "bob")
    ours, theirs = _link(server, []), _link(server, [])
    hour = dt.timedelta(hours=1)
    with server.db.tx(unscoped="test") as s:
        jane, bob = (
            s.scalars(select(User).where(User.username == n)).one() for n in ("jane", "bob")
        )
        _directory(s, ours, "Bart", "Lisa", "Maggie")
        remote = _directory(s, ours, "Bart", "Lisa")  # Maggie removed there
        bart, lisa = remote["Bart"], remote["Lisa"]
        patty = _directory(s, theirs, "Patty")["Patty"]

        def account(name: str, deleted: bool = False) -> str:
            a = Account(id=ids.new_id("Acct"), ownerId=jane.id, name=name, type="checking")
            if deleted:
                a.mark_deleted(SYSTEM)
            s.add(a)
            return a.id

        checking, savings = account("Checking"), account("Savings")
        # A person no user owns, as a user's own person is (S10.10.1).
        abe = Person(ownerId=SYSTEM, id=ids.new_id("Persn"), name="Abe", sex="male")
        s.add(abe)
        s.flush()
        _share(s, "account", account("Closed", deleted=True), bart, T0 - 4 * hour)
        _share(s, "account", checking, bart, T0 - 3 * hour)
        _share(s, "account", checking, bob, T0 - 3 * hour)  # someone here
        _share(s, "account", checking, lisa, T0 - 2 * hour, receipts=True)
        _share(s, "account", savings, patty, T0 - 3 * hour)  # the other link's
        _share(s, "account", account("Maggie's"), remote["Maggie"], T0 - 3 * hour)
        _share(s, "account", savings, bart, T0 - hour)
        _share(s, "person", abe.id, lisa, T0)

    assert _links(admin_client)[ours]["outgoing"] == [
        {"kind": "account", "ownerName": "Jane", "sharedAt": _iso(T0 - 3 * hour),
         "names": ["Bart", "Lisa"], "includeReceipts": True, "includeDocuments": False},
        {"kind": "account", "ownerName": "Jane", "sharedAt": _iso(T0 - hour),
         "names": ["Bart"], "includeReceipts": False, "includeDocuments": False},
        {"kind": "person", "ownerName": "System", "sharedAt": _iso(T0),
         "names": ["Lisa"], "includeReceipts": False, "includeDocuments": False},
    ]  # fmt: skip


def test_a_share_with_a_remote_user_set_inactive_is_not_listed_as_sent(server, admin_client, fixed):
    """S11.7, S11.3: what a link sends is listed as it is sent: a share with one of the link's
    people who is inactive there never crosses, so it isn't listed."""
    from moolakata.store.entities.accounts import Account

    make_user(server, "jane")
    ours = _link(server, [])
    with server.db.tx(unscoped="test") as s:
        jane = s.scalars(select(User).where(User.username == "jane")).one()
        remote = _directory(s, ours, "Bart", "Homer")
        remote["Homer"].active = False
        checking = Account(id=ids.new_id("Acct"), ownerId=jane.id, name="Checking", type="checking")
        savings = Account(id=ids.new_id("Acct"), ownerId=jane.id, name="Savings", type="checking")
        s.add_all([checking, savings])
        s.flush()
        _share(s, "account", checking.id, remote["Bart"], T0)
        _share(s, "account", savings.id, remote["Homer"], T0)

    assert _links(admin_client)[ours]["outgoing"] == [
        {"kind": "account", "ownerName": "Jane", "sharedAt": _iso(T0),
         "names": ["Bart"], "includeReceipts": False, "includeDocuments": False},
    ]  # fmt: skip


def test_a_gift_plan_for_the_peers_own_person_is_not_listed_as_sent(server, admin_client, fixed):
    """S11.7, S7.8.5: gifts for one of the other server's own people never cross, so their gift
    plan isn't listed as sent though it names a reader there; a gift plan for someone else
    naming them as its reader is, owned by its givers."""
    from moolakata import people
    from moolakata.store.entities.education import (
        GiftPlan,
        GiftPlanGiver,
        GiftPlanReader,
        GiftPlanReceiver,
    )

    make_user(server, "jane")
    ours = _link(server, [])
    with server.db.tx(unscoped="test") as s:
        jane = s.scalars(select(User).where(User.username == "jane")).one()
        remote = _directory(s, ours, "Bart", "Lisa")
        grandma = people.make(s, "Grandma", "female", jane.id)
        for receiver, reader in ((grandma.id, remote["Bart"]), (remote["Bart"].personId,
                                                                remote["Lisa"])):  # fmt: skip
            gp = GiftPlan(id=ids.new_id("GfPln"), occasion="birthday")
            s.add(gp)
            s.flush()
            s.add_all([
                GiftPlanReceiver(planId=gp.id, personId=receiver, createdAt=T0),
                GiftPlanGiver(planId=gp.id, userId=jane.id, createdAt=T0),
                GiftPlanReader(planId=gp.id, userId=reader.id, createdAt=T0),
            ])  # fmt: skip

    assert _links(admin_client)[ours]["outgoing"] == [
        {"kind": "gift-plan", "ownerName": "Jane", "sharedAt": _iso(T0),
         "names": ["Bart"], "includeReceipts": False, "includeDocuments": False},
    ]  # fmt: skip


def _rows(s, *links: Link) -> None:
    for link in links:
        s.add(link)
    s.flush()


def test_a_link_shows_its_peer_its_times_its_sync_and_its_people_there_by_name(
    server, admin_client, fixed
):
    """S11.7, S11.6, S11.1.3: each link as its admins see it: the peer's server and household,
    its address, its key's fingerprint and its version; when the link was made, last answered,
    failing since, broken and ended; what it refused and what was refused it; how far a large
    change has come; and the peer's people who aren't removed there, by name, each with their
    id here, username and email, whatever order the store gives them in. An invitation's code
    shows when it expires only while it waits to be joined: once joined it is spent."""
    from moolakata.links import keys, manage

    day, hour = dt.timedelta(days=1), dt.timedelta(hours=1)
    key = bytes(range(32))
    live = Link(createdById=SYSTEM,
                id=ids.new_id("Link"), state="active", role="inviter", peerName="doe-parents",
                householdName="Jeremy & Candace", householdAvatar=json.dumps({"emoji": "🏡"}),
                address="https://parents.test", peerKey=keys.b64(key), peerVersion="0.4.1",
                peerBuild="b" * 64,
                peerProtocol=1, codeExpiresAt=T0 - 29 * day,  # its code's, joined since
                lastOkAt=T0 - 2 * hour, **kept.columns("lastError", "parents.test did not answer"),
                failingSince=T0 - hour, **kept.columns("refusal", "a change from the future"),
                peerRefusal="a directory too long", createdAt=T0 - 30 * day,
                syncFrom=dt.date(2020, 1, 2), syncThrough=dt.date(2026, 5, 1),
                syncRecords=1200, syncRecordsTotal=5000, syncFileBytes=10,
                syncFileBytesTotal=40, brokenAt=T0 - hour / 2)  # fmt: skip
    ended = Link(createdById=SYSTEM,
                 id=ids.new_id("Link"), state="ended", role="joiner", createdAt=T0 - 9 * day,
                 address="https://peer.test",
                 endedAt=T0 - day)  # fmt: skip
    invited = Link(createdById=SYSTEM, id=ids.new_id("Link"), state="invited", role="inviter",
                   codeExpiresAt=T0 + day, createdAt=T0)  # fmt: skip
    joined = Link(createdById=SYSTEM, id=ids.new_id("Link"), state="requested", role="inviter",
    address="https://peer.test",
                  codeExpiresAt=T0 + day, createdAt=T0)  # fmt: skip
    with server.db.tx(unscoped="test") as s:
        _rows(s, live, ended, invited, joined)

        def directory(*rows: tuple[str, str, str | None]) -> None:
            users = [{"id": n.lower(), "username": u, "displayName": n, "email": e}
                     for n, u, e in rows]  # fmt: skip
            manage.apply_directory(s, s.get(Link, live.id), {"users": users})

        lisa = ("Lisa", "lisa.s", "lisa@parents.test")
        bart = ("Bart", "bart", None)
        directory(lisa, ("Maggie", "maggie", "maggie@parents.test"), bart)
        directory(lisa, bart)  # Maggie removed there
        user_id = {
            u.displayName: u.id for u in s.scalars(select(User).where(User.linkId == live.id))
        }

    nothing = dict.fromkeys(
        ("peerName", "householdName", "householdAvatar", "address", "fingerprint", "peerVersion",
         "peerProtocol", "codeExpiresAt", "lastOkAt", "lastError", "failingSince", "refusal",
         "peerRefusal", "endedAt", "pausedUntil", "syncFrom", "syncThrough", "syncRecords",
         "syncRecordsTotal", "syncFileBytes", "syncFileBytesTotal", "certificate",
         "certificateOffered", "brokenAt", "linkedCopy", "release"))  # fmt: skip
    want = {
        live.id: {
            "id": live.id, "state": "active", "role": "inviter", "peerName": "doe-parents",
            "householdName": "Jeremy & Candace", "householdAvatar": {"emoji": "🏡"},
            "address": "https://parents.test",
            "fingerprint": keys.short(keys.fingerprint(key)), "peerVersion": "0.4.1",
            # On its way, downloads being on (S11.7.3, S11.10.2.1): nothing follows it.
            "release": {"version": "0.4.1", "build": "b" * 8, "mark": None, "uploadedBy": None,
                        "uploadedAt": None, "pickedBy": None, "pickedAt": None, "choices": [],
                        "noArch": None},
            "peerProtocol": 1, "codeExpiresAt": None, "lastOkAt": _iso(T0 - 2 * hour),
            "lastError": kept.answered("parents.test did not answer"),
            "failingSince": _iso(T0 - hour),
            "refusal": kept.answered("a change from the future"),
            "peerRefusal": "a directory too long",
            "createdAt": _iso(T0 - 30 * day), "endedAt": None, "pausedUntil": None,
            "syncFrom": "2020-01-02", "syncThrough": "2026-05-01", "syncRecords": 1200,
            "syncRecordsTotal": 5000, "syncFileBytes": 10, "syncFileBytesTotal": 40,
            "users": [
                {"id": user_id["Bart"], "username": "bart", "displayName": "Bart",
                 "email": None},
                {"id": user_id["Lisa"], "username": "lisa.s", "displayName": "Lisa",
                 "email": "lisa@parents.test"},
            ],
            "certificate": None, "certificateOffered": None, "brokenAt": _iso(T0 - hour / 2),
            "linkedCopy": {
                "keyMadeAt": None, "keyMadeBy": None, "sizeBytes": 0, "documents": 0,
                "items": 0, "waiting": 0, "unlocked": False, "unlockedBy": None,
                "unlockedAt": None, "locksInSeconds": None,
                # On a release not here, on its way (S11.10.3).
                **NO_RELEASE, "release": "0.4.1", "releaseState": "downloading",
                "releaseMissing": msg.text(
                    "notice.release-downloading",
                    {"peer": [msg.entry("entry.name", name="doe-parents")], "version": "0.4.1"},
                ),
            },
            "incoming": [], "outgoing": [],
        },
        ended.id: {**nothing, "id": ended.id, "state": "ended", "role": "joiner", "address": "https://peer.test",
                   "createdAt": _iso(T0 - 9 * day), "endedAt": _iso(T0 - day), "users": [],
                   "incoming": [], "outgoing": []},
        invited.id: {**nothing, "id": invited.id, "state": "invited", "role": "inviter",
                     "codeExpiresAt": _iso(T0 + day), "createdAt": _iso(T0), "users": [],
                     "incoming": [], "outgoing": []},
        joined.id: {**nothing, "id": joined.id, "state": "requested", "role": "inviter", "address": "https://peer.test",
                    "createdAt": _iso(T0), "users": [], "incoming": [], "outgoing": []},
    }  # fmt: skip
    for reverse in ("ON", "OFF"):
        # SQLite's rows turned round where a query asks no order, then as it gives them.
        def order(conn, reverse=reverse):
            conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")

        event.listen(server.db.engine, "begin", order)
        try:
            assert _links(admin_client) == want, reverse
        finally:
            event.remove(server.db.engine, "begin", order)


def _refused(r, status: int, field: str | None, code: str, words: str) -> None:
    assert r.status_code == status, r.text
    body = r.json()
    assert (body["code"], body["detail"]) == (code, words)
    got = [{k: e[k] for k in ("field", "code", "message")} for e in body["errors"]]
    assert got == [{"field": field, "code": code, "message": words}]


def test_a_link_code_that_isnt_one_is_refused_at_the_code(admin_client):
    """S11.1, R3.7: a code to join with that isn't a link code, or is damaged, is refused at the
    code, in words saying which."""
    join = "/ui/api/settings/links/join"
    _refused(admin_client.post(join, json={"code": "hello"}), 422, "code", "code-invalid",
             msg.text("link-code-not-one"))  # fmt: skip
    _refused(admin_client.post(join, json={"code": "mkl1.!!"}), 422, "code", "code-invalid",
             msg.text("link-code-damaged"))  # fmt: skip


def test_an_invitation_with_no_address_to_reach_this_server_is_refused_as_a_whole(
    admin_client,
):
    """S11.1: an invitation needs this server's link address, for the other server to reach it:
    without one it is refused as a whole, at no field, in words saying what to set."""
    _refused(
        admin_client.post("/ui/api/settings/links/invitations"),
        422,
        None,
        "link-address-unset",
        msg.text("link-address-unset"),
    )


def test_joining_a_server_that_doesnt_answer_is_refused_as_a_bad_gateway(
    server, admin_client, monkeypatch
):
    """S11.1, S11.7: a server named by a code that doesn't answer is unreachable: the join is
    refused as a bad gateway (502), not as a wrong code, naming the address."""
    from linkpair import Wire

    from moolakata import net
    from moolakata.links import manage

    server.guard = net.Guard(resolver=lambda host: ["192.0.2.10"])  # a LAN address
    Wire().install(monkeypatch)  # a network on which no server answers
    code = manage.encode_code("https://far.test", "0" * 64, "secret")
    _refused(admin_client.post("/ui/api/settings/links/join", json={"code": code}), 502, None,
             "unreachable", msg.text("link-unreached", {"address": "https://far.test",
                                                        "kind": "ConnectError"}))  # fmt: skip


def test_a_change_to_a_link_answers_the_link_with_its_copy_and_what_it_sends(
    server, admin_client, fixed
):
    """S11.7, S11.9.4.3: a change an admin makes to a link (Lock now among them) answers the link
    as Settings › Linked Servers shows it, its copy and what it sends included."""
    link_id = _link(server, [])
    r = admin_client.post(f"/ui/api/settings/links/{link_id}/lock")
    assert r.status_code == 200, r.text
    assert r.json() == _links(admin_client)[link_id]
    assert r.json()["linkedCopy"] == {
        "keyMadeAt": None, "keyMadeBy": None, "sizeBytes": 0, "documents": 0, "items": 0,
        "waiting": 0, "unlocked": False, "unlockedBy": None, "unlockedAt": None,
        "locksInSeconds": None, **NO_RELEASE,
    }  # fmt: skip


def test_a_link_gone_by_the_time_a_change_answers_is_not_found(server, fixed):
    """S11.6: a change answers the link as it then stands; one no longer there (never made, or
    put aside, as linking again does with an ended one) is not found, in its words. Kept as a
    second guard behind each change's own refusal: the change here does nothing."""
    from types import SimpleNamespace

    from moolakata.errors import Problem
    from moolakata.ui import links

    gone = _link(server, [])
    with server.db.tx(unscoped="test") as s:
        s.get(Link, gone).mark_deleted(SYSTEM)
        admin = s.scalars(select(User).where(User.username == "admin")).one()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(server=server)))
    caller = SimpleNamespace(id=admin.id)
    for link_id in (ids.new_id("Link"), gone):
        with pytest.raises(Problem) as e:
            links._act(request, caller, link_id, lambda srv: None)
        assert (e.value.status, e.value.code, e.value.detail) == (
            404,
            "link-not-found",
            msg.text("link-not-found"),
        ), link_id


def test_an_access_key_is_refused_for_a_link_not_there_with_one_or_not_active(
    server, admin_client, fixed
):
    """S11.9.2.1: Create Access Key is refused for a link not there (404), for one that has
    its key already (409, a conflict: Reset copy makes a new one) and for one not active or
    paused (422), each in its words."""
    keyed, pending = _link(server, []), _link(server, [], "pending")
    assert admin_client.post(f"/ui/api/settings/links/{keyed}/copy-key").status_code == 200

    def refused(link_id: str) -> tuple[int, str, str]:
        r = admin_client.post(f"/ui/api/settings/links/{link_id}/copy-key")
        return r.status_code, r.json()["code"], r.json()["detail"]

    assert refused(ids.new_id("Link")) == (404, "link-not-found", msg.text("link-not-found"))
    assert refused(keyed) == (
        409,
        "copy-key-exists",
        msg.text("copy-key-exists", {}),
    )
    assert refused(pending) == (
        422,
        "copy-link-inactive",
        msg.text("copy-link-inactive", {}),
    )


def test_a_links_people_there_are_its_live_users_alone(server):
    """S11.7: a link lists the people there it has brought in, its own live users: one
    deleted is listed no more, and another link's is never its. Read in a session that
    doesn't scope, so the query alone decides."""
    from moolakata import people
    from moolakata.ui.links import _out

    first, second = _link(server, []), _link(server, [])
    with server.db.tx(unscoped="test") as s:
        for name, link_id in (("Ann", first), ("Gone", first), ("Bea", second)):
            person = people.make(s, name, "female", owner_id=SYSTEM).id
            s.add(User(id=ids.new_id("User"), personId=person, username=name.lower(),
                       displayName=name, linkId=link_id, remoteId=name.lower(),
                       alertEmails="none"))  # fmt: skip
        s.flush()
        s.scalars(select(User).where(User.username == "gone")).one().mark_deleted(SYSTEM)
    with server.db.read(unscoped="test: the link's people") as s:
        out = _out(s, s.get(Link, first), server)
    assert [u.displayName for u in out.users] == ["Ann"]
