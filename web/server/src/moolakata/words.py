"""A message's words (requirements S17.3.11): made only here, by the formatter (messages.py,
copied from agents/ at its pin) from the message table, one file for the server, Courier, the
Connector and the browser (`messages/messages.json` at the repository's root, and the image's):
the server's codes are those with no program's prefix. A call site names a code and its values;
the words of a problem are made where it becomes its answer (errors.problem_body), which carries
them in pieces too (`wire_parts`), so the browser draws a refusal without loading the server's
templates (S17.3.4): it loads only the codes it names itself (`web/ui/kit/messages.json`, made
from the file by `web/dev.sh codegen`).

The project's own types, written alike by the browser's `kit/words.js` (S12.3, S12.4):
    {a, money}               $1,234.50, a loss with its minus: −$1,234.50
    {a, money, whole}        whole dollars, half up: $1,235
    {a, money, signed}       a gain with its plus: +$1,234.50
    {a, money, signed-whole} both
    {d, date}                a calendar date: Oct 14, 2026
    {d, date, month}         its month: Oct 2026
    {d, date, day}           its day, no year: Oct 14
    {l, list}                entries, each a code and its values, joined: a, b and c
    {l, list, semicolon}     joined by semicolons: a; b; c
    {s, duration}            a length of time, given in seconds, in words by its largest unit
                             that counts it at least twice: 45 seconds, 15 minutes, 2 hours,
                             3 days (`DURATION_UNITS`), the rest dropped
    {s, duration, typed}     as it would be typed (S12.13): 1w 2d
    {p, percent}             a fraction as a whole percent, half to even: 0.405 is 40%
    {p, percent, ::.#}       at a number skeleton's places, rounded as {n, number} rounds:
                             at most one, 0.1255 is 12.6%; {p, percent, ::.00} exactly two
A reason a message gives as a value of its own (why a fetch failed, why a host is refused) is a
list of one entry, `{why, list}`, so its words are the table's too (S17.3.11).
A screen draws an amount as one (blurred in privacy mode), so the answer carries it as data,
rounded to the cent (`wire`), and a list's entries each in their pieces."""

import datetime as dt
import functools
import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import duration, money, paths
from .messages import MessageError, Messages, format_template, parse

# The one message file of the four programs (S17.3.11).
TABLE_FILE = paths.ROOT / "messages" / "messages.json"
# A code only one program says, in other words than another's code of that name, takes that
# program's prefix; the server's codes take none.
PROGRAMS = ("courier", "connector")

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONEY_STYLES = (None, "whole", "signed", "signed-whole")
LIST_STYLES = (None, "semicolon")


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
    if style not in (None, "month", "day"):
        raise ValueError(f"no date style {style!r}")
    d = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])
    if style == "month":
        return f"{MONTHS[d.month - 1]} {d.year}"
    if style == "day":
        return f"{MONTHS[d.month - 1]} {d.day}"
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def entry(code: str, **values: Any) -> dict[str, Any]:
    """One entry of a list value (`{l, list}`): a code of the table and its values."""
    return {"code": code, "values": values}


def joined_list(texts: list[str], style: str | None) -> str:
    """A list's entries in words: "a, b and c", or "a; b; c"."""
    if style == "semicolon":
        return "; ".join(texts)
    if len(texts) < 2:
        return "".join(texts)
    return ", ".join(texts[:-1]) + " and " + texts[-1]


def _list(value: Any, style: str | None) -> str:
    if style not in LIST_STYLES:
        raise ValueError(f"no list style {style!r}")
    return joined_list([MESSAGES.format(e["code"], _given(e["values"])) for e in value], style)


# A duration in words by the largest unit that counts it at least twice, from the largest:
# (unit, its seconds). Below two minutes it is said in seconds.
DURATION_UNITS = (("day", 86400), ("hour", 3600), ("minute", 60))
DURATION_STYLES = (None, "typed")


def _seconds(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"a duration is a number of seconds, not {value!r}")
    s = value if isinstance(value, Decimal) else Decimal(str(value))
    if not s.is_finite() or s < 0:
        raise ValueError(f"a duration is a number of seconds, not {value!r}")
    return s


def _duration(value: Any, style: str | None) -> str:
    if style not in DURATION_STYLES:
        raise ValueError(f"no duration style {style!r}")
    s = _seconds(value)
    if style == "typed":
        return duration.format(dt.timedelta(minutes=int(s // 60)))
    n, unit = int(s), "second"
    for name, size in DURATION_UNITS:
        if s >= 2 * size:
            n, unit = int(s // size), name
            break
    return f"{format_template('{n, number}', {'n': n})} {unit}{'' if n == 1 else 's'}"


def _percent(value: Any, style: str | None) -> str:
    # A style is a number skeleton's places (S17.3.11): the percent's digits are moved two
    # places, never multiplied as a float, then rounded as {n, number} rounds them.
    if style is not None and not style.startswith("::"):
        raise ValueError(f"no percent style {style!r}")
    if isinstance(value, bool):
        raise ValueError(f"a percent is a fraction, not {value!r}")
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    if not d.is_finite():
        raise ValueError(f"a percent is a fraction, not {value!r}")
    skeleton = style or "::precision-integer"
    try:
        shown = format_template("{n, number, " + skeleton + "}", {"n": format(d.scaleb(2), "f")})
    except MessageError as e:
        raise ValueError(f"no percent style {style!r}") from e
    return shown.replace("-", "−") + "%"


TYPES = {
    "money": _money,
    "date": _date,
    "list": _list,
    "duration": _duration,
    "percent": _percent,
}


def own(messages: dict[str, str]) -> dict[str, str]:
    """The server's codes of the file: those with no program's prefix."""
    return {c: t for c, t in messages.items() if c.partition(".")[0] not in PROGRAMS}


def _load() -> tuple[dict[str, str], Messages]:
    data = json.loads(TABLE_FILE.read_text())
    table = own(data["messages"])
    return table, Messages(table, types=TYPES, tags=data.get("tags", ()))


TABLE, MESSAGES = _load()


def _given(values: dict[str, Any] | None) -> dict[str, Any]:
    """The values as the formatter takes them: a number or text as it is, anything else (a
    date, a name that is None) as its text, as the words were written before."""
    out = {}
    for k, v in (values or {}).items():
        if type(v).__module__ == "numpy":  # a model's figure: its plain number
            v = v.item()
        ok = isinstance(v, (str, int, float, Decimal, dt.date)) and not isinstance(v, bool)
        out[k] = v if ok or isinstance(v, list) else str(v)
    return out


def text(code: str, values: dict[str, Any] | None = None) -> str:
    """The words for a code and its values, as one text (an answer's, a log's, an email's)."""
    return MESSAGES.format(code, _given(values))


def parts(code: str, values: dict[str, Any] | None = None) -> list:
    """The words in pieces, each value its own (messages.py's `format_parts`)."""
    return MESSAGES.format_parts(code, _given(values))


def known(code: str) -> bool:
    return code in TABLE


def fits(code: str | None, values: dict) -> bool:
    """Whether the table can make the words of a code and values a row stored: it still has
    the code, and the values give every one its template names. A row that does not fit is
    read by the words made when it was stored (S17.3.11)."""
    return bool(code) and known(code) and MESSAGES.names(code) <= values.keys()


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
            elif isinstance(p, dict) and p.get("type") in ("money", "list"):
                p = {**p, "style": typed[p["value"]][1]}
            out.append(p)
        return out

    return styled(parts(code, values))


# A code's shape says its kind (S17.3.11): a problem is `[<family>.]<subject>-<problem>`, any
# other message `<family>.<subject>`, its family naming where it is shown. The families of the
# table's statements, not refusals, each with what it holds:
FAMILIES = {
    "activity": "an Activity entry's sentence (S10.8)",
    "alert": "an alert's title or about (S12.11)",
    "answer": "an answer a question offers, as its button reads (S13.8.11.5)",
    "connection": "a Connection's state, as the Connector reports it or the server says it (S18)",
    "entry": "a value's words or a list's entry, said inside another message",
    "headline": "a headline naming figures: a projection's, a loan's, the Dashboard's (S12.3)",
    "label": "a screen's own words around a value: a row's label, a line under a figure (S12.3)",
    "mail": "an email's sentence, Courier's (S19.7.3)",
    "note": "a note beside figures: a tax panel's, a projection's, a plan's, an import's",
    "notice": "a linked server's release notice and its window's inbox (S11.10)",
    "question": "a question a change asks before it is made (S13.8.11.5)",
    "reason": "a cause another message names, an entry of its `{why, list}`",
    "result": "what an action did: a screen's toast, a command of Courier's or the Connector's",
    "state": "a thing's state as a screen shows it: Courier's, a wallet's sync, a price source's",
    "title": "a heading's or a dialog's title naming a value (S17.3.11)",
}
STATEMENTS = tuple(f"{f}." for f in FAMILIES)
# The families of problems, each a namespace for one source of them: the request model's own
# checks, said alike for every route (errors.REFUSED).
PROBLEM_FAMILIES = {"input": "the request model's own checks (R3.7)"}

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
        if typed.get(k, ("",))[0] == "list":
            # Each entry its own words in pieces, which the screen draws one by one (S12.3):
            # the browser holds none of the server's templates.
            out[k] = [
                {**e, "values": wire(e["code"], e["values"]),
                 "parts": wire_parts(e["code"], e["values"])}
                for e in v
            ]  # fmt: skip
        elif typed.get(k, ("",))[0] == "money":
            out[k] = money.to_cent(Decimal(str(v)))
        elif isinstance(v, dt.date):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out
