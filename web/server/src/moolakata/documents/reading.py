"""The reading queue (requirements S9.8.4): documents are read in the background, never in a
request, by a separate worker process, so a hostile or broken file can't take the server down.

- An upload marks its document *waiting* and answers at once; the reader picks it up.
- Jobs run one at a time by default (Settings › Documents), each in its own worker process
  (worker.py, its own sandbox) with ONNX Runtime held to 2 threads, a lower CPU priority, a
  memory cap and 60 seconds per document. A worker that crashes or runs out of time is stopped
  and a new one started; the document is marked *couldn't read it*, with the reason, and stays
  usable by hand.
- What is read fills the document's empty fields as suggestions, marked as read from it; a value
  a person entered is never overwritten. The full text goes into the database and its search
  index, never into Activity or the log.
"""

import contextlib
import itertools
import json
import logging
import os
import queue
import re
import select
import subprocess
import sys
import tempfile
import threading
import time
from decimal import Decimal
from types import SimpleNamespace

import sqlalchemy as sa
from sqlalchemy import text

from .. import clock, settings
from ..importers.parsed import ReadError
from ..store.entities.accounts import Account
from ..store.entities.documents import Document, DocumentLink
from ..store.sortings import ordered
from . import parser

log = logging.getLogger("moolakata.documents")


def failed(r: Document, error: dict | None) -> None:
    """Why a document's reading failed, kept as its code and values, its words made where it
    is read, and the words made now, read once the table no longer makes them (S17.3.11);
    none once it is read or waits again."""
    from .. import said

    kept = said.Said(error["code"], error["values"]) if error else None
    r.readErrorCode, r.readErrorValues, r.readErrorText = said.kept(kept)


TIME_LIMIT = 60
STATEMENT_TIME_LIMIT = 300  # a scanned statement's every page, at about 10 s a page
MEMORY_CAP = 1536 * 1024 * 1024
START_LIMIT = 120  # seconds for a worker to say it is ready
ERROR_TAIL = 4096  # bytes of a failed start's error output that go into the log
FIELDS = ("date", "amount", "payee", "tax")


def resident(pid: int) -> int:
    """A process's resident memory in bytes, from /proc; 0 where there is none."""
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


MAX_ANSWER = 64 * 1024 * 1024
MAX_LINES = 20_000
MAX_LINE = 2_000
AMOUNT = re.compile(r"-?\d{1,12}\.\d{2}")


def _a_check(found) -> bool:
    """The total against the scan as the worker answers it: two amounts, the scan's or none,
    and whether they agree."""
    return (
        isinstance(found, dict)
        and set(found) == {"text", "scan", "agrees"}
        and isinstance(found["text"], str)
        and AMOUNT.fullmatch(found["text"]) is not None
        and (found["scan"] is None or isinstance(found["scan"], str))
        and (found["scan"] is None or AMOUNT.fullmatch(found["scan"]) is not None)
        and isinstance(found["agrees"], bool)
    )


class Worker:
    """One worker process (worker.py), started when first needed and again after a crash or a
    timeout: no environment, no file descriptor but its pipes and its error output, and
    length-prefixed JSON both ways, never pickles (S9.8.4.2). `state` is what its sandbox
    holds, as it said at start. It is started again whenever the next file is another user's
    than the last, so a file that takes it over sees only its own user's files after it
    (S9.8.4.2)."""

    def __init__(self, data_dir=None) -> None:
        self.proc = None
        self.data_dir = data_dir
        self.state: dict | None = None
        self.user: str | None = None  # whose files it has read
        self._buf = b""
        self._began = 0.0  # when its last start began
        self._err = None  # its error output, while it starts

    def _start(self) -> None:
        self._began = time.monotonic()
        self.proc = None  # a dead one's exit code is not this start's
        # Its error output goes to a file of its own, read only if the start fails, so the log
        # can say why (S9.8.4.2): never a pipe, which nobody drains once it runs and which
        # would wedge it when full. The worker sends it nowhere once it is ready, so the file
        # holds nothing of anyone's file. (See GH #703)
        self._err = tempfile.TemporaryFile()  # noqa: SIM115
        # This Python, the worker's module, and the data directory its sandbox refuses: no
        # input from anyone reaches the command line.
        self.proc = subprocess.Popen(  # noqa: S603
            [sys.executable, "-I", "-m", "moolakata.documents.worker", str(self.data_dir or "")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._err,
            env={},
            close_fds=True,
        )
        self._buf = b""
        hello = self._recv(self._began + START_LIMIT)
        if not isinstance(hello, dict) or hello.get("ready") is not True:
            raise OSError("the reader did not start")
        self.state = {k: bool(hello.get(k)) for k in ("seccomp", "landlock", "core")}
        self._err.close()
        self._err = None

    def _not_started(self, e: Exception) -> None:
        """A worker that couldn't start: stopped, and why logged for the admin, as the person
        is told only that it couldn't (S9.8.4.2): the error, its exit code, the end of its
        error output and how long the start took. (See GH #703)"""
        took = time.monotonic() - self._began
        proc, err = self.proc, self._err
        self.stop()
        code = proc.poll() if proc is not None else None
        tail = b""
        if err is not None:
            # Read once it has stopped, so its last words are in; the server's own stop, on
            # another thread, may have closed it meanwhile.
            with contextlib.suppress(OSError, ValueError):
                err.seek(max(0, err.seek(0, os.SEEK_END) - ERROR_TAIL))
                tail = err.read()
            err.close()
        self._err = None
        log.warning(
            "the reader could not start: %r, exit code %s, after %.1f s; "
            "its error output ends:\n%s",
            e,
            code,
            took,
            tail.decode(errors="replace").strip() or "(nothing)",
        )

    def _exactly(self, n: int, deadline: float) -> bytes:
        fd = self.proc.stdout.fileno()
        # poll, not select: select refuses a descriptor past 1023, which a busy server's pipes
        # reach, and the reader would never start.
        waiting = select.poll()
        waiting.register(fd, select.POLLIN)
        # How long each wait for output lasts, in ms: a tuning value no requirement names.
        each = 250  # pragma: no mutate
        while len(self._buf) < n:
            if time.monotonic() > deadline:
                raise TimeoutError
            if resident(self.proc.pid) > MEMORY_CAP:
                raise MemoryError
            if waiting.poll(each):
                chunk = os.read(fd, 1 << 16)
                if not chunk:
                    raise EOFError
                self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send(self, data: bytes, deadline: float) -> None:
        """Bytes into the worker's stdin under the job's deadline and memory watch: a worker
        that stops reading (a hostile file's code, a library wedged between jobs) is stopped
        when it passes, never waited on by its caller and the quick jobs behind it (S9.8.4.2)."""
        fd = self.proc.stdin.fileno()
        os.set_blocking(fd, False)
        # poll, not select, as in _exactly.
        ready = select.poll()
        ready.register(fd, select.POLLOUT)
        view = memoryview(data)
        while view:
            if time.monotonic() > deadline:
                raise TimeoutError
            if resident(self.proc.pid) > MEMORY_CAP:
                raise MemoryError
            if ready.poll(250):
                with contextlib.suppress(BlockingIOError):
                    view = view[os.write(fd, view[: 1 << 16]) :]

    def _recv(self, deadline: float):
        n = int.from_bytes(self._exactly(4, deadline), "big")
        if n > MAX_ANSWER:
            raise ValueError("an answer larger than allowed")
        return json.loads(self._exactly(n, deadline))

    def call(
        self,
        op: str,
        data: bytes = b"",
        limit: float = TIME_LIMIT,
        *,
        user: str | None = None,
        **params,
    ) -> dict:
        """One job; its answer as the worker sent it, to be checked by the caller, or `error`
        with the reason. `user` is whose file it is: another user's than the last is read by a
        fresh worker. Only a job with no file (the sandbox's self-test) goes without."""
        if user is not None and user != self.user:
            self.stop()
            self.user = user
        if self.proc is None or self.proc.poll() is not None:
            try:
                self._start()
            except (OSError, ValueError, EOFError, TimeoutError, MemoryError) as e:
                self._not_started(e)
                return {"error": ReadError("reader-unstarted").wire()}
        head = json.dumps({"op": op, **params, "length": len(data)}).encode()
        # The limit counts from the job's start, its sending included.
        deadline = time.monotonic() + limit
        try:
            self._send(len(head).to_bytes(4, "big") + head + len(data).to_bytes(4, "big"), deadline)
            self._send(data, deadline)
            out = self._recv(deadline)
        except TimeoutError:
            self.stop()
            return {"error": ReadError("reader-time-exceeded", seconds=int(limit)).wire()}
        except MemoryError:
            self.stop()
            return {"error": ReadError("reader-memory-exceeded").wire()}
        except EOFError, BrokenPipeError, OSError, ValueError:
            self.stop()
            return {"error": ReadError("reader-stopped").wire()}
        if not isinstance(out, dict):
            self.stop()
            return {"error": ReadError("reader-answer-invalid").wire()}
        if "error" in out:
            return {"error": ReadError.from_wire(out["error"]).wire()}
        return out

    def read(
        self,
        data: bytes,
        media: str,
        limit: float = TIME_LIMIT,
        pages: int | None = None,
        *,
        user: str,
        check: bool = False,
    ) -> tuple:
        """A document or statement read: ("ok", lines, method, engine, check), or ("error",
        why). A statement asks for more pages than a document's three, with a longer limit; a
        document asks for its total to be checked against the scan (S9.8.2.1.1). `user` is
        whose file it is."""
        extra = {"pages": pages} if pages else {}
        if check:
            extra["check"] = True
        out = self.call("read", data, limit, user=user, media=media, **extra)
        if "error" in out:
            return ("error", out["error"])
        lines, method, engine = out.get("lines"), out.get("method"), out.get("engine")
        found = out.get("check")
        if (
            not isinstance(lines, list)
            or len(lines) > MAX_LINES
            or not all(isinstance(x, str) and len(x) <= MAX_LINE for x in lines)
            or method not in ("text", "ocr", "both")
            or not isinstance(engine, str)
            or len(engine) > 200
            or not (found is None or _a_check(found))
        ):
            self.stop()
            return ("error", ReadError("reader-answer-invalid").wire())
        return ("ok", lines, method, engine, found)

    def stop(self) -> None:
        if self.proc is not None:
            if self.proc.poll() is None:
                self.proc.kill()
            with contextlib.suppress(Exception):
                # How long to wait for it after the kill is tuning no requirement names.
                self.proc.wait(5)  # pragma: no mutate
            for f in (self.proc.stdin, self.proc.stdout):
                with contextlib.suppress(Exception):
                    f.close()
        self.proc = None
        self.user = None
        self._buf = b""


# Taken from the reading queue before any document: the server stopping, then a thread let go
# when Jobs at a time is lowered. Documents follow in the order they were queued.
_STOP, _RETIRE, _DOCUMENT = 0, 1, 2


class Reader:
    """The queue and its threads, one per job allowed at a time: as many as Settings ›
    Documents' Jobs at a time says, from the save that changes it (S9.8.7, R3.7)."""

    def __init__(self, server, workers: int | None = None) -> None:
        self.server = server
        self.jobs: queue.PriorityQueue[tuple[int, int, str | None]] = queue.PriorityQueue()
        self._order = itertools.count()
        self._lock = threading.Lock()
        self.threads: list[threading.Thread] = []
        self.workers: list[Worker] = []
        self.count = workers
        self.size = 0  # the threads asked for: those running, less those told to go
        self.stopping = threading.Event()

    def _jobs_at_a_time(self) -> int:
        if self.count:
            return self.count
        with self.server.db.read(unscoped="documents.reading: jobs at a time") as s:
            return settings.get(s, "receiptReadJobs")

    def start(self) -> None:
        if self.threads:
            return
        with self.server.db.read(unscoped="documents.reading: start") as s:
            pending = [
                rid
                for (rid,) in s.execute(
                    ordered(
                        sa.select(Document.id).where(
                            Document.readStatus.in_(("waiting", "reading")),
                            Document.deletedAt.is_(None),
                        ),
                        "oldest first",
                        model=Document,
                    )
                )
            ]
        self.resize()
        for rid in pending:
            self.queue(rid)

    def resize(self) -> None:
        """As many threads as Jobs at a time says: more started, or as many told to go once
        the document in hand is read; the queue is kept (S9.8.7)."""
        if self.stopping.is_set():
            return
        n = self._jobs_at_a_time()
        with self._lock:
            for _ in range(self.size, n):
                w = Worker(self.server.config.data_dir)
                t = threading.Thread(target=self._loop, args=(w,), daemon=True, name="mk-read")
                self.workers.append(w)
                self.threads.append(t)
                t.start()
            for _ in range(n, self.size):
                self.jobs.put((_RETIRE, next(self._order), None))
            self.size = n

    def stop(self) -> None:
        self.stopping.set()
        with self._lock:
            for _ in self.threads:
                self.jobs.put((_STOP, next(self._order), None))
            for w in self.workers:
                w.stop()

    def queue(self, document_id: str) -> None:
        self.jobs.put((_DOCUMENT, next(self._order), document_id))

    def _loop(self, worker: Worker) -> None:
        while not self.stopping.is_set():
            kind, _, rid = self.jobs.get()
            if kind == _STOP:
                return
            if kind == _RETIRE:
                with self._lock:
                    worker.stop()
                    self.threads.remove(threading.current_thread())
                    self.workers.remove(worker)
                return
            try:
                self.read_one(rid, worker)
            except Exception:
                log.exception("reading a document failed")

    def read_one(self, rid: str, worker: Worker) -> None:
        from .. import parsing
        from . import ocr, whole

        srv = self.server
        with srv.db.tx(unscoped="documents.reading: read one") as s:
            r = s.get(Document, rid)
            if r is None or r.deleted or r.readStatus not in ("waiting", "reading"):
                return
            if r.filePrunedAt is not None:  # never left *Reading…* for good (S14.10.5)
                r.readStatus, r.readAt = "failed", clock.now()
                failed(r, ReadError("document-file-pruned").wire())
                return
            if not settings.get(s, "readReceipts"):
                r.readStatus = "off"
                return
            r.readStatus = "reading"
            media = r.mediaType
            owner = r.ownerId
            statement = is_statement(s, r) or r.kind == "statement"
            # Only a receipt is read for its fields and lines (S9.8); any other kind for its
            # text, and one uploaded with Receipt(s)? off, never read before, for its kind
            # (S9.9.1): never one whose kind its upload named.
            receipt = r.kind == "receipt" and not statement
            guess = r.guessKind and r.kind == "other" and r.readAt is None
            drawn = r.thumbnail is not None
            file = SimpleNamespace(fileId=r.fileId, sha256=r.sha256)
        srv.events.publish("document", {"id": rid}, users=[owner])
        thumb = None
        try:
            data = whole(srv, file)
            # The owner's file: read in a worker no other user's file has been in (S9.8.4.2).
            # A statement takes a statement's pages and time, as its import does (S1.3.3.2).
            if statement:
                outcome = worker.read(data, media, STATEMENT_TIME_LIMIT, ocr.STATEMENT_PAGES,
                                      user=owner)  # fmt: skip
            else:
                outcome = worker.read(data, media, user=owner, check=receipt)
            if not drawn:  # one the upload couldn't draw is tried again
                thumb = parsing.thumbnail(data, media, user=owner)
        except Exception as e:
            log.warning("document %s: its file cannot be opened (%s)", rid, type(e).__name__)
            outcome = ("error", ReadError("document-file-unread").wire())
        with srv.db.tx(unscoped="documents.reading: read one") as s:
            r = s.get(Document, rid)  # a document row is never removed
            # A picture its file pruned meanwhile took away stays away (S14.10.5).
            if thumb is not None and r.thumbnail is None and r.filePrunedAt is None:
                r.thumbnail = thumb
            if outcome[0] == "ok" and not receipt:
                # Its kind as its text says, unless a person has set one meanwhile.
                if guess and r.kind == "other":
                    from .kinds import guess as guessed

                    _given(r, "kind", guessed(outcome[1], media))
                save_text(s, r, outcome[1], outcome[2], outcome[3])
            elif outcome[0] == "ok":
                _, lines, method, engine, found = outcome
                save_reading(s, r, lines, method, engine, found)
            else:
                r.readStatus, r.readAt = "failed", clock.now()
                failed(r, outcome[1])
        srv.events.publish("document", {"id": rid}, users=[owner])


def _not_before(s, r: Document):
    """A document's date can't be before the opening of the accounts its owner keeps."""
    from sqlalchemy import func, select

    return s.scalar(
        select(func.min(Account.openingDate)).where(
            Account.ownerId == r.ownerId, Account.openingDate.is_not(None)
        )
    )


def _payees(s, owner_id: str) -> list[str]:
    """The payees of the transactions in the owner's own accounts, the most used first."""
    from ..store.entities.accounts import Transaction

    counted = s.execute(
        sa.select(Transaction.payee, sa.func.count(Transaction.id))
        .join(Account, Account.id == Transaction.accountId)
        .where(
            Account.ownerId == owner_id,
            Account.deleted == sa.false(),
            Transaction.deleted == sa.false(),
            # A null payee is left out too: NULL != '' is never true.
            Transaction.payee != "",
        )
        .group_by(Transaction.payee)
    ).all()
    # Counts, not rows: each payee once, so the order is whole (docs/schema.md §9).
    return [p for p, _ in sorted(counted, key=lambda x: (-x[1], x[0]))]


def save_reading(
    s, r: Document, lines: list[str], method: str, engine: str, check: dict | None = None
) -> None:
    """Store what was read, and fill the fields nobody typed (S9.8.1). A total its text layer
    gives that the scan of its page doesn't keeps the scan's reading, and waits for a person
    to confirm the amount unless it is already theirs (S9.8.2.1.1)."""
    found = parser.parse(lines, clock.today(), _not_before(s, r))
    r.text = "\n".join(lines)
    r.readMethod, r.readEngine = method, engine
    r.readStatus, r.readAt = "read", clock.now()
    failed(r, None)
    r.suggested = json.dumps(found.as_dict())
    disagree = (
        check is not None
        and not check["agrees"]
        and found.total is not None
        and Decimal(check["text"]) == found.total.value
    )
    filled = set(json.loads(r.filled))
    values = {
        "date": found.date.value if found.date else None,
        "amount": found.total.value if found.total else None,
        "payee": found.merchant.value if found.merchant else None,
        "tax": found.tax.value if found.tax else None,
    }
    if values["payee"]:
        # The merchant as the uploader's payee rules show it (S2.7.7, S9.8.2.5.3), else as a
        # payee they already have names it.
        from ..store.repos.rules import Rules

        read = values["payee"]
        values["payee"] = Rules(s, r.ownerId).rename(read)
        if values["payee"] == read:
            values["payee"] = parser.known_payee(read, _payees(s, r.ownerId)) or read
    for f in FIELDS:
        empty = getattr(r, f) is None
        if (empty or f in filled) and values[f] is not None:
            v = values[f]
            _given(r, f, Decimal(v) if f in ("amount", "tax") else v)
            filled.add(f)
    r.filled = json.dumps(sorted(filled))
    if check is not None and disagree:
        r.scanTotal = None if check["scan"] is None else Decimal(check["scan"])
        # A person's amount is confirmed already.
        _given(r, "totalChecked", "amount" not in filled)
    else:
        r.scanTotal = None
        _given(r, "totalChecked", None)
    from . import lines as document_lines

    document_lines.read_again(s, r, found.lines)
    index(s, r)


def _given(r: Document, field: str, value) -> None:
    """A field a person's draft holds, given what was read only where it differs: a field set
    moves the version their draft is saved against (schema.md §2), and a reading that finds
    what is there already tells no one (S13.8.6)."""
    if getattr(r, field) != value:
        setattr(r, field, value)


def is_statement(s, r: Document) -> bool:
    """A statement kept on its account (S1.3.3): read as one, its fields its period's."""
    return (
        s.scalar(
            sa.select(DocumentLink.id).where(
                DocumentLink.documentId == r.id,
                DocumentLink.kind == "account",
                DocumentLink.deleted == sa.false(),
            )
        )
        is not None
    )


def save_text(s, r: Document, lines: list[str], method: str, engine: str | None) -> None:
    """The text of a document that is not a receipt (a statement, a contract, S9.9), kept and
    found (S9.8.5); no field is filled from it: a statement's date and name are its period's
    and its largest figure is no amount (S1.3.3.6, S9.8.6)."""
    r.text = "\n".join(lines)
    r.readMethod, r.readEngine = method, engine
    r.readStatus, r.readAt = "read", clock.now()
    failed(r, None)
    index(s, r)


def kept_unread(s, r: Document, lines: list[str] | None, method: str | None) -> None:
    """A statement kept on its account without the reader (S1.3.3.6): what its text layer
    gave, read and found; else not read and not queued, so it never waits *Reading…* for
    the next start. Read again, it is read as a statement."""
    if lines:
        save_text(s, r, lines, method or "text", None)
    else:
        r.readStatus = "off"
        failed(r, None)


def index(s, r: Document) -> None:
    s.execute(text('DELETE FROM "DocumentSearch" WHERE "documentId" = :id'), {"id": r.id})
    if r.text and not r.deleted:
        s.execute(
            text('INSERT INTO "DocumentSearch" ("documentId", text) VALUES (:id, :t)'),
            {"id": r.id, "t": r.text},
        )


def search(s, query: str) -> set[str]:
    """Document ids whose text has every word of the query (`blue bottle`, `142.18`)."""
    words = [w.replace('"', "") for w in query.split() if w.strip('"')]
    if not words:
        return set()
    match = " ".join(f'"{w}"' for w in words)
    return {
        rid
        for (rid,) in s.execute(
            text('SELECT "documentId" FROM "DocumentSearch" WHERE "DocumentSearch" MATCH :q'),
            {"q": match},
        )
    }


def turned_on(s) -> list[str]:
    """Read receipts turned on: what came in while it was off is queued, every document not
    deleted whose file is kept (S9.8.4.1, S9.8.7). `s` reads as the server; the ids, in the
    order they came, for the reader once the change is saved."""
    ids = []
    for r in s.scalars(
        ordered(
            sa.select(Document).where(
                Document.readStatus == "off",
                Document.deletedAt.is_(None),
                Document.filePrunedAt.is_(None),
            ),
            "oldest first",
        )
    ):
        read_again(r)
        ids.append(r.id)
    return ids


def read_again(r: Document) -> None:
    """Queue it again: only empty or suggested fields will be replaced (S9.8.6)."""
    r.readStatus = "waiting"
    failed(r, None)
