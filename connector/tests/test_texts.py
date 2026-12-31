"""The connector's words (requirements S18, S17.3.11): its formatter is agents' own, copied byte
for byte from the pin, as the server's and Courier's are; every code a call site names is in the
connector's table, and every code in the table is named. The words themselves are held to the
wording rules with the server's and Courier's (web/server/tests/test_refusal_wording.py)."""

import ast
from pathlib import Path

from moolakata_connector import texts

PACKAGE = Path(texts.__file__).parent
AGENTS = PACKAGE.parents[1] / "agents" / "messages"


def _sources():
    for f in sorted(PACKAGE.rglob("*.py")):
        if f.name != "messages.py":
            yield f, ast.parse(f.read_text())


def _named() -> set[str]:
    """Each code a call site names: the first literal of `texts.text(…)`, a signed answer's
    refusal (its code, or its words' code after it) and a vault's refusal named by its code."""
    out = set()
    for _, tree in _sources():
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", getattr(n.func, "attr", ""))
            given = []
            if name in ("text", "Refused"):
                given = n.args[:2] if name == "Refused" else n.args[:1]
            out |= {
                g.value for g in given if isinstance(g, ast.Constant) and isinstance(g.value, str)
            }
    return out


def test_the_formatter_is_agents_own_at_its_pin():
    ours = PACKAGE / "messages.py"
    assert ours.read_bytes() == (AGENTS / "messages.py").read_bytes(), "copy it from agents/"


def test_every_code_named_is_in_the_table():
    named = _named()
    assert {"host-refused", "statements", "answer-not-signed"} <= named
    assert not named - set(texts.TABLE), sorted(named - set(texts.TABLE))


def test_every_code_in_the_table_is_named():
    literals = {
        n.value
        for _, tree in _sources()
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    assert not set(texts.TABLE) - literals, sorted(set(texts.TABLE) - literals)
