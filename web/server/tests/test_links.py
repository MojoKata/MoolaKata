"""Linked servers' calls (requirements S11.1.3): every call signed with the sender's link key
over its method, path, body, time and nonce, and the answer signed back."""

import json
import time

import kept_words as stored
import pytest
from copyview import copy_engine
from kept_words import told
from linkpair import Wire, make_server
from sqlalchemy import select

from moolakata import alerts, clock, ids
from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import client, copyapply, keys, signing
from moolakata.said import Said
from moolakata.store.entities.alerts import Alert
from moolakata.store.entities.links import Link


def reach(srv, *hosts):
    """Let a server call these hosts, as a link to them would."""
    srv.guard.allow(hosts, {"link": hosts})


@pytest.fixture
def pair(tmp_path, monkeypatch):
    a, b = make_server(tmp_path, "a"), make_server(tmp_path, "b")
    wire = Wire()
    urls = wire.add("a", a), wire.add("b", b)
    wire.install(monkeypatch)
    yield a, b, urls, wire
    wire.close()
    a.db.dispose()
    b.db.dispose()


def public(srv) -> bytes:
    with srv.db.tx(unscoped="test") as s:
        return keys.public_of(s, srv.keys.secrets)


def link(srv, peer_url, peer_key, state="active", role="inviter") -> str:
    with srv.db.tx(unscoped="test") as s:
        row = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state=state,
            role=role,
            address=peer_url,
            peerKey=keys.b64(peer_key),
        )
        s.add(row)
        return row.id


def peer_titled(alert: dict) -> tuple:
    """A linked server's alert title as an answer sends it: its code, the server it names
    (entries of the table, by code and values), and the refusal it names (S17.3.11)."""
    code, values = told(alert["title"])
    why = values["refusal"]  # a refusal here quoted by its code, the peer's in its words
    return (
        code,
        [told(e) for e in values["name"]],
        [told(e) for e in why] if isinstance(why, list) else why,
    )


def refusing_shown(srv, code: str, values: dict) -> bool:
    """Whether an open alert says a link with no name yet refused what it sent, quoting the
    refusal by its code and values, as the Alerts screen reads it (S12.11.1, S17.3.11)."""
    said = (
        "alert.link-refusing-title",
        {"name": [msg.entry("entry.linked-server")], "refusal": [msg.entry(code, **values)]},
    )
    with srv.db.read(unscoped="test") as s:
        rows = s.scalars(select(Alert).where(Alert.resolvedAt.is_(None)))
        return said in [told(alerts.title_of(a)) for a in rows]


def test_a_linked_server_answers_a_signed_call_and_signs_its_answer(pair):
    a, b, (url_a, url_b), _ = pair
    reach(a, "b.test")
    ka, kb = public(a), public(b)
    assert ka != kb and len(ka) == 32
    assert public(a) == ka, "made once, then kept"
    link(a, url_b, kb)
    link(b, url_a, ka, role="joiner")
    hi = client.hello(a, url_b)
    assert hi["fingerprint"] == keys.fingerprint(kb) and hi["protocol"] == 1
    # Unsigned, so it names no release (S13.6): the version rides on signed answers.
    assert set(hi) == {"protocol", "fingerprint", "key"}
    a.build, b.build = "a" * 64, "b" * 64
    try:
        out = client.call(a, url_b, kb, "/link/v1/ping")
    finally:
        a.build = b.build = None
    assert out["state"] == "active"
    assert out["build"] == "b" * 64, "its build beside its version (link-protocol.md §3.1)"
    with b.db.read(unscoped="test") as s:
        row = s.query(Link).one()
        assert row.lastOkAt is not None and row.peerVersion == a.version
        assert row.peerBuild == "a" * 64, "the caller's, from MK-Link-Build"
        assert row.peerProtocol == 1, "the protocol its call spoke (link-protocol.md §5.4)"


def test_a_call_from_an_unknown_key_or_the_wrong_link_state_is_refused(pair):
    a, b, (url_a, url_b), _ = pair
    reach(a, "b.test")
    kb = public(b)
    with pytest.raises(client.LinkError) as e:
        client.call(a, url_b, kb, "/link/v1/ping")
    assert e.value.code == "not-linked"
    link(b, url_a, public(a), state="ended")
    with pytest.raises(client.LinkError) as e:
        client.call(a, url_b, kb, "/link/v1/ping")
    assert e.value.code == "link-ended"


def test_an_answer_not_signed_by_the_peer_is_refused(pair):
    a, b, (url_a, url_b), _ = pair
    reach(a, "b.test")
    link(b, url_a, public(a))
    stranger = keys.raw_public(signing.Ed25519PrivateKey.generate().public_key())
    with pytest.raises(client.LinkError) as e:
        client.call(a, url_b, stranger, "/link/v1/ping")
    assert e.value.code in ("bad-signature", "not-linked")


def test_signatures_times_and_nonces_are_checked():
    k = signing.Ed25519PrivateKey.generate()
    fp = "f" * 64
    nonces = signing.Nonces()
    s = signing.sign_request(k, "POST", "/link/v1/ping", b"{}", fp)
    h = {key.lower(): v for key, v in s.headers.items()}
    caller = signing.verify_request(h, "POST", "/link/v1/ping", b"{}", fp, nonces)
    assert caller.public == keys.raw_public(k.public_key())
    with pytest.raises(signing.Refused, match="already"):
        signing.verify_request(h, "POST", "/link/v1/ping", b"{}", fp, nonces)
    for body, path, other_fp in (
        (b"{1}", "/link/v1/ping", fp),
        (b"{}", "/link/v1/x", fp),
        (b"{}", "/link/v1/ping", "0" * 64),
    ):
        s = signing.sign_request(k, "POST", "/link/v1/ping", b"{}", fp)
        h = {key.lower(): v for key, v in s.headers.items()}
        with pytest.raises(signing.Refused) as e:
            signing.verify_request(h, "POST", path, body, other_fp, nonces)
        assert e.value.code == "bad-signature"
    old = signing.sign_request(k, "POST", "/p", b"", fp, now=time.time() - 61)
    h = {key.lower(): v for key, v in old.headers.items()}
    with pytest.raises(signing.Refused) as e:
        signing.verify_request(h, "POST", "/p", b"", fp, nonces)
    assert e.value.code == "clock-skew"
    with pytest.raises(signing.Refused) as e:
        signing.verify_request({}, "POST", "/p", b"", fp, nonces)
    assert e.value.code == "unsigned"


def test_a_peer_speaking_another_protocol_is_told_which_this_one_speaks(pair, monkeypatch):
    a, b, (url_a, url_b), _ = pair
    reach(a, "b.test")
    link(b, url_a, public(a))
    monkeypatch.setattr(client, "PROTOCOL", 2)
    with pytest.raises(client.LinkError) as e:
        client.call(a, url_b, public(b), "/link/v1/ping")
    assert e.value.code == "protocol-unsupported" and "speaks link protocol 1" in e.value.message


def test_an_unreachable_peer_says_so(pair):
    a, b, (_, url_b), wire = pair
    reach(a, "b.test")
    wire.down.add("b.test")
    with pytest.raises(client.LinkError) as e:
        client.call(a, url_b, public(b), "/link/v1/ping")
    assert e.value.code == "unreachable"


def test_a_links_answer_is_read_through_the_clients_ceiling(pair, monkeypatch):
    """S13.5: the `Wire` stands where the sockets are, so a link's answer meets `net.Client`'s
    ceiling as on the network: one past it is refused, the peer taken as unreachable."""
    from moolakata import net

    a, b, (url_a, url_b), _ = pair
    reach(a, "b.test")
    link(b, url_a, public(a))
    assert client.call(a, url_b, public(b), "/link/v1/ping")["state"] == "active"
    monkeypatch.setattr(
        client,
        "_client",
        lambda srv, pins, max_bytes=0: net.Client(srv.guard, max_bytes=16, pins=pins, use="link"),
    )
    with pytest.raises(client.LinkError) as e:
        client.call(a, url_b, public(b), "/link/v1/ping")
    assert e.value.code == "unreachable" and "ResponseTooLarge" in e.value.message


# ---------- invitations, approval and the directory (S11.1, S11.3, S11.6)

from conftest import make_user  # noqa: E402
from edits import attach, create, make, saved, share  # noqa: E402
from linkpair import admin_of, linked  # noqa: E402


@pytest.fixture
def admins(pair):
    a, b, (url_a, url_b), wire = pair
    ca, cb = admin_of(a, url_a), admin_of(b, url_b)
    yield a, b, ca, cb, wire
    ca.close()
    cb.close()


@pytest.fixture
def one_day(monkeypatch):
    """The clock running from noon UTC today, so a test's exchanges all fall on one day: a
    copy's documents are worked out again when the day turns (S11.4), and one that reads the
    day is sent again, which a test that counts what is sent would read as a change. Asked
    for before the servers, so their sessions begin on this clock."""
    real = clock._read
    started = real()
    noon = started.replace(hour=12, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(clock, "_read", lambda: noon + (real() - started))


def links_of(c):
    return c.get("/ui/api/settings/links").json()


def test_an_invitation_is_joined_approved_and_each_side_sees_the_others_users(admins):
    from moolakata.store.entities.education import Person

    a, b, ca, cb, _ = admins
    make_user(a, "jane")
    make_user(b, "bart")
    inv = ca.post("/ui/api/settings/links/invitations")
    assert inv.status_code == 201, inv.text
    code = inv.json()["code"]
    assert code.startswith("mkl1.") and inv.json()["link"]["state"] == "invited"
    joined = cb.post("/ui/api/settings/links/join", json={"code": code})
    assert joined.status_code == 201, joined.text
    assert joined.json()["state"] == "pending"
    assert joined.json()["fingerprint"] == links_of(ca)["fingerprint"]
    with b.db.read(unscoped="test") as s:
        assert s.query(Link).one().peerVersion == a.version, "from the signed join answer"
    req = links_of(ca)["links"][0]
    assert req["state"] == "requested" and req["fingerprint"] == links_of(cb)["fingerprint"]
    # Each side keeps the protocol the other speaks: the hello's, the join's (§5.4).
    assert (req["peerProtocol"], links_of(cb)["links"][0]["peerProtocol"]) == (1, 1)
    # Nothing of either household crosses before the approval (S10.10.1).
    assert req["users"] == [] and links_of(cb)["links"][0]["users"] == []
    with a.db.read(unscoped="test") as s:
        assert s.query(Person).filter(Person.name == "Bart").count() == 0
    again = cb.post("/ui/api/settings/links/join", json={"code": code})
    assert again.status_code == 422 and again.json()["code"] in ("code-used", "already-linked")
    r = ca.post(f"/ui/api/settings/links/{req['id']}/approve")
    assert r.status_code == 200 and r.json()["state"] == "active"
    b_side = links_of(cb)["links"][0]
    assert b_side["state"] == "active", "told at once by the approval's exchange"
    assert {u["username"] for u in b_side["users"]} == {"admin", "jane"}
    assert {u["username"] for u in links_of(ca)["links"][0]["users"]} == {"admin", "bart"}
    assert b_side["householdName"]
    # Remote users never sign in, and stay out of Users and Groups.
    assert all(u["username"] != "bart" for u in ca.get("/ui/api/users").json()["items"])


def test_the_directory_follows_the_peers_users(admins):
    _a, b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    make_user(b, "dave")
    assert ca.post(f"/ui/api/settings/links/{a_id}/pull").status_code == 200
    names = {u["username"] for u in links_of(ca)["links"][0]["users"]}
    assert "dave" in names
    from moolakata.store.entities.users import User

    with b.db.tx(unscoped="test") as s:
        s.query(User).filter(User.username == "dave").one().active = False
    ca.post(f"/ui/api/settings/links/{a_id}/pull")
    assert "dave" not in {u["username"] for u in links_of(ca)["links"][0]["users"]}
    with b.db.tx(unscoped="test") as s:
        s.query(User).filter(User.username == "dave").one().active = True
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert "dave" in {u["username"] for u in links_of(ca)["links"][0]["users"]}, (
        "an exchange from either side updates both"
    )


def test_a_directory_that_doesnt_fit_is_refused_whole_and_said_on_the_link(admins):
    from moolakata import settings
    from moolakata.store.entities.core import Setting

    a, b, ca, cb, _ = admins
    a_id, _b_id = linked(ca, cb)
    before = links_of(ca)["links"][0]
    assert before["householdAvatar"]["kind"] == "initials"
    # A peer's avatar that isn't an object, written past b's own check.
    with b.db.tx(unscoped="test") as s:
        s.add(
            Setting(
                updatedById=SYSTEM, id=ids.new_id("Setng"), key="householdAvatar", value='["x"]'
            )
        )
        settings.put(s, "householdName", "Not kept", SYSTEM)
    make_user(b, "dave")
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    # Refusing, never unreachable: it answered (S11.7).
    why = "its household's avatar is refused: " + msg.text("setting-avatar-kind-invalid")
    assert stored.told(out["refusal"]) == ("link-directory-refused", {"why": why})
    assert out["failingSince"] is None and out["lastError"] is None, "it was reached"
    after = links_of(ca)["links"][0]  # answered, not a 500
    assert after["householdAvatar"] == before["householdAvatar"]
    assert after["householdName"] == before["householdName"], "none of it is kept"
    assert "dave" not in {u["username"] for u in after["users"]}
    assert after["state"] == "active"
    # Alerted at once, in its own words (S12.11.1.1).
    alerts.evaluate(a)
    (alert,) = [x for x in ca.get("/ui/api/alerts").json()["open"] if x["kind"] == "link-refusing"]
    assert peer_titled(alert) == (
        "alert.link-refusing-title",
        [("entry.name", {"name": after["peerName"]})],
        [("link-directory-refused", {"why": why})],
    )  # fmt: skip
    opened = ca.get("/ui/api/alerts").json()["open"]
    assert not [x for x in opened if x["title"]["code"] == "alert.link-unreached-title"]
    with b.db.tx(unscoped="test") as s:
        s.query(Setting).filter(Setting.key == "householdAvatar").delete()
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["refusal"] is None
    assert "dave" in {u["username"] for u in out["users"]}
    alerts.evaluate(a)
    assert not [x for x in ca.get("/ui/api/alerts").json()["open"] if x["kind"] == "link-refusing"]


def test_a_peers_avatar_on_a_key_past_this_palette_is_kept_on_the_one_it_folds_onto(admins):
    """S12.8.1.3, S16.1.1: a peer on a newer release, with a longer palette, sends its avatar's
    key; one past this server's is never refused, and is kept as ((k - 1) mod 12) + 1."""
    from moolakata.store.entities.core import Setting

    _a, b, ca, cb, _ = admins
    a_id, _b_id = linked(ca, cb)
    # The newer peer's own avatar, written past this release's check of its own.
    sent = {"kind": "initials", "initials": "JC", "color": "c17"}
    with b.db.tx(unscoped="test") as s:
        s.query(Setting).filter(Setting.key == "householdAvatar").delete()
        s.add(
            Setting(
                updatedById=SYSTEM,
                id=ids.new_id("Setng"),
                key="householdAvatar",
                value=json.dumps(sent),
            )
        )
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["refusal"] is None
    assert links_of(ca)["links"][0]["householdAvatar"] == {**sent, "color": "c5"}


@pytest.mark.parametrize("color", ["#a98bff", "#808080", "teal", "c0", None])
def test_a_peers_avatar_color_that_is_no_key_never_stops_the_link(admins, color):
    """S12.8.1.4: an avatar's color that isn't a key (a color's value, a name, malformed or
    none) is kept as green. The directory is never refused for it."""
    from moolakata.store.entities.core import Setting

    _a, b, ca, cb, _ = admins
    a_id, _b_id = linked(ca, cb)
    sent = {"kind": "initials", "initials": "JC", "color": color}
    with b.db.tx(unscoped="test") as s:
        s.query(Setting).filter(Setting.key == "householdAvatar").delete()
        s.add(
            Setting(
                updatedById=SYSTEM,
                id=ids.new_id("Setng"),
                key="householdAvatar",
                value=json.dumps(sent),
            )
        )
    make_user(b, "dave")
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["refusal"] is None
    assert "dave" in {u["username"] for u in out["users"]}, "the rest of it kept too"
    assert links_of(ca)["links"][0]["householdAvatar"] == {**sent, "color": "c5"}


@pytest.mark.parametrize(
    ("payload", "why"),
    [
        ({"household": ["x"]}, "its household is not an object"),
        (
            {"household": {"avatar": ["x"]}},
            "its household's avatar is refused: " + msg.text("setting-avatar-kind-invalid"),
        ),
        (
            {"household": {"avatar": {"kind": "image", "image": "data:image/gif;base64,R0"}}},
            "its household's avatar is refused: " + msg.text("setting-avatar-image-invalid"),
        ),
        ({"household": {"serverName": 7}}, "its server name is not text"),
        ({"household": {"name": "x" * 61}}, "its household's name is longer than 60 characters"),
        ({"users": {"id": "u"}}, "its users are not a list of objects"),
        ({"users": ["u"]}, "its users are not a list of objects"),
        ({"users": [{"username": "jo"}]}, "a user has no id"),
        ({"users": [{"id": 5}]}, "a user's id is not text"),
        ({"users": [{"id": "u" * 65}]}, "a user's id is longer than 64 characters"),
        ({"users": [{"id": "u", "email": ["a@b.c"]}]}, "an email is not text"),
        ({"users": [{"id": "u", "email": "a" * 255}]}, "an email is longer than 254 characters"),
        ({"users": [{"id": "u", "displayName": {"x": 1}}]}, "a display name is not text"),
        ({"users": [{"id": "u", "username": 1}]}, "a username is not text"),
        (
            {"users": [{"id": f"u{n}"} for n in range(201)]},
            "its directory lists 201 users, more than 200",
        ),
    ],
)
def test_each_field_of_a_peers_directory_is_checked_before_any_is_kept(payload, why):
    from moolakata.links import manage

    with pytest.raises(manage.BadDirectory) as e:
        manage._checked(payload)
    assert str(e.value) == why


def test_a_peers_directory_is_kept_within_its_bounds():
    from moolakata.links import manage

    h, users = manage._checked(
        {
            "household": {"serverName": "doe-parents", "name": "x" * 60},
            "users": [
                {"id": "u" * 64, "username": "n" * 70, "displayName": "d" * 130, "sex": "other"},
                {
                    "id": "v",
                    "username": "v",
                    "displayName": "V",
                    "email": "e" * 254,
                    "sex": "female",
                },
            ],
        }
    )
    assert h == {"serverName": "doe-parents", "name": "x" * 60, "avatar": None}
    assert users == [
        {
            "id": "u" * 64,
            "username": "n" * 64,
            "displayName": "d" * 120,
            "email": None,
            "sex": "male",
        },
        {"id": "v", "username": "v", "displayName": "V", "email": "e" * 254, "sex": "female"},
    ]
    assert manage._checked({}) == (None, None), "no directory: nothing to keep"
    named = [{"id": f"u{n}", "username": f"u{n}", "displayName": f"U{n}"} for n in range(200)]
    _, users = manage._checked({"users": named})
    assert len(users) == 200, "200 users are kept"


def test_a_code_for_another_key_or_a_damaged_code_is_refused(admins):
    _a, _b, ca, cb, _ = admins
    code = ca.post("/ui/api/settings/links/invitations").json()["code"]
    from moolakata.links import manage

    c = manage.decode_code(code)
    forged = manage.encode_code(c["a"], "0" * 64, c["c"])
    r = cb.post("/ui/api/settings/links/join", json={"code": forged})
    assert r.status_code == 422 and r.json()["code"] == "fingerprint-mismatch"
    r = cb.post("/ui/api/settings/links/join", json={"code": "hello"})
    assert r.json()["code"] == "code-invalid"


def test_any_failure_of_one_links_exchange_is_recorded_on_it_and_the_next_goes_on(
    server, monkeypatch
):
    """link-protocol.md §4.3, S11.9.5.3: a peer's answer the exchange can't read (a `more`
    that isn't a number, an item without an id) fails that link alone, recorded on it as
    refused, since the peer answered (S11.7), and alerted; the hourly run goes on to every link
    after it, and Pull now says the same."""
    from moolakata.links import client, manage

    ids_ = [link(server, f"https://{n}.test", bytes([n]) * 32) for n in (1, 2)]
    called = []

    def broken(srv, link_id):
        called.append(link_id)
        raise ValueError("invalid literal for int() with base 10: 'x'")

    monkeypatch.setattr(manage, "_exchange", broken)
    manage.exchange_all(server)
    assert sorted(called) == sorted(ids_), "each link's exchange is made"
    failed = {"kind": "ValueError", "detail": "invalid literal for int() with base 10: 'x'"}
    why = msg.text("link-exchange-failed", failed)
    with server.db.read(unscoped="test") as s:
        for link_id in ids_:
            row = s.get(Link, link_id)
            assert stored.text_of(row, "refusal") == why
            assert row.failingSince is None and row.lastErrorCode is None, "it answered"
    with pytest.raises(client.LinkError) as e:
        manage.exchange(server, ids_[0])  # Pull now's
    assert (e.value.code, e.value.message) == ("refused", why)
    alerts.evaluate(server)
    assert refusing_shown(server, "link-exchange-failed", failed)


def test_a_refusing_link_is_alerted_even_while_paused_and_never_as_unreachable(server):
    # S11.7.2, S12.11.1.1: a paused link isn't alerted as unreachable; refused data still is.
    from moolakata import clock

    paused, failing = (link(server, f"https://{n}.test", bytes([n]) * 32) for n in (1, 2))
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, paused)
        row.state, row.peerName = "paused", "doe-parents"
        stored.put(row, "refusal", "change 3 is not in the shape of a change")
        row.failingSince = clock.now()
        stored.put(row, "lastError", "doe-parents did not answer")
        row = s.get(Link, failing)
        row.peerName = "ortiz-cpa"
        row.failingSince = clock.now()
        stored.put(row, "lastError", "ortiz-cpa did not answer")
    with server.db.read(unscoped="test") as s:
        causes = {c.kind: c for c in alerts.linked_servers(s, server)}
    assert set(causes) == {"link-refusing", "source-failing"}
    assert causes["link-refusing"].title == Said(
        "alert.link-refusing-title",
        {
            "name": [msg.entry("entry.name", name="doe-parents")],
            # Words kept with no code are quoted as they were kept (S17.3.11).
            "refusal": [msg.entry("entry.words", words="change 3 is not in the shape of a change")],
        },
    )
    assert causes["link-refusing"].key == f"link-refused:{paused}"
    unreached = causes["source-failing"].title
    assert (unreached.code, unreached.values["name"]) == (
        "alert.link-unreached-title",
        [msg.entry("entry.name", name="ortiz-cpa")],
    )


def test_a_pause_is_told_to_the_peer_and_ending_reaches_the_other_side(admins):
    _a, _b, ca, cb, wire = admins
    a_id, b_id = linked(ca, cb)
    # The duration is asked for: missing, blank or empty is refused, never read as 1d (R3.11).
    for body in (None, {}, {"for": None}, {"for": ""}, {"for": "  "}):
        r = ca.post(f"/ui/api/settings/links/{a_id}/pause", json=body)
        assert (r.status_code, r.json()["code"]) == (422, "duration-missing"), body
        assert r.json()["errors"][0]["field"] == "for"
    paused = ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"})
    assert paused.json()["state"] == "paused"
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    assert stored.shown(out["lastError"]) and "paused" in stored.shown(out["lastError"])
    assert ca.post(f"/ui/api/settings/links/{a_id}/resume").json()["state"] == "active"
    assert cb.post(f"/ui/api/settings/links/{b_id}/pull").json()["lastError"] is None
    wire.down.add("b.test")
    ended = ca.post(f"/ui/api/settings/links/{a_id}/end").json()
    assert ended["state"] == "ended" and ended["users"] == []
    wire.down.clear()
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    b_side = links_of(cb)["links"][0]
    assert b_side["state"] == "ended" and b_side["users"] == [], "learned at its next call"


def test_an_unreachable_peer_is_recorded_on_the_link(admins):
    _a, _b, ca, cb, wire = admins
    a_id, _ = linked(ca, cb)
    wire.down.add("b.test")
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["state"] == "active" and "did not answer" in stored.shown(out["lastError"])
    assert out["failingSince"]


# ---------- sharing with linked people (S10.3.3, S10.4)

from conftest import sign_in  # noqa: E402


def test_an_item_is_shared_read_only_with_a_linked_servers_people(admins):
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    a_id, _ = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Brokerage", type="brokerage").json()
    v = jane.get(f"/ui/api/shares/account/{acct['id']}").json()
    peers = v["links"]
    assert len(peers) == 1 and peers[0]["linkId"] == a_id
    bart = next(u for u in peers[0]["users"] if u["displayName"] != "Admin B")
    assert all(u["id"] != bart["id"] for u in v["users"]), "remote people only under their server"
    r = share(jane, "account", acct["id"], users={bart["id"]: "write"})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "linked-user-read-only"
    r = share(jane, "account", acct["id"], users={bart["id"]: "read"}, receipts={a_id: True})
    assert r.status_code == 200, r.text
    after = jane.get(f"/ui/api/shares/account/{acct['id']}").json()["links"][0]
    assert after["includeReceipts"] is True
    assert next(u for u in after["users"] if u["id"] == bart["id"])["allow"] == "read"
    # Ending the link removes the share.
    ca.post(f"/ui/api/settings/links/{a_id}/end")
    v = jane.get(f"/ui/api/shares/account/{acct['id']}").json()
    assert v["links"] == []
    from moolakata import sharing

    with a.db.read(unscoped="test") as s:
        assert list(sharing.every_share(s)) == []


# ---------- pulls (S11.3.1, S11.4, S11.9.5)

from test_accounts import add, wait_job  # noqa: E402

from moolakata.links import copy as lcopy  # noqa: E402
from moolakata.links import copydb  # noqa: E402


def docs_in(srv, link_id):
    with copy_engine(srv, link_id).connect() as conn:
        items = {r.id: r for r in conn.execute(copydb.Item.select())}
        docs = {
            (r.itemId, r.path, r.viewer): json.loads(r.body, parse_float=str)
            for r in conn.execute(copydb.Doc.select())
        }
    return items, docs


def test_a_shared_account_reaches_the_people_it_names_as_its_screens_show_it(one_day, admins):
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    make_user(b, "dave")
    a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Mom's checking", type="checking").json()
    add(jane, acct["id"], amount="1200.00", payee="Pension")
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    # Before B has an access key, it learns only who the item names, not what it is.
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    dave = sign_in(b, "dave")
    homes = bart.get("/ui/api/linked").json()["items"]
    assert len(homes) == 1 and homes[0]["items"] == 1 and homes[0]["name"]
    assert dave.get("/ui/api/linked").json()["items"] == [], "dave is named by nothing"
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    cb.post(f"/ui/api/settings/links/{b_id}/pull")  # the new copy asks for everything
    st = bart.get(f"/ui/api/linked/{b_id}").json()
    assert st["waiting"] == 1 and st["household"]["locked"]
    r = bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200, r.text
    items, docs = docs_in(b, b_id)
    bart_id = bart.get("/ui/api/session").json()["user"]["id"]
    assert items[acct["id"]].name == "Mom's checking"
    assert json.loads(items[acct["id"]].viewers) == [bart_id]
    detail = docs[(acct["id"], f"/accounts/{acct['id']}", bart_id)]
    assert detail["balance"] == "1200.00"
    txns = docs[(acct["id"], f"/transactions?account={acct['id']}", bart_id)]
    assert [t["payee"] for t in txns["items"]] == ["Pension"]
    assert (acct["id"], "", bart_id) in docs, "its row in the accounts list"
    # The window reads them through the API, only for the people they name.
    rows = bart.get(f"/ui/api/linked/{b_id}/items").json()["items"]
    assert [(r["kind"], r["name"]) for r in rows] == [("account", "Mom's checking")]
    assert rows[0]["row"]["balance"] == "1200.00"
    got = bart.get(f"/ui/api/linked/{b_id}/doc", params={"path": f"/accounts/{acct['id']}"})
    assert got.status_code == 200 and got.json()["balance"] == "1200.00"
    assert bart.get(f"/ui/api/linked/{b_id}/doc", params={"path": "/accounts"}).status_code == 404
    assert dave.get(f"/ui/api/linked/{b_id}/items").status_code == 404
    homes = bart.get("/ui/api/linked").json()["items"]
    assert homes[0]["color"] == "c6" and not homes[0]["locked"]
    r = create(bart, "LkCol", linkId=b_id, color="c3")
    assert saved(r)["household"]["color"] == "c3"
    bart.post(f"/ui/api/linked/{b_id}/lock")
    assert bart.get(f"/ui/api/linked/{b_id}/items").status_code == 423
    bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    # Only what changed travels.
    add(jane, acct["id"], amount="-40.00", payee="Pharmacy")
    ca.post(f"/ui/api/settings/links/{a_id}/pull")  # either side can make the exchange
    items, docs = docs_in(b, b_id)
    assert docs[(acct["id"], f"/accounts/{acct['id']}", bart_id)]["balance"] == "1160.00"
    # The next exchange says it has that change, which then counts as sent, and with nothing
    # new no change goes.
    from moolakata.store.entities.links import Link

    with a.db.read(unscoped="test") as s:
        sent = s.get(Link, a_id).pendingUpTo
    assert sent
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    with a.db.read(unscoped="test") as s:
        assert (s.get(Link, a_id).sentUpTo, s.get(Link, a_id).pendingUpTo) == (sent, None)
    # A share removed: the item goes.
    share(jane, "account", acct["id"], users={bart_here["id"]: "none"})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    items, docs = docs_in(b, b_id)
    assert items == {} and docs == {}
    assert bart.get("/ui/api/linked").json()["items"] == []
    # The link ended: the copy goes.
    ca.post(f"/ui/api/settings/links/{a_id}/end")
    assert not lcopy.folder(b.config.data_dir, b_id).exists()


def test_a_reset_copy_is_pulled_again_in_full(admins):
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="IRA", type="ira").json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    cb.post(f"/ui/api/settings/links/{b_id}/copy-key")
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    wait_job(cb, cb.post(f"/ui/api/settings/links/{b_id}/reset-copy").json())
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    assert (
        bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).status_code
        == 200
    )
    items, _ = docs_in(b, b_id)
    assert set(items) == {acct["id"]}


def test_documents_cross_only_when_included_and_open_through_decryption(admins):
    from test_documents import png

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Checking", type="checking").json()
    t = add(jane, acct["id"], amount="-12.50", payee="Blue Bottle")
    image = png()
    rid = jane.post(
        "/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")}
    ).json()["id"]
    saved(attach(jane, rid, t["id"]))
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    assert bart.get(f"/ui/api/linked/{b_id}/files").json()["items"] == [], "not included: not sent"
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"}, receipts={a_id: True})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    files = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert len(files) == 1 and files[0]["meta"]["transactionId"] == t["id"]
    # Staged sealed, as it came, in the hand-off the copy's worker reads (S11.9.1).
    sealed_dir = lcopy.handoff(b.config.data_dir, b_id, "files")
    on_disk = list(sealed_dir.glob("*.mkr"))
    assert len(on_disk) == 1 and image[:64] not in on_disk[0].read_bytes()
    got = bart.get(f"/ui/api/linked/{b_id}/files/{files[0]['id']}")
    assert got.status_code == 200 and got.content == image
    # Served by the copy's worker through this server's guard (S11.10.1, S12.10.3): its type
    # from its bytes, in a sandbox, shown in the page as an image is, never sniffed.
    assert got.headers["content-type"] == "image/png"
    assert got.headers["content-security-policy"] == "sandbox"
    assert got.headers["content-disposition"] == "inline; filename*=UTF-8''r.png"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in got.headers["cache-control"]
    # One the bytes don't bear out is never served (S11.9.6.5).
    with copy_engine(b, b_id).begin() as conn:
        conn.execute(copydb.File.update().values(contentType="text/html"))
    got = bart.get(f"/ui/api/linked/{b_id}/files/{files[0]['id']}")
    assert got.status_code == 415 and got.json()["code"] == "file-type"
    # Not included any more: the file's record and its blob go.
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"}, receipts={a_id: False})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert bart.get(f"/ui/api/linked/{b_id}/files").json()["items"] == []
    assert list(sealed_dir.glob("*.mkr")) == []


def test_sharing_with_a_linked_server_needs_the_password_again(admins):
    """S13.7.2: a share that sends more across a link, and Include receipts turned on."""
    from conftest import stale

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    a_id, _b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="IRA", type="ira").json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    stale(a)
    to_bart = {bart_here["id"]: "read"}
    r = share(jane, "account", acct["id"], users=to_bart)
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required"
    pw = "a long user passphrase"
    assert jane.post("/ui/api/session/reauth", json={"password": pw}).status_code == 204
    assert share(jane, "account", acct["id"], users=to_bart).status_code == 200
    stale(a)
    # The same share saved again asks nothing; its documents turned on do.
    assert share(jane, "account", acct["id"], users=to_bart).status_code == 200
    r = share(jane, "account", acct["id"], users=to_bart, receipts={a_id: True})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required"


def test_a_linked_documents_type_comes_from_its_bytes(tmp_path):
    """What a source calls a file never decides how it is shown (S11.9.6.5): a page with a
    script is unknown, a PNG a PNG, once the copy opens what its source sealed; and a thumbnail
    is kept only as an image."""
    import hashlib

    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from test_documents import png

    from moolakata.links import sealed

    copy = X25519PrivateKey.generate()
    public = copy.public_key().public_bytes_raw()
    for fid, data, kind in (
        ("Docmt_a", b"<html><script src=/ui/api/linked/x/files/y></script></html>", None),
        ("Docmt_b", png(), "image/png"),
    ):
        path = tmp_path / f"{fid}.mkr"
        sha = hashlib.sha256(data).hexdigest()
        sealed.write(path, sealed.seal_file(public, "s>r", fid, sha, b"s" * 32, [data]))
        got = copyapply.opened_type(copy, "s>r", fid, path, sha)
        assert got == (kind or "application/octet-stream")
        assert copyapply.opened_type(copy, "r>s", fid, path, sha) is None, (
            "sealed for one direction, it opens for no other"
        )
        assert copyapply.opened_type(copy, "s>r", fid, path, "0" * 64) is None, "not as signed"
    assert copyapply._thumbnail("data:image/webp;base64,AAAA") == "data:image/webp;base64,AAAA"
    for bad in ("javascript:alert(1)", "data:text/html;base64,AAAA", None, 7):
        assert copyapply._thumbnail(bad) is None


def test_a_share_waiting_for_its_access_key_alerts_the_admins(admins):
    from moolakata import alerts

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Checking", type="checking").json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    kinds = {x.kind for x in alerts.evaluate(b)}
    assert "link-key-waiting" in kinds
    cb.post(f"/ui/api/settings/links/{b_id}/copy-key")
    assert "link-key-waiting" not in {x.kind for x in alerts.evaluate(b) if not x.resolvedAt}


# ---------- links, the rest (S11.4, S11.7, S12.13)


def test_a_pause_lasts_its_duration_and_the_peer_isnt_alerted(admins):
    import datetime as dt

    from moolakata import clock
    from moolakata.links import manage

    a, _b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    # A pause is at most 52 weeks (S11.7.2); each refusal by the browser's own code for it.
    for text, want in (("a week", "duration-unread"), ("52w 1m", "duration-too-long"),
                       ("1000000w", "duration-too-long")):  # fmt: skip
        r = ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": text})
        assert (r.status_code, r.json()["code"]) == (422, want), text
    out = ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "2d"}).json()
    assert out["state"] == "paused" and out["pausedUntil"]
    pulled = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    assert "paused" in stored.shown(pulled["lastError"]) and pulled["failingSince"] is None, (
        "not alerted"
    )
    assert manage.resume_due(a) == 0
    clock.fix(clock.now() + dt.timedelta(days=2, minutes=1))
    try:
        assert manage.resume_due(a) == 1, "it resumes on its own"
    finally:
        clock.fix(None)
    assert links_of(ca)["links"][0]["state"] == "active"
    # Resume now ends a pause early.
    ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"})
    assert ca.post(f"/ui/api/settings/links/{a_id}/resume").json()["pausedUntil"] is None


def test_a_large_change_arrives_in_parts_oldest_first(admins, monkeypatch):
    from moolakata.links import serve

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    ids_ = []
    for year in (2020, 2023, 2026):
        acct = make(jane, "Acct", name=f"Account {year}", type="checking").json()
        add(jane, acct["id"], amount="10.00", day=f"{year}-03-02", payee="Opening")
        if year == 2026:  # a long history: its transactions travel in pieces by date
            for month in range(4, 10):
                add(jane, acct["id"], amount="-1.00", day=f"2026-{month:02}-01", payee="Shop")
        share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
        ids_.append(acct["id"])
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    from moolakata.links import changes

    seen: list[dict] = []
    real = changes.seal_part

    def watched(part, copy_key, way):
        seen.append(part)  # each part as it is sealed, A's alone holding records
        return real(part, copy_key, way)

    monkeypatch.setattr(serve, "PART_BYTES", 2000)
    monkeypatch.setattr(changes, "seal_part", watched)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    seen = [p for p in seen if p.get("progress")]
    assert len(seen) > 2, "a large change travels in parts"
    throughs = [p["progress"]["through"] for p in seen if p["progress"]["through"]]
    assert throughs == sorted(throughs), "oldest to newest"
    assert seen[-1]["progress"]["records"] == seen[-1]["progress"]["recordsTotal"]
    dates = [r["row"].get("date") or "" for p in seen for r in p["rows"]]
    assert dates == sorted(dates), "each record oldest to newest across the accounts"
    side = links_of(cb)["links"][0]
    assert side["syncRecordsTotal"] is None, "all of it arrived"
    bart = sign_in(b, "bart")
    bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    items, docs = docs_in(b, b_id)
    assert set(ids_) <= set(items), "every part applied, in order"
    pieces = [
        d
        for p in seen
        for d in p.get("docs") or []
        if d["path"] == f"/transactions?account={ids_[2]}"
    ]
    assert len(pieces) > 1 and pieces[0].get("append") is None and pieces[-1]["append"]
    long = next(v for k, v in docs.items() if k[1] == f"/transactions?account={ids_[2]}")
    days = [t["date"] for t in long["items"]]
    assert days == sorted(days, reverse=True) and len(days) == 7, "whole, newest first"


def test_a_remote_user_is_a_person_of_their_own_until_someone_joins_them(admins):
    """S10.10.1: a linked server's user never takes over a person here by its name; one
    who may change that person joins them, and its privacy stays as it was."""
    from moolakata.store.entities.education import Person
    from moolakata.store.entities.users import User

    a, b, ca, cb, _ = admins
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    plan = {"id": make(jane, "Persn", name="Bart", sex="male", private=True).json()["id"]}
    make_user(b, "bart")
    linked(ca, cb)
    with a.db.read(unscoped="test") as s:
        bart = s.query(User).filter(User.username == "bart", User.linkId.is_not(None)).one()
        assert bart.personId != plan["id"], "not joined by name"
        assert s.get(Person, plan["id"]).private
    row = jane.get(f"/ui/api/persons/{plan['id']}").json()
    assert [r["id"] for r in row["sameAs"]] == [bart.id]
    r = jane.post(f"/ui/api/persons/{plan['id']}/join", json={"userId": bart.id})
    assert r.status_code == 200, r.text
    with a.db.read(unscoped="test") as s:
        assert s.get(User, bart.id).personId == plan["id"]
        assert s.get(Person, plan["id"]).private, "joining never changes whether it is private"
    # Exchanges keep the joined person's name as it is here.
    ca.post(f"/ui/api/settings/links/{links_of(ca)['links'][0]['id']}/pull")
    with a.db.read(unscoped="test") as s:
        assert s.get(Person, plan["id"]).name == "Bart"


def test_an_answer_names_its_caller_and_its_call():
    """link-protocol.md §3.3: a signed answer handed on to another caller, or to another
    request, is refused."""
    k = signing.Ed25519PrivateKey.generate()
    pub = keys.raw_public(k.public_key())
    asked = signing.Asked("n0nce-n0nce", "a" * 64, signing.body_hash(b"{}"))
    headers = signing.sign_answer(k, 200, b'{"ok":true}', asked)
    signing.verify_answer(pub, 200, b'{"ok":true}', asked, headers)
    for other in (
        signing.Asked("n0nce-n0nce", "b" * 64, asked.body_hash),
        signing.Asked("n0nce-n0nce", asked.caller_fp, signing.body_hash(b'{"x":1}')),
        signing.Asked("another-nonce", asked.caller_fp, asked.body_hash),
    ):
        with pytest.raises(signing.Refused) as e:
            signing.verify_answer(pub, 200, b'{"ok":true}', other, headers)
        assert e.value.code == "bad-signature"


def test_only_link_ended_ends_a_link_and_not_linked_marks_it_broken(admins):
    """S11.6: a peer restored from an older backup answers `not-linked`; the link is marked
    broken and alerts admins, and nothing is deleted."""
    from moolakata import alerts
    from moolakata.links import manage

    a, b, ca, cb, _ = admins
    a_id, _b_id = linked(ca, cb)
    other = keys.b64(keys.raw_public(signing.Ed25519PrivateKey.generate().public_key()))
    with b.db.tx(unscoped="test") as s:  # b has no link with a's key, as an older backup wouldn't
        s.query(Link).update({Link.peerKey: other})
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["state"] == "active" and "no link with this one" in stored.shown(out["lastError"])
    with a.db.read(unscoped="test") as s:
        assert s.get(Link, a_id).brokenAt is not None
    alerts.evaluate(a)
    assert any(x["kind"] == "link-broken" for x in ca.get("/ui/api/alerts").json()["open"])
    assert manage.pins  # the module is there for what follows


def test_what_crosses_a_link_is_sealed_to_the_receiving_copy(admins):
    """S11.9.6, link-protocol.md §4.4: in transit, a change shows its registry only; its items'
    names and figures, and its documents, open only with the receiving copy's key."""
    from test_accounts import add

    a, b, ca, cb, wire = admins
    make_user(b, "bart")
    _a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Secret Brokerage", type="brokerage")
    acct = acct.json()
    add(jane, acct["id"], amount="-1234.56", payee="A very private payee")
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    seen: list[bytes] = []
    wire.watch = lambda request, body: seen.extend([request.content, body])
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    wire.watch = None
    wire_bytes = b"".join(seen)
    assert b"Secret Brokerage" not in wire_bytes and b"A very private payee" not in wire_bytes
    assert b'"sealed"' in wire_bytes, "the change crossed, sealed"
    bart = sign_in(b, "bart")
    bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    items, _ = docs_in(b, b_id)
    assert [i.name for i in items.values()] == ["Secret Brokerage"], "the copy opens it"


def test_a_malformed_change_is_set_aside_and_everything_asked_for(admins, monkeypatch):
    """S11.9.5.3: a signed change that isn't in a change's shape stops nothing: it is set
    aside, recorded on the link, and the next pull asks for everything."""
    from moolakata.links import changes
    from moolakata.store.entities.links import Link

    a, b, ca, cb, _wire = admins
    make_user(b, "bart")
    _a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Brokerage", type="brokerage").json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert changes.waiting(b.config.data_dir, b_id)
    texts = [e["text"] for e in cb.get("/ui/api/activity").json()["items"]]
    assert "Admin B asked moolakata for its changes now" in texts, texts[:4]
    assert any("changed items: Jane" in t and "account for Bart" in t for t in texts), texts[:4]
    # The next change the source seals holds a document with no path: signed as it is, and
    # refused by the copy's worker once opened.
    real = changes.seal_part
    monkeypatch.setattr(
        changes,
        "seal_part",
        lambda part, *x: real({**part, "docs": [{"itemId": acct["id"], "viewer": ""}]}, *x),
    )
    add(jane, acct["id"], amount="-2.00", payee="Shop")
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    monkeypatch.setattr(changes, "seal_part", real)
    bart = sign_in(b, "bart")
    r = bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200, r.text
    assert changes.waiting(b.config.data_dir, b_id) == []
    with b.db.read(unscoped="test") as s:
        link = s.get(Link, b_id)
        assert link.needsFull and stored.text_of(link, "refusal").endswith(
            "is not in the shape of a change"
        )
    # Told at the next exchange: the source shows refused by, with the copy's reason; the
    # copy, asking for everything once, takes the next change whole.
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert links_of(ca)["links"][0]["peerRefusal"] == stored.text_of(link, "refusal")
    with b.db.read(unscoped="test") as s:
        link = s.get(Link, b_id)
        assert link.refusalCode is None and link.refusedRelease is None, "everything applied"


def test_a_peers_own_certificate_is_pinned_announced_and_accepted(admins):
    """link-protocol.md §4.5: an announced key is accepted beside the pinned one and becomes
    the pinned one once in use; one presented unannounced waits for an admin to accept it,
    after the password again."""
    from moolakata.links import client as link_client
    from moolakata.links import manage

    a, _b, ca, cb, wire = admins
    a_id, _ = linked(ca, cb)
    old, new, rogue = "aa" * 32, "bb" * 32, "cc" * 32
    wire.certs["b.test"] = old
    with a.db.tx(unscoped="test") as s:
        s.get(Link, a_id).peerCert = old
    with a.db.read(unscoped="test") as s:
        assert manage.pins(s.get(Link, a_id)) == {old}
    with a.db.read(unscoped="test") as s:
        manage.answer_certificate(a, s.get(Link, a_id), {"fingerprint": new})
    with a.db.read(unscoped="test") as s:
        assert manage.pins(s.get(Link, a_id)) == {old, new}
    wire.certs["b.test"] = new  # B moves to the key it announced
    manage.call(a, a_id, "/link/v1/ping")
    with a.db.read(unscoped="test") as s:
        row = s.get(Link, a_id)
        assert (row.peerCert, row.peerCertNext) == (new, None), "in use: now the pinned one"
    wire.certs["b.test"] = rogue  # one it never announced
    with pytest.raises(link_client.LinkError):
        manage.call(a, a_id, "/link/v1/ping")
    shown = next(x for x in links_of(ca)["links"] if x["id"] == a_id)
    assert shown["certificateOffered"] == rogue and shown["certificate"] == keys.short(new)
    r = ca.post(f"/ui/api/settings/links/{a_id}/accept-certificate")
    assert r.status_code == 200 and r.json()["certificate"] == keys.short(rogue)
    assert r.json()["certificateOffered"] is None


def test_calls_no_known_key_signs_are_limited_by_address(server):
    # 60 a minute, counted before a body is read (S13.7.5.4).
    from conftest import new_client

    with new_client(server) as c:
        answers = [c.get("/link/v1/hello") for _ in range(61)]
    assert [r.status_code for r in answers[:60]] == [200] * 60
    # link-protocol.md §7: `limit`, unsigned for an address.
    assert answers[60].status_code == 429 and answers[60].json()["code"] == "limit"


def test_a_peers_refusal_is_told_in_this_servers_own_words():
    # S13.7.9: a linked server's message stays in the log; alerts and emails say it this
    # server's way, by its code.
    assert client.refusal("clock-skew", 403) == (
        "peer-refused",
        {"peer": "clock-skew", "sent": "clock-skew", "status": 403},
    )
    assert client.refusal("link-paused", 403) == ("link-peer-state-refused", {"state": "paused"})
    assert client.refusal("whatever", 403) == (
        "peer-refused",
        {"peer": "other", "sent": "whatever", "status": 403},
    )


def test_a_peers_code_outside_the_protocols_table_is_refused_here(pair, monkeypatch):
    # S13.8.3: a peer never decides this server's codes. One in link-protocol.md §7's table is
    # kept (told in this server's words); any other is `refused`, the peer's code in the log.
    from moolakata.links import manage

    a, b, (_, url_b), _ = pair
    reach(a, "b.test")
    for sent, kept in (
        ("made-up", "refused"),
        ("link-bogus", "refused"),
        ("code-used", "code-used"),
    ):
        monkeypatch.setattr(
            manage, "answer_join", lambda *_, sent=sent: {"error": signing.Refused(sent)}
        )
        with pytest.raises(client.LinkError) as e:
            client.call(a, url_b, public(b), "/link/v1/join", {})
        assert e.value.code == kept
        assert e.value.code in client.LinkError.CODES
    assert client.peer_code("link-paused") == "link-paused"
    assert client.peer_code(["code-used"]) == "refused"


def test_a_person_crosses_a_link_with_their_relationships_and_a_pull_names_its_link(admins):
    # S10.3: a person is one of the eight shareable kinds, and goes, read only, to named
    # people on a linked server; S11.8: a pull's Activity names the household it came from.
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    rose = make(
        jane, "Persn", name="Grandma Rose", sex="female", birthDate="2000-05-03", private=True
    ).json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    r = share(jane, "person", rose["id"], users={bart_here["id"]: "read"})
    assert r.status_code == 200, r.text
    # S11.7: what flows each way, this side's by kind, owner and the people there it names.
    (out,) = links_of(ca)["links"][0]["outgoing"]
    assert (out["kind"], out["names"]) == ("person", [bart_here["displayName"]])
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert [x["kind"] for x in links_of(cb)["links"][0]["incoming"]] == ["person"]
    bart = sign_in(b, "bart")
    r = bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    assert r.status_code == 200, r.text
    rows = bart.get(f"/ui/api/linked/{b_id}/items").json()["items"]
    assert [(r["kind"], r["name"]) for r in rows] == [("person", "Grandma Rose")]
    assert rows[0]["row"]["birthDate"] == "2000-05-03"
    got = bart.get(
        f"/ui/api/linked/{b_id}/doc", params={"path": f"/persons/{rose['id']}/relations"}
    )
    assert got.status_code == 200 and got.json()["items"] == []
    from moolakata.store.entities.core import Activity

    with b.db.read(unscoped="test") as s:
        pulled = [x for x in s.query(Activity) if x.kind == "link.pulled"]
    assert pulled and all((x.subjectKind, x.subjectId) == ("link", b_id) for x in pulled)


def test_a_change_put_back_in_the_inbox_is_taken_as_applied_and_brings_nothing_back(admins):
    # S11.9.5.3: the copy records each change applied by its signature, so an older one put
    # back while the copy is locked is taken as applied, and can't bring back what was since
    # removed.
    import shutil as sh

    from moolakata.links import changes

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    _, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Old", type="checking").json()
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"})
    stays = make(jane, "Acct", name="Stays", type="checking").json()
    share(jane, "account", stays["id"], users={bart_here["id"]: "read"})
    words = " ".join(cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"])
    cb.post(f"/ui/api/settings/links/{b_id}/pull")  # waits in the inbox: the copy is locked
    inbox = lcopy.handoff(b.config.data_dir, b_id, "inbox")
    kept = b.config.data_dir / "kept"
    sh.copytree(inbox, kept)
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": words}).status_code == 200
    assert [r["name"] for r in bart.get(f"/ui/api/linked/{b_id}/items").json()["items"]]
    share(jane, "account", acct["id"], users={bart_here["id"]: "none"})  # removed, applied
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart.post(f"/ui/api/linked/{b_id}/lock")
    for f in kept.iterdir():
        sh.copy(f, inbox / f.name)
    bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": words})
    assert changes.waiting(b.config.data_dir, b_id) == []
    with b.db.read(unscoped="test") as s:
        link = s.get(Link, b_id)
        assert link.refusalCode is None and not link.needsFull
    with copy_engine(b, b_id).connect() as conn:
        held = conn.execute(select(copydb.Item.c.id)).scalars().all()
    assert held == [stays["id"]], "nothing brought back"


def test_a_released_copys_key_opens_nothing_more():
    # The copy's database key is overwritten at the release, and no new connection opens.
    from moolakata.store.db import HeldKey, WrongKey

    k = HeldKey(bytes(range(32)))
    assert k.text().startswith("x'000102")
    k.release()
    with pytest.raises(WrongKey):
        k.text()


def test_an_own_certificate_that_cant_be_read_is_not_announced_as_public(pair, monkeypatch):
    """link-protocol.md §4.5, S13.5: when this server's own link address can't be read for its
    certificate (the guard refuses it, or it doesn't answer), nothing is announced and the key
    last told stays; it isn't taken for a public certificate."""
    from moolakata import certs, settings
    from moolakata.links import manage

    a, b, _, _ = pair
    a_id = link(a, "https://b.test", public(b))
    told = "aa" * 32
    with a.db.tx(unscoped="test") as s:
        s.get(Link, a_id).ownCertTold = told
        settings.put(s, "linkAddress", "https://127.0.0.1:8443", SYSTEM)
    monkeypatch.setattr(certs, "_cached", {})
    assert certs.own_key(a) is None
    assert manage.announce_certificate(a) == 0
    with a.db.read(unscoped="test") as s:
        assert s.get(Link, a_id).ownCertTold == told


def test_a_new_certificate_is_told_again_until_each_peer_has_it(admins, monkeypatch):
    """link-protocol.md §4.5: a peer that missed the announcement (down at that run) is told
    at the next run; one told isn't told again; a public certificate is never announced, and
    the key last told stays for a later one of this server's own."""
    from moolakata import certs
    from moolakata.links import manage

    a, b, ca, cb, wire = admins
    a_id, b_id = linked(ca, cb)
    own = {"key": "dd" * 32}
    monkeypatch.setattr(certs, "own_key_read", lambda srv, use="link": own["key"])
    wire.down.add("a.test")
    assert manage.announce_certificate(b) == 0
    with a.db.read(unscoped="test") as s:
        assert s.get(Link, a_id).peerCertNext is None
    with b.db.read(unscoped="test") as s:
        assert s.get(Link, b_id).ownCertTold is None, "not reached, so not told"
    wire.down.clear()
    assert manage.announce_certificate(b) == 1, "told at the next run"
    with a.db.read(unscoped="test") as s:
        assert s.get(Link, a_id).peerCertNext == own["key"]
    with b.db.read(unscoped="test") as s:
        assert s.get(Link, b_id).ownCertTold == own["key"]
    assert manage.announce_certificate(b) == 0, "told once it has it"
    own["key"] = None
    assert manage.announce_certificate(b) == 0
    with b.db.read(unscoped="test") as s:
        assert s.get(Link, b_id).ownCertTold == "dd" * 32


UNREAD = msg.text("certificate-unread")


def test_no_invitation_while_this_servers_own_certificate_cant_be_read(admins, monkeypatch):
    """S11.1.3: an invitation carries this server's certificate key when the certificate is its
    own, so none is made while that certificate can't be read: the dialog says why, and no
    link waits for a code that would leave the peer pinning nothing."""
    from moolakata import certs, settings

    a, _, ca, _, _ = admins

    def unread(guard, address):
        raise certs.Unread

    monkeypatch.setattr(certs, "_probe", unread)
    monkeypatch.setattr(certs, "_cached", {})
    with a.db.tx(unscoped="test") as s:
        settings.put(s, "linkAddress", "https://a.test", SYSTEM)
    assert a.config.mode == "proxy", "behind a proxy, whose certificate is read nowhere else"
    r = ca.post("/ui/api/settings/links/invitations")
    assert r.status_code == 422 and r.json()["code"] == "certificate-unread"
    assert r.json()["detail"] == UNREAD
    with a.db.read(unscoped="test") as s:
        assert s.query(Link).count() == 0


def _serving_tls_itself(srv) -> str:
    """This server in tls mode with its self-signed certificate made: its key's fingerprint."""
    import dataclasses

    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding

    from moolakata import net
    from moolakata.listener import self_signed

    srv.config = dataclasses.replace(srv.config, mode="tls")
    cert, _ = self_signed(srv.config.tls_dir, ["a.test"])
    der = x509.load_pem_x509_certificate(cert.read_bytes()).public_bytes(Encoding.DER)
    return net.key_fingerprint(der)


def _invited_pin(ca) -> str | None:
    r = ca.post("/ui/api/settings/links/invitations")
    assert r.status_code == 201, r.text
    from moolakata.links import manage

    return manage.decode_code(r.json()["code"]).get("t")


def test_an_invitation_pins_the_certificate_read_at_its_link_address(admins, monkeypatch):
    """S11.1.1: the certificate an invitation carries is the one read at the address it
    carries, which the other server connects to, even when this server serves TLS itself: the
    address may lead through a proxy of its own."""
    from moolakata import certs, settings

    a, _, ca, _, _ = admins
    at_address = "cc" * 32
    read = []

    def probe(guard, address):
        read.append(address)
        return at_address

    monkeypatch.setattr(certs, "_probe", probe)
    _serving_tls_itself(a)
    with a.db.tx(unscoped="test") as s:
        settings.put(s, "linkAddress", "https://a.test", SYSTEM)
    assert _invited_pin(ca) == at_address
    assert read == ["https://a.test"]


def test_an_invitation_pins_the_listeners_own_certificate_when_its_address_cant_be_reached(
    admins, monkeypatch
):
    """S11.1.1: a server that can't reach its own public address (a router with no NAT
    hairpinning) and serves TLS itself pins the certificate its listener serves, from the
    files it loads."""
    from moolakata import certs, settings

    a, _, ca, _, _ = admins

    def unread(guard, address):
        raise certs.Unread

    monkeypatch.setattr(certs, "_probe", unread)
    own = _serving_tls_itself(a)
    with a.db.tx(unscoped="test") as s:
        settings.put(s, "linkAddress", "https://a.test", SYSTEM)
    assert _invited_pin(ca) == own


def test_a_link_at_the_smtp_servers_loopback_address_is_still_refused(pair):
    """S11.2, S13.5: a link's address is never loopback, whoever names that host: an SMTP
    server an admin set at 127.0.0.1 is exempt for the mail client alone."""
    from moolakata import settings
    from moolakata.ui.prices import apply_egress

    a, b, _, _ = pair
    with a.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "127.0.0.1", SYSTEM)
    link(a, "https://127.0.0.1:2019", public(b))
    apply_egress(a)
    with pytest.raises(client.LinkError, match=r"did not answer \(EgressRefused\)"):
        client.hello(a, "https://127.0.0.1:2019")


def test_an_unsigned_limit_or_locked_answer_is_taken_as_it_says(pair, monkeypatch):
    # link-protocol.md §7: refused before the answering server could sign to the call.
    import httpx

    from moolakata import net

    a, b, (_, url_b), _ = pair
    reach(a, "b.test")
    for status, code in ((429, "limit"), (503, "locked"), (413, "too-large")):
        answer = httpx.Response(status, json={"code": "rate-limited"})
        monkeypatch.setattr(
            net, "network", lambda g, p, answer=answer: httpx.MockTransport(lambda r: answer)
        )
        with pytest.raises(client.LinkError) as e:
            client.call(a, url_b, public(b), "/link/v1/ping")
        assert e.value.code == code


# ---------- one document never holds a change back (S11.4)


def _shared_document(a, ca, cb):
    """Jane on A shares an account with Bart on B, its documents included; Bart's copy has
    its access key. Returns Jane, Bart, B's link id and the document's bytes."""
    from test_documents import png

    make_user(a, "jane")
    jane = sign_in(a, "jane")
    a_id, b_id = linked(ca, cb)
    acct = make(jane, "Acct", name="Checking", type="checking").json()
    t = add(jane, acct["id"], amount="-12.50", payee="Blue Bottle")
    image = png()
    rid = jane.post(
        "/ui/api/documents", files={"file": ("r.png", image, "application/octet-stream")}
    ).json()["id"]
    saved(attach(jane, rid, t["id"]))
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    share(jane, "account", acct["id"], users={bart_here["id"]: "read"}, receipts={a_id: True})
    return jane, words, b_id, image


def test_a_document_that_cant_be_fetched_holds_nothing_back_and_comes_later(admins):
    import httpx

    from moolakata.store.entities.links import LinkFile

    a, b, ca, cb, wire = admins
    make_user(b, "bart")
    _jane, words, b_id, image = _shared_document(a, ca, cb)
    # Every document file the source sends is cut off, as one past a ceiling would be.
    wire.fail = lambda m, url, kw: httpx.ReadError("cut off") if url.endswith("/file") else None
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).is_success
    # The change arrived without it: the account is there, the document marked not arrived.
    assert bart.get(f"/ui/api/linked/{b_id}/items").json()["items"]
    (f,) = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert f["arrived"] is False
    got = bart.get(f"/ui/api/linked/{b_id}/files/{f['id']}")
    assert got.status_code == 404 and got.json()["code"] == "not-arrived"
    link = next(x for x in links_of(cb)["links"] if x["id"] == b_id)
    assert link["lastError"] is None and link["failingSince"] is None, "the link is fine"
    with b.db.read(unscoped="test") as s:
        (row,) = s.query(LinkFile).all()
        assert row.missedAt is not None and row.tries == 1 and stored.text_of(row, "error")
    # The next exchange asks for it again, and it reaches the open copy.
    wire.fail = None
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    (f,) = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert f["arrived"] is True
    got = bart.get(f"/ui/api/linked/{b_id}/files/{f['id']}")
    assert got.status_code == 200 and got.content == image
    with b.db.read(unscoped="test") as s:
        (row,) = s.query(LinkFile).all()
        assert (row.missedAt, row.tries, stored.text_of(row, "error")) == (None, 0, None), "staged"


def test_a_document_fetched_while_the_copy_is_locked_reaches_it_at_the_unlock(admins):
    import httpx

    a, b, ca, cb, wire = admins
    make_user(b, "bart")
    _jane, words, b_id, image = _shared_document(a, ca, cb)
    wire.fail = lambda m, url, kw: httpx.ReadError("cut off") if url.endswith("/file") else None
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    wire.fail = None
    cb.post(f"/ui/api/settings/links/{b_id}/pull")  # fetched now, the copy still locked
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).is_success
    (f,) = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert f["arrived"] is True
    assert bart.get(f"/ui/api/linked/{b_id}/files/{f['id']}").content == image


def test_a_failure_after_the_exchange_call_is_recorded_on_the_link(admins):
    import httpx

    a, b, ca, cb, wire = admins
    make_user(a, "jane")
    _a_id, b_id = linked(ca, cb)
    make_user(b, "john")
    john = sign_in(b, "john")
    acct = make(john, "Acct", name="Savings", type="savings").json()
    jane_there = next(u for u in links_of(cb)["links"][0]["users"] if u["username"] == "jane")
    assert share(john, "account", acct["id"], users={jane_there["id"]: "read"}).status_code == 200
    # This side's change can't be delivered after the exchange call went through.
    wire.fail = lambda m, url, kw: (
        httpx.ConnectError("dropped") if url.endswith("/link/v1/deliver") else None
    )
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    link = next(x for x in links_of(cb)["links"] if x["id"] == b_id)
    assert link["lastError"] and link["failingSince"], "recorded, so the alert follows"
    wire.fail = None
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    link = next(x for x in links_of(cb)["links"] if x["id"] == b_id)
    assert link["lastError"] is None and link["failingSince"] is None


def test_the_limits_fit_the_paths_a_document_travels(pair, monkeypatch):
    """S17.5: the largest document Settings allows fits every path it takes across a link: a
    `deliver` body and a `file` answer are bounded by it sealed, and the uploads in flight hold one.
    Statements against the uploads in flight are not covered here yet (See GH #237)."""
    from moolakata import middleware, net, settings
    from moolakata.links import sealed

    biggest = settings.FILE_MAX_MB * 1024 * 1024
    assert sealed.max_document() == sealed.sealed_size(biggest) > biggest > net.MAX_RESPONSE
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = X25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    for n in (0, 1, sealed.CHUNK - 1, sealed.CHUNK, sealed.CHUNK + 1, 3 * sealed.CHUNK + 7):
        out = b"".join(sealed.seal(key, sealed.FILE, "l", "f", [b"x" * n]))
        assert len(out) == sealed.sealed_size(n), n
    assert sealed.max_document() <= middleware.IN_FLIGHT
    # A linked server's document body may be the largest, whatever this server's own setting.
    mw = middleware.BodyLimit(None, lambda: 1024 * 1024)
    assert mw.limit_for("/link/v1/deliver", "application/octet-stream") == (
        sealed.max_document(),
        True,
    )
    assert mw.limit_for("/link/v1/deliver", "application/json") == (middleware.LINK_LIMIT, False)
    assert mw.limit_for("/ui/api/documents", "multipart/form-data") == (1024 * 1024, True)
    # A document's file answer is read up to it; every other answer up to 20 MB.
    seen = []

    def fake_client(srv, pins, max_bytes=net.MAX_RESPONSE):
        seen.append(max_bytes)
        raise net.httpx.ConnectError("not here")

    monkeypatch.setattr(client, "_client", fake_client)
    with pytest.raises(client.LinkError):
        list(client.iter_file(pair[0], "https://b.test", bytes(32), "Docmt_x", []))
    assert seen == [sealed.max_document()]
    check = settings.DEFINITIONS["documentMaxMb"].check
    assert check(settings.FILE_MAX_MB) == settings.FILE_MAX_MB
    with pytest.raises(settings.Invalid):
        check(settings.FILE_MAX_MB + 1)


def test_a_locked_copys_inbox_names_no_one(admins):
    """S11.9.1: what waits in a locked copy's inbox is sealed, the change's registry beside it too:
    no owner's name, item id or user id in the clear; the unlock still checks and applies it."""
    from moolakata.store.entities.users import User

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    jane, words, b_id, _image = _shared_document(a, ca, cb)
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    inbox = lcopy.handoff(b.config.data_dir, b_id, "inbox")
    files = list(inbox.iterdir())
    assert files and {f.suffix for f in files} == {".mkc"}
    acct = jane.get("/ui/api/accounts").json()["items"][0]["id"]
    with b.db.read(unscoped="test") as s:
        bart_id = s.query(User).filter(User.username == "bart").one().id
    for f in files:
        body = f.read_bytes()
        assert body.startswith(b"MKR1"), f.name
        for plain in (b"Jane", acct.encode(), bart_id.encode()):
            assert plain not in body, (f.name, plain)
    bart = sign_in(b, "bart")
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).is_success
    assert bart.get(f"/ui/api/linked/{b_id}/items").json()["items"]
    assert not any(inbox.iterdir()), "applied"


def test_a_tax_books_document_files_cross_when_included(admins):
    """A tax book shared with Include receipts sends its documents' files, each named by its form
    and issuer; without the tick they stay home (S11.5.1)."""
    from test_documents import png

    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = make(jane, "TaxBk", year=2026, filers=[me]).json()
    image = png()
    rid = jane.post(
        "/ui/api/documents", files={"file": ("w2.png", image, "application/octet-stream")}
    ).json()["id"]
    r = make(jane, "TxDoc", bookId=book["id"], form="W-2", issuer="Acme Corp", documentId=rid)
    assert r.status_code == 200, r.text
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    share(jane, "tax-book", book["id"], users={bart_here["id"]: "read"})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart = sign_in(b, "bart")
    bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)})
    assert bart.get(f"/ui/api/linked/{b_id}/files").json()["items"] == [], "not included"
    # #184: the document crosses alone, naming neither its file nor its file's name, in its
    # row and in the book as its screens read it.

    def crossed():
        with copy_engine(b, b_id).connect() as conn:
            rows = conn.execute(select(copydb.Row.c.tbl, copydb.Row.c.body)).all()
            docs = conn.execute(select(copydb.Doc.c.path, copydb.Doc.c.body)).all()
        row = next(json.loads(body) for tbl, body in rows if tbl == "TaxDocument")
        book_doc = next(
            json.loads(body) for path, body in docs if path == f"/tax-books/{book['id']}"
        )
        listed = [d for d in json.dumps(book_doc).split('"documentId": ')[1:]]
        return (
            row["documentId"],
            {x.split(",")[0] for x in listed},
            "w2.png" in json.dumps(book_doc),
        )

    assert crossed() == (None, {"null"}, False)
    share(jane, "tax-book", book["id"], users={bart_here["id"]: "read"}, receipts={a_id: True})
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    files = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert [f["meta"]["payee"] for f in files] == ["W-2 · Acme Corp"]
    got = bart.get(f"/ui/api/linked/{b_id}/files/{files[0]['id']}")
    assert got.status_code == 200 and got.content == image
    assert crossed() == (rid, {f'"{rid}"'}, True), "ticked: the file named"


# ---------- a paused link (S11.4, S11.7.2, link-protocol.md §4.3.6)


def test_a_paused_link_takes_removals_both_ways_and_never_data_or_files(admins):
    """A pause stops data and files both ways, never a removal: shares taken back on either
    side cross a paused link, whichever side calls; a changed record and a document wait for the
    resume, and an item shared again while paused comes back whole then."""
    from test_documents import png

    a, b, ca, cb, wire = admins
    make_user(a, "anna")
    make_user(b, "bart")
    a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    make_user(b, "john")
    jane, john = sign_in(a, "jane"), sign_in(b, "john")
    bart_here = next(u for u in links_of(ca)["links"][0]["users"] if u["username"] == "bart")
    anna_there = next(u for u in links_of(cb)["links"][0]["users"] if u["username"] == "anna")
    to_bart, to_anna = {bart_here["id"]: "read"}, {anna_there["id"]: "read"}
    gone_bart, gone_anna = {bart_here["id"]: "none"}, {anna_there["id"]: "none"}
    brokerage = make(jane, "Acct", name="Brokerage", type="brokerage").json()["id"]
    checking = make(jane, "Acct", name="Checking", type="checking").json()["id"]
    ira = make(jane, "Acct", name="IRA", type="ira").json()["id"]
    savings = make(john, "Acct", name="Savings", type="savings").json()["id"]
    add(jane, checking, amount="1200.00", payee="Pension")
    words_b = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    words_a = ca.post(f"/ui/api/settings/links/{a_id}/copy-key").json()["words"]
    for acct in (brokerage, ira):
        assert share(jane, "account", acct, users=to_bart).status_code == 200
    r = share(jane, "account", checking, users=to_bart, receipts={a_id: True})
    assert r.status_code == 200
    assert share(john, "account", savings, users=to_anna).status_code == 200
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart, anna = sign_in(b, "bart"), sign_in(a, "anna")
    bart_id = bart.get("/ui/api/session").json()["user"]["id"]
    balance = (checking, f"/accounts/{checking}", bart_id)
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words_b)}).is_success
    assert anna.post(f"/ui/api/linked/{a_id}/unlock", json={"words": " ".join(words_a)}).is_success
    assert set(docs_in(b, b_id)[0]) == {brokerage, checking, ira}
    assert set(docs_in(a, a_id)[0]) == {savings}

    assert ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"}).is_success
    make_user(b, "carl")  # nor does a directory cross while paused
    t = add(jane, checking, amount="-40.00", payee="Pharmacy")
    rid = jane.post(
        "/ui/api/documents", files={"file": ("r.png", png(), "application/octet-stream")}
    ).json()["id"]
    saved(attach(jane, rid, t["id"]))
    assert share(jane, "account", brokerage, users=gone_bart).status_code == 200
    assert share(john, "account", savings, users=gone_anna).status_code == 200
    calls: list[str] = []
    wire.fail = lambda m, url, kw: calls.append(url)
    # Pull now on the paused side: its exchange carries the removals alone, both ways.
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["state"] == "paused" and out["lastError"] is None
    assert docs_in(a, a_id)[0] == {}, "John's share taken back reaches A's copy"
    assert anna.get("/ui/api/linked").json()["items"] == []
    items, docs = docs_in(b, b_id)
    assert set(items) == {checking, ira}, "Jane's share taken back reaches B's copy"
    assert docs[balance]["balance"] == "1200.00", "no data crosses"
    assert bart.get(f"/ui/api/linked/{b_id}/files").json()["items"] == [], "nor a document"
    # The other side's exchange with the paused one: the same, and it isn't alerted; a locked
    # copy takes the removal at its unlock.
    assert share(jane, "account", ira, users=gone_bart).status_code == 200
    bart.post(f"/ui/api/linked/{b_id}/lock")
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    assert "paused" in stored.shown(out["lastError"]) and out["failingSince"] is None
    assert bart.get(f"/ui/api/linked/{b_id}").json()["waiting"] == 1
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words_b)}).is_success
    assert set(docs_in(b, b_id)[0]) == {checking}
    # Shared again while paused: nothing of it crosses until the pause ends.
    assert share(jane, "account", brokerage, users=to_bart).status_code == 200
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert set(docs_in(b, b_id)[0]) == {checking}
    assert not [u for u in calls if "/next" in u or "/file" in u or "?file=" in u], calls
    wire.fail = None
    users_a = lambda: {u["username"] for u in links_of(ca)["links"][0]["users"]}  # noqa: E731
    assert "carl" not in users_a()

    assert ca.post(f"/ui/api/settings/links/{a_id}/resume").is_success
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    assert out["lastError"] is None
    assert "carl" in users_a()
    items, docs = docs_in(b, b_id)
    assert set(items) == {brokerage, checking}, "caught up, the item shared again whole"
    assert docs[balance]["balance"] == "1160.00"
    assert (brokerage, f"/accounts/{brokerage}", bart_id) in docs
    (f,) = bart.get(f"/ui/api/linked/{b_id}/files").json()["items"]
    assert f["arrived"] is True


def test_a_paused_side_refuses_data_and_takes_nothing_but_removals(admins):
    """link-protocol.md §4.3.6: a paused side refuses `next`, `file`, a document's `deliver` and
    a delivered change holding more than removals with `link-paused`; a change from a paused
    link that holds more than its removals is refused, and one that holds them moves no
    sequence."""
    import hashlib

    from moolakata.links import changes, manage, receive

    a, b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    assert ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"}).is_success
    with a.db.read(unscoped="test") as s:
        own_a = keys.private_key(s, a.keys.secrets)
    with b.db.read(unscoped="test") as s:
        own_b = keys.private_key(s, b.keys.secrets)
        row = s.get(Link, b_id)
        url_a, key_a, got = row.address, keys.unb64(row.peerKey), row.gotUpTo
    when = "2026-01-01T00:00:00"
    beyond = (
        {"upTo": 1, "asOf": when, "removed": [], "items": [{"id": "x", "kind": "account"}]},
        {"upTo": 1, "asOf": when, "removed": [], "sealed": "AAAA"},
        {"upTo": 1, "asOf": when, "removed": [], "full": True},
        {"upTo": 1, "asOf": when, "removed": [], "fetch": ["Docmt_x"]},
        {"upTo": 1, "asOf": when, "removed": [7]},
        {"upTo": 1, "asOf": when, "removed": [], "narrowed": [{"id": "x"}]},
        {"upTo": 1, "asOf": when, "removed": [], "narrowed": [{"id": "x", "viewers": [7]}]},
        {"upTo": 1, "asOf": when, "removed": [], "narrowed": [{"id": "x", "viewers": [], "a": 1}]},
    )
    for path, body in (
        ("/link/v1/next", {"have": 0}),
        ("/link/v1/file", {"id": "Docmt_" + "0" * 26}),
        *(("/link/v1/deliver", {"change": changes.sign(own_b, c)}) for c in beyond),
    ):
        with pytest.raises(client.LinkError) as e:
            manage.call(b, b_id, path, body)
        assert e.value.code == "link-paused", (path, body)
    sealed_file = b.config.data_dir / "r.mkr"
    sealed_file.write_bytes(b"sealed")
    digest = hashlib.sha256(b"sealed").hexdigest()
    with pytest.raises(client.LinkError) as e:
        client.send_file(b, url_a, key_a, "Docmt_" + "0" * 26, sealed_file, digest)
    assert e.value.code == "link-paused"
    # The other side takes a paused link's change only when it holds removals alone.
    for c in beyond:
        with pytest.raises(changes.ChangeError):
            receive.take(b, b_id, changes.sign(own_a, c), registry_only=True)
    notice = {
        "upTo": 0,
        "asOf": when,
        "removed": ["Acct_gone"],
        "narrowed": [{"id": "Acct_kept", "viewers": ["User_gone"]}],
    }
    assert receive.take(b, b_id, changes.sign(own_a, notice), registry_only=True) == set()
    with b.db.read(unscoped="test") as s:
        assert s.get(Link, b_id).gotUpTo == got, "a removal alone moves no sequence"


def test_a_person_taken_off_a_share_while_paused_stops_seeing_it_and_nothing_else_crosses(
    admins,
):
    """A narrowing crosses a paused link as a removal does (S11.4, link-protocol.md §4.3.6):
    the copy hides the item from the people taken off, the others keep it as it was, and
    nothing else about it crosses until the resume."""
    a, b, ca, cb, _ = admins
    make_user(b, "bart")
    make_user(b, "dave")
    a_id, b_id = linked(ca, cb)
    make_user(a, "jane")
    jane = sign_in(a, "jane")
    acct = make(jane, "Acct", name="Checking", type="checking").json()["id"]
    add(jane, acct, amount="1200.00", payee="Pension")
    there = {u["username"]: u["id"] for u in links_of(ca)["links"][0]["users"]}
    share(jane, "account", acct, users={there["bart"]: "read", there["dave"]: "read"})
    words = cb.post(f"/ui/api/settings/links/{b_id}/copy-key").json()["words"]
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    bart, dave = sign_in(b, "bart"), sign_in(b, "dave")
    bart_id = bart.get("/ui/api/session").json()["user"]["id"]
    dave_id = dave.get("/ui/api/session").json()["user"]["id"]
    assert bart.post(f"/ui/api/linked/{b_id}/unlock", json={"words": " ".join(words)}).is_success
    detail = f"/accounts/{acct}"
    assert {k[2] for k in docs_in(b, b_id)[1]} == {bart_id, dave_id}

    assert ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"}).is_success
    add(jane, acct, amount="-40.00", payee="Pharmacy")
    assert share(jane, "account", acct, users={there["dave"]: "none"}).status_code == 200
    out = ca.post(f"/ui/api/settings/links/{a_id}/pull").json()
    assert out["state"] == "paused" and out["lastError"] is None
    items, docs = docs_in(b, b_id)
    assert json.loads(items[acct].viewers) == [bart_id], "Dave is taken off in the copy"
    assert {k[2] for k in docs} == {bart_id}, "and what was worked out for him goes"
    assert docs[(acct, detail, bart_id)]["balance"] == "1200.00", "nothing else crosses"
    assert dave.get(f"/ui/api/linked/{b_id}/items").status_code == 404, "named by nothing"
    assert dave.get(f"/ui/api/linked/{b_id}/doc", params={"path": detail}).status_code == 404
    assert [r["id"] for r in bart.get(f"/ui/api/linked/{b_id}/items").json()["items"]] == [acct]
    assert dave.get("/ui/api/linked").json()["items"] == []
    (seen,) = links_of(cb)["links"][0]["incoming"]
    assert seen["names"] == ["Bart"], "the registry here names Bart alone"
    # Sent again at each paused exchange, it changes nothing more.
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert docs_in(b, b_id)[1][(acct, detail, bart_id)]["balance"] == "1200.00"

    assert ca.post(f"/ui/api/settings/links/{a_id}/resume").is_success
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    items, docs = docs_in(b, b_id)
    assert json.loads(items[acct].viewers) == [bart_id]
    assert {k[2] for k in docs} == {bart_id}
    assert docs[(acct, detail, bart_id)]["balance"] == "1160.00", "caught up at the resume"


def test_a_peer_whose_change_is_refused_shows_refusing_on_either_side(admins, monkeypatch):
    """S11.7: a paused link's change holding more than removals and narrowings, taken by the
    side that calls or by the side that answers, is refused and shows *refusing* there, with
    its reason, never *unreachable*; Pull now says so."""
    from moolakata.links import changes, manage, serve

    a, b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    assert ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"}).is_success
    with a.db.read(unscoped="test") as s:
        own_a = keys.private_key(s, a.keys.secrets)
    beyond = {"upTo": 0, "asOf": "2026-01-01T00:00:00", "removed": [], "items": []}
    monkeypatch.setattr(
        serve, "removals_for", lambda srv, link_id: (changes.sign(own_a, beyond), [])
    )
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    why = msg.text("change-paused-refused", {"seq": "0"})
    assert stored.shown(out["refusal"]) == why
    assert out["failingSince"] is None and out["state"] == "active"
    # The side that answers refuses a delivered change that doesn't check, and says so too.
    with pytest.raises(client.LinkError) as e:
        manage.call(b, b_id, "/link/v1/deliver", {"change": {"upTo": 4, "removed": []}})
    assert e.value.code == "change-refused"
    with a.db.read(unscoped="test") as s:
        assert stored.text_of(s.get(Link, a_id), "refusal") == msg.text(
            "change-unsigned", {"seq": "4"}
        )
    assert stored.told(links_of(ca)["links"][0]["refusal"]) == ("change-unsigned", {"seq": "4"})


def test_a_refused_change_shows_refusing_here_when_the_peer_cant_be_told_of_it(admins, monkeypatch):
    """S11.7, link-protocol.md §4.3.5: the peer is told of a change refused here in a call of
    its own; when that call fails, the link still shows refusing, with its reason, and the peer
    shows nothing refused until it is told at a later exchange."""
    from moolakata.links import changes, manage, serve

    a, _b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    assert ca.post(f"/ui/api/settings/links/{a_id}/pause", json={"for": "1d"}).is_success
    with a.db.read(unscoped="test") as s:
        own_a = keys.private_key(s, a.keys.secrets)
    beyond = {"upTo": 0, "asOf": "2026-01-01T00:00:00", "removed": [], "items": []}
    monkeypatch.setattr(
        serve, "removals_for", lambda srv, link_id: (changes.sign(own_a, beyond), [])
    )
    real = manage.call

    def call(srv, link_id, path, data=None):
        if path == "/link/v1/deliver" and "refused" in (data or {}):
            raise client.LinkError("unreachable", said="the linked server could not be reached")
        return real(srv, link_id, path, data)

    monkeypatch.setattr(manage, "call", call)
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    why = msg.text("change-paused-refused", {"seq": "0"})
    assert stored.shown(out["refusal"]) == why and out["state"] == "active"
    with a.db.read(unscoped="test") as s:
        assert s.get(Link, a_id).peerRefusal is None, "not told"


def test_a_value_the_peer_sent_reaches_the_refusing_alert_only_as_shown(server):
    """S11.7, S13.7.9: a value the peer chose, quoted in this server's reason for refusing a
    change it delivered, reaches the *refusing* alert with its tags stripped, as one line of
    at most 200 characters, else not at all."""
    from moolakata.links import changes, manage

    peer = keys.raw_public(signing.Ed25519PrivateKey.generate().public_key())
    link_id = link(server, "https://1.test", peer)
    for seq, said in (("<b>4</b>", "4"), ("9" * 201, "(not shown)")):
        why = msg.text("change-unsigned", {"seq": said})
        with server.db.read(unscoped="test") as s:
            row = s.get(Link, link_id)
        with pytest.raises(changes.ChangeError, match=r"^Change"):
            manage.answer_deliver(server, row, {"change": {"upTo": seq, "removed": []}})
        with server.db.read(unscoped="test") as s:
            assert stored.text_of(s.get(Link, link_id), "refusal") == why
        alerts.evaluate(server)
        assert refusing_shown(server, "change-unsigned", {"seq": said})


def test_an_exchanges_failure_reaches_the_refusing_alert_only_as_shown(server, monkeypatch):
    # S13.7.9: an exchange failing here on something unexpected names it, its words only as
    # one line of at most 200 characters with tags stripped, since they may quote the peer.
    from moolakata.links import manage

    link_id = link(server, "https://1.test", bytes([1]) * 32)
    for said, detail in (("bad literal: '<b>x</b>'", "bad literal: 'x'"), ("x" * 201, "none")):
        failed = {"kind": "ValueError", "detail": detail}
        why = msg.text("link-exchange-failed", failed)

        def broken(srv, link_id, said=said):
            raise ValueError(said)

        monkeypatch.setattr(manage, "_exchange", broken)
        with pytest.raises(client.LinkError) as e:
            manage.exchange(server, link_id)
        assert e.value.message == why
        alerts.evaluate(server)
        assert refusing_shown(server, "link-exchange-failed", failed)


def test_a_file_that_came_unsigned_is_named_only_as_shown(server, monkeypatch):
    # S13.7.9: a file's name is the peer's, so the reason it wasn't taken quotes it only with
    # its tags stripped, as one line cut to its bound.
    from moolakata.links import changes, receive
    from moolakata.links import client as lclient

    link_id = link(server, "https://1.test", bytes([1]) * 32)
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).copyPublicKey = keys.b64(bytes(32))
    monkeypatch.setattr(lclient, "iter_file", lambda *a, **k: iter([b"sealed"]))
    entry = {"id": "Docmt_1", "sealedLength": 6, "sealedSha256": "0" * 64}
    said = []
    for name in ("<b>r1</b>", "r" * 201, "<<b>b>"):
        with pytest.raises(changes.ChangeError) as e:
            receive.fetch_one(server, link_id, {**entry, "name": name})
        said.append(str(e.value))
    assert said == [
        msg.text("file-unsigned", {"name": "r1"}),
        msg.text("file-unsigned", {"name": "r" * 120}),
        msg.text("file-unsigned", {"name": "a file"}),
    ]


def test_a_change_the_peer_refuses_shows_refused_by_it_never_unreachable_or_refusing(
    admins, monkeypatch
):
    """S11.7, S12.11.1.1: the peer's `change-refused` answer to what this server delivers shows
    *refused by* the peer, its reason kept, apart from *refusing* and *unreachable*; it is
    alerted at once in those words, paused or not, Pull now says the same, and it clears once
    the peer has taken what this server sends."""
    from moolakata.links import parts

    _a, b, ca, cb, _ = admins
    _a_id, b_id = linked(ca, cb)
    own = parts.change_for
    bad = {"upTo": 7, "removed": []}  # unsigned: the peer refuses it
    monkeypatch.setattr(
        parts, "change_for", lambda srv, *a, **k: bad if srv is b else own(srv, *a, **k)
    )
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    why = msg.text("change-unsigned", {"seq": "7"})
    assert out["peerRefusal"] == why
    assert out["refusal"] is None, "nothing the peer sent was refused here"
    assert out["failingSince"] is None and out["lastError"] is None, "it answered"
    assert out["state"] == "active"
    alerts.evaluate(b)
    (alert,) = [x for x in cb.get("/ui/api/alerts").json()["open"] if x["kind"] == "link-refused"]
    assert peer_titled(alert) == (
        "alert.link-refused-title", [("entry.name", {"name": out["peerName"]})], why
    )  # fmt: skip
    assert not [x for x in cb.get("/ui/api/alerts").json()["open"] if "not reached" in x["title"]]
    # Paused, it is alerted all the same: what crosses a paused link can be refused too.
    with b.db.tx(unscoped="test") as s:
        s.get(Link, b_id).state = "paused"
    with b.db.read(unscoped="test") as s:
        assert [c.kind for c in alerts.linked_servers(s, b)] == ["link-refused"]
    with b.db.tx(unscoped="test") as s:
        s.get(Link, b_id).state = "active"
    monkeypatch.setattr(parts, "change_for", own)
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    assert out["peerRefusal"] is None, "nothing it has not taken is left to send"
    alerts.evaluate(b)
    assert not [x for x in cb.get("/ui/api/alerts").json()["open"] if x["kind"] == "link-refused"]


def test_a_change_refused_from_an_answer_shows_refused_by_on_the_side_that_answered(
    admins, monkeypatch
):
    """S11.7, link-protocol.md §4.3.5: the caller refusing the change the answer to its
    exchange carried tells the answering side, which shows *refused by* the caller, its reason
    kept, whichever side calls; it clears once the caller has all the answering side has."""
    from moolakata.links import parts

    a, _b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    own = parts.change_for
    bad = {"upTo": 7, "removed": []}  # unsigned: the caller refuses it
    monkeypatch.setattr(
        parts, "change_for", lambda srv, *x, **k: bad if srv is a else own(srv, *x, **k)
    )
    out = cb.post(f"/ui/api/settings/links/{b_id}/pull").json()
    why = msg.text("change-unsigned", {"seq": "7"})
    assert stored.shown(out["refusal"]) == why or why in (stored.shown(out["refusal"]) or ""), (
        "refused on the calling side"
    )
    there = ca.get("/ui/api/settings/links").json()["links"]
    (mine,) = [x for x in there if x["id"] == a_id]
    assert mine["peerRefusal"] == why and mine["state"] == "active"
    monkeypatch.setattr(parts, "change_for", own)
    for _ in range(2):  # the next takes all of A's; the one after says so
        cb.post(f"/ui/api/settings/links/{b_id}/pull")
    (mine,) = [x for x in ca.get("/ui/api/settings/links").json()["links"] if x["id"] == a_id]
    assert mine["peerRefusal"] is None


def test_documents_delivered_ahead_of_a_part_that_never_came_wait_until_the_next_exchange(admins):
    """link-protocol.md §4.3.4, S11.9.6.6: a document delivered ahead of its part waits for it,
    the sweep sparing its file, only while its change is under way: the caller's next exchange
    reads the change again and delivers it again, so it waits no longer."""
    from moolakata.links.routes import DELIVERED

    _a, _b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    DELIVERED.put(a_id, "Docmt_" + "0" * 26, "kept.mkr")
    assert DELIVERED.names(a_id) == {"kept.mkr"}, "it waits for its part, the sweep sparing it"
    cb.post(f"/ui/api/settings/links/{b_id}/pull")
    assert DELIVERED.names(a_id) == set()


def test_linking_again_over_a_broken_link_ends_it_and_deletes_its_copy_on_both_sides(admins):
    # S11.6: linking again makes way for the new link; a broken one is ended first, its copy
    # deleted, on the joining side as on the inviting one.
    a, b, ca, cb, _ = admins
    a_id, b_id = linked(ca, cb)
    ca.post(f"/ui/api/settings/links/{a_id}/copy-key")
    cb.post(f"/ui/api/settings/links/{b_id}/copy-key")
    copies = lcopy.folder(a.config.data_dir, a_id), lcopy.folder(b.config.data_dir, b_id)
    assert all(c.exists() for c in copies)
    for srv, link_id in ((a, a_id), (b, b_id)):
        with srv.db.tx(unscoped="test") as s:
            s.get(Link, link_id).brokenAt = clock.now()
    code = ca.post("/ui/api/settings/links/invitations").json()["code"]
    r = cb.post("/ui/api/settings/links/join", json={"code": code})
    assert r.status_code == 201, r.text
    for srv, link_id in ((a, a_id), (b, b_id)):
        with srv.db.read(unscoped="test") as s:
            assert s.get(Link, link_id).state == "ended"
    assert not any(c.exists() for c in copies)
    assert [x["state"] for x in links_of(cb)["links"]] == ["pending"], "the old one made way"
    assert [x["state"] for x in links_of(ca)["links"]] == ["requested"]
