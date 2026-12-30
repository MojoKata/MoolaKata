"""`moolakata db backup`, `verify-backup` and `restore` with the server stopped (requirements
S14.7, S15.4.7, S15.6.8), run in-process on the data folder their `--config` names: each asks
for the phrase, works on that folder only, says what it did, and queues it for Activity."""

import argparse
import os

import pytest

from moolakata.config import RefuseStart
from moolakata.keys import files, master
from moolakata.store import cli as db_cli
from moolakata.store import maintenance
from moolakata.store import reencrypt as journaled


@pytest.fixture
def named(keyed_config, tmp_path, monkeypatch):
    """A config file naming the data folder, given as `--config`; no server on its socket."""
    path = tmp_path / "moolakata.toml"
    path.write_text(
        '[server]\nname = "test"\n'
        f'[paths]\ndata = "{keyed_config.data_dir}"\nbackups = "{keyed_config.backup_dir}"\n'
        f'socket = "{keyed_config.socket_path}"\n'
    )
    monkeypatch.delenv("MOOLAKATA_CONFIG", raising=False)

    def args(**flags) -> argparse.Namespace:
        return argparse.Namespace(config=str(path), **flags)

    return args


def _typed(monkeypatch, phrase: bytes, other: bytes | None = None) -> list:
    """The phrase as typed at the terminal (the boundary); a prompt naming the replaced
    keyring is answered with `other`. Returns the prompts read_phrase was given."""
    prompts: list = []

    def read_phrase(prompt=None):
        prompts.append(prompt)
        return phrase if prompt is None else other

    monkeypatch.setattr(db_cli, "read_phrase", read_phrase)
    return prompts


def _queued(config) -> list[tuple[str, dict]]:
    taken = maintenance.take_host_events(config)
    maintenance.host_events_taken(config)
    return [(e["kind"], e["detail"]) for e in taken]


def test_db_backup_beside_a_running_server_is_refused_naming_the_way_through_it(
    store, keyed_config, master_key, named, monkeypatch
):
    """S15.4.7: a server that holds the data folder but doesn't answer on the socket: the
    backup isn't made beside it, and the refusal says how to make it through the server."""
    store.db.dispose()
    _typed(monkeypatch, master_key)
    held = maintenance.lock_data_dir(keyed_config, "a test holds it")
    try:
        with pytest.raises(RefuseStart) as refused:
            db_cli._backup(named())
    finally:
        held.close()
    assert str(refused.value) == (
        f"{keyed_config.data_dir} is in use by a running server; "
        "the running server makes it: `docker compose exec`"
    )
    assert maintenance.backups(keyed_config) == []


def test_db_backup_with_the_server_stopped_runs_nothing_pending(
    store, keyed_config, master_key, named, monkeypatch
):
    """S15.4.7: run with the server stopped, the backup opens the database read only, so a
    re-encryption a rotation left pending is not run here: it is refused, and the
    re-encryption waits for the server's unlock (S15.7.2)."""
    new_key = os.urandom(16)
    rotated, _ = maintenance.rotate_running(keyed_config, store, new_key)
    rotated.db.dispose()
    store.db.dispose()
    _typed(monkeypatch, new_key)
    with pytest.raises(RefuseStart) as refused:
        db_cli._backup(named())
    assert str(refused.value) == (
        "a re-encryption is pending: start and unlock the server so it finishes first"
    )
    assert journaled.pending(keyed_config)
    assert maintenance.backups(keyed_config) == []
    assert _queued(keyed_config) == []


def test_db_verify_backup_checks_the_folder_named_wherever_it_is(
    store, keyed_config, master_key, named, monkeypatch, capsys, tmp_path
):
    """S15.6.8: the folder given is the one checked, one moved off the backup folder (left
    empty) included; it says when it was made, and Activity hears of it."""
    made = maintenance.backup(keyed_config, store)
    store.db.dispose()
    moved = tmp_path / "elsewhere" / made.name
    moved.parent.mkdir()
    os.replace(made, moved)
    _typed(monkeypatch, master_key)
    assert db_cli._verify_backup(named(path=str(moved))) == 0
    when = maintenance.made_of(moved)
    assert capsys.readouterr().out.strip() == (
        f"{moved.name}, made {when:%Y-%m-%d %H:%M:%S} UTC: whole, and opens with that phrase"
    )
    assert _queued(keyed_config) == [("db.verify-backup", {"name": moved.name})]


def test_db_restore_under_an_earlier_phrase_asks_on_the_terminal_and_says_what_next(
    store, keyed_config, master_key, named, monkeypatch, capsys
):
    """S15.6.8: a backup made before a rotation and its re-encryption restores under the phrase
    typed, its own. The question naming both phrases is asked y or N, and yes in any case goes
    on; the documents, under the data key it replaced, are re-wrapped once that keyring's phrase
    is typed when asked for. It says where the replaced files went and what to do next."""
    keyed_config.documents_dir.mkdir(parents=True)
    public = store.keys.keys.documents.public_key()
    files.write(keyed_config.documents_dir / "r1.mkr", [b"one"], public, "r1")
    made = maintenance.backup(keyed_config, store)
    old_documents = store.keys.keys.documents
    new_key = os.urandom(16)
    rotated, _ = maintenance.rotate_running(keyed_config, store, new_key, {made.name: "leave"})
    rotated.db.dispose()
    store.db.dispose()
    maintenance.open_store(keyed_config, new_key).db.dispose()  # the unlock re-encrypts
    assert not journaled.opens(keyed_config.documents_dir / "r1.mkr", old_documents, "r1")

    prompts = _typed(monkeypatch, master_key, other=new_key)
    asked: list = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or " Yes ")
    assert db_cli._restore(named(path=str(made))) == 0

    earlier, current = master.fingerprint(master_key), master.fingerprint(new_key)
    assert asked == [
        f"{made.name} was made under {earlier}. Restored, the server unlocks with that phrase, "
        f"and the current one ({current}) no longer does. Go on? [y/N] "
    ]
    assert prompts == [None, f"the replaced keyring's phrase ({current}): "]
    (aside,) = keyed_config.data_dir.glob("before-restore-*")
    assert capsys.readouterr().out.splitlines() == [
        f"restored {made.name}; what it replaced is in {aside}",
        "start the server and unlock it: it opens the restored database, migrating it if needed",
    ]
    assert master.read_keyring(keyed_config.keyring_path).master_id == master.key_id(master_key)
    assert journaled.opens(keyed_config.documents_dir / "r1.mkr", old_documents, "r1")
    assert _queued(keyed_config) == [("db.restore", {"name": made.name, "aside": aside.name})]
