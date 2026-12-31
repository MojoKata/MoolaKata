"""The reading queue's and its worker's edges (requirements S9.8.4, S9.8.7): a worker that
never says it is ready, answers out of turn, too much or nothing, or passes its memory; the
queue's threads, and a document deleted, pruned, turned off or its file lost as it is read. A
worker here is a pair of pipes with its answers written ahead, never a process."""

import fcntl
import io
import json
import os
import select
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from test_documents import png, upload

from moolakata import settings
from moolakata.documents import reading
from moolakata.documents.reading import (
    MAX_ANSWER,
    MAX_LINE,
    MAX_LINES,
    MEMORY_CAP,
    Reader,
    Worker,
)
from moolakata.ids import SYSTEM
from moolakata.store.entities.documents import Document

READY = {"ready": True, "seccomp": True, "landlock": True, "core": True}


def frame(value) -> bytes:
    data = json.dumps(value).encode()
    return len(data).to_bytes(4, "big") + data


class Piped:
    """A worker process as Worker sees it: real pipes, with what it says written ahead and its
    end closed after, so reading past it is the end of its output."""

    def __init__(self, says: bytes):
        r_in, w_in = os.pipe()
        r_out, w_out = os.pipe()
        if len(says) > 1 << 16:  # more than a pipe holds by default, all written ahead
            fcntl.fcntl(w_out, fcntl.F_SETPIPE_SZ, len(says))
        os.write(w_out, says)
        os.close(w_out)
        self.drain = r_in  # what the worker would read, left unread
        self.pid = os.getpid()
        self.stdin = os.fdopen(w_in, "wb")
        self.stdout = os.fdopen(r_out, "rb")
        self.exited = None
        self.killed = False

    def poll(self):
        return self.exited

    def kill(self):
        self.killed = True
        self.exited = -9

    def wait(self, timeout=None):
        return self.exited


@pytest.fixture
def started(monkeypatch):
    """`started(says)`: the next worker started is a Piped saying that. A Piped is no process of
    its own: its memory reads as none, so the watch never measures the test run that holds it,
    which in one long session (a mutation run's) grows past the cap; a test of the watch sets
    the worker's memory itself."""
    monkeypatch.setattr(reading, "resident", lambda pid: 0)
    made = []

    def start(says: bytes):
        monkeypatch.setattr(
            subprocess, "Popen", lambda *a, **k: made.append(Piped(says)) or made[-1]
        )

    yield start
    for p in made:
        os.close(p.drain)
        for f in (p.stdin, p.stdout):
            f.close() if not f.closed else None


@pytest.fixture
def piped(started):
    """`piped(says)`: a worker already started, saying that, with nothing of it read yet."""

    def make(says: bytes) -> Worker:
        started(says)
        w = Worker()
        w.proc = subprocess.Popen()
        return w

    return make


def sent(w: Worker) -> tuple[dict, bytes]:
    """What a worker was sent for one job: its head and its file."""
    raw = os.read(w.proc.drain, 1 << 16)
    n = int.from_bytes(raw[:4], "big")
    head, rest = json.loads(raw[4 : 4 + n]), raw[4 + n :]
    assert int.from_bytes(rest[:4], "big") == len(rest) - 4, "the file, after its length"
    return head, rest[4:]


def test_a_worker_that_never_says_it_is_ready_couldnt_start(started, caplog):
    """S9.8.4.2: the person is told only that it couldn't; the log says why (See GH #703)."""
    started(frame({"ready": False}))
    w = Worker()
    with caplog.at_level("WARNING", logger="moolakata.documents"):
        assert w.call("text", b"x", user="User_a") == {
            "error": {"code": "reader-unstarted", "values": {}}
        }
    assert w.proc is None and w.user is None
    [said] = caplog.messages
    assert said.startswith(
        "the reader could not start: OSError('the reader did not start'), exit code -9, after "
    )
    assert said.endswith(" s; its error output ends:\n(nothing)")


def test_a_worker_that_cant_be_run_logs_no_exit_code(monkeypatch, caplog):
    """Its command refused outright (no memory for it, its Python gone): no process, so no
    exit code, and nothing it wrote."""

    def refused(*a, **k):
        raise OSError("no such file")

    monkeypatch.setattr(subprocess, "Popen", refused)
    w = Worker()
    w.proc = SimpleNamespace(poll=lambda: 1, stdin=io.BytesIO(), stdout=io.BytesIO())
    with caplog.at_level("WARNING", logger="moolakata.documents"):
        assert w.call("text", b"x", user="User_a") == {
            "error": {"code": "reader-unstarted", "values": {}}
        }
    [said] = caplog.messages
    assert said.startswith("the reader could not start: OSError('no such file'), exit code None,")
    assert w.proc is None and w._err is None


def test_a_worker_with_no_room_for_its_error_output_logs_it_wrote_nothing(monkeypatch, caplog):
    def full():
        raise OSError("No space left on device")

    monkeypatch.setattr(reading.tempfile, "TemporaryFile", full)
    w = Worker()
    with caplog.at_level("WARNING", logger="moolakata.documents"):
        assert w.call("text", b"x", user="User_a") == {
            "error": {"code": "reader-unstarted", "values": {}}
        }
    [said] = caplog.messages
    assert said.startswith("the reader could not start: OSError('No space left on device'),")
    assert said.endswith(" s; its error output ends:\n(nothing)")


@pytest.mark.parametrize(("data_dir", "refused"), [(None, ""), ("/srv/data", "/srv/data")])
def test_the_worker_is_this_python_isolated_with_only_its_pipes(
    started, monkeypatch, data_dir, refused
):
    """S9.8.4.2: this Python in isolated mode (nothing of the server's directory or user site
    on its path), the worker's module and the data directory its sandbox refuses, or none; no
    environment, no file descriptor but its pipes and its error output: a file of its own,
    never a pipe nobody drains, let go once it is ready (See GH #703)."""
    started(frame(READY))
    made = subprocess.Popen
    asked = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: asked.append((a, k)) or made())
    w = Worker(data_dir)
    w._start()
    [(args, kwargs)] = asked
    assert args == ([sys.executable, "-I", "-m", "moolakata.documents.worker", refused],)
    assert kwargs.get("close_fds", True) is True, "Popen's own default closes them too"
    err = kwargs.pop("stderr")
    assert {k: v for k, v in kwargs.items() if k != "close_fds"} == {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "env": {},
    }
    assert isinstance(err, io.BufferedRandom) and err.closed and w._err is None


@pytest.mark.parametrize(("after", "ready"), [(120, True), (120.001, False)])
def test_a_worker_has_120_seconds_to_say_it_is_ready(started, monkeypatch, after, ready):
    """Its 120th second included: the clock reads the start, then `after` seconds on."""
    started(frame(READY))
    times = iter([1000.0])
    clock = SimpleNamespace(monotonic=lambda: next(times, 1000.0 + after))
    monkeypatch.setattr(reading, "time", clock)
    w = Worker()
    if ready:
        w._start()
        assert w.state == {"seccomp": True, "landlock": True, "core": True}
    else:
        with pytest.raises(TimeoutError):
            w._start()


@pytest.mark.parametrize(
    ("then", "said"),
    [
        (frame([1, 2]), "reader-answer-invalid"),
        ((MAX_ANSWER + 1).to_bytes(4, "big"), "reader-stopped"),
        (b"", "reader-stopped"),  # its output ends
        (b"\x00\x00\x00\x09{", "reader-stopped"),  # cut short
    ],
    ids=["not an object", "too long", "nothing", "cut short"],
)
def test_an_answer_out_of_shape_stops_the_worker(started, then, said):
    started(frame(READY) + then)
    w = Worker()
    assert w.call("text", b"x", user="User_a") == {"error": {"code": said, "values": {}}}
    assert w.proc is None, "stopped, a new one started for the next job"


def test_a_workers_refusal_in_no_shape_of_the_table_is_told_as_out_of_shape(started):
    """S17.3.11: a worker's refusal is a code of the table and short plain values; words, a
    code the table lacks, or a value past 200 characters are none of its own."""
    out_of_shape = [
        "x" * 500,
        {"code": "no-such-code", "values": {}},
        {"code": "file-column-missing", "values": {"column": "x" * 201}},
        {"code": "file-column-missing", "values": {}},
    ]
    started(frame(READY) + b"".join(frame({"error": e}) for e in out_of_shape))
    w = Worker()
    try:
        for _ in out_of_shape:
            got = w.call("text", b"x", user="User_a")
            assert got == {"error": {"code": "reader-answer-invalid", "values": {}}}
        assert w.proc is not None, "a refusal leaves it running"
        assert w.state == {"seccomp": True, "landlock": True, "core": True}
    finally:
        w.stop()


@pytest.mark.parametrize("sending", [True, False], ids=["sending", "waiting"])
def test_a_worker_past_its_memory_is_stopped(started, monkeypatch, sending):
    """S9.8.4.3: its resident memory is watched while the job is sent and while its answer is
    awaited."""
    # Waiting, nothing is answered: an answer written ahead is read with the hello.
    started(frame(READY) + (frame({"lines": None}) if sending else b""))
    w = Worker()
    w._start()
    monkeypatch.setattr(reading, "resident", lambda pid: MEMORY_CAP + 1)
    if not sending:
        monkeypatch.setattr(Worker, "_send", lambda self, data, deadline: None)
    w.user = "User_a"
    assert w.call("text", b"x", user="User_a") == {
        "error": {"code": "reader-memory-exceeded", "values": {}}
    }
    assert w.proc is None


def test_a_worker_that_has_ended_is_not_killed_again(started):
    started(frame(READY))
    w = Worker()
    w._start()
    proc = w.proc
    proc.exited = 0
    w.stop()
    assert not proc.killed and proc.stdin.closed and proc.stdout.closed


def test_a_worker_that_wont_end_in_time_is_still_let_go(piped):
    """S9.8.4.2: a worker killed that doesn't end within the wait is let go all the same, its
    pipes closed and nothing of its last answer or its user kept for the next one."""
    w = piped(b"")
    proc = w.proc

    def stuck(timeout=None):
        raise subprocess.TimeoutExpired("worker", timeout)

    proc.wait = stuck
    w._buf, w.user = b"left over", "User_x"
    w.stop()
    assert proc.killed and proc.stdin.closed and proc.stdout.closed
    assert (w.proc, w.user, w._buf) == (None, None, b"")


def test_a_processs_memory_is_read_from_proc_or_is_none(monkeypatch):
    assert reading.resident(os.getpid()) > 0
    assert reading.resident(2**31 - 1) == 0, "no such process"
    monkeypatch.setattr(reading, "open", lambda path: io.StringIO("Name:\tx\n"), raising=False)
    assert reading.resident(os.getpid()) == 0, "a process with no resident set"
    # /proc gives it in kB, of 1024 bytes.
    status = "Name:\tx\nVmRSS:\t    2048 kB\n"
    monkeypatch.setattr(reading, "open", lambda path: io.StringIO(status), raising=False)
    assert reading.resident(os.getpid()) == 2048 * 1024


@pytest.mark.parametrize(
    ("job", "fields", "head", "data"),
    [
        (("selftest",), {}, {"op": "selftest", "length": 0}, b""),
        (
            ("thumbnail", b"\x89PNG"),
            {"media": "image/png"},
            {"op": "thumbnail", "media": "image/png", "length": 4},
            b"\x89PNG",
        ),
    ],
    ids=["no file", "a file"],
)
def test_a_job_is_its_head_then_its_file_each_after_its_length(started, job, fields, head, data):
    """S9.8.4.2.1: length-prefixed JSON, the head naming the job, its fields and its file's
    length; a job with no file sends an empty one."""
    started(frame(READY) + frame({"ok": True}))
    w = Worker()
    try:
        assert w.call(*job, **fields) == {"ok": True}
        assert sent(w) == (head, data)
    finally:
        w.stop()


@pytest.mark.parametrize(
    ("asked", "extra"),
    [
        ({"pages": 30}, {"pages": 30}),  # a statement: its 30 pages, no check
        ({"check": True}, {"check": True}),  # a document: its pages, its total checked
    ],
    ids=["statement", "document"],
)
def test_a_read_asks_for_more_pages_or_a_check_only_when_told(started, asked, extra):
    """S9.8.2.1.1: a receipt's total is checked against the scan; a statement is read for
    more pages than a document's (S1.3.3.2). Neither is asked for otherwise."""
    started(frame(READY) + frame({"lines": [], "method": "text", "engine": "e"}))
    w = Worker()
    try:
        assert w.read(b"%PDF", "application/pdf", user="User_a", **asked) == (
            "ok",
            [],
            "text",
            "e",
            None,
        )
        assert sent(w) == (
            {"op": "read", "media": "application/pdf", **extra, "length": 4},
            b"%PDF",
        )
    finally:
        w.stop()


GOOD = {"lines": ["ACME MARKET", "TOTAL 1.00"], "method": "ocr", "engine": "RapidOCR"}


@pytest.mark.parametrize(
    ("answer", "kept"),
    [
        ({"lines": ["x"] * MAX_LINES}, True),
        ({"lines": ["x"] * (MAX_LINES + 1)}, False),
        ({"lines": ["x" * MAX_LINE]}, True),
        ({"lines": ["x" * (MAX_LINE + 1)]}, False),
        ({"lines": None}, False),
        ({"method": "pdf"}, False),
        ({"engine": "e" * 200}, True),
        ({"engine": "e" * 201}, False),
        ({"engine": None}, False),
    ],
    ids=[
        "most lines",
        "a line too many",
        "longest line",
        "a line too long",
        "no lines",
        "no such method",
        "longest engine",
        "an engine too long",
        "no engine",
    ],
)
def test_a_reads_answer_is_kept_up_to_its_bounds_and_refused_past_them(monkeypatch, answer, kept):
    """S9.8.4.2.1: the server checks every field the worker answers: at most 20,000 lines of
    at most 2,000 characters, a method it knows, an engine named in at most 200; past any of
    them the worker is stopped."""
    w = Worker()
    out = {**GOOD, **answer}
    stopped = []
    monkeypatch.setattr(w, "call", lambda *a, **k: out)
    monkeypatch.setattr(w, "stop", lambda: stopped.append(True))
    got = w.read(b"", "image/png", user="User_a")
    if kept:
        assert got == ("ok", out["lines"], out["method"], out["engine"], None)
        assert not stopped
    else:
        assert got == ("error", {"code": "reader-answer-invalid", "values": {}})
        assert stopped


@pytest.mark.parametrize(("now", "in_time"), [(1000.0, True), (1000.001, False)])
def test_a_job_is_sent_and_its_answer_read_up_to_its_deadline_and_no_later(
    piped, monkeypatch, now, in_time
):
    """Its last instant included, as a worker's start (above): it is stopped only once it has
    taken longer than its limit."""
    w = piped(frame({"lines": []}))
    monkeypatch.setattr(reading, "time", SimpleNamespace(monotonic=lambda: now))
    for step in (lambda: w._send(b"x", 1000.0), lambda: w._recv(1000.0)):
        if in_time:
            step()
        else:
            with pytest.raises(TimeoutError):
                step()
    if in_time:
        assert os.read(w.proc.drain, 10) == b"x"


@pytest.mark.parametrize(("memory", "stopped"), [(MEMORY_CAP, False), (MEMORY_CAP + 1, True)])
def test_a_worker_is_stopped_past_its_memory_not_at_it(piped, monkeypatch, memory, stopped):
    """S9.8.4.2: the worker's own resident memory, watched while a job is sent and while its
    answer is awaited; at its cap of 1.5 GB it goes on."""
    w = piped(frame({"lines": []}))
    monkeypatch.setattr(reading, "resident", lambda pid: memory if pid == w.proc.pid else 0)
    deadline = time.monotonic() + 60
    if stopped:
        with pytest.raises(MemoryError):
            w._send(b"x", deadline)
        with pytest.raises(MemoryError):
            w._recv(deadline)
    else:
        w._send(b"x", deadline)
        assert w._recv(deadline) == {"lines": []}


class Watch:
    """select.poll as the worker's pipes are watched, recording what each watches."""

    def __init__(self, made: list):
        self.real, self.watched = select.poll(), []
        made.append(self)

    def register(self, fd, events=None):
        self.watched.append((fd, events))
        self.real.register(fd, *([] if events is None else [events]))

    def poll(self, timeout):
        return self.real.poll(timeout)


def test_a_job_is_sent_and_awaited_on_its_own_pipe(piped, monkeypatch):
    """Each pipe watched for its own direction. How long each wait is, a tuning value no
    requirement names, is left free."""
    w = piped(frame({"lines": []}))
    made = []
    stand_in = SimpleNamespace(
        poll=lambda: Watch(made), POLLIN=select.POLLIN, POLLOUT=select.POLLOUT
    )
    monkeypatch.setattr(reading, "select", stand_in)
    deadline = time.monotonic() + 60
    w._send(b"x", deadline)
    assert w._recv(deadline) == {"lines": []}
    stdin, stdout = w.proc.stdin.fileno(), w.proc.stdout.fileno()
    assert [p.watched for p in made] == [
        [(stdin, select.POLLOUT)],  # sending
        [(stdout, select.POLLIN)],  # its length
        [(stdout, select.POLLIN)],  # the rest, read with it
    ]


def test_a_write_the_pipe_cant_take_yet_is_tried_again(piped, monkeypatch):
    w = piped(b"")
    tries = []

    def write(fd, data):
        tries.append(bytes(data))
        if len(tries) == 1:
            raise BlockingIOError  # as a full pipe answers one that doesn't wait
        return os.write(fd, data)

    stand_in = SimpleNamespace(write=write, read=os.read, set_blocking=os.set_blocking)
    monkeypatch.setattr(reading, "os", stand_in)
    w._send(b"abc", time.monotonic() + 60)
    assert tries == [b"abc", b"abc"]
    assert os.read(w.proc.drain, 10) == b"abc"


def test_an_answer_longer_than_one_read_is_put_together_whole(piped):
    answer = {"lines": ["x" * 1000] * 200}  # about 200 KB, three reads and more
    w = piped(frame(answer))
    assert w._recv(time.monotonic() + 60) == answer


@pytest.mark.parametrize(
    ("length", "refused"), [(MAX_ANSWER, False), (MAX_ANSWER + 1, True)], ids=["at", "past"]
)
def test_an_answer_of_up_to_64_mib_is_awaited_and_a_longer_one_refused(piped, length, refused):
    """Only its length is written: one at the cap is awaited (and its end comes first), one
    past it is refused before any of it is read."""
    w = piped(length.to_bytes(4, "big") + b"{")
    with pytest.raises(ValueError if refused else EOFError):
        w._recv(time.monotonic() + 60)


# ---------- the queue ----------


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def reads(lines):
    """A worker's read that answers these lines, as read from a text layer."""
    return lambda data, media, *a, user, check=False: ("ok", lines, "text", "e", None)


def test_jobs_at_a_time_come_from_the_reader_or_the_setting(server):
    assert Reader(server, workers=2)._jobs_at_a_time() == 2
    assert Reader(server)._jobs_at_a_time() == 1, "Settings › Documents' default"


def test_starting_queues_what_waits_and_starts_once(server, jane, monkeypatch):
    rid = upload(jane, png((3, 3, 3))).json()["id"]
    reader = Reader(server, workers=1)
    monkeypatch.setattr(Reader, "resize", lambda self: None)
    reader.start()
    assert reader.jobs.get_nowait()[2] == rid
    reader.threads = ["one running"]
    reader.start()
    assert reader.jobs.empty(), "started already: nothing queued again"


def test_starting_queues_what_waits_or_was_in_hand_oldest_first_and_nothing_else(
    server, jane, monkeypatch
):
    """S9.8.4.1: a document waiting, or being read when the server stopped, is read once it
    starts again, oldest upload first; one read, failed, turned off or deleted is not. The
    rows' order and their states' order both differ from the order they came in."""
    import datetime as dt

    rid = {k: upload(jane, png((n, 2, 3))).json()["id"] for n, k in enumerate("abcdefg")}
    day = dt.datetime(2026, 10, 2, 9, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        for k, state, minutes in (
            ("a", "waiting", 1),
            ("b", "reading", 2),
            ("c", "waiting", 0),
            ("d", "read", 3),
            ("e", "failed", 4),
            ("f", "off", 5),
            ("g", "waiting", 6),
        ):
            r = s.get(Document, rid[k])
            r.readStatus, r.createdAt = state, day + dt.timedelta(minutes=minutes)
        s.get(Document, rid["g"]).mark_deleted(SYSTEM)
    reader = Reader(server, workers=1)
    monkeypatch.setattr(Reader, "resize", lambda self: None)  # no thread takes them
    reader.start()
    queued = []
    while not reader.jobs.empty():
        queued.append(reader.jobs.get_nowait()[2])
    assert queued == [rid["c"], rid["a"], rid["b"]]


def test_each_thread_is_a_daemon_with_a_worker_kept_out_of_the_data_directory(server):
    """S9.8.4.2.2: each worker is given the data directory its sandbox refuses; and a thread
    waiting for a document never keeps the server's process from ending."""
    reader = Reader(server, workers=2)
    reader.resize()
    try:
        assert [w.data_dir for w in reader.workers] == [server.config.data_dir] * 2
        assert [t.daemon for t in reader.threads] == [True, True]
    finally:
        reader.stop()
    for t in list(reader.threads):
        t.join(30)
    assert not any(t.is_alive() for t in reader.threads)


def test_the_loop_reads_each_document_it_takes_with_its_own_worker(server, jane):
    """Taken in turn from a plain queue here, so the stop comes after the document."""
    import queue

    rid = upload(jane, png((6, 7, 8))).json()["id"]
    reader = Reader(server, workers=1)
    reader.jobs = queue.Queue()
    reader.queue(rid)
    reader.jobs.put((reading._STOP, 99, None))
    w = Worker()
    w.read = reads(["TOTAL 3.00"])
    reader._loop(w)
    assert status(server, rid) == ("read", None)


def test_jobs_at_a_time_raised_starts_threads_and_lowered_tells_as_many_to_go(server, monkeypatch):
    """S9.8.7: Jobs at a time raised starts the threads it adds and tells none to go; lowered,
    it tells exactly as many to go as it drops, once the document in hand is read. Threads are
    stood in for, never started, so the queue holds only what resize put there."""

    class Thread:
        def __init__(self, **kw):
            self.daemon = kw.get("daemon")

        def start(self):
            pass

    reader = Reader(server, workers=1)
    monkeypatch.setattr(reading, "threading", SimpleNamespace(Thread=Thread))

    def retiring() -> int:
        n = 0
        while not reader.jobs.empty():
            assert reader.jobs.get_nowait()[0] == reading._RETIRE
            n += 1
        return n

    reader.resize()
    assert (len(reader.threads), reader.size, retiring()) == (1, 1, 0)
    reader.count = 3
    reader.resize()
    assert (len(reader.threads), reader.size, retiring()) == (3, 3, 0)
    reader.count = 1
    reader.resize()
    assert (reader.size, retiring()) == (1, 2)


def test_a_stopping_reader_starts_no_thread(server):
    reader = Reader(server, workers=2)
    reader.stopping.set()
    reader.resize()
    assert reader.threads == [] and reader.size == 0


def test_a_failed_read_is_logged_and_the_loop_goes_on(server, monkeypatch):
    reader = Reader(server, workers=1)
    said = []
    monkeypatch.setattr(reading.log, "exception", lambda msg, *a: said.append(msg))

    def broken(rid, worker):
        # The stop is taken before any document, so it is put once this one is in hand.
        reader.jobs.put((reading._STOP, 99, None))
        raise RuntimeError("broken")

    monkeypatch.setattr(reader, "read_one", broken)
    reader.queue("Docmt_one")
    reader._loop(Worker())
    assert said == ["reading a document failed"]
    assert reader.jobs.empty(), "read to the stop"
    reader.queue("Docmt_two")
    reader.stopping.set()
    reader._loop(Worker())
    assert not reader.jobs.empty(), "a stopped reader takes nothing more"


def status(server, rid):
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, rid)
        return r.readStatus, r.readErrorCode


def test_a_document_gone_or_read_already_is_passed_over(server, jane):
    w = Worker()
    w.read = reads(["TOTAL 1.00"])
    Reader(server, workers=1).read_one("Docmt_00000000000000000000000000", w)
    rid = upload(jane, png((4, 4, 4))).json()["id"]
    Reader(server, workers=1).read_one(rid, w)
    assert status(server, rid) == ("read", None)
    w.read = None  # never asked again
    Reader(server, workers=1).read_one(rid, w)
    assert status(server, rid) == ("read", None)


def test_reading_turned_off_before_its_turn_leaves_it_off(server, jane):
    rid = upload(jane, png((5, 5, 5))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "readReceipts", False, SYSTEM)
    Reader(server, workers=1).read_one(rid, None)
    assert status(server, rid) == ("off", None)


def test_a_document_whose_file_is_lost_fails_saying_so(server, jane):
    """S9.8.4: a document whose file can't be opened fails, saying why; one the upload couldn't
    draw is left undrawn."""
    from moolakata.documents import file_path

    rid = upload(jane, png((6, 6, 6))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        r.thumbnail = None  # one the upload couldn't draw: drawn as it is read, if it can be
        file_path(server.config.documents_dir, r.fileId).unlink()
    Reader(server, workers=1).read_one(rid, Worker())
    assert status(server, rid) == ("failed", "document-file-unread")
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, rid).thumbnail is None, "nothing drawn, nothing kept"


def test_a_document_the_upload_couldnt_draw_is_drawn_as_it_is_read(server, jane, monkeypatch):
    from moolakata import parsing

    rid = upload(jane, png((7, 7, 7))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Document, rid).thumbnail = None
    monkeypatch.setattr(parsing, "thumbnail", lambda data, media, user: b"RIFF....WEBP")
    w = Worker()
    w.read = reads(["TOTAL 1.00"])
    Reader(server, workers=1).read_one(rid, w)
    with server.db.read(unscoped="test") as s:
        assert s.get(Document, rid).thumbnail == b"RIFF....WEBP"


def test_a_statement_is_read_again_as_a_statement_and_given_no_amount(server, jane):
    """S9.8.6, S1.3.3.2: a statement kept on its account, read again (Read again, Re-read
    all), is read with a statement's pages and time, not a document's three and one minute; its
    text is kept and found, and nothing is filled from it: its date and name are its period's,
    and its largest figure is no amount."""
    import datetime as dt

    from test_accounts import new_account

    from moolakata import documents
    from moolakata.documents import ocr

    acct = new_account(jane)
    rid = upload(jane, png((4, 5, 6))).json()["id"]
    name = "UMB statement, Sep 1 – Sep 30, 2026"
    with server.db.tx(unscoped="test") as s:
        r = s.get(Document, rid)
        documents.attach_account(s, r.ownerId, r, acct["id"])
        r.date, r.payee, r.amount, r.filled = dt.date(2026, 9, 30), name, None, "[]"
        reading.read_again(r)
    asked = []

    def read(data, media, limit=reading.TIME_LIMIT, pages=None, *, user, check=False):
        asked.append((limit, pages, check))
        lines = ["UMB BANK", "ENDING BALANCE 14,210.55", "TOTAL 14,210.55", "10/02/2026"]
        return ("ok", lines, "ocr", "e", None)

    w = Worker()
    w.read = read
    Reader(server, workers=1).read_one(rid, w)
    assert asked == [(reading.STATEMENT_TIME_LIMIT, ocr.STATEMENT_PAGES, False)]
    with server.db.read(unscoped="test") as s:
        r = s.get(Document, rid)
        assert (r.readStatus, r.amount, r.date, r.payee) == ("read", None, dt.date(2026, 9, 30),
                                                             name)  # fmt: skip
        assert "ENDING BALANCE" in r.text and r.filled == "[]"
        assert reading.search(s, "ending balance") == {rid}


def test_a_document_deleted_or_pruned_mid_read_keeps_what_was_read_unsearched(server, jane):
    """S9.7, S14.10.5: deleted as it is read, its reading is kept on its row, never found by
    search; pruned, its reading is kept and found."""
    from moolakata.documents import retention

    gone = upload(jane, png((8, 8, 8))).json()["id"]
    pruned = upload(jane, png((9, 9, 9))).json()["id"]

    def deleting(rid):
        def read(data, media, *a, user, check=False):
            files = set()
            with server.db.tx(unscoped="test") as s:
                r = s.get(Document, rid)
                if rid == gone:
                    r.mark_deleted(SYSTEM)
                else:
                    files = retention.mark_pruned(s, [r], r.ownerId)
            retention.remove_pruned(server, files)
            return ("ok", [f"QUINCE {rid[-4:]}", "TOTAL 2.00"], "text", "e", None)

        return read

    for rid in (gone, pruned):
        w = Worker()
        w.read = deleting(rid)
        Reader(server, workers=1).read_one(rid, w)
        assert status(server, rid) == ("read", None)
    with server.db.read(unscoped="test") as s:
        assert reading.search(s, "quince") == {pruned}


def test_a_reading_with_no_merchant_suggests_no_payee(server, jane):
    rid = upload(jane, png((1, 1, 9))).json()["id"]
    w = Worker()
    w.read = reads(["12.50"])
    Reader(server, workers=1).read_one(rid, w)
    got = jane.get(f"/ui/api/documents/{rid}").json()
    assert (got["payee"], got["amount"], got["filled"]) == (None, "12.50", ["amount"])


def test_the_payees_a_reading_is_matched_to_are_the_owners_most_used_first_then_by_name(
    unscoped,
):
    """S9.8.2: a reading's payee is looked for among the payees of the owner's transactions,
    the most used first and those used as often by name; a blank or missing payee is none."""
    import datetime as dt
    from decimal import Decimal

    from moolakata import ids
    from moolakata.store.entities.accounts import Account, Transaction

    s, owner = unscoped
    a = Account(id=ids.new_id("Acct"), ownerId=owner, name="Checking", type="checking")
    s.add(a)
    s.flush()
    for payee, n in (("Bob", 1), ("Zed", 2), ("", 3), (None, 4), ("Amy", 1)):
        for _ in range(n):
            s.add(Transaction(createdById=SYSTEM, id=ids.new_id("Txn"), accountId=a.id,
                              date=dt.date(2026, 10, 1), kind="withdrawal",
                              amount=Decimal("-1.00"), payee=payee))  # fmt: skip
    s.flush()
    assert reading._payees(s, owner) == ["Zed", "Amy", "Bob"]


def test_a_search_of_quotes_alone_finds_nothing(server):
    with server.db.read(unscoped="test") as s:
        assert reading.search(s, '"" "') == set()
