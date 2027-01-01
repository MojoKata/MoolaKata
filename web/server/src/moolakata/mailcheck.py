"""Every email checked where the code makes it (requirements S19.7.3.4), against Courier's
templates without their words: `courier/moolakata_courier/mail_schema.json`, the one file the
server's image carries of Courier's (Dockerfile). Each template is known by its name and the
short name of its kind, which Settings › Email lists each email by (S16.2); its values are
checked by their keys, each one's kind and limit, and its links at the server's own public
address, as Courier checks them when it is handed the email. One that fails is the server's own
fault: `Invalid`, with the code Courier would refuse it with (courier/protocol.md §7), one
problem each."""

import datetime as dt
import functools
import json
import re

from . import paths, words

SCHEMA_FILE = paths.ROOT / "courier" / "moolakata_courier" / "mail_schema.json"
# A value is one line: a line break in a subject would make a header of it.
CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
LINK_MOST = 2000


class Invalid(ValueError):
    """Values a template does not take: the code Courier refuses them with, and why, by its
    own code of the table and its values (S17.3.11)."""

    def __init__(self, code: str, reason: str, **values) -> None:
        super().__init__(reason)
        self.code, self.reason, self.values = code, reason, values

    @property
    def message(self) -> str:
        from . import words

        return words.text(self.reason, self.values)

    def __str__(self) -> str:
        return self.message


@functools.cache
def templates() -> dict:
    """Each template by its name: its kind's short name and the values it takes."""
    return json.loads(SCHEMA_FILE.read_text())["templates"]


def kind(template: str) -> str:
    """A template's kind, as the outbox lists it; the name itself for one no longer known."""
    t = templates().get(template)
    return t["kind"] if t else template


def at(link: str, address: str | None) -> bool:
    """Whether a link is at the server's address: the address itself, or under it."""
    if not address:
        return False
    base = address.rstrip("/")
    return link == base or link.startswith((base + "/", base + "#", base + "?"))


def _value(key: str, spec: dict, v, address: str | None):
    k = spec["kind"]
    if k == "text":
        if not isinstance(v, str) or not v.strip():
            raise Invalid("mail-value-not-text", "mail-text-invalid", key=key)
        if len(v) > spec["most"]:
            raise Invalid(
                "mail-value-too-long", "mail-text-above-maximum", key=key, most=spec["most"]
            )
        if CONTROL.search(v):
            raise Invalid("mail-value-line-break", "mail-text-line-break", key=key)
        return v
    if k == "link":
        if v is None and spec.get("blank"):
            return None
        if not isinstance(v, str) or not v:
            raise Invalid("mail-value-not-link", "mail-link-invalid", key=key)
        if len(v) > LINK_MOST:
            raise Invalid("mail-value-too-long", "mail-link-above-maximum", key=key, most=LINK_MOST)
        if CONTROL.search(v) or any(c.isspace() for c in v) or not at(v, address):
            if not address:
                raise Invalid("mail-link-elsewhere", "mail-link-address-unset", key=key)
            raise Invalid(
                "mail-link-elsewhere", "mail-link-address-other", key=key, address=address
            )
        return v
    if k == "count":
        lo, hi = spec["least"], spec["most"]
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise Invalid("mail-value-not-count", "mail-count-invalid", key=key, least=lo, most=hi)
        return v
    if k == "day":
        try:
            if not isinstance(v, str) or not DAY.fullmatch(v):
                raise ValueError(v)
            dt.date.fromisoformat(v)
        except ValueError:
            raise Invalid("mail-value-not-day", "mail-day-invalid", key=key) from None
        return v
    if k == "items":
        if not isinstance(v, list) or not v:
            raise Invalid("mail-value-not-list", "mail-entries-invalid", key=key)
        if len(v) > spec["most"]:
            raise Invalid(
                "mail-list-too-long", "mail-entries-above-maximum", key=key, most=spec["most"]
            )
        return [_values({"of": key, "entry": "yes"}, spec["fields"], e, address) for e in v]
    raise ValueError(f"no value kind {k!r}")


def _values(what: dict, specs: dict, values, address: str | None) -> dict:
    """`what`: whose values they are, an email's (`of` its template) or an entry's of a list
    (`of` its key, `entry` yes), as the refusal's words name it."""
    if not isinstance(values, dict):
        raise Invalid("mail-values-not-keyed", "mail-values-invalid", **what)
    missing = [words.entry("said-name", name=k) for k in specs if k not in values]
    if missing:
        raise Invalid("mail-value-missing", "mail-values-missing", **what, keys=missing)
    extra = [words.entry("said-name", name=k) for k in sorted(k for k in values if k not in specs)]
    if extra:
        raise Invalid("mail-value-extra", "mail-values-extra", **what, keys=extra)
    return {k: _value(k, s, values[k], address) for k, s in specs.items()}


def check(template, values, address: str | None) -> dict:
    """An email's values checked whole, as Courier checks them: Invalid for a template Courier
    does not have, a missing or extra key, a value of another kind or past its limit, or a link
    not at `address`, the server's public address."""
    t = templates().get(template) if isinstance(template, str) else None
    if t is None:
        raise Invalid("mail-template-unknown", "mail-template-unknown", template=str(template))
    return _values({"of": template, "entry": "no"}, t["values"], values, address)
