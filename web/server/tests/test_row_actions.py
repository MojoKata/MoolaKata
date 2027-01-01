"""A grid's and a list's row actions (requirements S12.20.19), read from the browser app's
source: a row's own buttons are icon-only tools in the row actions' column (`rowActions`,
kit/grid/row-actions.js), so no column's cell draws a button styled as one (`btn`), no
column's tools give a text button or a row's tool (`row-tool`, an `editTool`), and no column
of row tools is made by hand. A row action's name ends in "…" exactly when it opens a dialog or
asks first: its `asks` adds it, so none writes it, and one whose press opens a dialog or a
question (`openDialog`, `confirmAction`) says it asks. The lists of records converted draw
their rows' actions with the kit's `RowActions`, and no button styled as one, nor an icon button
made by hand, in a row. A list's row can't be told from a row of a value and its label (both
`list-item`) by its source, so the lists are named. The play glyph is Resume's alone; a budget's
Make Active is a star and a user's Activate a check."""

import re

import uitext

from moolakata import paths

# A column's property, at the start of its line: its indent and its name.
PROP = re.compile(r"^(?P<ind>[ \t]*)(?P<name>cell|tools): ", re.M)
# A button styled as a button: a template's class, or a tool's own.
STYLED = re.compile(r"""class=(?:"|\$\{['"`])btn\b|\bcls: ['"`]btn\b""")
# A text tool, drawn as words rather than an icon.
TEXT_TOOL = re.compile(r"\btext: ['\"`]")
# A row's tool: what only the row actions draw.
ROW_TOOL = re.compile(r"row-tool|\beditTool\(")
# A column of row tools made by hand: no header, and nothing in its cells but its tools.
HAND_MADE = re.compile(r"header: '',\n[ \t]*width: \d+,\n[ \t]*cell: \(\) => '',\n[ \t]*tools: ")


def sources():
    for sub in ("components", "screens", "kit"):
        for f in sorted((paths.UI / sub).glob("*.js")):
            yield f.relative_to(paths.UI).as_posix(), f.read_text()


def _line(src: str, at: int) -> int:
    return src.count("\n", 0, at) + 1


def props(src: str):
    """Each column's `cell:` and `tools:`: (its name, its line, its text), its text running to
    the next line at its own indent or less, as the formatter lays an object's properties out."""
    for m in PROP.finditer(src):
        ind = len(m.group("ind"))
        start = src.find("\n", m.end())
        end = start = len(src) if start < 0 else start
        for line in re.finditer(r"^.*$", src[start + 1 :], re.M):
            text = line.group(0)
            # A line closing a call or a template, or going on with a ternary, is still its.
            going_on = text.lstrip().startswith((")", "`", "}`", ":", "?"))
            if text.strip() and len(text) - len(text.lstrip()) <= ind and not going_on:
                break
            end = start + 1 + line.end()
        yield m.group("name"), _line(src, m.start()), src[m.start() : end]


def found(src: str) -> list[tuple[int, str]]:
    out = []
    for name, at, text in props(src):
        if STYLED.search(text):
            out.append((at, f"{name}: a button styled as one"))
        if name == "tools" and TEXT_TOOL.search(text):
            out.append((at, "tools: a text tool"))
        if name == "tools" and ROW_TOOL.search(text):
            out.append((at, "tools: a row's tool outside the row actions"))
    out += [
        (_line(src, m.start()), "a column of row tools made by hand")
        for m in HAND_MADE.finditer(src)
    ]
    return sorted(out)


def test_a_button_in_a_cell_and_a_row_tool_by_hand_are_found():
    src = """const columns = [
  {
    id: 'pair',
    cell: (r) =>
      html`
        <button type="button" class="btn sm" onClick=${() => pair(r)}>Pair Payback</button>
      `,
  },
  {
    id: 'payee',
    cell: (t) => t.payee,
    tools: (t) => [{ text: 'Keep It', cls: 'btn sm', onClick: keep }],
  },
  {
    id: 'edit',
    header: '',
    width: 48,
    cell: () => '',
    tools: (x) => [editTool(x.name, false, () => open(x))],
  },
  {
    id: 'document',
    cell: () => '',
    tools: (t) => [{ glyph: 'clip', passive: true, tip: 'A document' }],
  },
  rowActions(1, (r) => [{ glyph: 'trash', tip: 'Remove', cls: 'row-tool tone-deny' }]),
];"""
    assert found(src) == [
        (4, "cell: a button styled as one"),
        (12, "tools: a button styled as one"),
        (12, "tools: a text tool"),
        (16, "a column of row tools made by hand"),
        (19, "tools: a row's tool outside the row actions"),
    ]


OPENS = ("(", "[", "{")
CLOSES = (")", "]", "}")
# A press that opens a dialog or asks first.
ASKING = re.compile(r"\b(?:openDialog|confirmAction)\(")
# A row action's words written with their "…", which `asks` adds.
WRITTEN = re.compile(r"\b(?:tip|label): (['\"`])[^'\"`\n]*…\1")
# An icon button written into a row rather than given to the kit's RowActions, which names it
# by its tooltip and draws it off with why.
HAND_ICON = re.compile(r"""class=(?:"|\$\{['"`])icon-btn\b""")
# The lists of records whose rows' actions are the kit's (S12.20.19): (file, function).
LISTS = (
    ("screens/users.js", "SignupRequest"),
    ("screens/users.js", "Users"),
    ("screens/profile.js", "Relations"),
    ("screens/profile.js", "IgnoredLines"),
    ("components/payoff.js", "Saved"),
    ("screens/alerts.js", "Alerts"),
    ("screens/budgets.js", "ThisMonth"),
    ("screens/budgets.js", "Review"),
    ("screens/budgets.js", "BudgetList"),
    ("screens/budgets.js", "WhereMoneyIs"),
    ("components/loan.js", "Candidates"),
    ("components/connections.js", "Connections"),
    ("components/tokens.js", "AccessTokens"),
    ("components/items.js", "ResidencePeriods"),
    ("components/items.js", "Valuations"),
    ("components/items.js", "Improvements"),
    ("components/items.js", "Documents"),
    ("components/document.js", "DocumentDialog"),
    ("components/documents-card.js", "DocumentsCard"),
    ("components/edu.js", "Expense"),
    ("components/taxpanels.js", "Issues"),
    ("screens/account-reconcile.js", "Reconcile"),
    ("screens/account-reconcile.js", "Mismatch"),
    ("screens/gifts.js", "Upcoming"),
    ("screens/taxes.js", "Summary"),
)


def _closed(src: str, at: int) -> int:
    """The index past the bracket that closes the one at `at`, strings and templates skipped."""
    depth, i = 0, at
    while i < len(src):
        ch = src[i]
        if ch in "'\"":
            j = i + 1
            while j < len(src) and src[j] != ch:
                j += 2 if src[j] == "\\" else 1
            i = j + 1
            continue
        if ch == "`":
            i = uitext._template_end(src, i + 1)
            continue
        if ch in OPENS:
            depth += 1
        elif ch in CLOSES:
            depth -= 1
            if not depth:
                return i + 1
        i += 1
    return i


def places(src: str):
    """Where row actions are given: each `rowActions(…)` call, and each `RowActions` list's
    `actions=${…}`: (its line, its text)."""
    for m in re.finditer(r"\browActions\(", src):
        at = m.end() - 1
        yield _line(src, at), src[at : _closed(src, at)]
    for m in re.finditer(r"\bactions=\$\{", src):
        yield _line(src, m.start()), src[m.end() : uitext._expression(src, m.end())]


def actions(text: str):
    """Each action given that is pressed: the object holding its `onClick`."""
    for m in re.finditer(r"\bonClick:", text):
        depth, i = 0, m.start()
        while i > 0:
            i -= 1
            if text[i] == "}":
                depth += 1
            elif text[i] == "{":
                if not depth:
                    break
                depth -= 1
        yield text[i : _closed(text, i)]


def misnamed(src: str) -> list[tuple[int, str]]:
    out = []
    for at, text in places(src):
        if WRITTEN.search(text):
            out.append((at, "a row action's name writes its …: `asks` adds it"))
        if any(ASKING.search(a) and "asks: true" not in a for a in actions(text)):
            out.append((at, "a row action opens a dialog or asks first, with no `asks`"))
    return out


def test_a_row_actions_name_ends_in_an_ellipsis_only_when_it_asks():
    src = """rowActions(2, (r) => [
  { glyph: 'pause', tip: 'Pause…', onClick: () => pause(r) },
  { glyph: 'x', tip: 'Remove', onClick: async () => (await confirmAction({})) && go() },
]);
rowActions(1, (r) => [{ glyph: 'pencil', tip: 'Edit', asks: true, onClick: () => openDialog(D) }]);
const row = html`<${RowActions} actions=${[
  { glyph: 'trash', tip: 'Delete', onClick: () => openDialog(D) },
]} />`;"""
    assert misnamed(src) == [
        (1, "a row action's name writes its …: `asks` adds it"),
        (1, "a row action opens a dialog or asks first, with no `asks`"),
        (6, "a row action opens a dialog or asks first, with no `asks`"),
    ]


def test_each_row_actions_name_ends_in_an_ellipsis_exactly_when_it_asks():
    wrong = [
        f"{name}:{at} {what}"
        for name, src in sources()
        if name not in ("kit/grid/row-actions.js", "kit/state.js")
        for at, what in misnamed(src)
    ]
    assert not wrong, "a row action asks with `asks` (S12.20.19):\n" + "\n".join(wrong)


def _function(src: str, name: str) -> str:
    m = re.search(rf"^(?:export )?(?:default )?(?:async )?function {name}\(", src, re.M)
    assert m, name
    nxt = re.search(r"^(?:export |async |function |const |class |/\*\*)", src[m.end() :], re.M)
    return src[m.start() : m.end() + (nxt.start() if nxt else len(src))]


def test_the_lists_rows_actions_are_the_kits():
    wrong = []
    for name, fn in LISTS:
        body = _function((paths.UI / name).read_text(), fn)
        if "${RowActions}" not in body:
            wrong.append(f"{name} {fn}: no RowActions")
        for m in re.finditer(r'class="list-item', body):
            start = body.rfind("html`", 0, m.start()) + len("html`")
            row = body[start : uitext._template_end(body, start)]
            if STYLED.search(row):
                wrong.append(f"{name} {fn}: a button styled as one in a row")
            if HAND_ICON.search(row):
                wrong.append(f"{name} {fn}: an icon button made by hand in a row")
    assert not wrong, "a list's row actions are the kit's (S12.20.19):\n" + "\n".join(wrong)


def test_a_rows_buttons_are_its_row_actions():
    wrong = [
        f"{name}:{at} {what}"
        for name, src in sources()
        if name != "kit/grid/row-actions.js"
        for at, what in found(src)
    ]
    assert not wrong, "a row's own buttons go in its row actions (S12.20.19):\n" + "\n".join(wrong)


# An action's glyph and its words (S12.20.19.1): the first glyph given in an object, and the tip
# that follows it there.
GLYPH_TIP = re.compile(r"""\bglyph: ['"]([\w-]+)['"],\s*tip: (['"`])(.*?)\2""", re.S)
# A glyph that means one thing, and the words of its action, which no other glyph is given:
# play resumes, a star makes a budget the one followed, a check makes a user active again.
ONE_MEANING = {"play": ("Resume",), "star": ("Make Active",)}
SAID_BY = {"Resume": "play", "Make Active": "star", "Activate": "check"}


def glyphs_misused(src: str) -> list[tuple[int, str]]:
    out = []
    for m in GLYPH_TIP.finditer(src):
        glyph, tip = m[1], m[3]
        if glyph in ONE_MEANING and not tip.startswith(ONE_MEANING[glyph]):
            out.append((_line(src, m.start()), f"{glyph} is {ONE_MEANING[glyph][0]}'s, not {tip}"))
        said = next((w for w in SAID_BY if tip == w or tip.startswith(w + " ")), None)
        if said and glyph != SAID_BY[said]:
            out.append((_line(src, m.start()), f"{tip} is drawn as {SAID_BY[said]}, not {glyph}"))
    return out


def test_a_glyph_given_another_meaning_is_found():
    src = """[
  { glyph: 'play', tip: 'Make Active', onClick: go },
  { glyph: 'play', tip: 'Resume Now', onClick: go },
  { glyph: 'check', tip: 'Activate', onClick: go },
  { glyph: 'star', tip: 'Make Active', asks: true, onClick: go },
  { glyph: 'check', tip: 'Keep It', onClick: go },
]"""
    assert glyphs_misused(src) == [
        (2, "play is Resume's, not Make Active"),
        (2, "Make Active is drawn as star, not play"),
    ]


def test_play_is_only_resume_and_each_activation_has_its_own_glyph():
    wrong = [f"{name}:{at} {what}" for name, src in sources() for at, what in glyphs_misused(src)]
    assert not wrong, "a glyph means one thing (S12.20.19.1):\n" + "\n".join(wrong)
