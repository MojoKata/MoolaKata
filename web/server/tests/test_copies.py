"""Linked copies (requirements S11.9.1–S11.9.4, S11.9.8): a copy apart under its own 12-word
access key, unlocked by the people its items name, locked when unused, and reset."""

import json
import sqlite3

import pytest
from conftest import make_user, sign_in
from copyview import copy_engine
from sqlalchemy import select
from test_accounts import wait_job

from moolakata import clock, ids
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import copy as lcopy
from moolakata.store.entities.links import Link, LinkedItem


@pytest.fixture
def setup(server, admin_client):
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.tx(unscoped="test") as s:
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            role="joiner",
            peerName="doe-parents",
            householdName="Jeremy & Candace",
            address="https://parents.test",
            peerKey="k" * 43,
        )
        s.add(link)
        s.flush()
        s.add(
            LinkedItem(
                id=ids.new_id("LItem"),
                linkId=link.id,
                remoteId="Acct_x",
                kind="account",
                ownerName="Candace Doe",
                sharedAt=clock.now(),
                viewers=json.dumps([jane_id]),
                createdAt=clock.now(),
            )
        )
        link_id = link.id
    return link_id, admin_client, jane, john


def test_an_admin_makes_the_words_and_a_named_person_unlocks_with_them(server, setup):
    link_id, admin, jane, john = setup
    assert jane.get("/ui/api/linked").json()["items"][0]["items"] == 1
    assert john.get("/ui/api/linked").json()["items"] == [], "john is named by nothing"
    st = jane.get(f"/ui/api/linked/{link_id}").json()
    assert st["hasKey"] is False and st["household"]["locked"]
    r = admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    assert r.status_code == 200, r.text
    words = r.json()["words"]
    assert len(words) == 12
    again = admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    assert again.status_code == 409
    path = lcopy.worker_folder(server.config.data_dir, link_id) / lcopy.DB_FILE
    # Its folders made, its database its worker's to make (S11.10.1).
    assert path.parent.is_dir() and not path.exists()
    with server.db.read(unscoped="test") as s:
        row = s.get(Link, link_id)
        assert row.copyPublicKey and " ".join(words) not in str(vars(row))
    assert jane.get(f"/ui/api/linked/{link_id}").json()["household"]["locked"]
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200, r.text
    st = r.json()
    assert not st["household"]["locked"] and st["unlockedBy"] and st["locksInSeconds"] > 3500
    copy_engine(server, link_id)  # opened, as its worker opens it
    assert not path.read_bytes().startswith(b"SQLite format 3"), "written under its key"
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(path).execute("select * from sqlite_master").fetchall()
    # Open already, it still takes only its own words (S11.9.4).
    other = " ".join(lcopy.phrase.to_words(bytes(16)))
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": other})
    assert r.status_code == 422 and r.json()["code"] == "words-wrong"
    assert (
        john.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)}).status_code
        == 404
    )
    r = jane.post(f"/ui/api/linked/{link_id}/lock")
    assert r.json()["household"]["locked"]
    texts = [e["text"] for e in admin.get("/ui/api/activity").json()["items"]]
    assert "Ada Admin created the access key of the linked copy from doe-parents" in texts
    assert "Jane unlocked the linked copy from doe-parents" in texts
    assert "Jane locked the linked copy from doe-parents (Lock now)" in texts


def test_a_restart_records_the_release_of_each_copy_with_a_key(server, setup):
    # S11.8: a release at a restart is recorded, naming the link, for each copy that has an
    # access key; a copy with none has nothing to release.
    from moolakata.links import copies

    link_id, admin, _, _ = setup
    with server.db.tx(unscoped="test") as s:
        copies.record_restart(s)
    texts = [e["text"] for e in admin.get("/ui/api/activity").json()["items"]]
    assert not any("(restart)" in t for t in texts)
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    with server.db.tx(unscoped="test") as s:
        copies.record_restart(s)
    items = admin.get("/ui/api/activity").json()["items"]
    [entry] = [e for e in items if "(restart)" in e["text"]]
    assert entry["text"] == "System locked the linked copy from doe-parents (restart)"
    assert (entry["subjectKind"], entry["subjectId"]) == ("link", link_id)


def test_wrong_words_are_limited(server, setup):
    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    other = lcopy.phrase.to_words(bytes(16))
    for _ in range(4):
        r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(other)})
        assert r.status_code == 422 and r.json()["code"] == "words-wrong"
    assert (
        jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": "not words"}).status_code
        == 422
    )
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 429 and r.json()["code"] == "too-many-wrong"
    assert int(r.headers["retry-after"]) > 800


def test_an_unused_copy_locks_and_reset_starts_again(server, setup):
    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    now = [1000.0]
    server.copies.clock = lambda: now[0]
    jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    from moolakata.links import copies

    now[0] += 59 * 60
    assert copies.sweep(server) == []
    jane.get(f"/ui/api/linked/{link_id}")  # a look at the state isn't a use
    now[0] += 2 * 60
    assert copies.sweep(server) == [link_id]
    assert jane.get(f"/ui/api/linked/{link_id}").json()["household"]["locked"]
    job = admin.post(f"/ui/api/settings/links/{link_id}/reset-copy")
    assert job.status_code == 202 and job.headers["Location"] == f"/ui/api/jobs/{job.json()['id']}"
    assert wait_job(admin, job.json())["state"] == "done", "a reset copy is a job (S13.8.7)"
    out = admin.get("/ui/api/settings/links").json()["links"][0]
    assert out["linkedCopy"]["keyMadeAt"] is None
    assert not lcopy.folder(server.config.data_dir, link_id).exists()
    r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 422 and r.json()["code"] == "no-key"


def test_files_no_row_names_are_swept_once_old_enough(server, setup):
    # A crash's leftovers go: a staged blob no record names, a fetch half written, a delivered
    # file no change came for; a file still arriving, or delivered for a change to come,
    # stays (S11.9.6.6). A copy locked is swept the same: its records are this server's.
    import os
    import time

    from moolakata.links import copies
    from moolakata.links.routes import DELIVERED

    link_id, admin, _, _ = setup
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    data = server.config.data_dir
    files = lcopy.handoff(data, link_id, "files")
    fetching = lcopy.private(data, link_id, "server", "fetching")
    incoming = lcopy.private(data, link_id, "server", "incoming")
    old = time.time() - 3600
    made = [
        (files, "left.mkr"),
        (files, "new.mkr"),
        (fetching, "half.tmp"),
        (incoming, "waiting.mkr"),
        (incoming, "lost.mkr"),
    ]
    for d, name in made:
        (d / name).write_bytes(b"x")
        if name != "new.mkr":
            os.utime(d / name, (old, old))
    DELIVERED.put(link_id, "Docmt_1", "waiting.mkr")
    try:
        assert copies.orphans(server, link_id) == 3
    finally:
        DELIVERED.take(link_id)
    assert [p.name for p in files.iterdir()] == ["new.mkr"]
    assert [p.name for p in incoming.iterdir()] == ["waiting.mkr"]
    assert list(fetching.iterdir()) == []


def test_who_viewed_linked_data_is_recorded_once_an_hour(server, setup):
    # The receiving side records who viewed linked data (S11.8).
    from moolakata.ui import linked

    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    linked._viewed.clear()
    for _ in range(3):
        assert jane.get(f"/ui/api/linked/{link_id}/items").status_code == 200
    feed = admin.get("/ui/api/activity").json()["items"]
    seen = [x["text"] for x in feed if "viewed what" in x["text"]]
    assert seen == ["Jane viewed what doe-parents shares"], seen


def test_a_copys_key_lock_and_unlock_are_refused_for_a_link_or_person_it_isnt_for(server, setup):
    # S11.9.2.1, S11.9.3.2: each refusal at its code and in its words.
    from moolakata.links import copies

    link_id, _admin, jane, john = setup
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]

    def refused(fn, *args) -> tuple[str, str]:
        with pytest.raises(lcopy.CopyError) as e:
            fn(server, *args)
        return e.value.code, e.value.message

    assert refused(copies.make_key, "Link_none", jane_id) == (
        "not-found",
        "No such link.",
    )
    assert refused(copies.unlock, link_id, jane_id, "words") == (
        "no-key",
        "An admin has not created this copy's access key yet.",
    )
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).state = "pending"
    assert refused(copies.make_key, link_id, jane_id) == (
        "link-not-active",
        "Only an active or paused link's copy has an access key.",
    )
    not_named = ("not-named", "This household has not shared anything with you.")
    assert refused(copies.unlock, link_id, john_id, "words") == not_named
    assert refused(copies.lock, link_id, john_id, False) == not_named
    copies.lock(server, link_id, john_id, True)  # an admin locks whomever it names
    with server.db.read(unscoped="test") as s:
        assert copies.named(s, link_id, jane_id) and not copies.named(s, link_id, john_id)
    assert copies.orphans(server, link_id) == 0, "a locked copy's files are not swept"


def test_a_paused_links_copy_gets_its_access_key_once_and_then_only_by_reset(server, setup):
    # S11.9.2.1, S11.9.8: a paused link is still a link whose copy pulls; its key is made once,
    # and a second is refused in words that say how to get a new one.
    from moolakata.links import copies

    link_id, _admin, jane, _john = setup
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).state = "paused"
    assert len(copies.make_key(server, link_id, jane_id)) == 12
    with pytest.raises(lcopy.CopyError) as e:
        copies.make_key(server, link_id, jane_id)
    assert (e.value.code, e.value.message) == (
        "key-exists",
        "This copy has its access key. Reset copy makes a new one.",
    )


def test_a_copys_folder_is_found_again_after_a_restart_by_the_name_kept_on_its_link(server, setup):
    # S11.9.1: the copy's folder has a random name, kept on the link so a restart finds it.
    from moolakata import runtime
    from moolakata.links import copies

    link_id, _admin, jane, _john = setup
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    copies.make_key(server, link_id, jane_id)
    made = lcopy.folder(server.config.data_dir, link_id)
    assert made.name != link_id and (made / lcopy.WORKER).is_dir()
    lcopy.NAMES.pop(link_id)
    runtime.load_copy_folders(server)
    assert lcopy.folder(server.config.data_dir, link_id) == made


def test_a_sweep_that_fails_for_one_copy_still_locks_the_unused_ones(server, setup, monkeypatch):
    from moolakata.links import copies

    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    now = [1000.0]
    server.copies.clock = lambda: now[0]
    assert jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)}).is_success
    now[0] += 2 * 3600

    def broken(srv, link_id):
        raise OSError("the disk")

    monkeypatch.setattr(copies, "orphans", broken)
    assert copies.sweep(server) == [link_id]


def test_a_copys_unlocks_are_limited_to_twenty_an_hour_and_an_open_one_is_shared(tmp_path):
    # S11.9.4: 20 tries an hour on one copy, from anyone; the words still checked when it is
    # open already, and then the one open copy is everyone's.
    now = [1000.0]
    c = lcopy.Copies(clock=lambda: now[0])
    at = clock.now()
    public, words, _ = c.create(tmp_path, "Link_x")
    wrong = " ".join(lcopy.phrase.to_words(bytes(16)))
    for n in range(lcopy.PER_HOUR):
        with pytest.raises(lcopy.CopyError) as e:
            c.unlock(tmp_path, "Link_x", public, wrong, f"u{n}", at)
        assert e.value.code == "words-wrong"
    with pytest.raises(lcopy.CopyError) as e:
        c.unlock(tmp_path, "Link_x", public, " ".join(words), "u0", at)
    assert (e.value.code, e.value.message) == (
        "too-many-tries",
        "This copy has had 20 tries in the last hour: try again later.",
    )
    now[0] += 3600
    first = c.unlock(tmp_path, "Link_x", public, " ".join(words), "u0", at)
    now[0] += 60
    again = c.unlock(tmp_path, "Link_x", public, " ".join(words), "u1", at)
    assert again is first and again.used == now[0] and again.by == "u0"
    with pytest.raises(lcopy.CopyError) as e:
        c.unlock(tmp_path, "Link_x", public, wrong, "u2", at)
    assert e.value.code == "words-wrong", "checked even while it is open"
    c.release("Link_x")


def test_a_households_color_is_one_of_the_palette_one_per_person_and_stays_with_it(server, setup):
    # S12.10.3.2, S12.8.1.2: each refusal at its field, in its words; a key past the palette
    # is no color chosen here.
    from edits import change, create, saved

    from moolakata.store.entities.links import LinkColor

    link_id, _admin, jane, john = setup

    def refusal(r) -> tuple[int, str, str, str]:
        (e,) = r.json()["errors"]
        return r.status_code, e["code"], e["field"], e["message"]

    r = create(jane, "LkCol", linkId=link_id, color="c13")
    assert refusal(r) == (422, "color-invalid", "color", msg.text("color-invalid"))
    assert saved(create(jane, "LkCol", linkId=link_id, color="c3"))
    r = create(jane, "LkCol", linkId=link_id, color="c12")
    assert refusal(r) == (
        409,
        "color-chosen",
        "linkId",
        msg.text("color-chosen"),
    )
    with server.db.read(unscoped="test") as s:
        row = s.query(LinkColor).one()
        record = {"id": row.id, "version": row.version}
    r = change(jane, "LkCol", record, linkId=ids.new_id("Link"), color="c12")
    assert refusal(r) == (
        422,
        "color-fixed",
        "linkId",
        msg.text("color-fixed"),
    )
    r = change(john, "LkCol", record, linkId=link_id, color="c12")
    assert r.status_code == 404 and r.json()["errors"][0]["code"] == "not-found", "not theirs"
    assert saved(change(jane, "LkCol", record, linkId=link_id, color="c12"))
    homes = jane.get("/ui/api/linked").json()["items"]
    assert homes[0]["color"] == "c12"


def _document_in_copy(
    server,
    link_id,
    words,
    jane,
    data: bytes,
    *,
    viewers=None,
    sha=None,
    in_copy=None,
    name=None,
    shared_alone=False,
    meta=None,
):
    """A file that crossed, staged as a fetch stages it (sealed by its source to the copy's
    key, under a random name in the hand-off) and named by an item of the copy (S11.9.6): its
    rows in the copy, as its worker wrote them, and this server's own records, the item's
    people (`LinkedItem`, `viewers`) and the file's blob (`LinkFile`); `in_copy`, the people
    the copy's item names, else the same; `shared_alone`, the document an item of its own
    (S11.5.1.1), else kept on an account; `meta`, what crossed with it. Its id, its blob and
    its item's id."""
    import hashlib

    from copyview import copy_engine
    from sqlalchemy import insert

    from moolakata.links import copydb, keys, sealed
    from moolakata.store.entities.links import LinkedItem, LinkFile

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    assert jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)}).is_success
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        public = keys.unb64(row.copyPublicKey)
        way = keys.direction(
            keys.fingerprint(keys.unb64(row.peerKey)),
            keys.fingerprint(keys.public_of(s, server.keys.secrets)),
        )
    fid = ids.new_id("Docmt")
    item, item_kind = (fid, "document") if shared_alone else (ids.new_id("Acct"), "account")
    blob = sealed.staged_name(fid)
    path = lcopy.handoff(server.config.data_dir, link_id, "files") / blob
    sha = sha or hashlib.sha256(data).hexdigest()
    # Sealed as its source seals it, `sha` its content's hash even when it is not (a stand-in
    # for a file changed since): `seal_file` itself refuses to seal other bytes.
    seed = sealed.seed_of(b"s" * 32, public, way, fid, sha)
    sealed.write(path, sealed.seal(public, sealed.FILE, way, fid, [data], seed))
    from moolakata.documents import sniff

    people = [jane_id] if viewers is None else viewers
    kind = sniff(data[:16]) or "application/octet-stream"
    with copy_engine(server, link_id).begin() as conn:
        conn.execute(
            insert(copydb.Item).values(
                id=item,
                kind=item_kind,
                name="Checking",
                ownerName="Candace Doe",
                viewers=json.dumps(people if in_copy is None else in_copy),
                version=1,
                asOf="2026-11-01",
            )
        )
        conn.execute(
            insert(copydb.File).values(
                id=fid,
                itemId=item,
                fileName=blob,
                contentType=kind,
                length=len(data),
                sha256=sha,
                meta=json.dumps({**(meta or {}), **({"fileName": name} if name else {})}),
            )
        )
    with server.db.tx(unscoped="test") as s:
        s.add(
            LinkedItem(
                id=ids.new_id("LItem"),
                linkId=link_id,
                remoteId=item,
                kind=item_kind,
                ownerName="Candace Doe",
                sharedAt=clock.now(),
                viewers=json.dumps(people),
                createdAt=clock.now(),
            )
        )
        s.add(LinkFile(linkId=link_id, fileId=fid, name=name))
    return fid, path, item


def test_a_linked_file_is_served_whole_only_to_its_people_and_only_as_its_source_sent_it(
    server, setup
):
    # S11.9.6.4, S11.9.6.5, S11.10.1: a file of more than one sealed piece streams whole from
    # its worker; one of an item not shared with the caller, one whose blob can't be opened,
    # and one that isn't what its source sent are refused.
    from test_documents import png

    from moolakata.links import sealed

    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    big = png() + bytes(3 * sealed.CHUNK)  # a PNG's bytes run past one sealed piece
    fid, _, item = _document_in_copy(server, link_id, words, jane, big, name="lunch.png")
    got = jane.get(f"/ui/api/linked/{link_id}/files/{fid}")
    assert got.status_code == 200 and got.content == big
    # Shown under its source's own name, which only the copy holds.
    assert got.headers["content-disposition"] == "inline; filename*=UTF-8''lunch.png"
    assert got.headers["content-security-policy"] == "sandbox"
    other, _, _ = _document_in_copy(server, link_id, words, jane, png(), viewers=[])
    r = jane.get(f"/ui/api/linked/{link_id}/files/{other}")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        404,
        "not-shared",
        "That file is not shared with you.",
    )
    listed = [x["id"] for x in jane.get(f"/ui/api/linked/{link_id}/items").json()["items"]]
    assert listed == [item], "an item of the copy that names someone else is not listed"
    # Who it is shared with is this server's record, never what the copy says (S11.9.7).
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    copied, _, held = _document_in_copy(
        server, link_id, words, jane, png(), viewers=[], in_copy=[jane_id]
    )
    r = jane.get(f"/ui/api/linked/{link_id}/files/{copied}")
    assert (r.status_code, r.json()["code"]) == (404, "not-shared")
    listed = [x["id"] for x in jane.get(f"/ui/api/linked/{link_id}/items").json()["items"]]
    assert held not in listed, "nor listed, though the copy names her"
    broken, path, _ = _document_in_copy(server, link_id, words, jane, png())
    path.write_bytes(b"not sealed")
    r = jane.get(f"/ui/api/linked/{link_id}/files/{broken}")
    assert (r.status_code, r.json()["code"], r.json()["detail"]) == (
        500,
        "file-unreadable",
        "This file cannot be opened.",
    )
    changed, _, _ = _document_in_copy(server, link_id, words, jane, big, sha="0" * 64)
    r = jane.get(f"/ui/api/linked/{link_id}/files/{changed}")
    # Checked whole before any of it goes (S11.9.6.5): nothing of it reaches the browser.
    assert (r.status_code, r.json()["code"]) == (500, "file-unreadable")
    assert big[:64] not in r.content


def test_a_linked_file_the_copy_names_no_name_for_is_a_file(server, setup):
    # S11.9.6.5: the name a file is shown under is the copy's; one it has none for is a *file*.
    from test_documents import png

    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    fid, _, _ = _document_in_copy(server, link_id, words, jane, png())
    got = jane.get(f"/ui/api/linked/{link_id}/files/{fid}")
    assert got.status_code == 200
    assert got.headers["content-disposition"] == "inline; filename*=UTF-8''file"


def _about_users(server, link_id, *names):
    """The link's users of these names (`candace` is Candace Doe), each a remote user here
    with a person of their own: their persons' ids, in that order."""
    from moolakata.links import manage
    from moolakata.store.entities.users import User

    with server.db.tx(unscoped="test") as s:
        users = [{"id": n, "username": n, "displayName": f"{n.title()} Doe"} for n in names]
        manage.apply_directory(s, s.get(Link, link_id), {"users": users})
    with server.db.read(unscoped="test") as s:
        by = dict(
            s.execute(select(User.remoteId, User.personId).where(User.linkId == link_id)).all()
        )
    return [by[n] for n in names]


def test_a_persons_document_is_named_by_whom_it_is_about_and_shown_on_their_page(server, setup):
    # S11.5.1.2: a document shared on its own naming users of its server who are known here is
    # named by each of them, in its order, in the copy's Documents list, and listed on the page
    # of each person they are here; one about someone not known here is named by no one, and a
    # name in no shape a list has names no one either.
    from test_documents import png

    link_id, admin, jane, _ = setup
    candace, bill = _about_users(server, link_id, "candace", "bill")
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]

    def alone(color, about):
        """A certificate shared on its own, its `meta` naming whom it is about so."""
        meta = {"kind": "certificate", "about": about}
        return _document_in_copy(
            server, link_id, words, jane, png(color), shared_alone=True, meta=meta
        )[0]

    both = alone((1, 2, 3), ["bill", "nobody", "candace", "bill"])
    hers = alone((7, 8, 9), ["candace"])
    stranger = alone((4, 5, 6), ["nobody"])
    odd = alone((4, 4, 4), "candace")
    listed = {f["id"]: f for f in jane.get(f"/ui/api/linked/{link_id}/files").json()["items"]}
    assert listed[both]["about"] == [
        {"name": "Bill Doe", "personId": bill},
        {"name": "Candace Doe", "personId": candace},
    ]
    assert listed[hers]["about"] == [{"name": "Candace Doe", "personId": candace}]
    assert listed[stranger]["about"] == [] and listed[odd]["about"] == []
    (card,) = jane.get(f"/ui/api/persons/{candace}/linked-documents").json()["items"]
    assert (card["linkId"], card["serverName"], card["locked"]) == (link_id, "doe-parents", False)
    assert sorted(f["id"] for f in card["files"]) == sorted([both, hers])
    (card,) = jane.get(f"/ui/api/persons/{bill}/linked-documents").json()["items"]
    assert [f["id"] for f in card["files"]] == [both]


def test_a_linked_users_card_is_empty_locked_or_gone_as_its_link_stands(server, setup):
    # S11.5.1.2.1: every person who is a user of a live link has its card: empty while it
    # shares no document with the reader, whatever its copy's state; locked while it shares
    # one and its copy is locked; none once the link has ended.
    from test_documents import png

    link_id, admin, jane, john = setup
    (candace,) = _about_users(server, link_id, "candace")
    path = f"/ui/api/persons/{candace}/linked-documents"
    (card,) = jane.get(path).json()["items"]
    assert (card["locked"], card["files"]) == (False, [])
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    _document_in_copy(server, link_id, words, jane, png((1, 2, 3)), shared_alone=True,
                      meta={"kind": "certificate", "about": ["candace"]})  # fmt: skip
    (card,) = john.get(path).json()["items"]
    assert (card["locked"], card["files"]) == (False, [])
    assert jane.post(f"/ui/api/linked/{link_id}/lock").is_success
    (card,) = jane.get(path).json()["items"]
    assert (card["locked"], card["files"]) == (True, [])
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).state = "paused"
    (card,) = jane.get(path).json()["items"]
    assert card["locked"]
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).state = "ended"
    assert jane.get(path).json()["items"] == []


def test_a_linked_users_card_its_worker_refuses_is_this_servers_refusal(server, setup, monkeypatch):
    # S11.10.1: what the copy's worker refuses, or could not answer, is said as this server's
    # own problem, never passed on as it came.
    from test_documents import png

    from moolakata.links import workers

    link_id, admin, jane, _ = setup
    (candace,) = _about_users(server, link_id, "candace")
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    _document_in_copy(server, link_id, words, jane, png((1, 2, 3)), shared_alone=True,
                      meta={"kind": "certificate", "about": ["candace"]})  # fmt: skip
    path = f"/ui/api/persons/{candace}/linked-documents"

    def broken(*a, **k):
        raise workers.WindowError(503, "worker", "Its window could not be drawn")

    monkeypatch.setattr(workers, "forward", broken)
    r = jane.get(path)
    assert (r.status_code, r.json()["code"]) == (503, "worker")
    body = json.dumps({"code": "not-found", "detail": msg.text("not-found")}).encode()
    monkeypatch.setattr(workers, "forward", lambda *a, **k: (404, [], iter([body])))
    r = jane.get(path)
    assert (r.status_code, r.json()["code"]) == (404, "not-found")


def test_a_copy_is_shown_unlocked_at_the_time_its_words_opened_it(server, setup):
    # S11.9.3: the copy's state names who unlocked it and when.
    import datetime as dt

    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    at = clock.now().replace(microsecond=0) - dt.timedelta(minutes=5)
    clock.fix(at)
    try:
        r = jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)})
    finally:
        clock.fix(None)
    assert r.status_code == 200, r.text
    shown = jane.get(f"/ui/api/linked/{link_id}").json()["unlockedAt"]
    assert dt.datetime.fromisoformat(shown.replace("Z", "+00:00")) == at


def test_wrong_words_and_a_reset_are_recorded_as_whose_about_the_link_for_admins(server, setup):
    # S11.8: a failed unlock is recorded as the person who tried, a reset as the admin who
    # made it, each about the link and for admins.
    from moolakata.links import copies
    from moolakata.store.entities.core import Activity

    link_id, admin, jane, _ = setup
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    admin_id = admin.get("/ui/api/session").json()["user"]["id"]
    copies.make_key(server, link_id, admin_id)
    wrong = " ".join(lcopy.phrase.to_words(bytes(16)))
    with pytest.raises(lcopy.CopyError):
        copies.unlock(server, link_id, jane_id, wrong)
    copies.reset(server, link_id, admin_id)
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(
            select(Activity).where(
                Activity.kind.in_(("link.copy-unlock-failed", "link.copy-reset"))
            )
        ).all()
        got = sorted((a.kind, a.actorId, a.subjectKind, a.subjectId, a.forAdmins) for a in rows)
    assert got == [
        ("link.copy-reset", admin_id, "link", link_id, True),
        ("link.copy-unlock-failed", jane_id, "link", link_id, True),
    ]
    texts = [e["text"] for e in admin.get("/ui/api/activity").json()["items"]]
    assert "Jane gave wrong words for the linked copy from doe-parents" in texts
    assert "Ada Admin reset the linked copy from doe-parents" in texts


def test_a_restart_records_a_release_only_for_a_live_links_copy_with_a_key(server, setup):
    # S11.9.4, S11.8: only an active or paused link's copy is ever open; an ended, pending or
    # deleted link's isn't, and has no release to record.
    from moolakata.links import copies
    from moolakata.store.entities.core import Activity

    def link(state: str, *, deleted: bool = False) -> str:
        with server.db.tx(unscoped="test") as s:
            row = Link(
                createdById=SYSTEM,
                id=ids.new_id("Link"),
                state=state,
                role="joiner",
                peerName=f"peer-{state}",
                address="https://peer.test",
                copyPublicKey="p" * 43,
            )
            if deleted:
                row.mark_deleted(SYSTEM)
            s.add(row)
            return row.id

    active, paused = link("active"), link("paused")
    link("ended"), link("pending"), link("active", deleted=True)
    with server.db.tx(unscoped="test") as s:
        copies.record_restart(s)
    with server.db.read(unscoped="test") as s:
        got = set(s.scalars(select(Activity.subjectId).where(Activity.kind == "link.copy-locked")))
    assert got == {active, paused}


def test_a_copys_sweep_keeps_a_blob_its_own_links_records_name(server, setup):
    # S11.9.6.6: a staged blob stays while this server's record of one of the copy's files
    # names it; a name on another link's record keeps nothing here.
    import os
    import time

    from moolakata.links import copies, sealed
    from moolakata.store.entities.links import LinkFile

    link_id, admin, _, _ = setup
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    with server.db.tx(unscoped="test") as s:
        other = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="joiner",
            peerName="other",
        )
        s.add(other)
        s.flush()
        kept, elsewhere = ids.new_id("Docmt"), ids.new_id("Docmt")
        for on, fid in ((link_id, kept), (other.id, elsewhere)):
            s.add(LinkFile(linkId=on, fileId=fid))
    d = lcopy.handoff(server.config.data_dir, link_id, "files")
    old = time.time() - 3600
    # Each blob is named by its file's id (S11.9.1): one the link's records name stays.
    for fid in (kept, elsewhere):
        (d / sealed.staged_name(fid)).write_bytes(b"x")
        os.utime(d / sealed.staged_name(fid), (old, old))
    assert copies.orphans(server, link_id) == 1
    assert sorted(p.name for p in d.iterdir()) == [sealed.staged_name(kept)]


def test_a_pull_holds_the_copys_files_from_the_sweep(server, setup):
    # S11.9.6.6: a pull moves a file in before its record names it, so the sweep leaves the
    # folder alone while one is under way.
    import os
    import time

    from moolakata.links import copies

    link_id, admin, _, _ = setup
    admin.post(f"/ui/api/settings/links/{link_id}/copy-key")
    d = lcopy.handoff(server.config.data_dir, link_id, "files")
    (d / "moving.mkr").write_bytes(b"x")
    old = time.time() - 3600
    os.utime(d / "moving.mkr", (old, old))
    with copies.file_store(server, link_id).busy():
        assert copies.orphans(server, link_id) == 0
    assert copies.orphans(server, link_id) == 1


def test_a_sealed_file_a_stopped_server_left_on_its_way_in_or_out_is_swept_once_old(server):
    # S11.9.6.6, S14.10.5: a document streaming in (links-in/, under its temporary name) or
    # sealed to go out (links-out/) is never named by a row; one a stopped server left there is
    # swept by the folders' rule once half an hour old, and nothing else.
    import os
    import time

    from moolakata.links import copies

    data = server.config.data_dir
    old = time.time() - 31 * 60
    made = {
        "links-in": ("in.tmp", "kept.mkr"),
        "links-out": ("out.mkr", "half.mkr.tmp", "kept.txt"),
    }
    for folder, names in made.items():
        (data / folder).mkdir(exist_ok=True)
        for name in names:
            (data / folder / name).write_bytes(b"x")
            os.utime(data / folder / name, (old, old))
    (data / "links-in" / "new.tmp").write_bytes(b"x")  # under way
    assert copies.sweep(server) == []
    assert {f: sorted(p.name for p in (data / f).iterdir()) for f in made} == {
        "links-in": ["kept.mkr", "new.tmp"],
        "links-out": ["kept.txt"],
    }


def test_a_sweep_clears_an_open_copys_leftovers_and_records_each_lock_as_unused(server, setup):
    # S11.9.6.6: the sweep clears each open copy's files nothing names; S11.9.4, S11.8: a copy
    # unused past linkReleaseMinutes locks, recorded about its link, for admins, as unused.
    import os
    import time

    from moolakata.links import copies
    from moolakata.store.entities.core import Activity

    link_id, admin, jane, _ = setup
    words = admin.post(f"/ui/api/settings/links/{link_id}/copy-key").json()["words"]
    now = [1000.0]
    server.copies.clock = lambda: now[0]
    assert jane.post(f"/ui/api/linked/{link_id}/unlock", json={"words": " ".join(words)}).is_success
    d = lcopy.handoff(server.config.data_dir, link_id, "files")
    (d / "left.mkr").write_bytes(b"x")
    old = time.time() - 3600
    os.utime(d / "left.mkr", (old, old))
    assert copies.sweep(server) == [], "used a moment ago, so still open"
    assert not (d / "left.mkr").exists()
    now[0] += 61 * 60
    assert copies.sweep(server) == [link_id]
    with server.db.read(unscoped="test") as s:
        [row] = s.scalars(select(Activity).where(Activity.kind == "link.copy-locked")).all()
        got = (row.actorId, row.subjectKind, row.subjectId, row.forAdmins, json.loads(row.detail))
    assert got == (SYSTEM, "link", link_id, True, {"why": "unused"})
    texts = [e["text"] for e in admin.get("/ui/api/activity").json()["items"]]
    assert "System locked the linked copy from doe-parents (unused)" in texts


def test_a_copys_size_counts_every_file_its_files_staged_and_its_workers_folder(server, setup):
    # S11.7.3: Settings › Linked Servers shows a copy's size on disk, its number of files
    # staged, and its worker's own folder's size, whatever the worker keeps there, measured
    # and never read; past the alert's size it says so.
    from moolakata.links import workers

    link_id, admin, _, _ = setup

    def shown():
        [out] = admin.get("/ui/api/settings/links").json()["links"]
        c = out["linkedCopy"]
        return c["sizeBytes"], c["documents"], c["workerBytes"], c["workerLarge"]

    assert shown() == (0, 0, 0, False), "no folder yet"
    path = lcopy.folder(server.config.data_dir, link_id)
    (path / lcopy.WORKER / "cache").mkdir(parents=True)
    (path / lcopy.WORKER / lcopy.DB_FILE).write_bytes(b"x" * 5)
    (path / lcopy.WORKER / "cache" / "x").write_bytes(b"x" * 2)
    assert shown() == (7, 0, 7, False), "no files staged yet"
    (path / "handoff" / "files").mkdir(parents=True)
    (path / "handoff" / "inbox").mkdir()
    (path / "handoff" / "files" / "a.mkr").write_bytes(b"x" * 3)
    (path / "handoff" / "files" / "b.mkr").write_bytes(b"x" * 4)
    (path / "handoff" / "files" / "c.mkr.tmp").write_bytes(b"x" * 2)
    (path / "handoff" / "inbox" / "1.mkc").write_bytes(b"x" * 6)
    assert shown() == (22, 2, 7, False)
    original = workers.WORKER_ALERT_BYTES
    try:
        workers.WORKER_ALERT_BYTES = 7
        assert shown()[3] is True
    finally:
        workers.WORKER_ALERT_BYTES = original


def test_a_file_gone_between_the_listing_and_its_size_counts_as_none(server, setup, monkeypatch):
    # #917: SQLite removes shared.db-wal at a checkpoint between the folder's listing and the
    # file's stat; the copy's size counts it as no bytes, never a 500.
    link_id, admin, _, _ = setup
    path = lcopy.folder(server.config.data_dir, link_id)
    path.mkdir(parents=True)
    (path / "shared.db").write_bytes(b"x" * 5)
    listed = type(path).rglob

    class Gone:
        """A file there when listed and checked, removed before its size is read."""

        def is_file(self):
            return True

        def stat(self):
            raise FileNotFoundError(2, "No such file or directory", str(path / "shared.db-wal"))

    def rglob(self, pattern):
        yield from listed(self, pattern)
        if self == path:
            yield Gone()

    monkeypatch.setattr(type(path), "rglob", rglob)
    r = admin.get("/ui/api/settings/links")
    assert r.status_code == 200, r.text
    [out] = r.json()["links"]
    assert (out["linkedCopy"]["sizeBytes"], out["linkedCopy"]["documents"]) == (5, 0)


def test_a_copys_keys_are_derived_apart_and_the_same_in_every_release():
    # S11.9.2.2: the database key and the private key each come from the copy key with
    # HKDF-SHA256 under their own label. A copy on disk opens, and its stored public key
    # matches, only while the derivation stays as it was made.
    key = bytes(range(16))
    db = lcopy._derive(key, lcopy.DB_LABEL)
    assert db.hex() == "cb2e02630cb9db764557dfcdb81798e2c0c5ee55cc2f1819b1e2131c4f63cbe8"
    assert lcopy._derive(key, lcopy.PRIVATE_LABEL) != db
    assert lcopy.public_of(key) == "mkHKyvOQpvvE5htpZ0qAj_YbwIhStlV5H2w3Oe1C-FU"


def _made(tmp_path, link_id, now):
    """A copy made under a clock the test moves, with its public key and its words."""
    c = lcopy.Copies(clock=lambda: now[0])
    public, words, _ = c.create(tmp_path, link_id)
    return c, public, " ".join(words)


def _refused(c, tmp_path, link_id, public, words, user_id):
    with pytest.raises(lcopy.CopyError) as e:
        c.unlock(tmp_path, link_id, public, words, user_id, clock.now())
    return e.value.code, e.value.message, e.value.wait


def test_five_wrong_words_in_a_row_make_that_person_wait_15_minutes_and_then_count_afresh(
    tmp_path,
):
    # S11.9.3: five wrong tries in a row make that user wait 15 minutes; right words end the
    # run. The wait is over from its instant on, and the run then counts from none.
    now = [0.0]  # a monotonic clock's start is arbitrary: no wait before any wrong try
    c, public, words = _made(tmp_path, "Link_w", now)
    wrong = " ".join(lcopy.phrase.to_words(bytes(16)))
    wrong_words = ("words-wrong", "Those are not this copy's words.", 0)
    assert _refused(c, tmp_path, "Link_w", public, wrong, "u1") == wrong_words
    for _ in range(3):
        assert _refused(c, tmp_path, "Link_w", public, wrong, "u1")[0] == "words-wrong"
    c.unlock(tmp_path, "Link_w", public, words, "u1", clock.now())
    c.release("Link_w")
    for _ in range(4):
        assert _refused(c, tmp_path, "Link_w", public, wrong, "u1")[0] == "words-wrong"
    assert c.unlock(tmp_path, "Link_w", public, words, "u1", clock.now()), "four in a row only"
    c.release("Link_w")
    for _ in range(5):
        assert _refused(c, tmp_path, "Link_w", public, wrong, "u1")[0] == "words-wrong"
    until = now[0] + lcopy.WAIT_SECONDS
    now[0] += 10
    assert _refused(c, tmp_path, "Link_w", public, words, "u1") == (
        "too-many-wrong",
        "Five wrong tries in a row: wait 15 minutes before trying again.",
        lcopy.WAIT_SECONDS - 10,
    )
    now[0] = until
    for _ in range(4):
        assert _refused(c, tmp_path, "Link_w", public, wrong, "u1")[0] == "words-wrong"
    assert c.unlock(tmp_path, "Link_w", public, words, "u1", clock.now()), "a fresh run of four"
    c.release("Link_w")


def test_a_copys_twenty_tries_an_hour_wait_until_the_oldest_is_an_hour_old(tmp_path):
    # S11.9.3: at most 20 tries an hour on one copy, from everyone together; the refusal's wait
    # (Retry-After) runs until the oldest try leaves the hour.
    now = [10_000.0]
    c, public, words = _made(tmp_path, "Link_t", now)
    wrong = " ".join(lcopy.phrase.to_words(bytes(16)))
    _refused(c, tmp_path, "Link_t", public, wrong, "u0")
    now[0] += 600
    for n in range(1, lcopy.PER_HOUR):
        _refused(c, tmp_path, "Link_t", public, wrong, f"u{n}")
    now[0] += 300
    assert _refused(c, tmp_path, "Link_t", public, words, "u0") == (
        "too-many-tries",
        "This copy has had 20 tries in the last hour: try again later.",
        2700.0,
    )
    now[0] = 10_000.0 + 3600
    assert c.unlock(tmp_path, "Link_t", public, words, "u0", clock.now()), "the oldest has left"
    c.release("Link_t")


def test_an_open_copy_holds_who_opened_it_when_and_its_database_key_which_a_release_wipes(
    tmp_path,
):
    # S11.9.2.2: the copy's database is keyed by the key derived under its own label, its file
    # made here and its tables left to its worker (S11.10.1); S11.9.3: the open copy names who
    # unlocked it and when; S11.9.4: a release overwrites the copy key's bytes and the database
    # key's, so nothing still holding it opens the copy.
    import datetime as dt

    from moolakata.store.db import HeldKey, WrongKey, make_engine

    now = [1000.0]
    c, public, words = _made(tmp_path, "Link_o", now)
    at = dt.datetime(2026, 3, 1, 9, 30, tzinfo=dt.UTC)
    o = c.unlock(tmp_path, "Link_o", public, words, "u1", at)
    assert (o.by, o.at, o.used) == ("u1", at, 1000.0)
    key = lcopy.phrase.from_words(words)
    assert bytes(o.key) == key
    path = lcopy.worker_folder(tmp_path, "Link_o") / lcopy.DB_FILE
    mine = make_engine(path, HeldKey(lcopy._derive(key, lcopy.DB_LABEL)))
    with mine.connect() as conn:
        assert conn.exec_driver_sql("select count(*) from sqlite_master").scalar() == 0
    mine.dispose()
    assert path.parent.stat().st_mode & 0o777 == 0o700, "its worker's own folder, 0700"
    held = o.db_key
    assert isinstance(held, HeldKey) and not held.released
    assert c.release("Link_o") is True
    assert o.key == bytearray(16) and held.released
    with pytest.raises(WrongKey):
        held.text()
    assert c.get("Link_o") is None
    assert c.release("Link_o") is False, "nothing open is nothing released"


def test_a_read_for_a_person_counts_as_a_use_and_the_lock_counts_down_from_the_last(tmp_path):
    # S11.9.4: a copy locks once unused for the time Settings › Linked Servers sets; a read
    # made for a person is a use, a look at its state isn't.
    now = [1000.0]
    c, public, words = _made(tmp_path, "Link_u", now)
    assert c.locks_in("Link_u", 60) is None, "not open"
    c.unlock(tmp_path, "Link_u", public, words, "u1", clock.now())
    now[0] += 600
    assert c.locks_in("Link_u", 60) == 3000.0
    c.get("Link_u", for_person=False)
    assert c.locks_in("Link_u", 60) == 3000.0
    c.get("Link_u")
    assert c.locks_in("Link_u", 60) == 3600.0
    now[0] += 3600 + 5
    assert c.locks_in("Link_u", 60) == 0.0, "never below none left"
    assert c.sweep(60) == ["Link_u"]


def test_a_copy_unused_for_exactly_its_time_locks(tmp_path):
    # S11.9.4, the owner's walk (Dec 2): every expiry counts from its instant on, so a copy
    # unused for exactly linkReleaseMinutes is locked by the sweep.
    now = [1000.0]
    c, public, words = _made(tmp_path, "Link_e", now)
    c.unlock(tmp_path, "Link_e", public, words, "u1", clock.now())
    now[0] += 60 * 60
    try:
        assert c.sweep(60) == ["Link_e"]
    finally:
        c.release("Link_e")


def test_a_new_key_or_a_reset_locks_the_copy_that_was_open(tmp_path):
    # S11.9.8: a new access key or a reset starts the copy again: whatever was open under the
    # old key is released first, its key's bytes overwritten.
    now = [1000.0]
    c, public, words = _made(tmp_path, "Link_r", now)
    old = c.unlock(tmp_path, "Link_r", public, words, "u1", clock.now())
    public, new_words, _ = c.create(tmp_path, "Link_r")
    assert old.key == bytearray(16) and old.db_key.released and c.get("Link_r") is None
    o = c.unlock(tmp_path, "Link_r", public, " ".join(new_words), "u1", clock.now())
    c.reset(tmp_path, "Link_r")
    assert o.key == bytearray(16) and o.db_key.released and c.get("Link_r") is None
    assert not lcopy.folder(tmp_path, "Link_r").exists()


def test_a_copy_records_each_schema_revision_it_ran_numbered_from_one(monkeypatch):
    # S11.9.1: a copy keeps its own history of revisions, applied as it is opened. Each is
    # recorded by its place in the list, from 1, so a later release runs only those after the
    # last one a copy records, and a copy opened again runs none.
    from sqlalchemy import create_engine

    from moolakata.links import copydb

    def revisions(engine):
        with engine.connect() as conn:
            return conn.execute(select(copydb.Revision.c.n).order_by(copydb.Revision.c.n)).all()

    engine = create_engine("sqlite://")
    first = len(copydb.REVISIONS)
    assert copydb.upgrade(engine) == first
    assert revisions(engine) == [(n,) for n in range(1, first + 1)]
    assert copydb.upgrade(engine) == first, "opened again: nothing more to run"
    assert revisions(engine) == [(n,) for n in range(1, first + 1)]
    ran = []
    later = [*copydb.REVISIONS, lambda conn: ran.append("next")]  # a later release's next one
    monkeypatch.setattr(copydb, "REVISIONS", later)
    assert copydb.upgrade(engine) == first + 1
    assert ran == ["next"]
    assert revisions(engine) == [(n,) for n in range(1, first + 2)]


@pytest.mark.parametrize("had", [1, 2])
def test_a_copy_from_an_earlier_revision_records_its_changes_by_how_far_they_reach(had):
    # link-protocol.md §4.4, S11.9.11: a copy that recorded its changes by the source's sequence
    # (revision 1) starts that record again by `upTo`; one recorded by `upTo` (revision 2) keeps
    # its record and gains the revision each change was read at. Both gain the budget's totals.
    from sqlalchemy import create_engine, inspect

    from moolakata.links import copydb

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE "Revision" (n INTEGER PRIMARY KEY)')
        for n in range(1, had + 1):
            conn.exec_driver_sql(f'INSERT INTO "Revision" VALUES ({n})')
        reach = "seq" if had == 1 else '"upTo"'
        conn.exec_driver_sql(
            f'CREATE TABLE "Applied" (n INTEGER PRIMARY KEY, {reach} INTEGER NOT NULL,'
            ' since INTEGER, more INTEGER NOT NULL, "appliedAt" TEXT NOT NULL)'
        )
        conn.exec_driver_sql("INSERT INTO \"Applied\" VALUES (1, 7, NULL, 0, '2030-01-01')")
    assert copydb.upgrade(engine) == len(copydb.REVISIONS)
    cols = {c["name"] for c in inspect(engine).get_columns("Applied")}
    assert {"upTo", "revision"} <= cols and "seq" not in cols
    assert inspect(engine).has_table("Totals")
    with engine.connect() as conn:
        kept = conn.execute(select(copydb.Applied.c.upTo, copydb.Applied.c.revision)).all()
    assert kept == ([] if had == 1 else [(7, None)])


def test_each_copy_has_its_own_apply_lock_held_by_every_apply_of_it():
    # S11.9.5.3: one apply of a copy at a time, every apply of it taking the same lock; another
    # copy's applies never wait on it.
    c = lcopy.Copies()
    assert c.applying("Link_1") is c.applying("Link_1")
    assert c.applying("Link_1") is not c.applying("Link_2")
