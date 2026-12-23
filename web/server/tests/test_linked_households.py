"""The households that share something with you (requirements S12.10.1, S12.10.3.2): each with
the number of its items naming you, and the colour you chose for its window or, until you
choose, the next one of the palette not yet used."""

import datetime as dt
import json

import pytest
from conftest import make_user, sign_in
from edits import change, create, remove, saved
from sqlalchemy import select

from moolakata import clock, ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.links import Link, LinkColour, LinkedItem
from moolakata.ui.linked import PALETTE


def _households(server, n: int, items: dict[int, list[list[str]]]) -> list[str]:
    """`n` active links, by id: `items[i]` the viewers of each item link `i` brings in."""
    link_ids = sorted(ids.new_id("Link") for _ in range(n))
    with server.db.tx(unscoped="test") as s:
        for i, link_id in enumerate(link_ids):
            s.add(Link(createdById=SYSTEM,
                       id=link_id, state="active", role="joiner", peerName=f"peer-{i}",
                       householdName=f"Home {i}", address=f"https://peer{i}.test",
                       peerKey=f"k{i}".ljust(43, "k")))  # fmt: skip
        s.flush()
        for i, link_id in enumerate(link_ids):
            for k, viewers in enumerate(items[i]):
                s.add(LinkedItem(id=ids.new_id("LItem"), linkId=link_id, remoteId=f"Acct_{k}",
                                 kind="account", ownerName="Candace Doe", sharedAt=clock.now(),
                                 viewers=json.dumps(viewers), createdAt=clock.now()))  # fmt: skip
    return link_ids


def test_each_household_counts_your_items_in_your_colour_the_next_free_one_until_you_choose(
    server,
):
    """S12.10.3.2: a household takes the colour you chose; the others, by link, the next of the
    palette you haven't used, and past the palette's six they start again from its first.
    Each counts only the items that name you."""
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    him = john.get("/ui/api/session").json()["user"]["id"]
    every = {i: [[me]] for i in range(7)}
    links = _households(server, 7, {**every, 0: [[me], [me, him]], 1: [[me], [him]]})
    saved(create(jane, "LkCol", linkId=links[2], colour="amber"))
    with server.db.read(unscoped="test") as s:
        chose = s.scalars(select(LinkColour)).one()
        chose = {"id": chose.id, "version": chose.version}

    got = {
        h["linkId"]: (h["colour"], h["colourId"], h["colourVersion"], h["items"])
        for h in jane.get("/ui/api/linked").json()["items"]
    }
    assert PALETTE == ("teal", "violet", "amber", "rose", "green", "blue")
    assert got == {
        links[0]: ("teal", None, 0, 2),
        links[1]: ("violet", None, 0, 1),
        links[2]: ("amber", chose["id"], chose["version"], 1),
        links[3]: ("rose", None, 0, 1),
        links[4]: ("green", None, 0, 1),
        links[5]: ("blue", None, 0, 1),
        links[6]: ("teal", None, 0, 1),
    }


# A fixed moment, so the times a household and its copy show are exactly the ones set.
T0 = dt.datetime(2026, 6, 15, 12, tzinfo=dt.UTC)


@pytest.fixture
def fixed(server):
    clock.fix(T0)
    yield
    clock.fix(None)


def _link(server, viewers: list[str], state: str = "active", **fields) -> str:
    """One link, bringing in one item naming `viewers`."""
    link_id = ids.new_id("Link")
    with server.db.tx(unscoped="test") as s:
        s.add(Link(id=link_id, state=state, role="joiner", peerName="doe-parents",
                   householdName="Jeremy & Candace", address="https://parents.test",
                   peerKey=link_id[-26:].ljust(43, "k"),
                   **{"createdById": SYSTEM, **fields}))  # fmt: skip
        s.flush()
        s.add(LinkedItem(id=ids.new_id("LItem"), linkId=link_id, remoteId="Acct_x",
                         kind="account", ownerName="Candace Doe", sharedAt=clock.now(),
                         viewers=json.dumps(viewers), createdAt=clock.now()))  # fmt: skip
    return link_id


def _choice(server, c, link_id: str, colour: str) -> dict:
    """`c`'s colour for the household chosen through the save: that record, as id and version."""
    saved(create(c, "LkCol", linkId=link_id, colour=colour))
    with server.db.read(unscoped="test") as s:
        row = s.scalars(
            select(LinkColour).where(LinkColour.linkId == link_id, LinkColour.userId == _id_of(c))
        ).one()
        return {"id": row.id, "version": row.version}


def _id_of(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def _iso(at: dt.datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def test_a_households_copy_shows_its_server_its_look_its_times_its_key_and_who_unlocked_it(
    server, admin_client, fixed
):
    """S12.10.1, S11.9.3: a household as you see it, in the list and on its copy's page: the
    server it is on, its name and avatar, the colour you chose (that record), the items naming
    you, when it last synced; and its copy's access key, last pull, who unlocked it and when,
    and the minutes until it locks."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    avatar = {"kind": "initials", "initials": "JC", "color": "#7a4b9c"}
    synced, pulled = T0 - dt.timedelta(minutes=5), T0 - dt.timedelta(minutes=2)
    link_id = _link(server, [_id_of(jane)], householdAvatar=json.dumps(avatar),
                    lastOkAt=synced, pulledAt=pulled)  # fmt: skip
    chose = _choice(server, jane, link_id, "amber")
    r = admin_client.post(f"/ui/api/settings/links/{link_id}/copy-key")
    assert r.status_code == 200, r.text
    server.copies.clock = lambda: 1000.0
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(r.json()["words"])})
    assert r.status_code == 200, r.text

    household = {
        "linkId": link_id,
        "colour": "amber",
        "colourId": chose["id"],
        "colourVersion": chose["version"],
        "serverName": "doe-parents",
        "name": "Jeremy & Candace",
        "avatar": avatar,
        "items": 1,
        "syncedAt": _iso(synced),
        "locked": False,
    }
    assert jane.get("/ui/api/linked").json()["items"] == [household]
    assert jane.get(f"/ui/api/linked/{link_id}").json() == {
        "household": household,
        "hasKey": True,
        "waiting": 0,
        "pulledAt": _iso(pulled),
        "unlockedBy": "Jane",
        "unlockedAt": _iso(T0),
        "locksInSeconds": 60 * 60,
        # No release named by the peer yet: nothing missing (S12.10.6).
        "release": None,
        "releaseMissing": None,
        "releaseNotice": None,
    }


def test_a_household_shows_no_avatar_sync_or_key_while_it_has_none(server, fixed):
    """Before its first sync, with no avatar sent and no access key made, a household shows
    none of them, and its copy is locked."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    link_id = _link(server, [_id_of(jane)])
    got = jane.get(f"/ui/api/linked/{link_id}").json()
    assert got["household"]["avatar"] is None
    assert got["household"]["syncedAt"] is None
    assert got["household"]["locked"] is True
    assert (got["hasKey"], got["pulledAt"], got["unlockedBy"], got["unlockedAt"]) == (
        False, None, None, None)  # fmt: skip


def test_a_households_copy_is_found_while_it_shares_with_you_and_is_active_or_paused(server, fixed):
    """S12.10.1: a household's copy is yours to see while the link is active or paused and an
    item it brings in names you; otherwise it is not found, in the same words for each."""
    make_user(server, "jane")
    make_user(server, "john")
    jane = sign_in(server, "jane")
    me, him = _id_of(jane), _id_of(sign_in(server, "john"))
    paused = _link(server, [me], state="paused")
    ended = _link(server, [me], state="ended")
    pending = _link(server, [me], state="pending")
    not_me = _link(server, [him])
    gone = _link(server, [me], deletedAt=T0, deletedById=me)

    assert jane.get(f"/ui/api/linked/{paused}").json()["household"]["linkId"] == paused
    words = "Nothing from this household is shared with you."
    for link_id in (ids.new_id("Link"), ended, pending, not_me, gone):
        r = jane.get(f"/ui/api/linked/{link_id}")
        got = (r.status_code, r.json()["code"], r.json()["detail"])
        assert got == (404, "not-found", words), link_id


def test_you_choose_a_colour_for_each_household_apart_from_another_persons(server, fixed):
    """S12.10.3.2: one colour per person per household: choosing one household's leaves you
    free to choose another's, and another person's choice for the same household is theirs."""
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    me, him = _id_of(jane), _id_of(john)
    first, second = _link(server, [me, him]), _link(server, [me])
    saved(create(jane, "LkCol", linkId=first, colour="amber"))
    saved(create(jane, "LkCol", linkId=second, colour="rose"))
    saved(create(john, "LkCol", linkId=first, colour="green"))
    assert {h["linkId"]: h["colour"] for h in jane.get("/ui/api/linked").json()["items"]} == {
        first: "amber",
        second: "rose",
    }
    assert [h["colour"] for h in john.get("/ui/api/linked").json()["items"]] == ["green"]


def test_a_colour_choice_not_there_or_taken_back_is_not_found(server, fixed):
    """A change to a colour choice that isn't there, or that you took back, is refused as not
    found."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    link_id = _link(server, [_id_of(jane)])
    chose = _choice(server, jane, link_id, "amber")

    def refusal(r) -> tuple[int, str, str]:
        (e,) = r.json()["errors"]
        return r.status_code, e["code"], e["message"]

    nothing = {"id": ids.new_id("LkCol"), "version": 1}
    r = change(jane, "LkCol", nothing, linkId=link_id, colour="rose")
    assert refusal(r) == (404, "not-found", "Not found")
    assert remove(jane, "LkCol", chose).status_code == 200
    r = change(jane, "LkCol", {**chose, "version": chose["version"] + 1}, linkId=link_id,
               colour="rose")  # fmt: skip
    assert refusal(r) == (404, "not-found", "Not found")


def test_a_colour_choice_is_changed_only_by_its_own_person_while_it_stands(server, fixed):
    """S12.10.3.2: a colour choice is its person's alone and is gone once taken back. The
    session's scoping hides the others already; read here without it, the save's own check
    still refuses another person's choice and one taken back."""
    from moolakata.errors import Problem
    from moolakata.store.entities.users import User
    from moolakata.ui.deps import Caller
    from moolakata.ui.linked import _colour_editable
    from moolakata.ui.save import Ctx

    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    me, him = _id_of(jane), _id_of(john)
    first, second = _link(server, [me, him]), _link(server, [me])
    hers, taken_back = _choice(server, jane, first, "amber"), _choice(server, jane, second, "rose")
    his = _choice(server, john, first, "green")
    assert remove(jane, "LkCol", taken_back).status_code == 200

    with server.db.read(unscoped="test") as s:
        ctx = Ctx(s, Caller(s.get(User, me), None, False), None, frozenset())
        assert _colour_editable(ctx, hers["id"]).colour == "amber"
        for record in (his, taken_back):
            with pytest.raises(Problem) as e:
                _colour_editable(ctx, record["id"])
            assert (e.value.status, e.value.code, e.value.detail) == (404, "not-found", "Not found")


def test_a_colour_choice_is_made_changed_found_stale_and_taken_back_through_the_save(server, fixed):
    """S12.10.3.2, S13.8: a colour choice is a record of the save (LkCol): each save answers
    the household's copy as its page reads it; a change sends only what changes, the rest kept
    as it stands; a change to an older version is stale, answered with the copy as it is; and
    taking it back marks it deleted by its person, the household back to the next free
    colour."""
    from moolakata.ui import save

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = _id_of(jane)
    link_id = _link(server, [me])
    page = f"/ui/api/linked/{link_id}"
    assert save.KINDS["LkCol"].prefix == "LkCol"

    made = saved(create(jane, "LkCol", linkId=link_id, colour="amber"))
    assert made == jane.get(page).json()
    first = {"id": made["household"]["colourId"], "version": made["household"]["colourVersion"]}

    assert saved(change(jane, "LkCol", first, colour="rose"))["household"]["colour"] == "rose"
    second = {**first, "version": first["version"] + 1}
    kept = saved(change(jane, "LkCol", second, linkId=link_id))
    assert kept == jane.get(page).json()
    assert kept["household"]["colour"] == "rose"

    r = change(jane, "LkCol", first, colour="green")
    assert (r.status_code, r.json()["code"]) == (412, "stale-version")
    (stale,) = r.json()["current"]
    assert stale["current"] == jane.get(page).json()

    third = {"id": first["id"], "version": kept["household"]["colourVersion"]}
    assert remove(jane, "LkCol", third).status_code == 200
    with server.db.read(unscoped="test") as s:
        row = s.get(LinkColour, first["id"])
        assert (row.deletedAt, row.deletedById) == (T0, me)
    household = jane.get(page).json()["household"]
    assert (household["colour"], household["colourId"]) == ("teal", None)


def test_a_locked_copys_items_documents_and_files_are_refused_until_its_key_is_entered(
    server, fixed
):
    """S11.9.3: a household's copy is read only while unlocked; locked, each read is refused
    in the same words, telling you to enter its access key."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    link_id = _link(server, [_id_of(jane)])
    words = "This household's copy is locked: enter its access key."
    for path in ("items", "doc?path=", "files"):
        r = jane.get(f"/ui/api/linked/{link_id}/{path}")
        assert (r.status_code, r.json()["code"], r.json()["detail"]) == (423, "copy-locked", words)


def test_who_viewed_a_copy_is_recorded_again_from_the_hours_end_on(server, monkeypatch):
    """S11.8: who viewed linked data is recorded at most once an hour for each person and link,
    and again from the moment the hour is up (an expiry counts from its instant on)."""
    import time

    from moolakata.store.entities.core import Activity
    from moolakata.ui import linked

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = _id_of(jane)
    link_id = _link(server, [me])
    monkeypatch.setattr(linked, "_viewed", {})
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def recorded() -> int:
        with server.db.read(unscoped="test") as s:
            kinds = select(Activity).where(Activity.kind == "link.viewed")
            return len(s.scalars(kinds).all())

    counts = []
    for at in (1000.0, 1000.0 + linked.VIEWED_EVERY - 1, 1000.0 + linked.VIEWED_EVERY):
        now[0] = at
        linked._note_viewed(server, me, link_id)
        counts.append(recorded())
    assert counts == [1, 1, 2]


def test_a_colour_taken_back_is_no_households_colour_whatever_session_reads_it(server):
    """S12.10.3.2: a choice taken back leaves its household the next free colour, and frees
    its colour for the others. Kept as a second guard behind the access view, which hides it
    from the chooser's own session: read here without that scoping, only the filter stands."""
    from moolakata.store.entities.users import User
    from moolakata.ui import linked

    make_user(server, "jane")
    with server.db.read(unscoped="test") as s:
        me = s.scalars(select(User.id).where(User.username == "jane")).one()
    first, second = _households(server, 2, {0: [[me]], 1: [[me]]})
    with server.db.tx(unscoped="test") as s:
        gone = LinkColour(id=ids.new_id("LkCol"), userId=me, linkId=first, colour="amber")
        gone.mark_deleted(me)
        s.add(gone)
    with server.db.read(unscoped="test: a choice taken back, read as the server") as s:
        assert linked._colours(s, me, [first, second]) == {first: "teal", second: "violet"}


def test_a_users_chosen_colours_are_their_own_live_choices_whatever_session_reads_them(server):
    """S12.10.3.2: a household's colour is the one its viewer chose, never another user's
    choice for it, and a choice taken back is none. Kept as guards behind the access view,
    which shows a user their own live choices alone: read here without that scoping, only the
    filters stand."""
    from moolakata.store.entities.users import User
    from moolakata.ui import linked

    make_user(server, "jane")
    make_user(server, "john")
    with server.db.read(unscoped="test") as s:
        me, him = (
            s.scalars(select(User.id).where(User.username == n)).one() for n in ("jane", "john")
        )
    first, second = _households(server, 2, {0: [[me, him]], 1: [[me, him]]})
    with server.db.tx(unscoped="test") as s:
        s.add(LinkColour(id=ids.new_id("LkCol"), userId=him, linkId=first, colour="amber"))
        gone = LinkColour(id=ids.new_id("LkCol"), userId=me, linkId=second, colour="rose")
        gone.mark_deleted(me)
        s.add(gone)
    with server.db.read(
        unscoped="test: another's choice and one taken back, read as the server"
    ) as s:
        assert linked._chosen(s, me) == {}
        assert linked._colours(s, me, [first, second]) == {first: "teal", second: "violet"}
        assert linked._chosen(s, him)[first].colour == "amber"
