"""Every email is one of MoolaKata Courier's templates (requirements S19.7.3): the server names a
template and its values, and holds no words of its own. Its names and keys are held here equal to
Courier's, read from the server's source, so an email the server sends is one Courier takes; and
Courier's words are held to the rules every message of ours keeps: a subject that starts
"MoolaKata · ", no "MoolaKata" in the text or HTML part (a household's or a person's name, and
the server's address, come only as values), no contraction, US English, and a link's button in
Title Case (R3.12)."""

import ast
import html
import re

import pytest
import uitext
from test_contractions import found_in
from test_spelling import words_in

from moolakata import paths, settings
from moolakata.mail import templates

T = templates()


def _sample(name: str) -> dict:
    return {k: kind.example() for k, kind in T.TEMPLATES[name].values.items()}


def sent_by_the_server() -> dict[str, set[frozenset[str]]]:
    """Each template the server's source names in an `Email(…)`, with the keys of each place's
    values: its second argument a string and its third a dict of string keys, always."""
    out: dict[str, set[frozenset[str]]] = {}
    for f in sorted(paths.PACKAGE.rglob("*.py")):
        for n in ast.walk(ast.parse(f.read_text())):
            if not isinstance(n, ast.Call):
                continue
            where = f"{f.relative_to(paths.PACKAGE)}:{n.lineno}"
            if getattr(n.func, "id", None) == "Email":
                assert len(n.args) >= 3, f"{where}: an Email names its template and values"
                name, values = n.args[1], n.args[2]
            elif (
                # The test email, handed to Courier as it is made: `templates().check(…)`.
                isinstance(n.func, ast.Attribute)
                and n.func.attr == "check"
                and isinstance(n.func.value, ast.Call)
                and getattr(n.func.value.func, "id", None) == "templates"
            ):
                name, values = n.args[0], n.args[1]
            else:
                continue
            assert isinstance(name, ast.Constant) and isinstance(name.value, str), where
            assert isinstance(values, ast.Dict) and all(
                isinstance(k, ast.Constant) and isinstance(k.value, str) for k in values.keys
            ), f"{where}: its values a dict of the template's keys, written out"
            out.setdefault(name.value, set()).add(frozenset(k.value for k in values.keys))
    return out


def test_the_server_sends_each_of_couriers_templates_with_its_keys_and_no_other():
    sent = sent_by_the_server()
    assert set(sent) == set(T.TEMPLATES), "every template sent, and only Courier's"
    for name, keysets in sorted(sent.items()):
        for keys in keysets:
            assert keys == set(T.TEMPLATES[name].values), name


def test_the_most_emails_a_day_is_bounded_by_couriers_cap():
    """S16.2: the setting can only lower Courier's cap, its default that cap."""
    import sys

    if str(paths.ROOT / "courier") not in sys.path:
        sys.path.insert(0, str(paths.ROOT / "courier"))
    from moolakata_courier.jobs import mail as courier_job

    from moolakata.courier import mail as courier_mail

    assert courier_mail.COURIER_CAP == courier_job.CAP == 200
    d = settings.DEFINITIONS["mailDailyMost"]
    assert (d.section, d.default) == ("email", courier_job.CAP)
    assert d.check(1) == 1 and d.check(200) == 200
    for bad in (0, 201):
        with pytest.raises(settings.Invalid):
            d.check(bad)


@pytest.mark.parametrize("name", sorted(T.TEMPLATES))
def test_each_templates_words_keep_the_rules_of_every_message(name):
    made = T.render(name, T.check(name, _sample(name), "https://money.example.lan"))
    assert made.subject.startswith("MoolaKata · ") and "\n" not in made.subject
    assert "MoolaKata" not in made.subject.removeprefix("MoolaKata · ")
    assert "MoolaKata" not in made.text and "MoolaKata" not in made.html
    shown = html.unescape(re.sub(r"<[^>]*>", " ", made.html))  # the HTML part's words
    for words in (made.subject, made.text, shown):
        assert found_in(words) == [], name
        assert [w for line in words.splitlines() for w in words_in(line)] == [], name
        assert "!" not in words, "no exclaiming"
    _, blocks = T.TEMPLATES[name].make(_sample(name))
    labels = [b.label for b in blocks if isinstance(b, T.Go)]
    for label in labels:
        assert uitext.wrong_words([label]) == [], label
        assert label in made.html


def test_a_value_is_escaped_into_the_html_and_never_read_as_markup():
    values = {**_sample("account-active"), "by": '<b onclick="x()">Ada</b> & co'}
    made = T.render("account-active", T.check("account-active", values, None))
    assert "<b onclick" not in made.html
    assert "&lt;b onclick=&quot;x()&quot;&gt;Ada&lt;/b&gt; &amp; co" in made.html
    assert '<b onclick="x()">Ada</b> & co made your account active again' in made.text


@pytest.mark.parametrize(
    ("link", "ok"),
    [
        ("https://money.example.lan", True),
        ("https://money.example.lan/ui/reset#t", True),
        ("https://money.example.lan?x", True),
        ("https://money.example.lan.evil.lan/ui", False),
        ("https://money.example.lan@evil.lan/ui", False),
        ("http://money.example.lan/ui", False),
        ("https://evil.lan/https://money.example.lan/", False),
    ],
)
def test_a_link_is_at_the_servers_address_or_under_it(link, ok):
    assert T.at(link, "https://money.example.lan/") is ok
    assert T.at(link, None) is False
