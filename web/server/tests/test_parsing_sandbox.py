"""What the quick worker's sandbox holds, as Settings › Documents and the admins' alert ask it
(requirements S9.8.4.2): what the worker said when it started, once its self-test has answered;
none when it won't; what the host offers while no worker has started. And what it answers for
a file, checked here as it answers it: a thumbnail, a photo as JPEG, a PDF's text layer, an
import's OFX or CSV, each read by a fresh worker for another user's file. The worker process is
the one stand-in: what `Worker` sends
down its pipe is read as the worker reads it and answered by the worker's own `handle` (or as a
test sets it), so the job's name and file are the real code's on both sides. The kernel's
answer to Landlock's version query is the other."""

import base64
import io
import json
from pathlib import Path

import pytest

from moolakata import parsing
from moolakata.documents import worker
from moolakata.documents.reading import Worker

# Distinct values, so a state read from anywhere else, or not copied whole, shows.
SAID = {"seccomp": True, "landlock": False, "core": True}


class _Process:
    """The worker's process as `Worker` sees it, without starting one."""

    stdin = stdout = None

    def poll(self):
        return None

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def piped(monkeypatch):
    """A quick worker whose process answers each job through the worker's `handle`, or as the
    test sets `box["recv"]`; started fresh for the test and stopped after it."""
    box: dict = {"sent": b"", "starts": 0}

    def start(self):
        box["starts"] += 1
        self.proc = _Process()
        self.state = dict(SAID)

    def send(self, data, deadline):
        box["sent"] += bytes(data)

    def recv(self, deadline):
        if "recv" in box:
            return box["recv"]()
        sent, box["sent"] = box["sent"], b""
        n = int.from_bytes(sent[:4], "big")
        job = json.loads(sent[4 : 4 + n])
        size = int.from_bytes(sent[4 + n : 8 + n], "big")
        return worker.handle(job, sent[8 + n : 8 + n + size])

    monkeypatch.setattr(Worker, "_start", start)
    monkeypatch.setattr(Worker, "_send", send)
    monkeypatch.setattr(Worker, "_recv", recv)
    monkeypatch.setattr(parsing, "_data_dir", None)
    parsing.stop()
    yield box
    parsing.stop()  # no later test finds the quick worker without its process


def test_the_sandbox_is_what_the_quick_worker_said_once_its_self_test_answers(piped):
    assert parsing.sandbox() == SAID
    assert parsing._worker.state == SAID, "the answer is a copy: the worker's own is kept"


def test_the_sandbox_is_none_when_the_self_test_fails(piped):
    """A self-test that takes longer than its limit stops the worker: what it said when it
    started is no longer what holds, so the sandbox is none, as for a worker that won't start."""
    assert parsing.sandbox() == SAID

    def slow():
        raise TimeoutError

    piped["recv"] = slow
    assert parsing.sandbox() is None
    piped["recv"] = lambda: {"error": "the reader failed (OSError)"}
    assert parsing.sandbox() is None


@pytest.fixture
def host(monkeypatch):
    """The kernel's answer to Landlock's version query, as the test sets it, and the file
    sandbox not pinned, so what this host offers is read."""
    from moolakata import sandbox as kernel

    abi = {"v": 0}
    monkeypatch.setattr(kernel, "_syscall", lambda *a: abi["v"])
    monkeypatch.setattr(parsing, "PINNED", None)
    return abi


def test_without_a_started_quick_worker_the_file_sandbox_is_whether_the_host_offers_landlock(
    piped, host, monkeypatch
):
    """S9.8.4.2: Landlock version 1 or later keeps reading out of the data directory. Asking
    doesn't start the worker: the admins' alert asks on every check."""
    for v, offered in ((0, False), (1, True), (2, True)):
        host["v"] = v
        assert parsing.file_sandbox() is offered, v
    assert piped["starts"] == 0
    assert parsing._worker is None

    def wont(self):
        raise OSError

    monkeypatch.setattr(Worker, "_start", wont)
    assert parsing.file_sandbox(start=True) is None, "a worker that will not start: none"
    assert parsing.file_sandbox() is True, "it found nothing: what the host offers"


def test_once_the_quick_worker_has_started_the_file_sandbox_is_what_it_found(piped, host):
    host["v"] = 3  # the host offers Landlock; the worker found it didn't hold (SAID)
    assert parsing.file_sandbox(start=True) is False
    assert parsing.file_sandbox() is False
    assert piped["starts"] == 1


def _riff(size: int, kind: bytes = b"WEBP") -> bytes:
    return b"RIFF" + (size - 8).to_bytes(4, "little") + kind + bytes(size - 12)


def test_a_thumbnail_for_another_user_is_drawn_by_a_fresh_quick_worker(piped):
    """S9.8.4.2: a file that takes the worker over never sees another user's."""
    small = _riff(64)
    piped["recv"] = lambda: {"webp": base64.b64encode(small).decode()}
    for user in ("User_a", "User_a", "User_b"):
        assert parsing.thumbnail(b"a photo", "image/png", user=user) == small
    assert piped["starts"] == 2


def test_a_thumbnail_is_a_whole_webp_of_at_most_2_mib_sent_as_strict_base64(piped):
    """What the worker answers is checked here (S9.8.4.2): a file that takes it over may
    answer anything. The text's length is refused before it is decoded, with a few
    characters' slack: 2 MiB and 5 bytes is the smallest image whose text is past it."""

    def drawn(text):
        piped["recv"] = lambda: {"webp": text}
        return parsing.thumbnail(b"a photo", "image/png", user="User_a")

    largest = _riff(2 * 1024 * 1024)
    assert drawn(base64.b64encode(largest).decode()) == largest
    assert drawn(base64.b64encode(_riff(2 * 1024 * 1024 + 5)).decode()) is None
    text = base64.b64encode(_riff(64)).decode()
    assert drawn(text) == _riff(64)
    assert drawn(text[:8] + "\n" + text[8:]) is None, "not strict base64"
    assert drawn(base64.b64encode(_riff(64, b"WAVE")).decode()) is None, "RIFF, but not a WebP"


def test_a_worker_answer_carrying_an_error_is_no_thumbnail_whatever_else_it_carries(
    piped, monkeypatch
):
    """S9.8.4.2: an answer is checked here field by field. `Worker.call` already hands an error
    back alone; the thumbnail's own check holds even for an answer that kept its image, so the
    stand-in here is `Worker.call` itself, answering as a taken-over worker might."""
    webp = _riff(64)
    answer = {"error": "the file is damaged", "webp": base64.b64encode(webp).decode()}
    monkeypatch.setattr(Worker, "call", lambda self, op, data, limit, **k: answer)
    assert parsing.thumbnail(b"a photo", "image/png", user="User_a") is None
    answer.pop("error")
    assert parsing.thumbnail(b"a photo", "image/png", user="User_a") == webp, "it is the error"


def test_a_photo_is_shown_as_a_jpeg_drawn_by_a_fresh_quick_worker_for_another_user(piped):
    """S9.1, S9.8.4.2: a HEIC photo is decoded for display in the worker (any image it opens is
    drawn the same way), one user's files at a time."""
    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (16, 12), (200, 40, 40)).save(png, "PNG")
    for user in ("User_a", "User_a", "User_b"):
        jpeg = parsing.as_jpeg(png.getvalue(), user=user)
        assert jpeg.startswith(b"\xff\xd8\xff")
        with Image.open(io.BytesIO(jpeg)) as img:
            assert (img.format, img.size) == ("JPEG", (16, 12))
    assert piped["starts"] == 2


def test_a_photo_is_a_jpeg_of_at_most_64_mib_sent_as_strict_base64_or_it_cant_be_shown(piped):
    """S9.8.4.2: the worker's answer is checked here; any answer that isn't a JPEG is refused
    in the words the document's page shows ("The photo can't be shown: ..."). The text's length
    is refused before it is decoded, with a few characters' slack: 64 MiB and 6 bytes is the
    smallest image whose text is past it."""
    from moolakata.importers.parsed import ReadError

    def shown(answer):
        piped["recv"] = lambda: answer
        return parsing.as_jpeg(b"a photo", user="User_a")

    def jpeg(size):
        return b"\xff\xd8\xff" + bytes(size - 3)

    largest = jpeg(64 * 1024 * 1024)
    assert shown({"jpeg": base64.b64encode(largest).decode()}) == largest
    del largest
    text = base64.b64encode(jpeg(64)).decode()
    for answer in (
        {"jpeg": base64.b64encode(jpeg(64 * 1024 * 1024 + 6)).decode()},
        {"jpeg": text[:8] + "\n" + text[8:]},  # not strict base64
        {"jpeg": base64.b64encode(b"\x89PNG" + bytes(60)).decode()},  # not a JPEG
        {},  # none drawn
    ):
        with pytest.raises(ReadError) as e:
            shown(answer)
        assert str(e.value) == "the photo cannot be shown", answer.get("jpeg", "")[:12]


def test_a_text_layer_is_at_most_20000_lines_of_at_most_2000_characters(piped):
    """S9.8.4.2: the worker's answer is checked here: a line past 2,000 characters is refused,
    and lines past the 20,000th are left unread."""
    from moolakata.importers.parsed import ReadError

    def read(lines):
        piped["recv"] = lambda: {"lines": lines}
        return parsing.text_layer(b"%PDF", user="User_a")

    assert read(["x" * 2000, ""]) == ["x" * 2000, ""]
    with pytest.raises(ReadError):
        read(["x" * 2001])
    lines = [str(n) for n in range(20_001)]
    assert read(lines) == lines[:20_000]


def test_an_import_is_read_by_a_fresh_quick_worker_for_another_user(piped):
    """S1.3.2, S9.8.4.2: an import's OFX or CSV is read in the worker as the importers read it,
    one user's files at a time."""
    from moolakata.importers import csvfile, ofx

    data = (Path(__file__).parent / "fixtures" / "bank.ofx").read_bytes()
    for user in ("User_a", "User_b"):
        assert parsing.read_ofx(data, user=user) == ofx.read(data)
    assert piped["starts"] == 2
    data = b"Date,Amount,Description\n2026-01-02,-4.50,Coffee\n"
    mapping = csvfile.propose(data)["mapping"]
    for user in ("User_a", "User_b"):
        assert parsing.read_csv(data, mapping, user=user) == csvfile.read(data, mapping)
    assert piped["starts"] == 4


def test_an_import_the_reader_answers_out_of_shape_fails_in_its_own_words(piped):
    """S9.8.4.2: the worker's answer is checked here; one out of shape fails the import in the
    words its job shows."""
    from moolakata.importers.parsed import ReadError

    piped["recv"] = lambda: {"parsed": {"format": "exe", "rows": []}}
    for read in (
        lambda: parsing.read_ofx(b"OFXHEADER:100", user="User_a"),
        lambda: parsing.read_csv(b"Date,Amount", {}, user="User_a"),
    ):
        with pytest.raises(ReadError) as e:
            read()
        assert str(e.value) == "the reader's answer is not in the form expected"


# A trade history with a trailer below a blank line: trade columns to guess, and lines that
# aren't rows (S1.3.2).
TRADES = (
    b"Date,Action,Symbol,Quantity,Price,Amount\n"
    b"2026-01-02,Buy,VTI,2,100.00,-200.00\n"
    b"\n"
    b"Downloaded 2026-01-03\n"
    b"Not investment advice\n"
)


def test_a_csv_proposal_guesses_trade_columns_only_when_asked_by_a_fresh_worker_per_user(piped):
    """S1.3.2, S9.8.4.2: the worker proposes a CSV's mapping as the importer guesses it, a trade
    history's columns only for an account that holds instruments, one user's files at a time;
    what the server returns is the proposal's headers, sample, mapping and trailer."""
    from moolakata.importers import csvfile

    trades = csvfile.propose(TRADES, True)
    plain = csvfile.propose(TRADES)
    assert (trades["mapping"]["symbol"], plain["mapping"]["symbol"]) == ("Symbol", None)
    assert trades["trailer"] == 2
    for user in ("User_a", "User_a", "User_b"):
        assert parsing.propose_csv(TRADES, True, user=user) == trades
    assert piped["starts"] == 2
    assert parsing.propose_csv(TRADES, False, user="User_b") == plain, "unasked, no trade columns"


def test_a_csv_proposal_is_at_most_500_headers_and_8_rows_of_500_cells_or_out_of_turn(piped):
    """S9.8.4.2: the worker's proposal is checked here field by field: at most 500 headers of
    200 characters, 8 sample rows of 500 cells of 500 characters, and mapping values of 200;
    one out of shape fails in the words the import's job shows, one that names no trailer
    among them (0 for none, R3.11; GH #755)."""
    from moolakata.importers.parsed import ReadError

    good = {
        "headers": ["h" * 200] * 500,
        "sample": [["c" * 500] * 500] * 8,
        "mapping": {"delimiter": ",", "dateFormat": "f" * 200},
        "trailer": 2,
    }

    def proposed(p):
        piped["recv"] = lambda: {"proposal": p}
        return parsing.propose_csv(b"Date,Amount", False, user="User_a")

    assert proposed(good) == good
    assert proposed({**good, "trailer": 0})["trailer"] == 0
    for bad in (
        {k: v for k, v in good.items() if k != "trailer"},
        {**good, "trailer": "2"},
        {**good, "headers": ["h"] * 501},
        {**good, "headers": ["h" * 201]},
        {**good, "headers": [7]},  # not text
        {**good, "sample": [["c"]] * 9},
        {**good, "sample": [["c"] * 501]},
        {**good, "sample": [["c" * 501]]},
        {**good, "sample": [[7]]},  # not text
        {**good, "mapping": {"dateFormat": "f" * 201}},
    ):
        with pytest.raises(ReadError) as e:
            proposed(bad)
        assert str(e.value) == "the reader's answer is not in the form expected"
