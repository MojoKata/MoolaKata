"""The server's side of MoolaKata Courier without a Courier running (requirements S19.5, S19.8,
S19.9, S19.3.3): Settings › Courier with none paired, its pairing code, the guard allowing
Courier's host by name for its client alone, nothing answered from Courier's address, and the
alerts' timings. Courier's own tests (courier/tests/) pair a real one with this server."""

import datetime as dt
import json

import pytest

from moolakata import clock, ids, middleware, settings
from moolakata.courier import client as courier_client
from moolakata.courier import manage
from moolakata.ids import SYSTEM
from moolakata.links import keys
from moolakata.store.entities.courier import Courier


def test_settings_courier_with_none_paired(server, admin_client):
    from conftest import make_user, sign_in

    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["state"] == "none" and view["address"] == "https://courier:37376"
    assert view["fingerprint"] is None and view["hosts"] == [] and view["credentials"] == []
    make_user(server, "jo")
    assert sign_in(server, "jo").get("/ui/api/settings/courier").status_code == 403
    for path in ("confirm", "unpair"):
        assert admin_client.post(f"/ui/api/settings/courier/{path}").status_code == 404
    r = admin_client.post(
        "/ui/api/settings/courier/credentials/smtpPassword",
        json={"box": "x", "host": "h", "sealedAt": "2026-12-27T21:00:00Z"},
    )
    assert r.status_code == 409 and r.json()["code"] == "not-confirmed"


def test_a_pairing_code_names_this_server_and_a_secret_kept_only_as_its_hash(server, admin_client):
    made = admin_client.post("/ui/api/settings/courier/pairings").json()
    assert made["command"] == f"docker compose exec courier moolakata-courier pair {made['code']}"
    body = json.loads(keys.unb64(made["code"][5:]))
    assert made["code"].startswith("mkc1.") and set(body) == {"f", "c"}
    assert body["f"] == keys.own_public(server)[1]
    with server.db.read(unscoped="test") as s:
        row = manage.code_out(s)
        assert row.codeHash == manage._hash(body["c"]) and body["c"] not in json.dumps(
            row.__dict__, default=str
        )
    view = admin_client.get("/ui/api/settings/courier").json()
    assert view["state"] == "pairing" and view["codeExpiresAt"]
    # A second code withdraws the first.
    admin_client.post("/ui/api/settings/courier/pairings")
    with server.db.read(unscoped="test") as s:
        assert manage.code_out(s).codeHash != row.codeHash
    # Unpair withdraws a code out, with nothing to tell.
    assert manage.unpair(server, SYSTEM) is False
    assert admin_client.get("/ui/api/settings/courier").json()["state"] == "none"


def test_the_guard_allows_couriers_host_by_name_for_its_client_alone(server):
    from moolakata import net
    from moolakata.ui.prices import apply_egress

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "courierAddress", "https://127.0.0.1:37376", SYSTEM)
    apply_egress(server)
    # No Courier paired and no code waiting: nothing to reach.
    with pytest.raises(net.EgressRefused, match="not a host"):
        server.guard.check("127.0.0.1", 37376, "courier")
    manage.pair_code(server, SYSTEM)
    assert server.guard.check("127.0.0.1", 37376, "courier") == "127.0.0.1"
    with pytest.raises(net.EgressRefused, match="loopback"):
        server.guard.check("127.0.0.1", 37376, "link")
    assert courier_client.host_of("https://Courier:37376/") == "courier"


def row(server, **kw) -> str:
    now = clock.now()
    with server.db.tx(unscoped="test") as s:
        r = Courier(
            id=ids.new_id("Cour"),
            state="paired",
            courierKey=keys.b64(bytes(range(32))),
            certificate="ab" * 32,
            pairedAt=now,
            pairedById=SYSTEM,
            lastHeardAt=now,
            **kw,
        )
        s.add(r)
        return r.id


def test_nothing_is_answered_from_a_paired_couriers_address(server, monkeypatch):
    from moolakata.ui import prices

    row(server)
    found = [(2, 1, 6, "", ("172.30.37.3", 0)), (2, 1, 6, "", ("127.0.0.1", 0))]
    monkeypatch.setattr("socket.getaddrinfo", lambda host, port, type=0: found)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "courierAddress", "https://courier:37376", SYSTEM)
    prices.apply_egress(server)
    assert server.courier_addresses == frozenset({"172.30.37.3"})
    assert middleware.AddressRanges._plain("::ffff:172.30.37.3") == "172.30.37.3"
    assert middleware.AddressRanges._plain("not an address") == "not an address"


def test_a_request_from_couriers_address_is_answered_not_found(server):
    from fastapi.testclient import TestClient

    from moolakata.app import create_app

    server.courier_addresses = frozenset({"testclient"})
    with TestClient(create_app(server), client=("testclient", 50000)) as c:
        assert c.get("/healthz").status_code == 404
    server.courier_addresses = frozenset()


def test_silent_after_15_minutes_and_locked_five_after_its_key(server):
    rid = row(server, confirmedAt=clock.now(), confirmedById=SYSTEM)
    with server.db.tx(unscoped="test") as s:
        r = s.get(Courier, rid)
        now = r.lastHeardAt
        assert manage.silent_for(r, now + dt.timedelta(minutes=14)) is None
        assert manage.silent_for(r, now + dt.timedelta(minutes=15)) == dt.timedelta(minutes=15)
        assert manage.locked_alert(r) is False
        r.locked, r.keyHandedAt = True, now
        assert manage.locked_alert(r, now + dt.timedelta(minutes=4)) is False
        assert manage.locked_alert(r, now + dt.timedelta(minutes=5)) is True
        r.wrongKey = True
        assert manage.locked_alert(r)
        r.state = "ended"
        assert manage.silent_for(r) is None and manage.locked_alert(r) is False


def test_a_jobs_last_calls_are_kept_only_in_their_shape():
    said = {"prices": {"at": "2026-12-27T21:00:00Z", "outcome": "ok"}, "bad": {"at": 3},
            7: {"at": "x", "outcome": "y"}, "x": "y"}  # fmt: skip
    assert json.loads(manage._jobs(said)) == {"prices": said["prices"]}
    assert manage._jobs(None) == "{}"


def test_the_minutes_check_with_courier_out_of_reach_keeps_its_last_error(server):
    from moolakata.ui.prices import apply_egress

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "courierAddress", "https://127.0.0.1:1", SYSTEM)
    rid = row(server)
    apply_egress(server)
    manage.check(server)
    with server.db.read(unscoped="test") as s:
        assert s.get(Courier, rid).lastError == "unreachable"
    with pytest.raises(courier_client.CourierError) as e:
        courier_client.hello(server, courier_client.Peer("https://127.0.0.1:1", None, "ab" * 32))
    assert e.value.code == "unreachable"
