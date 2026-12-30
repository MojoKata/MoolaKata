"""The store's machinery at its edges (requirements S14, S15.6, S15.7): the copies on the host,
backups, restores and re-encryption, in the cases the main tests (test_store.py) don't reach."""

import dataclasses
import datetime as dt
import hashlib
import json
import logging
import os
import shutil

import pytest
from test_store import new_user, reencrypted

from moolakata.config import RefuseStart
from moolakata.ids import SYSTEM
from moolakata.keys import files, master
from moolakata.store import copies, copy, maintenance

# ---------- the copies on the host (S15.7) ----------


def _tiny(path, key: str) -> None:
    """A small database under a key, to stand for a copy's (a whole export takes seconds)."""
    from moolakata.store.db import connect

    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path, key)
    conn.execute("CREATE TABLE t (x)")
    conn.close()


def _folder_copy(config, name: str):
    """A backup as the copies' list finds it: its keyring is all a choice needs."""
    folder = config.backup_dir / name
    folder.mkdir(parents=True)
    shutil.copy2(config.keyring_path, folder / "keyring")
    return folder


def _pre_upgrade(config, store, name: str, ring: master.Keyring | None) -> copies.Copy:
    """A copy made before a migration: the database, and its keyring beside it when given."""
    older = config.data_dir / "pre-upgrade"
    older.mkdir(exist_ok=True)
    db = older / f"moolakata-before-{name}-t.db"
    _tiny(db, store.keys.keys.sqlcipher_key)
    if ring is not None:
        master.write_keyring(db.with_suffix(".keyring"), ring)
    return copies.find(config, db.name)


def test_the_copies_list_passes_over_what_isnt_one(keyed_config):
    """S15.7: a backup still being written, a stray file, a folder not named as a backup, a
    before-restore file that isn't a folder or a set-aside keyring that isn't a file are no
    copies."""
    made = _folder_copy(keyed_config, "moolakata-20261001-000000")
    (keyed_config.backup_dir / "notes.txt").write_text("not a backup")
    (keyed_config.backup_dir / "elsewhere").mkdir()
    (keyed_config.backup_dir / "moolakata-20260101-000000.part").mkdir()
    (keyed_config.data_dir / "before-restore-20260101-000000").write_text("not a folder")
    (keyed_config.data_dir / (copies.SET_ASIDE_RING + "20260101-000000")).mkdir()
    assert [c.name for c in copies.copies(keyed_config)] == [made.name]
    assert copies.find(keyed_config, "moolakata-20991231-000000") is None


def _at(path, when: dt.datetime) -> dt.datetime:
    """Set a path's modified time, the time a copy without a readable one of its own is made."""
    os.utime(path, (when.timestamp(), when.timestamp()))
    return when


def test_each_copy_is_listed_with_its_kind_time_size_and_what_it_is(keyed_config):
    """S15.7: each kind of copy, as Settings lists it: a backup made at its manifest's time
    (its folder's when the manifest names none) and as large as every file under it; a copy
    made before a migration naming the revision it came before, as large as its database and
    its keyring beside it, when there is one; what a restore set aside and a keyring a
    re-encryption set aside, made when last written."""
    ring = keyed_config.keyring_path.read_bytes()
    utc = dt.UTC
    stamped = _folder_copy(keyed_config, "moolakata-20261001-000000")
    (stamped / "documents").mkdir()
    (stamped / "documents" / "r1").write_bytes(b"x" * 7)
    stamped_manifest = json.dumps({"made": "2026-10-01T09:30:00+00:00"})
    (stamped / "manifest.json").write_text(stamped_manifest)
    _at(stamped, dt.datetime(2026, 9, 1, 8, 0, tzinfo=utc))
    unstamped = _folder_copy(keyed_config, "moolakata-20261002-000000")
    (unstamped / "manifest.json").write_text(json.dumps({"files": {}}))
    unstamped_made = _at(unstamped, dt.datetime(2026, 10, 2, 8, 0, tzinfo=utc))
    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir()
    ringed = older / "moolakata-before-0009-20261003-000000.db"
    ringed.write_bytes(b"d" * 100)
    ringed.with_suffix(".keyring").write_bytes(ring)
    ringed_made = _at(ringed, dt.datetime(2026, 10, 3, 8, 0, tzinfo=utc))
    ringless = older / "moolakata-before-0010-20261004-000000.db"
    ringless.write_bytes(b"d" * 50)
    ringless_made = _at(ringless, dt.datetime(2026, 10, 4, 8, 0, tzinfo=utc))
    replaced = keyed_config.data_dir / "before-restore-20261005-000000"
    replaced.mkdir()
    (replaced / "keyring").write_bytes(ring)
    (replaced / "moolakata.db").write_bytes(b"d" * 30)
    replaced_made = _at(replaced, dt.datetime(2026, 10, 5, 8, 0, tzinfo=utc))
    aside = keyed_config.data_dir / (copies.SET_ASIDE_RING + "20261006-000000")
    aside.write_bytes(ring)
    aside_made = _at(aside, dt.datetime(2026, 10, 6, 8, 0, tzinfo=utc))
    listed = [(c.kind, c.name, c.made, c.bytes, c.what, c.ring is not None)
              for c in copies.copies(keyed_config)]  # fmt: skip
    assert listed == [
        ("backup", stamped.name, dt.datetime(2026, 10, 1, 9, 30, tzinfo=utc),
         len(ring) + 7 + len(stamped_manifest), "a backup", True),
        ("backup", unstamped.name, unstamped_made,
         len(ring) + len(json.dumps({"files": {}})), "a backup", True),
        ("pre-upgrade", ringed.name, ringed_made, 100 + len(ring),
         "the database before migrating to revision 0009", True),
        ("pre-upgrade", ringless.name, ringless_made, 50,
         "the database before migrating to revision 0010", False),
        ("before-restore", replaced.name, replaced_made, len(ring) + 30,
         "what a restore replaced", True),
        ("keyring", aside.name, aside_made, len(ring),
         "a new keyring a re-encryption left unexplained, set aside", True),
    ]  # fmt: skip


def test_a_copy_says_how_it_opens_by_its_keyring(store, keyed_config, master_key):
    """S15.7: with this phrase and the data key the server holds (`current`), this phrase and
    an earlier data key (`phrase`), an earlier phrase (`previous`), or no readable keyring
    (`unknown`), which is when its manifest's time is unread too."""
    earlier_key = master.wrap(
        master_key, master.new_data_key(), master.now(), master.now(), store.keys.ring.previous
    )
    other = master.wrap(os.urandom(16), store.keys.data_key, master.now(), master.now(), ())
    assert copies.opens_with(_pre_upgrade(keyed_config, store, "0001", None), store.keys) == (
        "unknown"
    )
    assert copies.opens_with(
        _pre_upgrade(keyed_config, store, "0002", earlier_key), store.keys
    ) == ("phrase")
    assert copies.opens_with(_pre_upgrade(keyed_config, store, "0003", other), store.keys) == (
        "previous"
    )
    unread = keyed_config.backup_dir / "moolakata-20260102-000000"
    unread.mkdir(parents=True)
    (unread / "keyring").write_text("not a keyring")
    (unread / "manifest.json").write_text("{")
    c = copies.find(keyed_config, unread.name)
    assert c.ring is None and copies.opens_with(c, store.keys) == "unknown"
    assert c.made == dt.datetime.fromtimestamp(unread.stat().st_mtime, dt.UTC).replace(
        microsecond=0
    )


def test_a_copy_rewritten_under_a_new_key_takes_its_documents_and_keeps_its_manifest_true(
    store, keyed_config, master_key
):
    """S15.7.2, S15.6.8: a before-restore folder's document files are rewritten with it; a
    backup's manifest is signed again, even one whose database is gone; one whose manifest
    can't be read keeps it as it is; a set-aside keyring holds no database to rewrite."""
    old, new = store.keys.data_key, master.new_data_key()
    old_keys, new_keys = master.DataKeys.derive(old), master.DataKeys.derive(new)
    aside = keyed_config.data_dir / "before-restore-20260101-000000"
    (aside / "documents").mkdir(parents=True)
    shutil.copy2(keyed_config.keyring_path, aside / "keyring")
    files.write(aside / "documents" / "r.mkr", [b"ok"], old_keys.documents.public_key(), "r")
    no_db = _folder_copy(keyed_config, "moolakata-20261001-000000")  # a backup, its file gone
    (no_db / "manifest.json").write_text(json.dumps({"made": "2026-10-01T00:00:00+00:00"}))
    bad = keyed_config.backup_dir / "moolakata-20260102-000000"
    bad.mkdir()
    shutil.copy2(keyed_config.keyring_path, bad / "keyring")
    (bad / "manifest.json").write_text("{")
    ring = keyed_config.data_dir / (copies.SET_ASIDE_RING + "20260101-000000")
    shutil.copy2(keyed_config.keyring_path, ring)
    for name in (aside.name, no_db.name, bad.name, ring.name):
        copies.reencrypt_with(copies.find(keyed_config, name), old, new, master_key)
    from moolakata.store import reencrypt

    assert reencrypt.opens(aside / "documents" / "r.mkr", new_keys.documents, "r")
    for name in (aside.name, no_db.name, bad.name, ring.name):
        assert copies.find(keyed_config, name).ring.data_key_id == master.data_key_id(new)
    manifest = json.loads((no_db / "manifest.json").read_text())
    assert list(manifest["files"]) == ["keyring"]
    assert manifest["mac"] == maintenance.manifest_mac(manifest, new)
    assert (bad / "manifest.json").read_text() == "{"


def test_a_backup_rewritten_under_a_new_key_keeps_its_earlier_phrases_and_a_whole_manifest(
    store, keyed_config, master_key, tmp_path, monkeypatch
):
    """S15.7.2, S14.6: a backup's keyring, wrapped under this phrase, keeps the list of the
    phrases it was under before (S15.7.1); its manifest names each of its files' size and hash
    and the master key it is under, signed under the new data key, so it checks out whole. A
    documents folder found in it is no part of a backup, which is the database and its keyring
    only, and is left as it is."""
    # From a folder of the test's own: a database opened by a wrong path would be made in the
    # working directory, where an earlier one could make it fail or pass by chance.
    monkeypatch.chdir(tmp_path)
    old, new = store.keys.data_key, master.new_data_key()
    old_keys = master.DataKeys.derive(old)
    b = keyed_config.backup_dir / "moolakata-20261001-000000"
    b.mkdir(parents=True)
    earlier = master.Previous(master.key_id(os.urandom(16)), dt.datetime(2026, 9, 1, tzinfo=dt.UTC))
    master.write_keyring(b / "keyring", dataclasses.replace(store.keys.ring, previous=(earlier,)))
    _tiny(b / "moolakata.db", old_keys.sqlcipher_key)
    (b / "documents").mkdir()
    files.write(b / "documents" / "r.mkr", [b"ok"], old_keys.documents.public_key(), "r")
    document = (b / "documents" / "r.mkr").read_bytes()
    stale = {"bytes": 1, "sha256": "0" * 64}
    made = "2026-10-01T00:00:00+00:00"
    (b / "manifest.json").write_text(
        json.dumps({"made": made, "files": {"keyring": stale}, "masterKey": "mk-stale"})
    )
    copies.reencrypt_with(copies.find(keyed_config, b.name), old, new, master_key)
    ring = master.read_keyring(b / "keyring")
    assert ring.previous == (earlier,) and master.unwrap(master_key, ring) == new

    def entry(p) -> dict:
        return {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}

    manifest = json.loads((b / "manifest.json").read_text())
    assert manifest == {
        "made": made,
        "files": {"keyring": entry(b / "keyring"), "moolakata.db": entry(b / "moolakata.db")},
        "masterKey": master.fingerprint(master_key),
        "mac": maintenance.manifest_mac(manifest, new),
    }
    maintenance.check_backup(b, master_key)
    assert (b / "documents" / "r.mkr").read_bytes() == document


def test_a_copy_whose_database_a_stopped_run_rekeyed_only_takes_its_keyring(
    store, keyed_config, master_key
):
    """S15.7.2: a run stopped between a copy's database and its keyring is carried on: the
    database, already under the new data key, is left as it is and the copy takes its new
    keyring, nothing left beside it."""
    old, new = store.keys.data_key, master.new_data_key()
    new_keys = master.DataKeys.derive(new)
    older = keyed_config.data_dir / "pre-upgrade"
    db = older / "moolakata-before-0009-20261001-000000.db"
    _tiny(db, new_keys.sqlcipher_key)
    master.write_keyring(db.with_suffix(".keyring"), store.keys.ring)
    copies.reencrypt_with(copies.find(keyed_config, db.name), old, new, master_key)
    copy.verify(db, new_keys.sqlcipher_key)
    assert copies.find(keyed_config, db.name).ring.data_key_id == master.data_key_id(new)
    assert sorted(p.name for p in older.iterdir()) == [db.name, db.with_suffix(".keyring").name]


def test_a_copy_made_before_a_migration_without_its_keyring_is_removed(store, keyed_config):
    """S15.7: Settings removes a pre-upgrade copy whose keyring beside it is gone, as it
    lists it."""
    c = _pre_upgrade(keyed_config, store, "0009", None)
    copies.remove(c)
    assert copies.copies(keyed_config) == []
    assert list((keyed_config.data_dir / "pre-upgrade").iterdir()) == []


def test_forgetting_a_previous_key_drops_only_it_from_the_keyring(keyed_config, master_key):
    """S15.7.1.4: the keyring loses that one earlier phrase from its list and keeps everything
    else, so the phrase still opens it."""
    ring = master.read_keyring(keyed_config.keyring_path)
    at = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    gone = master.Previous(master.key_id(os.urandom(16)), at)
    kept = master.Previous(master.key_id(os.urandom(16)), at + dt.timedelta(days=1))
    master.write_keyring(
        keyed_config.keyring_path, dataclasses.replace(ring, previous=(gone, kept))
    )
    assert copies.forget_previous(keyed_config, master.fingerprint(gone.master_id))
    after = master.read_keyring(keyed_config.keyring_path)
    assert after == dataclasses.replace(ring, previous=(kept,))
    assert master.unwrap(master_key, after) == master.unwrap(master_key, ring)


def test_a_copy_is_written_into_a_private_folder_made_on_its_way(tmp_path):
    """S14.1.3, S14.2: an export makes the copy's folder in the data directory, 0700 whatever
    the process's umask (as `pre-upgrade/` is at the first migration's copy), and leaves the
    copy alone in it, 0600, opening under its key."""
    from moolakata.store.db import make_engine

    _tiny(tmp_path / "live.db", "k")
    engine = make_engine(tmp_path / "live.db", "k")
    dest = tmp_path / "pre-upgrade" / "moolakata-before-0009-20261001-000000.db"
    umask = os.umask(0o022)
    try:
        copy.export(engine, dest, "k")
    finally:
        os.umask(umask)
        engine.dispose()
    assert dest.parent.stat().st_mode & 0o777 == 0o700
    assert dest.stat().st_mode & 0o777 == 0o600
    assert list(dest.parent.iterdir()) == [dest]
    copy.verify(dest, "k")


def test_a_file_made_as_root_is_given_to_the_servers_account(tmp_path, monkeypatch):
    """S14.2: a command run as root leaves what it writes to the server's own account."""
    given = []
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: given.append((path, uid, gid)))
    copies.chown_to_server(tmp_path / "keyring.next")
    assert given == [(tmp_path / "keyring.next", 10001, 10001)]


def _journal(config, steps: dict, **more) -> None:
    from moolakata.store import reencrypt as journaled

    j = {"why": "settings", "scheduledAt": "2026-10-01T00:00:00+00:00", "by": None,
         "copies": {}, "steps": steps, **more}  # fmt: skip
    (config.data_dir / journaled.JOURNAL).write_text(json.dumps(j))


# ---------- opening, host events, backups and restores (S14.6, S15.4.7, S15.6.8) ----------


def test_a_database_that_fails_to_open_for_another_reason_refuses_the_start(
    keyed_config, master_key, monkeypatch
):
    """S15.4: a database that can't be opened at all says so by the kind of failure, never by
    what it holds."""

    class Engine:
        def connect(self):
            raise PermissionError("denied")

    monkeypatch.setattr(maintenance, "make_engine", lambda path, key: Engine())
    with pytest.raises(RefuseStart, match="cannot be opened: PermissionError"):
        maintenance.open_store(keyed_config, master_key)


def test_the_data_directory_is_made_private_with_the_folders_above_it(tmp_path, keyed_config):
    """S14.2: the data directory is 0700 whatever the umask, and taking its lock on a new
    server makes it with any folder above it that's missing."""
    config = dataclasses.replace(keyed_config, data_dir=tmp_path / "srv" / "moolakata" / "data")
    umask = os.umask(0o022)
    try:
        held = maintenance.lock_data_dir(config, "a test holds it")
    finally:
        os.umask(umask)
    held.close()
    assert os.stat(config.data_dir).st_mode & 0o777 == 0o700
    assert (config.data_dir / maintenance.LOCK_FILE).exists()


def test_opening_the_store_sets_a_looser_database_file_back_to_private(
    store, keyed_config, master_key
):
    """S14.2: the database is 0600 like the data directory's other files; one found looser (a
    restore's copy, an image's) is set back when the store opens."""
    store.db.dispose()
    os.chmod(keyed_config.db_path, 0o644)
    maintenance.open_store(keyed_config, master_key).db.dispose()
    assert os.stat(keyed_config.db_path).st_mode & 0o777 == 0o600


def test_a_backup_on_the_host_is_refused_while_a_reencryption_is_pending(keyed_config, master_key):
    """S15.4.7: with the server stopped the store opens read only, running nothing pending, so
    a re-encryption waiting refuses the backup and says how to finish it."""
    _journal(keyed_config, {})
    with pytest.raises(RefuseStart) as refused:
        maintenance.open_store(keyed_config, master_key, read_only=True)
    assert str(refused.value) == (
        "a re-encryption is pending: start and unlock the server so it finishes first"
    )


def test_a_reencryption_on_the_host_is_the_hosts_and_refuses_another_phrase(
    keyed_config, master_key
):
    """S15.7.2: words that aren't this server's phrase are refused as such, and a run started
    on the host is the host's in its journal, which its report and Activity carry on (Settings
    › Key Storage says why one ran). A database under neither key stops this one at the
    re-keying, so the journal is read while it is still pending, with no backup to make."""
    from moolakata.store import reencrypt as journaled

    _tiny(keyed_config.db_path, "x'" + "00" * 32 + "'")
    with pytest.raises(master.WrongPhrase) as refused:
        journaled.at_once(keyed_config, os.urandom(16), {}, "host")
    assert str(refused.value) == "those words are not this server's key"
    with pytest.raises(RefuseStart, match="opens under neither data key"):
        journaled.at_once(keyed_config, master_key, {}, "host")
    assert journaled.journal(keyed_config)["why"] == "host"


def test_a_reencryption_already_scheduled_runs_as_scheduled(store, keyed_config, master_key):
    """S15.7.2: on the host, a run already in the journal is carried out with its own choices;
    the ones given now don't replace them."""
    from moolakata.store import reencrypt as journaled

    b = _folder_copy(keyed_config, "moolakata-20261001-000000")
    _journal(keyed_config, {"backup": None}, copies={b.name: "delete"})
    again = reencrypted(keyed_config, store, master_key, {b.name: "leave"})
    assert journaled.report(keyed_config)["copies"][b.name] == "deleted"
    assert not b.exists()
    again.db.dispose()


def test_a_host_event_goes_to_the_queue_the_server_hasnt_taken(keyed_config, monkeypatch):
    """S15.7.4: a line is written to the file at the queue's name; a queue the server took
    while the line waited for the lock is left as taken, and the line starts a new one. Root's
    queue is given to the server's account, user and group."""
    real_stat, gone = os.stat, []
    queue = keyed_config.data_dir / maintenance.HOST_EVENTS
    taking = queue.with_name(queue.name + ".taking")

    def stat(path, *a, **k):
        if path == queue and not gone:  # the server takes the queue as the lock is granted
            gone.append(path)
            os.replace(queue, taking)
        return real_stat(path, *a, **k)

    given = []
    monkeypatch.setattr(os, "stat", stat)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: given.append((path, uid, gid)))
    maintenance.queue_host_event(keyed_config, "db.shell", {})
    monkeypatch.undo()
    assert gone == [queue] and given == [(queue, 10001, 10001)]
    assert taking.read_text() == ""
    assert [json.loads(line)["kind"] for line in queue.read_text().splitlines()] == ["db.shell"]
    assert maintenance.take_host_events(keyed_config) == []  # the taken queue goes first
    maintenance.host_events_taken(keyed_config)
    # A line that can't be read is passed over; the lines after it are still taken.
    with open(queue, "a") as f:
        f.write("not json\n")
    maintenance.queue_host_event(keyed_config, "db.backup", {})
    kinds = [e["kind"] for e in maintenance.take_host_events(keyed_config)]
    assert kinds == ["db.shell", "db.backup"]


def test_a_host_event_on_a_host_with_no_data_directory_makes_it_private(tmp_path, keyed_config):
    """S14.2: a host command that ends before anything else made the data directory (an
    unlock refused for want of a keyring) still queues its event, in a directory made 0700
    whatever the umask, with any folder above it that's missing."""
    config = dataclasses.replace(keyed_config, data_dir=tmp_path / "srv" / "moolakata" / "data")
    umask = os.umask(0o022)
    try:
        maintenance.queue_host_event(config, "key.unlock-refused", {})
    finally:
        os.umask(umask)
    assert os.stat(config.data_dir).st_mode & 0o777 == 0o700
    assert [e["kind"] for e in maintenance.take_host_events(config)] == ["key.unlock-refused"]


def _tiny_store(config, master_key) -> maintenance.Store:
    """A store on a small database under the data key, at the newest revision: backing it up
    takes no time, where a whole store's takes seconds."""
    from moolakata.store import migrate
    from moolakata.store.db import Database, connect, make_engine

    unlocked = master.unlock_keys(config, master_key)
    key = unlocked.keys.sqlcipher_key
    _tiny(config.db_path, key)
    conn = connect(config.db_path, key)
    conn.execute(f'CREATE TABLE "{migrate.VERSION_TABLE}" (version_num TEXT PRIMARY KEY)')
    conn.execute(f'INSERT INTO "{migrate.VERSION_TABLE}" VALUES (?)', (migrate.head(),))
    conn.close()
    return maintenance.Store(Database(make_engine(config.db_path, key)), unlocked)


def test_a_backup_is_a_private_folder_of_the_database_and_keyring_its_manifest_names(
    tmp_path, keyed_config, master_key
):
    """S14.6, S14.2: the first backup makes the backup directory, 0700 whatever the umask,
    with any folder above it that's missing; a backup is a 0700 folder of the database and a
    0600 keyring, with a manifest naming its format, when it was made, the server, the master
    key, the revision and each file's size and hash, signed under the data key."""
    from moolakata.store import migrate

    config = dataclasses.replace(keyed_config, backup_dir=tmp_path / "host" / "backups" / "mk")
    st = _tiny_store(config, master_key)
    umask = os.umask(0o022)
    try:
        path = maintenance.backup(config, st, dt.datetime(2026, 10, 1, 12, 30, 5, tzinfo=dt.UTC))
    finally:
        os.umask(umask)
        st.db.dispose()
    assert path == config.backup_dir / "moolakata-20261001-123005"
    assert maintenance.backups(config) == [path]
    modes = {p: os.stat(p).st_mode & 0o777 for p in (config.backup_dir, path, path / "keyring")}
    assert modes == {config.backup_dir: 0o700, path: 0o700, path / "keyring": 0o600}
    files = {
        name: {
            "bytes": (path / name).stat().st_size,
            "sha256": hashlib.sha256((path / name).read_bytes()).hexdigest(),
        }
        for name in ("keyring", "moolakata.db")
    }
    manifest = json.loads((path / "manifest.json").read_text())
    assert manifest == {
        "format": "moolakata-backup-1",
        "made": "2026-10-01T12:30:05+00:00",
        "server": "test",
        "masterKey": master.fingerprint(master_key),
        "revision": migrate.head(),
        "files": files,
        "mac": maintenance.manifest_mac(manifest, st.keys.data_key),
    }
    maintenance.check_backup(path, master_key)


def test_a_backup_cut_off_part_way_is_never_listed_and_the_next_one_clears_it(
    keyed_config, master_key, monkeypatch
):
    """S14.6: a backup stopped part-way (here by a full disk as its keyring is copied) is no
    backup: it is never listed, and the next backup removes what it left."""
    import errno

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    st = _tiny_store(keyed_config, master_key)
    made = dt.datetime(2026, 10, 1, tzinfo=dt.UTC)
    try:
        monkeypatch.setattr(shutil, "copy2", full)
        with pytest.raises(OSError, match="No space left on device"):
            maintenance.backup(keyed_config, st, made)
        monkeypatch.undo()
        assert len(list(keyed_config.backup_dir.iterdir())) == 1  # what it left
        assert maintenance.backups(keyed_config) == []
        path = maintenance.backup(keyed_config, st, made)
    finally:
        st.db.dispose()
    assert list(keyed_config.backup_dir.iterdir()) == [path]


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes any folder")
def test_a_copy_before_a_migration_cut_off_part_way_is_removed_with_a_backups(keyed_config):
    """S14.1.3, S14.6 (#824): a copy before a migration cut off part-way, like a backup, is
    removed at the next backup and at the start; a finished one and its keyring stay."""
    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir(parents=True)
    part = older / "moolakata-before-0085-20261001-000000.db.part"
    part.write_bytes(b"part of a database")
    kept = [older / "moolakata-before-0084-20260901-000000.db", older / "notes.db.part"]
    for p in kept:
        p.write_bytes(b"kept")
    maintenance.clear_parts(keyed_config)
    assert sorted(older.iterdir()) == sorted(kept)


def test_a_cut_off_backup_that_cant_be_removed_stops_nothing(keyed_config, caplog):
    """S14.6 (#845): what a cut-off backup left, when the server's account can't remove it (a
    `db backup` run as root left it), doesn't stop the server's start or the next backup,
    which clear such leftovers first and try it again each time; it is still never listed,
    and the log says it was left, and where."""
    part = keyed_config.backup_dir / "moolakata-20261001-000000.part"
    part.mkdir(parents=True)
    (part / "moolakata.db").write_bytes(b"part of a database")
    part.chmod(0o500)
    try:
        with caplog.at_level(logging.INFO, logger="moolakata.store"):
            maintenance.clear_parts(keyed_config)
        assert maintenance.backups(keyed_config) == []
    finally:
        part.chmod(0o700)
    assert (part / "moolakata.db").exists()  # it really couldn't be removed
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", f"{part}, cut off part-way, could not be removed: left as it is")
    ]
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="moolakata.store"):
        maintenance.clear_parts(keyed_config)  # tried again, and removed now it can be
    assert not part.exists()
    assert [r.getMessage() for r in caplog.records] == [f"{part.name}, cut off part-way, removed"]


def test_a_cut_off_backup_and_a_cut_off_copy_before_a_migration_go_together(keyed_config):
    """S14.1.3, S14.6: one clearing removes what a cut-off backup and a cut-off copy before a
    migration left, side by side."""
    part = keyed_config.backup_dir / "moolakata-20261001-000000.part"
    part.mkdir(parents=True)
    (part / "moolakata.db").write_bytes(b"part of a database")
    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir()
    (older / "moolakata-before-0085-20261001-000000.db.part").write_bytes(b"part of one")
    maintenance.clear_parts(keyed_config)
    assert list(keyed_config.backup_dir.iterdir()) == list(older.iterdir()) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root removes any file")
def test_a_cut_off_copy_before_a_migration_that_cant_be_removed_stops_nothing(keyed_config, caplog):
    """S14.6 (#845): a cut-off copy before a migration the server's account can't remove
    stops nothing either: it is left, and the log warns of it."""
    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir()
    part = older / "moolakata-before-0085-20261001-000000.db.part"
    part.write_bytes(b"part of a database")
    older.chmod(0o500)
    try:
        with caplog.at_level(logging.INFO, logger="moolakata.store"):
            maintenance.clear_parts(keyed_config)
    finally:
        older.chmod(0o700)
    assert part.exists()
    assert [r.levelname for r in caplog.records] == ["WARNING"]


def test_only_a_finished_backups_folder_is_a_backup(keyed_config):
    """S14.6: the backups are the folders named as one: not a cut-off backup's `.part`
    folder, a folder of another name, or a file of a backup's name."""
    done = _folder_copy(keyed_config, "moolakata-20261001-000000")
    (keyed_config.backup_dir / "moolakata-20261002-000000.part").mkdir()
    (keyed_config.backup_dir / "photos").mkdir()
    (keyed_config.backup_dir / "moolakata-20261003-000000").write_text("")
    assert maintenance.backups(keyed_config) == [done]


def test_a_manifests_code_is_the_same_in_every_release():
    """S14.6, S15.6.8: a backup an earlier release made is checked and restored by a later
    one, so its manifest's code is fixed: HMAC-SHA256 under HKDF-SHA256 of the data key,
    labeled `moolakata backup manifest`, over the manifest less its code as JSON with its
    keys sorted, whatever order the manifest holds them in."""
    manifest = {
        "mac": "an earlier code, left out",
        "server": "home",
        "format": "moolakata-backup-1",
        "files": {"moolakata.db": {"sha256": "ab", "bytes": 2}, "keyring": {"sha256": "cd"}},
    }
    assert maintenance.manifest_mac(manifest, bytes(range(32))) == (
        "eb8d331589ef2a2b29e4b868f07e1cd2cf8f7da65ef2ca66b69cf340c8b1bec9"
    )


def test_a_backups_time_comes_from_its_manifest(keyed_config):
    """S14.6: a copy with no manifest has no time of its own; a manifest that doesn't say
    when, or a backup named with no time, is refused."""
    assert maintenance.made_of(keyed_config.data_dir) is None
    b = _folder_copy(keyed_config, "moolakata-20261001-000000")
    manifest = {"made": "2026-10-01T00:00:00+00:00", "files": {}}
    (b / "manifest.json").write_text(json.dumps({k: v for k, v in manifest.items() if k != "made"}))
    with pytest.raises(RefuseStart, match="manifest does not say when it was made"):
        maintenance.made_of(b)
    (b / "manifest.json").write_text(json.dumps(manifest))
    renamed = b.with_name("moolakata-latest")
    b.rename(renamed)
    with pytest.raises(RefuseStart) as refused:
        maintenance.made_of(renamed)
    assert str(refused.value) == (
        "moolakata-latest was made 2026-10-01 00:00:00 UTC, not when its name says: it was renamed"
    )
    # A folder not named as a backup (one a restore set aside) goes by its manifest alone.
    aside = renamed.rename(keyed_config.data_dir / "before-restore-20261001-000000")
    assert maintenance.made_of(aside).isoformat() == "2026-10-01T00:00:00+00:00"


def test_verifying_with_no_backup_says_there_is_none(keyed_config, master_key):
    with pytest.raises(RefuseStart, match="there is no backup in"):
        maintenance.verify_backup(keyed_config, master_key)


def test_an_interrupted_restore_carries_on_from_its_journal(store, keyed_config, master_key):
    """S15.6.8: a restore that stopped after copying in is finished by the next, into the same
    before-restore folder."""
    store.db.dispose()
    b = _folder_copy(keyed_config, "moolakata-20261001-000000")
    aside = keyed_config.data_dir / "before-restore-20261001-000000"
    aside.mkdir()
    (keyed_config.data_dir / maintenance.RESTORE_JOURNAL).write_text(
        json.dumps({"aside": aside.name, "source": b.name})
    )
    assert maintenance.restore(keyed_config, b, master_key) == aside
    assert not (keyed_config.data_dir / maintenance.RESTORE_JOURNAL).exists()
    restored = json.loads((keyed_config.data_dir / maintenance.RESTORED_MARK).read_text())
    assert restored["source"] == b.name


def test_a_pre_upgrade_copy_under_another_phrase_is_refused_by_name(store, keyed_config):
    """S15.6.8: a copy made before a migration opens with the phrase of its day, or not at all."""
    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir()
    db = older / "moolakata-before-0009-t.db"
    _tiny(db, store.keys.keys.sqlcipher_key)
    shutil.copy2(keyed_config.keyring_path, db.with_suffix(".keyring"))
    store.db.dispose()
    with pytest.raises(RefuseStart, match=f"{db.name} does not open with that phrase"):
        maintenance.restore(keyed_config, db, os.urandom(16))


def test_a_restore_onto_a_folder_with_no_keyring_asks_nothing(store, keyed_config, master_key):
    """S15.6.8: with no keyring in place there is no phrase it replaces, so nothing to ask."""
    b = maintenance.backup(keyed_config, store)
    store.db.dispose()
    keyed_config.keyring_path.unlink()
    aside = maintenance.restore(keyed_config, b, master_key, confirm=lambda q: pytest.fail(q))
    assert keyed_config.keyring_path.exists() and not (aside / "keyring").exists()


def _sealed(config, keys: master.DataKeys, name: str) -> None:
    config.documents_dir.mkdir(parents=True, exist_ok=True)
    files.write(config.documents_dir / f"{name}.mkr", [b"a document"], keys.documents.public_key(),
                name)  # fmt: skip


def test_documents_under_another_key_with_no_replaced_keyring_are_set_aside(
    keyed_config, master_key
):
    """S15.6.8: document files the restored key doesn't open, with no keyring replaced to open
    them with, are set aside rather than lost."""
    from moolakata.store import reencrypt

    _sealed(keyed_config, master.DataKeys.derive(master.new_data_key()), "lost")
    aside = keyed_config.data_dir / "before-restore-20261001-000000"
    aside.mkdir()
    assert maintenance._rewrap_restored(keyed_config, aside, master_key, None) == ["lost.mkr"]
    assert (keyed_config.data_dir / reencrypt.SET_ASIDE / "lost.mkr").exists()


def test_documents_under_a_replaced_keyring_of_another_phrase_take_that_phrase(
    keyed_config, master_key
):
    """S15.6.8: the replaced keyring's phrase is asked for by its fingerprint; without a way to
    ask, or with a phrase that doesn't open it, the restore stops and says so."""
    from moolakata.store import reencrypt

    other, data = os.urandom(16), master.new_data_key()
    _sealed(keyed_config, master.DataKeys.derive(data), "kept")
    aside = keyed_config.data_dir / "before-restore-20261001-000000"
    aside.mkdir()
    master.write_keyring(
        aside / "keyring", master.wrap(other, data, master.now(), master.now(), ())
    )
    with pytest.raises(RefuseStart, match="its phrase is needed to re-wrap them"):
        maintenance._rewrap_restored(keyed_config, aside, master_key, None)
    with pytest.raises(RefuseStart, match="that phrase does not open the replaced keyring"):
        maintenance._rewrap_restored(keyed_config, aside, master_key, lambda q: os.urandom(16))
    asked = []
    assert (
        maintenance._rewrap_restored(
            keyed_config, aside, master_key, lambda q: asked.append(q) or other
        )
        == []
    )
    assert asked == [f"the replaced keyring's phrase ({master.fingerprint(other)}): "]
    target = master.DataKeys.derive(master.unlock_keys(keyed_config, master_key).data_key)
    assert reencrypt.opens(keyed_config.documents_dir / "kept.mkr", target.documents, "kept")


def test_documents_the_restored_key_opens_need_no_other_phrase(keyed_config, master_key):
    """S15.6.8: document files already under the restored data key are left as they are, with
    nothing asked, even where the keyring the restore replaced is under another phrase."""
    target = master.unlock_keys(keyed_config, master_key)
    _sealed(keyed_config, target.keys, "kept")
    before = (keyed_config.documents_dir / "kept.mkr").read_bytes()
    aside = keyed_config.data_dir / "before-restore-20261001-000000"
    aside.mkdir()
    ring = master.wrap(os.urandom(16), master.new_data_key(), master.now(), master.now(), ())
    master.write_keyring(aside / "keyring", ring)
    assert maintenance._rewrap_restored(keyed_config, aside, master_key, None) == []
    assert (keyed_config.documents_dir / "kept.mkr").read_bytes() == before


def test_a_restore_puts_back_the_backup_it_names_and_sets_aside_a_private_folder(
    tmp_path, keyed_config, master_key
):
    """S15.6.8, S14.2: `db restore` checks and puts back the backup it is given, wherever the
    host keeps it and whatever it is named (a folder is a backup, only a `.db` file a
    pre-upgrade copy); what it replaces goes into a 0700 folder named for the restore's time,
    the restored database and keyring are 0600, and the next unlock is left what it needs."""
    st = _tiny_store(keyed_config, master_key)
    try:
        b = maintenance.backup(keyed_config, st, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    finally:
        st.db.dispose()
    kept = tmp_path / "usb" / "kept.db"  # the host's own copy, none left in the backup folder
    kept.parent.mkdir()
    shutil.move(b, kept)
    umask = os.umask(0o022)
    try:
        aside = maintenance.restore(
            keyed_config, kept, master_key, dt.datetime(2026, 10, 2, 8, 15, 30, tzinfo=dt.UTC)
        )
    finally:
        os.umask(umask)
    assert aside == keyed_config.data_dir / "before-restore-20261002-081530"
    assert sorted(p.name for p in aside.iterdir()) == ["keyring", "moolakata.db"]
    modes = {
        p: os.stat(p).st_mode & 0o777
        for p in (aside, keyed_config.db_path, keyed_config.keyring_path)
    }
    assert modes == {aside: 0o700, keyed_config.db_path: 0o600, keyed_config.keyring_path: 0o600}
    assert json.loads((keyed_config.data_dir / maintenance.RESTORED_MARK).read_text()) == {
        "aside": aside.name,
        "source": "kept.db",
        "documentsSetAside": [],
        "at": "2026-10-02T08:15:30+00:00",
    }
    assert not (keyed_config.data_dir / maintenance.RESTORE_JOURNAL).exists()


def test_a_restore_stopped_at_the_documents_is_finished_by_the_next_with_the_phrase_asked(
    keyed_config, master_key
):
    """S15.6.8: a restore that stops after copying in (here at documents under the replaced
    keyring's other phrase, with no way to ask it) keeps a journal naming its folder and
    source; the next restore finishes it into that folder, asking for the phrase."""
    from moolakata.store import reencrypt

    st = _tiny_store(keyed_config, master_key)
    try:
        b = maintenance.backup(keyed_config, st, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    finally:
        st.db.dispose()
    other, data = os.urandom(16), master.new_data_key()
    master.write_keyring(
        keyed_config.keyring_path, master.wrap(other, data, master.now(), master.now(), ())
    )
    _sealed(keyed_config, master.DataKeys.derive(data), "kept")
    now = dt.datetime(2026, 10, 2, tzinfo=dt.UTC)
    with pytest.raises(RefuseStart, match="its phrase is needed to re-wrap them"):
        maintenance.restore(keyed_config, b, master_key, now, confirm=lambda q: True)
    journal = keyed_config.data_dir / maintenance.RESTORE_JOURNAL
    aside = keyed_config.data_dir / "before-restore-20261002-000000"
    assert json.loads(journal.read_text()) == {"aside": aside.name, "source": b.name}
    assert maintenance.restore(keyed_config, b, master_key, now, ask=lambda q: other) == aside
    assert not journal.exists()
    target = master.DataKeys.derive(master.unlock_keys(keyed_config, master_key).data_key)
    assert reencrypt.opens(keyed_config.documents_dir / "kept.mkr", target.documents, "kept")


def test_a_restore_of_what_is_neither_a_backup_nor_a_copy_is_refused_by_its_path(
    tmp_path, keyed_config, master_key
):
    """S15.6.8 (#847): `db restore` takes a backup folder or a pre-upgrade copy's `.db`; any
    other path (a keyring, a manifest, nothing at all) is refused naming it, and nothing is
    moved aside."""
    ring = tmp_path / "keyring"
    ring.write_text("a keyring")
    for path in (ring, tmp_path / "gone"):
        with pytest.raises(RefuseStart) as e:
            maintenance.restore(keyed_config, path, master_key)
        assert str(e.value) == (f"{path} is not a backup folder or a pre-upgrade copy's .db file")
    assert not list(keyed_config.data_dir.glob("before-restore-*"))


def test_a_restore_refused_says_why_in_full(keyed_config, master_key):
    """S15.6.8: the words `db restore` prints when it refuses: the server still running, a
    backup from a newer release, and the current phrase kept when its question is declined."""
    st = _tiny_store(keyed_config, master_key)
    try:
        b = maintenance.backup(keyed_config, st, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    finally:
        st.db.dispose()
    held = maintenance.lock_data_dir(keyed_config, "a test holds it")
    try:
        with pytest.raises(RefuseStart) as refused:
            maintenance.restore(keyed_config, b, master_key)
    finally:
        held.close()
    assert str(refused.value) == (
        f"{keyed_config.data_dir} is in use by a running server; stop the server before restoring"
    )
    manifest = json.loads((b / "manifest.json").read_text())
    newer = {**manifest, "revision": "9999"}
    maintenance.write_manifest(b / "manifest.json", newer, st.keys.data_key)
    with pytest.raises(RefuseStart) as refused:
        maintenance.restore(keyed_config, b, master_key)
    assert str(refused.value) == (
        f"{b.name} is at revision 9999, from a newer release than this one; restore it with "
        "that release or a later one"
    )
    maintenance.write_manifest(b / "manifest.json", manifest, st.keys.data_key)
    other = os.urandom(16)
    master.write_keyring(
        keyed_config.keyring_path,
        master.wrap(other, master.new_data_key(), master.now(), master.now(), ()),
    )
    with pytest.raises(RefuseStart) as refused:
        maintenance.restore(keyed_config, b, master_key, confirm=lambda q: False)
    assert str(refused.value) == "nothing was restored: the current phrase stays"


def test_a_backup_whose_manifest_has_no_code_is_not_its_own(keyed_config, master_key):
    """S14.6: a manifest with its code taken out is refused like one rewritten."""
    st = _tiny_store(keyed_config, master_key)
    try:
        b = maintenance.backup(keyed_config, st, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    finally:
        st.db.dispose()
    manifest = json.loads((b / "manifest.json").read_text())
    del manifest["mac"]
    (b / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(RuntimeError) as refused:
        maintenance.check_backup(b, master_key)
    assert str(refused.value) == f"the manifest of {b.name} is not the one its backup wrote"


def test_the_maintenance_shell_runs_each_statement_and_shows_its_rows(
    store, keyed_config, master_key, monkeypatch, capsys
):
    """S14.7: the shell first names the database and the master key it opened, and how to end;
    a statement ends at its semicolon, over as many lines as it takes, each line after its
    first prompted as going on; a failing one says why and the shell goes on; Ctrl-D ends
    it."""
    store.db.dispose()
    lines = iter(["SELECT 1 AS one,", "NULL AS none;", "CREATE TEMP TABLE t (x);",
                  "SELECT * FROM nothing_here;"])  # fmt: skip
    prompts = []

    def typed(prompt):
        prompts.append(prompt)
        try:
            return next(lines)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", typed)
    assert maintenance.shell(keyed_config, master_key) == 0
    out = capsys.readouterr().out.splitlines()
    opened = f"{keyed_config.db_path} ({master.fingerprint(master.key_id(master_key))})"
    assert out == [f"{opened}. End with Ctrl-D.", "one | none", "1 | ",
                   "error: no such table: nothing_here", ""]  # fmt: skip
    assert prompts == ["sql> ", "...> ", "sql> ", "sql> ", "sql> "]


def test_the_maintenance_shell_refuses_a_wrong_phrase_or_a_database_it_cant_open(
    store, keyed_config, master_key
):
    store.db.dispose()
    with pytest.raises(RefuseStart, match="the data key was wrapped by"):
        maintenance.shell(keyed_config, os.urandom(16))
    keyed_config.db_path.write_bytes(b"not a database at all" * 100)
    with pytest.raises(RefuseStart, match="does not open with this key"):
        maintenance.shell(keyed_config, master_key)


def test_a_rotation_says_what_each_copy_will_meet(store, keyed_config, master_key):
    """S15.7.1: a copy whose keyring can't be read is left, and one under an earlier phrase
    needs that phrase; a set-aside keyring is only ever left."""
    unread = keyed_config.backup_dir / "moolakata-20260102-000000"
    unread.mkdir(parents=True)
    (unread / "keyring").write_text("not a keyring")
    other = os.urandom(16)
    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir()
    db = older / "moolakata-before-0009-t.db"
    _tiny(db, store.keys.keys.sqlcipher_key)
    ring = master.wrap(other, store.keys.data_key, master.now(), master.now(), ())
    master.write_keyring(db.with_suffix(".keyring"), ring)
    aside_ring = keyed_config.data_dir / (copies.SET_ASIDE_RING + "20260101-000000")
    shutil.copy2(keyed_config.keyring_path, aside_ring)
    store2, outcomes = maintenance.rotate_running(keyed_config, store, os.urandom(16))
    assert outcomes == {
        unread.name: "left: its keyring cannot be read",
        db.name: f"left: needs the phrase of {master.fingerprint(other)}",
        aside_ring.name: "left",
    }
    store2.db.dispose()


def test_a_rotation_keeps_the_running_servers_data_keys_under_the_new_keyring(store, keyed_config):
    """S15.7.1, S15.7.2: a rotation in the running server records who asked for it in the
    journal, and the server goes on holding the same data keys, now under the keyring wrapped
    by the new phrase, until the restart re-encrypts. A second rotation before then is refused,
    in words an admin reads in Settings › Key Storage."""
    from moolakata.store import reencrypt

    new_key = os.urandom(16)
    store2, _ = maintenance.rotate_running(keyed_config, store, new_key, by="usr_admin")
    assert reencrypt.journal(keyed_config)["by"] == "usr_admin"
    held = store2.keys
    assert held.master_id == master.key_id(new_key)
    assert held.ring == master.read_keyring(keyed_config.keyring_path)
    assert held.keys is store.keys.keys and held.data_key == store.keys.data_key
    with pytest.raises(RefuseStart) as refused:
        maintenance.rotate_running(keyed_config, store2, os.urandom(16))
    assert str(refused.value) == "a re-encryption is pending: it finishes at the next unlock"


# ---------- the re-encryption's journal (S15.7.2) ----------


def test_a_journal_that_cant_be_read_refuses_the_start(keyed_config):
    from moolakata.store import reencrypt as journaled

    (keyed_config.data_dir / journaled.JOURNAL).write_text("{")
    with pytest.raises(RefuseStart, match="cannot be read: set it aside and start again"):
        journaled.journal(keyed_config)
    _journal(keyed_config, {})
    assert journaled.started_at(keyed_config).isoformat() == "2026-10-01T00:00:00+00:00"
    (keyed_config.data_dir / journaled.JOURNAL).write_text(json.dumps({"steps": {}}))
    assert journaled.started_at(keyed_config) is None
    (keyed_config.data_dir / journaled.JOURNAL).unlink()
    assert journaled.started_at(keyed_config) is None


def test_a_run_that_lost_its_old_keyring_or_its_new_one_stops_and_names_the_backup(
    store, keyed_config, master_key
):
    """S15.7.2: a keyring already under the journal's new data key needs `keyring.old` to go on;
    a journal that names a new data key whose keyring is gone never makes another."""
    from moolakata.store import reencrypt as journaled

    store.db.dispose()
    ring = master.read_keyring(keyed_config.keyring_path)
    _journal(keyed_config, {"backup": "moolakata-20261001-000000", "next": ring.data_key_id})
    with pytest.raises(RefuseStart, match=r"keyring.old is missing: set reencrypt.json aside and "
                       "restore the backup moolakata-20261001-000000"):  # fmt: skip
        journaled.run(keyed_config, master_key)
    _journal(keyed_config, {"backup": None, "next": "dk-another"})
    with pytest.raises(RefuseStart, match=r"new keyring keyring.next is missing.*made before it"):
        journaled.run(keyed_config, master_key)


def test_a_run_given_another_phrase_is_refused(store, keyed_config, master_key):
    from moolakata.store import reencrypt as journaled

    store.db.dispose()
    journaled.schedule(keyed_config, {}, None, "settings")
    with pytest.raises(master.WrongPhrase, match="not this server's key"):
        journaled.run(keyed_config, os.urandom(16))
    assert journaled.pending(keyed_config)


def test_a_pending_runs_old_keyring_stays_and_its_phrase_carries_it(keyed_config, master_key):
    """S15.7.2: `keyring.old` stays while a run is pending; a `keyring.next` under this phrase
    lets it carry the run."""
    from moolakata.store import reencrypt as journaled

    journaled.schedule(keyed_config, {}, None, "settings")
    old = keyed_config.data_dir / journaled.OLD
    shutil.copy2(keyed_config.keyring_path, old)
    journaled.tidy(keyed_config)
    assert old.exists()
    shutil.copy2(keyed_config.keyring_path, journaled.next_keyring(keyed_config))
    journaled.check_phrase(keyed_config, master_key)


def test_a_new_server_with_no_database_only_changes_its_key(keyed_config, master_key):
    """S15.7.2: before the welcome made the database there is nothing to back up or rewrite."""
    from moolakata.store import reencrypt as journaled

    before = master.read_keyring(keyed_config.keyring_path).data_key_id
    done = journaled.at_once(keyed_config, master_key, {}, "host")
    assert done["backup"] is None and done["secretsSetAside"] == []
    assert master.read_keyring(keyed_config.keyring_path).data_key_id != before


def test_a_database_under_neither_key_stops_the_run(store, keyed_config, master_key, monkeypatch):
    """S15.7.2: a database already re-keyed takes no backup; one that opens under neither
    key stops the run and says so."""
    from moolakata.store import reencrypt as journaled

    store.db.dispose()
    journaled.schedule(keyed_config, {}, None, "settings")
    monkeypatch.setattr(journaled, "_opens_db", lambda config, key: False)
    with pytest.raises(RefuseStart, match="opens under neither data key"):
        journaled.run(keyed_config, master_key)
    assert journaled.journal(keyed_config)["steps"]["backup"] is None


def test_a_rotation_whose_keyring_kept_the_old_phrase_says_so(store, keyed_config, master_key):
    """S15.7.2: the run re-encrypts under the phrase given, and its report says the rotation
    didn't finish."""
    from moolakata.store import reencrypt as journaled

    store.db.dispose()
    _journal(keyed_config, {"backup": None}, why="rotation", to=master.key_id(os.urandom(16)))
    done = journaled.at_once(keyed_config, master_key, {}, "rotation")
    assert done["rotationUnfinished"] == master.fingerprint(master_key)


def test_each_copy_is_rewritten_left_or_named_by_what_its_keyring_holds(
    store, keyed_config, master_key
):
    """S15.7.2: a copy under this phrase with an earlier data key is rewritten; one under
    another phrase, or with a keyring that can't be read, is left and says why."""
    from moolakata.store import reencrypt as journaled

    older = keyed_config.data_dir / "pre-upgrade"
    older.mkdir()
    earlier, other = master.new_data_key(), os.urandom(16)
    made = {}
    for name, ring in (
        ("0001", master.wrap(master_key, earlier, master.now(), master.now(), ())),
        ("0002", master.wrap(other, earlier, master.now(), master.now(), ())),
    ):
        db = older / f"moolakata-before-{name}-t.db"
        _tiny(db, master.DataKeys.derive(earlier).sqlcipher_key)
        master.write_keyring(db.with_suffix(".keyring"), ring)
        made[name] = db.name
    unread = keyed_config.backup_dir / "moolakata-20260102-000000"
    unread.mkdir(parents=True)
    (unread / "keyring").write_text("not a keyring")
    choices = {made["0001"]: "reencrypt", made["0002"]: "reencrypt", unread.name: "reencrypt"}
    store.db.dispose()
    _journal(keyed_config, {"backup": None}, copies=choices)
    done = journaled.at_once(keyed_config, master_key, choices, "host")
    assert {k: done["copies"][k] for k in choices} == {
        made["0001"]: "re-encrypted",
        made["0002"]: f"left: needs the phrase of {master.fingerprint(other)}",
        unread.name: "left: its keyring cannot be read",
    }


@pytest.mark.parametrize("stopped_after", ["next", "rekeyed", "documents", "keyring"])
def test_a_copy_set_aside_mid_reencryption_still_opens_after_the_next_one(
    tmp_path, keyed_config, master_key, monkeypatch, stopped_after
):
    """S15.7.2, S15.6.8 (#841 item 2, #844): a restore while a re-encryption was pending sets
    the run's files aside with what it replaces, at whichever step the run stopped: its new
    data key made, the database re-keyed under it, the document files re-wrapped, or the
    keyring put in place. The folder's keyring is the one its database is under, the document
    files come back under the restored key from the key they were under, and a later
    re-encryption leaves the copy opening with this phrase under the key its keyring holds."""
    from moolakata.store import copy as copies_db
    from moolakata.store import reencrypt as journaled
    from moolakata.store.tables.core import Secret

    monkeypatch.chdir(tmp_path)
    st = _tiny_store(keyed_config, master_key)
    Secret.create(st.db.engine)
    try:
        b = maintenance.backup(keyed_config, st, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    finally:
        st.db.dispose()
    old_ring = master.read_keyring(keyed_config.keyring_path)
    old = st.keys.keys
    new_key = master.new_data_key()
    new = master.DataKeys.derive(new_key)
    new_ring = master.wrap(
        master_key, new_key, old_ring.master_created, master.now(), old_ring.previous
    )
    steps = {"backup": b.name, "next": new_ring.data_key_id}
    order = ["rekeyed", "documents", "keyring"]
    for step in order[: order.index(stopped_after) + 1] if stopped_after != "next" else []:
        steps[step] = [] if step == "documents" else True
    steps.setdefault("secrets", []) if "rekeyed" in steps else None
    if "rekeyed" in steps:
        copies_db.rekey(keyed_config.db_path, old.sqlcipher_key, new.sqlcipher_key)
    keyed_config.documents_dir.mkdir(parents=True)
    _document(keyed_config.documents_dir, new if "documents" in steps else old, "r1")
    nxt = journaled.next_keyring(keyed_config)
    if "keyring" in steps:
        master.write_keyring(keyed_config.data_dir / journaled.OLD, old_ring)
        master.write_keyring(keyed_config.keyring_path, new_ring)
    else:
        master.write_keyring(nxt, new_ring)
    _journal(keyed_config, steps)

    aside = maintenance.restore(
        keyed_config, b, master_key, dt.datetime(2026, 10, 2, 8, 15, 30, tzinfo=dt.UTC)
    )
    held = master.unwrap(master_key, master.read_keyring(aside / "keyring"))
    under = new_key if "rekeyed" in steps else st.keys.data_key
    assert held == under
    copy.verify(aside / "moolakata.db", master.DataKeys.derive(held).sqlcipher_key)
    (listed,) = [c for c in copies.copies(keyed_config) if c.name == aside.name]
    assert listed.ring.data_key_id == master.data_key_id(under)
    assert journaled.opens(keyed_config.documents_dir / "r1.mkr", old.documents, "r1")

    done = journaled.at_once(keyed_config, master_key, {}, "host")
    # Under the restored data key, the one replaced now, it is rewritten; under the pending
    # run's, another, it is left (a copy the choices don't name).
    assert done["copies"][aside.name] == ("left" if "rekeyed" in steps else "re-encrypted")
    held = master.unwrap(master_key, master.read_keyring(aside / "keyring"))
    copy.verify(aside / "moolakata.db", master.DataKeys.derive(held).sqlcipher_key)


def test_documents_a_run_left_past_its_rekeying_come_back_from_the_key_they_are_under(
    tmp_path, keyed_config, master_key, monkeypatch
):
    """S15.6.8, S15.7.2 (#844): a backup from before an earlier re-encryption, restored while
    a later one was pending past re-keying the database but before re-wrapping the document
    files. The files are under the key that run's keyring was replacing, which the folder set
    aside keeps as `keyring.old` (its `keyring` now the one its database is under), and they
    come back from that key under the restored one."""
    from moolakata.store import copy as copies_db
    from moolakata.store import reencrypt as journaled

    monkeypatch.chdir(tmp_path)
    st = _tiny_store(keyed_config, master_key)
    try:
        b = maintenance.backup(keyed_config, st, dt.datetime(2026, 10, 1, tzinfo=dt.UTC))
    finally:
        st.db.dispose()
    restored = st.keys.keys
    ring = master.read_keyring(keyed_config.keyring_path)
    rings, keys = [], [restored]
    for _ in range(2):
        raw = master.new_data_key()
        rings.append(master.wrap(master_key, raw, ring.master_created, master.now(), ()))
        keys.append(master.DataKeys.derive(raw))
        copies_db.rekey(keyed_config.db_path, keys[-2].sqlcipher_key, keys[-1].sqlcipher_key)
    # The earlier run finished: its keyring in place, the document under its key. The later
    # one stopped once the database was re-keyed: its new keyring is still keyring.next.
    master.write_keyring(keyed_config.keyring_path, rings[0])
    master.write_keyring(journaled.next_keyring(keyed_config), rings[1])
    keyed_config.documents_dir.mkdir(parents=True)
    _document(keyed_config.documents_dir, keys[1], "r1")
    _journal(
        keyed_config,
        {"backup": None, "next": rings[1].data_key_id, "rekeyed": True, "secrets": []},
    )

    aside = maintenance.restore(
        keyed_config, b, master_key, dt.datetime(2026, 10, 2, 8, 15, 30, tzinfo=dt.UTC)
    )
    assert [master.read_keyring(aside / n).data_key_id for n in ("keyring", "keyring.old")] == [
        r.data_key_id for r in reversed(rings)
    ]
    assert journaled.opens(keyed_config.documents_dir / "r1.mkr", restored.documents, "r1")
    assert maintenance.after_restore(keyed_config)["documentsSetAside"] == []


@pytest.mark.parametrize(
    ("steps", "files", "after"),
    [
        # Re-keyed, its keyring not yet in place: the folder takes keyring.next as its keyring
        # and keeps the one it replaces as keyring.old ...
        ({"rekeyed": True}, ("keyring", "keyring.next"),
         {"keyring": "keyring.next", "keyring.old": "keyring"}),
        # ... or keeps a keyring.old already there, as the run's own keyring step does.
        ({"rekeyed": True}, ("keyring", "keyring.next", "keyring.old"),
         {"keyring": "keyring.next", "keyring.old": "keyring.old"}),
        # Its keyring in place: a keyring.next beside it is not what its database is under.
        ({"rekeyed": True, "keyring": True}, ("keyring", "keyring.next"),
         {"keyring": "keyring", "keyring.next": "keyring.next"}),
        # No keyring.next to take: nothing moves.
        ({"rekeyed": True}, ("keyring",), {"keyring": "keyring"}),
        # A journal whose steps are no record is no run pending.
        (["rekeyed"], ("keyring", "keyring.next"),
         {"keyring": "keyring", "keyring.next": "keyring.next"}),
    ],
    ids=["takes-next", "keeps-old", "keyring-in-place", "no-next", "not-a-journal"],
)  # fmt: skip
def test_a_folder_set_aside_takes_keyring_next_only_while_its_database_is_under_it_alone(
    tmp_path, steps, files, after
):
    """S15.6.8, S15.7.2 (#844): what a restore sets aside takes the pending run's
    `keyring.next` as its keyring only when the run had re-keyed the database and not yet put
    that keyring in place. Each file here holds its own name, so where it went shows."""
    aside = tmp_path / "before-restore-20261001-000000"
    aside.mkdir()
    for name in files:
        (aside / name).write_text(name)
    (aside / "reencrypt.json").write_text(json.dumps({"steps": steps}))
    maintenance._keyring_its_database_is_under(aside)
    held = {p.name: p.read_text() for p in aside.iterdir() if p.name != "reencrypt.json"}
    assert held == after


def test_opening_the_store_moves_the_progress_it_is_given_through_a_pending_run(
    keyed_config, master_key, migrated
):
    """S15.7.2: the store's opening carries a pending re-encryption to its end through the
    progress the locked screen follows: here a run stopped after its last step, which only
    finishes (no copies to go through)."""
    from moolakata.store import reencrypt as journaled

    shutil.copy2(migrated[0] / keyed_config.db_path.name, keyed_config.db_path)
    ring = master.read_keyring(keyed_config.keyring_path)
    master.write_keyring(keyed_config.data_dir / journaled.OLD, ring)
    done = {"backup": None, "next": ring.data_key_id, "rekeyed": True, "secrets": []}
    _journal(keyed_config, {**done, "documents": [], "keyring": True})
    progress = journaled.Progress()
    maintenance.open_store(keyed_config, master_key, progress=progress).db.dispose()
    assert progress.as_dict() == {"stage": "done", "done": 0, "total": 0}
    assert not (keyed_config.data_dir / journaled.JOURNAL).exists()


def test_a_copy_whose_database_opens_under_neither_key_is_left_and_the_run_goes_on(
    store, keyed_config, master_key
):
    """S15.7.2 (#844): a copy whose database opens under neither its keyring's key nor the new
    one is left as it is, its keyring untouched, and reported; the run goes on past it, as it
    does past a document or a secret under neither key."""
    from moolakata.store import reencrypt as journaled

    folder = _folder_copy(keyed_config, "moolakata-20261001-000000")
    _tiny(folder / "moolakata.db", master.DataKeys.derive(master.new_data_key()).sqlcipher_key)
    before = (folder / "keyring").read_bytes()
    store.db.dispose()
    done = journaled.at_once(keyed_config, master_key, {folder.name: "reencrypt"}, "host")
    assert done["copies"][folder.name] == "left: its database does not open under its keyring"
    assert (folder / "keyring").read_bytes() == before
    assert sorted(p.name for p in folder.iterdir()) == ["keyring", "moolakata.db"]


def test_a_run_stopped_among_the_copies_redoes_none_already_done(
    store, keyed_config, master_key, monkeypatch
):
    """S15.7.2: each copy's outcome is journaled as it is reached; a resumed run starts at the
    next one."""
    from moolakata.store import reencrypt as journaled

    first = _folder_copy(keyed_config, "moolakata-20261001-000000")
    second = _folder_copy(keyed_config, "moolakata-20261002-000000")
    store.db.dispose()
    real, calls, stopped = journaled._copy, [], []

    class Stopped(Exception):
        """The run's stop, its own, so a run that wrongly goes on past it fails the test
        rather than stopping the session."""

    def once(c, *a):
        calls.append(c.name)
        if len(calls) == 2 and not stopped:
            stopped.append(c.name)
            raise Stopped
        return real(c, *a)

    monkeypatch.setattr(journaled, "_copy", once)
    _journal(keyed_config, {"backup": None}, copies={first.name: "leave", second.name: "leave"})
    with pytest.raises(Stopped):
        journaled.run(keyed_config, master_key)
    calls.clear()
    done = journaled.run(keyed_config, master_key)
    assert calls == [second.name]
    assert done["copies"] == {first.name: "left", second.name: "left"}


def test_a_scheduled_reencryption_is_journaled_privately_with_when_who_and_each_copys_choice(
    keyed_config, monkeypatch
):
    """S15.7.2, S14.2: the journal names why, when and who (schema.md §2: the one who asked),
    each copy's choice and, for a rotation, the new master key; it is the server's alone, and
    Settings › Key Storage reads when it was scheduled."""
    from moolakata import clock
    from moolakata.store import reencrypt as journaled

    at = dt.datetime(2026, 10, 2, 8, 15, 30, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", at)
    old = os.umask(0o022)
    try:
        j = journaled.schedule(
            keyed_config, {"moolakata-20261001-000000": "delete"}, "Usr-admin", "rotation", "mk-2"
        )
    finally:
        os.umask(old)
    path = keyed_config.data_dir / journaled.JOURNAL
    assert j == {
        "why": "rotation",
        "scheduledAt": "2026-10-02T08:15:30+00:00",
        "by": "Usr-admin",
        "copies": {"moolakata-20261001-000000": "delete"},
        "steps": {},
        "to": "mk-2",
    }
    assert json.loads(path.read_text()) == j
    assert path.stat().st_mode & 0o777 == 0o600
    assert journaled.started_at(keyed_config) == at


def test_a_journal_written_as_root_is_given_to_the_servers_account(keyed_config, monkeypatch):
    """S14.2: `keys reencrypt` run as root leaves the journal to the server's own account."""
    from moolakata.store import reencrypt as journaled

    given = []
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: given.append((path, uid, gid)))
    journaled.schedule(keyed_config, {}, None, "host")
    assert given == [(keyed_config.data_dir / journaled.JOURNAL, 10001, 10001)]


def test_a_reencryption_already_pending_is_never_replaced(keyed_config):
    """S15.7.2: once scheduled it is not withdrawn or replaced; Settings shows the refusal's
    text (409 `reencrypt-pending`)."""
    from moolakata.store import reencrypt as journaled

    first = journaled.schedule(keyed_config, {}, "Usr-admin", "settings")
    with pytest.raises(RefuseStart) as refused:
        journaled.schedule(keyed_config, {}, "Usr-other", "rotation")
    assert str(refused.value) == "a re-encryption is pending: it finishes at the next unlock"
    assert journaled.journal(keyed_config) == first


def test_a_stage_without_counts_shows_none():
    """S15.7.2: the locked screen shows a count only for a stage that has one (the documents,
    the copies); the stages after it show none left over."""
    from moolakata.store import reencrypt as journaled

    progress = journaled.Progress()
    progress.set("copies", 2, 3)
    progress.set("done")
    assert progress.as_dict() == {"stage": "done", "done": 0, "total": 0}


def _document(folder, keys: master.DataKeys, name: str) -> None:
    files.write(folder / f"{name}.mkr", [b"a document"], keys.documents.public_key(), name)


def test_each_document_is_left_rewritten_or_set_aside_privately(tmp_path):
    """S15.7.2, S14.2: a document already under the new key is left, one under the old key is
    rewritten under the new, and one under neither goes to a private `documents-set-aside/`;
    the run goes on past each."""
    from moolakata.store import reencrypt as journaled

    old, new = (master.DataKeys.derive(master.new_data_key()) for _ in range(2))
    folder = tmp_path / "documents"
    folder.mkdir()
    _document(folder, new, "a")
    _document(folder, old, "b")
    _document(folder, old, "c")
    _document(folder, master.DataKeys.derive(master.new_data_key()), "d")
    (folder / "e.mkr").write_bytes(b"not sealed at all")
    umask = os.umask(0o022)
    try:
        aside = journaled.rewrap_files(folder, old.documents, new.documents)
    finally:
        os.umask(umask)
    assert aside == ["d.mkr", "e.mkr"]
    assert sorted(p.name for p in folder.iterdir()) == ["a.mkr", "b.mkr", "c.mkr"]
    for name in "abc":
        assert journaled.opens(folder / f"{name}.mkr", new.documents, name)
    target = tmp_path / journaled.SET_ASIDE
    assert sorted(p.name for p in target.iterdir()) == ["d.mkr", "e.mkr"]
    assert target.stat().st_mode & 0o777 == 0o700


def test_the_documents_stage_counts_from_none_done_to_all_of_them(tmp_path):
    """S15.7.2: the locked screen shows "Document files" with how many of how many are done:
    none as the stage begins, a count that moves while it runs, and all of them at its end.
    How often the count moves is the run's own choice; only that it does is asserted."""
    from moolakata.store import reencrypt as journaled

    class Seen(journaled.Progress):
        def set(self, *a, **k):
            super().set(*a, **k)
            seen.append(self.as_dict())

    keys = master.DataKeys.derive(master.new_data_key())
    folder = tmp_path / "documents"
    folder.mkdir()
    for n in range(100):
        _document(folder, keys, f"r{n:03}")
    seen: list[dict] = []
    journaled.rewrap_files(folder, keys.documents, keys.documents, Seen())
    assert seen[0] == {"stage": "documents", "done": 0, "total": 100}
    assert seen[-1] == {"stage": "documents", "done": 100, "total": 100}
    assert all(p["stage"] == "documents" and p["total"] == 100 for p in seen)
    counts = [p["done"] for p in seen]
    assert counts == sorted(counts)
    assert any(0 < c < 100 for c in counts)


def test_each_secret_is_left_rewrapped_or_named_and_the_run_goes_on_past_each(store):
    """S15.7.2: a secret already under the new key is left, one under the old key gets a fresh
    data key and nonce under the new, and one that opens under neither is named and left as
    it is. They come in an order that has one of each kind before one under the old key either
    way the rows are read."""
    from moolakata.store import reencrypt as journaled
    from moolakata.store.entities.core import Secret
    from moolakata.store.repos import secrets as secret_repo

    old = store.keys.keys.secrets
    new = master.DataKeys.derive(master.new_data_key()).secrets
    made = (("o1", old), ("n", new), ("o2", old), ("x", old), ("o3", old))
    with store.db.tx(unscoped="test") as s:
        for name, key in made:
            secret_repo.put(s, key, "Smtp", "Smtp_x", name, f"value {name}", SYSTEM)
        broken = s.query(Secret).filter_by(field="x").one()
        broken.nonce = bytes(len(broken.nonce))  # a secret that opens under no key
    before = {name: _secret_row(store, name) for name, _ in made}
    assert journaled._rewrap_secrets(store.db, old, new) == ["Smtp/Smtp_x/x"]
    with store.db.read(unscoped="test") as s:
        for name in ("o1", "n", "o2", "o3"):
            assert secret_repo.use(s, new, "Smtp", "Smtp_x", name) == f"value {name}"
    after = {name: _secret_row(store, name) for name, _ in made}
    assert after["n"] == before["n"] and after["x"] == before["x"]
    for name in ("o1", "o2", "o3"):
        assert after[name][1] != before[name][1] and after[name][2] != before[name][2]


def _secret_row(store, field: str) -> tuple:
    from moolakata.store.entities.core import Secret

    with store.db.read(unscoped="test") as s:
        row = s.query(Secret).filter_by(field=field).one()
        return row.ciphertext, row.nonce, row.wrappedKey


class _Seen:
    """A run's progress as the locked screen polls it: each state it is set to, in order."""

    def __init__(self):
        from moolakata.store import reencrypt as journaled

        seen = self.seen = []

        class Recorded(journaled.Progress):
            def set(self, *a, **k):
                super().set(*a, **k)
                d = self.as_dict()
                seen.append((d["stage"], d["done"], d["total"]))

        self.progress = Recorded()


def _fixed_clock(monkeypatch) -> dt.datetime:
    from moolakata import clock

    at = dt.datetime(2026, 10, 2, 8, 15, 30, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", at)
    return at


def _other_phrase_copy(config, name: str):
    folder = config.backup_dir / name
    folder.mkdir(parents=True)
    other = os.urandom(16)
    master.write_keyring(
        folder / "keyring",
        master.wrap(other, master.new_data_key(), master.now(), master.now(), ()),
    )
    return folder


def test_a_run_shows_each_stage_on_the_locked_screen_and_reports_in_full(
    tmp_path, keyed_config, master_key, monkeypatch
):
    """S15.7.2: the locked screen shows each stage as the run takes it (the verified backup,
    the database, the secrets, the document files and the copies, the last two with how many
    of how many), then done. The run's own backup is made under the data key being replaced
    and goes last among the copies; a copy the choices don't name and that holds another
    phrase's key is left. The report says why, when it finished, the backup, what was set
    aside and each copy's outcome, in the order taken. The old keyring kept for a resume is
    the server's alone (S14.2)."""
    from moolakata.store import migrate
    from moolakata.store import reencrypt as journaled
    from moolakata.store.tables.core import Secret

    _fixed_clock(monkeypatch)
    monkeypatch.chdir(tmp_path)
    st = _tiny_store(keyed_config, master_key)
    Secret.create(st.db.engine)
    st.db.dispose()
    keyed_config.documents_dir.mkdir(parents=True)
    for name in ("r1", "r2"):
        _document(keyed_config.documents_dir, st.keys.keys, name)
    other = _other_phrase_copy(keyed_config, "moolakata-20261001-000000")
    later = _folder_copy(keyed_config, "moolakata-20261231-000000")
    own = "moolakata-20261002-081530"
    os.chmod(keyed_config.keyring_path, 0o644)
    journaled.schedule(keyed_config, {later.name: "leave", own: "leave"}, "Usr-admin", "settings")
    seen = _Seen()
    done = journaled.run(keyed_config, master_key, seen.progress)
    assert seen.seen == [
        ("backup", 0, 0),
        ("database", 0, 0),
        ("secrets", 0, 0),
        ("documents", 0, 2),
        ("documents", 2, 2),
        ("copies", 0, 3),
        ("copies", 1, 3),
        ("copies", 2, 3),
        ("copies", 3, 3),
        ("done", 0, 0),
    ]
    assert done == {
        "why": "settings",
        "finishedAt": "2026-10-02T08:15:30+00:00",
        "backup": own,
        "documentsSetAside": [],
        "secretsSetAside": [],
        "copies": {other.name: "left", later.name: "left", own: "left"},
    }
    assert list(done["copies"]) == [other.name, later.name, own]
    assert json.loads((keyed_config.data_dir / journaled.REPORT).read_text()) == done
    made = keyed_config.backup_dir / own
    maintenance.check_backup(made, master_key)
    assert json.loads((made / "manifest.json").read_text())["revision"] == migrate.head()
    assert (keyed_config.data_dir / journaled.OLD).stat().st_mode & 0o777 == 0o600


def test_a_new_servers_run_changes_its_key_and_makes_no_database(keyed_config, master_key):
    """S15.7.2: before the welcome made the database, the run goes straight to the copies:
    no backup, database or secrets stage, and no database is made."""
    from moolakata.store import reencrypt as journaled

    journaled.schedule(keyed_config, {}, None, "host")
    seen = _Seen()
    journaled.run(keyed_config, master_key, seen.progress)
    assert seen.seen == [("copies", 0, 0), ("done", 0, 0)]
    assert not keyed_config.db_path.exists()


def test_a_resumed_run_redoes_no_stage_the_journal_names_and_keeps_what_they_set_aside(
    keyed_config, master_key
):
    """S15.7.2: a run stopped after the documents carries on from the journal: it takes no
    stage again (the database, the documents), and its report keeps the documents the stopped
    run set aside."""
    from moolakata.store import reencrypt as journaled

    old_ring = master.read_keyring(keyed_config.keyring_path)
    new = master.new_data_key()
    new_ring = master.wrap(
        master_key, new, old_ring.master_created, master.now(), old_ring.previous
    )
    master.write_keyring(journaled.next_keyring(keyed_config), new_ring)
    keyed_config.documents_dir.mkdir(parents=True)
    _document(keyed_config.documents_dir, master.DataKeys.derive(new), "r1")
    steps = {"backup": "moolakata-20261001-000000", "next": new_ring.data_key_id,
             "rekeyed": True, "secrets": [], "documents": ["lost.mkr"]}  # fmt: skip
    _journal(keyed_config, steps)
    seen = _Seen()
    done = journaled.run(keyed_config, master_key, seen.progress)
    assert seen.seen == [("copies", 0, 0), ("done", 0, 0)]
    assert done["documentsSetAside"] == ["lost.mkr"]
    assert master.read_keyring(keyed_config.keyring_path).data_key_id == new_ring.data_key_id


def test_a_rotation_whose_keyring_reached_the_new_phrase_reports_it_finished(
    keyed_config, master_key
):
    """S15.7.2: only a rotation whose keyring kept the old phrase says it didn't finish."""
    from moolakata.store import reencrypt as journaled

    _journal(keyed_config, {}, why="rotation", to=master.key_id(master_key))
    done = journaled.run(keyed_config, master_key)
    assert "rotationUnfinished" not in done


def test_a_keyring_next_nothing_explains_is_set_aside_under_when_it_was_found(
    keyed_config, master_key, monkeypatch
):
    """S15.7.2, S15.7: set aside, never deleted, and listed among the copies by its name,
    which says when."""
    from moolakata.store import reencrypt as journaled

    _fixed_clock(monkeypatch)
    nxt = journaled.next_keyring(keyed_config)
    shutil.copy2(keyed_config.keyring_path, nxt)
    assert journaled.run(keyed_config, master_key) is None
    assert [c.name for c in copies.copies(keyed_config)] == [
        "keyring.next.set-aside-20261002-081530"
    ]


def test_a_new_keyring_made_as_root_is_given_to_the_servers_account(
    keyed_config, master_key, monkeypatch
):
    """S14.2: `keys reencrypt` run as root leaves the new keyring to the server's account."""
    from moolakata.store import reencrypt as journaled

    given = []
    journaled.schedule(keyed_config, {}, None, "host")
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: given.append((path, uid, gid)))
    journaled.run(keyed_config, master_key)
    assert (journaled.next_keyring(keyed_config), 10001, 10001) in given


def test_a_run_refused_says_why_in_full(keyed_config, master_key):
    """S15.7.2: what the unlock shows when a pending run can't go on: the way back names the
    run's backup, or the one made before it when the journal names none."""
    from moolakata.store import reencrypt as journaled

    ring = master.read_keyring(keyed_config.keyring_path)
    nxt = journaled.next_keyring(keyed_config)

    def refused(phrase=master_key) -> str:
        with pytest.raises((RefuseStart, master.WrongPhrase)) as e:
            journaled.run(keyed_config, phrase)
        return str(e.value)

    _journal(keyed_config, {"backup": None, "next": ring.data_key_id})
    assert refused() == (
        f"{keyed_config.keyring_path} holds the re-encryption's new data key but keyring.old "
        "is missing: set reencrypt.json aside and restore the backup made before it"
    )
    for backup, named in ((None, "made before it"), ("moolakata-20261001-000000",) * 2):
        _journal(keyed_config, {"backup": backup, "next": "dk-another"})
        assert refused() == (
            "the re-encryption's new keyring keyring.next is missing, and reencrypt.json names "
            f"its data key: set reencrypt.json aside and restore the backup {named}"
        )
    _journal(keyed_config, {})
    assert refused(os.urandom(16)) == "those words are not this server's key"
    other = os.urandom(16)
    master.write_keyring(nxt, master.wrap(other, master.new_data_key(), ring.master_created,
                                          master.now(), ring.previous))  # fmt: skip
    assert refused() == (
        f"a re-encryption is pending under {master.fingerprint(master.key_id(other))}: unlock "
        "with that phrase so it can finish"
    )


def test_a_run_whose_keyring_is_in_place_but_lost_its_old_one_names_the_backup(
    keyed_config, master_key
):
    """S15.7.2: with the new keyring in place, `keyring.old` holds the only wrap of the data
    key the database may still be under; without it the way back is the run's backup, as
    when the journal hadn't yet recorded the keyring."""
    from moolakata.store import reencrypt as journaled

    ring = master.read_keyring(keyed_config.keyring_path)
    _journal(keyed_config, {"backup": "moolakata-20261001-000000", "next": ring.data_key_id,
                            "keyring": True})  # fmt: skip
    with pytest.raises(RefuseStart) as e:
        journaled.run(keyed_config, master_key)
    assert str(e.value) == (
        f"{keyed_config.keyring_path} holds the re-encryption's new data key but keyring.old "
        "is missing: set reencrypt.json aside and restore the backup moolakata-20261001-000000"
    )


def test_a_journal_whose_keyring_step_is_done_needs_keyring_old_whatever_key_it_names(
    keyed_config, master_key
):
    """S15.7.2: a journal that says its keyring was put in place needs `keyring.old` to go on,
    though the data key it names as the new one is not the keyring's: the step done is
    enough, beside the keyring's own key (a second guard)."""
    from moolakata.store import reencrypt as journaled

    _journal(keyed_config, {"backup": "moolakata-20261001-000000", "next": "dk-another",
                            "keyring": True})  # fmt: skip
    with pytest.raises(RefuseStart) as e:
        journaled.run(keyed_config, master_key)
    assert str(e.value) == (
        f"{keyed_config.keyring_path} holds the re-encryption's new data key but keyring.old "
        "is missing: set reencrypt.json aside and restore the backup moolakata-20261001-000000"
    )


def test_a_reencryption_on_the_host_is_refused_in_full_while_the_server_runs(
    keyed_config, master_key
):
    """S15.7.2: `keys reencrypt` runs only with the server stopped; the words it prints say
    what to do instead, and nothing is scheduled."""
    from moolakata.store import reencrypt as journaled

    held = maintenance.lock_data_dir(keyed_config, "a test holds it")
    try:
        with pytest.raises(RefuseStart) as refused:
            journaled.at_once(keyed_config, master_key, {}, "host")
    finally:
        held.close()
    assert str(refused.value) == (
        f"{keyed_config.data_dir} is in use by a running server; stop the server first, or "
        "schedule it in Settings › Key Storage"
    )
    assert journaled.journal(keyed_config) is None


def test_a_reencryption_on_the_host_is_reported_as_the_hosts(keyed_config, master_key):
    """S15.7.2: Settings › Key Storage shows why the last re-encryption ran."""
    from moolakata.store import reencrypt as journaled

    done = journaled.at_once(keyed_config, master_key, {}, "host")
    assert done["why"] == "host"
    assert journaled.report(keyed_config)["why"] == "host"


def test_a_keyring_set_aside_is_left_even_when_reencrypt_is_chosen(keyed_config, master_key):
    """S15.7.2, S15.7: a set-aside keyring holds no data, only a data key some copy may still
    be under, so a re-encryption never rewrites it, even under re-encrypt, Settings' choice
    for every copy not named otherwise."""
    from moolakata.store import reencrypt as journaled

    ring = master.read_keyring(keyed_config.keyring_path)
    aside = keyed_config.data_dir / (copies.SET_ASIDE_RING + "20261001-000000")
    other = master.new_data_key()
    master.write_keyring(
        aside, master.wrap(master_key, other, ring.master_created, master.now(), ring.previous)
    )
    before = aside.read_bytes()
    done = journaled.at_once(keyed_config, master_key, {aside.name: "reencrypt"}, "host")
    assert done["copies"] == {aside.name: "left"}
    assert aside.read_bytes() == before


# ---------- the records (S10.3, S14.1.2) ----------


def test_a_shareable_kind_has_its_own_share_record_equal_only_to_itself():
    """S10.3, S14.1.2: each shareable kind's grants are records of a class of its own, named
    for it and carrying its kind; like every record, one is equal only to itself, so two
    grants alike are still two."""
    from moolakata.store.entities.sharing import SHARE_ENTITIES, ItemShare, _share

    for kind, cls in SHARE_ENTITIES.items():
        assert issubclass(cls, ItemShare) and cls.kind == kind
    assert SHARE_ENTITIES["giving-plan"].__name__ == "GivingPlanShare"
    made = _share("NoteShare", "note")
    assert issubclass(made, ItemShare)
    assert (made.__name__, made.kind) == ("NoteShare", "note")
    a, b = (
        made(id="NoteShr_1", targetId="Note_1", accessClassId="read", createdById=SYSTEM)
        for _ in range(2)
    )
    assert a != b and len({a, b}) == 2


def test_a_records_version_is_its_saves_lock_and_a_soft_deleting_ones_deleted_is_read_only(
    monkeypatch,
):
    """schema.md §2, §4.1: a table written within a person's save is mapped with its `version`
    as the lock a save is checked against, set by the store's own `_touch` and never by the
    ORM; a soft-deleting table's `deleted` is generated from `deletedAt`, so the ORM never
    writes it, and the record reads it, in a query as `deletedAt IS NOT NULL`; a crossing
    table's `changeSeq` is the triggers' alone (§8.6), no field of the record. The mapping
    runs once, before any test, so these map classes of their own onto a real soft-deleting
    table and a real one without soft deletion, in a registry of their own."""
    from sqlalchemy import inspect, select
    from sqlalchemy.orm import registry

    from moolakata.store import mapping
    from moolakata.store.data_version import STAMP
    from moolakata.store.tables import accounts, prices

    monkeypatch.setattr(mapping, "mapper_registry", registry())

    class Category:
        pass

    class Quote:
        pass

    mapping._versioned(Category, accounts.Category)
    mapping._versioned(Quote, prices.Quote)
    for cls, table in ((Category, accounts.Category), (Quote, prices.Quote)):
        m = inspect(cls)
        assert m.version_id_col is table.c.version and m.version_id_generator is False
    soft = inspect(Category)
    assert STAMP in accounts.Category.c
    assert set(soft.attrs.keys()) == set(accounts.Category.c.keys()) - {"deleted", STAMP}
    row = Category()
    row.deletedAt = None
    assert row.deleted is False
    row.deletedAt = dt.datetime(2026, 10, 1, tzinfo=dt.UTC)
    assert row.deleted is True
    query = select(Category.id).where(Category.deleted)
    assert str(query) == str(select(Category.id).where(accounts.Category.c.deletedAt.is_not(None)))
    assert set(inspect(Quote).attrs.keys()) == set(prices.Quote.c.keys())
    assert not hasattr(Quote, "deleted")


def test_a_record_written_in_the_background_is_counted_and_reads_its_count_back(monkeypatch):
    """schema.md §2: a table the server writes in the background has its version counted, not
    a lock, and the count is read back with the save, so a record held after its session has
    it; its `changeSeq` is the triggers' alone (§8.6), no field of the record. As above, a class
    of the test's own onto a real table, in a registry of its own."""
    from sqlalchemy import inspect
    from sqlalchemy.orm import registry

    from moolakata.store import mapping
    from moolakata.store.data_version import STAMP
    from moolakata.store.tables import prices

    monkeypatch.setattr(mapping, "mapper_registry", registry())
    monkeypatch.setattr(mapping, "COUNTED", set())

    class Price:
        pass

    class Quote:
        pass

    mapping._counted(Price, prices.Price)
    assert {Price} == mapping.COUNTED
    m = inspect(Price)
    assert m.eager_defaults is True and m.version_id_col is None
    assert STAMP in prices.Price.c
    assert set(m.attrs.keys()) == set(prices.Price.c.keys()) - {"deleted", STAMP}


# ---------- the column types (S14.9, R1.9) ----------


@pytest.mark.parametrize(
    "kind, value, error",
    [
        ("Cents", 1.5, "money is never a float"),
        ("Dec", 1.5, "quantities are never floats"),
        ("Dec", "0.0000000000000000001", "has more than 18 places"),
        ("UtcTimestamp", "2026-10-01T00:00:00Z", "timestamps must be timezone-aware"),
        ("UtcTimestamp", dt.datetime(2026, 10, 1), "timestamps must be timezone-aware"),
        ("Day", dt.datetime(2026, 10, 1, tzinfo=dt.UTC), "dates are datetime.date"),
        ("Day", "2026-10-01", "dates are datetime.date"),
    ],
)
def test_a_column_refuses_a_value_of_the_wrong_kind(kind, value, error):
    """R1.9, S14.9: money and quantities are never floats, a quantity holds 18 places at
    most, a moment knows its time zone and a day is a date."""
    from moolakata.store import types

    with pytest.raises((TypeError, ValueError), match=error):
        getattr(types, kind)().process_bind_param(value, None)


def test_the_stores_clock_is_the_servers():
    from moolakata import clock
    from moolakata.store import types

    at = dt.datetime(2026, 10, 1, tzinfo=dt.UTC)
    clock.fix(at)
    try:
        assert types.utcnow() == at
    finally:
        clock.fix(None)


# ---------- the views, scoping and the data version (schema.md §4.2, §7) ----------


def test_a_table_cannot_belong_to_itself():
    """schema.md §4.2: a cascading key to its own table would make a row its own parent."""
    from sqlalchemy import Column, ForeignKey, MetaData, Table, Text

    from moolakata.store import views

    t = Table("Node", MetaData(), Column("id", Text, primary_key=True),
              Column("parentId", Text, ForeignKey("Node.id", ondelete="CASCADE")),
              info={"softDelete": True})  # fmt: skip
    with pytest.raises(ValueError, match=r"Node.parentId: a table cannot belong to itself"):
        views.parents(t)


def test_a_table_seen_without_a_view_has_no_select():
    from moolakata.store import access_views
    from moolakata.store.tables import metadata

    with pytest.raises(ValueError, match=r"TaskRun is .*: it has no view"):
        access_views.select_sql(metadata.tables["TaskRun"])


def test_live_with_the_deleted_reads_every_row():
    from sqlalchemy import select

    from moolakata.store.db import live
    from moolakata.store.entities.users import User
    from moolakata.store.tables import users

    assert str(live(User, users.User, include_deleted=True)) == str(select(User))


def test_every_stamp_one_save_writes_is_the_saves_one_moment(db, monkeypatch):
    """schema.md §2 (#841 item 1): one save, one moment. Under a clock a microsecond on at
    each reading, every stamp a save writes (rows made, changed and deleted, its Activity
    entry, a time the save's own code reads) is the moment the save began; the next save's
    is later. A read holds no moment."""
    from moolakata import activity, clock
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.education import Person

    t0 = dt.datetime(2026, 10, 1, 12, tzinfo=dt.UTC)
    ticks = iter(t0 + dt.timedelta(microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "_read", lambda: next(ticks))
    with db.tx(unscoped="test") as s:
        jane = new_user(s)
        bart = new_user(s, "bart")
        s.flush()
        jane.displayName = "Jane Doe"
        bart.mark_deleted(jane.id)
        entry = activity.record(s, "test.noted", actor=jane.id)
        s.flush()
        stamps = {
            "jane made": jane.createdAt,
            "jane changed": jane.updatedAt,
            "bart deleted": bart.deletedAt,
            "bart changed": bart.updatedAt,
            "person made": s.get(Person, jane.personId).createdAt,
            "activity made": entry.createdAt,
            "activity at": entry.at,
            "read in the save": clock.now(),
        }
        moment = stamps["jane made"]
    assert moment == t0  # the clock's first reading: the save's beginning
    assert stamps == dict.fromkeys(stamps, moment)
    with db.tx(unscoped="test") as s:
        later = s.get(Activity, entry.id)
        later.detail = '{"again": true}'
        s.flush()
        assert later.updatedAt > moment
    assert clock.now() < clock.now()  # outside a save, each reading is its own


def test_a_row_written_twice_in_one_save_is_stamped_in_its_one_moment(db, monkeypatch):
    """schema.md §2 (#841 item 1, #900): a row a save makes and writes again, and a row an
    earlier save made that this one writes twice, each carry this save's one moment, under a
    clock a microsecond on at each reading."""
    from moolakata import clock
    from moolakata.store.entities.users import User

    t0 = dt.datetime(2026, 10, 1, 12, tzinfo=dt.UTC)
    ticks = iter(t0 + dt.timedelta(microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "_read", lambda: next(ticks))
    with db.tx(unscoped="test") as s:
        old = new_user(s, "bart").id
    with db.tx(unscoped="test") as s:
        moment = clock.now()
        jane = new_user(s)
        s.flush()
        bart = s.get(User, old)
        for name in ("Jane Doe", "Jane Q. Doe"):
            jane.displayName = bart.displayName = name
            s.flush()
        ids_ = (jane.id, old)
    with db.read(unscoped="test") as s:
        stamps = [(s.get(User, i).createdAt, s.get(User, i).updatedAt) for i in ids_]
    assert stamps == [(moment, moment), (t0, moment)]


def test_a_session_that_names_neither_a_user_nor_why_is_refused_at_its_opening(db):
    """schema.md §7.6 (#849): every session names its user or why it reads as the server, a
    write too, though a table checked only on read (an Activity entry, §7.7) would take its
    rows; one naming neither is refused before it reads or writes anything, and a reason is
    never blank. A session made otherwise than by the store (the server's work inside a
    request has its own) is still refused at a query of a table with an access view."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from moolakata.store import scoping
    from moolakata.store.entities.users import User

    words = (
        "a session reads for a user (db.read(user=…)) or names why it reads as the server "
        "(db.read(unscoped=…))"
    )
    for opened in (db.read, db.tx):
        with pytest.raises(scoping.Unscoped) as e, opened():
            pytest.fail("opened")
        assert str(e.value) == words
    with Session(db.engine) as s:
        with pytest.raises(scoping.Unscoped) as e:
            s.scalars(select(User)).all()
        assert str(e.value) == words
    with pytest.raises(ValueError, match="an unscoped session says why"), db.read(unscoped=""):
        pass


def _nested():
    """A select of Account in each place one select can sit inside another, by name: each
    answers the number of accounts it reads."""
    from sqlalchemy import except_, exists, func, intersect, literal, select, union_all

    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.users import User

    ids = select(Account.id)
    one = select(literal(1))
    return {
        "union": select(func.count()).select_from(union_all(ids, ids).subquery()),
        "intersect": select(func.count()).select_from(intersect(ids, ids).subquery()),
        "except": select(func.count()).select_from(except_(ids, select(Account.id).where(
            Account.id == "Acct_none")).subquery()),
        "from": select(func.count()).select_from(ids.subquery()),
        "in": select(func.count(User.id)).where(User.id.in_(select(Account.ownerId))),
        "exists": one.where(exists(select(Account.id))),
        "scalar": one.where(select(func.count(Account.id)).scalar_subquery() > 0),
        "column": select(select(func.count(Account.id)).scalar_subquery()),
        "deeper": select(func.count()).select_from(
            select(ids.subquery().c.id).subquery()
        ),
    }  # fmt: skip


def _counted(s, name: str) -> int:
    return s.execute(_nested()[name]).scalar() or 0


NESTED = ("union", "intersect", "except", "from", "in", "exists", "scalar", "column", "deeper")


@pytest.mark.parametrize("name", NESTED)
def test_a_select_inside_another_reads_only_what_the_user_may(db, name):
    """schema.md §7.6: the user's access is woven into every select of a guarded table,
    wherever it sits (a union's parts, a subquery in FROM, IN, EXISTS, a scalar subquery, the
    column list, nested deeper): another's account never shows nor counts. With neither a
    user nor a reason the read is refused; the server reads every row."""
    from sqlalchemy.orm import Session

    from moolakata import ids
    from moolakata.store import scoping
    from moolakata.store.entities.accounts import Account

    with db.tx(unscoped="test") as s:
        jane, bart = new_user(s).id, new_user(s, "bart").id
        s.add(Account(id=ids.new_id("Acct"), ownerId=bart, name="Bart's", type="checking"))
    with db.read(user=jane) as s:
        assert _counted(s, name) == 0
    with db.read(unscoped="test") as s:
        assert _counted(s, name) >= 1
    with Session(db.engine) as s, pytest.raises(scoping.Unscoped, match="names why it reads"):
        _counted(s, name)


def test_a_select_inside_another_reads_what_the_user_may_see(db):
    """schema.md §7.6: woven in, the access filters; it never hides the user's own."""
    from sqlalchemy import func, select, union_all

    from moolakata import ids
    from moolakata.store.entities.accounts import Account

    with db.tx(unscoped="test") as s:
        jane, bart = new_user(s).id, new_user(s, "bart").id
        s.add_all([Account(id=ids.new_id("Acct"), ownerId=o, name=n, type="checking")
                   for o, n in ((jane, "Jane's"), (bart, "Bart's"))])  # fmt: skip
    with db.read(user=jane) as s:
        for name in _nested():
            assert _counted(s, name) >= 1, name
        both = union_all(select(Account.name), select(Account.name)).subquery()
        assert sorted(s.scalars(select(both.c.name))) == ["Jane's", "Jane's"]
        assert s.scalar(select(func.count()).select_from(both)) == 2


def test_a_pages_total_counts_only_what_the_reader_may_see(server):
    """R1.6, S13.8.5: a list's total is counted over its query as a subquery, so it counts
    only rows the reader sees, even for a query that filters nothing itself; the paged lists
    (transactions, Activity) never count another's rows."""
    from conftest import make_user, sign_in
    from sqlalchemy import select
    from test_accounts import add, new_account

    from moolakata.store.entities.accounts import Account
    from moolakata.ui.conventions import Paging

    jane_id, _ = (make_user(server, n).id for n in ("jane", "bart"))
    jane, bart = sign_in(server, "jane"), sign_in(server, "bart")
    add(jane, new_account(jane)["id"], "-1.00")
    theirs = new_account(bart)["id"]
    for _ in range(3):
        add(bart, theirs, "-2.00")
    with server.db.read(user=jane_id) as s:
        rows, total = Paging(offset=0, limit=50).query(s, select(Account))
        assert (len(rows), total) == (1, 1)
    for path in ("/ui/api/transactions", "/ui/api/activity"):
        page = jane.get(path).json()
        assert page["total"] == len(page["items"]), path


def test_a_statement_read_as_the_server_in_a_users_session_selects_columns_only(db):
    """schema.md §7.6: what it reads is never a record that would join the user's session."""
    from sqlalchemy import select

    from moolakata.store import scoping
    from moolakata.store.entities.users import User
    from moolakata.store.sortings import ordered

    with db.tx(unscoped="test") as s:
        uid = new_user(s).id
    with db.read(user=uid) as s:
        q = ordered(select(User.id), "default", model=User)  # Jane before System, by name
        assert s.scalars(scoping.unscoped(q, "test")).all() == [uid, SYSTEM]
        with pytest.raises(scoping.Unscoped, match="selects columns, never records"):
            s.scalars(scoping.unscoped(select(User), "test")).all()


def test_a_record_made_and_deleted_in_one_save_asks_no_permission(db):
    """schema.md §7: one deleted again before the commit is never checked for `writable`."""
    from moolakata import ids
    from moolakata.store.entities.accounts import Account

    with db.tx(unscoped="test") as s:
        uid = new_user(s).id
        other = new_user(s, "bart").id
    with db.tx(user=uid) as s:
        a = Account(id=ids.new_id("Acct"), ownerId=other, name="Not mine", type="checking")
        s.add(a)
        a.mark_deleted(uid)


def test_the_data_versions_triggers_are_made_again_from_their_declarations(db):
    """Every generated trigger is dropped and made again, the row kept."""
    from moolakata.store import data_version
    from moolakata.store.tables import metadata

    with db.engine.begin() as conn:
        before = data_version.drop_all_sql(conn)
        assert before
        data_version.sync(conn, metadata)
        assert sorted(data_version.drop_all_sql(conn)) == sorted(before)


def test_a_copy_that_fails_its_integrity_check_is_refused(tmp_path, monkeypatch):
    class Conn:
        def execute(self, sql):
            return self

        def fetchall(self):
            return [("*** in database main *** Page 2: btree corrupt",)]

        def close(self):
            pass

    monkeypatch.setattr(copy, "connect", lambda path, key: Conn())
    with pytest.raises(RuntimeError, match=r"the copy moolakata.db failed its integrity check"):
        copy.verify(tmp_path / "moolakata.db", None)


# ---------- the connection (S14.1.4) ----------


def test_a_database_held_locked_at_its_opening_is_reported_locked_not_a_wrong_key(
    tmp_path, keyed_config, master_key, monkeypatch
):
    """S14.1.4 (#833): a database another process holds locked past the busy timeout is
    reported as locked, at the opening, the shell and the start, never as one the key doesn't
    open; a wrong key is still that."""
    from moolakata.store import db as store_db

    monkeypatch.setattr(store_db, "BUSY_MS", 50)
    st = _tiny_store(keyed_config, master_key)
    st.db.dispose()
    key = st.keys.keys.sqlcipher_key
    holder = store_db.connect(keyed_config.db_path, key)
    # In WAL mode a writer doesn't hold readers off; a connection in exclusive locking mode
    # that has written does.
    holder.execute("PRAGMA locking_mode = EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    holder.execute("CREATE TABLE held (x)")
    try:
        with pytest.raises(store_db.Locked) as e:
            store_db.connect(keyed_config.db_path, key)
        assert str(e.value) == "moolakata.db is locked by another process"
        with pytest.raises(store_db.Locked):
            store_db.connect(keyed_config.db_path, "another key")
        with pytest.raises(RefuseStart) as e:
            maintenance.shell(keyed_config, master_key)
        assert str(e.value) == "moolakata.db is locked by another process"
        with pytest.raises(RefuseStart) as e:
            maintenance.open_store(keyed_config, master_key, read_only=True)
        assert str(e.value) == f"{keyed_config.db_path} is locked by another process"
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    with pytest.raises(store_db.WrongKey):
        store_db.connect(keyed_config.db_path, "another key")


def test_a_connection_waits_ten_seconds_for_a_lock_from_its_first_statement(tmp_path, monkeypatch):
    """S14.1.4: a 10-second busy timeout, already in force for the statements that test the
    key, which run before the connection's own settings are made."""
    import sqlcipher3

    from moolakata.store.db import connect

    opened = sqlcipher3.connect
    at_open: list[int] = []

    def watched(*args, **kwargs):
        conn = opened(*args, **kwargs)
        at_open.append(conn.execute("PRAGMA busy_timeout").fetchone()[0])
        return conn

    monkeypatch.setattr(sqlcipher3, "connect", watched)
    conn = connect(tmp_path / "plain.db", None)
    try:
        assert at_open == [10_000]
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10_000
    finally:
        conn.close()


def test_a_statement_typed_in_the_shell_is_kept_as_it_runs(
    store, keyed_config, master_key, monkeypatch, capsys
):
    """S14.7: the maintenance shell names no transaction, so each statement is kept as it
    runs, and what it changed is there once the shell has ended."""
    from moolakata.store.db import connect

    store.db.dispose()
    lines = iter(["CREATE TABLE kept (x);", "INSERT INTO kept VALUES (1);"])

    def typed(prompt):
        try:
            return next(lines)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", typed)
    assert maintenance.shell(keyed_config, master_key) == 0
    capsys.readouterr()
    conn = connect(keyed_config.db_path, store.keys.keys.sqlcipher_key)
    try:
        assert conn.execute("SELECT x FROM kept").fetchall() == [(1,)]
    finally:
        conn.close()


def test_the_pool_lends_every_worker_thread_a_connection_at_once(tmp_path):
    """A request's thread never waits for a connection: the pool lends at least as many at
    once as the server runs worker threads (the thread limit of the framework's sync
    routes)."""
    import anyio
    import anyio.to_thread

    from moolakata.store.db import make_engine

    async def thread_limit() -> int:
        return int(anyio.to_thread.current_default_thread_limiter().total_tokens)

    threads = anyio.run(thread_limit)
    engine = make_engine(tmp_path / "plain.db", None)
    lent = []
    try:
        # One short, the last checkout would wait for the pool's timeout and fail.
        for _ in range(threads):
            lent.append(engine.connect())
    finally:
        for c in lent:
            c.close()
        engine.dispose()
    assert len(lent) == threads


def test_a_read_keeps_each_kind_of_what_it_read_apart(db):
    """What a read has read is kept by kind (an account's ledger, an option's contract), each
    kind in its own store for the session's life; a write keeps none."""
    from moolakata.store.db import read_once

    with db.read(unscoped="test") as s:
        ledgers = read_once(s, "ledger")
        ledgers["Account_1"] = "its ledger"
        assert read_once(s, "contract") == {}
        assert read_once(s, "ledger") is ledgers
    with db.tx(unscoped="test") as s:
        assert read_once(s, "ledger") is None


# ---------- the checks before a write commits (S2.8.2) ----------


def test_a_registered_check_runs_before_every_write_commits(db, monkeypatch):
    """S2.8.2: a check registered by the module that owns its rule runs in every write, once
    its changes are in, without the write naming it."""
    from moolakata.store import commit_checks

    monkeypatch.setattr(commit_checks, "CHECKS", [])
    seen: list = []
    check = seen.append
    assert commit_checks.register(check) is check
    with db.tx(unscoped="test") as s:
        assert seen == []
    assert seen == [s]


def test_a_write_begins_with_nothing_noted_by_the_one_before(db):
    """S2.8.2: what the checks noted of a write is gone when the next one begins on the same
    pooled connection, so no check acts on another write's changes."""
    from moolakata.store import commit_checks

    with db.tx(unscoped="test") as s:
        kept = s.connection().info
        commit_checks.notes(s)["left"] = True
    with db.tx(unscoped="test") as s:
        assert s.connection().info is kept  # the same connection, its info kept by the pool
        assert commit_checks.notes(s) == {}


# ---------- migrations (S14.1.3) ----------


def test_a_migration_that_leaves_a_broken_reference_is_refused(tmp_path, monkeypatch):
    """S14.1.3: the copy is made first (with no keyring to carry, none beside it), and a
    migration that leaves a reference to nothing refuses the start, naming the copy's way
    back."""
    from moolakata.store import migrate
    from moolakata.store.db import make_engine

    def broken(cfg, target):
        conn = cfg.attributes["connection"]
        conn.exec_driver_sql("CREATE TABLE p (id TEXT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE c (pid TEXT REFERENCES p (id))")
        conn.exec_driver_sql("INSERT INTO c VALUES ('gone')")

    path = tmp_path / "moolakata.db"
    engine = make_engine(path, None)
    with engine.begin() as conn:
        conn.exec_driver_sql(f'CREATE TABLE "{migrate.VERSION_TABLE}" (version_num TEXT)')
        conn.exec_driver_sql(
            f"INSERT INTO \"{migrate.VERSION_TABLE}\" VALUES ('{sorted(migrate.known())[-2]}')"
        )
    monkeypatch.setattr(migrate.command, "upgrade", broken)
    copies_dir = tmp_path / "pre-upgrade"
    with pytest.raises(RefuseStart, match="left 1 broken references; restore the copy"):
        migrate.upgrade(engine, None, copies_dir, None)
    engine.dispose()
    (made,) = copies_dir.glob("moolakata-before-*.db")
    assert not made.with_suffix(".keyring").exists()


def test_the_copy_a_failed_migration_names_is_under_the_data_key(
    keyed_config, master_key, monkeypatch
):
    """S14.1, S14.1.3: the database's copy made before a migration, the way back from one that
    fails, is encrypted under the database's own key: it opens with that key and not without
    one."""
    from moolakata.store import migrate
    from moolakata.store.db import WrongKey, connect, make_engine

    def broken(cfg, target):  # a revision that leaves a reference to nothing
        conn = cfg.attributes["connection"]
        conn.exec_driver_sql("CREATE TABLE p (id TEXT PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE c (pid TEXT REFERENCES p (id))")
        conn.exec_driver_sql("INSERT INTO c VALUES ('gone')")

    key = master.unlock_keys(keyed_config, master_key).keys.sqlcipher_key
    engine = make_engine(keyed_config.db_path, key)
    with engine.begin() as conn:
        conn.exec_driver_sql(f'CREATE TABLE "{migrate.VERSION_TABLE}" (version_num TEXT)')
        conn.exec_driver_sql(
            f"INSERT INTO \"{migrate.VERSION_TABLE}\" VALUES ('{sorted(migrate.known())[-2]}')"
        )
    engine.dispose()
    monkeypatch.setattr(migrate.command, "upgrade", broken)
    with pytest.raises(RefuseStart, match="restore the copy made before it"):
        maintenance.open_store(keyed_config, master_key)
    (made,) = (keyed_config.data_dir / "pre-upgrade").glob("moolakata-before-*.db")
    copy.verify(made, key)
    with pytest.raises(WrongKey):
        connect(made, None)


def test_a_revision_is_generated_with_the_next_number(tmp_path, monkeypatch):
    """`python -m moolakata.store.migrate revise <message>`: the next revision, numbered on from
    the last, from the tables' difference with a database at head."""
    import runpy
    import sys

    from alembic import command

    from moolakata.store import migrate

    made = []
    monkeypatch.setattr(command, "upgrade", lambda cfg, target: None)
    monkeypatch.setattr(command, "revision", lambda cfg, **kw: made.append(kw))
    # Run from a folder of its own, so a change that misplaces the throwaway database leaves
    # nothing where other tests would open it.
    monkeypatch.chdir(tmp_path)
    migrate.revise("the next change")
    number = f"{len(migrate.known()) + 1:04d}"
    assert made == [{"message": "the next change", "autogenerate": True, "rev_id": number}]
    monkeypatch.setattr(sys, "argv", ["migrate", "revise", "by name"])
    with pytest.warns(RuntimeWarning, match="found in sys.modules"):
        runpy.run_module("moolakata.store.migrate", run_name="__main__")
    assert made[-1]["message"] == "by name"
    monkeypatch.setattr(sys, "argv", ["migrate"])
    with pytest.raises(SystemExit) as e, pytest.warns(RuntimeWarning):
        runpy.run_module("moolakata.store.migrate", run_name="__main__")
    assert e.value.code == 2


def _schema_at(path, revision: str, *, tables: bool = True):
    """A plain database recorded at a revision, with this release's tables, empty (or none):
    it takes no time to make, where running the revisions takes seconds, and without the
    tables none to copy, where copying even empty ones takes seconds."""
    from moolakata.store import migrate
    from moolakata.store.db import make_engine
    from moolakata.store.tables import metadata

    engine = make_engine(path, None)
    with engine.begin() as conn:
        if tables:
            metadata.create_all(conn)
        conn.exec_driver_sql(f'CREATE TABLE "{migrate.VERSION_TABLE}" (version_num TEXT)')
        conn.exec_driver_sql(f"INSERT INTO \"{migrate.VERSION_TABLE}\" VALUES ('{revision}')")
    return engine


def test_a_database_from_a_newer_release_is_refused_in_full(tmp_path):
    """S13.6, S14.1.3: a database at a revision this release doesn't know is from a newer one;
    the unlock refuses it with words saying what to do, and the server stays locked."""
    from moolakata.store import migrate

    engine = _schema_at(tmp_path / "moolakata.db", "9999")
    with pytest.raises(RefuseStart) as refused:
        migrate.upgrade(engine, None, tmp_path / "pre-upgrade")
    engine.dispose()
    assert str(refused.value) == (
        "the database is at revision 9999, from a newer release than this one; upgrade "
        "this server or restore an older backup"
    )
    assert not (tmp_path / "pre-upgrade").exists()


def test_a_database_at_this_releases_revision_is_neither_copied_nor_migrated(tmp_path):
    """S14.1.3: the copy and the migration are for a database behind this release; one at its
    revision has nothing copied."""
    from moolakata.store import migrate

    engine = _schema_at(tmp_path / "moolakata.db", migrate.head())
    migrate.upgrade(engine, None, tmp_path / "pre-upgrade")
    engine.dispose()
    assert not (tmp_path / "pre-upgrade").exists()


def test_the_copies_before_a_migration_are_the_three_newest_each_with_its_keyring(
    tmp_path, monkeypatch
):
    """S14.1.3, S15.7: the copy made before migrating is named for the revision it goes to and
    the moment it was made, in UTC whatever the host's time zone, with the keyring beside it,
    0600; then only the three newest copies, by when they were made, stay, each with its
    keyring."""
    import re
    import time

    from moolakata.store import migrate
    from moolakata.store.tables import metadata

    revisions = sorted(migrate.known())
    copies_dir = tmp_path / "pre-upgrade"
    copies_dir.mkdir()
    # Named in another order than made: the oldest, 0081's, sorts in the middle by name.
    for rev, made in (("0080", 3), ("0081", 1), ("0082", 2)):
        old = copies_dir / f"moolakata-before-{rev}-2026010{made}-000000.db"
        for p in (old, old.with_suffix(".keyring")):
            p.write_text("a copy")
            os.utime(p, (made * 1000, made * 1000))
    ring = tmp_path / "keyring"
    ring.write_text("the keyring")
    ring.chmod(0o644)
    engine = _schema_at(tmp_path / "moolakata.db", revisions[-2], tables=False)
    migrated = []

    def to_head(cfg, target):  # the revisions' run, as its result: this release's tables
        metadata.create_all(cfg.attributes["connection"])
        migrated.append(target)

    monkeypatch.setattr(migrate.command, "upgrade", to_head)
    before = dt.datetime.now(dt.UTC).replace(microsecond=0)
    zone = os.environ.get("TZ")
    os.environ["TZ"] = "America/Chicago"
    time.tzset()
    try:
        migrate.upgrade(engine, None, copies_dir, ring)
    finally:
        if zone is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = zone
        time.tzset()
        engine.dispose()
    after = dt.datetime.now(dt.UTC)
    assert migrated == ["head"]
    made = [p for p in copies_dir.glob("*.db") if "-2026010" not in p.name]
    assert len(made) == 1
    found = re.fullmatch(rf"moolakata-before-{revisions[-1]}-(\d{{8}}-\d{{6}})\.db", made[0].name)
    assert found, made[0].name
    stamp = dt.datetime.strptime(found[1], "%Y%m%d-%H%M%S").replace(tzinfo=dt.UTC)
    assert before <= stamp <= after
    assert made[0].with_suffix(".keyring").read_text() == "the keyring"
    assert made[0].with_suffix(".keyring").stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in copies_dir.iterdir()) == sorted(
        [
            "moolakata-before-0080-20260103-000000.db",
            "moolakata-before-0080-20260103-000000.keyring",
            "moolakata-before-0082-20260102-000000.db",
            "moolakata-before-0082-20260102-000000.keyring",
            made[0].name,
            made[0].with_suffix(".keyring").name,
        ]
    )


# Autogenerate's notes that it can't compare an index on an expression, on every run.
@pytest.mark.filterwarnings("ignore:Skipped unsupported reflection", "ignore:autogenerate skipping")
def test_a_new_revision_is_numbered_and_named_for_its_message_wherever_moolakata_is_installed(
    tmp_path, monkeypatch
):
    """S14.1.3: the revisions are found, and a new one is written as `<number>_<message>.py`
    beside them, from a folder whose path has a space in it too (a host's install path). The
    database it compares against is a throwaway one: nothing is left where it is run."""
    from alembic import command

    from moolakata.store import migrate
    from moolakata.store.tables import metadata

    here = tmp_path / "Moola Kata" / "store"
    shutil.copytree(
        migrate.HERE / "alembic", here / "alembic", ignore=shutil.ignore_patterns("__pycache__")
    )
    head, count = migrate.head(), len(migrate.known())
    monkeypatch.setattr(migrate, "HERE", here)
    assert (migrate.head(), len(migrate.known())) == (head, count)

    def at_head(cfg, target):  # the revisions' run, which takes seconds, as its result
        metadata.create_all(cfg.attributes["connection"])
        command.stamp(cfg, target)

    monkeypatch.setattr(command, "upgrade", at_head)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    migrate.revise("the next change")
    assert list(work.iterdir()) == []
    made = {p.name for p in (here / "alembic" / "versions").glob("*.py")}
    assert f"{count + 1:04d}_the_next_change.py" in made
    assert len(made) == count + 1
