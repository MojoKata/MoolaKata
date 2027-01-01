"""A refusal says what is wrong and what is needed (requirements R3.11, S12.15.4): "Must be a
whole number.", "At most 2 places.", "Unsupported segwit version (0 and 1 are supported).",
never the bare form that only names what is wanted ("A name.", "One of the palette's colors.").
Every rejection is held to it, a field's refusal and any other: a problem's detail (a copy that
is locked, a session that has expired) and a file that cannot be read. The message table holds
most (S17.3.11): each template is rendered for every plural category and select case, its values
`…`, and checked. The words still made elsewhere are gathered from the source: the server's by
its syntax tree (each `refuse(…)`, `FieldError(…)`,
`Refused(…)`, `Problem(…)`'s detail, `ReadError(…)`, setting's `Invalid(…)`, duration's
`DurationError(…)` and save rule's refusal, followed to the constant, the variable, the dict or
the helper's return that holds them), and the browser's by the places a refusal is written (an
`error:` or `refused:`, a record's `refuse(…)`, a mark set, a form's own problem, and the checks
of the kinds of value and of notes). Each holds one of the words that point at a problem, names
its object before any pronoun refers to it ("Cannot delete this category: it is …", never
"Cannot delete it: …"), and none names the product: a refusal says what is not accepted, not who
refuses it."""

import ast
import json
import re
from pathlib import Path

import pytest

from moolakata import errors, messages, paths, words
from moolakata.auth import passwords

# The words that point at a problem, as whole words in any case. Each is here because good
# refusals need it; a new one is a choice made here.
PROBLEM_WORDS = (
    "must",  # what is needed: "Must be a whole number."
    "required",  # a blank: "This field is required.", "Portfolio is required."
    "at most",  # a limit: "At most 2 places."
    "at least",  # a limit: "At least 8."
    "too",  # past a limit: "Too large: …", "Too many: …"
    "invalid",  # what doesn't read: "Invalid characters (allowed: …)"
    "unsupported",  # what reads but isn't taken: "Unsupported segwit version (…)"
    "not",  # "Not a setting.", "Not now: …"
    "no",  # "No such transaction."
    "cannot",  # an action refused: "Cannot change an account's type.", its why after a colon
    # ("Cannot remove this line: it is …")
    "already",  # a clash: "Already taken: …"
    "only",  # who or what may: "Only admins merge categories."
    "empty",  # "Empty file: choose one with something in it."
    "locked",  # a state that stops it: "The server is locked: unlock it first."
    "disabled",  # "This account is disabled: ask an admin to enable it."
    "expired",  # "That upload has expired: choose the file again."
    "changed",  # a stale copy: "This tag changed since you read it: reload it and try again."
    "refused",  # an action refused: "Save refused: …", "Request refused: …"
    "failed",  # an action that failed: "Request failed: the server met an error"
    "never",  # what is never so: "Lot is never picked: this was sold at average cost"
    "needs",  # what a value needs first: "Enabled needs Tiingo's key set first"
)
PROBLEM = re.compile(r"(?i)\b(?:" + "|".join(re.escape(w) for w in PROBLEM_WORDS) + r")\b")
PRODUCT = "MoolaKata"
# An action refused that names its object only as a pronoun: "Cannot delete it: this category
# is …" reads backwards; the object comes first (R3.11).
PRONOUN_FIRST = re.compile(r"(?i)^(?:cannot\s+\w+\s+(?:it|them)|it|its|they|their|them)\b")
# Where in a file the words put in belong, before them: "Row 3: …".
PLACE = re.compile(r"^(?:Row|Line) …: ")


def fault(text: str) -> str | None:
    """Why a refusal's words are wrong, or None. Words made only of what is put in them (`…:
    …`, `Row …: …`) are checked where those are written."""
    if PRODUCT in text:
        return "names the product"
    if PRONOUN_FIRST.search(text):
        return "names its object after a pronoun"
    own = PLACE.sub("", text)
    if re.search(r"[A-Za-z]{2}", own.replace("…", "")) and not PROBLEM.search(own):
        return "names no problem"
    return None


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Must be a whole number.", None),
        ("At most 2 places.", None),
        ("Unsupported segwit version (0 and 1 are supported).", None),
        ("Bitcoin testnet keys are unsupported: use mainnet only.", None),
        ("Cannot change an account's type.", None),
        ("This field is required.", None),
        ("Cannot delete this trade: it came with the assignment of ….", None),
        ("That code is not right.", None),
        ("…: …", None),  # all its words are put in: checked where they are written
        ("Row …: …", None),  # a place in a file, then words put in
        ("Row …: the amount is blank.", "names no problem"),
        ("Cannot delete this category: it is used.", None),
        ("Cannot delete it: this category is used.", "names its object after a pronoun"),
        ("Cannot change them: they are fixed.", "names its object after a pronoun"),
        ("It changed since you read it.", "names its object after a pronoun"),
        ("The server is locked: unlock it first.", None),
        ("A name.", "names no problem"),
        ("One of the palette's colors.", "names no problem"),
        ("Zero or more.", "names no problem"),
        ("Nothing of it is held here.", "names no problem"),  # "no" is a whole word only
        ("A key MoolaKata cannot read.", "names the product"),
    ],
)
def test_fault(text, want):
    assert fault(text) == want


# ---------- the server's ----------

SERVER = paths.PACKAGE
CALLS = {"refuse", "FieldError", "Refused", "Invalid"}
RULES = {"Via", "ByKind"}
# A typed duration's refusal, handed on as its words (S12.13), and a file that cannot be read,
# its words said as they are (an import's, a document's), and a linked server's change or
# file refused, its words recorded on the link and told to its source (S11.7).
# A reason another message gives (said.Reason: why a release could not be fetched, why a host
# is refused, why a source failed), its code first.
WORDS_FIRST = {"DurationError", "ReadError", "ChangeError", "AttestError", "BundleError",
               "FetchError", "EgressRefused", "SourceError", "NotListed"}  # fmt: skip
# A problem's detail, its third: (status, code, detail, …), the words of every other rejection.
DETAIL = {"Problem", "WindowError"}
SAID = {"said", "Said"}


class Source:
    """The server's modules, read once: their constants and functions by name, for following a
    refusal's words to where they are written."""

    def __init__(self, root: Path):
        self.root = root
        self.texts = {f: f.read_text() for f in sorted(root.rglob("*.py"))}
        self.trees = {f: ast.parse(t) for f, t in self.texts.items()}
        self.consts: dict[str, list[tuple[Path, ast.expr]]] = {}
        self.funcs: dict[str, list[tuple[Path, ast.AST]]] = {}
        for f, tree in self.trees.items():
            for n in tree.body:
                if (
                    isinstance(n, ast.Assign)
                    and len(n.targets) == 1
                    and isinstance(n.targets[0], ast.Name)
                ):
                    self.consts.setdefault(n.targets[0].id, []).append((f, n.value))
                # A module's helper, never a method: a method's name (get, read) is no clue.
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.funcs.setdefault(n.name, []).append((f, n))

    def leaves(self, f: Path, n: ast.AST, fn: ast.AST | None, depth: int = 0) -> list:
        """The string nodes the words `n` may be: a literal, an f-string or a sum of them, through
        a ternary, an `or`, `said(…)`, `.format(…)`, a dict's `.get(…)`, a variable of its
        function, a constant, or a module's helper's returns."""
        if depth > 3:
            return []
        if isinstance(n, (ast.JoinedStr, ast.BinOp)) or (
            isinstance(n, ast.Constant) and isinstance(n.value, str)
        ):
            return [(f, n)]
        if isinstance(n, ast.IfExp):
            return self.leaves(f, n.body, fn, depth) + self.leaves(f, n.orelse, fn, depth)
        if isinstance(n, ast.BoolOp):
            return [x for v in n.values for x in self.leaves(f, v, fn, depth)]
        if isinstance(n, ast.Dict):
            return [x for v in n.values for x in self.leaves(f, v, fn, depth)]
        if isinstance(n, ast.Subscript):
            # Words by a key: message[word], where message is a dict of them.
            return self.leaves(f, n.value, fn, depth)
        if isinstance(n, ast.Call):
            name = n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", None)
            if name in SAID and n.args:
                return self.leaves(f, n.args[0], fn, depth)
            if name == "format" and isinstance(n.func, ast.Attribute):
                return self.leaves(f, n.func.value, fn, depth)
            if name == "get" and isinstance(getattr(n.func, "value", None), ast.Dict):
                # Words by a key, with a default: {"wedding": "…"}.get(kind, "…")
                return [
                    x
                    for v in n.func.value.values + n.args[1:]
                    for x in self.leaves(f, v, fn, depth)
                ]
            return [
                x
                for g, d in self.funcs.get(name, [])
                for r in ast.walk(d)
                if isinstance(r, ast.Return) and r.value is not None
                for x in self.leaves(g, r.value, d, depth + 1)
            ]
        if isinstance(n, ast.Name):
            out = []
            for a in ast.walk(fn) if fn is not None else ():
                if isinstance(a, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == n.id for t in a.targets
                ):
                    out += self.leaves(f, a.value, fn, depth + 1)
                if isinstance(a, ast.NamedExpr) and a.target.id == n.id:  # if (why := …)
                    out += self.leaves(f, a.value, fn, depth + 1)
            for g, v in self.consts.get(n.id, []) if not out else ():
                if g == f:
                    out += self.leaves(g, v, None, depth + 1)
            if not out and isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out = self.passed(f, fn, n.id, depth)
            return out
        if isinstance(n, ast.Attribute) and n.attr.isupper():
            return [x for g, v in self.consts.get(n.attr, []) for x in self.leaves(g, v, None)]
        return []

    def passed(self, f: Path, fn, param: str, depth: int) -> list:
        """The words a helper's caller passes as its parameter `param`, at each call of it in
        its module: `_num(inputs, "fees", 0, 10, e, "Must be …")`."""
        names = [a.arg for a in fn.args.posonlyargs + fn.args.args]
        at = names.index(param) if param in names else None
        # Its default, when it has one: `words: str = "Must be …"`
        a = fn.args
        defaults = dict(zip(names[len(names) - len(a.defaults) :], a.defaults, strict=True))
        defaults |= {
            k.arg: d for k, d in zip(a.kwonlyargs, a.kw_defaults, strict=True) if d is not None
        }
        out = self.leaves(f, defaults[param], fn, depth + 1) if param in defaults else []
        for caller, call in _calls(self.trees[f]):
            if getattr(call.func, "id", getattr(call.func, "attr", None)) != fn.name:
                continue
            given = [k.value for k in call.keywords if k.arg == param]
            if not given and at is not None and at < len(call.args):
                given = [call.args[at]]
            for v in given:
                out += self.leaves(f, v, caller, depth + 1)
        return out

    def refusals(self):
        """(file, line, words) of each refusal's words, each written place once."""
        seen = set()
        for f, tree in self.trees.items():
            for fn, call in _calls(tree, (ast.Call, ast.Dict)):
                if isinstance(call, ast.Dict):
                    # A refusal as data, before it is a FieldError: {"field": …, "message": …}
                    keys = {
                        k.value: v
                        for k, v in zip(call.keys, call.values, strict=True)
                        if isinstance(k, ast.Constant)
                    }
                    args = [keys["message"]] if {"field", "message"} <= keys.keys() else []
                    name = None
                else:
                    name = (
                        call.func.id
                        if isinstance(call.func, ast.Name)
                        else getattr(call.func, "attr", None)
                    )
                if name is None:
                    pass
                elif name in RULES:
                    # A save's access rule: its refusal and its answer for what isn't there,
                    # each (code, words).
                    args = [
                        k.value.elts[1]
                        for k in call.keywords
                        if k.arg in ("missing", "refused") and isinstance(k.value, ast.Tuple)
                    ]
                elif name in WORDS_FIRST:
                    args = call.args[:1]
                elif name in DETAIL:
                    args = call.args[2:3] + [k.value for k in call.keywords if k.arg == "detail"]
                elif name == "text_problems":
                    # A typed text's checks: the words for each character it may not have,
                    # each after its code.
                    args = [
                        v.elts[1]
                        for k in call.keywords
                        if k.arg == "without" and isinstance(k.value, ast.Dict)
                        for v in k.value.values
                        if isinstance(v, ast.Tuple)
                    ]
                elif name in CALLS:
                    # (field, code, words) or (code, words, …); a setting's (what it must be,
                    # words)
                    args = (
                        call.args[1:2]
                        if name == "Invalid"
                        else call.args[1:3] + [k.value for k in call.keywords if k.arg == "message"]
                    )
                else:
                    continue
                for a in args:
                    if isinstance(a, ast.Dict) and name in CALLS | DETAIL:
                        continue  # a code's values, the table's words around them (S17.3.11)
                    for g, leaf in self.leaves(f, a, fn):
                        words = _text(leaf)
                        if id(leaf) in seen or CODE.fullmatch(words):
                            continue
                        seen.add(id(leaf))
                        yield g.relative_to(self.root), leaf.lineno, words


CODE = re.compile(r"[a-z0-9-]+|invalid-…")  # a refusal's code, not its words


def _calls(tree, kinds=ast.Call):
    """Each call (or node of `kinds`) with the function it is in (None at a module's top)."""

    def walk(n, fn):
        for ch in ast.iter_child_nodes(n):
            inner = ch if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(ch, kinds):
                yield inner, ch
            yield from walk(ch, inner)

    yield from walk(tree, None)


def _text(n) -> str:
    """The words, each value put in them `…`."""
    if isinstance(n, ast.Constant):
        return n.value if isinstance(n.value, str) else "…"
    if isinstance(n, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "…" for v in n.values)
    if isinstance(n, ast.BinOp):
        return _text(n.left) + _text(n.right)
    return "…"


@pytest.fixture(scope="module")
def server_refusals():
    return list(Source(SERVER).refusals())


# What the gatherer still finds that is no refusal's words, each with why: a code made after
# its subject, and a number's digits.
NOT_WORDS = {
    ("errors.py", "…-required"): "a typed text's code, after its subject (text_problems)",
    ("errors.py", "…-too-long"): "a typed text's code, after its subject (text_problems)",
    ("people/__init__.py", "…-not-one-line"): "a name's code, after its subject",
    ("exactjson.py", "….0"): "a decimal's digits, written with its point",
}


def test_no_server_refusal_makes_words_outside_the_table(server_refusals):
    """Every refusal's words are the table's (S17.3.11): an error class takes a code and its
    values, never words, so the places words were once written (an internal check's own words,
    followed to the constant or the helper's return) find none."""
    got = {(str(f), w) for f, _, w in server_refusals}
    assert got == set(NOT_WORDS), sorted(got - set(NOT_WORDS))


def table_refusals():
    """(code, words) of each template in the message table, rendered for every plural category
    and select case, its plain values `…` (S17.3.11)."""
    for code, values in _table_values():
        yield code, words.text(code, values)


def _table_values():
    """(code, values) of each template's samples: every plural category and select case."""
    from test_messages import _samples

    for code in refusal_codes():
        for values in _samples(code):
            yield code, values


def test_the_table_is_read():
    got = dict(table_refusals())
    assert got["not-an-option"] == "Value must be one of the options"
    assert got["amount-mismatch"].startswith("Amount must match the trade, which comes to ")


# ---------- the table's forms (agents' "Messages an app shows", R3.11) ----------

# A field's message: its subject, then what a correct value is ("Value must be less than 10").
FIELD_VERBS = ("must", "is", "are", "has", "have", "cannot", "needs")
# A missing value, that item's only problem, and the condition that needs it when one does
# ("Reason is required to explain a balance adjustment").
REQUIRED = re.compile(r"^.+? (?:is|are) required(?:(?: to| for| when| by|:|,| or) .+)?$")
# The action form: "<thing> <state>: <cause> (<remedy>)", the head a thing and its state.
HEAD = re.compile(
    r"^[A-Z…][^:()]* (?:not(?: \w+){1,2}|\w+ed|failed|refused|found|sent|made|taken|shown|read"
    r"|kept|done|run|set|open|current)$"
)
# Remedies that are no remedy: the reader can do nothing with them (agents' rule).
FILLERS = re.compile(r"(?i)\((?:try again later|contact (?:an|your) admin(?:istrator)?)\)$")
# "What works, not what does not": a limit names the limit, never what the value is over.
OVER = re.compile(r"(?i)\btoo (?:long|large|big|many|much|short|small|few)\b|\bexceed")
# Two statements in one message: a message is one.
TWO = re.compile(r"[a-z0-9)”]\. [A-Z]")
# Where a form truly cannot hold, with why.
FORM_EXCEPTIONS = {
    "closed-year": "a question its dialog asks before a filed year's gains move (S2.8.2), "
    "answered by its button, not a refusal of an action",
    "not-found": "an HTTP 404's own words, for a route and for a record not seen alike "
    "(S13.8.3): there is no thing to name",
}
# Statements, not refusals (words.STATEMENTS): Activity's sentences and alerts' titles and
# abouts, held to the rules every word is (the product never the speaker, no contractions),
# never to a refusal's forms.
STATEMENTS = words.STATEMENTS


def _opens_with_subject(table: tuple, code: str) -> bool:
    """Whether another program's template opens with its subject's tag (words.has_subject)."""
    nodes = messages.parse(table[1][code])
    return bool(nodes) and isinstance(nodes[0], tuple) and nodes[0][:2] == ("tag", words.SUBJECT)


def refusal_codes():
    """The table's codes that are refusals: all but its statements."""
    return [c for c in sorted(words.TABLE) if not c.startswith(STATEMENTS)]


def form_fault(code: str, text: str, values: dict | None = None, table=None) -> str | None:
    """Why a table message's words break its form, or None (agents' "Messages an app shows"):
    the server's table's, or another program's (`table`: its Messages and its templates)."""
    if code in FORM_EXCEPTIONS:
        return None
    if " [" in text:
        return "a label as a suffix: away from its field, the label is the subject"
    if text.endswith("."):
        return "ends with a period: a message is one statement, with none"
    if TWO.search(text):
        return "two statements: a message is one"
    if words.has_subject(code) if table is None else _opens_with_subject(table, code):
        pieces = (table[0].format_parts if table else words.parts)(code, values or {})
        subject = words.joined(pieces[:1])
        after = text.removeprefix(subject).lstrip()
        if after.split(" ", 1)[0] not in FIELD_VERBS:
            return "a field's message: its subject, then must or is"
        if re.search(r"\brequired\b", text) and (" must " in text or not REQUIRED.match(text)):
            return "a missing value is its one problem: <subject> is required (to …)"
        if OVER.search(text):
            return "names what the value is over, not the limit"
        return None
    if code in FORM_EXCEPTIONS:
        return None
    head = re.sub(r" \([^()]*\)$", "", text).split(": ", 1)[0]
    if not HEAD.match(head):
        return "the action form: <thing> <state>: <cause> (<remedy>)"
    if FILLERS.search(text):
        return "a filler remedy"
    return None


@pytest.mark.parametrize(
    ("code", "text", "want"),
    [
        ("whole-unread", "Value must be a whole number", None),
        ("whole-unread", "Must be a whole number.", "ends with a period"),
        ("whole-unread", "Value must be a whole number [amount]", "a label as a suffix"),
        ("draft-required", "Value is required", None),
        ("draft-required", "Value is required and must be a number", "its one problem"),
        ("save-refused", "Save not made: some changes are not accepted", None),
        ("save-refused", "Update not installed: downloaded setup missing (update again)", None),
        ("save-refused", "Cannot save this: some changes are refused", "the action form"),
        ("save-refused", "Save not made: the server is busy (try again later)", "a filler"),
        ("save-refused", "Save not made. Reload it", "two statements"),
    ],
)
def test_form_fault(code, text, want):
    got = form_fault(code, text)
    assert (got is None) if want is None else (got is not None and want in got), got


def test_every_template_keeps_its_form():
    """Every message in the table has its form: a field's, its subject first; any other, the
    action form; one statement, no period, no label as a suffix, no filler remedy (R3.11)."""
    wrong = [
        f"{c} {w!r}: {why}"
        for c, values in _table_values()
        if (why := form_fault(c, w := words.text(c, values), values))
    ]
    assert not wrong, "messages to reword (R3.11):\n" + "\n".join(wrong)


def test_every_template_names_the_problem():
    wrong = [
        f"{c} {w!r}: {why}"
        for c, w in table_refusals()
        if c not in FORM_EXCEPTIONS and (why := fault(w))
    ]
    assert not wrong, "refusals to reword (R3.11):\n" + "\n".join(wrong)


def test_each_form_exception_is_in_the_table():
    assert set(FORM_EXCEPTIONS) <= set(words.TABLE)


def test_every_server_refusal_names_the_problem(server_refusals):
    wrong = [f"{f}:{n} {w!r}: {why}" for f, n, w in server_refusals if (why := fault(w))]
    assert not wrong, "refusals to reword (R3.11):\n" + "\n".join(wrong)


# ---------- Courier's and the connector's ----------

# Each program's own table (S17.3.11): Courier's words reach Settings › Courier, its page
# (S19.5.6) and its commands; the connector's its page and Settings › Connector (S18). One
# universe: each is held to the same forms as the server's, its statements (a status line, a
# confirmation) to the rules every word is.
PROGRAMS = {
    "courier": paths.ROOT / "courier" / "moolakata_courier" / "messages.json",
    "connector": paths.ROOT / "connector" / "moolakata_connector" / "messages.json",
}
PROGRAM_STATEMENTS = {
    "courier": {
        "page-open-for",
        "status-line",
        "command-reset",
        "command-unpaired",
        "command-locked",
    },
    # Each Connection's state and what its commands confirm: statements, not refusals.
    "connector": {
        "credentials-filed",
        "credentials-for",
        "credentials-go-to",
        "credentials-received",
        "credentials-waited",
        "files-dropped",
        "files-waiting",
        "nothing-filed",
        "paired",
        "paired-compare",
        "reset-warning",
        "statements",
        "statements-left-out",
        "type-back-three",
        "unpaired",
        "vault-locked-now",
        "vault-made",
        "vault-remade",
        "vault-unlocked",
        "words-kept-first",
        "ofx-no-account",
    },
}


# Each program's statements by their codes' first words: Courier's emails, each sentence of
# them a code (S19.7.3).
PROGRAM_STATEMENT_HEADS = {"courier": ("email-",), "connector": ()}


def program_words(program: str):
    """(code, values, words) of each template of a program's table, rendered for every plural
    category and select case."""
    from test_messages import _samples

    data = json.loads(PROGRAMS[program].read_text())
    # Each program's types are the server's, written alike (a duration, a day).
    table = messages.Messages(data["messages"], types=words.TYPES, tags=data.get("tags", ()))
    for code, template in sorted(data["messages"].items()):
        for values in _samples(code, template):
            yield code, values, table.format(code, values), (table, data["messages"])


@pytest.mark.parametrize("program", sorted(PROGRAMS))
def test_every_template_of_each_program_keeps_its_form(program):
    """A program's refusals in their forms, as the server's are (R3.11), and none names the
    product (R3.15)."""
    wrong = []
    for code, values, said, table in program_words(program):
        if PRODUCT in said:
            wrong.append(f"{code} {said!r}: names the product")
        # A page's and a command's own words (its titles, labels, hints), `said-` as the
        # server's statements are, and an email's sentences: held to the rules every word is,
        # not to a refusal's forms.
        heads = ("said-", *PROGRAM_STATEMENT_HEADS[program])
        if code in PROGRAM_STATEMENTS[program] or code.startswith(heads):
            continue
        if why := form_fault(code, said, values, table) or fault(said):
            wrong.append(f"{code} {said!r}: {why}")
    assert not wrong, f"{program}'s messages to reword (R3.11):\n" + "\n".join(wrong)


@pytest.mark.parametrize("program", sorted(PROGRAMS))
def test_each_programs_statements_are_in_its_table(program):
    table = json.loads(PROGRAMS[program].read_text())["messages"]
    assert PROGRAM_STATEMENTS[program] <= set(table)


def test_every_refusal_of_a_new_password_names_the_problem():
    """A new password's refusals, each (code, words), handed on whole (`*password.problem`)."""
    common = next(iter(passwords.common()))
    for p in ("short", "x" * 1025, common):
        code, values = passwords.problem(p, 12)
        assert not fault(words.text(code, values)), code


def test_every_refusal_of_the_request_model_names_the_problem():
    """The words a field the request model refuses shows, kind by kind (R3.7)."""
    bounds = dict.fromkeys(errors.BOUNDS, 3)
    said = {k: errors.model_refusal("f", k, bounds).message for k in errors.REFUSED}
    wrong = [f"{k}: {w!r}" for k, w in said.items() if fault(w)]
    assert not wrong, wrong
    assert not fault(errors.model_refusal("f", "any other kind").message)


# ---------- the browser's ----------

LIT = r"""('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|`(?:[^`\\]|\\.)*`)"""
# The places a refusal is written: a value's or a key's refusal, a record's refusal at a field,
# a mark set, a note's problem, a value's kind's check of its form.
PLACES = [
    re.compile(rf"\b(?:error|refused)\s*:\s*{LIT}"),
    re.compile(rf"\.refuse\(\s*[^,()]+,\s*(?:{LIT}|(?P<name>[A-Z][A-Z_]+)\b)"),
    re.compile(rf"\b(?:setMark|problems\.push)\(\s*{LIT}"),
    re.compile(rf"\bsetError\(\{{\s*message:\s*{LIT}"),
    re.compile(rf"\b(?:shaped|decimal)\([^,\n]+,\s*{LIT}"),
    # A form's own problem, and a rejection the browser raises for a person to read: its
    # words a sentence, never a developer's note ("no rule for …").
    re.compile(rf"\bformError\s*=\s*{LIT}"),
    re.compile(rf"\bnew Error\(\s*(?=['\"`][A-Z]){LIT}"),
]
# The checks that return a refusal's words: every sentence written in them is one.
CHECKS = (
    "kit/kinds.js",
    "kit/duration.js",
    "kit/note-links.js",
    "kit/note-check.js",
    "kit/numbers.js",
    "app/draft.js",
)
SENTENCE = re.compile(LIT)


def _code(src: str) -> str:
    """The source without its comments, each comment's lines kept as blank ones."""
    src = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), src, flags=re.S)
    return re.sub(r"(?m)^[ \t]*//.*$|[ \t]//[ \t].*$", "", src)


def _ui_sources():
    for f in sorted(paths.UI.rglob("*.js")):
        rel = f.relative_to(paths.UI).as_posix()
        if rel.startswith(("vendor/", "tests/", "kit/tests/", "kit/pages/", "mockup/", "api/")):
            continue
        yield rel, _code(f.read_text())


def _words(lit: str) -> str:
    return re.sub(r"\$\{[^}]*\}", "…", lit[1:-1])


def browser_refusals():
    """(file, line, words) of each refusal the browser writes."""
    sources = list(_ui_sources())
    consts = {
        m["n"]: _words(m["v"])
        for _, src in sources
        for m in re.finditer(rf"\bconst (?P<n>[A-Z][A-Z_]+) = (?P<v>{LIT});", src)
    }
    for rel, src in sources:
        found = {}
        for p in PLACES:
            for m in p.finditer(src):
                if m.groupdict().get("name"):
                    words = consts.get(m["name"])
                    if words is None:
                        continue
                else:
                    words = _words(m[1])
                found[m.start(1) if m[1] else m.start()] = words
        if rel in CHECKS:
            for m in SENTENCE.finditer(src):
                w = _words(m[1])
                if w.rstrip("”").endswith(".") and " " in w:
                    found.setdefault(m.start(1), w)
        for at, words in sorted(found.items()):
            yield rel, src.count("\n", 0, at) + 1, words


def test_the_browser_refusals_are_gathered():
    """The browser's words are all the table's (S17.3.11): no place a refusal is written holds
    words of its own, a note's checks among them."""
    assert list(browser_refusals()) == []


def test_every_browser_refusal_names_the_problem():
    wrong = [f"{f}:{n} {w!r}: {why}" for f, n, w in browser_refusals() if (why := fault(w))]
    assert not wrong, "refusals to reword (R3.11):\n" + "\n".join(wrong)


def test_every_statement_names_no_product():
    """Activity's sentences and alerts' words, the statements of the table, never name the
    product as their speaker (R3.15)."""
    from test_messages import _samples

    said = [
        (c, words.text(c, v))
        for c in sorted(words.TABLE)
        if c.startswith(STATEMENTS)
        for v in _samples(c)
    ]
    assert said, "the table holds its statements"
    assert not [f"{c} {w!r}" for c, w in said if PRODUCT in w]
