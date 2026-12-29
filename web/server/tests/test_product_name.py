"""No word the app shows names the product as a speaker or a subject (requirements R3.15): a
refusal, an alert, a status line, a notice, a dialog, a pill, a tooltip, a guide, the
connector's and Courier's pages say what acts (this server, your server, the connector, Courier)
or what it is (*Version 1.6.0*), never "MoolaKata". The words are read where
`test_contractions` reads them: the server's, the connector's and Courier's strings (never a
docstring or a comment), the browser's literals and its templates' text, the help guides, the
hand-written mockup, the browser's own HTML, and what the requirements and the link protocol
quote.

The name in a file, command, image, package, header or repository name or an address is no
proper noun (`moolakata-1.6.0-amd64.bundle.tar`, `X-MoolaKata-Confirm`, `MojoKata/MoolaKata`),
and an email's subject starts with it (*MoolaKata · Reset your password*, S19.7.3): neither is
read. Where the name stands for the product as a thing (the browser tab's title, the brand by
the logo, the welcome's heading) it is kept in KEPT, by its file and its exact words, with its
reason."""

import re

import test_contractions as words

from moolakata import paths

# The name as a word on its own: not inside a path, a file, a header's or a package's name
# (`/MoolaKata`, `MoolaKata-mock.html`, `X-MoolaKata-`), and not an email's subject's prefix.
NAME = re.compile(r"(?<![\w/.-])MoolaKata(?![\w-]|\.\w| ·)")

# The name kept where it names the product as a thing, or where a protocol or a file format
# wants a program's name: by file, its exact words and their reason.
KEPT: dict[str, dict[str, str]] = {
    "web/ui/index.html": {
        "<title>MoolaKata</title>": "the browser tab's title before the app draws one",
    },
    "web/ui/components/frame.js": {
        "`${text} · MoolaKata` : 'MoolaKata'": "the browser tab's title: the page, then the app",
    },
    "web/ui/components/auth.js": {
        "`${title} · MoolaKata`": "the browser tab's title on the sign-in screens",
        "}}>MoolaKata</b>": "the brand beside the logo on the sign-in screens' card",
    },
    "web/ui/screens/linked.js": {
        "`${h.name || h.serverName} · MoolaKata`": "the linked window's browser tab title",
    },
    "web/ui/screens/new-server.js": {
        'title="Welcome to MoolaKata"': "the welcome names the product being set up (S12.14.1)",
    },
    "web/ui/guides/new-server.md": {
        "# Welcome to MoolaKata": "the guide's heading is the screen's title (S12.7.4)",
    },
    "docs/mockups/MoolaKata-mock.html": {
        "<title>MoolaKata mockup</title>": "the mockup's own title: a page about the product",
        "MoolaKata's clickable mockup": "the mockup's note to its readers, in a comment",
        '<b style="font-size:17px">MoolaKata</b>': "the brand beside the logo on the sign-in "
        "screens' card",
        "authCard('Welcome to MoolaKata'": "the welcome names the product being set up",
        "<h1>Welcome to MoolaKata</h1>": "the welcome guide's heading is the screen's title",
    },
    "web/server/src/moolakata/app.py": {
        'title="MoolaKata"': "the API document's title: the product's name",
    },
    "web/server/src/moolakata/contract.py": {
        'title="MoolaKata"': "the API document's title: the product's name",
    },
    "web/server/src/moolakata/host.py": {
        '"MoolaKata host"': "the host listener's app title, never served (its documents are off)",
    },
    "web/server/src/moolakata/main.py": {
        '"MoolaKata server"': "the command's description in its own help: the program named",
    },
    "web/server/src/moolakata/mcp.py": {
        'realm="MoolaKata MCP"': "the authentication realm, a protocol's name for the endpoint",
        '"name": "MoolaKata"': "the MCP server's name, which an assistant lists it by",
    },
    "web/server/src/moolakata/mail.py": {
        'f"MoolaKata ({household}) <{mailbox}>"': "an email's sender, named as its subject is",
        'f"MoolaKata ({household}) <moolakata@localhost>"': "an email's sender, named as its "
        "subject is",
    },
    "web/server/src/moolakata/net.py": {
        '"User-Agent": "MoolaKata"': "the HTTP client's name, a protocol's field",
    },
    "web/server/src/moolakata/ui/profile.py": {
        'or "MoolaKata"': "the name an authenticator app lists the account under, when the "
        "server has none",
    },
    "web/server/src/moolakata/taxes/exports.py": {
        "from MoolaKata.": "the file's first line names the program that wrote it, as a TXF's "
        "A record does",
    },
    "web/server/src/moolakata/ui/taxpanels.py": {
        "prepared by MoolaKata on": "the summary's byline names the program that prepared it",
    },
    "web/server/src/moolakata/dev/coverage.py": {
        'title="MoolaKata: the server"': "the coverage report's title: a page about the "
        "project, never the app's",
    },
    "web/server/src/moolakata/dev/coverage_site.py": {
        "<title>MoolaKata coverage</title>": "the coverage site's title: a page about the "
        "project, never the app's",
        "<h1>MoolaKata coverage</h1>": "the coverage site's heading",
    },
    "web/server/src/moolakata/dev/mocks.py": {
        '"MoolaKata mock Electrum 1.0"': "dev mode's stand-in Electrum server's banner, a "
        "protocol's field",
    },
    "connector/moolakata_connector/page.py": {
        'NameOID.COMMON_NAME, "MoolaKata Connector"': "the page's own certificate's subject",
    },
    "courier/moolakata_courier/egress.py": {
        '"User-Agent": "MoolaKata Courier"': "the HTTP client's name, a protocol's field",
    },
    "courier/moolakata_courier/jobs/bitcoin.py": {
        '"server.version", "MoolaKata"': "the client's name the Electrum protocol asks for",
    },
}


def _read(name: str):
    """How a file's words for a person are found, as `test_contractions` finds them: never a
    shell script's, which speak to whoever runs them."""
    if name.endswith(".sh") or name in words.SHELL:
        return None
    return words.reader(name)


def found_in(text: str) -> list[str]:
    """The product's name used as a word in some words."""
    return [m[0] for m in NAME.finditer(text)]


def scan(root, names: list[str], kept: dict[str, dict[str, str]]) -> list[str]:
    """Each place the name is used as a word, as `file:line: words`; the name in kept words
    blanked first, each kept one that is no longer there said as well."""
    out = []
    for name in names:
        if (read := _read(name)) is None:
            continue
        try:
            text = (root / name).read_text()
        except FileNotFoundError, IsADirectoryError:
            continue
        for k in kept.get(name, {}):
            if k not in text:
                out.append(f"{name}: kept {k!r} is not there: take it out of KEPT")
            # The name blanked, the rest left, so the file still reads as its kind.
            text = text.replace(k, k.replace("MoolaKata", " " * 9))
        line = words._lines(text)
        lines = text.split("\n")
        for start, span in sorted(read(text)):
            for m in NAME.finditer(span):
                n = line(start + m.start())
                out.append(f"{name}:{n}: {lines[n - 1].strip()[:120]}")
    return out


def test_no_word_the_app_shows_names_the_product():
    found = scan(paths.ROOT, words.tracked(), KEPT)
    assert not found, (
        "say what acts or what it is (this server, the connector, Courier, Version 1.6.0), "
        "or keep it in KEPT with its reason (R3.15):\n" + "\n".join(found)
    )


# The test's own rules.


def test_the_name_is_found_as_a_word_but_not_in_a_name_or_a_subject():
    text = (
        "MoolaKata is locked. Ask MoolaKata's admin. MojoKata/MoolaKata, MoolaKata-mock.html, "
        "X-MoolaKata-Confirm, moolakata.toml, MoolaKata · Reset your password, *MoolaKata ·*, "
        "Settings shows in MoolaKata."
    )
    assert found_in(text) == ["MoolaKata", "MoolaKata", "MoolaKata"]


def test_a_file_is_read_by_where_it_is_and_kept_words_are_left_out(tmp_path):
    files = {
        "web/server/src/moolakata/a.py": '"""MoolaKata, a note."""\nX = "MoolaKata is locked."\n',
        "web/server/tests/test_a.py": 'X = "MoolaKata is locked."\n',
        "web/ui/screens/a.js": "// MoolaKata, a comment.\nconst t = 'Opens in MoolaKata';\n",
        "web/ui/guides/a.md": "# Welcome to MoolaKata\n\nMoolaKata reads it.\n",
        "docs/requirements/S1-a.md": "MoolaKata in prose. *Sync using MoolaKata Connector*\n",
        "web/a.sh": 'echo "MoolaKata is starting"\n',
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    kept = {
        "web/ui/guides/a.md": {"# Welcome to MoolaKata": "the title"},
        "web/ui/screens/a.js": {"gone": "no longer there"},
    }
    assert scan(tmp_path, list(files), kept) == [
        'web/server/src/moolakata/a.py:2: X = "MoolaKata is locked."',
        "web/ui/screens/a.js: kept 'gone' is not there: take it out of KEPT",
        "web/ui/screens/a.js:2: const t = 'Opens in MoolaKata';",
        "web/ui/guides/a.md:3: MoolaKata reads it.",
        "docs/requirements/S1-a.md:1: MoolaKata in prose. *Sync using MoolaKata Connector*",
    ]


def test_every_kept_word_holds_the_name():
    for name, kept in KEPT.items():
        for k in kept:
            assert "MoolaKata" in k, (name, k)
