"""Durations as people type them (requirements S12.13): one or more parts, each a whole number
and a unit, largest first, each unit at most once, at most 52 weeks. A unit is weeks (`w`, `wk`,
`wks`, `week`, `weeks`), days (`d`, `day`, `days`), hours (`h`, `hr`, `hrs`, `hour`, `hours`)
or minutes (`m`, `min`, `mins`, `minute`, `minutes`), in any case, singular or plural; between
a number and its unit a space or nothing, between parts spaces, a comma, *and*, or nothing:
`1d`, `90m`, `2w 3d 4h`, `2w3d`, `2 weeks, 3 days`, `1 hour and 30 minutes`, `2w 3 days`. The
browser reads them by the same rules (web/ui/kit/duration.js), both held to one list of cases
(web/ui/kit/duration-cases.json)."""

import datetime as dt
import re

# Each unit's letter, in the order a duration gives them, largest first, and its length.
UNITS = {
    "w": dt.timedelta(weeks=1),
    "d": dt.timedelta(days=1),
    "h": dt.timedelta(hours=1),
    "m": dt.timedelta(minutes=1),
}
ORDER = "wdhm"
# Every name a unit is typed by, as the browser's NAMES (S12.13).
NAMES = {
    **dict.fromkeys(("w", "wk", "wks", "week", "weeks"), "w"),
    **dict.fromkeys(("d", "day", "days"), "d"),
    **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), "h"),
    **dict.fromkeys(("m", "min", "mins", "minute", "minutes"), "m"),
}
# A part: a whole number, then its unit's name, a space between them or none.
PART = re.compile(r"(\d+)\s*([a-zA-Z]+)")
# What may come between parts: spaces, a comma, the word "and", or nothing.
BETWEEN = re.compile(r"\s*(?:,\s*)?(?:and(?![a-zA-Z])\s*)?", re.IGNORECASE)
# The longest a duration is (S12.13): a pause, the one asked for, ends on its own within a
# year (S11.7.2).
LONGEST = dt.timedelta(weeks=52)
# The bounds a refusal names, durations in seconds, said in words (S17.3.11).
TOO_SHORT = {"least": 60}
TOO_LONG = {"most": int(LONGEST.total_seconds())}


class DurationError(ValueError):
    """A duration that doesn't follow the grammar: its code and values, the browser's own codes
    for the same checks (kit/duration.js), so both say the same words (S17.3.11)."""

    def __init__(self, code: str, values: dict | None = None):
        super().__init__(code)
        self.code = code
        self.values = values or {}


def parse(text: str) -> dt.timedelta:
    s = (text or "").strip()
    if not s:
        raise DurationError("duration-required")
    total, pos, last = dt.timedelta(0), 0, -1
    while True:
        m = PART.match(s, pos)
        if not m:
            raise DurationError("duration-unread", {"part": s[pos:].strip()})
        unit = NAMES.get(m.group(2).lower())
        if unit is None:
            raise DurationError("duration-unit-unknown", {"unit": m.group(2)})
        at = ORDER.index(unit)
        if at == last:
            raise DurationError("duration-unit-twice", {"unit": m.group(2)})
        if at < last:
            raise DurationError("duration-units-out-of-order")
        last = at
        try:
            total += int(m.group(1)) * UNITS[unit]
        except OverflowError, ValueError:  # past what a timedelta, or an int, holds
            raise DurationError("duration-too-long", TOO_LONG) from None
        if m.end() == len(s):
            break
        # BETWEEN matches at worst nothing, so always.
        pos = BETWEEN.match(s, m.end()).end()  # type: ignore[union-attr]
        if pos == len(s):
            # A comma or "and" with no part after it.
            raise DurationError("duration-unread", {"part": s[m.end() :].strip()})
    if total <= dt.timedelta(0):
        raise DurationError("duration-too-short", TOO_SHORT)
    if total > LONGEST:
        raise DurationError("duration-too-long", TOO_LONG)
    return total


def format(td: dt.timedelta) -> str:
    """A duration as it would be typed, largest units first: 2w 3d 4h."""
    minutes = int(td.total_seconds() // 60)
    parts = []
    for unit, size in (("w", 7 * 24 * 60), ("d", 24 * 60), ("h", 60), ("m", 1)):
        if minutes >= size:
            parts.append(f"{minutes // size}{unit}")
            minutes %= size
    return " ".join(parts) or "0m"
