import os

import pytest

from moolakata import words as msg
from moolakata.config import RefuseStart
from moolakata.keys import cli, master, phrase
from moolakata.store import maintenance


def test_phrase_matches_bip39_vectors():
    assert phrase.to_words(bytes(16)) == ["abandon"] * 11 + ["about"]
    assert " ".join(phrase.to_words(bytes([0x7F] * 16))) == (
        "legal winner thank year wave sausage worth useful legal winner thank yellow"
    )
    assert " ".join(phrase.to_words(bytes([0x80] * 16))) == (
        "letter advice cage absurd amount doctor acoustic avoid letter advice cage above"
    )


def test_phrase_reads_back_with_four_letter_prefixes_and_any_case():
    key = os.urandom(16)
    words = phrase.to_words(key)
    assert phrase.from_words(" ".join(words).upper()) == key
    assert phrase.from_words([w[:4] for w in words]) == key


def test_phrase_catches_mistakes():
    words = phrase.to_words(bytes(16))
    with pytest.raises(phrase.PhraseError, match="12 words"):
        phrase.from_words(words[:11])
    with pytest.raises(phrase.PhraseError, match="not in the word list"):
        phrase.from_words(["zzzz", *words[1:]])
    with pytest.raises(phrase.PhraseError, match="do not check out"):
        phrase.from_words(["zoo", *words[1:]])


def test_fingerprint_form():
    fp = master.fingerprint(bytes(16))
    assert fp.startswith("mk-") and "…" in fp and len(fp) == 12
    assert master.key_id(bytes(16)) == master.key_id(bytes(16))


def test_a_keyring_is_all_that_is_written_and_only_once(keyed_config, master_key, tmp_path):
    """S15.4: the master key is the phrase; nothing but the wrapped data key is written."""
    ring = keyed_config.keyring_path
    assert ring.exists() and os.stat(ring).st_mode & 0o777 == 0o600
    written = {p.name for p in tmp_path.rglob("*") if p.is_file()}
    assert written == {"keyring"}
    assert master_key.hex() not in ring.read_text()
    assert " ".join(phrase.to_words(master_key)) not in ring.read_text()
    with pytest.raises(RefuseStart, match="already exists"):
        master.create_keyring(keyed_config, os.urandom(16))
    assert master.unlock_keys(keyed_config, master_key).master_id == master.key_id(master_key)
    assert cli.fingerprint_of(keyed_config) == master.fingerprint(master_key)


def test_a_wrong_phrase_does_not_unlock_the_keys(keyed_config):
    with pytest.raises(master.WrongPhrase, match="wrapped by"):
        master.unlock_keys(keyed_config, os.urandom(16))


def test_verify_compares_without_changing_anything(keyed_config, master_key):
    seen = []
    before = keyed_config.keyring_path.read_bytes()
    assert cli.verify(
        keyed_config,
        ask=lambda _: " ".join(phrase.to_words(master_key)),
        say=lambda _: None,
        record=lambda kid, ok: seen.append(ok),
    )
    assert not cli.verify(
        keyed_config,
        ask=lambda _: " ".join(phrase.to_words(bytes(16))),
        say=lambda _: None,
        record=lambda kid, ok: seen.append(ok),
    )
    assert not cli.verify(keyed_config, ask=lambda _: "three words only", say=lambda _: None)
    assert seen == [True, False] and keyed_config.keyring_path.read_bytes() == before


def test_host_commands_queue_what_they_did_for_activity(keyed_config):
    """A one-off container has no phrase to open the database with: what it did waits in a
    queue the server takes at its next unlock (S15.7.4)."""
    maintenance.queue_host_event(keyed_config, "key.verified", {"fingerprint": "mk-1"})
    maintenance.queue_host_event(keyed_config, "key.rotated", {"from": "mk-1", "to": "mk-2"})
    queued = keyed_config.data_dir / maintenance.HOST_EVENTS
    assert os.stat(queued).st_mode & 0o777 == 0o600
    taken = maintenance.take_host_events(keyed_config)
    assert [e["kind"] for e in taken] == ["key.verified", "key.rotated"]
    assert taken[1]["detail"] == {"from": "mk-1", "to": "mk-2"} and taken[0]["at"]
    assert not queued.exists()
    # Until they are recorded the taken events stay, and are taken again; a line
    # appended meanwhile starts a new queue.
    maintenance.queue_host_event(keyed_config, "db.backup", {"name": "b"})
    assert [e["kind"] for e in maintenance.take_host_events(keyed_config)] == [
        "key.verified",
        "key.rotated",
    ]
    maintenance.host_events_taken(keyed_config)
    assert [e["kind"] for e in maintenance.take_host_events(keyed_config)] == ["db.backup"]
    maintenance.host_events_taken(keyed_config)
    assert maintenance.take_host_events(keyed_config) == []


def test_rotate_through_the_running_server_needs_no_old_phrase(store, keyed_config, master_key):
    """S15.7.1: the running server holds the data key, so a lost phrase can be replaced while
    it is up; the keyring records the old key."""
    from moolakata.store import reencrypt as journaled

    new_key = os.urandom(16)
    store2, outcomes = maintenance.rotate_running(keyed_config, store, new_key)
    assert outcomes == {}
    assert journaled.journal(keyed_config)["why"] == "rotation", "it re-encrypts at the unlock"
    assert store2.keys.master_id == master.key_id(new_key) and store2.db is store.db
    ring = master.read_keyring(keyed_config.keyring_path)
    assert [p.master_id for p in ring.previous] == [master.key_id(master_key)]
    assert master.unlock_keys(keyed_config, new_key).keys.database == store.keys.keys.database
    with pytest.raises(master.WrongPhrase):
        master.unlock_keys(keyed_config, master_key)
    with pytest.raises(RefuseStart, match="re-encryption is pending"):
        maintenance.rotate_running(keyed_config, store2, os.urandom(16))


def test_reencrypt_offline_asks_each_copy_its_choice():
    """`keys reencrypt` with the server stopped (S15.7.2): Enter re-encrypts, 'd' deletes, 'l'
    leaves."""
    answers = iter(["", "d", "l"])
    found = [
        {"name": n, "kind": "backup", "made": "2026-10-01T00:00:00", "bytes": 0, "opens": "current"}
        for n in ("a", "b", "c")
    ]
    assert cli.ask_copies(found, ask=lambda _: next(answers), say=lambda _: None) == {
        "a": "reencrypt",
        "b": "delete",
        "c": "leave",
    }


def test_a_break_glass_code_works_once_for_fifteen_minutes(monkeypatch):
    """S15.5.2: the code stands in for a lost phrase once; typed any case, with or without its
    dashes; a new one replaces the last; it expires."""
    import time

    from moolakata.keys import breakglass

    bg = breakglass.BreakGlass()
    assert not bg.use("BG-0000-0000")
    code, _ = bg.issue()
    assert code.startswith("BG-") and len(code) == 12
    assert not bg.use("BG-AAAA-AAAA")
    assert bg.use(code.lower().replace("-", " "))
    assert not bg.use(code), "used once"
    first, _ = bg.issue()
    second, _ = bg.issue()
    assert not bg.use(first) and bg.use(second)
    late, _ = bg.issue()
    now = time.monotonic()
    monkeypatch.setattr(breakglass.time, "monotonic", lambda: now + breakglass.LIFE + 1)
    assert not bg.use(late)


def test_db_shell_under_run_asks_before_it_shows_anything(keyed_config, monkeypatch):
    """As its container's first process, Docker's log keeps what it prints."""
    import argparse

    from moolakata.store import cli as db_cli

    monkeypatch.setattr(db_cli, "configured", lambda _: keyed_config)
    monkeypatch.setattr(os, "getpid", lambda: 1)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    monkeypatch.setattr(db_cli, "read_phrase", lambda: pytest.fail("asked for the phrase"))
    assert db_cli._shell(argparse.Namespace(config=None)) == 1


# ---------- the `keys` commands, run in-process on a data folder (S15.4, S15.6, S15.7) ----------


def _args(config, tmp_path, **flags):
    """The command line's arguments, with --config naming a file for this data folder."""
    import argparse

    path = tmp_path / "moolakata.toml"
    path.write_text(
        f'[server]\nname = "test"\n[paths]\ndata = "{config.data_dir}"\n'
        f'backups = "{config.backup_dir}"\nsocket = "{config.socket_path}"\n'
    )
    return argparse.Namespace(config=str(path), **flags)


def _queued(config) -> list[tuple[str, dict]]:
    taken = maintenance.take_host_events(config)
    maintenance.host_events_taken(config)
    return [(e["kind"], e["detail"]) for e in taken]


def _a_copy(config):
    """A backup on the host as the copies' list finds it: its keyring is all a choice needs."""
    import shutil

    copy = config.backup_dir / "moolakata-20261001-000000"
    copy.mkdir(parents=True)
    shutil.copy(config.keyring_path, copy / "keyring")
    return copy


def _typed(monkeypatch, words: str) -> None:
    """What is typed at the hidden prompt."""
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: words)


def test_keys_fingerprint_prints_it_and_queues_it(keyed_config, master_key, tmp_path, capsys):
    assert cli._fingerprint_cmd(_args(keyed_config, tmp_path)) == 0
    fp = master.fingerprint(master_key)
    assert capsys.readouterr().out == fp + "\n"
    assert _queued(keyed_config) == [("key.fingerprint-shown", {"fingerprint": fp})]


def test_keys_verify_says_whether_the_phrase_matches(
    keyed_config, master_key, tmp_path, monkeypatch, capsys
):
    args, fp = _args(keyed_config, tmp_path), master.fingerprint(master_key)
    _typed(monkeypatch, " ".join(phrase.to_words(master_key)))
    assert cli._verify_cmd(args) == 0
    assert capsys.readouterr().out == f"match: the phrase is the key {fp}\n"
    other = os.urandom(16)
    _typed(monkeypatch, " ".join(phrase.to_words(other)))
    assert cli._verify_cmd(args) == 1
    assert capsys.readouterr().out == (
        f"no match: these words are {master.fingerprint(other)}, not this server's key {fp}\n"
    )
    _typed(monkeypatch, "not a phrase")
    assert cli._verify_cmd(args) == 1
    assert capsys.readouterr().out.startswith("not a valid phrase: ")
    assert _queued(keyed_config) == [
        ("key.verified", {"fingerprint": fp}),
        ("key.verify-failed", {"fingerprint": fp}),
    ], "a phrase that is not one names no key"
    said = []
    assert cli.verify(  # with nothing to record it to
        keyed_config, ask=lambda _: " ".join(phrase.to_words(master_key)), say=said.append
    )
    assert said == [f"match: the phrase is the key {fp}"]


def test_keys_unlock_and_break_glass_need_a_running_server(
    keyed_config, master_key, tmp_path, monkeypatch, capsys
):
    args = _args(keyed_config, tmp_path)
    _typed(monkeypatch, " ".join(phrase.to_words(master_key)))
    assert cli._unlock_cmd(args) == 1
    no_socket = f"refused: no server is running here (no socket at {keyed_config.socket_path})"
    assert capsys.readouterr().out == no_socket + "\n"
    assert _queued(keyed_config) == [("key.unlock-refused", {})]
    assert cli._break_glass_cmd(args) == 1
    assert capsys.readouterr().out == no_socket + "\n"
    assert _queued(keyed_config) == [], "the server records a break-glass code itself"


class _Answer:
    def __init__(self, status: int, body):
        self.status_code, self._body = status, body
        self.text = body if isinstance(body, str) else ""

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not JSON")
        return self._body


def _host(monkeypatch, *answers):
    """The running server's socket, answering in turn; what was asked is kept."""
    from contextlib import contextmanager

    from moolakata import host

    asked, left = [], list(answers)

    class Client:
        def post(self, path, json=None):
            asked.append(("POST", path, json))
            return left.pop(0)

        def get(self, path):
            asked.append(("GET", path, None))
            return left.pop(0)

    @contextmanager
    def client(config, timeout=30):
        yield Client()

    monkeypatch.setattr(host, "client", client)
    return asked


def test_keys_unlock_and_break_glass_say_why_the_server_refused(keyed_config, monkeypatch):
    words = " ".join(phrase.to_words(os.urandom(16)))
    said = []
    wrong = {"field": "phrase", "code": "phrase-wrong", "message": msg.text("phrase-wrong")}
    _host(monkeypatch, _Answer(403, {"detail": "Phrase must be this", "errors": [wrong]}))
    assert cli.unlock(keyed_config, ask=lambda _: words, say=said.append) == 1
    _host(monkeypatch, _Answer(503, "Service Unavailable"))
    assert cli.break_glass(keyed_config, say=said.append) == 1
    assert said == [
        "refused: " + msg.text("phrase-wrong"),
        "refused: Service Unavailable",
    ]


def test_keys_unlock_hands_over_the_phrase_and_queues_nothing_itself(
    keyed_config, master_key, tmp_path, monkeypatch, capsys
):
    """The server records an unlock however it came (S15.4.7): the command adds nothing."""
    _typed(monkeypatch, " ".join(phrase.to_words(master_key)))
    _host(monkeypatch, _Answer(200, {"locked": False, "fingerprint": "mk-here"}))
    assert cli._unlock_cmd(_args(keyed_config, tmp_path)) == 0
    assert capsys.readouterr().out == "unlocked: mk-here\n"
    assert _queued(keyed_config) == []


def test_keys_unlock_follows_a_reencryption_to_its_end(keyed_config, master_key, monkeypatch):
    """S15.7.2: a re-encryption runs before the server serves; the command shows each stage
    and each hundredth of its progress once, and ends with how it ended."""
    import time

    monkeypatch.setattr(time, "sleep", lambda s: None)
    words = " ".join(phrase.to_words(master_key))

    def going(stage, done=0, total=0):
        return _Answer(200, {"reencrypting": {"stage": stage, "done": done, "total": total}})

    asked = _host(
        monkeypatch,
        going("database"),
        going("database"),  # no news: nothing said
        going("documents", 120, 400),
        going("documents", 150, 400),  # the same hundredth
        _Answer(200, {"locked": False, "fingerprint": "mk-new"}),
    )
    said = []
    assert cli.unlock(keyed_config, ask=lambda _: words, say=said.append) == 0
    assert said == [
        "the phrase opened the keyring: re-encrypting under a new data key first",
        "  database",
        "  documents 120 of 400",
        "unlocked: mk-new",
    ]
    assert asked[0] == ("POST", "/host/unlock", {"phrase": words})
    assert {a[:2] for a in asked[1:]} == {("GET", "/host/unlock")}
    said.clear()
    _host(monkeypatch, going("database"), _Answer(200, {"locked": True, "error": "disk full"}))
    assert cli.unlock(keyed_config, ask=lambda _: words, say=said.append) == 1
    assert said[-1] == "refused: disk full"
    _host(monkeypatch, going("database"), _Answer(200, {"locked": True}))
    assert cli.unlock(keyed_config, ask=lambda _: words, say=said.append) == 1
    assert said[-1] == "refused: the re-encryption did not finish"


def test_keys_reencrypt_with_the_server_stopped(
    store, keyed_config, master_key, tmp_path, monkeypatch, capsys
):
    """`moolakata keys reencrypt` (S15.7.2): the phrase typed, each copy left, deleted or
    re-encrypted as the flag says, a document file under neither key set aside, and what it
    did queued for Activity."""
    copy = _a_copy(keyed_config)
    store.db.dispose()
    keyed_config.documents_dir.mkdir(parents=True, exist_ok=True)
    (keyed_config.documents_dir / "Docmt_x.mkr").write_bytes(b"MKR1 not a document's file")
    before = keyed_config.keyring_path.read_text()
    _typed(monkeypatch, " ".join(phrase.to_words(master_key)))
    flags = {"reencrypt_all": False, "delete_old": False, "leave_all": True}
    assert cli._reencrypt_cmd(_args(keyed_config, tmp_path, **flags)) == 0
    lines = capsys.readouterr().out.splitlines()
    heading = "1 copies on this host (the host's own snapshots and backups are not here):"
    assert lines[:5] == [
        "",
        heading,
        "Re-encrypted under a new data key.",
        "  document file set aside, opening under neither key: Docmt_x.mkr",
        f"  {copy.name}: left",
    ]
    # The backup the run makes first is re-encrypted with the rest (S15.7.2).
    (made,) = [p.name for p in maintenance.backups(keyed_config) if p != copy]
    assert lines[5:] == [f"  {made}: re-encrypted"]
    assert keyed_config.keyring_path.read_text() != before and copy.exists()
    ((kind, detail),) = _queued(keyed_config)
    assert kind == "keys.reencrypted"
    assert detail == {
        "why": "host",
        "documentsSetAside": 1,
        "secretsSetAside": 0,
        "copies": {copy.name: "left", made: "re-encrypted"},
    }


def test_keys_reencrypt_asks_for_the_right_phrase_and_each_copys_choice(
    keyed_config, master_key, monkeypatch
):
    from moolakata.store import reencrypt

    copy = _a_copy(keyed_config)
    run = []
    monkeypatch.setattr(
        reencrypt, "at_once", lambda *a: run.append(a[2:]) or {"copies": {copy.name: "deleted"}}
    )
    with pytest.raises(RefuseStart, match="not a valid phrase: "):
        cli.reencrypt_offline(keyed_config, ask_hidden=lambda _: "three words only")
    other = " ".join(phrase.to_words(os.urandom(16)))
    with pytest.raises(RefuseStart, match="wrapped by"):
        cli.reencrypt_offline(keyed_config, ask_hidden=lambda _: other)
    said, prompts = [], []
    done = cli.reencrypt_offline(
        keyed_config,
        ask=lambda p: prompts.append(p) or "d",
        say=said.append,
        ask_hidden=lambda _: " ".join(phrase.to_words(master_key)),
    )
    assert prompts == ["    [R]e-encrypt, [d]elete or [l]eave (R): "]
    assert said[0] == "\n1 copies on this host (the host's own snapshots and backups are not here):"
    assert said[1].startswith(f"  {copy.name} (backup, ")
    assert said[1].endswith(": can be re-encrypted")
    assert run == [({copy.name: "delete"}, "host")]
    assert said[2:] == ["Re-encrypted under a new data key.", f"  {copy.name}: deleted"]
    assert done == {"copies": {copy.name: "deleted"}}
    # One already scheduled runs with the choices made then, asking none.
    reencrypt.schedule(keyed_config, {copy.name: "leave"}, None, "settings")
    prompts.clear()
    cli.reencrypt_offline(
        keyed_config,
        ask=prompts.append,
        say=lambda _: None,
        ask_hidden=lambda _: " ".join(phrase.to_words(master_key)),
    )
    assert prompts == [] and run[-1] == ({}, "host")


def test_each_copy_is_described_by_how_it_opens():
    """The copies' list (S15.7.1): none asks nothing; `--…-all` answers for each unasked; an
    unknown answer re-encrypts, the default."""
    said = []
    assert cli.ask_copies([], ask=None, say=said.append) == {}
    assert said == []
    found = [
        {"name": n, "kind": "backup", "made": "2026-10-01T00:00:00", "bytes": 3 << 20, "opens": o}
        for n, o in (("a", "phrase"), ("b", "previous"), ("c", "unknown"))
    ]
    found[1]["masterKey"] = "mk-old"
    every = cli.ask_copies(found, ask=None, say=said.append, all_="leave")
    assert every == dict.fromkeys("abc", "leave")
    assert len(said) == 1, "the heading alone"
    said.clear()
    asked = cli.ask_copies(found, ask=lambda _: "x", say=said.append)
    assert asked == dict.fromkeys("abc", "reencrypt")
    assert said[1:] == [
        "  a (backup, 2026-10-01, 3 MB): under an earlier data key, this phrase: can be "
        "re-encrypted",
        "  b (backup, 2026-10-01, 3 MB): under an earlier phrase (mk-old): left or deleted",
        "  c (backup, 2026-10-01, 3 MB): its keyring cannot be read",
    ]


def _parsed(*argv: str):
    from moolakata.main import parser

    return parser().parse_args(["keys", *argv])


def test_each_keys_command_runs_its_own_function_and_keys_alone_is_refused(capsys):
    """The command line reaches each `keys` command by its name; a bare `keys` names no
    command, so it is refused rather than run as some default, and the refusal lists the
    commands there are."""
    for name, func in (
        ("fingerprint", cli._fingerprint_cmd),
        ("verify", cli._verify_cmd),
        ("reencrypt", cli._reencrypt_cmd),
        ("unlock", cli._unlock_cmd),
        ("break-glass", cli._break_glass_cmd),
    ):
        assert _parsed(name).func is func, name
    with pytest.raises(SystemExit) as refused:
        _parsed()
    assert refused.value.code == 2
    error = capsys.readouterr().err.splitlines()[-1]
    assert error.endswith(
        "error: the following arguments are required: "
        "{fingerprint,verify,reencrypt,unlock,break-glass}"
    )


def test_keys_reencrypt_takes_at_most_one_answer_for_every_copy():
    """`--reencrypt-all`, `--delete-old` and `--leave-all` (S15.7.2) are switches taking no
    value, one at most; none given asks each copy, so each is then off."""
    flags = ("reencrypt_all", "delete_old", "leave_all")
    none = _parsed("reencrypt")
    assert {f: getattr(none, f) for f in flags} == dict.fromkeys(flags, False)
    for given in flags:
        args = _parsed("reencrypt", "--" + given.replace("_", "-"))
        assert {f: getattr(args, f) for f in flags} == {f: f == given for f in flags}
    with pytest.raises(SystemExit):
        _parsed("reencrypt", "--delete-old", "--leave-all")


def test_keys_help_says_what_each_command_and_switch_does(capsys):
    """The host's operator learns the `keys` commands (S15) from `--help`: each command and
    each of reencrypt's switches is listed with what it does."""
    from moolakata.main import parser

    def shown(*argv: str) -> str:
        with pytest.raises(SystemExit):
            parser().parse_args([*argv, "--help"])
        return " ".join(capsys.readouterr().out.split())  # as one line, however it wraps

    assert "keys the master key: its recovery phrase and the keyring (S15)" in shown()
    listed = shown("keys")
    for line in (
        "fingerprint print the fingerprint of the key in use",
        "verify check a typed phrase against the keyring",
        "reencrypt a new data key for everything, with the server stopped (S15.7.2)",
        "unlock unlock the server running on this host",
        "break-glass a code to rotate a lost phrase in Settings › Key Storage (the running server)",
    ):
        assert line in listed
    switches = shown("keys", "reencrypt")
    for line in (
        "--reencrypt-all re-encrypt every copy on the host",
        "--delete-old delete every copy on the host",
        "--leave-all leave every copy as it is",
    ):
        assert line in switches


# ---------- the keyring, the phrase and the welcome's offers at their edges (S15.4) ----------


def test_a_keyring_that_isnt_one_refuses_the_start(keyed_config):
    path = keyed_config.keyring_path
    for text, why in (
        ('{"format": "something else"}', "not a keyring"),
        ("{not json", "Expecting property name"),
        ('{"format": "' + master.KEYRING_FORMAT + '"}', "'masterKeyId'"),
    ):
        path.write_text(text)
        with pytest.raises(RefuseStart, match=f"the keyring {path} cannot be read: ") as e:
            master.read_keyring(path)
        assert why in str(e.value), text


def test_a_keyring_changed_on_disk_does_not_unwrap(keyed_config, master_key):
    """The right phrase over a wrapped key that was changed: refused, never a wrong key."""
    import dataclasses

    ring = master.read_keyring(keyed_config.keyring_path)
    flipped = bytes([ring.wrapped[0] ^ 1]) + ring.wrapped[1:]
    with pytest.raises(ValueError) as e:
        master.unwrap(master_key, dataclasses.replace(ring, wrapped=flipped))
    # A host command shows it as its refusal (S15.7.2), so it is pinned whole.
    assert str(e.value) == "the master key does not unwrap the data key"


def test_a_keyring_the_start_cant_use_is_refused_in_these_words(keyed_config):
    """What the admin reads when the start is refused (S13.6, S15.4.5): a missing keyring says
    how to bring one back or start again; a file that isn't one says so; and a field that isn't
    strict base64 is refused, never read by skipping what isn't base64."""
    import json

    path = keyed_config.keyring_path
    good = json.loads(path.read_text())
    path.unlink()
    with pytest.raises(RefuseStart) as e:
        master.read_keyring(path)
    assert str(e.value) == (
        f"the keyring {path} is missing; restore it from a backup, or, on a new server, "
        "empty the data directory and open the page, whose welcome makes the key"
    )
    path.write_text('{"format": "something else"}')
    with pytest.raises(RefuseStart) as e:
        master.read_keyring(path)
    assert str(e.value) == f"the keyring {path} cannot be read: not a keyring"
    for field in ("nonce", "wrapped"):
        damaged = dict(good, **{field: good[field][:8] + "!" + good[field][8:]})
        path.write_text(json.dumps(damaged))
        with pytest.raises(RefuseStart) as e:
            master.read_keyring(path)
        assert str(e.value) == (
            f"the keyring {path} cannot be read: Only base64 data is allowed"
        ), field


def test_a_keyring_written_for_the_servers_account_is_given_to_it(keyed_config, monkeypatch):
    """Written by a one-off container as root, it is handed to the server's account."""
    given = []
    monkeypatch.setattr(master.os, "chown", lambda p, u, g: given.append((p.name, u, g)))
    ring = master.read_keyring(keyed_config.keyring_path)
    master.write_keyring(keyed_config.keyring_path, ring, owner=cli.SERVER_UID)
    assert given == [(keyed_config.keyring_path.name + ".new", 10001, 10001)]
    assert master.read_keyring(keyed_config.keyring_path) == ring


def test_a_phrase_is_of_128_bits_from_the_shipped_list_only(monkeypatch):
    with pytest.raises(ValueError, match="a recovery phrase holds exactly 128 bits"):
        phrase.to_words(bytes(15))
    monkeypatch.setattr(phrase, "WORDS_SHA256", "0" * 64)
    phrase.wordlist.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="the shipped BIP39 word list has been changed"):
            phrase.wordlist()
    finally:
        monkeypatch.undo()
        phrase.wordlist.cache_clear()
    assert len(phrase.wordlist()) == 2048


def test_the_welcomes_phrases_on_offer_are_bounded_and_last_an_hour(monkeypatch):
    """S15.4.4: at most KEEP on offer, a new one past them dropping the oldest; an hour each."""
    import time

    from moolakata.keys import welcome

    now = [time.monotonic()]  # an offer's own clock is the real one
    monkeypatch.setattr(welcome.time, "monotonic", lambda: now[0])
    offers = welcome.Phrases()
    tokens = [offers.offer()[0] for _ in range(welcome.KEEP + 1)]
    assert offers.get(tokens[0]) is None, "the oldest dropped"
    assert all(offers.get(t) is not None for t in tokens[1:])
    now[0] += welcome.LIFE + 1
    assert all(offers.get(t) is None for t in tokens)


def test_keys_reencrypt_answers_every_copy_as_its_switch_says_or_asks_each(
    keyed_config, master_key, tmp_path, monkeypatch
):
    """`--reencrypt-all`, `--delete-old` and `--leave-all` (S15.7.2) each answer for every copy
    unasked; with none given, each copy is asked. The run itself is stood in for: the real one
    takes seconds, and its choices are all this rule needs."""
    import io

    from moolakata.store import reencrypt

    copy = _a_copy(keyed_config)
    run = []
    monkeypatch.setattr(
        reencrypt, "at_once", lambda config, key, choices, why: run.append(choices) or {}
    )
    _typed(monkeypatch, " ".join(phrase.to_words(master_key)))
    flags = ("reencrypt_all", "delete_old", "leave_all")
    for given, answer in zip(flags, ("reencrypt", "delete", "leave"), strict=True):
        args = _args(keyed_config, tmp_path, **{f: f == given for f in flags})
        assert cli._reencrypt_cmd(args) == 0
        assert run.pop() == {copy.name: answer}, given
    monkeypatch.setattr("sys.stdin", io.StringIO("d\n"))
    args = _args(keyed_config, tmp_path, **dict.fromkeys(flags, False))
    assert cli._reencrypt_cmd(args) == 0
    assert run == [{copy.name: "delete"}]


# ---------- the keys' ids and the keyring's file (S15.3) ----------


def test_a_data_key_id_is_the_first_16_hex_digits_of_its_labeled_hash():
    """S15.3.5: `SHA-256("moolakata data key id" ‖ data key)`, its first 16 hex digits, as a
    keyring records it, so every copy's keyring names its data key the same way."""
    import hashlib

    key = bytes(range(32))
    expected = hashlib.sha256(b"moolakata data key id" + key).hexdigest()[:16]
    assert master.data_key_id(key) == expected and len(expected) == 16


def test_a_master_key_id_is_the_first_16_hex_digits_of_its_labeled_hash():
    """S15.3.5: `SHA-256("moolakata key id" ‖ key)`, its first 16 hex digits."""
    import hashlib

    key = bytes(range(16))
    expected = hashlib.sha256(b"moolakata key id" + key).hexdigest()[:16]
    assert master.key_id(key) == expected == "be76b4d89888396c"


# A keyring made under the master key bytes(range(16)) for the data key bytes(range(32, 64)),
# its nonce bytes(range(100, 112)).
_KNOWN_RING = """{
  "format": "moolakata-keyring-1",
  "masterKeyId": "be76b4d89888396c",
  "masterCreatedAt": "2026-01-02T03:04:05+00:00",
  "dataKeyCreatedAt": "2026-01-02T03:04:05+00:00",
  "nonce": "ZGVmZ2hpamtsbW5v",
  "wrapped": "CTPXWB3RgtonRrnBODHuCR74ICWRo6xb6+iVWRC5q7Us89U/LWbV4uH589hiNW7n",
  "dataKeyId": "0a4b694f2d3eac22",
  "previous": []
}
"""


def test_a_keyring_made_before_opens_to_the_same_data_key_and_keys():
    """Every copy and backup carries the keyring of its day and opens with the keys of its day
    for as long as it exists (S15.3, S14.6): so a keyring already written unwraps, under its
    master key, to the same data key, and that data key derives the same database, documents
    and secrets keys, each under its own label (S15.3.2), in every later version."""
    data_key = master.unwrap(bytes(range(16)), master.Keyring.from_json(_KNOWN_RING))
    assert data_key == bytes(range(32, 64))
    keys = master.DataKeys.derive(data_key)
    assert keys.database.hex() == (
        "c08c60d88512307de0755d62420e3ae25cfc53edf386996cbbb39c25d4cec873"
    )
    assert keys.documents.private_bytes_raw().hex() == (
        "3ce6d981838dde57e55a296f309e68765f3932348345de58bb1c0c8fa4ea8899"
    )
    assert keys.secrets.hex() == (
        "e1d446b10109ce452e9066543bfa797248b2e1744289d8aaa7da51595d884478"
    )


def test_a_keyrings_times_are_to_the_second(monkeypatch):
    import datetime as dt

    from moolakata import clock

    at = dt.datetime(2026, 1, 2, 3, 4, 5, 678901, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", at)
    assert master.now() == at.replace(microsecond=0)


def test_a_keyring_is_written_as_indented_json_and_reads_back():
    """The keyring file (S15.3) is JSON a person can read, two spaces deep, ending in a
    newline; read back it is the same keyring."""
    import datetime as dt

    at = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)
    ring = master.Keyring(
        "a1b2c3d4e5f60718",
        at,
        at.replace(day=3),
        bytes(12),
        b"\xff" * 3,
        (master.Previous("0011223344556677", at.replace(day=4)),),
        "8899aabbccddeeff",
    )
    assert ring.to_json() == (
        "{\n"
        f'  "format": "{master.KEYRING_FORMAT}",\n'
        '  "masterKeyId": "a1b2c3d4e5f60718",\n'
        '  "masterCreatedAt": "2026-01-02T03:04:05+00:00",\n'
        '  "dataKeyCreatedAt": "2026-01-03T03:04:05+00:00",\n'
        '  "nonce": "AAAAAAAAAAAAAAAA",\n'
        '  "wrapped": "////",\n'
        '  "dataKeyId": "8899aabbccddeeff",\n'
        '  "previous": [\n'
        "    {\n"
        '      "masterKeyId": "0011223344556677",\n'
        '      "rotatedAt": "2026-01-04T03:04:05+00:00"\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )
    assert master.Keyring.from_json(ring.to_json()) == ring


def test_a_data_key_is_wrapped_under_a_96_bit_nonce():
    """AES-GCM's standard nonce, 12 bytes, fresh for each wrapping."""
    data_key = os.urandom(32)
    ring = master.wrap(os.urandom(16), data_key, master.now(), master.now())
    assert len(ring.nonce) == 12
    assert ring.data_key_id == master.data_key_id(data_key)


# ---------- encrypted files and the server's own files (S11.9.6, S14.2) ----------


def _sealed(data: bytes, label: str | None = None):
    """The key and the encrypted file's bytes, sealed in one piece for the name "f"."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    from moolakata.keys import files

    key = X25519PrivateKey.generate()
    extra = {} if label is None else {"label": label}
    return key, b"".join(files.seal([data], key.public_key(), "f", **extra))


def _opened(path, key, label: str | None = None) -> bytes:
    from moolakata.keys import files

    extra = {} if label is None else {"label": label}
    return b"".join(files.open_stream(path, key, "f", **extra))


def test_a_files_associated_data_is_its_fields_each_length_prefixed():
    """S11.9.6.3: a chunk's associated data is the file's name and the chunk's number, each its
    length first (4 bytes, big-endian), so a name that holds any byte, a separator included,
    still reads back one way."""
    import struct

    from moolakata.keys import files

    assert files._aad("Docmt_01", 3) == struct.pack(">I", 8) + b"Docmt_01" + struct.pack(">I", 3)
    assert files._aad("a\x1f1", 2) != files._aad("a", 12)


def test_a_file_of_exactly_one_chunk_is_one_last_chunk(tmp_path):
    """S11.9.6.3: a full chunk goes out as not-last only once more follows, so a file of exactly
    64 KiB is its header and one chunk, flagged last."""
    from moolakata.keys import files

    data = os.urandom(files.CHUNK)
    key, sealed = _sealed(data)
    assert len(sealed) == files.HEADER + files.CHUNK + files.TAG
    path = tmp_path / "f.mkr"
    path.write_bytes(sealed)
    assert _opened(path, key) == data


def test_a_file_opens_only_under_its_own_salt_label_and_whole_last_chunk(tmp_path):
    """S11.9.6.2-3: the file's key is derived with its header's salt and the label of what it
    is, so a changed salt or another label does not open it; and a file cut back to a chunk's
    end is caught by the last-chunk flag."""
    from moolakata.keys import files

    path = tmp_path / "f.mkr"
    key, sealed = _sealed(b"a document")
    salt_at = len(files.MAGIC) + 32
    path.write_bytes(sealed[:salt_at] + bytes([sealed[salt_at] ^ 1]) + sealed[salt_at + 1 :])
    with pytest.raises(files.FileError):
        _opened(path, key)
    key, sealed = _sealed(b"a document", label="moolakata link document")
    path.write_bytes(sealed)
    assert _opened(path, key, label="moolakata link document") == b"a document"
    with pytest.raises(files.FileError):
        _opened(path, key)
    key, sealed = _sealed(os.urandom(files.CHUNK + 1))
    path.write_bytes(sealed[: files.HEADER + files.CHUNK + files.TAG])
    with pytest.raises(files.FileError):
        _opened(path, key)


def test_a_household_document_is_sealed_under_the_label_moolakata_document(tmp_path):
    """S15.3.2.2, S11.9.6.2: a household's own document takes the fixed label `moolakata
    document`, so a file sealed under it opens with the default, and one under any other label
    (`moolakata receipt` among them) does not."""
    from moolakata.keys import files

    path = tmp_path / "f.mkr"
    key, sealed = _sealed(b"a document", label="moolakata document")
    path.write_bytes(sealed)
    assert _opened(path, key) == b"a document"
    key, sealed = _sealed(b"a document", label="moolakata receipt")
    path.write_bytes(sealed)
    with pytest.raises(files.FileError):
        _opened(path, key)


def test_a_header_naming_another_chunk_size_is_refused(tmp_path):
    """S11.9.6.1: every file is sealed in 64 KiB chunks, so a header naming any other size is
    damaged and refused, even where its one short chunk would still open."""
    import struct

    from moolakata.keys import files

    path = tmp_path / "f.mkr"
    key, sealed = _sealed(b"a document")
    size_at = files.HEADER - 4
    assert sealed[size_at : files.HEADER] == struct.pack(">I", files.CHUNK)
    for size in (files.CHUNK + 1, files.CHUNK | 1 << 31, 1 << 31):
        path.write_bytes(sealed[:size_at] + struct.pack(">I", size) + sealed[files.HEADER :])
        with pytest.raises(files.FileError, match="does not open"):
            _opened(path, key)
    path.write_bytes(sealed)
    assert _opened(path, key) == b"a document"


def test_a_chunks_nonce_is_its_prefix_an_unsigned_4_byte_counter_and_the_last_flag():
    """S11.9.6.3, the counter big-endian and unsigned to its top value."""
    from moolakata.keys import files

    prefix = bytes(range(7))
    assert files._nonce(prefix, 1, False) == prefix + b"\x00\x00\x00\x01\x00"
    assert files._nonce(prefix, 2**32 - 1, True) == prefix + b"\xff\xff\xff\xff\x01"


def _looser(mode: int, allowed: int) -> bool:
    return bool(mode & 0o777 & ~allowed)


def test_a_private_folder_is_made_with_its_parents_and_never_looser_than_0700(
    tmp_path, monkeypatch
):
    """S14.2: made 0700 from the start, not set back after, under the usual umask; one found
    looser (made by an image or a restore) is set back."""
    import stat

    from moolakata.keys import files

    seen = []
    chmod = os.chmod

    def watched(path, mode):
        seen.append(stat.S_IMODE(os.stat(path).st_mode))
        chmod(path, mode)

    monkeypatch.setattr(os, "chmod", watched)
    umask = os.umask(0o022)
    try:
        made = files.private_folder(tmp_path / "a" / "b")
    finally:
        os.umask(umask)
    assert made == tmp_path / "a" / "b" and stat.S_IMODE(made.stat().st_mode) == 0o700
    assert not [m for m in seen if _looser(m, 0o700)], "never looser than 0700 on the way"
    chmod(made, 0o755)
    files.private_folder(made)
    assert stat.S_IMODE(made.stat().st_mode) == 0o700


def test_a_private_file_is_emptied_and_never_looser_than_0600(tmp_path, monkeypatch):
    """S14.2: opened to be written it is emptied unless asked not to, made 0600 from the start
    under the usual umask, and one left looser is set back."""
    import stat

    from moolakata.keys import files

    seen = []
    fchmod = os.fchmod

    def watched(fd, mode):
        seen.append(stat.S_IMODE(os.fstat(fd).st_mode))
        fchmod(fd, mode)

    monkeypatch.setattr(os, "fchmod", watched)
    umask = os.umask(0o022)
    try:
        os.close(files.open_private(tmp_path / "new"))
    finally:
        os.umask(umask)
    assert stat.S_IMODE((tmp_path / "new").stat().st_mode) == 0o600
    assert not [m for m in seen if _looser(m, 0o600)], "never looser than 0600 on the way"
    old = tmp_path / "old"
    old.write_bytes(b"old")
    old.chmod(0o644)
    os.close(files.open_private(old))
    assert old.read_bytes() == b"" and stat.S_IMODE(old.stat().st_mode) == 0o600
    old.write_bytes(b"old")
    fd = files.open_private(old, truncate=False)
    os.write(fd, b"n")
    os.close(fd)
    assert old.read_bytes() == b"nld"


def test_a_write_whose_source_fails_raises_the_sources_error_with_nothing_left(tmp_path):
    """S11.9.6.6: no half-written file is left, and the source's own error comes through, even
    when its temporary file is already gone."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    from moolakata.keys import files

    folder = tmp_path / "documents"

    def failing():
        yield b"part"
        for f in folder.iterdir():
            f.unlink()
        raise RuntimeError("the source failed")

    public = X25519PrivateKey.generate().public_key()
    with pytest.raises(RuntimeError, match="the source failed"):
        files.write(folder / "r.mkr", failing(), public, "r")
    assert list(folder.iterdir()) == []


def test_a_keyring_is_written_0600_under_the_usual_umask(keyed_config, tmp_path):
    """The keyring is the server account's alone from the moment it is written: 0600, as every
    file kept beside the database (S14.2)."""
    import stat

    ring = master.read_keyring(keyed_config.keyring_path)
    path = tmp_path / "elsewhere" / "keyring"
    path.parent.mkdir()
    umask = os.umask(0o022)
    try:
        master.write_keyring(path, ring)
    finally:
        os.umask(umask)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert master.read_keyring(path) == ring


def test_a_new_keyring_makes_its_data_directory_0700_or_uses_the_one_there(config, master_key):
    """S14.2, S15.4.4: the welcome makes the data directory the server's alone; one already
    there (made by an image, a volume) is used as it is."""
    import stat

    umask = os.umask(0o022)
    try:
        master.create_keyring(config, master_key)
    finally:
        os.umask(umask)
    assert stat.S_IMODE(config.data_dir.stat().st_mode) == 0o700
    config.keyring_path.unlink()
    ring = master.create_keyring(config, master_key)
    assert master.read_keyring(config.keyring_path) == ring


def test_a_wrong_word_is_named_by_its_place_and_a_failed_checksum_says_so():
    """The unlock page and `keys` show these as they are (S15.4.2): the place counts from 1."""
    words = phrase.to_words(bytes(16))
    with pytest.raises(phrase.PhraseError) as e:
        phrase.from_words(["zzzz", *words[1:]])
    assert str(e.value) == "word 1 ('zzzz') is not in the word list"
    with pytest.raises(phrase.PhraseError) as e:
        phrase.from_words([*words[:2], "zebrax", *words[3:]])
    assert str(e.value) == "word 3 ('zebrax') is not in the word list"
    with pytest.raises(phrase.PhraseError) as e:
        phrase.from_words(["zoo", *words[1:]])
    assert str(e.value) == "the words do not check out: one of them is probably wrong"


def test_a_secret_stored_opens_under_its_record_and_field():
    """S15.3.3: a secret sealed as stored (its associated data naming the record and field,
    unit-separated) still opens, under that record and field only."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from moolakata.keys import secrets

    secrets_key, dek = bytes(range(32)), bytes(range(32, 64))
    nonce, wrap_nonce = bytes(12), bytes([1] * 12)
    aad = b"moolakata secret\x1fPriceSource\x1fps_1\x1fapiKey"
    stored = secrets.Sealed(
        AESGCM(dek).encrypt(nonce, b"the key", aad),
        nonce,
        wrap_nonce + AESGCM(secrets_key).encrypt(wrap_nonce, dek, aad),
    )
    assert secrets.open_sealed(secrets_key, stored, "PriceSource", "ps_1", "apiKey") == "the key"
    with pytest.raises(secrets.SecretError):
        secrets.open_sealed(secrets_key, stored, "PriceSource", "ps_2", "apiKey")


def test_a_secret_is_sealed_under_96_bit_nonces():
    """AES-GCM's standard nonce (S15.3.3), for the value and for its wrapped data key."""
    from moolakata.keys import secrets

    sealed = secrets.seal(bytes(32), "value", "Setting", "smtp", "password")
    assert len(sealed.nonce) == 12
    assert len(sealed.wrappedKey) == 12 + 32 + 16  # nonce, data key, tag


def test_a_welcome_phrases_token_is_256_random_bits():
    """S15.4.4: the token its browser holds is 32 random bytes, URL-safe base64 unpadded."""
    from moolakata.keys import welcome

    token, _ = welcome.Phrases().offer()
    assert len(token) == 43 and set(token) <= set(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    )


def test_a_welcome_phrase_is_gone_at_the_hours_instant(monkeypatch):
    """S15.4.4: a phrase is held for an hour, as the connector's welcome holds its own; from
    that instant on it is gone."""
    import functools

    from moolakata.keys import welcome

    now = [1000.0]
    monkeypatch.setattr(welcome.time, "monotonic", lambda: now[0])
    # An offer's own clock was bound at import, so it is given the set one too: on a real
    # instant the hour's end can land a rounding either side, `(m + 3600) - m != 3600`.
    monkeypatch.setattr(welcome, "Offer", functools.partial(welcome.Offer, made=now[0]))
    offers = welcome.Phrases()
    token, made = offers.offer()
    now[0] = 1000.0 + welcome.LIFE - 1
    assert offers.get(token) is made
    now[0] = 1000.0 + welcome.LIFE
    assert offers.get(token) is None
