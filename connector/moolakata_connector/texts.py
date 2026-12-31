"""The connector's words (requirements S18, S17.3.11): made only here, by the formatter
(messages.py, copied from agents/ at its pin, as the server's and Courier's are) from the
connector's message table (`messages.json` beside this module): its refusals, the state each
Connection reports, its page's notices and what its commands print. A call site names a code
and its values, never words. The table holds the connector's own words only; a refusal the
server sent is said in the server's words, as they came."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from .messages import Messages

TABLE_FILE = Path(__file__).with_name("messages.json")
_DATA = json.loads(TABLE_FILE.read_text())
TABLE: dict[str, str] = _DATA["messages"]
# The one tag, as the server's: a field's message opens with its subject (S17.3.11).
MESSAGES = Messages(TABLE, tags=_DATA["tags"])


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
