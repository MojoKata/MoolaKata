"""The connector's words (requirements S18, S17.3.11): made only here, by the formatter
(messages.py, copied from agents/ at its pin, as the server's and Courier's are) from the
connector's message table (`messages.json` beside this module): its refusals, the state each
Connection reports, its page's words, and what its commands print and ask. A call site names a
code and its values, never words. The table holds the connector's own words only; a refusal the
server sent is said in the server's words, as they came.

A Connection's state goes to the server as its code and values (protocol §4.2), never words:
the server says it from its own table, where each code of `REPORTED` is a `connection.` code
with these words, a test holding the two alike."""

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .messages import Messages, format_template

TABLE_FILE = Path(__file__).with_name("messages.json")
_DATA = json.loads(TABLE_FILE.read_text())
TABLE: dict[str, str] = _DATA["messages"]

# A duration in words by the largest unit that counts it at least twice, as the server writes
# one: (unit, its seconds); below two minutes, in seconds.
DURATION_UNITS = (("day", 86400), ("hour", 3600), ("minute", 60))


def _duration(value: Any, style: str | None) -> str:
    """{d, duration}: a number of seconds in words, the server's way ("60 seconds")."""
    if style is not None:
        raise ValueError(f"no duration style {style!r}")
    try:
        s = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"a duration is a number of seconds, not {value!r}") from None
    if not s.is_finite() or s < 0:
        raise ValueError(f"a duration is a number of seconds, not {value!r}")
    n, unit = int(s), "second"
    for name, size in DURATION_UNITS:
        if s >= 2 * size:
            n, unit = int(s // size), name
            break
    return f"{format_template('{n, number}', {'n': n})} {unit}{'' if n == 1 else 's'}"


# The tags, as the server's: a field's message opens with its subject (S17.3.11); an action
# named elsewhere (a button) is drawn as one on the page. The one type, a duration.
MESSAGES = Messages(TABLE, types={"duration": _duration}, tags=_DATA["tags"])

# Every code a Connection's state is reported by (protocol §4.2): the server's table holds each
# as a `connection.` code (a problem's code taking the family), with the same words.
REPORTED = frozenset({
    "connection.credentials-received", "connection.credentials-waited", "credentials-host-changed",
    "box-connector-other",
    "box-server-other", "box-older", "driver-failed", "file-refused", "connection.files-waiting",
    "connection.files-dropped", "connection.statements", "connection.statements-left-out",
    "connection.ofx-no-account", "ofx-not-https",
    "ofx-http-refused", "ofx-sign-in-refused", "ofx-second-factor-unsupported", "ofx-refused",
    "ofx-statement-refused",
    "ofx-value-unsendable", "ofx-value-not-one-line", "schwab-http-refused", "schwab-no-code",
    "schwab-sign-in-other", "schwab-sign-in-expired", "schwab-sign-in-refused",
    "schwab-token-refused", "host-unresolved", "host-refused", "host-no-ipv4", "host-not-reached",
    "address-not-https", "answer-too-slow", "answer-too-large",
})  # fmt: skip


def _given(values: dict[str, Any] | None) -> dict[str, Any]:
    """The values as the formatter takes them: a number or text as it is, anything else (an
    exception's name, a None) as its text."""
    out = {}
    for k, v in (values or {}).items():
        ok = isinstance(v, (str, int, float, Decimal)) and not isinstance(v, bool)
        out[k] = v if ok else str(v)
    return out


def text(code: str, values: dict[str, Any] | None = None) -> str:
    """The words for a code and its values, as one text (an answer's, the log's, a page's)."""
    return MESSAGES.format(code, _given(values))


def parts(code: str, values: dict[str, Any] | None = None) -> list:
    """The words in pieces, each value its own (messages.py's `format_parts`)."""
    return MESSAGES.format_parts(code, _given(values))


def wire(values: dict[str, Any] | None) -> dict[str, Any]:
    """The values as an answer carries them: a number as a number, anything else as text."""
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in _given(values).items()}


class Coded(Exception):
    """A failure of the table's by its code and values, its words the table's (S17.3.11): what
    a Connection reports, or a command or the page says, by the code of the one problem it is."""

    def __init__(self, code: str, /, **values: Any) -> None:
        self.code = code
        self.values = values
        super().__init__(text(code, values))
