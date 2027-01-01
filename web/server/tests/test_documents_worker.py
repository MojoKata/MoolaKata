"""The reader's worker (requirements S9.8.4.2), at its edges: what its lock down lets it read.
The lock down itself is the kernel's, so it is stood in for here, as `test_reader_worker.py`
does: what is asked of it is the rule. Its jobs, its self-test and its loop, run in the
test's own process."""

import io
import json
import os
import socket
import sys
from pathlib import Path

import pytest

from moolakata.documents import worker


def test_the_lock_down_reads_the_systems_folders_and_pythons_never_the_current_one(
    monkeypatch, tmp_path
):
    """S9.8.4.2: the worker reads the system's folders and Python's own, those of its path that
    are there; never an empty entry on the path (the folder it was started in) nor one not
    there."""
    from moolakata import sandbox

    asked = {}
    monkeypatch.setattr(sandbox, "not_dumpable", lambda: True)
    monkeypatch.setattr(sandbox, "no_network", lambda: True)

    def read_only(roots, writable, refuse):
        asked["roots"] = roots
        return True

    monkeypatch.setattr(sandbox, "read_only", read_only)
    there = tmp_path / "site-packages"
    there.mkdir()
    monkeypatch.setattr(sys, "path", ["", str(there), str(tmp_path / "gone")])
    worker._lock_down(tmp_path / "data")
    system = {Path(p) for p in ("/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/sys")}
    python = {Path(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix)}
    assert set(asked["roots"]) == system | python | {there}


def test_a_csv_proposal_guesses_a_trades_columns_only_for_an_account_that_holds_instruments():
    """S1.3.2: the action, symbol, quantity, price and fees are guessed when the job says the
    account holds instruments (`trades`), and left for the user otherwise."""
    data = (
        b"Date,Action,Symbol,Quantity,Price,Fees,Amount\n01/02/2030,Buy,VTI,2,100.00,1.00,-201.00\n"
    )
    trade = ("action", "symbol", "quantity", "price", "fees")

    def guessed(job):
        mapping = worker.handle({"op": "csv-propose", **job}, data)["proposal"]["mapping"]
        return tuple(mapping[f] for f in trade)

    assert guessed({"trades": True}) == ("Action", "Symbol", "Quantity", "Price", "Fees")
    assert guessed({"trades": False}) == guessed({}) == (None,) * 5


@pytest.mark.parametrize(
    ("refused", "network", "local"),
    [
        ({socket.AF_INET}, False, True),
        ({socket.AF_UNIX}, True, True),
        ({"pair"}, True, True),
        ({socket.AF_UNIX, "pair"}, True, False),
    ],
)
def test_the_self_test_tells_a_network_socket_from_a_local_one(
    monkeypatch, refused, network, local
):
    """S9.8.4.2: a network socket is an internet one; a local one is a Unix socket or a
    connected pair, either of which will do. The kernel's refusal is stood in for: it refuses
    making a socket of a family, never one wrapping a descriptor already made (as a pair's
    are)."""
    real_socket, real_pair = socket.socket, socket.socketpair

    def made(family=-1, type=-1, proto=-1, fileno=None):
        sock = real_socket(family, type, proto, fileno)
        if fileno is None and sock.family in refused:
            sock.close()
            raise PermissionError(1, "Operation not permitted")
        return sock

    def pair(*a, **k):
        if "pair" in refused:
            raise PermissionError(1, "Operation not permitted")
        return real_pair(*a, **k)

    monkeypatch.setattr(socket, "socket", made)
    monkeypatch.setattr(socket, "socketpair", pair)
    got = worker.handle({"op": "selftest"}, b"")
    assert (got["network"], got["local"]) == (network, local)


def frame(data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + data


def run_main(monkeypatch, tmp_path, sent: bytes) -> tuple[int, list[dict], list[int]]:
    """The worker's loop with `sent` on a real pipe as its input and a real file as its output,
    each opened as it opens its own two (by number, in the mode it asks): its exit code, its
    answers, and what it lowered its priority by. Its lock down is the kernel's, stood in for."""
    real = os.fdopen
    r, w = os.pipe()
    os.write(w, sent)
    os.close(w)
    out = tmp_path / "answers"
    fds = {0: r, 1: os.open(out, os.O_WRONLY | os.O_CREAT)}
    niced = []
    monkeypatch.setenv("OMP_NUM_THREADS", "8")
    monkeypatch.setattr(worker, "_preload", lambda: None)
    monkeypatch.setattr(worker, "_lock_down", lambda d: {"seccomp": True})
    monkeypatch.setattr(worker, "_quiet", lambda: None)  # the test run's own error output
    monkeypatch.setattr(os, "fdopen", lambda fd, mode: real(fds[fd], mode))
    monkeypatch.setattr(os, "nice", niced.append)
    code = worker.main(["worker"])
    f, got = io.BytesIO(out.read_bytes()), []
    while (answer := worker.read_frame(f, worker.MAX_HEAD)) is not None:
        got.append(json.loads(answer))
    return code, got, niced


def test_the_loop_answers_each_job_on_its_files_bytes_at_a_lower_priority(monkeypatch, tmp_path):
    """S9.8.4: its pipes are read and written as bytes; each job is done on the bytes of the
    file sent after it, an empty file and one that never came alike; and the worker gives way
    to the server, lowering its priority by 10 once it is ready."""
    csv = b"Date,Amount\n01/02/2030,-4.00\n"
    job = json.dumps({"op": "csv-propose", "length": len(csv)}).encode()
    empty = json.dumps({"op": "csv-propose", "length": 0}).encode()
    sent = frame(job) + frame(csv) + frame(empty) + frame(b"") + frame(empty)
    code, got, niced = run_main(monkeypatch, tmp_path, sent)
    assert (code, niced) == (0, [10])
    assert got[0] == {"ready": True, "seccomp": True}
    assert got[1]["proposal"]["headers"] == ["Date", "Amount"]
    assert got[2:] == [{"error": {"code": "file-rows-missing", "values": {}}}] * 2
