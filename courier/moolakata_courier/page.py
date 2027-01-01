"""Courier's page (requirements S19.5.6): for a Courier installed on its own, one small HTTPS page
on its listening address, beside the server's calls at `/courier/v1/`, where an admin gives it
the pairing code Settings › Courier shows and compares the fingerprints, and where a Courier
whose server is gone is unpaired. Plain forms Courier renders, no JavaScript. Anyone who reaches
it sees its status, never a credential or a job; its actions are taken only in the first 15
minutes after Courier starts, so only someone who can restart it on its host can pair or unpair
it from here, and one address may have five forms refused a minute."""

import html
import logging
import math
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import PROTOCOL, VERSION, keys, texts

log = logging.getLogger("moolakata.courier")

WINDOW_SECONDS = 15 * 60  # its actions are open this long after it starts
TRIES = 5  # forms refused from one address in a minute
BODY_LIMIT = 16 * 1024
STYLE = Path(__file__).with_name("page.css")
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; "
        "base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",  # no-referrer would make a browser's Origin "null"
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
}
HTML = "text/html; charset=utf-8"
TEXT = "text/plain; charset=utf-8"

Answer = tuple[int, dict[str, str], bytes]


def e(text) -> str:
    return html.escape(str(text), quote=True)


class Page:
    """What the page knows besides Courier: when it opened, and the forms refused lately."""

    def __init__(self, courier, clock=time.monotonic) -> None:
        self.courier = courier
        self.clock = clock
        self.opened = clock()
        self.refused: dict[str, list[float]] = {}  # by address: when, for a minute
        self._lock = threading.Lock()

    # ---------- its guards ----------

    def window(self) -> float:
        """Seconds its actions stay open; 0 once they closed."""
        return max(0.0, WINDOW_SECONDS - (self.clock() - self.opened))

    def may_try(self, address: str) -> bool:
        """Five refused forms a minute from one address: only to bound the work and the log a
        flood makes."""
        with self._lock:
            now = self.clock()
            for a in [a for a, ts in self.refused.items() if ts[-1] < now - 60]:
                del self.refused[a]
            recent = [t for t in self.refused.pop(address, []) if t >= now - 60]
            if recent:
                self.refused[address] = recent
            return len(recent) < TRIES

    def wrong(self, address: str) -> None:
        with self._lock:
            self.refused.setdefault(address, []).append(self.clock())

    # ---------- the calls ----------

    def handle(self, method: str, path: str, headers: dict, body: bytes, peer: str) -> Answer:
        """One request for the page; `headers` in lower case."""
        path = urlsplit(path).path
        if method in ("GET", "HEAD"):
            if path == "/style.css":
                return self._send(200, STYLE.read_bytes(), "text/css; charset=utf-8")
            if path == "/":
                return self.home()
            return self._said(404, "page-not-here")
        if method != "POST" or path not in ("/pair", "/unpair"):
            return self._said(404, "page-not-here")
        if not _same_origin(headers):
            return self._said(403, "form-elsewhere")
        if len(body) > BODY_LIMIT:
            return self._said(413, "form-too-large", most=BODY_LIMIT // 1024)
        form = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}
        if not self.may_try(peer):
            return self.home("forms-refused-lately", 429)
        if not self.window():
            self.wrong(peer)
            return self.home(CLOSED, 403)
        if path == "/pair":
            return self.post_pair(form, peer)
        return self.post_unpair(form, peer)

    def post_pair(self, form: dict, peer: str) -> Answer:
        try:
            shown = self.courier.pair(form.get("code", ""))
        except ValueError:
            self.wrong(peer)
            return self.home("code-invalid", 422)
        log.info("took a pairing code on its page, from %s", peer)
        return self.page(
            texts.text("said-page-took"),
            texts.text("said-page-took-about"),
            f'<div class="fingerprint">{e(shown)}</div><p class="small">'
            f'{shown_html("said-page-took-next")}</p><a class="btn primary wide" href="/">'
            f"{e(texts.text('said-page-done'))}</a>",
        )

    def post_unpair(self, form: dict, peer: str) -> Answer:
        if form.get("confirm", "").strip() != "UNPAIR":
            self.wrong(peer)
            return self.home("unpair-not-typed", 422)
        self.courier.unpair()
        log.info("unpaired on its page, from %s", peer)
        return self._send(303, b"", TEXT, {"Location": "/"})

    # ---------- rendering ----------

    def home(self, refused: str | None = None, status: int = 200) -> Answer:
        """The page, with a form's refusal above it by its code."""
        c = self.courier
        state = c.state()
        p = c.pairing
        title, sub = (texts.text(code) for code in TITLES[state])
        rows = [_row("said-page-state", _pill(state, c.store.open))]
        if p is not None:
            rows.append(
                _row(
                    "said-page-this-courier",
                    f'<span class="mono small">{e(keys.short(p.fingerprint))}</span>',
                )
            )
        if p is not None and p.server_fp:
            rows.append(
                _row(
                    "said-page-its-server",
                    f'<span class="mono small">{e(keys.short(p.server_fp))}</span>',
                )
            )
        version = texts.text("said-page-version-is", {"version": VERSION, "protocol": PROTOCOL})
        rows.append(_row("said-page-version", e(version)))
        notice = _notice(texts.text(refused)) if refused else ""
        return self.page(title, sub, notice + "".join(rows) + self._actions(state), status)

    def _actions(self, state: str) -> str:
        left = self.window()
        if not left:
            return f'<p class="small dim">{e(texts.text(CLOSED))}</p>'
        until = texts.text("page-open-for", {"minutes": math.ceil(left / 60)})
        said = {code.removeprefix("said-page-"): e(texts.text(code)) for code in PAGE_WORDS}
        # The placeholder is the code's form (mkc1.…), no words (S12.15.4).
        pair = (
            '<form method="post" action="/pair"><label class="field">'
            f'<span>{said["code-label"]}</span><input class="in" name="code" '
            'placeholder="mkc1.…" autocomplete="off" spellcheck="false" required>'
            f'<small>{said["code-hint"]}</small></label><div class="row"><span '
            f'class="spacer"></span><button class="btn primary">{said["pair"]}</button></div>'
            "</form>"
        )
        unpair = (
            '<form method="post" action="/unpair"><label class="field">'
            f'<span>{said["confirm-label"]}</span><input class="in" name="confirm" '
            f'autocomplete="off" required><small>{said["confirm-hint"]}</small></label><div '
            'class="row"><span class="spacer"></span><button class="btn danger">'
            f"{said['unpair']}</button></div></form>"
        )
        forms = pair if state == "unpaired" else pair + unpair
        return f'{forms}<p class="small dim">{e(until)}</p>'

    def page(self, title: str, sub: str, body: str, status: int = 200) -> Answer:
        text = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · Courier</title><link rel="stylesheet" href="/style.css">
</head><body><main class="auth"><div class="card">
<div class="acct-row"><div class="logo">C</div><div><b class="brand">Courier</b>
<div class="small dim">{e(VERSION)}</div></div></div>
<h2>{e(title)}</h2>{f'<p class="small dim">{e(sub)}</p>' if sub else ""}{body}
</div></main></body></html>
"""
        return self._send(status, text.encode(), HTML)

    def _send(self, status: int, body: bytes, kind: str, extra: dict | None = None) -> Answer:
        return status, {**HEADERS, "Content-Type": kind, **(extra or {})}, body

    def _said(self, status: int, code: str, **values) -> Answer:
        """A refusal of a request that is no form of the page, as plain text."""
        return self._send(status, texts.text(code, values).encode(), TEXT)


# Why its actions are not open, by its code: told on the page, and as a form's refusal.
CLOSED = "page-closed"
# The page's title and the line under it, by Courier's state, as codes of its table.
TITLES = {
    "unpaired": ("said-page-unpaired", "said-page-unpaired-about"),
    "waiting": ("said-page-waiting", "said-page-waiting-about"),
    "paired": ("said-page-paired", "said-page-paired-about"),
}
# The forms' words, by their codes of the table.
PAGE_WORDS = ("said-page-code-label", "said-page-code-hint", "said-page-pair",
              "said-page-confirm-label", "said-page-confirm-hint", "said-page-unpair")  # fmt: skip


def shown_html(code: str, values: dict | None = None) -> str:
    """Words of the table as the page's markup: each piece escaped, the name of an action
    elsewhere (`<action>`) in bold, as a button's name is written."""

    def drawn(pieces) -> str:
        out = []
        for p in pieces:
            if isinstance(p, str):
                out.append(e(p))
            elif "tag" in p:
                out.append(f"<b>{drawn(p['parts'])}</b>")
            else:
                out.append(e(p["text"]))
        return "".join(out)

    return drawn(texts.parts(code, values))


def _same_origin(headers: dict) -> bool:
    """A form posted from this page: what the browser says of where it came from, else its
    Origin against the address it asked."""
    site = headers.get("sec-fetch-site")
    if site is not None:
        return site == "same-origin"
    origin = headers.get("origin") or ""
    return bool(origin) and urlsplit(origin).netloc == (headers.get("host") or "")


def _row(label: str, value: str) -> str:
    """A row of the status: its label, by its code of the table, and its value's markup."""
    return f'<div class="list-item"><span class="grow">{e(texts.text(label))}</span>{value}</div>'


def _pill(state: str, unlocked: bool) -> str:
    shown = "unlocked" if state == "paired" and unlocked else state
    words = e(texts.text("said-page-pill", {"state": shown}))
    look = {"unlocked": " ok", "paired": " warn"}.get(shown, "")
    return f'<span class="pill{look}">{words}</span>'


def _notice(message: str | None) -> str:
    return f'<div class="notice bad" role="alert">{e(message)}</div>' if message else ""
