"""A WebSocket client of the standard library alone, for the lab's two JSON-RPC peers: TrueNAS's API
(wss, its own self-signed certificate) and the live ISO's installer (ws). Text messages only, as
JSON-RPC sends; a ping is answered, a close ends the connection. The lab needs no library for it:
the server's environment has none, and the lab adds nothing to its dependencies."""

import base64
import contextlib
import hashlib
import os
import socket
import ssl
import struct
from urllib.parse import urlsplit

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455's, for the handshake's answer
TEXT, CLOSE, PING, PONG, CONTINUATION = 0x1, 0x8, 0x9, 0xA, 0x0


class WebSocketError(OSError):
    pass


def accept_of(key: str) -> str:
    """The Sec-WebSocket-Accept a server answers the key with (RFC 6455 §4.2.2)."""
    return base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()  # noqa: S324 - the protocol's own hash


def encode_frame(opcode: int, payload: bytes, mask: bytes) -> bytes:
    """One final frame from a client, which masks every frame it sends (RFC 6455 §5.3)."""
    n = len(payload)
    if n < 126:
        head = struct.pack("!BB", 0x80 | opcode, 0x80 | n)
    elif n < 1 << 16:
        head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, n)
    else:
        head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, n)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def decode_frame(read) -> tuple[bool, int, bytes]:
    """One frame as `read(n)` gives its bytes: whether it ends its message, its opcode, its payload
    (unmasked, if the sender masked it)."""
    b0, b1 = read(2)
    n = b1 & 0x7F
    if n == 126:
        (n,) = struct.unpack("!H", read(2))
    elif n == 127:
        (n,) = struct.unpack("!Q", read(8))
    mask = read(4) if b1 & 0x80 else b""
    payload = read(n)
    if mask:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return bool(b0 & 0x80), b0 & 0x0F, payload


class WebSocket:
    def __init__(self, sock: socket.socket, buffered: bytes = b""):
        self.sock = sock
        self.buf = buffered

    @classmethod
    def connect(cls, url: str, timeout: float = 60) -> WebSocket:
        u = urlsplit(url)
        port = u.port or (443 if u.scheme == "wss" else 80)
        sock = socket.create_connection((u.hostname, port), timeout=timeout)
        if u.scheme == "wss":
            # The lab NAS's own self-signed certificate, reached on this machine's loopback.
            ctx = ssl._create_unverified_context()  # noqa: S323
            sock = ctx.wrap_socket(sock, server_hostname=u.hostname)
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall(
            (
                f"GET {u.path or '/'} HTTP/1.1\r\nHost: {u.hostname}:{port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode()
        )
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                raise WebSocketError(f"{url}: closed during the handshake")
            data += chunk
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise WebSocketError(f"{url}: answered {lines[0]}")
        headers = {k.strip().lower(): v.strip() for k, v in (h.split(":", 1) for h in lines[1:])}
        if headers.get("sec-websocket-accept") != accept_of(key):
            raise WebSocketError(f"{url}: the handshake's answer does not match its key")
        return cls(sock, rest)

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self.buf)))
            if not chunk:
                raise WebSocketError("the connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send_text(self, text: str) -> None:
        self.sock.sendall(encode_frame(TEXT, text.encode(), os.urandom(4)))

    def recv_text(self) -> str:
        parts: list[bytes] = []
        while True:
            fin, opcode, payload = decode_frame(self._read)
            if opcode == PING:
                self.sock.sendall(encode_frame(PONG, payload, os.urandom(4)))
                continue
            if opcode == CLOSE:
                raise WebSocketError("the peer closed the connection")
            if opcode in (TEXT, CONTINUATION):
                parts.append(payload)
                if fin:
                    return b"".join(parts).decode()

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.sock.sendall(encode_frame(CLOSE, b"", os.urandom(4)))
        self.sock.close()
