"""Courier's words (requirements S19.9, S17.3.11): made only here, by the formatter
(messages.py, copied from agents/ at its pin, as the server's is) from the one message file of
the server, Courier, the Connector and the browser (`messages/messages.json`: the repository's,
or the image's beside this package). A call site names a code and its values, never words; a
refusal's answer carries the words, its values and the words in pieces (`parts`), so the server
says them as they came and a reader of either has the code to tell problems apart by.

Courier's codes are the file's with no program's prefix, a code of its own whose words differ
from another program's taking the prefix `courier.`, which a call site leaves off. A code both
make (a mail value's refusal, which the server checks first, S19.7.3.4) is one entry, its words
the same for both."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from .messages import Messages, parse

PROGRAM = "courier"
PROGRAMS = ("courier", "connector")


def table_file(package: Path | None = None) -> Path:
    """The one message file: in the nearest folder above this package holding it, the
    repository's root in a checkout, /opt/courier in the image."""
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
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date(value: Any, style: str | None) -> str:
    """{d, date}: a day in ISO form written out, as the server writes one: Dec 28, 2026."""
    if style is not None:
        raise ValueError(f"no date style {style!r}")
    d = dt.date.fromisoformat(str(value))
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


# The one tag, as the server's: a field's message opens with its subject (S17.3.11); and the one
# type, an email's day (`mail_templates`).
TYPES = {"date": _date}
TABLE: dict[str, str] = own(_DATA["messages"], PROGRAM, TYPES)
MESSAGES = Messages(TABLE, types=TYPES, tags=_DATA["tags"])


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
