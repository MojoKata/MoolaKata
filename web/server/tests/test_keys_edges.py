"""The `keys` commands and the break-glass code at their edges (requirements S15.4, S15.5.2,
S15.6.5, S15.7): what a command asks and says on the host's terminal, and when a code is
taken."""

import datetime as dt
import json
import os
from contextlib import contextmanager

from moolakata import clock, host
from moolakata.keys import breakglass, cli, master, phrase

PROMPT = "recovery phrase (12 words): "


# ---------- the break-glass code (S15.5.2) ----------


def test_a_break_glass_code_is_taken_with_or_without_its_bg_in_front():
    """The code is shown as `BG-XXXX-XXXX`; the `BG` only marks it as one, so it is taken typed
    without it too, in any case, with or without its dashes."""
    bg = breakglass.BreakGlass()
    code, _ = bg.issue()
    assert bg.use(code[3:].lower())
    code, _ = bg.issue()
    assert bg.use(code[3:].replace("-", ""))


def test_a_break_glass_code_whose_body_starts_with_bg_is_taken_every_way(monkeypatch):
    """A body may itself start with BG (`BG-BGNQ-T9PH`): typed whole, without its own `BG`, or
    without its dashes too, it is still the code."""
    letters = iter("BGNQT9PH" * 4)
    monkeypatch.setattr(breakglass.secrets, "choice", lambda _alphabet: next(letters))
    bg = breakglass.BreakGlass()
    for typed in (
        lambda c: c,
        lambda c: c[3:],
        lambda c: c[3:].replace("-", ""),
        lambda c: c.replace("-", "").lower(),
    ):
        code, _ = bg.issue()
        assert code == "BG-BGNQ-T9PH"
        assert bg.use(typed(code)), typed(code)


def test_a_break_glass_code_is_told_to_expire_15_minutes_after_it_is_issued(monkeypatch):
    at = dt.datetime(2026, 12, 3, 14, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", at)
    _, until = breakglass.BreakGlass().issue()
    assert until == at + dt.timedelta(minutes=15)


def test_a_break_glass_code_is_expired_from_its_15th_minute_on(monkeypatch):
    """An expiry counts from its instant on: at exactly 15 minutes the code is refused."""
    now = [1000.0]
    monkeypatch.setattr(breakglass.time, "monotonic", lambda: now[0])
    bg = breakglass.BreakGlass()
    code, _ = bg.issue()
    now[0] += breakglass.LIFE
    assert not bg.use(code)
    now[0] = 1000.0
    code, _ = bg.issue()
    now[0] += breakglass.LIFE - 0.001
    assert bg.use(code), "taken up to its last instant"


def test_a_break_glass_takes_no_code_before_it_issues_one_by_either_of_its_guards(monkeypatch):
    """Until a code is issued none is taken (S15.5.2), and each of the two guards holds on its
    own: no code on issue, whatever the clock reads (a monotonic clock's zero is undefined, so
    it may read below it); and a code's expiry, which before any issue is the clock's zero, so
    even a hash set without an issue is refused from that instant on."""
    now = [-1.0]
    monkeypatch.setattr(breakglass.time, "monotonic", lambda: now[0])
    assert not breakglass.BreakGlass().use("BG-0000-0000")
    bg = breakglass.BreakGlass()
    bg._hash = breakglass._hash("BG-0000-0000")
    for now[0] in (0.0, 1000.0):
        assert not bg.use("BG-0000-0000"), now[0]


def _host(monkeypatch, *answers):
    """The running server's socket, answering in turn; each client's config, each path asked and
    each pause (`time.sleep`) are kept, in order. How long a client or a pause waits is a tuning
    value no requirement names, so it isn't kept."""
    import time

    asked, left = [], list(answers)

    class Client:
        def post(self, path, json=None):
            asked.append(("POST", path))
            return left.pop(0)

        def get(self, path):
            asked.append(("GET", path))
            return left.pop(0)

    @contextmanager
    def client(config, timeout=None):
        asked.append(("client", config))
        yield Client()

    monkeypatch.setattr(host, "client", client)
    monkeypatch.setattr(time, "sleep", lambda s: asked.append(("sleep",)))
    return asked


class _Answer:
    def __init__(self, body):
        self.status_code, self._body = 200, body

    def json(self):
        return self._body


def test_keys_break_glass_shows_the_code_and_the_minute_it_ends_in_utc(keyed_config, monkeypatch):
    """S15.5.2: the code, where it goes, the hour and minute it ends (UTC) and that every admin
    is told."""
    asked = _host(
        monkeypatch, _Answer({"code": "BG-ABCD-EFGH", "expiresAt": "2026-12-03T09:05:30+00:00"})
    )
    said = []
    assert cli.break_glass(keyed_config, say=said.append) == 0
    assert asked == [("client", keyed_config), ("POST", "/host/keys/break-glass")]
    assert said == [
        "BG-ABCD-EFGH\n\nType it into Settings › Key Storage › Rotate, in place of the current "
        "phrase, before 09:05 UTC. It works once, for 15 minutes; every admin is told it was "
        "asked for."
    ]


# ---------- what the phrase's commands ask on the terminal (S15.4, S15.6.5, S15.7.2) ----------


def test_the_phrase_is_asked_for_by_name_with_echo_off(master_key, monkeypatch):
    """Every command that needs the phrase asks for it, hidden, saying what to type."""
    prompts = []
    words = " ".join(phrase.to_words(master_key))
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: prompts.append(prompt) or words)
    assert cli.read_phrase() == master_key
    assert prompts == [PROMPT]


def test_keys_verify_asks_for_the_phrase_by_name(keyed_config, master_key):
    prompts = []
    words = " ".join(phrase.to_words(master_key))
    assert cli.verify(keyed_config, ask=lambda p: prompts.append(p) or words, say=lambda _: None)
    assert prompts == [PROMPT]


def test_a_copys_choice_is_the_first_letter_of_the_answer():
    """`[R]e-encrypt, [d]elete or [l]eave`: a whole word answers as its first letter does."""
    answers = iter(["Delete", " leave ", "re-encrypt"])
    found = [
        {"name": n, "kind": "backup", "made": "2026-10-01T00:00:00", "bytes": 0, "opens": "current"}
        for n in ("a", "b", "c")
    ]
    assert cli.ask_copies(found, ask=lambda _: next(answers), say=lambda _: None) == {
        "a": "delete",
        "b": "leave",
        "c": "reencrypt",
    }


def _backup(config, name: str, keyring: str) -> None:
    """A backup on the host as the copies' list finds it, made on 1 October."""
    copy = config.backup_dir / name
    copy.mkdir(parents=True)
    (copy / "keyring").write_text(keyring)
    (copy / "manifest.json").write_text(json.dumps({"made": "2026-10-01T00:00:00+00:00"}))


def test_keys_reencrypt_names_the_phrase_a_copy_is_under(keyed_config, master_key, monkeypatch):
    """S15.7.2: the phrase asked for by name; a copy under an earlier phrase names that
    phrase's key, and one whose keyring can't be read is listed too, naming none. The run
    itself (`reencrypt.at_once`, over two seconds, tested in test_keys.py) stands aside: only
    what is asked and said before it is in question here."""
    from moolakata.store import reencrypt

    monkeypatch.setattr(reencrypt, "at_once", lambda *a: {})
    old = os.urandom(16)
    ring = master.wrap(old, os.urandom(32), master.now(), master.now())
    _backup(keyed_config, "moolakata-20261001-000000", ring.to_json())
    _backup(keyed_config, "moolakata-20261001-000001", "{not a keyring")
    prompts, said = [], []
    words = " ".join(phrase.to_words(master_key))
    cli.reencrypt_offline(
        keyed_config,
        ask=lambda _: "l",
        say=said.append,
        ask_hidden=lambda p: prompts.append(p) or words,
    )
    assert prompts == [PROMPT]
    assert said[1:3] == [
        "  moolakata-20261001-000000 (backup, 2026-10-01, 0 MB): under an earlier phrase "
        f"({master.fingerprint(old)}): left or deleted",
        "  moolakata-20261001-000001 (backup, 2026-10-01, 0 MB): its keyring cannot be read",
    ]


# ---------- `keys unlock` (S15.4.2) ----------


def test_keys_unlock_asks_for_the_phrase_by_name_and_refuses_words_that_are_not_one():
    """The phrase is asked for by name; words that aren't a phrase are refused on the terminal,
    saying why, before the server is asked anything."""
    prompts, said = [], []
    assert cli.unlock(None, ask=lambda p: prompts.append(p) or "two words", say=said.append) == 1
    assert prompts == [PROMPT]
    assert said == ["refused: not a valid phrase: a recovery phrase has 12 words, not 2"]


def _going(stage, done=0, total=0):
    return _Answer({"reencrypting": {"stage": stage, "done": done, "total": total}})


def test_keys_unlock_shows_each_stage_and_each_hundredth_once_asking_again_after_a_pause(
    keyed_config, master_key, monkeypatch
):
    """S15.7.2: the phrase is handed over; while a re-encryption runs behind it, the server is
    asked again after each pause. A new stage is said even when its count is the same as the last
    stage's; a stage's count is said once it has one, then at each new hundredth done."""
    words = " ".join(phrase.to_words(master_key))
    asked = _host(
        monkeypatch,
        _going("database"),
        _going("secrets"),  # a new stage, no count either: said
        _going("documents"),  # no document files counted yet
        _going("documents", 0, 400),  # its count now known: said
        _going("documents", 50, 400),  # the same hundredth: nothing said
        _going("documents", 100, 400),  # the next hundredth: said
        _Answer({"locked": False, "fingerprint": "mk-new"}),
    )
    said = []
    assert cli.unlock(keyed_config, ask=lambda _: words, say=said.append) == 0
    assert said == [
        "the phrase opened the keyring: re-encrypting under a new data key first",
        "  database",
        "  secrets",
        "  documents",
        "  documents 0 of 400",
        "  documents 100 of 400",
        "unlocked: mk-new",
    ]
    again = [("sleep",), ("client", keyed_config), ("GET", "/host/unlock")]
    assert asked == [("client", keyed_config), ("POST", "/host/unlock"), *again * 6]
