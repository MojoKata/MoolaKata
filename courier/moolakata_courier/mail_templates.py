"""Courier's emails (requirements S19.7.3, S19.3.5.1): every email is one of these templates, its
subject and every sentence Courier's own, filled in from the values the server sends. Each
template names its values: which keys, each one's kind and limit, and which are links. A value is
text, never HTML: it is escaped into the HTML part, so the HTML part is styled freely, being
Courier's own. Every link must be at the server's address Courier holds (`check`), so a server
that is not itself cannot send a link elsewhere.

Every subject starts with "MoolaKata · ", so the household's mail from it filters and reads at a
glance; no text or HTML part names the product (S12.11, S16.2).

The standard library only, and nothing of Courier's imported. The server holds none of it: it
knows each template by its name and a short name of its kind, and has Courier write the emails
of its mail folder while no SMTP host is set (S19.7.3.4); its tests read this module from the
checkout, to hold every email it makes to Courier's check."""

import datetime as dt
import html
import re
from collections.abc import Callable
from dataclasses import dataclass, field

PREFIX = "MoolaKata · "
# A value is one line: a line break in a subject would make a header of it.
CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
# The server's address (its public URL, S16.1): http or https, a host, a path at most.
ADDRESS = re.compile(r"https?://[^\s/?#@\\]+(/[^\s?#\\]*)?")
LINK_MOST = 2000
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class Invalid(Exception):
    """Values a template does not take: the refusal's code and words (courier/protocol.md §7)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------- the kinds of value ----------


@dataclass(frozen=True)
class Text:
    """One line of text, at most `most` characters, never null: every text value is given."""

    most: int

    def check(self, key: str, v, address: str | None):
        if not isinstance(v, str) or not v.strip():
            raise Invalid("mail-value-invalid", f"Must be text: {key} is not.")
        if len(v) > self.most:
            raise Invalid(
                "mail-value-too-long", f"Too long: {key} is at most {self.most} characters."
            )
        if CONTROL.search(v):
            raise Invalid("mail-value-invalid", f"Must be one line: {key} holds a line break.")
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
            raise Invalid("mail-value-invalid", f"Must be a link: {key} is not.")
        if len(v) > LINK_MOST:
            raise Invalid(
                "mail-value-too-long", f"Too long: {key} is at most {LINK_MOST} characters."
            )
        if CONTROL.search(v) or any(c.isspace() for c in v) or not at(v, address):
            raise Invalid(
                "mail-link-elsewhere",
                f"Must be a link at {address or 'the server address'}: {key} is not.",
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
                "mail-value-invalid",
                f"Must be a whole number from {self.lo} to {self.hi}: {key} is not.",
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
            raise Invalid(
                "mail-value-invalid", f"Must be a day such as 2026-12-28: {key} is not."
            ) from None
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
            raise Invalid("mail-value-invalid", f"Must be a list of entries: {key} is not.")
        if len(v) > self.most:
            raise Invalid("mail-value-too-long", f"Too long: {key} holds at most {self.most}.")
        return [_values(f"each entry of {key}", self.fields, one, address) for one in v]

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


def _values(what: str, kinds: dict, values, address: str | None) -> dict:
    """`values` checked against `kinds`; `what` names whose they are, as each refusal reads
    whole: "the invitation email", "each entry of alerts"."""
    if not isinstance(values, dict):
        raise Invalid(
            "mail-value-invalid", f"Must be values by their keys: the values of {what} are not."
        )
    missing = [k for k in kinds if k not in values]
    if missing:
        raise Invalid(
            "mail-value-missing",
            f"Must give every value {what} takes: {', '.join(missing)} "
            f"{'is' if len(missing) == 1 else 'are'} missing.",
        )
    extra = sorted(k for k in values if k not in kinds)
    if extra:
        raise Invalid(
            "mail-value-extra", f"Cannot take values {what} does not name: {', '.join(extra)}."
        )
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
    values: dict
    make: Callable[[dict], tuple[str, list]]


TEMPLATES: dict[str, Template] = {}


def _template(name: str, /, **values) -> Callable:
    """A template of that name, taking those values (`name` among them, the person's)."""

    def add(make: Callable[[dict], tuple[str, list]]):
        TEMPLATES[name] = Template(name, values, make)
        return make

    return add


def check(name, values, address: str | None) -> dict:
    """The values checked against the template's: Invalid for an unknown template, a missing
    or extra key, a value of another kind or over its limit, or a link not at `address`."""
    t = TEMPLATES.get(name) if isinstance(name, str) else None
    if t is None:
        raise Invalid("mail-template-unknown", f"No such email: {name!r} is not a template.")
    return _values(f"the {t.name} email", t.values, values, address)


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


# ---------- the words that recur ----------


def _hours(n: int) -> str:
    return "an hour" if n == 1 else "a day" if n == 24 else f"{n} hours"


def _days(n: int) -> str:
    return "a day" if n == 1 else "a week" if n == 7 else f"{n} days"


def _day(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


def _hello(v: dict) -> P:
    return P(f"Hello {v['name']},")


NAME = Text(100)  # a person's display name
USERNAME = Text(100)
PLACE = Text(60)  # the household's name, or the server's (S16.1)


# ---------- the templates: one for each email the server sends ----------


@_template("alert", name=NAME, title=Text(200), about=Text(500), fix=Text(60), link=Link(True))
def _alert(v):
    blocks = [_hello(v), P(f"{v['title']}\n{v['about']}")]
    if v["link"]:
        blocks += [P(f"{v['fix']}:"), Go(v["fix"], v["link"])]
    blocks.append(
        P(
            "Alerts resolve by themselves when their cause clears. Choose how they reach you "
            "in Profile."
        )
    )
    return f"Alert: {v['title']}", blocks


@_template(
    "alert-digest",
    name=NAME,
    alerts=Items(100, {"title": Text(200), "about": Text(500)}),
    more=Count(0, 100_000),
)
def _digest(v):
    n = len(v["alerts"]) + v["more"]
    lines = tuple(f"{a['title']} ({a['about']})" for a in v["alerts"])
    if v["more"]:
        lines += (f"and {v['more']} more",)
    return f"{n} new alert{'' if n == 1 else 's'}", [
        _hello(v),
        P("Opened since your last summary:"),
        Bullets(lines),
        P("See them on the Alerts screen. Choose how alerts reach you in Profile."),
    ]


def _two_step(v: dict, what: str, more: str) -> list:
    return [
        _hello(v),
        P(f"Two-step sign-in for {v['username']} on {v['server']} was just {what}. {more}"),
        P("If you did not do this, tell an admin."),
    ]


@_template("two-step-on", name=NAME, username=USERNAME, server=PLACE)
def _two_step_on(v):
    return "Two-step sign-in was turned on", _two_step(
        v, "turned on", "Each sign-in now asks for a code from your app."
    )


@_template("two-step-off", name=NAME, username=USERNAME, server=PLACE)
def _two_step_off(v):
    return "Two-step sign-in was turned off", _two_step(
        v, "turned off", "Signing in now needs only your password."
    )


@_template("two-step-off-by-admin", name=NAME, username=USERNAME, server=PLACE, by=NAME)
def _two_step_off_by_admin(v):
    return "Two-step sign-in was turned off", _two_step(
        v,
        "turned off",
        f"{v['by']}, an admin, turned it off for you. Sign in with your password, and turn it "
        "on again in Profile.",
    )


@_template("access-token", name=NAME, username=USERNAME, server=PLACE, token=Text(100), until=Day())
def _access_token(v):
    return "An access token was made", [
        _hello(v),
        P(
            f'An access token named "{v["token"]}" was just made for {v["username"]} on '
            f"{v['server']}. It lets an agent read what you can see until {_day(v['until'])}."
        ),
        P(
            "If you did not make it, revoke it in Profile › Access tokens, change your "
            "password, and tell an admin."
        ),
    ]


@_template(
    "invitation",
    name=NAME,
    by=NAME,
    household=PLACE,
    username=USERNAME,
    link=Link(),
    days=Count(1, 30),
)
def _invitation(v):
    return f"{v['by']} invited you", [
        _hello(v),
        P(
            f"{v['by']} invited you to {v['household']}'s server, where the household keeps its "
            "accounts, budgets and plans."
        ),
        P(f"Your username is {v['username']}. Choose your password here:"),
        Go("Choose Your Password", v["link"]),
        P(f"The link works once, for {_days(v['days'])}."),
    ]


@_template("reset-password", name=NAME, username=USERNAME, link=Link(), hours=Count(1, 48))
def _reset(v):
    return "Reset your password", [
        _hello(v),
        P(
            f"Someone asked to reset the password for {v['username']}. If it was you, choose "
            "a new one here:"
        ),
        Go("Choose a New Password", v["link"]),
        P(
            f"The link works once, for {_hours(v['hours'])}. If it was not you, ignore this "
            "email: your password stays as it is."
        ),
    ]


@_template("password-changed", name=NAME, username=USERNAME, revoked=Count(0, 10_000))
def _password_changed(v):
    n = v["revoked"]
    tokens = (
        f" and its {n} access tokens revoked"
        if n > 1
        else " and its access token revoked"
        if n == 1
        else ""
    )
    return "Your password was changed", [
        _hello(v),
        P(
            f"The password for {v['username']} was just changed, and every session was signed "
            f"out{tokens}. If you did not do this, ask an admin to reset your account."
        ),
    ]


@_template("email-change-confirm", name=NAME, username=USERNAME, link=Link(), hours=Count(1, 168))
def _email_change_confirm(v):
    return "Confirm your new email address", [
        _hello(v),
        P(f"To use this address for {v['username']}, open this link:"),
        Go("Confirm This Address", v["link"]),
        P(f"It works once, for {_hours(v['hours'])}. Until then your old address stays in use."),
    ]


@_template("email-changed", name=NAME, username=USERNAME, address=Text(254))
def _email_changed(v):
    return "Your email address was changed", [
        _hello(v),
        P(
            f"The email address for {v['username']} is now {v['address']}. This address no "
            "longer receives its emails."
        ),
        P("If you did not make this change, tell an admin at once."),
    ]


@_template("account-active", name=NAME, by=NAME)
def _account_active(v):
    return "Your account is active again", [
        _hello(v),
        P(f"{v['by']} made your account active again. You can sign in as before."),
    ]


@_template("signup-confirm", name=NAME, household=PLACE, link=Link(), hours=Count(1, 168))
def _signup_confirm(v):
    return "Confirm your email", [
        _hello(v),
        P(f"You asked for an account on {v['household']}'s server. Confirm this address here:"),
        Go("Confirm This Address", v["link"]),
        P(
            f"The link works once, for {_hours(v['hours'])}. An admin then approves or rejects "
            "the request, and you will get an email either way. If you did not ask, ignore "
            "this email."
        ),
    ]


@_template("signup-approved", name=NAME, by=NAME, username=USERNAME, link=Link())
def _signup_approved(v):
    return "Your account is ready", [
        _hello(v),
        P(
            f"{v['by']} approved your request. Sign in as {v['username']} with the password "
            "you chose:"
        ),
        Go("Sign In", v["link"]),
    ]


@_template("signup-declined", name=NAME, household=PLACE)
def _signup_declined(v):
    return "Your request", [
        _hello(v),
        P(f"Your request for an account on {v['household']}'s server was not approved."),
    ]


@_template("recovery-code-sign-in", name=NAME, username=USERNAME, left=Count(0, 100))
def _recovery_code(v):
    left = v["left"]
    return "A sign-in with a recovery code", [
        _hello(v),
        P(
            f"Someone signed in as {v['username']} with one of your two-step recovery codes; "
            f"{left} {'is' if left == 1 else 'are'} left. If it was you, make new codes in "
            "Profile once you have your app again. If it was not, change your password now "
            "and tell an admin."
        ),
    ]


@_template(
    "new-address-sign-in", name=NAME, username=USERNAME, address=Text(100), days=Count(1, 365)
)
def _new_address(v):
    return "A sign-in from a new address", [
        _hello(v),
        P(
            f"Someone signed in as {v['username']} from {v['address']}, an address not used "
            f"in the last {v['days']} days. If it was you, there is nothing to do. If it was "
            "not, change your password now and tell an admin."
        ),
    ]


@_template("test", server=PLACE)
def _test(v):
    return "Test email", [
        P(f"This is a test email from {v['server']}. Its emails reach you."),
    ]
