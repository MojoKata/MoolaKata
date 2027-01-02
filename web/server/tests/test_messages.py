"""Messages (requirements S17.3.11): the formatters are agents' own, copied byte for byte from
the pin, and pass its cases; the one message file of the server, Courier, the Connector and the
browser loads, the server's words and the browser's are made from it alike, and a call site
names a code and its values, never words.

The rules held here:
- each formatter matches its file at the agents/ pin, and the Python copy makes every case of
  agents/messages/cases.json (the JavaScript copy's run is web/ui/tests/messages.test.js);
- every code the server or the browser answers or refuses with is in the file, unless its
  words come from elsewhere (SAID), and every code in the file is said by some program;
- the browser's own file (kit/messages.json) is the file's codes web/ui names outright, and no
  call there builds its code at runtime;
- no refusal call site passes words: the server's give a code and values, the browser's make
  their words by `text(code, values)` (kit/words.js);
- both formatters render the whole table alike, each code with sample values for every plural
  category and select case.
Tests elsewhere check a refusal by its code and values; the words are checked here and by the
wording rules (test_refusal_wording)."""

import ast
import json
import re
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from moolakata import contract, errors, messages, paths, words
from moolakata.dev import uimessages
from moolakata.ui import activity

AGENTS = paths.ROOT / "agents" / "messages"
SERVER = paths.PACKAGE
UI = paths.UI


# ---------- the formatters, as agents' ----------


@pytest.mark.parametrize(
    ("ours", "pinned"),
    [(SERVER / "messages.py", "messages.py"), (UI / "kit" / "messages.js", "messages.js")],
)
def test_each_formatter_is_agents_own_at_its_pin(ours, pinned):
    """A copy, since the app's build does not ship agents/: changed only by copying it again
    when the pin moves."""
    assert ours.read_bytes() == (AGENTS / pinned).read_bytes(), f"copy {pinned} from agents/ again"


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
def test_the_python_formatter_makes_each_of_agents_cases(case):
    given = {"tags": case.get("tags", ()), "types": {n: TYPES[n] for n in case.get("types", ())}}
    values = {k: _special(v) for k, v in case["values"].items()}
    if case.get("error"):
        with pytest.raises(messages.MessageError):
            messages.Messages({"case": case["template"]}, **given).format_parts("case", values)
        return
    m = messages.Messages({"case": case["template"]}, **given)
    assert m.format("case", values) == case["text"]
    assert m.format_parts("case", values) == case["parts"]


# ---------- the table ----------

# Codes whose words come from elsewhere, said as they came (`relay`, `said=`), by why. Each is
# words another program made (a linked server's; Courier or the connector answering with words
# of the one file, made by their own formatter), a code an interface names whose words are its
# reason's (`errors.passed_on`), or a file's reader's.
SAID = {
    "another program's: a linked server's, Courier's, the connector's, a release catalog's": {
        "answer-invalid",
        "answer-unsigned",
        "bad-signature",
        "cant-show",
        "certificate-mismatch",
        "change-failed",
        "change-refused",
        "clock-skew",
        "code-invalid",
        "copy-later",
        "host-changed",
        "link-active",
        "link-ended",
        "link-invited",
        "link-paused",
        "link-pending",
        "link-requested",
        "not-arrived",
        "not-confirmed",
        "not-moolakata-courier",
        "protocol-unsupported",
        "refused",
        "replayed",
        "state-invalid",
        "unreachable",
        "unsigned",
        "version-other",
        "file-type",
        "file-unreadable",
        "limit",
        "address-invalid",
        "source-failed",
        "courier-not-paired",
    },
}
SAID_CODES = set().union(*SAID.values())

# Each browser module that makes its words itself, with why: none does (S17.3.11).
UI_WORDS: dict[str, str] = {}


def _ui_sources():
    for f in sorted(UI.rglob("*.js")):
        rel = f.relative_to(UI).as_posix()
        if (
            rel.startswith(("vendor/", "mockup/"))
            or "/tests/" in f"/{rel}"
            or rel == "kit/messages.js"
        ):
            continue
        yield rel, f.read_text()


def _literals(package: Path) -> set[str]:
    out = set()
    for f in package.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text())):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                out.add(n.value)
    return out


def _server_literals() -> set[str]:
    return _literals(SERVER)


EVERY = json.loads(words.TABLE_FILE.read_text())["messages"]
PROGRAM_PACKAGES = {
    "courier": paths.ROOT / "courier" / "moolakata_courier",
    "connector": paths.ROOT / "connector" / "moolakata_connector",
}


def test_every_code_answered_or_refused_with_is_in_the_table():
    server = set(contract.problem_codes()) - SAID_CODES
    assert not server - set(words.TABLE), sorted(server - set(words.TABLE))


def test_the_browsers_file_is_the_codes_it_names_made_from_the_one_file():
    """kit/messages.json holds the codes web/ui names outright at the words module's calls
    (uimessages' forms), their templates the one file's, and no more: `web/dev.sh codegen`
    writes it and `web/check static` fails when it drifts."""
    named, _ = uimessages.scan()
    own = json.loads(uimessages.OUT.read_text())
    assert not set(named) - set(words.TABLE), {c: named[c] for c in set(named) - set(words.TABLE)}
    assert own == uimessages.table(), "run web/dev.sh codegen"
    assert set(own["messages"]) == set(named) and own["messages"]


def test_no_browser_call_builds_its_code_at_runtime():
    """A code built at runtime (`text('question.' + x)`, a variable, a template's `${…}`) is no
    code the browser's file can hold: each is named outright at its call (S17.3.11)."""
    _, built = uimessages.scan()
    assert not built, "name each code outright:\n" + "\n".join(built)


def test_the_scan_finds_each_form_and_refuses_a_built_code(tmp_path):
    (tmp_path / "kit").mkdir()
    (tmp_path / "a.js").write_text(
        "import { text, said as s } from './kit/words.js';\n"
        "text('amount-unread', {}); s(\"name-taken\"); r.text('not-this');\n"
        "text('question.' + kind);\n"
    )
    (tmp_path / "b.js").write_text(
        "import * as msg from '../kit/words.js';\nmsg.parts(\n  `date-unread`, v);\n"
        'msg.text(code);\nhtml`<div data-code="module-not-loaded">`;\n'
        "import('../kit/words.js').then((w) => w.text('time-unread'));\n"
        "msg\n  .shown('number-unread', v);\n"
    )
    (tmp_path / "c.js").write_text("text('whole-unread'); // no words module here\n")
    named, built = uimessages.scan(tmp_path)
    assert set(named) == {
        "amount-unread", "name-taken", "date-unread", "module-not-loaded", "time-unread",
        "number-unread",
    }  # fmt: skip
    assert [b.split(":")[:2] for b in built] == [["a.js", "3"], ["b.js", "4"]]


def test_every_code_in_the_table_is_used():
    """A code is used where the server names it (a call, a helper that returns it, a rule),
    Courier's or the Connector's code names it, or the browser formats it, or as the request
    model's or a typed text's code. Only those: a code the code no longer raises leaves the
    file, as a row that stored it reads the words it kept (S17.3.11, schema.md §11), so none
    stays for the rows' sake. A program's prefixed code is used where that program names it."""
    used = _server_literals() | set(uimessages.scan()[0])
    used |= {errors.refused_code(k) for k in errors.REFUSED} | {
        "input.value-invalid",
        "request-http-failed",
    }
    used |= set(contract.problem_codes())
    # Activity's sentences, each its kind's code (S10.8).
    used |= {activity.code_of(k) for k in activity.KINDS}
    theirs = {p: _literals(f) for p, f in PROGRAM_PACKAGES.items()}
    used |= set().union(*theirs.values())
    used |= {f"{p}.{c}" for p, said in theirs.items() for c in said}
    assert not set(EVERY) - used, sorted(set(EVERY) - used)


def test_the_server_reads_no_programs_prefixed_code():
    """S17.3.11: a code two programs would say in different words takes Courier's or the
    Connector's prefix; the server's codes are the rest."""
    assert words.own({"a": "x", "courier.a": "y", "connector.b": "z", "note.c": "w"}) == {
        "a": "x",
        "note.c": "w",
    }
    assert set(words.TABLE) == {c for c in EVERY if c.partition(".")[0] not in words.PROGRAMS}
    assert {c.partition(".")[0] for c in EVERY if "." in c} & set(words.PROGRAMS)


# ---------- the codes' shape ----------

# A program's prefix, then the code as any other (S17.3.11).
PREFIXES = tuple(f"{p}." for p in words.PROGRAMS)
# A problem's last word, after its subject: what is wrong with it.
PROBLEMS = set(
    [
        "invalid",
        "missing",
        "required",
        "unknown",
        "unread",
        "unreadable",
        "refused",
        "failed",
        "fixed",
        "taken",
        "exists",
        "negative",
        "twice",
        "wrong",
        "needed",
        "mismatch",
        "unreached",
        "unset",
        "unnamed",
        "unsupported",
        "locked",
        "unsigned",
        "version-other",
        "unopened",
        "inactive",
        "unconfirmed",
        "damaged",
        "stale",
        "expired",
        "gone",
        "forged",
        "used",
        "empty",
        "stopped",
        "unpaired",
        "unshared",
        "busy",
        "replayed",
        "repeated",
        "unbalanced",
        "incomplete",
        "extra",
        "overlap",
        "differ",
        "differs",
        "partial",
        "exceeded",
        "pruned",
        "blank",
        "older",
        "silent",
        "closed",
        "changed",
        "disabled",
        "unusable",
        "limited",
        "pending",
        "only",
        "elsewhere",
        "already",
        "off",
        "kept",
        "unchanged",
        "backwards",
        "cut",
        "unwritten",
        "unkept",
        "unstarted",
        "unexplained",
        "unresolved",
        "unsendable",
        "unlistened",
        "unheard",
        "untrusted",
        "unsealed",
        "capped",
        "unwatchable",
        "unseen",
        "undrawn",
        "unassigned",
        "awaited",
        "other",
        "cancelled",
    ]
)
# The words that open a problem's phrase after its subject: `amount-not-positive`,
# `name-too-long`, `host-no-ipv4`, `date-before-acquired`, `user-cannot-join`.
PROBLEM_HEADS = set(
    [
        "not",
        "too",
        "no",
        "out",
        "in",
        "before",
        "after",
        "above",
        "below",
        "over",
        "outside",
        "has",
        "needs",
        "is",
        "without",
        "cannot",
    ]
)
# A problem's word never opens its code: its subject does (`invalid-x` is `x-invalid`).
NEVER_FIRST = {
    "invalid",
    "missing",
    "unknown",
    "bad",
    "not",
    "no",
    "too",
    "cannot",
    "already",
    "nothing",
}
# The codes kept as they are, by why: the link protocol's refusals span releases (link-protocol.md
# §7), and Courier's and the connector's protocols speak the same signed calls, so a signed
# call's refusal has one code in every program that says it, its words each one's own (their
# `not-paired` is the link's `not-linked`, their `not-found` the server's route not found).
INTERFACE = {
    "the link protocol's, spanning releases": {
        "already-linked", "busy", "locked", "not-linked", "not-shared", "server-error",
        "too-large",
    },
    "a signed call's, as the link protocol's": {
        "bad-signature", "clock-skew", "replayed", "unsigned", "not-paired", "not-found",
    },
}  # fmt: skip
INTERFACE_CODES = set().union(*INTERFACE.values())
KEBAB = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def shape_fault(code: str, statements: set[str]) -> str | None:
    """Why a code is not in its kind's shape (S17.3.11): a problem `[<family>.]<subject>-<problem>`,
    any other message `<family>.<subject>`, either after a program's prefix; None when it is."""
    code = code.removeprefix(next((p for p in PREFIXES if code.startswith(p)), ""))
    family, dot, rest = code.rpartition(".")
    if dot and family in statements:
        return None if KEBAB.fullmatch(rest) else "a subject in words joined by hyphens"
    if dot and family not in words.PROBLEM_FAMILIES:
        return f"{family!r} is no family of this table's"
    if code in INTERFACE_CODES:
        return None
    w = rest.split("-")
    if not KEBAB.fullmatch(rest) or len(w) < 2:
        return "a subject, then its problem"
    if w[0] in NEVER_FIRST:
        return f"its problem first ({w[0]!r}): the subject comes first"
    if w[-1] not in PROBLEMS and not PROBLEM_HEADS & set(w[1:]):
        return "no problem from the list at its end"
    return None


def test_every_code_takes_its_kinds_shape():
    """A code's shape says its kind, in the one file of the four programs (S17.3.11): a problem
    is `[<family>.]<subject>-<problem>`, its problem a listed word, its subject first, so
    dropping words from the left generalizes it; a question, an answer or any other message is
    `<family>.<subject>`, its family where it is shown; either after Courier's or the
    Connector's prefix. Only the listed interface codes keep a shape of their own."""
    codes, statements = EVERY, set(words.FAMILIES)
    wrong = [f"{c}: {why}" for c in sorted(codes) if (why := shape_fault(c, statements))]
    assert not wrong, "\n".join(wrong)
    assert not [c for c in codes if c.startswith("said-")], "a statement takes its family"


def test_the_shape_rule_refuses_each_fault_and_keeps_its_interface_codes():
    statements = set(words.FAMILIES)
    for code, why in [
        ("invalid-amount", "problem first"),
        ("amount-photo", "no problem"),
        ("said.amount", "no family"),
        ("note.Amount", "hyphens"),
        ("amount", "a subject"),
    ]:
        assert why in (shape_fault(code, statements) or ""), code
    for code in ("amount-invalid", "input.value-not-bool", "note.rmd-counted", "not-linked"):
        assert shape_fault(code, statements) is None, code
    assert set(words.PROBLEM_FAMILIES).isdisjoint(words.FAMILIES)


# ---------- no words at a call site ----------

CALLS = {"refuse", "relay", "FieldError", "Problem", "problem_response", "_send_problem"}
# The files that pass words made elsewhere (`relay`, `said=`), each for a code of SAID.
SAID_FILES = {
    "errors.py",
    "settings.py",
    "releases/upload.py",
    "ui/connector.py",
    "ui/courier.py",
    "ui/linked.py",
    "ui/links.py",
    "ui/projections.py",
    "ui/rules.py",
    "ui/settings.py",
    "ui/unlock.py",
    "ui/wallets.py",
}


def _words(n) -> bool:
    """Whether a node is words: a sentence's text, never a select's key or a code."""
    if isinstance(n, ast.JoinedStr):
        return True
    if isinstance(n, ast.BinOp):
        return (
            _words(n.left)
            or _words(n.right)
            or (isinstance(n.left, ast.Constant) and isinstance(n.left.value, str))
        )
    return isinstance(n, ast.Constant) and isinstance(n.value, str) and " " in n.value.strip()


def test_no_server_call_site_passes_words():
    wrong = []
    for f in sorted(SERVER.rglob("*.py")):
        rel = f.relative_to(SERVER).as_posix()
        if rel == "messages.py" or rel.startswith("dev/"):
            continue
        for n in ast.walk(ast.parse(f.read_text())):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", getattr(n.func, "attr", ""))
            if name not in CALLS or (name == "Problem" and rel == "ledger/lots.py"):
                continue
            given = list(n.args[2:]) + [
                k.value for k in n.keywords if k.arg not in ("said", "headers", "extra")
            ]
            given += [v for a in given if isinstance(a, ast.Dict) for v in a.values]
            if name == "relay" or any(k.arg == "said" for k in n.keywords):
                if rel not in SAID_FILES:
                    wrong.append(f"{rel}:{n.lineno}: words from elsewhere, not listed")
                continue
            if any(_words(a) for a in given):
                wrong.append(f"{rel}:{n.lineno}: {ast.unparse(n)[:90]}")
    assert not wrong, "a call site names a code and its values (S17.3.11):\n" + "\n".join(wrong)


def _named(n: ast.Call, name: str) -> tuple[str, set[str]] | None:
    """A call's literal code and the value names it gives, when both are written at it."""
    code_at = 1
    if len(n.args) <= code_at or not isinstance(n.args[code_at], ast.Constant):
        return None
    code = n.args[code_at].value
    if name == "refuse":
        if any(k.arg is None for k in n.keywords):
            return None
        return code, {k.arg for k in n.keywords}
    third = (
        n.args[2]
        if len(n.args) > 2
        else next((k.value for k in n.keywords if k.arg == "values"), None)
    )
    if third is None:
        return code, set()
    if not isinstance(third, ast.Dict) or None in third.keys:
        return None
    return code, {k.value for k in third.keys}


def test_each_call_site_gives_the_values_its_template_names():
    """A value its code's template names, not given, would fail when the words are made."""
    wrong = []
    for f in sorted(SERVER.rglob("*.py")):
        rel = f.relative_to(SERVER).as_posix()
        if rel == "messages.py" or rel.startswith("dev/"):
            continue
        for n in ast.walk(ast.parse(f.read_text())):
            name = getattr(
                getattr(n, "func", None), "id", getattr(getattr(n, "func", None), "attr", "")
            )
            if (
                not isinstance(n, ast.Call)
                or name not in CALLS - {"relay"}
                or rel == "ledger/lots.py"
            ):
                continue
            if any(k.arg == "said" for k in n.keywords) or not (got := _named(n, name)):
                continue
            code, given = got
            if isinstance(code, str) and code in words.TABLE and words.MESSAGES.names(code) - given:
                wrong.append(
                    f"{rel}:{n.lineno}: {code} needs {sorted(words.MESSAGES.names(code) - given)}"
                )
    assert not wrong, "\n".join(wrong)


# The places the browser puts words for a person to read, as test_refusal_wording finds them.
UI_PLACES = re.compile(
    r"\b(?:error|refused)\s*:\s*['\"`][A-Z]|\.refuse\(\s*[^,()]+,\s*['\"`][A-Z]"
    r"|\b(?:setMark|problems\.push)\(\s*['\"`][A-Z]|\bformError\s*=\s*['\"`][A-Z]"
    r"|\bnew Error\(\s*['\"`][A-Z]|\bmessage\s*:\s*['\"`][A-Z]"
    # A check that returns its refusal's words: "Must be …", "This field is required."
    r"|\breturn\s+['\"`](?:Must|This field|At most|At least|Cannot|Not a |No such|Too )"
)


def test_no_browser_call_site_passes_words():
    """The app's code, not the kit's pages, which show its components with words of their own."""
    wrong = [
        f"{rel}:{src.count(chr(10), 0, m.start()) + 1}"
        for rel, src in _ui_sources()
        if rel not in UI_WORDS and not rel.startswith("kit/pages/")
        for m in UI_PLACES.finditer(src)
    ]
    assert not wrong, "the browser's words come from text(code, values) (S17.3.11):\n" + "\n".join(
        wrong
    )


def test_each_listed_place_still_makes_its_own_words():
    sources = dict(_ui_sources())
    assert all(UI_PLACES.search(sources[f]) for f in UI_WORDS), "take it off UI_WORDS"
    literals = _server_literals()
    assert {c for c in SAID_CODES if c in literals} == SAID_CODES, "take it off SAID"


# ---------- both formatters alike ----------


# A duration's and a percent's values at their edges: each unit's first and last, a fraction of
# a second, a tie, a negative, a value written with an exponent.
TYPE_TURNS = {
    "duration": (
        0,
        1,
        59,
        60,
        61,
        119,
        120,
        3599,
        3600,
        3661,
        86399,
        86400,
        604799,
        604800,
        1_000_000,
        604_800_000,
        Decimal("90.7"),
    ),
    "percent": (0, 0.005, 0.015, Decimal("0.125"), 1, -0.05, 12.345, 1e-7, "0.999"),
}


def _samples(code: str, template: str | None = None) -> list[dict]:
    """Values for a code's template (the server's table's, or the one given: another program's,
    S17.3.11): one of each kind, then each plural category and each select case in turn, so
    every branch is rendered."""
    base, turns = {}, []

    def walk(nodes):
        for n in nodes:
            if not isinstance(n, tuple):
                continue
            if n[0] == "arg":
                base.setdefault(n[1], "…")
            elif n[0] == "typed":
                kind = n[2]
                base.setdefault(
                    n[1],
                    {
                        "number": 1234.5,
                        "money": Decimal("-1234.5"),
                        "date": "2026-10-14",
                        "list": [
                            {"code": "entry.name", "values": {"name": "a"}},
                            {"code": "entry.year-move", "values": {"year": 2026, "move": "-5"}},
                        ],
                        "duration": 7200,
                        "percent": 0.405,
                    }[kind],
                )
                # Each unit's edges, both formatters alike (S17.3.11).
                turns.extend((n[1], v) for v in TYPE_TURNS.get(kind, ()))
            elif n[0] == "plural":
                base.setdefault(n[1], 3)
                turns.extend(
                    (n[1], v) for v in (1, 3, *(float(k[1:]) for k in n[2] if k.startswith("=")))
                )
            elif n[0] == "select":
                base.setdefault(n[1], "other-case")
                turns.extend((n[1], k) for k in n[2])
            if n[0] == "tag":
                walk(n[2])
            elif n[0] in ("plural", "select"):
                for sub in n[2].values():
                    walk(sub)

    walk(messages.parse(template if template is not None else words.TABLE[code]))
    return [base] + [{**base, k: v} for k, v in turns]


def _plain(parts):
    """The pieces with no style where a money value has none (JSON's null, JavaScript's
    undefined)."""
    return [
        p
        if isinstance(p, str)
        else {
            k: _plain(v) if k == "parts" else v
            for k, v in p.items()
            if not (k == "style" and v is None)
        }
        for p in parts
    ]


def test_both_formatters_render_the_whole_table_alike(tmp_path: Path):
    asked, want = [], []
    for code in sorted(words.TABLE):
        for values in _samples(code):
            asked.append({"code": code, "values": words.wire(code, values)})
            want.append({"text": words.text(code, values), "parts": words.wire_parts(code, values)})
    given = tmp_path / "asked.json"
    given.write_text(json.dumps(asked, default=str))
    # The server's codes of the one file, as the browser's formatter takes a table.
    table = tmp_path / "table.json"
    table.write_text(json.dumps(words.TABLE))
    deno = next(paths.WEB.glob(".tools/deno-*/deno"))
    tags = json.loads(words.TABLE_FILE.read_text())["tags"]
    code = (
        "import { formatter } from './kit/words.js';"
        f"const table = JSON.parse(Deno.readTextFileSync({json.dumps(str(table))}));"
        f"const f = formatter(table, {json.dumps(tags)});"
        f"const asked = JSON.parse(Deno.readTextFileSync({json.dumps(str(given))}));"
        "console.log(JSON.stringify(asked.map((a) => "
        "({ text: f.text(a.code, a.values), parts: f.parts(a.code, a.values) }))));"
    )
    run = [
        str(deno),
        "eval",
        "--config",
        "deno.json",
        "--import-map",
        "tests/import_map.json",
        code,
    ]
    out = subprocess.run(run, cwd=UI, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert len(got) == len(want)
    differ = [
        f"{a['code']} {a['values']}: {w['text']!r} / {g['text']!r}"
        for a, w, g in zip(asked, want, got, strict=True)
        if w["text"] != g["text"] or _plain(w["parts"]) != _plain(g["parts"])
    ]
    assert not differ, "the formatters differ:\n" + "\n".join(differ[:40])


def test_an_answer_carries_the_words_beside_the_code_and_its_values():
    """The one place a problem's words are made (S17.3.11): its answer, for a reader of the
    API or MCP, holds the sentence; the browser makes the same from the code and values. At
    its field a refusal opens with its subject; the problem's own words stand away from it, the
    field's label in the subject's place (S12.15.4)."""
    body = errors.problem_body(
        422, "amount-mismatch", {"amount": Decimal("1234.5")},
        [errors.FieldError("tradeAmount", "amount-mismatch", {"amount": Decimal("1234.5")})],
    )  # fmt: skip
    assert body["detail"] == "Trade amount must match the trade, which comes to $1,234.50"
    assert body["values"] == {"amount": Decimal("1234.50")}
    amount = {"value": "amount", "text": "$1,234.50", "type": "money", "style": None}
    rest = [" must match the trade, which comes to ", amount]
    assert body["parts"] == [{"tag": "subject", "parts": ["Trade amount"]}, *rest]
    assert body["errors"] == [
        {"field": "tradeAmount", "code": "amount-mismatch",
         "message": "Amount must match the trade, which comes to $1,234.50",
         "values": {"amount": Decimal("1234.50")},
         "parts": [{"tag": "subject", "parts": ["Amount"]}, *rest]}
    ]  # fmt: skip
    said = errors.problem_body(502, "unreachable", said="The server did not answer.")
    assert said["detail"] == "The server did not answer." and "values" not in said


# ---------- our copy's refusals, and the project's types ----------


def test_the_copy_refuses_a_table_it_cannot_make_words_of():
    """Our copy of agents' formatter refuses at load what it could not say: a type named as a
    built-in, a type given no function, tags given as one name; and when the words are made,
    a number that is not finite, or a code not in the table."""
    with pytest.raises(messages.MessageError, match="built in"):
        messages.Messages({"a": "x"}, types={"number": lambda v, s: str(v)})
    with pytest.raises(messages.MessageError, match="function"):
        messages.Messages({"a": "x"}, types={"money": "dollars"})
    with pytest.raises(messages.MessageError, match="list of names"):
        messages.Messages({"a": "x"}, tags="b")
    table = messages.Messages({"n": "{n, number}", "b": "A", "a": "{x} and {y}"})
    with pytest.raises(messages.MessageError, match="finite"):
        table.format("n", {"n": Decimal("NaN")})
    for ask in (table.format_parts, table.names):
        with pytest.raises(messages.MessageError, match="no message"):
            ask("nope")
    assert table.codes() == ["a", "b", "n"]
    assert table.names("a") == {"x", "y"}
    assert messages.format_template("{n, plural, one {# lot} other {# lots}}", {"n": 3}) == "3 lots"


# A percent's places at their edges (J3): a tie each way, a last place at 9, a whole one, a
# negative, one far below a place; kit/words.test.js holds the browser's to the same words.
PERCENT_PLACES = ("0.1255", "0.1245", "0.99999", "0.5", "-0.0125", "1e-7", "12.345")
PERCENT_AT_MOST_ONE = ["12.6%", "12.4%", "100%", "50%", "−1.2%", "0%", "1,234.5%"]
PERCENT_EXACTLY_TWO = ["12.55%", "12.45%", "100.00%", "50.00%", "−1.25%", "0.00%", "1,234.50%"]


def test_the_projects_types_write_each_style_and_refuse_any_other():
    """S17.3.11: {a, money} as a form shows it, whole, signed and signed-whole; {d, date}; any
    other style refused when the words are made."""
    assert words._money("1234.5", None) == "$1,234.50"
    assert words._money("1234.5", "whole") == "$1,235"
    assert words._money("-1234.5", "signed-whole") == "−$1,235"
    assert words._money("12", "signed") == "+$12.00"
    with pytest.raises(ValueError, match="no money style"):
        words._money(1, "round")
    assert words._date("2026-10-14T09:00:00", None) == "Oct 14, 2026"
    with pytest.raises(ValueError, match="no date style"):
        words._date("2026-10-14", "long")
    # A duration in seconds, exactly, in whole units largest first (test_duration's cases)
    assert [words._duration(s, None) for s in (1, 119, 3600, 5400, 187200)] == [
        "1 second", "1 minute 59 seconds", "1 hour", "1 hour 30 minutes", "2 days 4 hours"
    ]  # fmt: skip
    for style in ("typed", "long"):
        with pytest.raises(ValueError, match="no duration style"):
            words._duration(60, style)
    for wrong in (-1, True, float("nan")):
        with pytest.raises(ValueError, match="number of seconds"):
            words._duration(wrong, None)
    # A fraction as a whole percent, half to even, on its decimal digits
    assert [words._percent(p, None) for p in (0.405, 0.125, 0.135, 1, -0.05)] == [
        "40%", "12%", "14%", "100%", "−5%"
    ]  # fmt: skip
    # At a skeleton's places (J3), rounded on the digits the reader sees: at most one, exactly
    # two, half up where the skeleton says so; kit/words.js is held to the same (words.test.js)
    assert [words._percent(p, "::.#") for p in PERCENT_PLACES] == PERCENT_AT_MOST_ONE
    assert [words._percent(p, "::.00") for p in PERCENT_PLACES] == PERCENT_EXACTLY_TWO
    assert words._percent("0.1245", "::.# rounding-mode-half-up") == "12.5%"
    for style in ("signed", "::.#x", "::"):
        with pytest.raises(ValueError, match="no percent style"):
            words._percent(0.5, style)
    for wrong in (True, float("inf")):
        with pytest.raises(ValueError, match="a fraction"):
            words._percent(wrong, None)


# The words of the templates the tests elsewhere check by code and values (D5, N6, E3.5): the
# giving, gift and loan alerts, the Dashboard's Needs Attention headlines, a field's bound.
def _month(month: int, now: str = "yes") -> list:
    return [{"code": "entry.month", "values": {"month": month, "year": 2026, "now": now}}]


WORDS = [
    ("alert.pledge-title", {"name": "Food Bank"}, "Your pledge to Food Bank is due"),
    ("alert.pledge-about", {"first": _month(9), "last": _month(9), "range": "no"},
     "for September"),
    ("alert.pledge-about", {"first": _month(9), "last": _month(10), "range": "yes"},
     "for September to October"),
    ("alert.pledge-about", {"first": [{"code": "entry.pledge-year", "values": {"year": 2025}}],
                            "last": [], "range": "no"}, "for 2025"),
    ("headline.gift-title", {"name": "Lisa Doe's birthday", "days": 9},
     "Lisa Doe's birthday in 9 days"),
    ("alert.gift-about", {"missing": "no gift yet"}, "no gift yet"),
    ("alert.balance-mismatch-title", {"account": "Car"},
     "Car: the balance disagrees with the institution's"),
    ("alert.balance-mismatch-about", {"since": "2026-10-12"}, "since Oct 12, 2026"),
    ("headline.gift-due", {"name": "Lisa Doe's birthday", "days": 9, "missing": "no gift yet"},
     "Lisa Doe's birthday in 9 days, no gift yet"),
    ("headline.giving-behind", {"behind": "865.00", "share": "0"},
     "Giving is $865 behind pace · 0% of the target"),
    ("headline.giving-behind", {"behind": "1.00", "share": "0.72"},
     "Giving is $1 behind pace · 72% of the target"),
    ("headline.uncategorized", {"n": 1}, "1 transaction to categorize"),
    ("headline.basis-missing", {"n": 2}, "2 lots without a cost basis"),
    ("headline.connection-failing", {"label": "A bank", "needs": "yes"}, "A bank needs a sign-in"),
    ("headline.connection-failing", {"label": "B bank", "needs": "no"}, "B bank is failing"),
    ("headline.anchor-overdue", {"account": "C Late", "statement": "the August statement"},
     "C Late: the August statement is overdue"),
    ("headline.valuation-old", {"account": "F Coins", "n": 1},
     "F Coins: 1 valuation over a year old"),
    ("headline.filing-overdue", {"where": "state", "place": "Ohio", "year": 2025},
     "Ohio return for 2025 is past its due date"),
    ("headline.source-failing", {"source": "Tiingo"}, "Tiingo is failing"),
    ("value-above-max", {"max": "500"}, "Value must be at most 500"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("code", "values", "said"), WORDS, ids=[f"{w[0]}-{i}" for i, w in enumerate(WORDS)]
)
def test_the_words_of_each_template_tests_check_by_code(code, values, said):
    """Each once, here: the tests of the alerts, the Dashboard and the kit's fields check these
    by their code and values."""
    assert words.text(code, values) == said


def test_a_template_names_each_value_in_one_style():
    """Both formatters key a code's money style by its value's name (`words._typed`, the
    browser's pieces), so `{a, money}` in one branch and `{a, money, signed}` in another would
    draw one of them in the other's style: agents' formatter refuses such a table when it loads,
    so every table here loads only while each value has one type and style."""
    sample = {"zz-two": "{n, plural, one {{a, money}} other {{a, money, signed}}}"}
    with pytest.raises(messages.MessageError, match="two styles"):
        messages.Messages(sample, types=words.TYPES)


def test_an_answers_pieces_style_money_inside_a_tag(monkeypatch):
    """S17.3.11: a money piece keeps its style however deep in the words, a tag's included."""
    table = {"zz-tagged": "Owed <b>{a, money, whole}</b>, {n, plural, one {# day} other {# days}}"}
    monkeypatch.setattr(words, "TABLE", table)
    monkeypatch.setattr(words, "MESSAGES", messages.Messages(table, types=words.TYPES, tags=["b"]))
    got = words.wire_parts("zz-tagged", {"a": 5, "n": 2})
    assert got[1] == {
        "tag": "b",
        "parts": [{"value": "a", "text": "$5", "type": "money", "style": "whole"}],
    }
    rest = "".join(p if isinstance(p, str) else p["text"] for p in got[2:])
    assert got[0] == "Owed " and rest == ", 2 days"


@pytest.mark.parametrize(
    ("kind", "ctx"),
    [("too_short", {"min_length": "two"}), ("too_short", {})],
    ids=["bound-not-a-number", "bound-missing"],
)
def test_a_model_refusal_without_its_bound_is_said_as_any_other(kind, ctx):
    """A bound that is no number, or one its words name and the library did not give, is not
    said: the refusal is the plain one, never words with a value missing."""
    got = errors.model_refusal("name", kind, ctx)
    assert (got.field, got.code, got.values) == ("name", "input.value-invalid", {})


def test_a_stored_message_is_made_again_while_it_fits_else_read_by_its_stored_words():
    """S17.3.11: a row keeps its code, its values and the words made when it was stored; it is
    read by the table while the table has the code and the values fit its template, else by
    those words: a retired code, or values its template no longer takes all of."""
    from moolakata import said

    code, values, text = said.kept(said.Said("file-column-missing", {"column": "Date"}))
    assert text == words.text("file-column-missing", {"column": "Date"})
    assert said.stored(code, values, text) == said.Said("file-column-missing", {"column": "Date"})
    assert said.stored("zz-retired", values, text) == text, "a code the table no longer has"
    assert said.stored(code, "{}", text) == text, "values that no longer fit its template"
    assert said.stored(None, "{}", None) is None


# ---------- the questions a change asks ----------

# A value a question names that is an amount or a date is typed, so the screen draws it as one
# (S12.3): by the names those values take.
TYPED_NAMES = {"held": "money", "statement": "date", "date": "date", "month": "date"}


def test_every_question_is_in_the_table_with_answers_it_offers_and_each_answer_is_used():
    from moolakata import questions

    asked = {c for c in words.TABLE if c.startswith("question.")}
    assert asked == set(questions.ANSWERS), sorted(asked ^ set(questions.ANSWERS))
    offered = {a for answers in questions.ANSWERS.values() for a in answers}
    shared = {c for c in words.TABLE if c.startswith("answer.")}
    assert offered == shared, sorted(offered ^ shared)
    for code, answers in questions.ANSWERS.items():
        assert answers and len(set(answers)) == len(answers), code
        assert re.fullmatch(r"question\.[a-z]+(-[a-z]+)+", code), code
    for a in shared:
        # An answer reads as its button: a command in Title Case (R3.13).
        assert re.fullmatch(r"([A-Z][a-z]+)( [A-Z][a-z]+)*", words.text(a)), a


def test_a_question_says_what_will_change_then_what_it_means_its_values_as_parts():
    """*<what will change>? <what it means>* (S12.15.4): one question mark, ending the first part,
    words after it, no final period; an amount or a date a value of its type."""
    for code in sorted(c for c in words.TABLE if c.startswith("question.")):
        for v in _samples(code):
            said = words.text(code, v)
            change, _, means = said.partition("? ")
            assert change and means and "?" not in means, (code, said)
            assert not said.endswith("."), (code, said)
        typed = words._typed(code)
        for name, kind in TYPED_NAMES.items():
            if name in words.MESSAGES.names(code):
                assert typed.get(name, ("",))[0] == kind, (code, name)


@pytest.mark.parametrize(
    ("entity", "name"),
    [("Alert", "title"), ("Alert", "about"), ("Alert", "resolution"), ("Link", "lastError"),
     ("Link", "refusal"), ("LinkFile", "error"),
     ("QueuedEmail", "error"), ("Connection", "message"), ("Courier", "lastError"),
     ("ImportLeftOut", "reason"), ("Document", "readError")],
)  # fmt: skip
def test_a_rows_message_retired_or_no_longer_fitting_reads_by_its_stored_words(
    entity, name, monkeypatch
):
    """S17.3.11, schema.md §11: each stored message keeps its three columns; read by the table
    while it makes them, by the words stored once its code leaves the table or its template
    takes a value the row lacks, and none once cleared."""
    from types import SimpleNamespace

    from moolakata import said
    from moolakata.store.tables import metadata

    assert {f"{name}Code", f"{name}Values", f"{name}Text"} <= set(metadata.tables[entity].c.keys())
    row = SimpleNamespace()
    said.keep(row, name, said.Said("file-column-missing", {"column": "Date"}))
    assert said.read(row, name) == said.Said("file-column-missing", {"column": "Date"})
    stored = getattr(row, f"{name}Text")
    assert stored == words.text("file-column-missing", {"column": "Date"})
    monkeypatch.setattr(words.MESSAGES, "names", lambda code: {"column", "more"})
    assert said.read(row, name) == stored, "its template now takes a value the row lacks"
    monkeypatch.undo()
    monkeypatch.delitem(words.TABLE, "file-column-missing")
    assert said.read(row, name) == stored, "its code retired from the table"
    assert said.read_text(row, name) == stored
    said.keep(row, name, None)
    assert said.read(row, name) is None and getattr(row, f"{name}Values") == "{}"


def test_words_from_outside_the_table_are_kept_as_they_came():
    """S17.3.11: a linked server's, Courier's or a library's words are one value, verbatim; an
    error is kept by its own code and values, or by the words it came with."""
    from moolakata import said
    from moolakata.links.changes import ChangeError

    assert said.given("it said so").plain() == "it said so"
    assert said.of(ChangeError("change-worker-stopped", deaths=3)) == said.Said(
        "change-worker-stopped", {"deaths": 3}
    )
    assert said.of(ChangeError("change-worker-refused", said="its own")) == said.given("its own")
    assert said.of(ValueError("a library's words")) == said.given("a library's words")
    assert said.written(None) is None and said.written("kept") == "kept"


def test_an_errors_words_are_read_one_way_as_a_row_keeps_them_and_as_a_lists_entry():
    """S17.3.11: `entry_of` is `of` as an entry of a list value, for every kind of error: the
    table's by its reason, else its code; words it came with; its `message`; its text. A code
    that is no string never reaches the table."""
    from moolakata import said
    from moolakata.courier.client import CourierError
    from moolakata.links.changes import ChangeError

    class Numbered(Exception):
        code, message = 404, "Not Found"

    class Reasoned(Exception):
        def __init__(self) -> None:
            self.reason, self.code, self.values = "change-worker-stopped", "ignored", {"deaths": 2}

    cases = [
        (ChangeError("change-worker-stopped", deaths=3),
         said.Said("change-worker-stopped", {"deaths": 3})),
        (Reasoned(), said.Said("change-worker-stopped", {"deaths": 2})),
        (ChangeError("change-worker-refused", said="its own"), said.given("its own")),
        (CourierError("refused", said="Courier's own"), said.given("Courier's own")),
        (Numbered("ignored"), said.given("Not Found")),
        (ValueError("a library's words"), said.given("a library's words")),
    ]  # fmt: skip
    for e, want in cases:
        assert said.of(e) == want, e
        assert said.entry_of(e) == words.entry(want.code, **want.values), e


# ---------- Activity's kinds ----------


def _recorded_kinds() -> tuple[set[str], list[str]]:
    """Each kind the server's code passes to `activity.record`, followed to its constants: a
    constant, either branch of a conditional, a literal dict's values, a local's values, or a
    parameter of the function around it (alone or in an f-string), followed in turn at each
    call of that function (its own module's, else any), its default where a call leaves it
    out; a host event's kind, each kind a host command queues (`queue_host_event`). And each
    call it could not follow."""
    trees = {
        f.relative_to(SERVER).as_posix(): ast.parse(f.read_text()) for f in SERVER.rglob("*.py")
    }
    # Each call with the function around it; each function with its module.
    calls: dict[tuple[str, str], list[tuple[ast.Call, ast.AST | None]]] = {}
    home: dict[int, str] = {}
    records: list[tuple[str, ast.Call, ast.AST | None]] = []

    def visit(rel: str, node: ast.AST, fn: ast.AST | None) -> None:
        for ch in ast.iter_child_nodes(node):
            inner = ch if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if inner is ch:
                home[id(ch)] = rel
            if isinstance(ch, ast.Call):
                name = getattr(ch.func, "id", getattr(ch.func, "attr", ""))
                calls.setdefault((rel, name), []).append((ch, fn))
                calls.setdefault(("", name), []).append((ch, fn))
                if name == "record" and ast.unparse(getattr(ch.func, "value", ch.func)) == (
                    "activity"
                ):
                    records.append((rel, ch, fn))
            visit(rel, ch, inner)

    for rel, tree in trees.items():
        visit(rel, tree, None)

    def given(fn, param: str) -> list[tuple] | None:
        """What a name in a function may hold, each with the function it is read in."""
        a = fn.args
        positional = [x.arg for x in a.posonlyargs + a.args]
        if param not in positional and param not in [x.arg for x in a.kwonlyargs]:
            assigned = [
                n.value
                for n in ast.walk(fn)
                if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == param for t in n.targets)
            ]
            return [(v, fn) for v in assigned] or None
        defaults = dict(
            zip(positional[len(positional) - len(a.defaults) :], a.defaults, strict=True)
        )
        defaults |= {
            x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is not None
        }
        at = positional.index(param) if param in positional else None
        if at is not None and positional[:1] == ["self"]:
            at -= 1
        out = []
        for c, caller in calls.get((home[id(fn)], fn.name)) or calls.get(("", fn.name), []):
            kw = next((k.value for k in c.keywords if k.arg == param), None)
            arg = (
                kw
                if kw is not None
                else (c.args[at] if at is not None and at < len(c.args) else None)
            )
            if arg is None and param in defaults:
                out.append((defaults[param], fn))
            elif arg is None:
                return None
            else:
                out.append((arg, caller))
        return out or None

    def follow(e, fn, depth: int = 0) -> set[str] | None:
        if depth > 8:
            return None
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            return {e.value}
        parts: list[tuple] = []
        if isinstance(e, ast.IfExp):
            parts = [(e.body, fn), (e.orelse, fn)]
        elif isinstance(e, ast.Subscript) and isinstance(e.value, ast.Dict):
            parts = [(v, fn) for v in e.value.values]
        elif isinstance(e, ast.Name) and fn is not None:
            parts = given(fn, e.id) or []
        elif isinstance(e, ast.JoinedStr) and len(e.values) == 2:
            head, part = e.values
            if isinstance(head, ast.Constant) and isinstance(part, ast.FormattedValue):
                rest = follow(part.value, fn, depth + 1)
                return None if rest is None else {head.value + r for r in rest}
        got = [follow(x, at, depth + 1) for x, at in parts]
        return set().union(*got) if got and None not in got else None

    queued = set()
    for c, _ in calls.get(("", "queue_host_event"), []):
        queued |= follow(c.args[1], None) or set()
    kinds: set[str] = set()
    unfollowed: list[str] = []
    for rel, c, fn in records:
        if rel.startswith("dev/"):
            continue
        kind = c.args[1] if len(c.args) > 1 else None
        if rel == "runtime.py" and "kind" in ast.unparse(kind or c):
            kinds |= queued  # a host event's, as its command queued it (S15.6)
            continue
        got = follow(kind, fn) if kind is not None else None
        if got is None:
            unfollowed.append(f"{rel}:{c.lineno}")
        else:
            kinds |= got
    return kinds, unfollowed


def test_every_activity_kind_the_code_records_has_its_words():
    """F3, S10.8: each kind the code records is one of Activity's kinds, its words an entry of
    the one file, so `activity.unknown` is reached only by a kind the code no longer records
    (an old row's); and each of Activity's kinds is one the code records."""
    kinds, unfollowed = _recorded_kinds()
    assert not unfollowed, "follow each to its constants, or name the kind outright"
    assert len(kinds) > 100, "the scan found the record calls"
    assert not kinds - set(activity.KINDS), sorted(kinds - set(activity.KINDS))
    assert all(activity.code_of(k) in words.TABLE for k in activity.KINDS)
    assert not set(activity.KINDS) - kinds, sorted(set(activity.KINDS) - kinds)
