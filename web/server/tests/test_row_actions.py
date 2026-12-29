"""A grid's row actions (requirements S12.20.19), read from the browser app's source: a row's
own buttons are icon-only tools in the row actions' column (`rowActions`, kit/grid/row-actions.js),
so no column's cell draws a button styled as one (`btn`), no column's tools give a text button
or a row's tool (`row-tool`, an `editTool`), and no column of row tools is made by hand."""

import re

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
    id: 'receipt',
    cell: () => '',
    tools: (t) => [{ glyph: 'clip', passive: true, tip: 'A receipt' }],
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


def test_a_rows_buttons_are_its_row_actions():
    wrong = [
        f"{name}:{at} {what}"
        for name, src in sources()
        if name != "kit/grid/row-actions.js"
        for at, what in found(src)
    ]
    assert not wrong, "a row's own buttons go in its row actions (S12.20.19):\n" + "\n".join(wrong)
