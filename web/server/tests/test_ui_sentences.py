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

# Words joined to a value by `+`: a string of words (a word and a space) then `+` and a value,
# or a value then `+` and the string (`'Access for ' + name`, `n + ' rows'`).
STRING = r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\""
PLUS = re.compile(rf"(?P<a>{STRING})\s*\+\s*(?=[^\s'\"+])|(?<=[\w)\]}}])\s*\+\s*(?P<b>{STRING})")
WORD = re.compile(r"[A-Za-z]{2,}")
# Code that joins no words: a unit written after a size (`12.3 MB`), and class names, where the
# expression they open is a class list (`class=${'pill ' + tone}`).
UNIT = re.compile(r"\s*(?:[KMGT]B|bytes?)\s*")
CLASSES = re.compile(r"\b(?:class|className|cls)\s*(?:=\s*\$\{|:)[^}]*$")


def _plus(clean: str):
    """Each string of words `+` joins to a value in a module's text (comments blanked)."""
    for m in PLUS.finditer(clean):
        body = (m.group("a") or m.group("b"))[1:-1]
        if not WORD.search(body) or " " not in body or UNIT.fullmatch(body):
            continue
        if re.fullmatch(r"[a-z0-9 -]*", body) and CLASSES.search(
            clean[max(0, m.start() - 200) : m.start()]
        ):
            continue
        yield m


def _built(src: str) -> list[int]:
    """The lines of a module that join words to a value, by either form."""
    clean = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), src)
    found = [*JOINED.finditer(clean), *_plus(clean)]
    return sorted(clean.count("\n", 0, m.start()) + 1 for m in found)


def test_no_screen_or_component_builds_a_sentence():
    built = []
    for d in ("screens", "components"):
        for f in sorted((UI / d).rglob("*.js")):
            rel = f.relative_to(UI).as_posix()
            built += [f"{rel}:{n}" for n in _built(f.read_text())]
    assert not built, "words around a value come from the table (text, shown):\n" + "\n".join(built)


def test_words_joined_by_a_plus_are_told_from_names_and_units():
    for built in (
        "label=${'Access for ' + name}",
        "toast(ids.length + ' rows')",
        "label + ' for ' + l.serverName",
        "'Part ' + (i + 1)",
    ):
        assert _built(built), built
    for kept in (
        "class=${'pill ' + tone}",
        "html`<div class=${\n  'app peer' + (open ? ' collapsed' : '')}`",
        "(n / 1048576).toFixed(1) + ' MB'",
        "'/ui/accounts/' + id",
        "k + '-' + field",
        "'a' + 'b'",
    ):
        assert not _built(kept), kept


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
