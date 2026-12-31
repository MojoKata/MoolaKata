"""Courier's one listening port (requirements S19.3.2): HTTPS on 37376, with the certificate made
at its first start, for the server's calls at `/courier/v1/` and, at every other path, its page
(S19.5.6). Each call is read whole, at most 2 MB, and answered whole, but a job's files, passed
on in chunks as they arrive (S19.7.4); the log names each call and its outcome, never what it
carried (S19.7)."""

import http.server
import json
import logging
import socketserver
import ssl
import threading
from pathlib import Path

from . import texts, tlscert
from .core import MAX_CALL, Courier
from .page import BODY_LIMIT, Page
from .signing import Refused

log = logging.getLogger("moolakata.courier")

HANDSHAKE_SECONDS = 20


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, courier: Courier, ctx: ssl.SSLContext, page: Page):
        self.courier = courier
        self.ctx = ctx
        self.page = page
        super().__init__(address, handler)

    def finish_request(self, request, client_address):
        # TLS is made in the call's own thread, so a slow handshake holds no other call.
        request.settimeout(HANDSHAKE_SECONDS)
        try:
            tls = self.ctx.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError) as e:
            log.info("a TLS handshake from %s failed: %s", client_address[0], type(e).__name__)
            return
        self.RequestHandlerClass(tls, client_address, self)


class _Handler(http.server.BaseHTTPRequestHandler):
    server: _Server
    protocol_version = "HTTP/1.1"
    server_version = "MoolaKata-Courier"
    sys_version = ""

    def log_message(self, format, *args):
        log.debug(format, *args)

    def _answer(self, status: int, headers: dict, body) -> None:
        self.send_response(status)
        if isinstance(body, bytes):
            if "Content-Type" not in headers:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
        else:
            self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.close_connection = True
        if isinstance(body, bytes):
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        self._chunks(body)

    def _chunks(self, parts) -> None:
        """A job's files as they arrive (S19.7.4), in chunks: one cut off part-way ends with no
        last chunk, so the server sees the answer was not whole."""
        try:
            for part in parts:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
            self.wfile.write(b"0\r\n\r\n")
        except Exception as e:  # GitHub, the network, the server gone: logged by kind
            log.info("a streamed answer was cut off: %s", type(e).__name__)
        finally:
            close = getattr(parts, "close", None)
            if close is not None:
                close()

    def _call(self, method: str) -> None:
        headers = {k.lower(): v for k, v in self.headers.items()}
        path = self.path.split("?", 1)[0]
        # Its page at every path but the server's calls' (S19.5.6), its forms at most 16 KB.
        page = not path.startswith("/courier/")
        try:
            length = int(headers.get("content-length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > (BODY_LIMIT if page else MAX_CALL):
            if page:
                said = texts.text("form-too-large", {"most": BODY_LIMIT // 1024})
                self._answer(413, {"Content-Type": "text/plain"}, said.encode())
                return
            refused = Refused("too-large", 413, reason="call-too-large", most=MAX_CALL >> 20)
            self._answer(413, {}, json.dumps(refused.answer()).encode())
            return
        body = self.rfile.read(length) if length else b""
        peer = self.client_address[0]
        if page:
            status, out_headers, out = self.server.page.handle(method, path, headers, body, peer)
        else:
            status, out_headers, out = self.server.courier.handle(method, path, headers, body, peer)
        log.info("%s %s: %s", method, path, status)
        self._answer(status, out_headers, out)

    def do_GET(self):
        self._call("GET")

    def do_HEAD(self):
        self._call("HEAD")

    def do_POST(self):
        self._call("POST")


class Listener:
    """The HTTPS listener, from Courier's start: its certificate made then if there is none."""

    def __init__(self, courier: Courier, host: str, port: int, page: Page | None = None) -> None:
        self.courier = courier
        self.address = (host, port)
        self.page = page or Page(courier)
        self._server: _Server | None = None
        self._lock = threading.Lock()

    @property
    def port(self) -> int | None:
        s = self._server
        return s.server_address[1] if s is not None else None

    def ensure(self) -> None:
        """Listening, with the certificate kept or a new one."""
        with self._lock:
            if self._server is not None:
                return
            self.courier.data.mkdir(mode=0o700, parents=True, exist_ok=True)
            tlscert.ensure(self.courier.tls, self.courier.names)
            self._server = _Server(
                self.address, _Handler, self.courier, tlscert.context(self.courier.tls), self.page
            )
            threading.Thread(
                target=self._server.serve_forever, name="courier-listener", daemon=True
            ).start()
            log.info("listening on %s:%s", *self._server.server_address[:2])

    def reload(self) -> None:
        """A renewed certificate, served from the next handshake on."""
        with self._lock:
            if self._server is not None:
                folder: Path = self.courier.tls
                self._server.ctx.load_cert_chain(folder / "cert.pem", folder / "key.pem")

    def stop(self) -> None:
        with self._lock:
            s, self._server = self._server, None
        if s is not None:
            s.shutdown()
            s.server_close()
