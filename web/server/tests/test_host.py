"""The host commands' socket (S13.6, S15.4.2, S15.4.7, S15.5.2), its side in the server and the
command line's: refused when it would be anyone's but the server account's, and saying so
when nothing answers on it."""

import dataclasses
import os
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from moolakata import host
from moolakata import words as msg
from moolakata.app import Server
from moolakata.config import RefuseStart


def test_a_locked_server_says_so_and_makes_no_backup(keyed_config):
    """S15.4.7: `keys unlock` reads the lock's state over the socket; `db backup` against a
    locked server is refused, saying what to do first."""
    c = TestClient(host.create_host_app(Server(config=keyed_config)), base_url="http://host")
    state = c.get("/host/unlock").json()
    assert state["locked"] is True
    r = c.post("/host/backup")
    assert r.status_code == 503
    assert (r.json()["code"], r.json()["values"]) == ("locked", {"at": "host"})
    assert r.json()["detail"] == msg.text("locked", {"at": "host"})


def test_the_sockets_folder_is_made_the_servers_own(config):
    """S13.6: made 0700 when missing, and made 0700 again when others could open it."""
    folder = config.socket_path.parent
    assert host.prepare(config) == config.socket_path
    assert folder.stat().st_mode & 0o777 == 0o700
    folder.chmod(0o755)
    host.prepare(config)
    assert folder.stat().st_mode & 0o777 == 0o700


def test_a_socket_folder_that_cant_be_made_or_is_anothers_refuses_the_start(
    config, tmp_path, monkeypatch
):
    (tmp_path / "file").write_text("not a folder")
    blocked = dataclasses.replace(config, socket_path=tmp_path / "file" / "run" / "sock")
    with pytest.raises(RefuseStart) as e:
        host.prepare(blocked)
    assert str(e.value).startswith(f"the host commands' socket cannot be made in {tmp_path}/file")
    assert "(the container needs a tmpfs there owned by its account" in str(e.value)
    monkeypatch.setattr(os, "geteuid", lambda: os.getuid() + 1)
    with pytest.raises(RefuseStart, match="belongs to another account: it must be this server"):
        host.prepare(config)


def test_the_command_line_says_when_no_server_answers(config):
    """`keys unlock` and `db backup` against no server: no socket at all, or one nobody
    listens on (a server that stopped without removing it)."""
    with pytest.raises(host.NotRunning, match="no server is running here"), host.client(config):
        pass
    config.socket_path.parent.mkdir(parents=True)
    left = socket.socket(socket.AF_UNIX)
    left.bind(str(config.socket_path))
    left.close()
    with (
        pytest.raises(host.NotRunning, match="the server is not answering on"),
        host.client(config, timeout=2) as c,
    ):
        c.get("/host/unlock")


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        (
            httpx.Response(503, json={"detail": "The server is locked: unlock it first."}),
            "The server is locked: unlock it first.",
        ),
        (httpx.Response(500, json={"code": "x"}), '{"code":"x"}'),
        (httpx.Response(502, text="Bad Gateway"), "Bad Gateway"),
    ],
)
def test_a_refusal_is_told_by_its_detail_or_else_its_text(answer, said):
    assert host.detail(answer) == said


def test_the_host_socket_serves_no_api_description(keyed_config):
    """S13.6: the host commands' socket answers only its commands: no OpenAPI description nor
    the pages built on it."""
    c = TestClient(host.create_host_app(Server(config=keyed_config)), base_url="http://host")
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert c.get(path).status_code == 404, path


def test_the_sockets_folder_is_made_with_its_parents_and_one_only_its_owner_opens_is_left_be(
    config, tmp_path
):
    """S13.6: a socket folder missing with its parents is made, 0700; one only its owner may
    open is left as it is (here sticky as well), and one others may open, even one its owner
    can't, is made 0700."""
    deep = dataclasses.replace(config, socket_path=tmp_path / "a" / "b" / "run" / "sock")
    assert host.prepare(deep) == deep.socket_path
    folder = deep.socket_path.parent
    assert folder.stat().st_mode & 0o7777 == 0o700
    folder.chmod(0o1700)
    host.prepare(deep)
    assert folder.stat().st_mode & 0o7777 == 0o1700
    folder.chmod(0o660)
    host.prepare(deep)
    assert folder.stat().st_mode & 0o7777 == 0o700


def test_the_host_sockets_server_logs_its_errors_and_names_no_software(config, caplog):
    """S13.6, S13.7.8: the socket's web server writes its errors to the server's log, and its
    answers carry no header naming the software."""
    import asyncio
    import logging

    from hypercorn.logging import Logger

    hc = host.hypercorn_config(config)
    with caplog.at_level(logging.INFO):
        asyncio.run(Logger(hc).error("the socket's server failed"))
    assert "the socket's server failed" in caplog.text
    assert [name for name, _ in hc.response_headers("h11")] == [b"date"]
