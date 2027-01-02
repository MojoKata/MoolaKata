"""The connector's page (requirements S18.11): its welcome makes the vault from words typed
back; anyone sees its status, which names no institution, Connection or account; every action
takes the words, wrong ones logged with their address and counted; forms come only from the
page itself; and its certificate names the addresses browsers use. Driven over HTTPS against
its own certificate."""

import html
import http.client
import json
import logging
import re
import socket
import ssl
from urllib.parse import urlencode

import pytest
from cryptography import x509
from moolakata_connector import client, keys, page, texts, words
from moolakata_connector.client import ServerError
from moolakata_connector.core import ConnectionState, Core

# The ports handed out, each held for the rest of the run.
_HELD: list[socket.socket] = []


def reserved_port() -> int:
    """A port for a page a test serves, kept from everything else for the rest of the run:
    bound here with SO_REUSEADDR and never listening, so no other bind to port 0 (another
    xdist worker's, any connection's) is given it, while the page, which binds with
    SO_REUSEADDR too, listens on it beside the hold. A port let go of before the page binds it
    could go to another test's server meanwhile (See GH #910)."""
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    _HELD.append(s)
    return s.getsockname()[1]


@pytest.fixture
def running(tmp_path):
    data = tmp_path / "data"
    core = Core(data, transport=client.Transport(client.Egress()))
    settings = page.Settings(port=reserved_port(), names=("127.0.0.1",))
    server = page.serve(core, settings, data)
    yield core, settings, data / "tls" / "cert.pem"
    server.shutdown()
    server.server_close()


def call(running, method, path, form=None, origin="same", headers=None):
    _, settings, cert = running
    c = http.client.HTTPSConnection(
        "127.0.0.1", settings.port, context=ssl.create_default_context(cafile=str(cert)), timeout=10
    )
    h = dict(headers or {})
    body = None
    if form is not None:
        body = urlencode(form)
        h["Content-Type"] = "application/x-www-form-urlencoded"
    if origin == "same":
        h["Origin"] = f"https://127.0.0.1:{settings.port}"
    elif origin:
        h["Origin"] = origin
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode()
    c.close()
    return out


def offered(text: str) -> tuple[str, list[str]]:
    token = re.search(r'name="token" value="([^"]+)"', text).group(1)
    shown = re.findall(
        r"<b>([a-z]+)</b>", text.split('class="words"', 1)[1].split("</div></div>")[0] + "</div>"
    )
    return token, shown


def refused(text: str) -> str | None:
    """The code of the refusal the page shows, as its notice carries it (S17.3.11)."""
    m = re.search(r'class="notice bad" role="alert" data-code="([a-z0-9.-]+)"', text)
    return m and m.group(1)


def make_vault(running) -> str:
    """The welcome, as a person goes through it: the words, three of them typed back."""
    status, _, text = call(running, "POST", "/welcome", {})
    token, shown = offered(text)
    status, _, text = call(running, "POST", "/welcome/check", {"token": token, "kept": "yes"})
    picks = [int(n) for n in re.findall(r'name="word(\d+)"', text)]
    form = {"token": token, **{f"word{n}": shown[n - 1][:4].upper() for n in picks}}
    status, headers, _ = call(running, "POST", "/welcome/vault", form)
    assert status == 303 and headers["location"] == "/"
    return " ".join(shown)


def test_the_words_are_acknowledged_kept_with_a_checkbox_before_continuing(running):
    # S12.15.8.4, S18.11.2: a secret shown once asks that it was kept with a checkbox carrying
    # the promise, its Continue off until it is ticked (a step follows: three words typed
    # back); one sent unticked shows the same words again, saying so, and asks for none.
    _, _, text = call(running, "POST", "/welcome", {})
    token, shown = offered(text)
    assert re.search(
        r'<label class="check"><input type="checkbox" name="kept" value="yes" required> '
        r"I have kept them</label>",
        text,
    )
    assert re.search(r'<button class="btn primary wide" title="[^"]+">Continue</button>', text)
    assert "I have kept them</button>" not in text
    status, _, again = call(running, "POST", "/welcome/check", {"token": token})
    kept_first = page.KEPT_FIRST
    assert status == 200 and kept_first in again and offered(again) == (token, shown)
    assert not re.findall(r'name="word(\d+)"', again)
    _, _, check = call(running, "POST", "/welcome/check", {"token": token, "kept": "yes"})
    assert len(re.findall(r'name="word(\d+)"', check)) == 3


def test_the_welcome_makes_the_vault_from_three_words_typed_back(running):
    core, _, _ = running
    status, headers, text = call(running, "GET", "/")
    assert status == 200 and "Welcome to the Connector" in text
    assert "default-src 'none'" in headers["content-security-policy"]
    assert headers["cache-control"] == "no-store" and headers["x-frame-options"] == "DENY"
    assert "<script" not in text
    _, _, a = call(running, "POST", "/welcome", {})
    _, _, b = call(running, "POST", "/welcome", {})
    (ta, wa), (tb, wb) = offered(a), offered(b)
    assert ta != tb and wa != wb and len(wa) == 12 and words.from_words(wa)
    assert not core.vault.exists()  # nothing written while words are only shown
    _, _, check = call(running, "POST", "/welcome/check", {"token": tb, "kept": "yes"})
    picks = [int(n) for n in re.findall(r'name="word(\d+)"', check)]
    assert len(picks) == 3
    wrong = {"token": tb, **{f"word{n}": "zoo" for n in picks}}
    status, _, text = call(running, "POST", "/welcome/vault", wrong)
    assert status == 422 and "are not the words shown" in text and not core.vault.exists()
    status, _, text = call(running, "POST", "/welcome/words", {"token": tb})
    assert offered(text) == (tb, wb)  # Back shows the same words
    right = {"token": tb, **{f"word{n}": wb[n - 1] for n in picks}}
    status, headers, _ = call(running, "POST", "/welcome/vault", right)
    assert status == 303 and core.vault.exists() and not core.vault.locked
    assert core.vault.fingerprint() == page.fingerprint(words.from_words(wb))
    # Every other key on offer is dropped, and the welcome is gone.
    status, _, text = call(running, "POST", "/welcome/check", {"token": ta})
    assert status == 410
    status, _, text = call(running, "GET", "/")
    assert "Unlocked since" in text and "Welcome" not in text
    assert call(running, "GET", "/style.css")[1]["content-type"].startswith("text/css")


def test_a_form_from_elsewhere_or_too_big_is_refused(running):
    make_vault(running)
    for origin in ("https://evil.example", None):
        status, _, _ = call(running, "POST", "/lock", {"words": "x"}, origin=origin)
        assert status == 403
    status, _, _ = call(
        running,
        "POST",
        "/lock",
        {"words": "x"},
        origin=None,
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert status == 403  # taken, then refused for its words
    status, _, text = call(
        running, "POST", "/lock", {"words": "x"}, headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert status == 403 and "only from this page" in text  # the browser's word comes first
    status, _, _ = call(running, "POST", "/lock", {"words": "x" * 17000})
    assert status == 413
    assert call(running, "GET", "/nothing")[0] == 404


def test_every_action_takes_the_words_and_wrong_ones_are_logged(running, caplog):
    core, _, _ = running
    phrase = make_vault(running)
    caplog.set_level(logging.WARNING, logger="connector.page")
    status, _, text = call(running, "POST", "/lock", {"words": "abandon " * 11 + "about"})
    assert status == 403 and refused(text) == "words-vault-other" and not core.vault.locked
    # A slip in one of the real words is shown to the person typing, never logged.
    slipped = phrase.split()
    slipped[6] = slipped[6][:3] + "zq"
    status, _, text = call(running, "POST", "/lock", {"words": " ".join(slipped)})
    assert status == 403 and refused(text) == "phrase-word-unknown" and slipped[6] in text
    assert slipped[6] not in caplog.text
    # S18.3.3: each wrong phrase logged with its address, the kind and its refusal's code,
    # nothing typed.
    assert [r.args for r in caplog.records] == [
        ("127.0.0.1", "another vault's", "words-vault-other"),
        ("127.0.0.1", "not a valid phrase", "phrase-word-unknown"),
    ]
    status, _, _ = call(running, "POST", "/lock", {"words": phrase})
    assert status == 303 and core.vault.locked
    status, _, text = call(running, "GET", "/")
    assert "is locked" in text and 'action="/unlock"' in text and "Lock…" not in text
    status, _, text = call(running, "POST", "/unlock", {"words": "not the words"})
    assert status == 403 and core.vault.locked
    status, _, _ = call(running, "POST", "/unlock", {"words": phrase})
    assert status == 303 and not core.vault.locked
    # Reset: RESET typed, and the words, then new words as the welcome shows them.
    status, _, text = call(running, "POST", "/reset", {"words": phrase, "confirm": "reset"})
    assert status == 422 and "Type RESET" in text
    before = core.vault.fingerprint()
    status, _, text = call(running, "POST", "/reset", {"words": phrase, "confirm": "RESET"})
    token, shown = offered(text)
    assert core.vault.fingerprint() == before  # nothing replaced until three come back
    _, _, check = call(running, "POST", "/welcome/check", {"token": token, "kept": "yes"})
    picks = [int(n) for n in re.findall(r'name="word(\d+)"', check)]
    call(
        running,
        "POST",
        "/welcome/vault",
        {"token": token, **{f"word{n}": shown[n - 1] for n in picks}},
    )
    assert core.vault.fingerprint() == page.fingerprint(words.from_words(shown)) != before
    # Five tries a minute from one address on the page, and no wait for anyone else:
    # the host's unlock, over the socket, opens it at once (S18.3.3).
    phrase = " ".join(shown)
    page_ = running[0]
    assert call(running, "POST", "/lock", {"words": phrase})[0] == 303
    for _ in range(6):
        call(running, "POST", "/unlock", {"words": "abandon " * 11 + "about"})
    status, _, text = call(running, "POST", "/unlock", {"words": phrase})
    assert status == 403 and refused(text) == "tries-too-many" and core.vault.locked
    assert caplog.records[-1].args == ("127.0.0.1", "tries-too-many")
    from moolakata_connector import sock

    assert sock.handle(page_, {"command": "unlock", "words": phrase}) == {
        "ok": True,
        "locked": False,
    }


def test_pair_and_unpair_take_the_words(running, monkeypatch):
    core, _, _ = running
    phrase = make_vault(running)
    core.lock()
    monkeypatch.setattr(
        core,
        "pair",
        lambda code: (
            "c2f1 08aa 5e7d 91b3"
            if code == "mkp1.ok"
            else (_ for _ in ()).throw(ServerError("code-used", "That code was used."))
        ),
    )
    status, _, text = call(running, "POST", "/pair", {"code": "mkp1.ok", "words": "wrong"})
    assert status == 403 and core.vault.locked
    status, _, text = call(running, "POST", "/pair", {"code": "mkp1.used", "words": phrase})
    assert status == 422 and "That code was used." in text and not core.vault.locked
    status, _, text = call(running, "POST", "/pair", {"code": "mkp1.ok", "words": phrase})
    assert status == 200 and "c2f1 08aa 5e7d 91b3" in text and "Confirm" in text
    unpaired = []
    monkeypatch.setattr(core, "unpair", lambda: unpaired.append(True))
    assert call(running, "POST", "/unpair", {"words": "wrong"})[0] == 403 and not unpaired
    assert call(running, "POST", "/unpair", {"words": phrase})[0] == 303 and unpaired


def test_the_right_words_are_taken_every_time(running):
    # Each action counts only wrong tries (S18.3.3): an address that never typed a wrong
    # word, and one whose wrong ones are over a minute old, act as often as they like.
    core, _, _ = running
    phrase = make_vault(running)
    for _ in range(3):
        assert call(running, "POST", "/lock", {"words": phrase})[0] == 303 and core.vault.locked
        assert call(running, "POST", "/unlock", {"words": phrase})[0] == 303
        assert not core.vault.locked
    assert call(running, "POST", "/lock", {"words": "abandon " * 11 + "about"})[0] == 403
    assert call(running, "POST", "/lock", {"words": phrase})[0] == 303


def test_wrong_tries_are_counted_for_a_minute_from_each_address(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(page.time, "monotonic", lambda: now[0])
    p = page.Page(None, page.Settings())
    assert p.may_try("10.0.0.1") and p.tried == {}, "nothing kept for an address that tried none"
    for _ in range(page.TRIES):
        p.wrong("10.0.0.1")
    p.wrong("10.0.0.2")
    assert not p.may_try("10.0.0.1") and p.may_try("10.0.0.2"), "one address waits, not another"
    now[0] += 30
    p.wrong("10.0.0.2")
    now[0] += 31
    # The first's tries are over a minute old, and gone; the second's last one counts still.
    assert p.may_try("10.0.0.1") and set(p.tried) == {"10.0.0.2"}
    assert p.may_try("10.0.0.2") and p.tried == {"10.0.0.2": [1030.0]}
    now[0] += 60
    assert p.may_try("10.0.0.3") and p.tried == {}


def pairing_code(**fields) -> str:
    return "mkp1." + keys.b64(json.dumps(fields).encode())


def test_a_pairing_code_that_leads_nowhere_is_refused_on_its_form(running, monkeypatch, tmp_path):
    # S18.4.2: a code that isn't one, a server that isn't there or isn't MoolaKata: the form
    # says why, and nothing is kept.
    from test_core import _tls_server

    core, _, _ = running
    core.transport = client.Transport(core.egress)  # as `serve` makes it: the core's allowlist
    phrase = make_vault(running)
    monkeypatch.setattr(client, "LOOPBACK_OK", True)
    listener, pin = _tls_server(
        tmp_path / "elsewhere",
        lambda s: s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}"),
    )
    port = listener.getsockname()[1]
    fp = "0" * 64
    damaged = texts.text("code-damaged")
    cases = [
        ("nope", texts.text("code-not-one")),
        ("mkp1.!!!", damaged),
        ("mkp1." + keys.b64(b"[1, 2]"), damaged),
        (pairing_code(a=7, f=fp, c="s"), damaged),
        (pairing_code(a="https://money.lan", f=None, c="s"), damaged),
        (pairing_code(a="http://money.lan", f=fp, c="s"), "is not https"),
        (pairing_code(a="https://127.0.0.1:9", f=fp, c="s"), "cannot be reached"),
        (
            pairing_code(a=f"https://127.0.0.1:{port}", f=fp, c="s", t=pin),
            "does not answer as a server the connector pairs with",
        ),
    ]
    try:
        for code, said in cases:
            status, _, text = call(running, "POST", "/pair", {"code": code, "words": phrase})
            assert status == 422 and html.escape(said) in text, (code, status, text)
    finally:
        listener.close()
    assert core.pairing is None and not core.vault.locked


def test_each_address_answers_as_the_vault_allows(running):
    # S18.11.2, S18.11.4: with no vault only the welcome acts; with one, the welcome is gone;
    # anything else isn't here.
    core, settings, _ = running
    for path in ("/lock", "/pair", "/unpair", "/reset"):
        status, headers, _ = call(running, "GET", path)
        assert (status, headers["location"]) == (303, "/"), path
        status, headers, _ = call(running, "POST", path, {"words": "x"})
        assert (status, headers["location"]) == (303, "/"), path
    assert call(running, "POST", "/elsewhere", {})[0] == 404
    status, headers, text = call(running, "HEAD", "/")
    assert status == 200 and text == "" and int(headers["content-length"]) > 0
    # Words no longer on offer (an hour passed, or the server restarted): new ones offered.
    for path in ("/welcome/words", "/welcome/check", "/welcome/vault"):
        status, _, text = call(running, "POST", path, {"token": "gone"})
        assert status == 410 and "Show new words" in text, path
    # A vault made meanwhile, on the host or in another browser: the one made first is kept.
    _, _, shown = call(running, "POST", "/welcome", {})
    token, offered_words = offered(shown)
    _, _, check = call(running, "POST", "/welcome/check", {"token": token, "kept": "yes"})
    picks = [int(n) for n in re.findall(r'name="word(\d+)"', check)]
    core.made(bytes(range(16)))
    form = {"token": token, **{f"word{n}": offered_words[n - 1] for n in picks}}
    status, headers, _ = call(running, "POST", "/welcome/vault", form)
    assert (status, headers["location"]) == (303, "/")
    assert core.vault.fingerprint() == page.fingerprint(bytes(range(16)))
    status, _, text = call(running, "POST", "/welcome/check", {"token": token, "kept": "yes"})
    assert status == 410 and "Back to its status" in text, "every other offer dropped"
    assert call(running, "POST", "/welcome", {})[0] == 303
    # Each action's form, each asking for the words.
    for path, title in (("/lock", "Lock"), ("/pair", "Pair with your server"),
                        ("/unpair", "Unpair"), ("/reset", "Reset the vault")):  # fmt: skip
        status, _, text = call(running, "GET", path)
        assert status == 200 and f"<h2>{title}</h2>" in text and 'name="words"' in text, path
    assert "Not paired." in call(running, "GET", "/unpair")[2]
    # Unlocked already: Unlock just goes home. Reset with wrong words: refused, nothing made.
    assert call(running, "POST", "/unlock", {"words": "x"})[0] == 303
    status, _, text = call(running, "POST", "/reset", {"words": "x y", "confirm": "RESET"})
    assert status == 403 and texts.text("phrase-count-invalid", {"n": 2}) in text
    # A form whose length isn't a number.
    status, _, _ = call(running, "POST", "/lock", {"words": "x"}, headers={"Content-Length": "x"})
    assert status == 413
    # A client that isn't speaking TLS, or hangs up: its connection alone ends.
    with socket.create_connection(("127.0.0.1", settings.port)) as raw:
        raw.sendall(b"GET / HTTP/1.1\r\n\r\n")
        raw.recv(1024)
    assert call(running, "GET", "/")[0] == 200


def test_words_on_offer_last_an_hour_twenty_at_most(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(page.time, "time", lambda: now[0])
    p = page.Page(None, page.Settings())
    first, _ = p.offer()
    for _ in range(page.OFFERS_KEPT - 1):
        now[0] += 1
        p.offer()
    assert len(p.offers) == page.OFFERS_KEPT and p.on_offer(first)
    now[0] += 1
    latest, offer = p.offer()
    assert len(p.offers) == page.OFFERS_KEPT and p.on_offer(first) is None, "the oldest goes"
    assert offer.reset is False and len(offer.words) == 12 and len(offer.picks) == 3
    now[0] += page.OFFER_SECONDS
    assert p.on_offer(latest) is offer, "an hour to the second"
    now[0] += 1
    assert p.on_offer(latest) is None
    p.offer(reset=True)
    assert len(p.offers) == 1, "the expired ones went"


def test_the_status_says_how_long_ago_and_how_the_connections_are(monkeypatch):
    # S18.11.3: its last report, and how many Connections work and need attention.
    now = 1_800_000_000.0
    monkeypatch.setattr(page.time, "time", lambda: now)
    assert [page._ago(t) for t in (None, now - 59, now - 60, now - 3599, now - 3600)] == [
        "never",
        "just now",
        "1 min ago",
        "59 min ago",
        "1 h ago",
    ]
    assert [page._ago(t) for t in (now - 86399, now - 86400, now - 3 * 86400)] == [
        "23 h ago",
        "1 day ago",
        "3 days ago",
    ]
    base = {"locked": False, "vault": "c2f108aa5e7d91b3", "paired": True, "server": "https://m",
            "fingerprint": "c2f1", "confirmed": False, "reachable": False, "lastError": None,
            "lastReport": now - 120}  # fmt: skip

    def counted(states, **over):
        conns = {f"Conn_{n}": {"state": s} for n, s in enumerate(states)}
        text = page.status_rows({**base, **over, "connections": conns})
        return re.search(r"Connections</span>([^<]*)</div>", text).group(1)

    assert counted([]) == "none yet"
    assert counted(["ok", "ok"]) == "2 working"
    assert counted(["ok", "failing", "needs-sign-in"]) == "1 working, 2 need attention"
    assert counted(["new", "removed"]) == "0 working, 2 starting"
    assert counted(["ok", "failing"], locked=True) == "2, waiting for the unlock"
    text = page.status_rows({**base, "connections": {}})
    assert "c2f1 08aa 5e7d 91b3" in text and "not confirmed yet" in text
    assert "2 min ago" in text and "the server is not answering" in text


def test_the_status_names_no_institution_connection_or_account(running, monkeypatch):
    core, _, _ = running
    make_vault(running)
    core.connections = {
        "Conn_1": ConnectionState("Conn_1", "schwab", "Jane’s Schwab login", {}, [], state="ok"),
        "Conn_2": ConnectionState(
            "Conn_2",
            "ofx-direct",
            "Credit union",
            {},
            [],
            state="failing",
            message_code="connection.ofx-sign-in-refused",
            message_values={"why": "password"},
        ),
        "Conn_3": ConnectionState("Conn_3", "ofx-direct", "Joint", {}, [], state="new"),
    }
    real = core.status
    monkeypatch.setattr(
        core,
        "status",
        lambda: {
            **real(),
            "paired": True,
            "server": "https://money.doe.home",
            "fingerprint": "c2f1 08aa",
            "confirmed": True,
            "lastReport": None,
            "reachable": True,
        },
    )
    _, _, text = call(running, "GET", "/")
    assert "https://money.doe.home" in text and "confirmed" in text
    assert "1 working, 1 needs attention, 1 starting" in text
    for private in ("Schwab", "Credit union", "Joint", "new password", "schwab", "ofx"):
        assert private not in text


def test_the_certificate_names_what_browsers_use_and_follows_them(tmp_path):
    first = page.Settings(names=("money.lan", "192.168.1.20"))
    cert, key = page.certificate(tmp_path, first)
    made = x509.load_pem_x509_certificate(cert.read_bytes())
    named = made.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert sorted(str(getattr(n, "value", n)) for n in named) == [
        "192.168.1.20",
        "localhost",
        "money.lan",
    ]
    assert oct(key.stat().st_mode & 0o777) == "0o600"
    again = cert.read_bytes()
    page.certificate(tmp_path, first)
    assert cert.read_bytes() == again  # the same names keep it
    page.certificate(tmp_path, page.Settings(names=("money.lan",)))
    assert cert.read_bytes() != again  # other names make it again
    # A key left from a remake cut short (written, its certificate not) doesn't match
    # the certificate kept: the next start makes the pair again rather than failing to serve.
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    stray = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    key.write_bytes(stray)
    kept = cert.read_bytes()
    page.certificate(tmp_path, page.Settings(names=("money.lan",)))
    assert cert.read_bytes() != kept and key.read_bytes() != stray
    assert not list((tmp_path / "tls").glob("*.tmp"))
    # A certificate file damaged, or one naming nothing: made again, never served.
    from cryptography.hazmat.primitives import hashes

    for damaged in (
        b"not a certificate",
        x509.CertificateBuilder()
        .subject_name(made.subject)
        .issuer_name(made.subject)
        .public_key(serialization.load_pem_private_key(key.read_bytes(), None).public_key())
        .serial_number(1)
        .not_valid_before(made.not_valid_before_utc)
        .not_valid_after(made.not_valid_after_utc)
        .sign(serialization.load_pem_private_key(key.read_bytes(), None), hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM),
    ):
        cert.write_bytes(damaged)
        page.certificate(tmp_path, page.Settings(names=("money.lan",)))
        assert cert.read_bytes() != damaged
        assert b"BEGIN CERTIFICATE" in cert.read_bytes()
    import ssl

    ssl.create_default_context(ssl.Purpose.CLIENT_AUTH).load_cert_chain(cert, key)
    own = page.Settings(cert=tmp_path / "c.pem", key=tmp_path / "k.pem")
    assert page.certificate(tmp_path, own) == (tmp_path / "c.pem", tmp_path / "k.pem")


def test_its_settings_and_address_come_from_the_environment():
    s = page.Settings.from_env(
        {"MOOLAKATA_CONNECTOR_NAMES": " money.lan , fd00::7 ", "MOOLAKATA_CONNECTOR_PORT": "4443"}
    )
    assert s.names == ("money.lan", "fd00::7") and s.port == 4443
    assert s.address == "https://money.lan:4443"
    assert page.Settings(names=("fd00::7",)).address == "https://[fd00::7]:37374"
    assert page.Settings.from_env({}).address is None
    with pytest.raises(ValueError, match="must be set together"):
        page.Settings.from_env({"MOOLAKATA_CONNECTOR_TLS_CERT": "/c.pem"})
    # A port that isn't one is refused, never read as the default or as any port (R3.11).
    for port in ("", " ", "0", "65536", "-1", "443x", "4.5", "١٢٣"):
        with pytest.raises(ValueError) as e:
            page.Settings.from_env({"MOOLAKATA_CONNECTOR_PORT": port})
        assert str(e.value) == texts.text("port-invalid", {"port": port})
    assert page.Settings.from_env({"MOOLAKATA_CONNECTOR_PORT": " 65535 "}).port == 65535
    assert page.Settings.from_env({"MOOLAKATA_CONNECTOR_PORT": "1"}).port == 1
    # Each name is one a browser can use, as its certificate names it: a host name or an
    # address; anything else is refused at the start, never served or reported.
    for name in ("münchen.lan", "bad name", "*.lan", "a" * 64 + ".lan", "-x.lan", "x_y.lan",
                 "fd00::1%eth0", "money..lan", "a." * 127 + "lan"):  # fmt: skip
        with pytest.raises(ValueError) as e:
            page.Settings.from_env({"MOOLAKATA_CONNECTOR_NAMES": f"money.lan,{name}"})
        said = {"variable": "MOOLAKATA_CONNECTOR_NAMES", "name": name}
        assert str(e.value) == texts.text("names-invalid", said)
    kept = ("xn--mnchen-3ya.lan", "MONEY", "192.168.1.20", "fd00::7", "a" * 63 + ".lan", "x.")
    s = page.Settings.from_env({"MOOLAKATA_CONNECTOR_NAMES": ",".join(kept)})
    assert s.names == kept


def _block(css: str, start: str) -> dict[str, str]:
    body = css.split(start, 1)[1].split("}", 1)[0]
    return dict(re.findall(r"--([a-z0-9-]+):\s*([^;]+);", body))


def test_its_stylesheet_keeps_moolakatas_colors_and_type():
    """S18.11.5: the page reads as MoolaKata does, dark and light; a token changed on one side
    only fails here."""
    ours = page.STYLE.read_text()
    theirs = (page.STYLE.parents[2] / "web" / "ui" / "kit" / "theme" / "tokens.css").read_text()
    dark, light = (
        _block(ours, ":root {"),
        _block(ours.split("prefers-color-scheme: light", 1)[1], ":root {"),
    )
    their_dark = _block(theirs, ":root {")
    their_light = {**their_dark, **_block(theirs, ":root[data-theme='light'] {")}
    assert dark and light
    assert dark == {k: their_dark[k] for k in dark}
    assert light == {k: their_light[k] for k in light}
    used = set(re.findall(r"var\(--([a-z0-9-]+)\)", ours))
    assert used <= set(dark), used - set(dark)


def test_a_value_is_drawn_as_text_and_a_word_to_stress_in_bold():
    """S17.3.11: a value goes to the page escaped, as text; a word to stress is bold."""
    st = {"locked": False, "vault": "", "paired": True, "server": "<b>x</b>", "fingerprint": "<i>",
          "reachable": True, "lastReport": None, "connections": {}}  # fmt: skip
    text = page.status_rows(st)
    assert "&lt;b&gt;x&lt;/b&gt;" in text and "&lt;i&gt;" in text and "<b>x" not in text
    assert "<b>12 words</b>" in page.WELCOME_WORDS
