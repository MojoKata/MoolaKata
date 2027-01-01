"""The server's side of MoolaKata Courier without a Courier running (requirements S19.5, S19.8,
S19.9, S19.3.3): Settings › Courier with none paired, its pairing code, the guard allowing
Courier's host by name for its client alone, nothing answered from Courier's address, and the
alerts' timings; and with Courier's answers stood in for, each answer that is not Courier's or
not whole refused, at the pairing, the confirmation and the minute's check. Courier's own tests
(courier/tests/) pair a real one with this server."""

import datetime as dt
import json

import httpx
import kept_words as kept
import pytest

from moolakata import clock, ids, middleware, settings, tandem, words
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
    # No folder shared with a Courier beside it: shown, for Courier's page (S19.5.2).
    assert made["via"] == "page"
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
    assert server.guard.check("127.0.0.1", 37376, "courier") == ["127.0.0.1"]
    with pytest.raises(net.EgressRefused, match="loopback"):
        server.guard.check("127.0.0.1", 37376, "link")
    assert courier_client.host_of("https://Courier:37376/") == "courier"


def row(server, **kw) -> str:
    now = clock.now()
    with server.db.tx(unscoped="test") as s:
        fields = {
            "state": "paired",
            "courierKey": keys.b64(bytes(range(32))),
            "certificate": "ab" * 32,
            "pairedAt": now,
            "pairedById": SYSTEM,
            "lastHeardAt": now,
        }
        r = Courier(id=ids.new_id("Cour"), **(fields | kw))
        s.add(r)
        return r.id


def test_two_unpairs_at_once_end_the_pairing_once(server, monkeypatch):
    """S19.5.5: while Courier is told to unpair, another admin's Unpair ends the pairing: the
    first ends nothing again, so the pairing is ended once, by the one who ended it."""
    from conftest import make_user
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    rid = row(server, confirmedAt=clock.now(), confirmedById=SYSTEM)
    other = make_user(server, "other").id
    told = []

    def call(srv, where, name, body, *a, **kw):
        assert name == "unpair"
        told.append(where)
        if len(told) == 1:
            assert manage.unpair(server, other) is True  # the other admin's, meanwhile
        return {}, None

    monkeypatch.setattr(manage.client, "call", call)
    assert manage.unpair(server, SYSTEM) is True and len(told) == 2
    with server.db.read(unscoped="test") as s:
        r = s.get(Courier, rid)
        assert (r.state, r.endedById) == ("ended", other)
        kinds = select(Activity.actorId).where(Activity.kind == "courier.unpaired")
        assert s.scalars(kinds).all() == [other]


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
        assert s.get(Courier, rid).lastFailure == "unreachable"
    with pytest.raises(courier_client.CourierError) as e:
        courier_client.hello(server, courier_client.Peer("https://127.0.0.1:1", None, "ab" * 32))
    assert e.value.code == "unreachable"


def test_a_courier_whose_last_call_found_another_release_is_alerted_until_one_answers(server):
    """S19.5.4, S12.11.1: the server speaks only to its own release; a paired Courier's last
    call refused for another is an admins' alert, quoting why, until a call answers again."""
    from moolakata import alerts

    rid = row(server, confirmedAt=clock.now(), confirmedById=SYSTEM)
    said = {"courier": "99.0.0", "server": tandem.ours(), "newer": "courier"}
    refused = courier_client.CourierError("version-other", reason="courier-version-other", **said)

    def causes():
        with server.db.read(unscoped="test") as s:
            return [c for c in alerts.courier(s, server) if c.kind == "courier-version"]

    with server.db.tx(unscoped="test") as s:
        manage.failed(s.get(Courier, rid), refused)
    [cause] = causes()
    assert (cause.key, cause.title.code, cause.link) == (
        "courier:version",
        "alert.courier-version-title",
        "/ui/settings/courier",
    )
    assert (cause.about.code, cause.about.values["why"]) == (
        "alert.courier-version-about",
        [words.entry("courier-version-other", **said)],
    )
    with server.db.tx(unscoped="test") as s:
        manage.failed(s.get(Courier, rid), None)
    assert causes() == [], "its own release answered: nothing to alert"


def test_a_courier_never_heard_from_nor_paired_at_a_time_is_not_silent():
    assert manage.silent_for(Courier(id="Cour_x", state="paired", pairedById=SYSTEM)) is None


def test_a_couriers_host_that_does_not_resolve_is_passed_over(server, monkeypatch):
    import socket

    from moolakata.ui import prices

    def resolve(host, port, type=0):
        if host == "gone.lan":
            raise socket.gaierror(-2, "Name or service not known")
        return [(2, 1, 6, "", ("172.30.37.3", 0))]

    monkeypatch.setattr("socket.getaddrinfo", resolve)
    assert prices.courier_addresses(server, ["gone.lan", "courier"]) == {"172.30.37.3"}


# ---------- Courier's answers, stood in for (S19.5.2, S19.5.4)

COUR = courier_client.COUR


class Answering(httpx.Client):
    """Courier's address, each request answered by the test, as `net.Client` reaches it."""

    def get_bytes(self, url, **kw):
        r = self.get(url, **kw)
        return r, r.content


@pytest.fixture
def answering(monkeypatch):
    def network(answer):
        monkeypatch.setattr(
            courier_client.net,
            "Client",
            lambda guard, **kw: Answering(transport=httpx.MockTransport(answer)),
        )

    return network


def answer(server, key, request, body: bytes, code_key: bytes | None = None, version=None):
    """Courier's answer to `request`, signed by `key` (courier/protocol.md §3.3), naming its
    release, this server's unless `version` (§6); at pairing, with the HMAC under the code's
    secret too."""
    from moolakata.links import signing

    asked = signing.Asked(
        request.headers[COUR.h("Nonce")],
        keys.own_public(server)[1],
        signing.body_hash(request.content),
    )
    headers = signing.sign_answer(key, 200, body, asked, scheme=COUR)
    if code_key is not None:
        text = signing._answer_lines(COUR, 200, signing.body_hash(body), headers[COUR.h("Time")],
                                     asked)  # fmt: skip
        headers["MK-Courier-Code"] = courier_client.mac(code_key, text)
    headers["MK-Version"] = version or tandem.ours()
    return httpx.Response(200, content=body, headers=headers)


def test_an_answer_signed_but_no_json_object_or_not_under_the_codes_secret_is_refused(
    server, answering
):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    peer = courier_client.Peer("https://courier:37376", keys.raw_public(key.public_key()), "ab")
    for body in (b"not json", b"[1]", b'"text"'):
        answering(lambda r, b=body: answer(server, key, r, b))
        with pytest.raises(courier_client.CourierError) as e:
            courier_client.call(server, peer, "status", {})
        assert (e.value.code, e.value.reason) == ("answer-invalid", "courier-answer-not-object")
    # At pairing the answer is made with the code's secret as well, or it is not Courier's.
    code_key = bytes(range(32))
    answering(lambda r: answer(server, key, r, b"{}", code_key=bytes(32)))
    with pytest.raises(courier_client.CourierError) as e:
        courier_client.call(server, peer, "pair", {}, code_key)
    assert (e.value.code, e.value.reason) == ("answer-unsigned", "courier-answer-secret-other")
    answering(lambda r: answer(server, key, r, b'{"key": "k"}', code_key=code_key))
    assert courier_client.call(server, peer, "pair", {}, code_key)[0] == {"key": "k"}


@pytest.mark.parametrize(("theirs", "newer"), [("0.0.1", "server"), ("99.0.0-dev", "courier")])
def test_a_courier_of_another_release_is_refused_naming_both(server, answering, theirs, newer):
    """S19.5.4, courier/protocol.md §6: the server speaks only to its own release. A Courier
    answering as another, its refusal of this server's call too, and its hello at pairing, are
    refused in this server's words, naming both and which to update; a `-dev` build is its
    version's."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from moolakata import net

    key = Ed25519PrivateKey.generate()
    peer = courier_client.Peer("https://courier:37376", keys.raw_public(key.public_key()), "ab")
    said = {"courier": theirs, "server": tandem.ours(), "newer": newer}
    answering(lambda r: answer(server, key, r, b"{}", version=theirs))
    with pytest.raises(courier_client.CourierError) as e:
        courier_client.call(server, peer, "status", {})
    assert (e.value.code, e.value.reason, e.value.values) == (
        "version-other",
        "courier-version-other",
        said,
    )
    assert e.value.message == words.text("courier-version-other", said)
    hello = {"state": "waiting", "version": theirs, "key": None}
    answering(lambda r: httpx.Response(200, json=hello))
    with pytest.raises(courier_client.CourierError) as e:
        courier_client.hello(server, courier_client.Peer(peer.address, None, net.ANY_KEY))
    assert (e.value.code, e.value.values) == ("version-other", said)
    # Each call names this server's release; a Courier of it, a `-dev` build's, is taken.
    seen = []

    def own(r):
        seen.append(r.headers["MK-Version"])
        return answer(server, key, r, b"{}", version=tandem.release(tandem.ours()) + "-dev")

    answering(own)
    assert courier_client.call(server, peer, "status", {})[0] == {}
    assert seen == [tandem.ours()]


@pytest.mark.parametrize(
    "said",
    [
        httpx.Response(200, text="<html>a router's sign-in page</html>"),
        httpx.Response(200, json=["protocols"]),
        httpx.Response(200, json={"state": "waiting"}),
        httpx.Response(200, json={"version": "0.2.0"}),
        httpx.Response(404, json={"protocols": [1]}),
    ],
)
def test_a_service_at_couriers_address_that_does_not_say_hello_as_courier_is_not_it(
    server, answering, said
):
    from moolakata import net

    answering(lambda r: said)
    with pytest.raises(courier_client.CourierError) as e:
        courier_client.hello(
            server, courier_client.Peer("https://courier:37376", None, net.ANY_KEY)
        )
    assert (e.value.code, e.value.reason, e.value.values) == (
        "not-moolakata-courier",
        "courier-not-courier",
        {"address": "https://courier:37376"},
    )


# ---------- pairing, confirming and the minute's check, Courier stood in for (S19.5, S19.8)

PUBLIC = keys.b64(bytes(range(100, 132)))  # the key of the Courier that pairs


def _pairing(admin_client) -> None:
    assert admin_client.post("/ui/api/settings/courier/pairings").status_code == 201


def _state(admin_client) -> str:
    return admin_client.get("/ui/api/settings/courier").json()["state"]


def test_a_pairing_goes_on_only_with_courier_waiting_and_naming_a_key(
    server, admin_client, monkeypatch
):
    assert manage.poll_pairing(server) is False, "no code is out"
    _pairing(admin_client)
    said: dict = {}
    monkeypatch.setattr(courier_client, "hello", lambda srv, peer: (said, None))
    monkeypatch.setattr(courier_client, "call", lambda *a, **kw: pytest.fail("not asked to pair"))
    # Paired already, or naming no key it could hold: it waits for the next poll.
    for out in ({"state": "paired"}, {"state": "waiting", "key": 5}):
        said.clear()
        said.update(out)
        assert manage.poll_pairing(server) is False
    for key in ("a", keys.b64(bytes(31))):
        said.update(state="waiting", key=key)
        with pytest.raises(courier_client.CourierError) as e:
            manage.poll_pairing(server)
        assert (e.value.code, e.value.reason) == ("answer-invalid", "courier-key-unread")
    assert _state(admin_client) == "pairing"


def _courier_answers_pair(monkeypatch, during=lambda: None) -> None:
    monkeypatch.setattr(
        courier_client, "hello", lambda srv, peer: ({"state": "waiting", "key": PUBLIC}, None)
    )

    def pair(srv, where, name, body, code_key=None):
        assert (name, where.public, code_key is not None) == ("pair", keys.unb64(PUBLIC), True)
        # The server's address rides in the signed pairing (S19.3.5.1): none set here.
        assert body == {"version": srv.version, "address": None}
        during()
        out = {"key": PUBLIC, "certificate": "cd" * 32, "version": "1.7.0"}
        return out, "cd" * 32

    monkeypatch.setattr(courier_client, "call", pair)


def test_a_pairing_finished_replaces_the_courier_paired_before_it(
    server, admin_client, monkeypatch
):
    old = row(server, confirmedAt=clock.now(), confirmedById=SYSTEM)
    _pairing(admin_client)
    _courier_answers_pair(monkeypatch)
    assert manage.poll_pairing(server) is True
    with server.db.read(unscoped="test") as s:
        assert s.get(Courier, old).state == "ended"
        now = manage.paired(s)
        assert (now.courierKey, now.certificate, now.courierVersion) == (
            PUBLIC, "cd" * 32, "1.7.0",
        )  # fmt: skip
        assert now.locked is True and now.confirmedAt is None


def test_a_code_that_expired_while_courier_answered_pairs_nothing(
    server, admin_client, monkeypatch
):
    def expire():
        with server.db.tx(unscoped="test") as s:
            manage.code_out(s).codeExpiresAt = clock.now() - dt.timedelta(seconds=1)

    _pairing(admin_client)
    _courier_answers_pair(monkeypatch, during=expire)
    assert manage.poll_pairing(server) is False
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s) is None


def test_while_a_code_waits_the_check_comes_again_in_15_seconds(server, admin_client, monkeypatch):
    _pairing(admin_client)

    def away(srv, peer):
        raise courier_client.CourierError("unreachable", said="Courier cannot be reached.")

    monkeypatch.setattr(courier_client, "hello", away)

    class Ctx:
        def __init__(self) -> None:
            self.asked: list[float] = []

        def again(self, seconds):
            self.asked.append(seconds)

    ctx = Ctx()
    manage.check(server, ctx)
    assert ctx.asked == [manage.POLL_SECONDS] == [15]
    assert _state(admin_client) == "pairing"


def test_a_pairing_that_cannot_reach_courier_says_so_until_courier_answers(
    server, admin_client, monkeypatch
):
    """S19.9: while a pairing cannot reach Courier, Settings › Courier shows its last error, as
    it does for a paired Courier, until Courier answers; once paired, none is left."""
    _pairing(admin_client)

    def view():
        return admin_client.get("/ui/api/settings/courier").json()

    assert view()["lastFailure"] is None, "not tried yet"
    said: dict = {"error": courier_client.CourierError("unreachable", said="Cannot reach it.")}

    def hello(srv, peer):
        if "error" in said:
            raise said["error"]
        return {"state": "paired"}, None

    monkeypatch.setattr(courier_client, "hello", hello)
    manage.check(server)
    assert (view()["state"], view()["lastFailure"]) == ("pairing", "unreachable")
    assert kept.shown(view()["lastError"]) == "Cannot reach it.", "why, as the error said it"
    said["error"] = courier_client.CourierError("not-moolakata-courier", said="Not Courier.")
    manage.check(server)
    assert view()["lastFailure"] == "not-moolakata-courier"
    # Courier's own refusal: its words kept for the refused pill (S19.9), at most 500.
    words = "Call not taken: Courier has no call status." + " more" * 200
    said["error"] = courier_client.CourierError("call-unknown", 404, said=words)
    manage.check(server)
    got = view()
    assert (got["lastFailure"], kept.shown(got["lastError"])) == (
        "call-unknown", words[:500]
    )  # fmt: skip
    said.clear()  # it answers, though not waiting for a code yet
    manage.check(server)
    assert (view()["state"], view()["lastFailure"], view()["lastError"]) == (
        "pairing", None, None
    )  # fmt: skip
    said["error"] = courier_client.CourierError("unreachable", said="Cannot reach it.")
    manage.check(server)
    assert view()["lastFailure"] == "unreachable"
    _courier_answers_pair(monkeypatch)
    monkeypatch.setattr(manage, "confirm", lambda srv, by: False)  # paired on its page
    monkeypatch.setattr(courier_client, "call", _pair_then_status(courier_client.call))
    manage.check(server)
    got = view()
    assert (got["state"], got["lastFailure"]) == ("paired", None)


def _pair_then_status(pair):
    """`pair` as the test answers it, then Courier's status, unlocked."""

    def call(srv, where, name, body, code_key=None):
        if name == "pair":
            return pair(srv, where, name, body, code_key)
        return {"locked": True, "version": "1.7.0", "jobs": {}}, None

    return call


def test_a_sealing_key_is_taken_only_signed_by_the_courier_key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    public, sealing = keys.raw_public(key.public_key()), bytes(range(32))
    sig = key.sign(manage.SEALING_LABEL + sealing)
    assert manage.signed_by(public, manage.SEALING_LABEL, sealing, sig)
    assert not manage.signed_by(public, manage.SEALING_LABEL, bytes(32), sig)  # another key
    assert not manage.signed_by(public, manage.SEALING_LABEL, sealing, sig[:10])
    assert not manage.signed_by(public[:31], manage.SEALING_LABEL, sealing, sig)  # no key


def _signed_sealing(key, sealing: bytes) -> dict:
    return {
        "sealingKey": keys.b64(sealing),
        "sealingSignature": keys.b64(key.sign(manage.SEALING_LABEL + sealing)),
    }


def test_confirm_takes_only_a_sealing_key_the_courier_key_signed_and_says_why_not(
    server, admin_client, monkeypatch
):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    row(server, courierKey=keys.b64(keys.raw_public(key.public_key())))
    answers: list = []

    def unlock(srv, where, name, body, code_key=None):
        assert name == "unlock" and body["make"] is True
        out = answers.pop(0)
        if isinstance(out, Exception):
            raise out
        return out, None

    monkeypatch.setattr(courier_client, "call", unlock)
    good = _signed_sealing(key, bytes(range(32, 64)))

    def confirm(out):
        answers.append(out)
        r = admin_client.post("/ui/api/settings/courier/confirm")
        return r.status_code, r.json()

    for out in ({"sealingKey": "a", "sealingSignature": "a"},
                {**good, "sealingSignature": keys.b64(bytes(64))}, {}):  # fmt: skip
        status, got = confirm(out)
        assert (status, got["code"], got["detail"]) == (
            502, "answer-invalid", words.text("courier-sealing-unsigned"),
        )  # fmt: skip
    # A refusal of Courier's own is said by its code, in its words; one the server makes, by
    # its code.
    why = "Store not opened: it does not open with this key (pair Courier again)"
    status, got = confirm(courier_client.CourierError("store-key-wrong", 403, said=why))
    assert (status, got["code"], got["detail"]) == (502, "store-key-wrong", why)
    status, got = confirm(
        courier_client.CourierError("unreachable", said="Courier cannot be reached.")
    )
    assert (status, got["code"]) == (502, "unreachable")
    status, got = confirm(good)
    assert status == 200 and got["sealingKey"] == good["sealingKey"] and got["confirmedAt"]


def test_a_courier_unlocked_again_with_another_sealing_key_is_not_taken(server, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    kept = _signed_sealing(key, bytes(range(32, 64)))
    rid = row(server, courierKey=keys.b64(keys.raw_public(key.public_key())),
              confirmedAt=clock.now(), confirmedById=SYSTEM, locked=True, **kept)  # fmt: skip

    def call(srv, where, name, body, code_key=None):
        if name == "status":
            return {"locked": True}, None
        assert name == "unlock" and body["make"] is False
        return _signed_sealing(key, bytes(range(64, 96))), None

    monkeypatch.setattr(courier_client, "call", call)
    manage.check(server)
    with server.db.read(unscoped="test") as s:
        r = s.get(Courier, rid)
        assert (r.lastFailure, r.wrongKey, r.locked) == ("answer-invalid", False, True)
        assert r.sealingKey == kept["sealingKey"] and r.keyHandedAt is not None


def _confirmed_row(server) -> Courier:
    rid = row(server, confirmedAt=clock.now(), confirmedById=SYSTEM, locked=False,
              sealingKey=keys.b64(bytes(32)), sealingSignature=keys.b64(bytes(64)))  # fmt: skip
    with server.db.read(unscoped="test") as s:
        return s.get(Courier, rid)


def test_a_credential_courier_could_not_be_told_to_forget_waits_for_the_next_check(
    server, monkeypatch, caplog
):
    r = _confirmed_row(server)
    asked = []

    def call(srv, where, name, body, code_key=None):
        asked.append(body)
        raise courier_client.CourierError("unreachable", said="Courier cannot be reached.")

    monkeypatch.setattr(courier_client, "call", call)
    with caplog.at_level("INFO", logger="moolakata.courier"):
        manage.forget_unnamed(server, r, {"smtpPassword": "old.lan", "priceKey:tiingo": "x.lan"})
    # The first, by its setting; the rest left for the next check, Courier being away.
    assert asked == [{"setting": "priceKey:tiingo", "forget": True}]
    assert "Courier did not forget a credential: unreachable" in caplog.text


def test_a_box_courier_cannot_take_now_waits_and_one_it_did_not_file_is_said(server, monkeypatch):
    from couriers import box

    host = "smtp.home.lan"
    r = _confirmed_row(server)
    at = clock.now().replace(microsecond=0)

    def keep(when):
        with server.db.tx(unscoped="test") as s:
            manage.keep_box(s, "smtpPassword", host, host, box(), when, SYSTEM)

    def held():
        with server.db.read(unscoped="test") as s:
            c = manage.credential(s, "smtpPassword")
            return c.sealedBox is not None, c.problem, c.setAt

    answers: list = []

    def call(srv, where, name, body, code_key=None):
        out = answers[0](body)
        if isinstance(out, Exception):
            raise out
        return out, None

    monkeypatch.setattr(courier_client, "call", call)
    keep(at)
    # Locked, or out of reach: the box waits for the next check.
    answers[:] = [
        lambda body: courier_client.CourierError("locked", 423, said="Courier is locked.")
    ]
    assert manage.hand_credentials(server, r) == {"smtpPassword"}
    assert held() == (True, None, None)

    # Sealed again while the first was on its way: the new box waits for the next check.
    def resealed(body):
        keep(at + dt.timedelta(minutes=1))
        return {"setting": "smtpPassword", "host": host, "sealedAt": body["sealedAt"],
                "filed": True}  # fmt: skip

    answers[:] = [resealed]
    manage.hand_credentials(server, r)
    assert held() == (True, None, None)
    # Courier's answer names another box than the one sent, or says it did not file it.
    for out in (
        lambda body: {"setting": "smtpPassword", "filed": True, "sealedAt": "2000-01-01T00:00Z"},
        lambda body: {"setting": "smtpPassword", "filed": False, "sealedAt": body["sealedAt"]},
    ):
        keep(at + dt.timedelta(minutes=2))
        answers[:] = [out]
        manage.hand_credentials(server, r)
        assert held() == (False, "answer-invalid", None)
    # Filed, the answer naming no host: taken, set by the one who sealed it, the host it was
    # sealed for kept.
    keep(at + dt.timedelta(minutes=3))
    answers[:] = [
        lambda body: {"setting": "smtpPassword", "filed": True, "sealedAt": body["sealedAt"]}
    ]
    assert manage.hand_credentials(server, r) == {"smtpPassword"}
    with server.db.read(unscoped="test") as s:
        c = manage.credential(s, "smtpPassword")
        assert (c.sealedBox, c.problem, c.setById, c.host) == (None, None, SYSTEM, host)
        assert c.setAt is not None
