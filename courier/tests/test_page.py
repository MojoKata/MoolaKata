"""Courier's page (requirements S19.5.6): beside the server's calls on its listening address,
anyone who reaches it sees its state and fingerprints, never a credential or a job; a pairing
code typed there pairs it, and UNPAIR typed unpairs it, only in the first 15 minutes after it
starts; forms come only from the page itself, at most 16 KB, five refused a minute from one
address; its words name no product and its stylesheet keeps the app's tokens. Driven over
HTTPS against its own listener."""

import http.client
import re
import ssl
from pathlib import Path
from urllib.parse import urlencode

import pytest
from calling import Server, b64
from moolakata_courier import keys, page, texts


def call(listening, method, path, form=None, origin="same", headers=None, raw=None):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    c = http.client.HTTPSConnection("127.0.0.1", listening.port, context=ctx, timeout=10)
    h = dict(headers or {})
    body = raw
    if form is not None:
        body = urlencode(form)
        h["Content-Type"] = "application/x-www-form-urlencoded"
    if origin == "same":
        h["Origin"] = f"https://127.0.0.1:{listening.port}"
    elif origin:
        h["Origin"] = origin
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    out = r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode()
    c.close()
    return out


def test_its_page_shows_its_state_and_pairs_from_a_code(courier, listening):
    status, headers, text = call(listening, "GET", "/")
    assert status == 200 and headers["content-type"].startswith("text/html")
    assert "Courier is not paired" in text and 'action="/pair"' in text
    assert 'action="/unpair"' not in text, "nothing to unpair yet"
    assert headers["cache-control"] == "no-store" and headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in headers["content-security-policy"]
    server = Server()
    status, _, text = call(listening, "POST", "/pair", {"code": server.code})
    shown = keys.short(courier.pairing.fingerprint)
    assert status == 200 and shown in text and "Confirm" in text
    assert courier.state() == "waiting"
    status, _, text = call(listening, "GET", "/")
    assert "waits for its server" in text and shown in text and 'action="/unpair"' in text
    server.call(courier, "pair", {}, with_code=True)
    server.call(courier, "unlock", {"key": b64(b"k" * 32), "make": True})
    _, _, text = call(listening, "GET", "/")
    assert keys.short(server.fp) in text and "paired · unlocked" in text
    # Its server's calls are still answered beside it.
    status, headers, _ = call(listening, "GET", "/courier/v1/hello", origin=None)
    assert status == 200 and headers["content-type"] == "application/json"
    status, headers, _ = call(listening, "GET", "/style.css", origin=None)
    assert status == 200 and headers["content-type"].startswith("text/css")
    assert call(listening, "HEAD", "/", origin=None)[0] == 200
    assert call(listening, "GET", "/elsewhere", origin=None)[0] == 404
    assert call(listening, "POST", "/elsewhere", {})[0] == 404
    assert call(listening, "PUT", "/pair", origin=None)[0] in (404, 501)


def test_a_code_that_is_no_code_is_refused_on_its_form(courier, listening):
    status, _, text = call(listening, "POST", "/pair", {"code": "mkp1.something"})
    assert status == 422 and 'role="alert" data-code="code-invalid"' in text
    assert courier.state() == "unpaired"


def test_unpair_takes_unpair_typed_and_deletes_the_pairing(courier, listening):
    server = Server()
    server.paired(courier)
    status, _, text = call(listening, "POST", "/unpair", {"confirm": "unpair"})
    assert status == 422 and 'data-code="unpair-not-typed"' in text and courier.state() == "paired"
    status, headers, _ = call(listening, "POST", "/unpair", {"confirm": "UNPAIR"})
    assert (status, headers["location"]) == (303, "/")
    assert courier.state() == "unpaired" and not courier.store.path.exists()


def test_a_form_from_elsewhere_or_too_big_is_refused(courier, listening):
    code = Server().code
    assert call(listening, "POST", "/pair", {"code": code}, origin="https://evil.example")[0] == 403
    assert call(listening, "POST", "/pair", {"code": code}, origin=None)[0] == 403
    cross = {"Sec-Fetch-Site": "cross-site"}
    assert call(listening, "POST", "/pair", {"code": code}, headers=cross)[0] == 403
    same = {"Sec-Fetch-Site": "same-origin"}
    assert call(listening, "POST", "/pair", {"code": code}, origin=None, headers=same)[0] == 200
    # Past 16 KB, answered before its body is read.
    import socket

    plain = ssl.create_default_context()
    plain.check_hostname, plain.verify_mode = False, ssl.CERT_NONE
    with (
        socket.create_connection(("127.0.0.1", listening.port)) as raw,
        plain.wrap_socket(raw) as s,
    ):
        s.sendall(
            b"POST /pair HTTP/1.1\r\nHost: x\r\nContent-Type: application/x-www-form-urlencoded"
            b"\r\nContent-Length: %d\r\n\r\n" % (page.BODY_LIMIT + 10)
        )
        assert s.recv(100).startswith(b"HTTP/1.1 413")
    assert courier.state() == "waiting"


def test_the_page_itself_refuses_a_form_past_16_kb(courier):
    """The listener answers 413 before it reads such a body; the page holds the limit too, for
    a body handed to it whole, before the form is read or counted against its address."""
    p = page.Page(courier)
    same = {"sec-fetch-site": "same-origin"}
    form = urlencode({"code": Server().code}).encode()
    big = form + b"&pad=" + b"x" * page.BODY_LIMIT
    assert p.handle("POST", "/pair", same, big, "10.0.0.8") == (
        413,
        {**page.HEADERS, "Content-Type": page.TEXT},
        texts.text("form-too-large", {"most": 16}).encode(),
    )
    assert courier.state() == "unpaired" and p.refused == {}
    assert p.handle("POST", "/pair", same, form, "10.0.0.8")[0] == 200


def test_its_actions_close_15_minutes_after_it_starts(courier, listening, monkeypatch):
    now = [1000.0]
    listening.page.clock = lambda: now[0]
    listening.page.opened = 1000.0
    _, _, text = call(listening, "GET", "/")
    assert "Open for 15 more minutes" in text
    now[0] += page.WINDOW_SECONDS
    status, _, text = call(listening, "GET", "/")
    assert 'action="/pair"' not in text and "restart it on its host" in text
    status, _, text = call(listening, "POST", "/pair", {"code": Server().code})
    assert status == 403 and "restart it on its host" in text and courier.state() == "unpaired"


def test_five_refused_forms_a_minute_from_one_address_make_it_wait(courier, listening):
    now = [1000.0]
    listening.page.clock = lambda: now[0]
    listening.page.opened = 1000.0
    for _ in range(page.TRIES):
        assert call(listening, "POST", "/pair", {"code": "no"})[0] == 422
    status, _, text = call(listening, "POST", "/pair", {"code": Server().code})
    assert status == 429 and "wait a minute" in text and courier.state() == "unpaired"
    now[0] += 61
    assert call(listening, "POST", "/pair", {"code": Server().code})[0] == 200
    # Another address is counted on its own, and an old one forgotten.
    p = listening.page
    p.wrong("10.0.0.9")
    now[0] += 61
    assert p.may_try("10.0.0.8") and "10.0.0.9" not in p.refused


def test_its_page_names_no_product_and_holds_no_credential(courier, listening):
    server = Server()
    texts = [call(listening, "GET", "/")[2]]
    texts.append(call(listening, "POST", "/pair", {"code": server.code})[2])
    server.call(courier, "pair", {}, with_code=True)
    server.call(courier, "unlock", {"key": b64(b"k" * 32), "make": True})
    courier.store.file("smtpPassword", "smtp.example", "hunter22", "2026-12-27T00:00:00Z", None)
    courier.last["mail"] = {"at": "2026-12-27T00:00:00+00:00", "outcome": "ok"}
    texts.append(call(listening, "GET", "/")[2])
    texts.append(call(listening, "POST", "/unpair", {"confirm": "no"})[2])
    for text in texts:
        words = re.sub(r"<[^>]+>", " ", text)
        assert "MoolaKata" not in words
        assert "hunter22" not in text and "smtp.example" not in text and "mail" not in words


def _block(css: str, start: str) -> dict[str, str]:
    body = css.split(start, 1)[1].split("}", 1)[0]
    return dict(re.findall(r"--([a-z0-9-]+):\s*([^;]+);", body))


def test_its_stylesheet_keeps_the_apps_colors_and_type():
    """S19.5.6: the page reads as the app does, dark and light; a token changed on one side
    only fails here."""
    ours = page.STYLE.read_text()
    theirs = (Path(__file__).resolve().parents[2] / "web/ui/kit/theme/tokens.css").read_text()
    dark = _block(ours, ":root {")
    light = _block(ours.split("prefers-color-scheme: light", 1)[1], ":root {")
    their_dark = _block(theirs, ":root {")
    their_light = {**their_dark, **_block(theirs, ":root[data-theme='light'] {")}
    assert dark and light
    assert dark == {k: their_dark[k] for k in dark}
    assert light == {k: their_light[k] for k in light}
    used = set(re.findall(r"var\(--([a-z0-9-]+)\)", ours))
    assert used <= set(dark), used - set(dark)


@pytest.mark.parametrize("state", ["unpaired", "waiting", "paired"])
def test_each_state_reads_as_a_title(courier, listening, state):
    server = Server()
    if state != "unpaired":
        courier.pair(server.code)
    if state == "paired":
        server.call(courier, "pair", {}, with_code=True)
    _, _, text = call(listening, "GET", "/")
    title = re.search(r"<h2>([^<]+)</h2>", text)[1]
    assert title in {"Courier is not paired", "Courier waits for its server", "Courier"}
    assert "paired · locked" in text if state == "paired" else True


def test_a_refusal_and_a_value_are_drawn_as_text_and_an_action_in_bold():
    """S17.3.11: a refusal's words and a value go to the page escaped, as text; an action named
    elsewhere is bold, as a button's name is written."""
    assert page._notice("<b>x</b>", "code-invalid") == (
        '<div class="notice bad" role="alert" data-code="code-invalid">&lt;b&gt;x&lt;/b&gt;</div>'
    )
    assert (
        page._row("<i>", "v") == '<div class="list-item"><span class="grow">&lt;i&gt;</span>v</div>'
    )
    assert "<b>Confirm</b>" in page.TOOK_NEXT and "<b>Unpair</b>" in page.TOOK_NEXT
