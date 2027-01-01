"""Courier's emails (requirements S19.7.3, S19.3.5.1): every email is one of these templates, its
subject and every sentence Courier's own, filled in from the values the server sends. Each
template names its values: which keys, each one's kind and limit, and which are links. A value is
text, never HTML: it is escaped into the HTML part, so the HTML part is styled freely, being
Courier's own. Every link must be at the server's address Courier holds (`check`), so a server
that is not itself cannot send a link elsewhere.

Every subject starts with "MoolaKata · ", so the household's mail from it filters and reads at a
glance; no text or HTML part names the product (S12.11, S16.2). Every other word is a code of
Courier's message table (`texts`, S17.3.11), the template naming its code and values.

The standard library and Courier's words only. What each template takes, its kind and its
values with their kinds and limits, is `mail_schema.json` beside it, no words in it: the
server's image carries that file and none of this one, and checks every email it makes against
it (S19.7.3.4)."""

import datetime as dt
import html
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import texts

PREFIX = "MoolaKata · "
# A value is one line: a line break in a subject would make a header of it.
CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
# The server's address (its public URL, S16.1): http or https, a host, a path at most.
ADDRESS = re.compile(r"https?://[^\s/?#@\\]+(/[^\s?#\\]*)?")
LINK_MOST = 2000
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Invalid(Exception):
    """Values a template does not take: the refusal's code (courier/protocol.md §7), the code of
    its words, `reason`, and their values (S17.3.11). Its words are made by the caller from its
    message table, which this module, the standard library's only, does not read."""

    def __init__(self, code: str, reason: str, **values) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.values = values


# ---------- the kinds of value ----------


@dataclass(frozen=True)
class Text:
    """One line of text, at most `most` characters, never null: every text value is given."""

    most: int

    def check(self, key: str, v, address: str | None):
        if not isinstance(v, str) or not v.strip():
            raise Invalid("mail-value-invalid", "mail-value-not-text", key=key)
        if len(v) > self.most:
            raise Invalid("mail-value-too-long", "mail-value-too-long", key=key, most=self.most)
        if CONTROL.search(v):
            raise Invalid("mail-value-invalid", "mail-value-line-break", key=key)
        return v

    def example(self) -> str:
        return "Jane Doe"


@dataclass(frozen=True)
class Link:
    """An address at the server's own (`at`); `blank` when it may be null."""

    blank: bool = False

    def check(self, key: str, v, address: str | None):
        if v is None and self.blank:
            return None
        if not isinstance(v, str) or not v:
            raise Invalid("mail-value-invalid", "mail-value-not-link", key=key)
        if len(v) > LINK_MOST:
            raise Invalid("mail-value-too-long", "mail-value-too-long", key=key, most=LINK_MOST)
        if CONTROL.search(v) or any(c.isspace() for c in v) or not at(v, address):
            raise Invalid(
                "mail-link-elsewhere", "mail-link-elsewhere", key=key, at=address or "none"
            )
        return v

    def example(self) -> str:
        return "https://money.example.lan/ui/welcome#token"


@dataclass(frozen=True)
class Count:
    """A whole number from `lo` to `hi`."""

    lo: int
    hi: int

    def check(self, key: str, v, address: str | None):
        if isinstance(v, bool) or not isinstance(v, int) or not self.lo <= v <= self.hi:
            raise Invalid(
                "mail-value-invalid", "mail-value-not-count", key=key, least=self.lo, most=self.hi
            )
        return v

    def example(self) -> int:
        return self.lo


@dataclass(frozen=True)
class Day:
    """A day, in ISO form (`2026-12-28`), written out as Dec 28, 2026."""

    def check(self, key: str, v, address: str | None):
        try:
            # That form alone: Python reads an ISO week too (2026-W52-1), as long.
            if not isinstance(v, str) or not DAY.fullmatch(v):
                raise ValueError(v)
            dt.date.fromisoformat(v)
        except ValueError:
            raise Invalid("mail-value-invalid", "mail-value-not-day", key=key) from None
        return v

    def example(self) -> str:
        return "2026-12-28"


@dataclass(frozen=True)
class Items:
    """A list of at most `most` entries, each with the fields named."""

    most: int
    fields: dict[str, Text] = field(default_factory=dict)

    def check(self, key: str, v, address: str | None):
        if not isinstance(v, list) or not v:
            raise Invalid("mail-value-invalid", "mail-value-not-list", key=key)
        if len(v) > self.most:
            raise Invalid("mail-value-too-long", "mail-list-too-long", key=key, most=self.most)
        return [_values({"email": "", "entry": key}, self.fields, one, address) for one in v]

    def example(self) -> list[dict]:
        return [{k: f.example() for k, f in self.fields.items()}]


def at(link: str, address: str | None) -> bool:
    """Whether a link is at the server's address: the address itself, or under it."""
    if not address:
        return False
    base = address.rstrip("/")
    return link == base or link.startswith((base + "/", base + "#", base + "?"))


def address_ok(address) -> bool:
    return isinstance(address, str) and len(address) <= 500 and bool(ADDRESS.fullmatch(address))


def _values(whose: dict, kinds: dict, values, address: str | None) -> dict:
    """`values` checked against `kinds`; `whose` names whose they are, as each refusal reads
    whole: the email's (`email`), or each entry of a list (`entry`, its key; "" for none)."""
    whose = {"email": "", "entry": "none", **whose}
    if not isinstance(values, dict):
        raise Invalid("mail-value-invalid", "mail-values-not-keyed", **whose)
    missing = [k for k in kinds if k not in values]
    if missing:
        raise Invalid(
            "mail-value-missing", "mail-value-missing", keys=", ".join(missing),
            n=len(missing), **whose,
        )  # fmt: skip
    extra = sorted(k for k in values if k not in kinds)
    if extra:
        raise Invalid("mail-value-extra", "mail-value-extra", keys=", ".join(extra), **whose)
    return {k: kind.check(k, values[k], address) for k, kind in kinds.items()}


# ---------- what an email is made of ----------


@dataclass(frozen=True)
class P:
    """A paragraph, its text plain: escaped into the HTML part."""

    text: str


@dataclass(frozen=True)
class Go:
    """A link: its address alone in the text part, a button labeled in the HTML part."""

    label: str
    url: str


@dataclass(frozen=True)
class Bullets:
    lines: tuple[str, ...]


@dataclass(frozen=True)
class Template:
    name: str
    kind: str  # the short name of its kind, as Settings › Email lists it (S16.2)
    values: dict
    make: Callable[[dict], tuple[str, list]]


# The templates without their words (S19.7.3.4): each one's kind and the values it takes, which
# the server reads too, to check every email it makes. Its words use only the keys it declares.
SCHEMA_FILE = Path(__file__).with_name("mail_schema.json")
SCHEMA: dict = json.loads(SCHEMA_FILE.read_text())["templates"]


def kind_of(spec: dict):
    """A value's kind, as the schema declares it: text, a link, a count, a day or a list."""
    k = spec["kind"]
    if k == "text":
        return Text(spec["most"])
    if k == "link":
        return Link(spec.get("blank", False))
    if k == "count":
        return Count(spec["least"], spec["most"])
    if k == "day":
        return Day()
    if k == "items":
        return Items(spec["most"], {f: kind_of(s) for f, s in spec["fields"].items()})
    raise ValueError(f"no value kind {k!r}")


TEMPLATES: dict[str, Template] = {}


def _template(name: str, /) -> Callable:
    """A template of that name, its words taking the values the schema declares for it."""

    def add(make: Callable[[dict], tuple[str, list]]):
        spec = SCHEMA[name]
        values = {key: kind_of(s) for key, s in spec["values"].items()}
        TEMPLATES[name] = Template(name, spec["kind"], values, make)
        return make

    return add


def check(name, values, address: str | None) -> dict:
    """The values checked against the template's: Invalid for an unknown template, a missing
    or extra key, a value of another kind or over its limit, or a link not at `address`."""
    t = TEMPLATES.get(name) if isinstance(name, str) else None
    if t is None:
        raise Invalid("mail-template-unknown", "mail-template-unknown", name=str(name))
    return _values({"email": t.name}, t.values, values, address)


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


def render(name: str, values: dict) -> Rendered:
    """A checked template's email: its subject, and its text and HTML parts."""
    subject, blocks = TEMPLATES[name].make(values)
    return Rendered(PREFIX + subject, _text(blocks), _html(subject, blocks))


def _text(blocks: list) -> str:
    out = []
    for b in blocks:
        if isinstance(b, Go):
            out.append(b.url)
        elif isinstance(b, Bullets):
            out.append("\n".join(f"- {line}" for line in b.lines))
        else:
            out.append(b.text)
    return "\n\n".join(out) + "\n"


# The HTML part's look: Courier's own markup, every value escaped into it.
_BODY = "margin:0;padding:24px;background:#f3f4f6;"
_CARD = (
    "max-width:560px;margin:0 auto;padding:24px 28px;background:#ffffff;border-radius:8px;"
    "font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:15px;"
    "line-height:1.5;color:#1f2933;"
)
_BUTTON = (
    "display:inline-block;padding:10px 18px;background:#2f6f4f;color:#ffffff;"
    "border-radius:6px;font-weight:600;text-decoration:none;"
)
_SMALL = "font-size:13px;color:#52606d;word-break:break-all;"


def _html(subject: str, blocks: list) -> str:
    e = html.escape
    parts = []
    for b in blocks:
        if isinstance(b, Go):
            url = e(b.url, quote=True)
            parts.append(
                f'<p><a href="{url}" style="{_BUTTON}">{e(b.label)}</a></p>'
                f'<p style="{_SMALL}">Or open <a href="{url}">{e(b.url)}</a></p>'
            )
        elif isinstance(b, Bullets):
            parts.append("<ul>" + "".join(f"<li>{e(line)}</li>" for line in b.lines) + "</ul>")
        else:
            parts.append(f"<p>{e(b.text).replace(chr(10), '<br>')}</p>")
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{e(subject)}</title></head>'
        f'<body style="{_BODY}"><div style="{_CARD}">{"".join(parts)}</div></body></html>\n'
    )


# ---------- the words: Courier's table's, by their codes (S17.3.11) ----------


def _w(code: str, v: dict | None = None, **values) -> str:
    """The words of a code of Courier's table, from the email's values its template names, and
    any others given."""
    named = {n: v[n] for n in texts.MESSAGES.names(code) if n not in values} if v else {}
    return texts.text(code, {**named, **values})


def _p(code: str, v: dict) -> P:
    return P(_w(code, v))


def _hello(v: dict) -> P:
    return _p("email-hello", v)


# ---------- the templates: one for each email the server sends ----------


@_template("alert")
def _alert(v):
    blocks = [_hello(v), _p("email-alert-said", v)]
    if v["link"]:
        blocks += [_p("email-alert-fix", v), Go(v["fix"], v["link"])]
    blocks.append(_p("email-alert-reach", v))
    return _w("email-alert-subject", v), blocks


@_template("alert-digest")
def _digest(v):
    n = len(v["alerts"]) + v["more"]
    lines = tuple(_w("email-digest-alert", a) for a in v["alerts"])
    if v["more"]:
        lines += (_w("email-digest-more", v),)
    return _w("email-digest-subject", n=n), [
        _hello(v),
        _p("email-digest-opened", v),
        Bullets(lines),
        _p("email-digest-reach", v),
    ]


@_template("two-step-on")
def _two_step_on(v):
    return _w("email-two-step-on-subject"), [
        _hello(v), _p("email-two-step-on", v), _p("email-not-you-tell", v)
    ]  # fmt: skip


@_template("two-step-off")
def _two_step_off(v):
    return _w("email-two-step-off-subject"), [
        _hello(v), _p("email-two-step-off", v), _p("email-not-you-tell", v)
    ]  # fmt: skip


@_template("two-step-off-by-admin")
def _two_step_off_by_admin(v):
    return _w("email-two-step-off-subject"), [
        _hello(v), _p("email-two-step-off-by-admin", v), _p("email-not-you-tell", v)
    ]  # fmt: skip


@_template("access-token")
def _access_token(v):
    return _w("email-access-token-subject"), [
        _hello(v), _p("email-access-token", v), _p("email-access-token-not-you", v)
    ]  # fmt: skip


@_template("invitation")
def _invitation(v):
    return _w("email-invitation-subject", v), [
        _hello(v),
        _p("email-invitation", v),
        _p("email-invitation-username", v),
        Go(_w("email-invitation-go"), v["link"]),
        _p("email-invitation-works", v),
    ]


@_template("reset-password")
def _reset(v):
    return _w("email-reset-subject"), [
        _hello(v),
        _p("email-reset", v),
        Go(_w("email-reset-go"), v["link"]),
        _p("email-reset-works", v),
    ]


@_template("password-changed")
def _password_changed(v):
    return _w("email-password-changed-subject"), [_hello(v), _p("email-password-changed", v)]


@_template("email-change-confirm")
def _email_change_confirm(v):
    return _w("email-address-confirm-subject"), [
        _hello(v),
        _p("email-address-confirm", v),
        Go(_w("email-confirm-go"), v["link"]),
        _p("email-address-confirm-works", v),
    ]


@_template("email-changed")
def _email_changed(v):
    return _w("email-address-changed-subject"), [
        _hello(v), _p("email-address-changed", v), _p("email-address-changed-not-you", v)
    ]  # fmt: skip


@_template("account-active")
def _account_active(v):
    return _w("email-account-active-subject"), [_hello(v), _p("email-account-active", v)]


@_template("signup-confirm")
def _signup_confirm(v):
    return _w("email-signup-confirm-subject"), [
        _hello(v),
        _p("email-signup-confirm", v),
        Go(_w("email-confirm-go"), v["link"]),
        _p("email-signup-confirm-works", v),
    ]


@_template("signup-approved")
def _signup_approved(v):
    return _w("email-signup-approved-subject"), [
        _hello(v), _p("email-signup-approved", v), Go(_w("email-sign-in-go"), v["link"])
    ]  # fmt: skip


@_template("signup-declined")
def _signup_declined(v):
    return _w("email-signup-declined-subject"), [_hello(v), _p("email-signup-declined", v)]


@_template("recovery-code-sign-in")
def _recovery_code(v):
    return _w("email-recovery-code-subject"), [_hello(v), _p("email-recovery-code", v)]


@_template("new-address-sign-in")
def _new_address(v):
    return _w("email-new-address-subject"), [_hello(v), _p("email-new-address", v)]


@_template("test")
def _test(v):
    return _w("email-test-subject"), [_p("email-test", v)]
