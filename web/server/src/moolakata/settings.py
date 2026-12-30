"""Settings (requirements S16): what admins change at run time, stored in the database. Each
setting is declared once here with its section, default and check; values are JSON. There is
no cache: a change applies to the very next read (R3.7)."""

import datetime as dt
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from . import duration, ids, palette
from .errors import FieldError, Problem
from .store import scoping
from .store.entities.core import Setting
from .store.sortings import ordered


class Invalid(ValueError):
    """A value a check refuses: what it must be (the problem's detail), the words at its
    field, `Must be …` unless they are given, and the code of its problem (S13.8.3)."""

    CODES = ("invalid-setting", "setting-required", "setting-too-small", "setting-too-large",
             "setting-too-long", "setting-not-in-steps")  # fmt: skip

    def __init__(self, must: str, words: str | None = None, code: str = "invalid-setting"):
        super().__init__(must)
        self.words = words or f"Must be {must}."
        self.code = code


def _int(lo: int, hi: int) -> Callable[[Any], int]:
    def check(v: Any) -> int:
        # A blank is refused, never read as the default (R3.11).
        if v is None or (isinstance(v, str) and not v.strip()):
            raise Invalid("cannot be empty", "This field is required.", "setting-required")
        if isinstance(v, bool) or not isinstance(v, int):
            raise Invalid("a whole number")
        # Out of range is worded as the field marks it while typed (*At least 3.*).
        if v < lo:
            raise Invalid(f"between {lo} and {hi}", f"At least {lo}.", "setting-too-small")
        if v > hi:
            raise Invalid(f"between {lo} and {hi}", f"At most {hi}.", "setting-too-large")
        return v

    return check


def _minutes(lo: int, hi: int, step: int = 1) -> Callable[[Any], int]:
    """A length of time (S12.13), held in whole minutes: typed and shown as a duration, so its
    range's ends, and the steps it is taken in, are named as durations (*At most 1w.*)."""

    def check(v: Any) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise Invalid("a duration in whole minutes")
        if v < lo:
            least = duration.format(dt.timedelta(minutes=lo))
            raise Invalid(f"at least {least}", f"At least {least}.", "setting-too-small")
        if v > hi:
            most = duration.format(dt.timedelta(minutes=hi))
            raise Invalid(f"at most {most}", f"At most {most}.", "setting-too-large")
        if v % step:
            each = duration.format(dt.timedelta(minutes=step))
            each_words = f"Must be in steps of {each}."
            raise Invalid(f"in steps of {each}", each_words, "setting-not-in-steps")
        return v

    return check


def _bool(v: Any) -> bool:
    if not isinstance(v, bool):
        raise Invalid("on or off")
    return v


def _text(max_len: int, allow_empty: bool = False) -> Callable[[Any], str]:
    def check(v: Any) -> str:
        if not isinstance(v, str):
            raise Invalid("text")
        v = v.strip()
        if not v and not allow_empty:
            raise Invalid("cannot be empty", "This field is required.", "setting-required")
        if len(v) > max_len:
            raise Invalid(f"at most {max_len} characters", code="setting-too-long")
        return v

    return check


def _time(v: Any) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise Invalid("a time of day as HH:MM")
    return v


def _zone(v: Any) -> str:
    try:
        ZoneInfo(v)
    except ZoneInfoNotFoundError, ValueError, TypeError:
        raise Invalid("a time zone name, such as America/New_York") from None
    return v


# Only IPv4 is reached (S13.5): a host typed as an IPv6 address is refused at Save, never left
# to fail at its first call.
NO_IPV6 = "Must be a host name or an IPv4 address: IPv6 is not supported."


def _url(v: Any) -> str | None:
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not re.fullmatch(r"https?://[^\s/]+(/[^\s]*)?", v):
        raise Invalid("an address such as https://money.example.lan")
    if re.match(r"https?://(?:[^/@]*@)?\[", v):
        raise Invalid("an address with a host name or an IPv4 address", NO_IPV6)
    return v.rstrip("/")


def _link_url(v: Any) -> str | None:
    """A link address (S11.2): https, a host, no query or fragment."""
    out = _url(v)
    if out is not None and (not out.startswith("https://") or "?" in out or "#" in out):
        raise Invalid("an https address with no query, such as https://money.example.lan")
    return out


def _domains(v: Any) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(d, str) for d in v):
        raise Invalid("a list of email domains")
    out = []
    for d in v:
        d = d.strip().lower().lstrip("@")
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", d):
            raise Invalid(
                f"{d!r} is not an email domain", f"Must be email domains: {d!r} is not one."
            )
        out.append(d)
    return out


def _ranges(v: Any) -> list[str]:
    """Address ranges, one per entry (S16.14): CIDR or a single address; empty allows any."""
    import ipaddress

    if not isinstance(v, list) or not all(isinstance(r, str) for r in v):
        raise Invalid("a list of address ranges")
    out = []
    for r in v:
        r = r.strip()
        if not r:
            continue
        try:
            out.append(str(ipaddress.ip_network(r, strict=False)))
        except ValueError:
            raise Invalid(
                f"{r!r} is not an address or a range such as 192.168.1.0/24",
                f"Must be addresses or ranges such as 192.168.1.0/24: {r!r} is not one.",
            ) from None
    return out


def _host(v: Any) -> str | None:
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9.:\[\]-]{1,253}", v.strip()):
        raise Invalid("a host name or address, such as smtp.example.com")
    if ":" in v or "[" in v or "]" in v:
        raise Invalid("a host name or an IPv4 address", NO_IPV6)
    return v.strip().lower()


def _choice(*options: str) -> Callable[[Any], str]:
    def check(v: Any) -> str:
        if v not in options:
            raise Invalid("one of " + ", ".join(options))
        return v

    return check


def _optional_int(lo: int, hi: int) -> Callable[[Any], int | None]:
    def check(v: Any) -> int | None:
        if isinstance(v, str):  # none is null here, never text
            raise Invalid("a whole number")
        return None if v is None else _int(lo, hi)(v)

    return check


def _optional_text(max_len: int) -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if v in (None, ""):
            return None
        return _text(max_len)(v)

    return check


def _address(v: Any) -> str | None:
    """An email address, with a name if wanted: `Doe Household <money@example.com>`."""
    if v in (None, ""):
        return None
    if not isinstance(v, str) or not re.fullmatch(
        r"([^<>@\n]+<[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+>|[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+)", v.strip()
    ):
        raise Invalid("an email address, such as Doe Household <money@example.com>")
    return v.strip()


# An image avatar, a user's (S12.2.16) or the household's (S16.1): a PNG, JPEG or WebP image of
# up to 192 KB, kept as a base64 data URL of up to 256 KB (four characters to three bytes), one
# bound for both, so what one server keeps its peers keep too (S11.3). Either refused says so in
# the same words, naming the size of image a person picks.
AVATAR_IMAGE = re.compile(r"data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+")
AVATAR_MAX = 256 * 1024
AVATAR_MUST = "a PNG, JPEG or WebP image of up to 192 KB"
AVATAR_REFUSED = f"Must be {AVATAR_MUST}."


# The household's avatar is on a color of the palette, kept as its key (S12.8.1, S16.1.1); a
# new server's is on green.
AVATAR_COLOR = "c5"


def avatar(v: Any) -> dict:
    """The household's avatar: initials with a color, or an image. A linked server's is
    checked the same way before it is kept (link-protocol.md §4.2), since it is always shown as
    the source sets it (S12.10.3.1). Its color never stops a link (S12.8.1.4): any key the
    source set is folded onto this server's palette, and anything else is green."""
    if not isinstance(v, dict) or v.get("kind") not in ("initials", "image"):
        raise Invalid("initials or an image")
    if v["kind"] == "initials":
        initials = v.get("initials", "")
        initials = initials.strip() if isinstance(initials, str) else ""
        if not 1 <= len(initials) <= 3:
            raise Invalid("one to three letters")
        sent = v.get("color", AVATAR_COLOR)
        color = palette.folded(sent) or AVATAR_COLOR
        return {"kind": "initials", "initials": initials, "color": color}
    image = v.get("image")
    if not isinstance(image, str) or not AVATAR_IMAGE.fullmatch(image) or len(image) > AVATAR_MAX:
        raise Invalid(AVATAR_MUST, AVATAR_REFUSED)
    return {"kind": "image", "image": image}


def household_avatar(v: Any) -> dict:
    """The household's avatar as an admin saves it (S16.1.1): its color one of the palette's
    own keys. The color is checked before the letters, so a refusal of both is said at the
    color first."""
    if (
        isinstance(v, dict)
        and v.get("kind") == "initials"
        and v.get("color", AVATAR_COLOR) not in palette.KEYS
    ):
        raise Invalid("one of the palette's colors")
    return avatar(v)


@dataclass(frozen=True)
class Definition:
    key: str
    section: str
    default: Any
    check: Callable[[Any], Any]
    # State the server keeps for itself, written only by its own routes and tasks: never a
    # setting an admin's save writes, nor one Settings shows.
    internal: bool = False


DEFINITIONS: dict[str, Definition] = {}


# Run only at import, declaring each setting, so a mutation can't change it in force; what
# it builds is tested (test_settings.py, its test of every setting's key and section).
# pragma: no mutate start
def _d(
    key: str, section: str, default: Any, check: Callable[[Any], Any], internal: bool = False
) -> None:
    DEFINITIONS[key] = Definition(key, section, default, check, internal)
    # pragma: no mutate end


HOUR, DAY, WEEK = 60, 24 * 60, 7 * 24 * 60  # in minutes, as the timings are kept
FILE_MAX_MB = 100  # the largest statement or document Settings allow (S16.8, S16.10)

# General (S16.1)

_d("serverName", "general", "moolakata", _text(60))
_d("householdName", "general", "Our household", _text(60))
_d(
    "householdAvatar",
    "general",
    {"kind": "initials", "initials": "MK", "color": AVATAR_COLOR},
    household_avatar,
)
_d("publicUrl", "general", None, _url)
# Email (S16.2): until a host is set, emails are written to the mail folder
_d("smtpHost", "email", None, _host)
_d("smtpPort", "email", 587, _int(1, 65535))
_d("smtpSecurity", "email", "starttls", _choice("starttls", "tls", "none"))
_d("smtpUsername", "email", None, _optional_text(200))
_d("smtpFrom", "email", None, _address)
# The most emails a day, which can only lower Courier's own cap of 200 (S16.2, S19.3.5.1)
_d("mailDailyMost", "email", 200, _int(1, 200))
# Sign-in and sessions (S16.3, S13.7.1)
# The timings, here and below, are in minutes, typed as durations (S12.13); the longest
# session is the longest a duration is, 52 weeks.
_d("sessionIdleMinutes", "sessions", 8 * HOUR, _minutes(HOUR, WEEK))
_d("sessionAbsoluteMinutes", "sessions", 30 * DAY, _minutes(DAY, 52 * WEEK))
_d("lockoutFailures", "sessions", 10, _int(3, 100))
_d("lockoutMinutes", "sessions", 15, _minutes(1, DAY))
# Sign-up (S16.4)
_d("signupEnabled", "signup", False, _bool)
_d("signupDomains", "signup", [], _domains)
# Passwords (S16.5)
_d("passwordMinLength", "passwords", 12, _int(8, 128))
# Prices (S16.6): the sources themselves are records of their own
_d("priceRefreshTime", "prices", "18:00", _time)
_d("priceRefreshZone", "prices", "America/New_York", _zone)
# How often the Watchlist's instruments are quoted through the day (S4.4), in 15-minute steps
_d("watchlistQuoteMinutes", "prices", 2 * HOUR, _minutes(15, DAY, 15))
# Bitcoin (S16.7, S1.6.2): where self-custody wallets are read; a node's password is a secret
# "stub" is dev mode's made-up history (S17.7), refused elsewhere (ui/settings.py).
_d("bitcoinSource", "bitcoin", "esplora", _choice("esplora", "electrum", "bitcoinNode", "stub"))
_d("bitcoinEsploraUrl", "bitcoin", "https://mempool.space/api", _url)
_d("bitcoinNodeHost", "bitcoin", None, _host)
_d("bitcoinNodePort", "bitcoin", 50002, _int(1, 65535))
_d("bitcoinNodeTls", "bitcoin", True, _bool)
_d("bitcoinRpcUser", "bitcoin", None, _optional_text(200))
# An Electrum server's certificate, trusted on first use (S1.6.2.4): its SHA-256, and another
# one it has since presented, waiting for an admin to confirm with its own route
_d("bitcoinNodeCert", "bitcoin", None, _optional_text(64), internal=True)
_d("bitcoinNodeCertOffered", "bitcoin", None, _optional_text(64), internal=True)
# Linked servers (S16.9, S11): the address peers reach this server's /link at (the public URL
# when not set), and how long an unlocked linked copy may go unused (S11.9.4)
_d("linkAddress", "links", None, _link_url)
_d("linkReleaseMinutes", "links", HOUR, _minutes(5, DAY))
# Download the releases linked servers need (S11.10.2.1): Courier fetches from GitHub the
# published release a linked copy's source runs, when none here draws it.
_d("linkDownloads", "links", True, _bool)
# The connector (S16.18, S18.4.1): the address the connector reaches this server at, which a
# pairing code carries (the public URL when not set); never the link address, which may lead to
# a proxy that passes only /link.
_d("connectorAddress", "connector", None, _link_url)
# Courier (S19.9, S19.5.1): the address the server reaches Courier at, on the network the two
# share alone; empty, the compose files' https://courier:37376.
_d("courierAddress", "courier", None, _link_url)
# Network (S16.14): the address ranges allowed to reach each path; empty allows any. /mcp
# follows the app's; the connector's defaults to the LAN and the overlay (Tailscale's range)
# so a connector on a laptop away from home needs an admin to widen it.
LAN_AND_OVERLAY = [
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",
    "::1/128",
    "fc00::/7",
]
_d("networkAppRanges", "network", [], _ranges)
_d("networkLinkRanges", "network", [], _ranges)
_d("networkConnectorRanges", "network", LAN_AND_OVERLAY, _ranges)
# Imports (S16.8)
_d("importMaxMb", "imports", 25, _int(1, FILE_MAX_MB))
# Statements (PDFs and photos) read on the server, in the document reader's worker (S1.3.3)
_d("readStatements", "imports", True, _bool)
# Documents (S16.10, S9.1); the largest a document may be set to, which a linked server's
# document files are bounded by too (S13.7.6)
_d("documentMaxMb", "documents", 25, _int(1, FILE_MAX_MB))
_d("readReceipts", "documents", True, _bool)
_d("receiptReadJobs", "documents", 1, _int(1, 4))
# Storage (S16.17, S14.10): how long statements' files are kept; none: for ever
_d("keepStatementsYears", "storage", None, _optional_int(1, 100))
# Backups (S16.12, S14.6)
_d("backupTime", "backups", "02:30", _time)
# Days of backups kept: at least 3, so one bad copy is never the only one
_d("backupCopies", "backups", 14, _int(3, 365))
# Alerts (S16.16, S12.11): how long a source may fail first, and the daily summary's time
_d("alertSourceMinutes", "alerts", 2 * DAY, _minutes(HOUR, 2 * WEEK))
_d("alertSummaryTime", "alerts", "07:00", _time)
# Key storage (S15.8.2): remind admins of the key's age; 0 is off
_d("keyReminderMonths", "keys", 12, _int(0, 120))


def coerce(key: str, value: Any) -> Any:
    d = DEFINITIONS.get(key)
    if d is None:
        raise Problem(
            422,
            "unknown-setting",
            f"There is no setting {key!r}.",
            [FieldError(key, "unknown-setting", "There is no such setting.")],
        )
    try:
        return d.check(value)
    except Invalid as e:
        raise Problem(
            422,
            e.code,
            f"{key}: {e}",
            [FieldError(key, e.code, e.words)],
        ) from None


def row_of(s: Session, key: str) -> Setting | None:
    """The key's live row, or None while it stands at its default."""
    return s.scalars(select(Setting).where(Setting.key == key, Setting.deleted == false())).first()


def get(s: Session, key: str) -> Any:
    """A setting's value, as the server reads it for whoever's request it serves (Settings are
    admin data, schema.md §7.1)."""
    value = s.scalars(
        scoping.unscoped(
            select(Setting.value).where(Setting.key == key, Setting.deleted == false()),
            "a setting's value, for the server",
        )
    ).first()
    return DEFINITIONS[key].default if value is None else json.loads(value)


def section(s: Session, name: str) -> dict[str, Any]:
    keys = [k for k, d in DEFINITIONS.items() if d.section == name]
    rows = dict(
        s.execute(
            scoping.unscoped(
                ordered(
                    select(Setting.key, Setting.value).where(
                        Setting.key.in_(keys), Setting.deleted == false()
                    ),
                    "default",
                    model=Setting,
                ),
                "a section's settings, for the server",
            )
        ).all()
    )
    return {k: json.loads(rows[k]) if k in rows else DEFINITIONS[k].default for k in keys}


def saved(s: Session, key: str) -> bool:
    """Whether an admin has saved the setting, rather than it standing at its default."""
    return (
        s.scalars(
            scoping.unscoped(
                select(Setting.id).where(Setting.key == key, Setting.deleted == false()),
                "whether a setting is saved, for the server",
            )
        ).first()
        is not None
    )


def put(s: Session, key: str, value: Any, by: str) -> Any:
    value = coerce(key, value)
    row = row_of(s, key)
    text = json.dumps(value, sort_keys=True)
    if row is None:
        s.add(Setting(id=ids.new_id("Setng"), key=key, value=text, updatedById=by))
    else:
        row.value = text
        row.updatedById = by
    return value


def span(s: Session, key: str) -> dt.timedelta:
    """A timing's length: the setting holds it in minutes."""
    return dt.timedelta(minutes=get(s, key))


def time_of(s: Session, key: str) -> dt.time:
    hh, mm = get(s, key).split(":")
    return dt.time(int(hh), int(mm))
