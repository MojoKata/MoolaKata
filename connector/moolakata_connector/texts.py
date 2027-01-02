"""The connector's words (requirements S18, S17.3.11): made only here, by the formatter
(messages.py, copied from agents/ at its pin, as the server's and Courier's are) from the one
message file of the server, Courier, the Connector and the browser (`messages/messages.json`:
the repository's, or the image's beside this package): its refusals, the state each Connection
reports, and what a command did. A call site names a code and its values, never words. A code
of its own whose words differ from another program's takes the prefix `connector.`, which a
call site leaves off; a refusal the server sent is said in the server's words, as they came.

A Connection's state goes to the server as its code and values (protocol §4.2), never words:
a `connection.` code of `REPORTED`, which the server says by the same entry of the file."""

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .messages import Messages, format_template, parse

PROGRAM = "connector"
PROGRAMS = ("courier", "connector")


def table_file(package: Path | None = None) -> Path:
    """The one message file: in the nearest folder above this package holding it, the
    repository's root in a checkout, /opt/connector in the image."""
    package = package or Path(__file__).resolve().parent
    for at in package.parents:
        if (at / "messages" / "messages.json").is_file():
            return at / "messages" / "messages.json"
    raise RuntimeError(f"no folder above {package} holds messages/messages.json")


def _typed(nodes) -> set[str]:
    """The types a template's words take."""
    out: set[str] = set()
    for n in nodes:
        if isinstance(n, tuple):
            if n[0] == "typed":
                out.add(n[2])
            elif n[0] == "tag":
                out |= _typed(n[2])
            elif n[0] in ("plural", "select"):
                for sub in n[2].values():
                    out |= _typed(sub)
    return out


def own(messages: dict[str, str], program: str, types) -> dict[str, str]:
    """A program's codes of the file: those with no program's prefix, and its own with the
    prefix left off; only the templates whose types it writes, so a code it cannot make words of
    is no code of its."""
    out: dict[str, str] = {}
    for code, template in messages.items():
        family, _, rest = code.partition(".")
        if family not in PROGRAMS:
            out.setdefault(code, template)
        elif family == program:
            out[rest] = template
    return {c: t for c, t in out.items() if _typed(parse(t)) <= {"number", *types}}


TABLE_FILE = table_file()
_DATA = json.loads(TABLE_FILE.read_text())

# A duration in words, exactly, in whole units largest first, each with its count, as the
# server writes one: (unit, its seconds). None is *0 seconds*.
DURATION_UNITS = (
    ("week", 604800),
    ("day", 86400),
    ("hour", 3600),
    ("minute", 60),
    ("second", 1),
)


def _duration(value: Any, style: str | None) -> str:
    """{d, duration}: a number of seconds in words, the server's way ("1 minute")."""
    if style is not None:
        raise ValueError(f"no duration style {style!r}")
    try:
        s = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"a duration is a number of seconds, not {value!r}") from None
    if not s.is_finite() or s < 0:
        raise ValueError(f"a duration is a number of seconds, not {value!r}")
    left, said = int(s), []
    for name, size in DURATION_UNITS:
        if left >= size or (name == "second" and not said):
            n, left = divmod(left, size)
            shown = format_template("{n, number}", {"n": n})
            said.append(f"{shown} {name}{'' if n == 1 else 's'}")
    return " ".join(said)


# The file's one tag: a field's message opens with its subject (S17.3.11). The one type, a
# duration.
TYPES = {"duration": _duration}
TABLE: dict[str, str] = own(_DATA["messages"], PROGRAM, TYPES)
MESSAGES = Messages(TABLE, types=TYPES, tags=_DATA["tags"])

# Every code a Connection's state is reported by (protocol §4.2), each of the `connection.`
REPORTED = frozenset({
    "connection.credentials-received", "connection.credentials-waited",
    "connection.credentials-host-changed", "connection.box-connector-other",
    "connection.box-server-other", "connection.box-older", "connection.driver-failed",
    "connection.file-refused", "connection.files-waiting", "connection.files-dropped",
    "connection.statements", "connection.statements-left-out", "connection.ofx-no-account",
    "connection.ofx-not-https", "connection.ofx-http-refused", "connection.ofx-sign-in-refused",
    "connection.ofx-second-factor-unsupported", "connection.ofx-refused",
    "connection.ofx-statement-refused", "connection.ofx-value-unsendable",
    "connection.ofx-value-not-one-line", "connection.schwab-http-refused",
    "connection.schwab-no-code", "connection.schwab-sign-in-other",
    "connection.schwab-sign-in-expired", "connection.schwab-sign-in-refused",
    "connection.schwab-token-refused", "connection.host-unresolved", "connection.host-refused",
    "connection.host-no-ipv4", "connection.host-not-reached", "connection.address-not-https",
    "connection.answer-too-slow", "connection.answer-too-large",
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
