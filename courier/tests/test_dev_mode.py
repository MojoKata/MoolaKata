"""Dev mode's Courier (requirements S19.10.2): a process of its own from the checkout, paired and
confirmed at the server's start, unlocked again at the next start, and stopped with the
server."""

from moolakata.courier import client, manage
from moolakata.dev import courier as dev_courier


def test_dev_mode_runs_a_courier_paired_at_start_and_stops_it(server, admin_client):
    try:
        dev_courier.start(server)
        proc = server.courier_process
        assert proc is not None and proc.poll() is None
        view = admin_client.get("/ui/api/settings/courier").json()
        assert view["state"] == "paired" and view["confirmedAt"] and view["locked"] is False
        first = view["fingerprint"]
        # Its providers answer from the canned feeds, calling no source (S19.10.2).
        with server.db.read(unscoped="test") as s:
            peer = manage.peer(s, manage.paired(s))
        body = {
            "source": "tiingo",
            "want": "latest",
            "symbols": [{"symbol": "VTI", "class": "etf"}],
        }
        out, _ = client.call(server, peer, "prices", body)
        assert out["answers"][0]["outcome"] == "ok"
        dev_courier.stop(server)
        assert proc.poll() is not None and server.courier_process is None
        # The next start finds it paired, and hands it its key.
        dev_courier.start(server)
        view = admin_client.get("/ui/api/settings/courier").json()
        assert view["fingerprint"] == first and view["locked"] is False
        with server.db.read(unscoped="test") as s:
            assert manage.paired(s).confirmedAt is not None
    finally:
        dev_courier.stop(server)
    dev_courier.stop(server)  # stopped already: nothing to do


def test_a_checkout_without_courier_runs_without_one(server, monkeypatch, tmp_path):
    monkeypatch.setattr(dev_courier, "COURIER", tmp_path / "none")
    dev_courier.start(server)
    assert server.courier_process is None


def test_a_courier_that_does_not_come_up_is_left_and_the_server_runs_without_it(
    server, monkeypatch, admin_client
):
    # Its log line is for a person, held to no words (S17.3.11): the state it leaves is read.
    monkeypatch.setattr(dev_courier, "START_SECONDS", 0.3)
    monkeypatch.setattr(dev_courier.sys, "executable", "/bin/true")
    dev_courier.start(server)
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s) is None
    assert admin_client.get("/ui/api/settings/courier").json()["state"] != "paired"
    dev_courier.stop(server)
    assert getattr(server, "courier_process", None) is None
