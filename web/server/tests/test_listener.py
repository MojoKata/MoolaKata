"""Settings › Network's listener, read only (requirements S13.3, S16.14): its mode and port; in
`proxy` mode the proxies whose forwarded headers count; in `tls` mode whether the certificate was
given or is the server's own, which is for testing."""

import dataclasses
import ipaddress
from pathlib import Path

import pytest
from conftest import make_user, sign_in


def listener(server, admin_client, **config) -> dict:
    server.config = dataclasses.replace(server.config, **config)
    r = admin_client.get("/ui/api/settings/listener")
    assert r.status_code == 200, r.text
    return r.json()


def test_proxy_mode_names_its_trusted_proxies(server, admin_client):
    nets = (ipaddress.ip_address("172.30.37.10"), ipaddress.ip_address("fd00:37::7"))
    assert listener(server, admin_client, trusted_proxies=nets) == {
        "mode": "proxy",
        "port": 37373,
        "trustedProxies": ["172.30.37.10", "fd00:37::7"],
        "certificate": None,
    }


@pytest.mark.parametrize("given, certificate", [(None, "own"), (Path("/certs/nas.pem"), "given")])
def test_tls_mode_says_whose_certificate(server, admin_client, given, certificate):
    nets = (ipaddress.ip_address("172.30.37.10"),)
    got = listener(
        server, admin_client, mode="tls", port=8443, trusted_proxies=nets,
        tls_given=given and (given, given),
    )  # fmt: skip
    assert got == {"mode": "tls", "port": 8443, "trustedProxies": [], "certificate": certificate}


def test_only_an_admin_sees_it(server):
    make_user(server, "jane")
    assert sign_in(server, "jane").get("/ui/api/settings/listener").status_code == 403


# The server's own certificate (S13.3): what self_signed makes, keeps and makes again.


@pytest.fixture
def umask():
    """The usual umask, so the modes the server asks for are the modes the files get."""
    import os

    old = os.umask(0o022)
    yield
    os.umask(old)


def test_the_self_signed_pair_is_kept_in_a_directory_of_the_servers_own(tmp_path, umask):
    """S13.3: the pair is kept in the data directory's `tls/`, which only the server's account
    can open; the key is 0600 and the certificate, which every client is sent, is readable."""
    from moolakata.listener import self_signed

    cert, key = self_signed(tmp_path / "tls", ["home"])
    assert (tmp_path / "tls").stat().st_mode & 0o777 == 0o700
    assert (key.stat().st_mode & 0o777, cert.stat().st_mode & 0o777) == (0o600, 0o644)


def test_a_new_self_signed_certificate_is_a_leaf_good_from_now_naming_addresses_as_addresses(
    tmp_path,
):
    """S13.3: the certificate is good from the moment it is made; it names each address as an
    address and each host name as a name (a browser checks an address against the addresses
    alone); it is a server's certificate that can sign no other (not a CA), with its names in
    the usual non-critical extension (RFC 5280 §4.2.1.6, the subject not empty)."""
    import datetime as dt

    from cryptography import x509

    from moolakata import clock
    from moolakata.listener import self_signed

    at = dt.datetime(2026, 3, 2, 9, 0, tzinfo=dt.UTC)
    try:
        clock.fix(at)
        path, _ = self_signed(tmp_path, ["home", "127.0.0.1", "fd00::7"])
    finally:
        clock.fix(None)
    cert = x509.load_pem_x509_certificate(path.read_bytes())
    assert cert.not_valid_before_utc <= at < cert.not_valid_after_utc
    alt = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    assert alt.critical is False
    assert alt.value.get_values_for_type(x509.DNSName) == ["home"]
    assert alt.value.get_values_for_type(x509.IPAddress) == [
        ipaddress.ip_address("127.0.0.1"),
        ipaddress.ip_address("fd00::7"),
    ]
    basic = cert.extensions.get_extension_for_class(x509.BasicConstraints)
    assert (basic.value.ca, basic.value.path_length) == (False, None)


def test_a_self_signed_certificate_30_days_from_its_end_is_signed_again(tmp_path):
    """S13.3: a start within 30 days of the certificate's end, the 30th day included, signs it
    again with the same key."""
    import datetime as dt

    from cryptography import x509

    from moolakata import clock
    from moolakata.listener import self_signed

    path, key = self_signed(tmp_path, ["home"])
    first, pinned = x509.load_pem_x509_certificate(path.read_bytes()), key.read_bytes()
    try:
        clock.fix(first.not_valid_after_utc - dt.timedelta(days=30))
        self_signed(tmp_path, ["home"])
    finally:
        clock.fix(None)
    again = x509.load_pem_x509_certificate(path.read_bytes())
    assert again.not_valid_after_utc > first.not_valid_after_utc and key.read_bytes() == pinned


def test_a_key_of_another_kind_in_the_pairs_place_is_made_anew(tmp_path):
    """S13.3: the server's key is its own kind (an elliptic curve key); any other in its place
    is not its key, so a new one is made and the certificate signed with it, never a start
    refused."""
    import ssl

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, ed25519

    from moolakata.listener import self_signed

    other = ed25519.Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    (tmp_path / "self-signed.key").write_bytes(other)
    cert, key = self_signed(tmp_path, ["home"])
    made = serialization.load_pem_private_key(key.read_bytes(), password=None)
    assert isinstance(made, ec.EllipticCurvePrivateKey)
    ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(cert, key)


# How the listener serves (S13.3, S13.6): what it asks of Hypercorn, and what it hands it.


def test_the_listener_lets_requests_finish_for_5_seconds_and_takes_headers_up_to_16_kb(config):
    """S13.6: on SIGTERM requests in flight have up to 5 seconds to finish; S13.7.6: a request's
    headers are taken up to 16 KB, over HTTP/1.1 and HTTP/2 alike."""
    from moolakata.listener import hypercorn_config

    hc = hypercorn_config(config)
    assert hc.graceful_timeout == 5
    assert (hc.h11_max_incomplete_size, hc.h2_max_header_list_size) == (16 * 1024, 16 * 1024)


def test_a_response_names_no_server_software(config):
    """Hypercorn's own `server` header would tell every caller what serves it; the listener
    sends none (the date header stays)."""
    from moolakata.listener import hypercorn_config

    names = [name for name, _ in hypercorn_config(config).response_headers("h11")]
    assert b"server" not in names and b"date" in names


def test_hypercorns_own_errors_go_to_the_servers_log(config, caplog):
    """An error Hypercorn meets serving a request is logged where the server's own lines go,
    never dropped."""
    import asyncio
    import logging

    from moolakata.listener import hypercorn_config

    hc = hypercorn_config(config)
    caplog.set_level(logging.ERROR)
    asyncio.run(hc.log.error("a connection broke mid-request"))
    assert "a connection broke mid-request" in caplog.text


class _H2:
    """One HTTP/2 connection to a `tls` server, as a browser holds it, read through h2."""

    def __init__(self, sock, port: int):
        import h2.config
        import h2.connection

        self.sock, self.port = sock, port
        self.conn = h2.connection.H2Connection(h2.config.H2Configuration(client_side=True))
        self.conn.initiate_connection()
        # The connection's window a browser opens (Chromium's 15 MB), so the test's few hundred
        # KB never call for a window update, which would have Hypercorn look at every stream.
        self.conn.increment_flow_control_window(15 * 2**20)

    def get(self, path: str, cookie: str = "") -> int:
        """A GET sent on a stream of its own; its stream's id."""
        stream = self.conn.get_next_available_stream_id()
        headers = [(":method", "GET"), (":path", path), (":scheme", "https"),
                   (":authority", f"127.0.0.1:{self.port}")]  # fmt: skip
        self.conn.send_headers(
            stream, headers + ([("cookie", cookie)] if cookie else []), end_stream=True
        )
        return stream

    def read(self, kind, streams: list[int], what: str) -> dict[int, list]:
        """What came until each of `streams` saw a `kind` event (a stream of 0: the connection),
        by stream; fails naming `what` when the connection ends first, or after 30 s."""
        import h2.events

        self.sock.sendall(self.conn.data_to_send())
        got: dict[int, list] = {}
        while not all(any(isinstance(e, kind) for e in got.get(s, [])) for s in streams):
            try:
                data = self.sock.recv(65536)
            except TimeoutError:
                pytest.fail(f"no {what} within 30 s")
            if not data:
                pytest.fail(f"the connection closed before {what}")
            for e in self.conn.receive_data(data):
                if isinstance(e, h2.events.ConnectionTerminated):
                    pytest.fail(f"the server ended the connection before {what}: {e}")
                if isinstance(e, h2.events.DataReceived):
                    # Taken, as a browser takes it, so the connection's window stays open.
                    self.conn.acknowledge_received_data(e.flow_controlled_length, e.stream_id)
                got.setdefault(getattr(e, "stream_id", 0), []).append(e)
            self.sock.sendall(self.conn.data_to_send())
        return got


def _status(events: list) -> bytes:
    import h2.events

    (status,) = [dict(e.headers)[b":status"] for e in events
                 if isinstance(e, h2.events.ResponseReceived)]  # fmt: skip
    return status


def test_a_connection_outlives_the_streams_a_browser_cancels_on_it(tmp_path):
    """S13.3: in `tls` mode a browser sends everything over one HTTP/2 connection, and cancels
    there what a page was still loading when the next one loads (S17.3.4), its live stream
    (S12.6) among them. A stream cancelled once its answer has begun and before it ends is let
    go: past a thousand of them on one connection, the next request is still answered
    (Hypercorn 0.18 kept each in its stream tree and refused the connection at the thousand and
    first). See GH #1051.

    The streams are of a request with little behind it, each answer held begun by a window of
    nothing for its body (as a browser's that has not read it yet), so the server's side of
    1100 of them takes a moment, where a live stream's counts its badges first: the stream
    tree is the connection's, whatever was asked. Hypercorn 0.18.0 fails it (run with
    `web/dev.sh uv run --with hypercorn==0.18.0 pytest`); the cancels are read alone, as a page
    load's are, since 0.18 let go of those that came in one write with the next requests."""
    import socket
    import ssl

    import h2.errors
    import h2.events
    import h2.settings
    from browser import PASSWORD, client, stop, unlocked

    cancelled = 1100  # past the 1000 streams Hypercorn's tree takes at once
    batch = 99  # under the 100 streams a connection may have open at once
    base, proc = unlocked(tmp_path, mode="tls")
    try:
        with client(base) as c:
            r = c.post(
                "/ui/api/welcome/admin",
                json={"password": PASSWORD, "email": "admin@home.lan",
                      "displayName": "Admin", "sex": "female"},
            )  # fmt: skip
            assert r.status_code == 200, r.text
        port = int(base.rsplit(":", 1)[1])
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the server's own certificate
        ctx.set_alpn_protocols(["h2"])
        with (
            socket.create_connection(("127.0.0.1", port), timeout=30) as raw,
            ctx.wrap_socket(raw, server_hostname="localhost") as sock,
        ):
            assert sock.selected_alpn_protocol() == "h2"
            h = _H2(sock, port)
            # A stream's answer sends its headers and waits for a window to send its body in.
            h.conn.update_settings({h2.settings.SettingCodes.INITIAL_WINDOW_SIZE: 0})
            for n in range(0, cancelled, batch):
                streams = [h.get("/healthz") for _ in range(min(batch, cancelled - n))]
                what = f"the headers of streams {n + 1} to {n + len(streams)}"
                got = h.read(h2.events.ResponseReceived, streams, what)
                assert {_status(got[s]) for s in streams} == {b"200"}
                for s in streams:
                    h.conn.reset_stream(s, error_code=h2.errors.ErrorCodes.CANCEL)
                # The resets read alone, before the next requests come, as a page load's do.
                h.conn.ping(n.to_bytes(8, "big"))
                h.read(h2.events.PingAckReceived, [0], f"the ping's answer after {n + batch}")
            last = h.get("/healthz")
            h.conn.increment_flow_control_window(2**16, stream_id=last)
            got = h.read(h2.events.StreamEnded, [last], f"an answer after {cancelled} cancels")
        assert _status(got[last]) == b"200"
    finally:
        stop(proc)
    # The answers cancelled went to a client gone: quietly (S13.7.9), never as an error.
    errors = [x for x in (tmp_path / "server.log").read_text().splitlines() if " ERROR " in x]
    assert errors == []


@pytest.mark.parametrize("host_app", [None, "host"])
def test_each_server_is_given_its_app_its_own_config_and_its_stop(config, monkeypatch, host_app):
    """S13.6: the listener serves the app with its own config and stops it through the trigger
    that first ends the event streams; the host commands' app, when given, is served on its
    socket's config (host.py) and stops with it."""
    import asyncio
    import signal

    from hypercorn.config import Config as HypercornConfig

    from moolakata import listener

    served, stopped = {}, []

    async def serve(app, hc, shutdown_trigger):
        assert isinstance(hc, HypercornConfig)
        served[app] = hc.bind
        if app != "host":  # the listener's own serve, whatever app it was handed
            signal.raise_signal(signal.SIGTERM)
        await shutdown_trigger()

    async def on_stop():
        stopped.append("streams")

    monkeypatch.setattr(listener, "serve", serve)
    asyncio.run(listener.run("app", config, on_stop, host_app=host_app))
    want = {"app": [config.bind]}
    if host_app:
        want["host"] = [f"unix:{config.socket_path}"]
    assert served == want and stopped == ["streams"]
