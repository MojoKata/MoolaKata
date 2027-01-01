"""Courier as a service (requirements S19.3.1, S19.3.2, S19.4.2, S19.5): its HTTPS listener,
there from its start with a certificate kept across pairings and renewed with its own key; the
socket an admin's commands reach; the commands themselves; the folder it shares with the server
looked at; and the store's schema taken step by step."""

import contextlib
import datetime as dt
import json
import os
import ssl
import threading
from pathlib import Path

import httpx
import pytest
from calling import Server, b64
from moolakata_courier import PROTOCOL, VERSION, main, sock, store, texts, tlscert


def test_the_listener_serves_from_the_start_with_its_certificate_kept_across_pairings(
    courier, listening
):
    port = listening.port
    assert port and (courier.tls / "cert.pem").exists()
    made = (courier.tls / "cert.pem").read_bytes()
    server = Server()
    courier.pair(server.code)
    assert (courier.tls / "cert.pem").read_bytes() == made
    with httpx.Client(verify=False) as c:  # noqa: S501 - the server pins it, the test reads it
        r = c.get(f"https://127.0.0.1:{port}/courier/v1/hello")
        assert r.status_code == 200 and r.json()["state"] == "waiting"
        assert r.headers["content-type"] == "application/json"
        r = c.post(f"https://127.0.0.1:{port}/courier/v1/status?x=1", json={})
        assert r.json()["code"] == "unsigned"
    # The certificate it serves is the one it names, whose key the server pins.
    pem = ssl.get_server_certificate(("127.0.0.1", port))
    from cryptography import x509

    cert = x509.load_pem_x509_certificate(pem.encode())
    assert tlscert.key_fingerprint(cert.public_key()) == courier.pairing.certificate
    # A call past 2 MB is answered at once, its body never read.
    import socket

    plain = ssl.create_default_context()
    plain.check_hostname, plain.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", port)) as raw, plain.wrap_socket(raw) as s:
        s.sendall(
            b"POST /courier/v1/status HTTP/1.1\r\nHost: x\r\nContent-Type: application/json"
            b"\r\nContent-Length: 3145728\r\n\r\n"
        )
        assert s.recv(100).startswith(b"HTTP/1.1 413")
    # A length that is no number is answered so too.
    with socket.create_connection(("127.0.0.1", port)) as raw, plain.wrap_socket(raw) as s:
        s.sendall(
            b"POST /courier/v1/status HTTP/1.1\r\nHost: x\r\nContent-Type: application/json"
            b"\r\nContent-Length: abc\r\n\r\n"
        )
        assert s.recv(100).startswith(b"HTTP/1.1 413")
    # A plain connection, no TLS: the handshake fails and the listener carries on.
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        # Closed, with what was sent unread or read and dropped.
        with contextlib.suppress(ConnectionResetError):
            assert s.recv(100) == b""
    with httpx.Client(verify=False) as c:  # noqa: S501 - as above
        assert c.get(f"https://127.0.0.1:{port}/courier/v1/hello").status_code == 200
    listening.reload()
    # Unpaired, it still serves, its page with the same certificate (S19.5.6).
    courier.unpair()
    assert listening.port == port and (courier.tls / "cert.pem").read_bytes() == made
    listening.ensure()  # listening already: nothing more
    assert listening.port == port


def test_a_certificate_half_written_is_made_again_whole(tmp_path):
    folder = tmp_path / "tls"
    first = tlscert.ensure(folder)
    assert tlscert.ensure(folder) == first
    (folder / "key.pem").unlink()
    tlscert.make(tmp_path / "other")
    (folder / "key.pem").write_bytes((tmp_path / "other" / "key.pem").read_bytes())
    again = tlscert.ensure(folder)
    assert again not in (first, None) and tlscert.ensure(folder) == again
    (folder / "cert.pem").write_bytes(b"not a certificate")
    assert tlscert.ensure(folder) != again


def test_the_certificate_is_renewed_with_its_own_key_near_its_end(tmp_path):
    folder = tmp_path / "tls"
    now = dt.datetime(2026, 12, 27, tzinfo=dt.UTC)
    fp = tlscert.make(folder, now)
    assert (folder / "key.pem").stat().st_mode & 0o777 == 0o600
    assert tlscert.renew(folder, now + dt.timedelta(days=700)) is False
    before = (folder / "cert.pem").read_bytes()
    assert tlscert.renew(folder, now + dt.timedelta(days=800)) is True
    assert (folder / "cert.pem").read_bytes() != before
    from cryptography import x509

    cert = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
    assert tlscert.key_fingerprint(cert.public_key()) == fp
    assert cert.not_valid_after_utc > now + dt.timedelta(days=1600)
    assert tlscert.renew(tmp_path / "none") is False


def test_the_store_takes_each_step_of_its_schema_once(tmp_path, monkeypatch):
    s = store.Store(tmp_path / "store.db")
    key = os.urandom(32)
    with pytest.raises(store.Missing):
        s.unlock(key)
    with pytest.raises(store.Missing):
        s.sealing()
    public = s.unlock(key, make=True)
    s.lock()
    monkeypatch.setattr(store, "STEPS", [*store.STEPS, "CREATE TABLE later (x INTEGER);"])
    assert s.unlock(key) == public
    s.file("a", "h", "v", "2026-12-27T00:00:00+00:00", None)
    assert s.settings() == [("a", "h", "2026-12-27T00:00:00+00:00")]
    assert s.forget("a") and not s.forget("a")
    s.lock()
    with pytest.raises(store.WrongKey):
        s.unlock(os.urandom(32))
    with pytest.raises(store.WrongKey):
        s.unlock(b"short")
    # A store whose sealing key is gone opens nothing but at the making.
    s.unlock(key)
    s._c().execute("DELETE FROM SealingKey")
    s.lock()
    with pytest.raises(store.WrongKey, match="no sealing key"):
        s.unlock(key)
    assert s.unlock(key, make=True) != public
    s.delete()
    assert not (tmp_path / "store.db").exists()


@pytest.fixture
def running(courier, tmp_path, monkeypatch):
    """The socket of a running Courier, where the commands reach it."""
    path = tmp_path / "run" / "sock"
    monkeypatch.setenv("MOOLAKATA_COURIER_SOCKET", str(path))
    monkeypatch.setenv("MOOLAKATA_COURIER_DATA", str(courier.data))
    s = sock.serve(courier, path)
    assert path.stat().st_mode & 0o777 == 0o600
    yield courier
    s.close()


@pytest.mark.parametrize("args", [["status"], ["status", "--json"]])
def test_status_read_by_a_reader_that_stops_early_breaks_no_pipe(running, args):
    """The release's smoke run reads status under pipefail, in an image that writes unbuffered:
    a reader that stops at the first line it wants must not fail the command, so status is one
    write, its line breaks in it, plain and JSON alike."""
    import subprocess
    import sys

    env = {**os.environ, "PYTHONUNBUFFERED": "1",
           "PYTHONPATH": str(Path(main.__file__).parents[1])}  # fmt: skip
    command = [sys.executable, "-m", "moolakata_courier.main", *args]
    for _ in range(20):
        # This interpreter, on the test's own code.
        p = subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: S603
        assert p.stdout.read(1)  # the first byte, then the reader is gone
        p.stdout.close()
        assert p.wait(timeout=60) == 0, p.stderr.read().decode()


def test_the_commands_reach_the_running_courier(running, capsys):
    server = Server()
    assert main.main(["status"]) == 0
    out = capsys.readouterr().out
    said = {"version": VERSION, "protocol": PROTOCOL, "state": "unpaired", "locked": "yes"}
    assert (
        out.splitlines()[0] == texts.text("result.courier-status", said) and "MoolaKata" not in out
    )
    # No command pairs it: its page or the folder it shares with the server does (S19.5.2).
    with pytest.raises(SystemExit):
        main.main(["pair", server.code])
    capsys.readouterr()
    running.pair(server.code)
    server.call(running, "pair", {}, with_code=True)
    server.call(running, "unlock", {"key": b64(os.urandom(32)), "make": True})
    running.last["prices"] = {"at": "2026-12-27T21:00:00+00:00", "outcome": "ok"}
    running.wrong_key = True
    assert main.main(["status"]) == 0
    out = capsys.readouterr().out
    said |= {"state": "paired", "locked": "no"}
    assert out.splitlines()[0] == texts.text("result.courier-status", said) and "prices: ok" in out
    assert texts.text("status-key-wrong") in out
    # Its fields for a script, whatever the table's words.
    assert main.main(["status", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert (got["state"], got["locked"], got["wrongKey"]) == ("paired", False, True)
    assert got["fingerprint"] and got["server"] and got["jobs"]["prices"]["outcome"] == "ok"
    assert main.main(["lock"]) == 0 and running.store.open is False
    assert capsys.readouterr().out == texts.text("result.courier-locked") + "\n"
    assert main.main(["reset"]) == 1
    assert capsys.readouterr().err == texts.text("reset-busy") + "\n"
    assert main.main(["unpair"]) == 0
    assert capsys.readouterr().out == texts.text("result.courier-unpaired") + "\n"
    assert main.main(["unpair"]) == 0
    assert capsys.readouterr().out == texts.text("command-not-paired") + "\n"
    assert sock.handle(running, {"command": "dance"}) == {"error": "no command 'dance'"}


@pytest.mark.parametrize("command", ["status", "lock", "unpair"])
def test_a_command_courier_fails_on_is_said_and_the_next_is_still_served(
    running, capsys, monkeypatch, command
):
    def fails(*a):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(running, command, fails)
        assert main.main([command]) == 1
    why = "OSError: [Errno 28] No space left on device"
    assert capsys.readouterr().err == texts.text("command-failed", {"why": why}) + "\n"
    assert main.main(["status"]) == 0


def test_an_asker_gone_before_its_answer_or_a_read_that_fails_leaves_the_socket_serving(
    running, tmp_path, monkeypatch
):
    import socket

    path = tmp_path / "run" / "sock"
    answered, gone = threading.Event(), threading.Event()
    real = sock.handle

    def slow(courier, request):
        gone.wait(5)  # the asker closes first, so the answer meets a closed connection
        answered.set()
        return real(courier, request)

    monkeypatch.setattr(sock, "handle", slow)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.connect(str(path))
        c.sendall(b'{"command": "status"}\n')
    gone.set()
    assert answered.wait(5)
    monkeypatch.setattr(sock, "handle", real)
    assert sock.ask(path, {"command": "status"})["state"] == "unpaired"
    # A request that cannot be read is dropped, the connection closed with no answer: the
    # asker sees it reset (its request unread), closed, or, when the drop comes before the
    # asker has written (a busy machine), its write refused (a broken pipe). Each order is
    # made here, never left to the scheduler; the next request is served after each.
    failed, armed, dropped, recv = [], [True], threading.Event(), sock._recv

    def broken(conn):
        if threading.current_thread().name == "courier-socket" and armed:
            armed.pop()  # one drop for each case
            failed.append(1)
            dropped.set()
            raise ConnectionResetError(104, "Connection reset by peer")
        return recv(conn)

    monkeypatch.setattr(sock, "_recv", broken)
    # The command line says a dropped request in its words, never a traceback (S17.3.11).
    with pytest.raises(SystemExit) as e:
        sock.ask(path, {"command": "status"})
    assert str(e.value) == texts.text("courier-answer-missing")
    assert failed == [1] and sock.ask(path, {"command": "status"})["state"] == "unpaired"
    dropped.clear()
    armed.append(True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.connect(str(path))
        assert dropped.wait(5), "the socket dropped the request before it was written"
        with pytest.raises((ConnectionError, ValueError)):
            # The write refused, or, were it taken before the close, no answer but the close.
            c.sendall(b'{"command": "status"}\n')
            if not c.recv(1):
                raise ValueError("closed with no answer")
    assert failed == [1, 1] and sock.ask(path, {"command": "status"})["state"] == "unpaired"


def test_the_socket_stops_serving_once_it_is_shut(courier, tmp_path):
    import socket

    before = set(threading.enumerate())
    s = sock.serve(courier, tmp_path / "sock")
    (loop,) = [t for t in set(threading.enumerate()) - before if t.name == "courier-socket"]
    s.shutdown(socket.SHUT_RDWR)
    s.close()
    loop.join(5)
    assert not loop.is_alive()


def test_a_command_with_no_courier_running_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("MOOLAKATA_COURIER_SOCKET", str(tmp_path / "nothing"))
    with pytest.raises(SystemExit) as e:
        main.main(["status"])
    assert str(e.value) == texts.text("courier-not-running", {"path": str(tmp_path / "nothing")})


def test_reset_clears_the_volume_of_a_stopped_courier(courier, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MOOLAKATA_COURIER_SOCKET", str(tmp_path / "nothing"))
    monkeypatch.setenv("MOOLAKATA_COURIER_DATA", str(courier.data))
    Server().paired(courier)
    courier.store.lock()
    assert main.main(["reset"]) == 0
    assert not any(p.is_file() for p in Path(courier.data).rglob("*"))


def test_serve_runs_until_it_is_told_to_stop(tmp_path, monkeypatch):
    """`serve`: the data folder made, the socket served, the listener started, the folder it
    shares with the server looked at, and a stop signal ends it, the store locked."""
    import signal

    monkeypatch.setenv("MOOLAKATA_COURIER_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MOOLAKATA_COURIER_SOCKET", str(tmp_path / "run" / "sock"))
    monkeypatch.setenv("MOOLAKATA_COURIER_PORT", "0")
    monkeypatch.setenv("MOOLAKATA_COURIER_HOST", "127.0.0.1")
    shared = tmp_path / "pairing"
    monkeypatch.setenv("MOOLAKATA_COURIER_PAIRING", str(shared))
    handlers = {}
    monkeypatch.setattr(signal, "signal", lambda sig, fn: handlers.setdefault(sig, fn))
    renewals = []
    monkeypatch.setattr(main, "RENEW_SECONDS", 0.05)
    monkeypatch.setattr(main, "LOOK_SECONDS", 0.02)
    monkeypatch.setenv("MOOLAKATA_COURIER_NAMES", "money.lan")
    monkeypatch.setattr(
        tlscert, "renew", lambda folder, now=None, names=(): renewals.append(names) or True
    )
    done = []
    t = threading.Thread(target=lambda: done.append(main.main(["serve"])), daemon=True)
    t.start()
    for _ in range(200):
        if sock.running(tmp_path / "run" / "sock") and len(renewals) > 2:
            break
        threading.Event().wait(0.02)
    answer = sock.ask(tmp_path / "run" / "sock", {"command": "status"})
    assert answer["state"] == "unpaired"
    # The server beside it leaves a code in the folder they share: taken at the next look,
    # even when the folder came after the start.
    shared.mkdir()
    (shared / "code").write_text(Server().code + "\n")
    for _ in range(200):
        if sock.ask(tmp_path / "run" / "sock", {"command": "status"})["state"] == "waiting":
            break
        threading.Event().wait(0.02)
    assert sock.ask(tmp_path / "run" / "sock", {"command": "status"})["state"] == "waiting"
    handlers[signal.SIGTERM]()
    t.join(5)
    assert done == [0]
    assert main.port() == 0 and main.host() == "127.0.0.1"
    assert set(renewals) == {("money.lan",)}, "every renewal keeps the names it was given"


def test_serve_refuses_to_start_with_a_name_its_certificate_cannot_carry(
    tmp_path, monkeypatch, capsys
):
    """S19.3.1: a name in MOOLAKATA_COURIER_NAMES that is no host name or IP address stops the
    start, before anything listens, rather than serving a certificate that names it wrongly."""
    monkeypatch.setenv("MOOLAKATA_COURIER_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MOOLAKATA_COURIER_NAMES", "money.lan,not a name")
    assert main.main(["serve"]) == 78
    said = {"variable": "MOOLAKATA_COURIER_NAMES", "name": "not a name"}
    assert capsys.readouterr().err == texts.text("start-host-name-invalid", said) + "\n"
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("name", ["not a name", "-lead.lan", "a..b", "x" * 254, "fe80::1%eth0"])
def test_the_names_are_host_names_or_ip_addresses(name):
    with pytest.raises(ValueError) as e:
        tlscert.names_from({"MOOLAKATA_COURIER_NAMES": f"money.lan,{name}"})
    assert str(e.value) == name  # the name refused, which the command's words name


def test_the_names_given_are_kept_trimmed_and_blank_ones_dropped():
    env = {"MOOLAKATA_COURIER_NAMES": " money.lan , 192.168.1.21,, fd00::7 ,xn--bcher-kva.lan."}
    got = tlscert.names_from(env)
    assert got == ("money.lan", "192.168.1.21", "fd00::7", "xn--bcher-kva.lan.")
    assert tlscert.names_from({}) == ()
    assert tlscert.names_from({"MOOLAKATA_COURIER_NAMES": ""}) == ()


def test_the_certificate_names_where_courier_is_reached_and_follows_them_with_its_own_key(
    tmp_path,
):
    """S19.3.1, S19.5.3: `courier` always, and each name a Courier on its own is reached at; a
    change to the names signs it again with the same key, so the server's pin holds."""
    from cryptography import x509

    folder = tmp_path / "tls"

    def served() -> x509.Certificate:
        return x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())

    fp = tlscert.ensure(folder)
    assert tlscert.named(served()) == ["courier"]
    assert tlscert.ensure(folder, ("192.168.1.21", "money.lan")) == fp
    assert tlscert.named(served()) == ["192.168.1.21", "courier", "money.lan"]
    san = served().extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(n) for n in san.get_values_for_type(x509.IPAddress)] == ["192.168.1.21"]
    before = (folder / "cert.pem").read_bytes()
    assert tlscert.ensure(folder, ("money.lan", "192.168.1.21")) == fp
    assert (folder / "cert.pem").read_bytes() == before, "the same names, in any order: kept"
    assert tlscert.renew(folder, names=("money.lan", "192.168.1.21")) is False
    assert tlscert.renew(folder, names=("money.lan",)) is True
    assert tlscert.named(served()) == ["courier", "money.lan"]
    assert tlscert.key_fingerprint(served().public_key()) == fp
    # One made new, for a Courier that has none, carries the names from the start.
    assert tlscert.make(tmp_path / "new", names=("10.0.2.15",)) != fp
    made = x509.load_pem_x509_certificate((tmp_path / "new" / "cert.pem").read_bytes())
    assert tlscert.named(made) == ["10.0.2.15", "courier"]


def test_a_certificate_with_no_names_is_signed_again_with_them(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    folder = tmp_path / "tls"
    folder.mkdir()
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "courier")])
    now = dt.datetime.now(dt.UTC)
    bare = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(1)
        .not_valid_before(now).not_valid_after(now + dt.timedelta(days=400))
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )  # fmt: skip
    (folder / "key.pem").write_bytes(pem)
    (folder / "cert.pem").write_bytes(bare.public_bytes(serialization.Encoding.PEM))
    assert tlscert.named(bare) == []
    fp = tlscert.ensure(folder)
    assert fp == tlscert.key_fingerprint(key.public_key())
    again = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
    assert tlscert.named(again) == ["courier"]


def test_the_start_says_what_it_does_whatever_the_folder(tmp_path, monkeypatch):
    """S19.5.2: Courier looks in a pairing folder whether or not a server beside it shares it,
    so its start says that it looks there, or that it serves its page alone when there is none;
    it never guesses how it was installed."""
    folder = tmp_path / "pairing"
    monkeypatch.setenv("MOOLAKATA_COURIER_PAIRING", str(folder))
    assert main.pairing_dir() is None
    folder.mkdir()
    assert main.pairing_dir() == folder


def test_the_version_is_the_servers():
    """S19.1: Courier is built at the server's version."""
    import tomllib

    from moolakata import paths

    root = Path(__file__).resolve().parents[1]
    version = paths.version()
    assert tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"] == version
    from moolakata_courier import VERSION

    assert version == VERSION
    assert json.loads(json.dumps({"v": VERSION}))["v"] == version
