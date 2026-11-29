"""How the documents cite issues (requirements README, how the requirements are organised), and
what they must name."""

import re
import tomllib

import pytest

from moolakata import paths
from moolakata.dev import doccheck

URL = "https://github.com/MojoKata/MoolaKata/issues/"


@pytest.mark.parametrize(
    ("line", "found"),
    [
        (f"a gap ([G#581]({URL}581)).", []),
        (f"later work ([F#560]({URL}560)).", []),
        (f"an issue ([#7]({URL}7)).", []),
        (f"out of scope ([NO#585]({URL}585)).", []),
        ("[NO#585] alone", ["[NO#585] links to no issue"]),
        (f"[N#585]({URL}585)", ["[N#585]: the prefix is G, F, NO or none"]),
        ("the form `[G#n]` is an example, not a citation", []),
        ("[G#581] alone", ["[G#581] links to no issue"]),
        ("[#7] alone", ["[#7] links to no issue"]),
        (f"[F#560]({URL}561)", [f"[F#560] links to {URL}561, not issue 560"]),
        (
            "[G#5](https://github.com/other/repo/issues/5)",
            ["[G#5] links to https://github.com/other/repo/issues/5, not issue 5"],
        ),
        ("[G#5](gaps.md)", ["[G#5] links to gaps.md, not issue 5"]),
        (
            f"two: [G#1]({URL}1) and [F#2]({URL}3)",
            [f"[F#2] links to {URL}3, not issue 2"],
        ),
    ],
)
def test_an_issue_is_cited_by_a_link_to_that_issue(line, found):
    assert doccheck.issue_link_problems(line) == found


@pytest.mark.parametrize(
    ("line", "cited"),
    [
        ("as G25 says", ["G25"]),
        ("(L14) and (G8)", ["L14", "G8"]),
        (f"[G#581]({URL}581)", []),
        ("a G-code, L-shaped, AG12, L1x, 4G5", []),
        ("Q8 is a question", []),
    ],
)
def test_a_retired_gap_or_later_id_is_found(line, cited):
    assert [m.group(0) for m in doccheck.RETIRED.finditer(line)] == cited


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("8. **Not in this version**: line items, handwriting.", ["this version"]),
        ("comes in a later version, or a future version", ["a later version", "a future version"]),
        ("not in this release", ["this release"]),
        ("It is no longer kept.", ["no longer"]),
        ("**Lock now** locks it; `2026-10-09` is a date.", []),
        ("after the first release ([F#565]), and the next release's pull request", []),
        ("8. **Not read**: line items ([#628]).", []),
    ],
)
def test_a_version_or_status_is_found_in_labels_and_prose(line, found):
    assert doccheck.statement_words(line) == found


def test_every_direct_dependency_of_the_server_has_its_ruling_in_s17_2():
    """S17.2 rules on each of the server's own dependencies, as the register lists them."""
    spec = tomllib.loads((paths.WEB / "server" / "pyproject.toml").read_text())["project"]
    names = [re.split(r"[<>=!~;\[ ]", d, maxsplit=1)[0] for d in spec["dependencies"]]
    ruling = (doccheck.REQ / "S17-implementation-02-server-dependencies.md").read_text().lower()
    assert names
    assert [n for n in names if not re.search(rf"\b{re.escape(n.lower())}\b", ruling)] == []


def test_s17_1_s_layout_names_every_document_and_folder_tracked_in_docs():
    """S17.1's `docs/` entry is where a reader learns what lives where, so it names each
    document and folder, and each of the mockups' files."""
    layout = (doccheck.REQ / "S17-implementation-01-layout.md").read_text()
    entry = layout.split("\n   docs/", 1)[1].split("\n   web/", 1)[0]
    named = set(re.findall(r"[A-Za-z][\w.-]*\.(?:md|py|html)|[a-z][\w-]*/", entry))
    parts = [p.split("/") for p in doccheck.git("ls-files", "docs").splitlines()]
    tracked = {p[1] + "/" if len(p) > 2 else p[1] for p in parts}
    tracked |= {p[2] for p in parts if p[1] == "mockups"}
    assert {"requirements/", "schema.md", "mockups/", "check.py"} <= tracked
    assert sorted(tracked - named) == []


@pytest.mark.parametrize(
    ("rows", "found"),
    [
        (["Acct", "Bud", "User"], []),
        (["Bud", "Acct"], ["docs/schema.md: §3: prefixes out of byte order at Bud"]),
        (["Acct", "Acct"], ["docs/schema.md: §3: prefix Acct is listed twice"]),
        ([], []),
    ],
)
def test_the_schema_s_one_table_of_prefixes_is_in_byte_order_with_each_prefix_once(rows, found):
    """§3 is one table, with no subsections; the tables of the other sections aren't read."""
    table = "".join(f"| {r} | {r}x | about it |\n" for r in rows)
    text = (
        "## 2. Primary keys\n\n| Zed | a |\n\n## 3. Prefixes\n\n| Prefix | Table | Description |\n"
        f"|---|---|---|\n{table}\n## 4. Soft deletes\n\n| Ab | b |\n"
    )
    assert doccheck.prefix_problems(text) == found


def test_the_schema_md_in_the_repository_passes_its_prefix_checks():
    text = doccheck.SCHEMA.read_text()
    assert text.count("\n| Prefix ") == 1
    assert doccheck.prefix_problems(text) == []


def test_s17_1_s_layout_names_the_generated_mockup_where_the_build_writes_it():
    """The generated mockup is not tracked, so the test above can't ask for it; S12.9 has
    `web/ui/mockup/build.py` write it into `docs/mockups/`, and the layout says so."""
    layout = (doccheck.REQ / "S17-implementation-01-layout.md").read_text()
    entry = layout.split("\n   docs/", 1)[1].split("\n   web/", 1)[0]
    mockups = " ".join(entry.split("mockups/ (", 1)[1].split())
    assert "MoolaKata-app.html" in mockups
    assert "web/ui/mockup/build.py" in mockups
    assert "S12.9" in mockups
