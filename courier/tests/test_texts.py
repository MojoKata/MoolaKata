"""Courier's words (requirements S19.9, S17.3.11): its formatter is agents' own, copied byte for
byte from the pin, as the server's is, and makes every case of agents' cases.json; every code a
call site names is in Courier's table, and every code in the table is named. The words themselves
are held to the wording rules with the server's and the connector's
(web/server/tests/test_refusal_wording.py), one set of rules for the three programs; tests
elsewhere check a refusal by its code and values."""

import ast
import json
from pathlib import Path

import pytest
from moolakata_courier import messages, texts

PACKAGE = Path(texts.__file__).parent
AGENTS = PACKAGE.parents[1] / "agents" / "messages"

# The calls that name a code, by the place of the code among their arguments: first, or after
# the status (the page's refusals).
FIRST = {"text", "parts", "Refused", "Failed", "SourceError", "NotListed", "Coded", "TooLarge",
         "EncodingRefused", "Invalid", "_failed", "_symbol_failed", "_invalid", "_why",
         "home"}  # fmt: skip
SECOND = {"_said"}


def _sources():
    for f in sorted(PACKAGE.rglob("*.py")):
        if f.name != "messages.py":
            yield f, ast.parse(f.read_text())


def _named() -> set[str]:
    """Each code a call site names: a literal at a call that takes one."""
    out = set()
    for _, tree in _sources():
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", getattr(n.func, "attr", ""))
            if name in FIRST:
                given = n.args[:1]
            elif name in SECOND:
                given = n.args[1:2]
            else:
                continue
            out |= {
                g.value for g in given if isinstance(g, ast.Constant) and isinstance(g.value, str)
            }
    return out


# ---------- the formatter, as agents' ----------


def test_the_formatter_is_agents_own_at_its_pin():
    """A copy, since Courier's image does not ship agents/: changed only by copying it again
    when the pin moves."""
    ours = PACKAGE / "messages.py"
    assert ours.read_bytes() == (AGENTS / "messages.py").read_bytes(), "copy it from agents/"


CASES = json.loads((AGENTS / "cases.json").read_text())
# The cases' types, as agents' own runners define them (cases.json's "about").
TYPES = {
    "money": lambda v, style: (
        f"${v}" if style is None else f"{v} USD" if style == "code" else f"{v} ({style})"
    ),
    "date": lambda v, style: f"{v[5:7]}/{v[8:10]}/{v[:4]}",
    "bad": lambda v, style: 5,
}


def _numbered(row):
    """A row of cases.json's "numbers" as a case: its number through {n, number} with its style."""
    case = {"template": f"{{n, number, {row['style']}}}" if "style" in row else "{n, number}",
            "values": {"n": row["number"]}}  # fmt: skip
    if row.get("error"):
        return {**case, "error": True}
    return {
        **case,
        "text": row["text"],
        "parts": [{"value": "n", "text": row["text"], "type": "number"}],
    }


ALL_CASES = CASES["cases"] + [_numbered(r) for r in CASES["numbers"]]


def _special(v):
    return float(v["special"]) if isinstance(v, dict) and list(v) == ["special"] else v


@pytest.mark.parametrize("case", ALL_CASES, ids=[f"case{i}" for i in range(len(ALL_CASES))])
def test_the_formatter_makes_each_of_agents_cases(case):
    """Courier's copy runs agents' cases in Courier's own tests, as the server's copy does in
    the server's: a copy that drifted, or a Python that reads it otherwise, fails here."""
    given = {"tags": case.get("tags", ()), "types": {n: TYPES[n] for n in case.get("types", ())}}
    values = {k: _special(v) for k, v in case["values"].items()}
    if case.get("error"):
        with pytest.raises(messages.MessageError):
            messages.Messages({"case": case["template"]}, **given).format_parts("case", values)
        return
    m = messages.Messages({"case": case["template"]}, **given)
    assert m.format("case", values) == case["text"]
    assert m.format_parts("case", values) == case["parts"]


def test_the_formatter_refuses_what_it_cannot_make():
    """What agents' cases leave to each copy's own run: a type named as a built-in or given no
    function, tags given as one name, a value that is no text or number, a code the table does
    not have; and the one-off template and the table's codes."""
    from decimal import Decimal

    for given in ({"types": {"number": str}}, {"types": {"odd": 5}}, {"tags": "subject"}):
        with pytest.raises(messages.MessageError):
            messages.Messages({"x": "{n}"}, **given)
    m = messages.Messages({"x": "{n}"})
    for bad in (Decimal("NaN"), None, True):
        with pytest.raises(messages.MessageError):
            m.format("x", {"n": bad})
    assert m.format("x", {"n": Decimal("1.50")}) == "1.50"
    for call in (m.format_parts, m.names):
        with pytest.raises(messages.MessageError):
            call("nothing")
    assert m.codes() == ["x"]
    assert messages.format_template("{n} of {m}", {"n": 1, "m": 2}) == "1 of 2"


# ---------- the table ----------


def test_the_message_file_is_found_above_the_package_and_none_refuses_the_start(tmp_path):
    """S17.3.11: the one file, in the nearest folder above the package holding it, as the
    image lays it out (/opt/courier); with none above it the program does not start, saying where
    it looked."""
    image = tmp_path / "opt" / "courier"
    (image / "messages").mkdir(parents=True)
    (image / "messages" / "messages.json").write_text("{}")
    (image / "moolakata_courier").mkdir()
    assert texts.table_file(image / "moolakata_courier") == image / "messages" / "messages.json"
    bare = tmp_path / "bare" / "moolakata_courier"
    bare.mkdir(parents=True)
    assert not any((p / "messages" / "messages.json").is_file() for p in bare.parents)
    with pytest.raises(RuntimeError, match=r"holds messages/messages\.json"):
        texts.table_file(bare)


def test_every_code_named_is_in_the_table():
    named = _named()
    # The egress module's refusals of the protocol's own (a host refused) are named by its
    # module, a job's by theirs: both kinds are gathered.
    assert {"unsigned", "host-refused", "mail-value-not-text", "result.courier-locked"} <= named
    assert not named - set(texts.TABLE), sorted(named - set(texts.TABLE))


def _literals() -> set[str]:
    """Each string Courier's code names: a code where a call site gives it, or as a constant a
    call site passes on (the page's closed window, a release's file that ended short)."""
    return {
        n.value
        for _, tree in _sources()
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def test_every_code_of_its_own_in_the_file_is_named():
    """Its prefixed codes, which only Courier says; every other code of the one file is held
    to being said by some program in the server's tests (test_messages)."""
    every = json.loads(texts.TABLE_FILE.read_text())["messages"]
    ours = {c.removeprefix("courier.") for c in every if c.startswith("courier.")}
    assert ours and not ours - _literals(), sorted(ours - _literals())
    assert texts.TABLE["locked"] == every["courier.locked"], "its own words, not the server's"


def test_every_template_makes_words():
    """Each template renders with a value for each name it takes (no value missing, no type
    without its function): the table loads and every code can be said."""
    for code in sorted(_literals() & set(texts.TABLE)):
        values = dict.fromkeys(texts.MESSAGES.names(code), "x")
        for name in values:
            if name in ("n", "minutes", "most", "cap", "hours", "days", "revoked", "left"):
                values[name] = 2
            if name == "until":
                values[name] = "2026-12-28"
        assert texts.text(code, values), code


def test_an_emails_day_is_written_as_the_servers_and_a_style_it_has_not_is_refused():
    """{d, date}: a day in ISO form as the server writes one (an access token's end, S19.9);
    a style Courier's type has not (the server's month, a long form) is refused when the words
    are made, never written in some other form."""
    types = {"date": texts._date}
    day = {"d": "2026-12-28"}
    assert messages.format_template("until {d, date}", day, types=types) == "until Dec 28, 2026"
    for style in ("month", "long"):
        with pytest.raises(ValueError, match=f"no date style '{style}'"):
            messages.format_template(f"{{d, date, {style}}}", day, types=types)


def test_a_value_is_given_as_the_formatter_takes_it():
    """A number or text as it is; anything else (an exception's name, a None, a yes or no) as
    its text; an answer carries a decimal as its text."""
    from decimal import Decimal

    given = {"a": 2, "b": "x", "c": None, "d": True, "e": Decimal("1.5"), "f": ValueError}
    assert texts.wire(given) == {"a": 2, "b": "x", "c": "None", "d": "True", "e": "1.5",
                                 "f": str(ValueError)}  # fmt: skip


# The calls that make a refusal, its code first (courier/protocol.md §7).
REFUSING = {"Refused", "_failed", "_invalid", "Invalid", "Failed", "TooLarge", "EncodingRefused"}


def _refusal_codes() -> set[str]:
    out = set()
    for _, tree in _sources():
        for n in ast.walk(tree):
            if (
                isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", "")) in REFUSING
            ):
                for a in n.args[:1]:
                    shown = [a.body, a.orelse] if isinstance(a, ast.IfExp) else [a]
                    out |= {x.value for x in shown if isinstance(x, ast.Constant)}
    return out


def test_every_refusal_is_in_the_protocols_table():
    """One code a problem (courier/protocol.md §7): each code a refusal is made with is a row
    of the table the server reads them by, and the table names no code Courier does not make."""
    doc = (PACKAGE.parents[1] / "docs" / "courier" / "protocol.md").read_text()
    table = doc[doc.index("## 7. Refusals") : doc.index("The server refuses on its own side")]
    import re

    listed = set(re.findall(r"`([a-z0-9-]+)`", table.split("| Code | When |", 1)[1]))
    made = _refusal_codes() | {"github-download-too-short"}  # a file that ended short, passed on
    assert {"call-not-object", "mail-value-not-text", "host-refused"} <= made
    assert not made - listed, sorted(made - listed)
    fields = {
        "certificate",
        "host",
        "bound",
        "held",
        "call",
        "version",
        "server",
        "courier",
        "newer",
        "header",
        "none",
        "status",
        "address",
        "bitcoin",
        "mail",
        "pair",
        "prices",
        "release",
    }  # fields and calls
    assert not listed - made - fields, sorted(listed - made - fields)
