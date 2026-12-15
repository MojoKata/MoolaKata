"""The port the tests give each server they start (tests/browser.py)."""

import errno
import socket

import pytest
from browser import reserved_port
from hypercorn.config import Config


def test_a_reserved_port_is_refused_to_any_other_bind_and_its_server_listens_on_it():
    """A port handed to a server stays refused to every other bind (a bind to port 0, another
    xdist worker's, or a connection's own port is never given it) through the seconds before
    its server binds it, and the server, binding as the listener does, listens on it all the
    same (See GH #910)."""
    port = reserved_port()
    with socket.socket() as other, pytest.raises(OSError) as refused:
        other.bind(("127.0.0.1", port))
    assert refused.value.errno == errno.EADDRINUSE
    hc = Config()
    hc.bind = [f"127.0.0.1:{port}"]
    (server,) = hc.create_sockets().insecure_sockets
    with server:
        server.listen()
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
