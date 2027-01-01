"""Courier's words (requirements S19.9, S17.3.11): its formatter is agents' own, copied byte for
byte from the pin, as the server's is; every code a call site names is in Courier's table, and
every code in the table is named. The words themselves are held to the wording rules with the
server's and the connector's (web/server/tests/test_refusal_wording.py), one set of rules for
the three programs; tests elsewhere check a refusal by its code and values."""

import ast
from pathlib import Path

from moolakata_courier import texts

PACKAGE = Path(texts.__file__).parent
AGENTS = PACKAGE.parents[1] / "agents" / "messages"

# The calls that name a code, by the place of the code among their arguments: the words' code,
# or `reason=` where the protocol's code (Refused's first) names several problems.
FIRST = {"text", "parts", "Failed", "SourceError", "NotListed", "Coded", "TooLarge",
         "EncodingRefused", "_failed", "_invalid", "_why", "home", "_w", "_p"}  # fmt: skip
SECOND = {"Invalid", "_said"}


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
            reason = next((k.value for k in n.keywords if k.arg == "reason"), None)
            if name == "Refused" and reason is None:
                given = n.args[:1]
            elif name in ("Refused", "Invalid") and reason is not None:
                given = [reason]
            elif name in FIRST:
                given = n.args[:1]
            elif name in SECOND:
                given = n.args[1:2]
            else:
                continue
            out |= {
                g.value for g in given if isinstance(g, ast.Constant) and isinstance(g.value, str)
            }
    return out


def test_the_formatter_is_agents_own_at_its_pin():
    """A copy, since Courier's image does not ship agents/: changed only by copying it again
    when the pin moves."""
    ours = PACKAGE / "messages.py"
    assert ours.read_bytes() == (AGENTS / "messages.py").read_bytes(), "copy it from agents/"


def test_every_code_named_is_in_the_table():
    named = _named()
    # The egress module's refusals of the protocol's own (a host refused) are named by its
    # module, a job's by theirs: both kinds are gathered.
    assert {"unsigned", "host-refused", "mail-value-not-text", "page-open-for"} <= named
    assert not named - set(texts.TABLE), sorted(named - set(texts.TABLE))


def test_every_code_in_the_table_is_named():
    """A code is named where a call site gives it, or as a constant a call site passes on (the
    page's closed window, a release's file that ended short)."""
    literals = {
        n.value
        for _, tree in _sources()
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    assert not set(texts.TABLE) - literals, sorted(set(texts.TABLE) - literals)


def test_every_template_makes_words():
    """Each template renders with a value for each name it takes (no value missing, no type
    without its function): the table loads and every code can be said."""
    for code in texts.TABLE:
        values = dict.fromkeys(texts.MESSAGES.names(code), "x")
        for name in values:
            if name in ("n", "minutes", "most", "cap", "hours", "days", "revoked", "left"):
                values[name] = 2
            if name == "until":
                values[name] = "2026-12-28"
        assert texts.text(code, values), code
