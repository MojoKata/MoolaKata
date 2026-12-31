"""A message's words (requirements S17.3.11): made only here, by the formatter (messages.py,
copied from agents/ at its pin) from the message table: the codes the browser refuses with
itself, which it reads too (`web/ui/kit/messages.json`), and the rest beside this module
(`messages.json`). A call site names a code and its values; the words of a problem are made
where it becomes its answer (errors.problem_body), which carries them in pieces too (`wire_parts`),
so the browser draws a refusal without loading the server's templates (S17.3.4).

The project's own types, written alike by the browser's `kit/words.js` (S12.3, S12.4):
    {a, money}               $1,234.50, a loss with its minus: −$1,234.50
    {a, money, whole}        whole dollars, half up: $1,235
    {a, money, signed}       a gain with its plus: +$1,234.50
    {a, money, signed-whole} both
    {d, date}                a calendar date: Oct 14, 2026
A screen draws an amount as one (blurred in privacy mode), so the answer carries it as data,
rounded to the cent (`wire`)."""

import datetime as dt
import functools
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import money, paths
from .messages import Messages, parse

# The browser's own codes, then the server's: one table in two files, no code in both.
TABLE_FILES = (paths.UI / "kit" / "messages.json", paths.PACKAGE / "messages.json")

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONEY_STYLES = (None, "whole", "signed", "signed-whole")


def _money(value: Any, style: str | None) -> str:
    if style not in MONEY_STYLES:
        raise ValueError(f"no money style {style!r}")
    v = money.to_cent(Decimal(str(value)))
    if style and "whole" in style:
        v = v.quantize(Decimal(1), ROUND_HALF_UP)
        shown = f"${abs(v):,.0f}"
    else:
        shown = f"${money.grouped(abs(v))}"
    sign = "−" if v < 0 else ("+" if style and "signed" in style and v > 0 else "")
    return sign + shown


def _date(value: Any, style: str | None) -> str:
    if style is not None:
        raise ValueError(f"no date style {style!r}")
    d = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


TYPES = {"money": _money, "date": _date}


def _load() -> tuple[dict[str, str], Messages]:
    table: dict[str, str] = {}
    tags: set[str] = set()
    for f in TABLE_FILES:
        data = json.loads(f.read_text())
        both = table.keys() & data["messages"].keys()
        if both:
            raise ValueError(f"{sorted(both)} in both of the table's files")
        table |= data["messages"]
        tags |= set(data.get("tags", ()))
    return table, Messages(table, types=TYPES, tags=tags)


TABLE, MESSAGES = _load()


def _given(values: dict[str, Any] | None) -> dict[str, Any]:
    """The values as the formatter takes them: a number or text as it is, anything else (a
    date, a name that is None) as its text, as the words were written before."""
    out = {}
    for k, v in (values or {}).items():
        ok = isinstance(v, (str, int, float, Decimal, dt.date)) and not isinstance(v, bool)
        out[k] = v if ok else str(v)
    return out


def text(code: str, values: dict[str, Any] | None = None) -> str:
    """The words for a code and its values, as one text (an answer's, a log's, an email's)."""
    return MESSAGES.format(code, _given(values))


def parts(code: str, values: dict[str, Any] | None = None) -> list:
    """The words in pieces, each value its own (messages.py's `format_parts`)."""
    return MESSAGES.format_parts(code, _given(values))


def known(code: str) -> bool:
    return code in TABLE


@functools.cache
def _typed(code: str) -> dict[str, tuple[str, str | None]]:
    """Each typed value's type and style in the code's template."""
    out: dict[str, tuple[str, str | None]] = {}

    def walk(nodes):
        for n in nodes:
            if not isinstance(n, tuple):
                continue
            if n[0] == "typed":
                out[n[1]] = (n[2], n[3])
            elif n[0] == "tag":
                walk(n[2])
            elif n[0] in ("plural", "select"):
                for sub in n[2].values():
                    walk(sub)

    walk(parse(TABLE[code]) if code in TABLE else [])
    return out


def wire_parts(code: str, values: dict[str, Any] | None) -> list:
    """The words in pieces as an answer carries them: a money piece with its style, so the
    browser draws it as the amount it is (S12.3)."""
    typed = _typed(code)

    def styled(pieces):
        out = []
        for p in pieces:
            if isinstance(p, dict) and "parts" in p:
                p = {**p, "parts": styled(p["parts"])}
            elif isinstance(p, dict) and p.get("type") == "money":
                p = {**p, "style": typed[p["value"]][1]}
            out.append(p)
        return out

    return styled(parts(code, values))


# The table's statements, not refusals: Activity's sentences (S10.8) and alerts' titles and
# abouts (S12.11), by their codes' first words.
STATEMENTS = ("activity-", "alert-")

# A field's message opens with its subject, the words that name the value ("Value must be less
# than 10", "Address must start with https://"), marked by this tag; away from its field (a
# toast, an info bar, a row's problem) the field's label is said in their place ("Trust address
# must start with https://"), so the label is never a suffix (S12.15.4).
SUBJECT = "subject"


def has_subject(code: str) -> bool:
    """Whether a code's template is a field's message, opening with its subject."""
    nodes = parse(TABLE[code]) if code in TABLE else []
    return bool(nodes) and isinstance(nodes[0], tuple) and nodes[0][:2] == ("tag", SUBJECT)


def sentence(label: str) -> str:
    """A label as a message's first words: its first letter a capital, the rest as written."""
    return label[:1].upper() + label[1:]


def detached_parts(code: str, values: dict[str, Any] | None, label: str) -> list:
    """A field's message in pieces as said away from its field: the label in place of its
    subject; any other message as it is."""
    pieces = wire_parts(code, values)
    if not has_subject(code):
        return pieces
    return [{"tag": SUBJECT, "parts": [sentence(label)]}, *pieces[1:]]


def joined(pieces: list) -> str:
    """Pieces as one text: a tag's words kept."""
    return "".join(
        p if isinstance(p, str) else p["text"] if "text" in p else joined(p["parts"])
        for p in pieces
    )


def detached(code: str, values: dict[str, Any] | None, label: str) -> str:
    """A field's message as one text away from its field (`detached_parts`)."""
    return joined(detached_parts(code, values, label))


def wire(code: str, values: dict[str, Any] | None) -> dict[str, Any]:
    """The values as an answer carries them beside the words: an amount rounded to the cent, a
    number as a number, a date as its ISO text, anything else as its text."""
    typed = _typed(code)
    out: dict[str, Any] = {}
    for k, v in _given(values).items():
        if typed.get(k, ("",))[0] == "money":
            out[k] = money.to_cent(Decimal(str(v)))
        elif isinstance(v, dt.date):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out
