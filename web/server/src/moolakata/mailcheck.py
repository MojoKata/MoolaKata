"""Every email checked where the code makes it (requirements S19.7.3.4), against Courier's
templates without their words: `courier/moolakata_courier/mail_schema.json`, the one file the
server's image carries of Courier's (Dockerfile). Each template is known by its name and the
short name of its kind, which Settings › Email lists each email by (S16.2); its values are
checked by their keys, each one's kind and limit, and its links at the server's own public
address, as Courier checks them when it is handed the email. One that fails is the server's own
fault: `Invalid`, with the code Courier would refuse it with (courier/protocol.md §7)."""

import datetime as dt
import functools
import json
import re

from . import paths

SCHEMA_FILE = paths.ROOT / "courier" / "moolakata_courier" / "mail_schema.json"
# A value is one line: a line break in a subject would make a header of it.
CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
LINK_MOST = 2000


class Invalid(ValueError):
    """Values a template does not take: the code Courier refuses them with, and why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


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
            raise Invalid("mail-value-invalid", f"Must be text: {key} is not.")
        if len(v) > spec["most"]:
            raise Invalid(
                "mail-value-too-long", f"Too long: {key} is at most {spec['most']} characters."
            )
        if CONTROL.search(v):
            raise Invalid("mail-value-invalid", f"Must be one line: {key} holds a line break.")
        return v
    if k == "link":
        if v is None and spec.get("blank"):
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
    if k == "count":
        lo, hi = spec["least"], spec["most"]
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise Invalid(
                "mail-value-invalid", f"Must be a whole number from {lo} to {hi}: {key} is not."
            )
        return v
    if k == "day":
        try:
            if not isinstance(v, str) or not DAY.fullmatch(v):
                raise ValueError(v)
            dt.date.fromisoformat(v)
        except ValueError:
            raise Invalid(
                "mail-value-invalid", f"Must be a day such as 2026-12-28: {key} is not."
            ) from None
        return v
    if k == "items":
        if not isinstance(v, list) or not v:
            raise Invalid("mail-value-invalid", f"Must be a list of entries: {key} is not.")
        if len(v) > spec["most"]:
            raise Invalid("mail-value-too-long", f"Too long: {key} holds at most {spec['most']}.")
        return [_values(f"each entry of {key}", spec["fields"], e, address) for e in v]
    raise ValueError(f"no value kind {k!r}")


def _values(what: str, specs: dict, values, address: str | None) -> dict:
    if not isinstance(values, dict):
        raise Invalid(
            "mail-value-invalid", f"Must be values by their keys: the values of {what} are not."
        )
    missing = [k for k in specs if k not in values]
    if missing:
        raise Invalid(
            "mail-value-missing",
            f"Must give every value {what} takes: {', '.join(missing)} "
            f"{'is' if len(missing) == 1 else 'are'} missing.",
        )
    extra = sorted(k for k in values if k not in specs)
    if extra:
        raise Invalid(
            "mail-value-extra", f"Cannot take values {what} does not name: {', '.join(extra)}."
        )
    return {k: _value(k, s, values[k], address) for k, s in specs.items()}


def check(template, values, address: str | None) -> dict:
    """An email's values checked whole, as Courier checks them: Invalid for a template Courier
    does not have, a missing or extra key, a value of another kind or past its limit, or a link
    not at `address`, the server's public address."""
    t = templates().get(template) if isinstance(template, str) else None
    if t is None:
        raise Invalid("mail-template-unknown", f"No such email: {template!r} is not a template.")
    return _values(f"the {template} email", t["values"], values, address)
