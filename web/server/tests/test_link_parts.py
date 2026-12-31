"""The links code's parts on their own (requirements S11.1.3, link-protocol.md §3, §7): each
refusal pinned at its code and in its words, in process, without a second server."""

import pytest
from sqlalchemy import select
from test_gate import Side, link_side  # noqa: F401

from moolakata import words as msg
from moolakata.ids import SYSTEM
from moolakata.links import copyapply, keys, signing
from moolakata.store.entities.users import User

# ---------- signing (link-protocol.md §3)


def _key():
    return signing.Ed25519PrivateKey.generate()


def _headers(signed: signing.Signed) -> dict[str, str]:
    return {k.lower(): v for k, v in signed.headers.items()}


def test_an_asked_call_with_an_unreadable_key_names_no_caller():
    asked = signing.asked_of({"mk-link-nonce": "n" * 16, "mk-link-key": "a"}, b"{}")
    assert asked == signing.Asked("n" * 16, "", signing.body_hash(b"{}"))
    assert signing.asked_of({"mk-link-key": "a"}, b"{}") is None, "no nonce, no call"


@pytest.mark.parametrize(
    ("scheme", "who"), [(signing.LINK, "linked server"), (signing.CONN, "server")]
)
def test_an_answer_unsigned_or_from_a_clock_a_minute_off_is_refused(scheme, who):
    k = _key()
    asked = signing.Asked("n" * 16, "f" * 64, signing.body_hash(b"{}"))
    for headers in ({}, {scheme.h("Time"): "x", scheme.h("Signature"): "AA"}):
        with pytest.raises(signing.Refused) as e:
            signing.verify_answer(b"", 200, b"{}", asked, headers, scheme=scheme)
        assert (e.value.code, e.value.message) == (
            "answer-unsigned",
            f"The {who}'s answer was not signed.",
        )
    signed = signing.sign_answer(k, 200, b"{}", asked, now=1000, scheme=scheme)
    public = keys.raw_public(k.public_key())
    signing.verify_answer(public, 200, b"{}", asked, signed, now=1060, scheme=scheme)
    with pytest.raises(signing.Refused) as e:
        signing.verify_answer(public, 200, b"{}", asked, signed, now=1061, scheme=scheme)
    assert (e.value.code, e.value.message) == (
        "clock-skew",
        f"Not accepted: the {who}'s clock is more than a minute off.",
    )


def test_a_call_with_a_short_key_or_a_nonce_out_of_bounds_is_unsigned():
    k = _key()
    fp = "f" * 64
    good = _headers(signing.sign_request(k, "POST", "/p", b"", fp))
    for change in (
        {"mk-link-key": keys.b64(b"k" * 31)},
        {"mk-link-nonce": "n" * 7},
        {"mk-link-nonce": "n" * 65},
    ):
        with pytest.raises(signing.Refused) as e:
            signing.verify_request({**good, **change}, "POST", "/p", b"", fp, signing.Nonces())
        assert (e.value.code, e.value.message) == (
            "unsigned",
            "A linked server's call must be signed.",
        )
    with pytest.raises(signing.Refused) as e:
        signing.verify_request({}, "POST", "/p", b"", fp, signing.Nonces(), scheme=signing.CONN)
    assert e.value.message == "The connector's call must be signed."


def test_a_nonce_is_forgotten_two_minutes_after_it_was_seen():
    now = [1000.0]
    nonces = signing.Nonces(clock=lambda: now[0])
    assert nonces.first("k", "n1") and nonces.first("k", "n2")
    assert not nonces.first("k", "n1"), "a replay within two minutes"
    now[0] += signing.NONCE_SECONDS
    assert not nonces.first("k", "n1"), "still within them at the edge"
    now[0] += 1
    assert nonces.first("k", "n1"), "forgotten after them"
    assert nonces.first("k", "n2")


# ---------- calling a peer (link-protocol.md §3, §7)


ADDRESS = "https://peer.test"


@pytest.fixture
def peer(server, monkeypatch):
    """This server, a peer's key, and `answer(fn)`: every call it makes answered by `fn`, given
    the request, as the network would answer it."""
    import httpx

    from moolakata import net

    k = _key()

    def answer(fn):
        monkeypatch.setattr(net, "network", lambda g, p: httpx.MockTransport(fn))

    return server, k, keys.raw_public(k.public_key()), answer


JSON = {"Content-Type": "application/json"}  # a JSON answer's type (link-protocol.md §1.4)


def _signed_answer(k, request, status: int, body: bytes, digest=None) -> dict:
    """The answer's signature headers, over the call it answers."""
    h = {name.lower(): v for name, v in request.headers.items()}
    asked = signing.Asked(
        h["mk-link-nonce"],
        keys.fingerprint(keys.unb64(h["mk-link-key"])),
        h["mk-link-body-sha256"],
    )
    return signing.sign_answer(k, status, body, asked, digest=digest)


@pytest.mark.parametrize(
    "address",
    [
        "http://peer.test",
        "https://",
        "https://peer.test/?x=1",
        "https://peer.test/#x",
        "https://[::1",
        "",
    ],
)
def test_a_link_address_that_isnt_https_with_a_host_alone_is_refused(address):
    from moolakata.links import client

    with pytest.raises(client.LinkError) as e:
        client.checked_address(address)
    assert (e.value.code, e.value.message) == (
        "address-invalid",
        "A link address is https://, with a host and nothing after its path.",
    )
    assert client.checked_address(" https://peer.test/mk/ ") == "https://peer.test/mk"


def test_a_hello_that_isnt_a_moolakata_servers_is_refused(peer):
    import httpx

    from moolakata.links import client

    srv, _, _, answer = peer
    answer(lambda r: httpx.Response(404, text="Not Found"))
    with pytest.raises(client.LinkError) as e:
        client.hello(srv, ADDRESS)
    assert (e.value.code, e.value.message) == (
        "not-moolakata",
        "https://peer.test does not answer as a linked server would: check the address.",
    )


NONE_SHOWN = "it gave no reason this server shows"


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("change 1 fails its signature check", "change 1 fails its signature check"),
        ("  change 1 is not in the shape of a change ", "change 1 is not in the shape of a change"),
        ("change <b>1</b> is <i>refused</i>", "change 1 is refused"),
        ("<script>alert(1)</script>change 1", "alert(1)change 1"),
        ('<a href="https://x.example">click</a> <!-- note -->', "click"),
        ("1 < 2 and 3 > 2", "1 < 2 and 3 > 2"),
        ("a <b", "a <b"),
        ("<<b>script>alert(1)<</b>/script>", NONE_SHOWN),
        ("<b>only tags</b>" + "<i></i>" * 100, "only tags"),
        ("<b></b>", NONE_SHOWN),
        ("x" * 200, "x" * 200),
        ("x" * 201, NONE_SHOWN),
        ("<b>" + "x" * 201 + "</b>", NONE_SHOWN),
        ("", NONE_SHOWN),
        ("   ", NONE_SHOWN),
        ("two\nlines", NONE_SHOWN),
        ("<b>two</b>\r\nlines", NONE_SHOWN),
        ("a\x1b[31m color", NONE_SHOWN),
        (42, NONE_SHOWN),
        (None, NONE_SHOWN),
    ],
)
def test_a_peers_reason_for_refusing_a_change_is_kept_tags_stripped_as_one_short_printable_line(
    peer, message, reason
):
    # S11.7, S13.7.9: a `change-refused` answer's message is the peer's reason with its HTML
    # tags stripped, when what is left is one printable line of up to 200 characters; any
    # other is never kept, and the reason says the peer gave none this server shows.
    import json

    import httpx

    from moolakata.links import client

    srv, k, public, answer = peer

    def refusing(code, said):
        def fn(r):
            body = json.dumps({"code": code, "message": said}).encode()
            return httpx.Response(
                403, content=body, headers={**_signed_answer(k, r, 403, body), **JSON}
            )

        return fn

    answer(refusing("change-refused", message))
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, public, "/link/v1/deliver", {"change": {}})
    assert (e.value.code, e.value.message, e.value.reason) == (
        "change-refused",
        "The other server refused a change this one sent.",
        reason,
    )
    answer(refusing("not-shared", "change 1 fails its signature check"))
    with pytest.raises(client.LinkError) as e:
        client.call(srv, ADDRESS, public, "/link/v1/file", {})
    assert e.value.reason is None, "only a change refused carries the peer's reason"


@pytest.mark.parametrize(
    ("seq", "said"),
    [(7, "7"), ("<b>7</b>", "7"), ("<script>alert(1)</script>", "alert(1)"), ("9" * 201, None)],
    ids=["whole", "tagged", "script", "overlong"],
)
def test_a_value_the_peer_sent_is_quoted_in_this_servers_refusals_only_as_shown(seq, said):
    # S13.7.9: a change's sequence, chosen by the peer, is quoted in each of this server's own
    # reasons for refusing it with its tags stripped, as one line of at most 200 characters,
    # else not at all.
    from moolakata.links import changes, copyapply, receive

    said = said or "(not shown)"
    with pytest.raises(changes.ChangeError) as e:
        changes.verify(keys.raw_public(_key().public_key()), {"upTo": seq})
    assert str(e.value) == f"Change {said} is not signed by the linked server's key."
    if not isinstance(seq, int):  # a sequence that isn't a whole number isn't a change's
        with pytest.raises(changes.ChangeError) as e:
            copyapply.shape({"upTo": seq})
        assert str(e.value) == f"Change {said} is not in the shape of a change."
    with pytest.raises(changes.ChangeError) as e:
        receive._take_removals(None, "Lnk_1", {"upTo": seq, "items": []})
    assert str(e.value) == (
        f"Change {said} holds more than removals and narrowings: a paused link takes only those."
    )


def test_the_protocols_a_peer_says_it_speaks_are_quoted_only_as_shown():
    # S13.7.9: the list a `protocol-unsupported` answer gives is the peer's, so it is quoted
    # only as one line of at most 200 characters; a longer one, or none, is said in this
    # server's words alone.
    from moolakata.links import client

    assert client.refusal("protocol-unsupported", 426, [2, 3]).startswith(
        "The other server speaks link protocol 2, 3; this one speaks"
    )
    alone = "The other server does not answer this protocol."
    assert client.refusal("protocol-unsupported", 426, list(range(100))) == alone
    assert client.refusal("protocol-unsupported", 426, ["<b>2</b>"]) == alone


def test_a_document_refused_or_unsigned_is_never_taken(peer):
    import hashlib

    import httpx

    from moolakata.links import client

    srv, k, public, answer = peer
    answer(lambda r: httpx.Response(404, json={"code": "not-shared"}))
    with pytest.raises(client.LinkError) as e:
        list(client.iter_file(srv, ADDRESS, public, "Docmt_x", []))
    assert (e.value.code, e.value.message) == ("file-refused", "The file was refused (404).")
    answer(lambda r: httpx.Response(200, content=b"sealed"))
    got: list[str] = []
    with pytest.raises(client.LinkError) as e:
        list(client.iter_file(srv, ADDRESS, public, "Docmt_x", got))
    assert (e.value.code, e.value.message) == (
        "answer-unsigned",
        "The linked server's answer was not signed.",
    )
    assert got == [], "no digest is given for bytes no signature covers"
    digest = hashlib.sha256(b"sealed").hexdigest()
    answer(
        lambda r: httpx.Response(
            200, content=b"sealed", headers=_signed_answer(k, r, 200, b"", digest)
        )
    )
    assert b"".join(client.iter_file(srv, ADDRESS, public, "Docmt_x", got)) == b"sealed"
    assert got == [digest]


def test_a_document_sent_to_a_peer_unreachable_limiting_or_not_signing_is_refused(peer, tmp_path):
    import hashlib

    import httpx

    from moolakata.links import client

    srv, k, public, answer = peer
    sealed = tmp_path / "r.mkr"
    sealed.write_bytes(b"sealed")
    digest = hashlib.sha256(b"sealed").hexdigest()

    def send():
        with pytest.raises(client.LinkError) as e:
            client.send_file(srv, ADDRESS, public, "Docmt_x", sealed, digest)
        return e.value.code, e.value.message

    def down(r):
        raise httpx.ConnectError("down")

    answer(down)
    assert send() == ("unreachable", "https://peer.test did not answer (ConnectError).")
    answer(lambda r: httpx.Response(429, json={"code": "limit"}))
    assert send() == ("limit", "The other server is limiting calls; it is asked again later.")
    answer(lambda r: httpx.Response(200, json={"ok": True}))
    assert send() == ("answer-unsigned", "The linked server's answer was not signed.")
    seen = []

    def kept(r):
        seen.append(r.url.params.get_list("file"))
        body = b'{"ok":true}'
        return httpx.Response(
            200, content=body, headers={**_signed_answer(k, r, 200, body), **JSON}
        )

    answer(kept)
    client.send_file(srv, ADDRESS, public, "Docmt_x", sealed, digest)
    assert seen == [["Docmt_x"]]


# ---------- the routes a peer calls (link-protocol.md §4, §7)


def _post(side, path: str, data: dict):
    import json

    body = json.dumps(data).encode()
    r = side.client.post(path, content=body, headers=side.headers(path, body))
    return r.status_code, r.json()


def test_a_document_not_shared_or_not_sealable_is_refused_not_shared(link_side, monkeypatch):  # noqa: F811
    # S11.5.1: `not-shared`, in this server's words, when no share includes it, and when the
    # peer's copy has no key to seal it to yet.
    from moolakata.links import serve

    assert _post(link_side, "/link/v1/file", {"id": "Docmt_x"}) == (
        403,
        {"code": "not-shared", "message": "That document is not shared."},
    )
    monkeypatch.setattr(serve, "allowed_file", lambda srv, link_id, rid: True)
    assert _post(link_side, "/link/v1/file", {"id": "Docmt_x"}) == (
        403,
        {
            "code": "not-shared",
            "message": "No file is sent yet: the other server's copy has no access key.",
        },
    )


def test_a_delivered_change_that_doesnt_check_is_refused_and_the_link_shows_it(link_side):  # noqa: F811
    # S11.7: refused `change-refused`, and recorded here as refused data, never as a failure.
    from moolakata.store.entities.links import Link

    assert _post(link_side, "/link/v1/deliver", {"change": {"upTo": 1, "removed": []}}) == (
        403,
        {"code": "change-refused", "message": "Change 1 is not signed by the linked server's key."},
    )
    with link_side.srv.db.read(unscoped="test") as s:
        row = s.get(Link, link_side.counted)
        assert row.refusal == "Change 1 is not signed by the linked server's key."
        assert row.failingSince is None


def test_an_answer_failing_on_a_link_error_of_its_own_is_a_server_error(link_side, monkeypatch):  # noqa: F811
    # A route's own failure, never `busy`, is the gate's `server-error`, signed (§7).
    from moolakata.links import client, manage

    def gone(srv, link, body, version):
        raise client.LinkError("not-found", "No such link.")

    monkeypatch.setattr(manage, "answer_exchange", gone)
    assert _post(link_side, "/link/v1/exchange", {}) == (
        500,
        {
            "code": "server-error",
            "message": "Cannot answer: this call failed here, and it is logged.",
        },
    )


# ---------- the handshake, approval, certificate and directory (link-protocol.md §4.1–§4.5)


def _a_link(srv, state="active") -> str:
    from moolakata import ids
    from moolakata.store.entities.links import Link

    with srv.db.tx(unscoped="test") as s:
        row = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state=state,
            role="inviter",
            peerName="doe-parents",
            address=ADDRESS,
            peerKey=keys.b64(keys.raw_public(_key().public_key())),
        )
        s.add(row)
        return row.id


@pytest.mark.parametrize(
    ("code", "why"),
    [
        ("xyz", "That is not a link code: it starts mkl1."),
        ("mkl1.a", "The link code is damaged: copy it again whole."),
        ("mkl1." + keys.b64(b"[1]"), "The link code is damaged: copy it again whole."),
        (
            "mkl1." + keys.b64(b'{"a": "x", "f": "y"}'),
            "The link code is damaged: copy it again whole.",
        ),
        ("mkl1." + keys.b64(b"{not json"), "The link code is damaged: copy it again whole."),
    ],
)
def test_a_link_code_that_isnt_one_is_refused(code, why):
    from moolakata.links import client, manage

    with pytest.raises(client.LinkError) as e:
        manage.decode_code(code)
    assert (e.value.code, e.value.message) == ("code-invalid", why)


def test_a_code_spread_over_lines_reads_whole():
    from moolakata.links import manage

    code = manage.encode_code("https://peer.test", "f" * 64, "secret")
    spread = "\n".join(code[i : i + 20] for i in range(0, len(code), 20))
    assert manage.decode_code(f"  {spread} ") == {
        "a": "https://peer.test",
        "f": "f" * 64,
        "c": "secret",
    }


def test_no_invitation_or_join_without_this_servers_own_address(server, peer):
    # S11.2: the other server must be told where to reach this one.
    import httpx

    from moolakata import settings
    from moolakata.links import client, manage

    srv, _, public, answer = peer
    no_address = (
        "no-address",
        "Set this server's link address (or its public URL) first, so the other server can "
        "reach it.",
    )
    with srv.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", None, SYSTEM)
        settings.put(s, "linkAddress", None, SYSTEM)
        admin = s.scalars(select(User.id).where(User.id != SYSTEM)).first()
    with pytest.raises(client.LinkError) as e:
        manage.invite(srv, admin)
    assert (e.value.code, e.value.message) == no_address
    hello = {"protocol": 1, "fingerprint": keys.fingerprint(public), "key": keys.b64(public)}
    answer(lambda r: httpx.Response(200, json=hello))
    code = manage.encode_code(ADDRESS, keys.fingerprint(public), "secret")
    with pytest.raises(client.LinkError) as e:
        manage.join(srv, code, admin)
    assert (e.value.code, e.value.message) == no_address


def test_an_invitation_answers_a_join_once_and_only_from_an_address_it_can_call(server):
    # link-protocol.md §4.1: a code used, expired or withdrawn is `code-used`; a joining
    # server's address that isn't one is refused at the join, and the invitation still waits.
    import datetime as dt

    from moolakata import clock, settings
    from moolakata.links import manage
    from moolakata.store.entities.links import Link

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://home.test", SYSTEM)
        admin = s.scalars(select(User.id).where(User.id != SYSTEM)).first()
    link, code = manage.invite(server, admin)
    secret = manage.decode_code(code)["c"]
    joiner = keys.raw_public(_key().public_key())
    out = manage.answer_join(server, joiner, {"code": secret, "address": "http://joiner.test"})
    assert out == {
        "error": (
            "address-invalid",
            "A link address is https://, with a host and nothing after its path.",
        )
    }
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link.id)
        assert row.state == "invited" and row.peerKey is None, "it still waits"
        row.codeExpiresAt = clock.now() - dt.timedelta(seconds=1)
    out = manage.answer_join(server, joiner, {"code": secret, "address": "https://joiner.test"})
    assert out == {"error": ("code-used", "That link code was used, expired or withdrawn.")}


def test_a_certificate_presented_before_it_was_announced_is_pinned_by_the_announcement(server):
    # link-protocol.md §4.5: the announcement vouches for a key the peer presented early.
    from moolakata import clock
    from moolakata.links import manage
    from moolakata.store.entities.links import Link

    link_id = _a_link(server)
    old, new = "aa" * 32, "bb" * 32
    with server.db.tx(unscoped="test") as s:
        row = s.get(Link, link_id)
        row.peerCert, row.peerCertOffered = old, new
        row.lastError, row.failingSince = "a certificate key other than the one", clock.now()
    with server.db.read(unscoped="test") as s:
        row = s.get(Link, link_id)
    assert manage.answer_certificate(server, row, {"fingerprint": new}) == {"ok": True}
    with server.db.read(unscoped="test") as s:
        row = s.get(Link, link_id)
        assert (row.peerCert, row.peerCertNext, row.peerCertOffered) == (new, None, None)
        assert row.lastError is None and row.failingSince is None
    manage.answer_certificate(server, row, {"fingerprint": "not one"})
    with server.db.read(unscoped="test") as s:
        assert s.get(Link, link_id).peerCertNext is None, "anything else is none"


def test_a_link_ended_by_its_peer_twice_is_recorded_once(server):
    from moolakata.links import manage
    from moolakata.store.entities.core import Activity

    link_id = _a_link(server)
    manage.ended_by_peer(server, link_id)
    manage.ended_by_peer(server, link_id)
    with server.db.read(unscoped="test") as s:
        kinds = [e.kind for e in s.scalars(select(Activity)) if e.subjectId == link_id]
    assert kinds == ["link.ended-by-peer"]


def test_a_user_named_twice_in_a_directory_is_kept_once(server):
    from moolakata.links import manage
    from moolakata.store.entities.links import Link

    link_id = _a_link(server)
    users = [
        {"id": "u1", "username": "bart", "displayName": "Bart"},
        {"id": "u1", "username": "bart2", "displayName": "Bart again"},
    ]
    with server.db.tx(unscoped="test") as s:
        manage.apply_directory(s, s.get(Link, link_id), {"users": users})
    with server.db.read(unscoped="test") as s:
        kept = [
            (u.remoteId, u.displayName)
            for u in s.scalars(select(User).where(User.linkId == link_id))
        ]
    assert kept == [("u1", "Bart")]


def test_a_remote_users_fields_follow_the_protocols_bounds_not_a_local_users(server):
    """S10.3.3.1, link protocol §4.2: a username S10.1.1 would refuse here is kept, cut to
    64; a display name cut to 120."""
    from moolakata.links import manage
    from moolakata.store.entities.links import Link

    link_id = _a_link(server)
    users = [{"id": "u1", "username": "Bart Simpson-" + "x" * 60, "displayName": "B" * 130}]
    with server.db.tx(unscoped="test") as s:
        manage.apply_directory(s, s.get(Link, link_id), {"users": users})
    with server.db.read(unscoped="test") as s:
        (u,) = s.scalars(select(User).where(User.linkId == link_id))
    assert (u.username, u.displayName) == (("Bart Simpson-" + "x" * 60)[:64], "B" * 120)


# A linked owner's name, as a peer might send it: lines, a tab, an escape, and past its bound.
OWNER = "Candace\r\nDoe\t\x1b[31m " + "x" * 130
OWNER_KEPT = ("Candace Doe [31m " + "x" * 130)[:120]


def test_a_linked_items_owner_name_is_kept_on_one_line_within_its_bound(server):
    """Link protocol §4.2: of each item, an owner's name of up to 120 characters, on one line
    as a peer's user names are (a control character becomes a space), in the main database's
    registry and in Activity's line for the pull."""
    import json

    from moolakata.links import changes, receive
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.links import Link, LinkedItem

    key, link_id = _key(), _a_link(server)
    with server.db.tx(unscoped="test") as s:
        s.get(Link, link_id).peerKey = keys.b64(keys.raw_public(key.public_key()))
    item = {"id": "Acct_1", "kind": "account", "ownerName": OWNER, "viewers": [], "version": 1}
    change = {
        "upTo": 1,
        "full": True,
        "asOf": "2026-11-01T00:00:00",
        "removed": [],
        "items": [item],
    }
    assert receive.take(server, link_id, changes.sign(key, change)) == set()
    with server.db.read(unscoped="test") as s:
        (kept,) = s.scalars(select(LinkedItem.ownerName).where(LinkedItem.linkId == link_id))
        shares = [
            json.loads(a.detail)["shares"]
            for a in s.scalars(select(Activity).where(Activity.kind == "link.pulled"))
        ]
    assert kept == OWNER_KEPT
    assert shares == [[OWNER_KEPT + "'s account"]]


def test_a_linked_items_owner_name_is_one_line_in_the_copy():
    """The same name, as the linked copy keeps it from a change (link protocol §4.2, §4.4)."""
    from sqlalchemy import create_engine

    from moolakata.links import copydb

    engine = create_engine("sqlite://")
    copydb.metadata.create_all(engine)
    item = {"id": "Acct_1", "kind": "account", "ownerName": OWNER, "viewers": [], "version": 1}
    with engine.begin() as conn:
        copyapply._apply_one(conn, {"asOf": "2026-11-01T00:00:00", "items": [item]}, {})
        kept = conn.execute(select(copydb.Item.c.ownerName)).scalar_one()
    assert kept == OWNER_KEPT


def test_a_linked_items_own_name_is_one_line_within_a_local_items_bound():
    """Link protocol §4.4: an item's `name`, as the copy keeps it, is on one line (a control
    character becomes a space) and cut at 80 characters, a local account's or plan's bound;
    one that isn't text is kept as text."""
    from sqlalchemy import create_engine

    from moolakata.links import copydb

    engine = create_engine("sqlite://")
    copydb.metadata.create_all(engine)
    name = "Mom's\r\nRoth\tIRA \x1b[2J " + "y" * 100
    items = [
        {"id": "Acct_1", "kind": "account", "name": name},
        {"id": "Acct_2", "kind": "account", "name": 42},
        {"id": "Acct_3", "kind": "account"},
    ]
    whole = {"ownerName": "Kim Lee", "viewers": [], "version": 1}
    with engine.begin() as conn:
        change = {"asOf": "2026-11-01T00:00:00", "items": [{**it, **whole} for it in items]}
        copyapply._apply_one(conn, change, {})
        kept = dict(conn.execute(select(copydb.Item.c.id, copydb.Item.c.name)).all())
    assert kept == {
        "Acct_1": ("Mom's Roth IRA [2J " + "y" * 100)[:80],
        "Acct_2": "42",
        "Acct_3": "",
    }


# ---------- Settings › Linked Servers (S11.7)


def _refused(r) -> tuple[int, str, str]:
    return r.status_code, r.json()["code"], r.json()["detail"]


def test_an_admins_action_on_no_such_link_is_not_found(admin_client):
    no_such = (404, "link-not-found", msg.text("link-not-found"))
    for what in ("approve", "resume", "end", "pull", "lock", "accept-certificate"):
        r = admin_client.post(f"/ui/api/settings/links/Link_none/{what}")
        assert _refused(r) == no_such, what
    r = admin_client.post("/ui/api/settings/links/Link_none/reset-copy")
    assert _refused(r) == no_such


def test_no_certificate_waiting_is_refused_and_lock_now_answers_the_link(server, admin_client):
    # link-protocol.md §4.5: nothing to accept is refused at its code, in its words.
    link_id = _a_link(server)
    r = admin_client.post(f"/ui/api/settings/links/{link_id}/accept-certificate")
    assert _refused(r) == (422, "no-certificate", "No other certificate is waiting to be accepted.")
    r = admin_client.post(f"/ui/api/settings/links/{link_id}/lock")
    assert r.status_code == 200 and r.json()["id"] == link_id


def test_joining_from_a_dev_server_may_reach_the_inviting_one_on_this_machine(
    server, admin_client, monkeypatch
):
    # S13.5: a link code's address is never exempt from the guard, but between two dev servers
    # on one machine; the guard's list is put back after the join, whatever it answered.
    import dataclasses

    import httpx

    from moolakata import net
    from moolakata.links import manage

    server.config = dataclasses.replace(server.config, dev=True)
    reached = []

    def hello(r):
        reached.append(r.url.host)
        return httpx.Response(404)

    monkeypatch.setattr(net, "network", lambda g, p: httpx.MockTransport(hello))
    code = manage.encode_code("https://peer.test", "f" * 64, "secret")
    r = admin_client.post("/ui/api/settings/links/join", json={"code": code})
    assert _refused(r) == (
        422,
        "not-moolakata",
        "https://peer.test does not answer as a linked server would: check the address.",
    )
    assert reached == ["peer.test"]
    hosts, named = server.guard.snapshot()
    assert "peer.test" not in hosts | set().union(*named.values()), "allowed for the join alone"


def test_resuming_a_link_that_isnt_paused_is_refused_in_its_words(server, admin_client):
    link_id = _a_link(server)
    r = admin_client.post(f"/ui/api/settings/links/{link_id}/resume")
    assert _refused(r) == (422, "state-invalid", "A link that is active cannot be active.")


def test_what_is_shared_from_here_leaves_out_an_item_since_deleted(server, admin_client):
    # S11.7: the admin sees each item shared over the link, by its kind, owner and the people
    # it names, an item of someone else's among them; never one that is gone.
    from conftest import make_user, sign_in
    from edits import make, share

    from moolakata.links import manage
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.links import Link

    link_id = _a_link(server)
    with server.db.tx(unscoped="test") as s:
        manage.apply_directory(
            s,
            s.get(Link, link_id),
            {"users": [{"id": "u1", "username": "bart", "displayName": "Bart"}]},
        )
        bart = s.scalars(select(User.id).where(User.linkId == link_id)).one()
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    kept = make(jane, "Acct", name="Checking", type="checking").json()["id"]
    gone = make(jane, "Acct", name="Savings", type="savings").json()["id"]
    for acct in (kept, gone):
        assert share(jane, "account", acct, users={bart: "read"}).status_code == 200

    def outgoing():
        (row,) = admin_client.get("/ui/api/settings/links").json()["links"]
        return [(x["kind"], x["names"]) for x in row["outgoing"]]

    assert outgoing() == [("account", ["Bart"]), ("account", ["Bart"])]
    with server.db.tx(unscoped="test") as s:
        s.get(Account, gone).mark_deleted(SYSTEM)
    assert outgoing() == [("account", ["Bart"])]
