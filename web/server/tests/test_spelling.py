"""MoolaKata is written in US English (CLAUDE.md): its documents, the words on its screens and its
own names in code. This reads every text file of the repository's own (not the submodules, the
vendored libraries, lockfiles or generated output) for British spellings, by a list of words:
whole words, and the parts of identifiers split at camelCase, snake_case and kebab-case
(`colourKey`, `colour_invalid`, `--c1-colour`); a word of six letters or more is found inside a
longer one too (`watercolour`, `colourmenu`), which is how its inflections are found.

Every file is swept, so `spelling_unswept.json` is empty, and a British word anywhere fails. The
list is kept for a bulk change (a word added to the list): the files it has yet to sweep are
listed with their counts while it is built, and the list only shrinks: a file not on it fails at
its first British word, a listed one fails when its count goes up, and fails too when its count
falls until the list is lowered to match, or the file taken off it.

"cancelled" and "cancelling" are US spellings as well, and kept. A name from outside (a standard's
attribute, a third party's field) is allowed in OUTSIDE with its reason, and a word one file
keeps (a committed revision's stored value) in KEPT with its."""

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from moolakata import paths

UNSWEPT = Path(__file__).with_name("spelling_unswept.json")


def _words(text: str) -> list[str]:
    return text.split()


# -our where US English writes -or: found inside longer words, so "colourful", "favourite" and
# "neighbouring" are found by their stems.
OUR = _words("""
colour behaviour favour honour labour neighbour harbour flavour rumour savour endeavour
humour vapour armour parlour rigour vigour valour splendour clamour tumour saviour candour
fervour odour odours ardour""")

# -ise, -ising, -isation and -isable where US English writes -ize: by stem, never a bare -ise
# ("otherwise", "precise", "exercise", "promise", "surprise", "advertise", "revise" are US too).
ISE_STEMS = _words("""
recogn organ categor summar author real minim maxim priorit custom normal final
initial serial deserial synchron util apolog emphas standard special visual sanit annual capital
amort optim central character critic equal familiar formal general harmon item jeopard legal
local memor mobil modern monet neutral penal personal polar public rational scrutin stabil steril
subsid symbol sympath token trivial digit random anonym theor canonical vector quant modular
global internal external synthes hypothes patron energ incentiv marginal legitim sensit social
ideal fertil civil colon commercial decentral destabil dramat econom fantas galvan hospital
human immun industrial institutional italic liberal material mechan miniatur monopol national
natural operational ostrac oxid pressur privat regular romantic secular stigmat
systemat terror traumat union urban vandal verbal victim vocal western parameter parametr
lexical""")
ISE = [stem + end for stem in ISE_STEMS for end in ("ise", "ising", "isation", "isable")]

# -yse where US English writes -yze ("analyses" the plural of "analysis" is US: see US).
YSE = _words("analyse analysing paralyse paralysing catalyse catalysing hydrolyse dialyse")

# -re where US English writes -er.
RE = _words("""
centre metre metres litre litres theatre fibre fibres calibre sabre spectre lustre sombre
meagre manoeuvre kilometre centimetre millimetre""")

# -ence, -ogue, -mme and other single words with a US form of their own.
OTHERS = _words("""
licence defence offence pretence cheque chequing catalogue dialogue analogue
programme programmes judgement ageing acknowledgement artefact practise practising speciality
specialities sceptic collectable mould moulds moulded moulding plough kerb cosy aeroplane paediatric
encyclopaedia anaemia anaesthe oestrogen haemorrhag orthopaedic mediaeval foetus pyjama
moustache woollen yoghurt sulphur maths focussed focussing tyre tyres storey aluminium mum mums
grey greys greyed greying greyish greyer greyness greyscale lightgrey darkgrey dimgrey
slategrey""")

# -lled and -lling where US English writes one l ("cancelled" and "cancelling" are kept, and
# "controlled", "compelled", "filled", "rolled" are US too).
LLED = _words("""
travelled travelling traveller modelled modelling modeller labelled labelling labeller
levelled levelling leveller signalled signalling totalled totalling fuelled fuelling channelled
channelling counselled counselling counsellor marshalled marshalling tunnelled tunnelling
jewellery jeweller jewelled dialled dialling equalled equalling funnelled funnelling marvelled
marvelling marvellous panelled panelling pedalled pedalling quarrelled rivalled rivalling
shovelled swivelled ravelled ravelling initialled duelled bevelled chiselled enamelled pencilled
grovelled libelled snorkelled tasselled towelled""")

# One l where US English writes two; and older forms it leaves, the -t past tenses among them.
ONE_L = _words("""
fulfil fulfils fulfilment fulfilments enrol enrols enrolment enrolments instalment
skilful wilful distil distils instil instils""")
OLD = _words("whilst amongst learnt spelt dreamt")

WORDS = frozenset(OUR + ISE + YSE + RE + OTHERS + LLED + ONE_L + OLD)

# Words of six letters or more are found inside longer ones; shorter ones ("grey", "mum") only as
# the whole word, since they sit inside US words ("minimum"), and so are a few longer ones that
# begin US words ("programmer", "fulfill", "distill").
WHOLE = frozenset(w for w in WORDS if len(w) < 6) | {
    "programme",
    "programmes",
    "fulfil",
    "distil",
    "instil",
}


def _trie(words) -> re.Pattern:
    """One pattern for the words, as a tree of their letters: a flat alternation of hundreds of
    words reads the repository twenty times slower. At each place it takes the longest word."""
    tree: dict = {}
    for w in words:
        node = tree
        for ch in w:
            node = node.setdefault(ch, {})
        node[""] = {}

    def pattern(node: dict) -> str:
        branches = [re.escape(ch) + pattern(sub) for ch, sub in sorted(node.items()) if ch]
        if not branches:
            return ""
        body = branches[0] if len(branches) == 1 else "(?:" + "|".join(branches) + ")"
        return f"(?:{body})?" if "" in node else body

    return re.compile(pattern(tree))


LONG = _trie(WORDS - WHOLE)
ANY = _trie(WORDS)  # over lowercase text, for the lines that may hold a British word

# US words that hold a British one.
US = {"analyses": "the plural of analysis"}

# Names from outside that keep their own spelling: each with its reason. Matched in the text,
# case ignored, before the words are read.
OUTSIDE = {
    "aria-labelledby": "the WAI-ARIA attribute, spelled so by the HTML standard",
}
OUTSIDE_RE = re.compile("|".join(map(re.escape, OUTSIDE)), re.IGNORECASE)

# Files from outside, kept as they were written: each with its reason.
OUTSIDE_FILES = {
    "connector/moolakata_connector/bip39-english.txt": "BIP-39's English word list (artefact)",
    "web/server/src/moolakata/keys/bip39-english.txt": "BIP-39's English word list (artefact)",
    "docs/external/schwab-py-LICENSE": "schwab-py's license, copied as it is",
    "docs/external/schwab-py-auth.rst": "schwab-py's page, copied as it is",
}

# Words a file keeps, each with its reason: a committed revision is never changed (S14.1.3),
# so a stored value it names stays as it named it.
KEPT = {
    "web/server/src/moolakata/store/alembic/versions/0001_the_initial_schema.py": {
        "collectable": "the account type as this revision made it, which 0003 renames",
    },
    "web/server/src/moolakata/store/alembic/versions/0003_collectibles.py": {
        "collectable": "the account type as 0001 made it, which this revision renames",
    },
}

# A string's escape runs into the word after it: "\tcolour" is a tab and "colour".
ESCAPE = re.compile(r"\\[ntr](?=[A-Za-z])")
RUN = re.compile(r"[A-Za-z]+")
PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")

# Not ours to spell, or not text: the submodules, vendored libraries, lockfiles, generated output
# (the API's document and types from the routes, the mutation runs' records, the tests' times),
# and this test and its list, which name the words.
SKIP_TOP = {"agents", "coworker"}
SKIP_UNDER = ("web/ui/vendor/", "docs/hardening/mutation/")
SKIP = {
    "docs/handoff.md",
    "web/ui/api/openapi.json",
    "web/ui/api/types.js",
    "web/ui/api/fields.js",
    "web/server/tests/durations.json",
    "web/server/tests/test_spelling.py",
    "web/server/tests/spelling_unswept.json",
}
BINARY = (".png", ".jpg", ".ico", ".gif", ".pdf", ".gz", ".tgz", ".zip", ".woff", ".woff2", ".ttf")


@dataclass(frozen=True)
class Hit:
    line: int  # 0 for the file's name
    word: str  # the British word
    token: str  # the word or identifier part it was found in


def words_in(text: str) -> list[tuple[str, str]]:
    """Each British word in a line of text, with the word or identifier part that holds it."""
    if not ANY.search(text.lower()):
        return []
    text = ESCAPE.sub(" ", OUTSIDE_RE.sub(" ", text))
    found = []
    for run in RUN.findall(text):
        for part in PART.findall(run):
            token = part.lower()
            if token in US:
                continue
            if token in WHOLE:
                found.append((token, token))
            elif m := LONG.search(token):
                found.append((m.group(), token))
    return found


def hits(name: str, text: str) -> list[Hit]:
    """The British words in a file: its name's, then its lines'."""
    found = [Hit(0, w, t) for w, t in words_in(name)]
    low = text.lower()
    if len(low) != len(text):  # a letter lowered into two ("İ"): keep each place where it was
        low = "".join(c if len(c.lower()) > 1 else c.lower() for c in text)
    n, at, line_start = 1, 0, -1
    for m in ANY.finditer(low):
        start = low.rfind("\n", 0, m.start()) + 1
        if start == line_start:
            continue  # this line is read already
        n += low.count("\n", at, start)
        at = line_start = start
        end = low.find("\n", start)
        found += [Hit(n, w, t) for w, t in words_in(text[start : None if end < 0 else end])]
    return found


def ours(names: list[str]) -> list[str]:
    """The files of those named that are ours to spell."""
    return [
        n
        for n in names
        if n.split("/")[0] not in SKIP_TOP
        and not n.startswith(SKIP_UNDER)
        and n not in SKIP
        and n not in OUTSIDE_FILES
        and not n.endswith(".lock")
        and not n.lower().endswith(BINARY)
    ]


def scan(root: Path, names: list[str]) -> dict[str, list[Hit]]:
    """Each file with British words, and its hits."""
    found = {}
    for name in ours(names):
        try:
            data = (root / name).read_bytes()
        except FileNotFoundError, IsADirectoryError:
            continue
        if b"\0" in data:
            continue
        try:
            text = data.decode()
        except UnicodeDecodeError:
            continue
        kept = KEPT.get(name, {})
        if h := [x for x in hits(name, text) if x.word not in kept]:
            found[name] = h
    return found


def tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=paths.ROOT,
        capture_output=True,
        check=True,
    ).stdout
    return [n for n in out.decode().split("\0") if n]


def _where(name: str, h: Hit) -> str:
    at = f"{name}:{h.line}" if h.line else f"{name} (its name)"
    within = f" in '{h.token}'" if h.token != h.word else ""
    return f"{at}: '{h.word}'{within}"


def ratchet(found: dict[str, list[Hit]], unswept: dict[str, int]) -> list[str]:
    """What breaks the rule: British words in a file not on the unswept list, or more of them
    than its count; and a listed file whose count fell, so the list is lowered with it."""
    problems = []
    for name in sorted(found.keys() | unswept.keys()):
        h, listed = found.get(name, []), unswept.get(name)
        if listed is None:
            problems += [f"{_where(name, x)} is British: write US English" for x in h]
        elif len(h) > listed:
            problems.append(
                f"{name}: {len(h)} British words, up from {listed}: write US English\n  "
                + "\n  ".join(_where(name, x) for x in h)
            )
        elif not h:
            problems.append(f"{name}: no British words left: take it off {UNSWEPT.name}")
        elif len(h) < listed:
            problems.append(f"{name}: {len(h)} British words, down from {listed}: lower its count")
    return problems


def test_the_repository_is_written_in_us_english_past_the_files_not_yet_swept():
    unswept = json.loads(UNSWEPT.read_text())
    problems = ratchet(scan(paths.ROOT, tracked()), unswept)
    assert not problems, "\n".join(problems)


def test_every_file_is_swept_so_none_is_listed():
    """A bulk change (a word added to the list) may list the files it has yet to sweep while it
    is built, and this test with them; it merges with the list empty again."""
    assert json.loads(UNSWEPT.read_text()) == {}, f"sweep the files {UNSWEPT.name} lists"


# The test's own rules.


def _scan(tmp_path: Path, files: dict[str, str]) -> dict[str, list[Hit]]:
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    return scan(tmp_path, list(files))


def test_a_british_word_in_a_file_not_listed_fails_naming_the_word_file_and_line(tmp_path):
    found = _scan(tmp_path, {"docs/notes.md": "A line.\nPick a colour.\n"})
    assert ratchet(found, {}) == ["docs/notes.md:2: 'colour' is British: write US English"]


def test_a_british_word_inside_an_identifier_is_found():
    for text, word in [
        ("colourKey = 1", "colour"),
        ("pickColour()", "colour"),
        ("COLOUR_KEY", "colour"),
        ("colour_invalid", "colour"),
        ("var(--c1-colour)", "colour"),
        ("byOrganisation", "organisation"),
        ("uncategorised", "categorise"),
        ('"\\tcolour INTEGER"', "colour"),
        ("aria-label greyed", "greyed"),
        ("isLabelledBy", "labelled"),
    ]:
        assert [w for w, _ in words_in(text)] == [word], text


def test_a_long_british_word_is_found_inside_a_longer_one():
    assert words_in("watercolour colourmenu") == [
        ("colour", "watercolour"),
        ("colour", "colourmenu"),
    ]


def test_us_words_and_the_kept_spellings_pass():
    text = """cancelled cancelling otherwise precise exercise rise promise advertise surprise
    enterprise expertise compromise concise franchise merchandise revise supervise devise
    comprise disguise premise raise noise cruise wise minimum maximum color organize fulfill
    fulfilled programmer programmed distilled analyses controlled filled installment labeled
    gray"""
    assert words_in(text) == []


def test_a_short_british_word_is_found_only_as_a_whole_word():
    assert words_in("Mum's grey minimum greyhound") == [("mum", "mum"), ("grey", "grey")]


def test_an_outside_name_is_allowed_but_not_our_own_name_like_it():
    assert words_in('<ul aria-labelledby="t">') == []
    assert words_in("labelledBy=${id}") == [("labelled", "labelled")]


def test_a_file_name_is_read_as_well(tmp_path):
    found = _scan(tmp_path, {"web/ui/kit/colour.js": "export const x = 1;\n"})
    assert ratchet(found, {}) == [
        "web/ui/kit/colour.js (its name): 'colour' is British: write US English"
    ]


def test_a_listed_file_fails_when_its_count_goes_up(tmp_path):
    found = _scan(tmp_path, {"a.md": "colour\nflavour\n"})
    assert ratchet(found, {"a.md": 1}) == [
        "a.md: 2 British words, up from 1: write US English\n"
        "  a.md:1: 'colour'\n  a.md:2: 'flavour'"
    ]
    assert ratchet(found, {"a.md": 2}) == []


def test_a_listed_file_that_is_clean_fails_until_it_is_taken_off(tmp_path):
    found = _scan(tmp_path, {"a.md": "color\n"})
    assert ratchet(found, {"a.md": 3, "gone.md": 1}) == [
        "a.md: no British words left: take it off spelling_unswept.json",
        "gone.md: no British words left: take it off spelling_unswept.json",
    ]


def test_a_listed_file_whose_count_fell_fails_until_it_is_lowered(tmp_path):
    found = _scan(tmp_path, {"a.md": "colour\n"})
    assert ratchet(found, {"a.md": 3}) == ["a.md: 1 British words, down from 3: lower its count"]


def test_what_is_not_ours_or_not_text_is_not_read(tmp_path):
    (tmp_path / "art.bin").write_bytes(b"colour\0")
    (tmp_path / "latin1.txt").write_bytes("colour \xe9".encode("latin-1"))
    (tmp_path / "sub").mkdir()
    files = {
        "agents/CLAUDE.md": "colour",
        "coworker/x.md": "colour",
        "web/ui/vendor/lib/a.js": "colour",
        "web/server/uv.lock": "colour",
        "web/ui/api/types.js": "colour",
        "docs/shot.PNG": "colour",
        "web/server/src/moolakata/keys/bip39-english.txt": "artefact",
    }
    assert _scan(tmp_path, files) == {}
    assert scan(tmp_path, ["art.bin", "latin1.txt", "sub", "missing.md"]) == {}


def test_a_letter_that_lowers_into_two_keeps_the_lines_and_words_in_place():
    assert hits("a.md", "İstanbul İ\nİ colour\n") == [Hit(2, "colour", "colour")]


def test_a_word_a_file_keeps_is_allowed_there_alone(tmp_path, monkeypatch):
    monkeypatch.setitem(KEPT, "old.py", {"colour": "a stored value"})
    found = _scan(tmp_path, {"old.py": "colour flavour\n", "new.py": "colour\n"})
    assert {n: [h.word for h in x] for n, x in found.items()} == {
        "old.py": ["flavour"],
        "new.py": ["colour"],
    }


def test_each_kept_word_is_still_in_its_file():
    for name, words in KEPT.items():
        found = {h.word for h in hits(name, (paths.ROOT / name).read_text())}
        assert set(words) <= found, f"{name} no longer holds {set(words) - found}: take it off KEPT"


def test_every_us_word_and_outside_name_holds_a_british_word_and_each_outside_file_is_there():
    for name in [*US, *OUTSIDE]:
        assert ANY.search(name.lower()), name
    assert OUTSIDE_FILES.keys() <= set(tracked())
