"""The connector's words (requirements S18, S17.3.11): its formatter is agents' own, copied byte
for byte from the pin, as the server's and Courier's are, and makes every case of agents'
cases.json; every code a call site names is in the connector's table, and every code in the
table is named; a Connection's state is reported by codes the server's table holds in the same
words. The words themselves are held to the wording rules with the server's and Courier's
(web/server/tests/test_refusal_wording.py)."""

import ast
import json
from pathlib import Path

import pytest
from moolakata_connector import messages, texts

PACKAGE = Path(texts.__file__).parent
ROOT = PACKAGE.parents[1]
AGENTS = ROOT / "agents" / "messages"

# The calls that name a code first: the words', a coded failure's, a Connection's state.
FIRST = {"text", "parts", "Coded", "EgressRefused", "SlowAnswer", "Failed", "SignInRefused",
         "report", "Unsendable", "_refused", "Refused"}  # fmt: skip
# A driver's result names its code after its state.
SECOND = {"Result"}


def _sources():
    for f in sorted(PACKAGE.rglob("*.py")):
        if f.name != "messages.py":
            yield f, ast.parse(f.read_text())


def _named(calls=FIRST | SECOND) -> set[str]:
    """Each code a call site names: a literal where a call takes one."""
    out = set()
    for _, tree in _sources():
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", getattr(n.func, "attr", ""))
            if name not in calls:
                continue
            given = (
                n.args[1:2] if name in SECOND else n.args[:2] if name == "Refused" else n.args[:1]
            )
            out |= {
                g.value for g in given if isinstance(g, ast.Constant) and isinstance(g.value, str)
            }
    return out


# ---------- the formatter, as agents' ----------


def test_the_formatter_is_agents_own_at_its_pin():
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
    """The connector's copy runs agents' cases in its own tests, as the server's copy does in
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
    image lays it out (/opt/connector); with none above it the program does not start, saying where
    it looked."""
    image = tmp_path / "opt" / "connector"
    (image / "messages").mkdir(parents=True)
    (image / "messages" / "messages.json").write_text("{}")
    (image / "moolakata_connector").mkdir()
    assert texts.table_file(image / "moolakata_connector") == image / "messages" / "messages.json"
    bare = tmp_path / "bare" / "moolakata_connector"
    bare.mkdir(parents=True)
    assert not any((p / "messages" / "messages.json").is_file() for p in bare.parents)
    with pytest.raises(RuntimeError, match=r"holds messages/messages\.json"):
        texts.table_file(bare)


def test_every_code_named_is_in_the_table():
    named = _named()
    assert {
        "connection.host-refused",
        "connection.statements",
        "answer-not-signed",
        "connection.box-older",
    } <= named
    assert not named - set(texts.TABLE), sorted(named - set(texts.TABLE))


def _literals() -> set[str]:
    """Each string the connector's code names."""
    return {
        n.value
        for _, tree in _sources()
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def test_every_code_of_its_own_in_the_file_is_named():
    """Its prefixed codes, which only the connector says; every other code of the one file is
    held to being said by some program in the server's tests (test_messages)."""
    every = json.loads(texts.TABLE_FILE.read_text())["messages"]
    ours = {c.removeprefix("connector.") for c in every if c.startswith("connector.")}
    assert ours and not ours - _literals(), sorted(ours - _literals())
    assert texts.TABLE["clock-skew"] == every["connector.clock-skew"], "its own words"


def test_every_template_makes_words():
    """Each template renders with a value for each name it takes: the table loads and every
    code can be said."""
    for code in sorted(_literals() & set(texts.TABLE)):
        values = dict.fromkeys(texts.MESSAGES.names(code), "x")
        for name in values:
            if name in (
                "n",
                "left",
                "held",
                "limit",
                "most",
                "port",
                "status",
                "working",
                "attention",
                "starting",
            ):
                values[name] = 2
        assert texts.text(code, values), code


def test_a_connections_state_is_reported_by_the_codes_the_server_takes():
    """Protocol §4.2: a Connection's state goes to the server as its code and values, a
    `connection.` code of the one message file, which the server says by the same entry. Every
    code a run, a box or a post reports is one of them (the server takes each: test_connector)."""
    reported = _named({"report"}) | _named(SECOND) | {"connection.statements-left-out",
        "connection.ofx-value-unsendable", "connection.ofx-value-not-one-line",
        "connection.schwab-http-refused", "connection.schwab-no-code",
        "connection.schwab-sign-in-other", "connection.schwab-sign-in-expired",
        "connection.schwab-sign-in-refused", "connection.schwab-token-refused",
        "connection.host-unresolved", "connection.host-refused", "connection.host-no-ipv4",
        "connection.host-not-reached", "connection.address-not-https",
        "connection.answer-too-slow", "connection.answer-too-large",
    }  # fmt: skip
    assert reported == texts.REPORTED, sorted(reported ^ texts.REPORTED)
    assert all(c.startswith("connection.") and c in texts.TABLE for c in texts.REPORTED)


# The durations the server's and the browser's formatters say, each in its words (S12.13.1).
DURATIONS = json.loads((ROOT / "web/ui/kit/duration-cases.json").read_text())["words"]


@pytest.mark.parametrize("case", DURATIONS, ids=[str(c["seconds"]) for c in DURATIONS])
def test_a_duration_is_said_as_the_server_says_one(case):
    said = texts.text("connection.answer-too-slow", {"host": "h", "limit": case["seconds"]})
    assert said == f"Answer not read: h took longer than {case['words']}"


@pytest.mark.parametrize("bad", [True, -1, float("nan"), "soon"])
def test_a_duration_that_is_no_number_of_seconds_is_refused(bad):
    with pytest.raises(ValueError):
        texts.text("connection.answer-too-slow", {"host": "h", "limit": bad})


def test_a_duration_takes_no_style():
    m = messages.Messages({"x": "{d, duration, typed}"}, types={"duration": texts._duration})
    with pytest.raises(ValueError):
        m.format("x", {"d": 60})


def test_a_coded_failure_is_its_words():
    e = texts.Coded("connection.host-no-ipv4", host="x.example")
    assert (e.code, e.values, str(e)) == (
        "connection.host-no-ipv4",
        {"host": "x.example"},
        texts.text("connection.host-no-ipv4", {"host": "x.example"}),
    )
