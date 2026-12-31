"""The records the browser tests make on the shared household: each name is given by one test
(or fixture) only. The household is shared by every test on a worker, in whatever order they
come (S17.5.2): a name two tests give is found twice by whichever looks it up second (a gift
"Kite" in two files, GH #1056), or taken for the other's by a dialog that reuses a name already
here (S7.7.5). A test that changes or removes a seeded record makes one of its own first, or
runs on a server of its own (`test_browser_inactive_person.py`).

A name counts when a test, or a fixture taking the household, passes it as a string to a
maker (`make`, `create`) as its `name`, `label` or `description`, types it into a dialog's
`#f-name`, `#f-label` or `#f-description`, or hands it to a helper that passes it to a maker
so (one of this file's, or of the helper modules)."""

import ast
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
FIELDS = {"name", "label", "description"}
MAKERS = {"make", "create"}
TYPED = re.compile(r"#f-(name|label|description)$")
# The modules whose helpers the browser tests make records through.
HELPERS = ("browser.py", "edits.py", "joined.py", "devapp.py")


def _called(call: ast.Call) -> str | None:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)


def _text(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _selector_end(node) -> str:
    """A selector's last words: a string's, or an f-string's after its last value."""
    if isinstance(node, ast.JoinedStr) and node.values:
        node = node.values[-1]
    return _text(node) or ""


def helpers(tree: ast.Module) -> dict[str, int]:
    """Each module function that hands one of its parameters straight to a maker's name, by
    the parameter's place."""
    out = {}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name.startswith("test_"):
            continue
        params = [a.arg for a in fn.args.args]
        for node in ast.walk(fn):
            if isinstance(node, ast.Call) and _called(node) in MAKERS:
                for kw in node.keywords:
                    if (
                        kw.arg in FIELDS
                        and isinstance(kw.value, ast.Name)
                        and kw.value.id in params
                    ):
                        out[fn.name] = params.index(kw.value.id)
    return out


def named(fn: ast.FunctionDef, helps: dict[str, int]) -> set[str]:
    """The names a test or fixture gives the records it makes."""
    names = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        called = _called(node)
        if called in MAKERS:
            names |= {t for kw in node.keywords if kw.arg in FIELDS and (t := _text(kw.value))}
        elif called == "fill" and len(node.args) == 2 and TYPED.search(_selector_end(node.args[0])):
            names |= {t for t in [_text(node.args[1])] if t}
        elif called in helps and len(node.args) > helps[called]:
            names |= {t for t in [_text(node.args[helps[called]])] if t}
    return names


def test_each_name_a_browser_test_gives_a_record_on_the_shared_household_is_given_once():
    shared = {}
    for name in HELPERS:
        shared |= helpers(ast.parse((HERE / name).read_text()))
    where = defaultdict(set)
    for path in sorted(HERE.glob("test_browser_*.py")):
        tree = ast.parse(path.read_text())
        helps = shared | helpers(tree)
        for fn in tree.body:
            if isinstance(fn, ast.FunctionDef) and "household" in {a.arg for a in fn.args.args}:
                for name in named(fn, helps):
                    where[name].add(f"{path.name}::{fn.name}")
    assert len(where) > 100, "the scan finds the names the tests give"
    assert {"Kite", "Picture book"} <= set(where), "a name typed, and one made through a helper"
    assert {k: sorted(v) for k, v in where.items() if len(v) > 1} == {}
