"""Courier's words (requirements S19.9, S17.3.11): made only here, by the formatter
(messages.py, copied from agents/ at its pin, as the server's is) from Courier's message table
(`messages.json` beside this module). A call site names a code and its values, never words; a
refusal's answer carries the words, its values and the words in pieces (`parts`), so the server
says them as they came and a reader of either has the code to tell problems apart by.

Courier's table holds its own words only; the server's are the server's. A code both make (a
mail value's refusal, which the server checks first, S19.7.3.4) has the same words in both, a
test holding them alike."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from .messages import Messages

TABLE_FILE = Path(__file__).with_name("messages.json")
_DATA = json.loads(TABLE_FILE.read_text())
TABLE: dict[str, str] = _DATA["messages"]
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _date(value: Any, style: str | None) -> str:
    """{d, date}: a day in ISO form written out, as the server writes one: Dec 28, 2026."""
    if style is not None:
        raise ValueError(f"no date style {style!r}")
    d = dt.date.fromisoformat(str(value))
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


# The one tag, as the server's: a field's message opens with its subject (S17.3.11); and the one
# type, an email's day (`mail_templates`).
MESSAGES = Messages(TABLE, types={"date": _date}, tags=_DATA["tags"])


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
