"""A screen builds no sentences of its own (requirements S17.3.11): words around a value a person
reads come from the message table, made by its formatter from a code and values (`text`,
`shown`), so a screen never joins letters around an interpolation
(`${o.account}: counted with ${o.person}'s RMDs`). Held as `test_ui_fetch` holds `fetch(`."""

import re

from moolakata import paths

UI = paths.UI

# Words joined to an interpolation: two words then `${`, or `}` (or `}'s`) then two words. The
# code around an interpolation is not words: `} else if (`, and an element's attributes after
# one (`<${Amt} v=${x} signed cents=${false} />`).
JOINED = re.compile(
    r"[A-Za-z]+ [a-z]+ \$\{|\}(?:'s)? (?!(?:else|catch|finally|while)\b)[a-z]+ [a-z]+\b(?![=-])"
)
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)


def test_no_screen_or_component_builds_a_sentence():
    built = []
    for d in ("screens", "components"):
        for f in sorted((UI / d).rglob("*.js")):
            src = f.read_text()
            clean = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), src)
            rel = f.relative_to(UI).as_posix()
            built += [
                f"{rel}:{clean.count(chr(10), 0, m.start()) + 1}" for m in JOINED.finditer(clean)
            ]
    assert not built, "words around a value come from the table (text, shown):\n" + "\n".join(built)


def test_words_joined_to_a_value_are_told_from_a_label_and_a_value():
    for built in (
        "`${o.account}: counted with ${o.person}'s RMDs`",
        "`${name} is active on ${x}`",
        "`Make ${p.name} active instead`",
        "`${n} items shared with you`",
    ):
        assert JOINED.search(built), built
    for kept in (
        "`Fees: ${x}% a`",
        "html`<b>${x}</b>`",
        "`${a} · ${b}`",
        "msg.text('x', { a })",
        "} else if (r.removed) {",
        "<${Amt} v=${x} signed cents=${false} />",
        "<${Avatar} sm name=${a.name} />",
        "<${ReadValue} text=${x} select data-tip=${y} />",
    ):
        assert not JOINED.search(kept), kept
