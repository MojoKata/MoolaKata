"""Every email is one of MoolaKata Courier's templates, and the server holds none of their words
(requirements S19.7.3.4): it knows each by its name and a short name of its kind, which Settings ›
Email lists it by (S16.2), held here equal to Courier's names. What the server cannot check of an
email without the words, each value's kind and limit, is held by its tests: the keys each place
in its source sends, written out, are the template's (here), and every email a test makes is
checked by Courier's own check (conftest). Courier's tests hold the words to the rules every
message keeps (courier/tests/test_mail_template_values.py)."""

import ast

import pytest
from courier_words import templates

from moolakata import mail, paths, settings

T = templates()


def sent_by_the_server() -> dict[str, set[frozenset[str]]]:
    """Each template the server's source names in an `Email(…)`, with the keys of each place's
    values: its second argument a string and its third a dict of string keys, always."""
    out: dict[str, set[frozenset[str]]] = {}
    for f in sorted(paths.PACKAGE.rglob("*.py")):
        for n in ast.walk(ast.parse(f.read_text())):
            if not isinstance(n, ast.Call) or getattr(n.func, "id", None) != "Email":
                continue
            where = f"{f.relative_to(paths.PACKAGE)}:{n.lineno}"
            assert len(n.args) >= 3, f"{where}: an Email names its template and values"
            name, values = n.args[1], n.args[2]
            assert isinstance(name, ast.Constant) and isinstance(name.value, str), where
            assert isinstance(values, ast.Dict) and all(
                isinstance(k, ast.Constant) and isinstance(k.value, str) for k in values.keys
            ), f"{where}: its values a dict of the template's keys, written out"
            out.setdefault(name.value, set()).add(frozenset(k.value for k in values.keys))
    return out


def test_each_kind_is_one_of_couriers_templates_and_each_template_has_one():
    assert set(mail.KINDS) == set(T.TEMPLATES)
    assert len(mail.KINDS) == 18
    names = list(mail.KINDS.values())
    assert len(set(names)) == len(names), "each kind's name its own"
    for name in names:
        # A short name in Sentence case, no product name, no sentence of the email's own.
        assert name[0].isupper() and len(name.split()) <= 6 and "MoolaKata" not in name, name
        assert not name.endswith("."), name


def test_the_server_sends_each_of_couriers_templates_with_its_keys_and_no_other():
    sent = sent_by_the_server()
    assert set(sent) == set(T.TEMPLATES), "every template sent, and only Courier's"
    for name, keysets in sorted(sent.items()):
        for keys in keysets:
            assert keys == set(T.TEMPLATES[name].values), name


def test_the_server_holds_no_words_of_an_email():
    """S19.7.3.4: nothing in the server's source or image reads Courier's templates."""
    for f in sorted(paths.PACKAGE.rglob("*.py")):
        if "dev" in f.relative_to(paths.PACKAGE).parts[:1]:
            continue  # dev mode runs Courier from the checkout, beside the server
        assert "mail_templates" not in f.read_text(), f
    assert "mail_templates" not in (paths.WEB / "install" / "Dockerfile").read_text()


def test_what_the_server_checks_without_the_words():
    """S19.7.3.4: one of Courier's templates, its values by their keys; the rest is Courier's."""
    assert mail.known("invitation", {"name": "x"}, None) == {"name": "x"}
    with pytest.raises(ValueError, match="none of Courier's templates"):
        mail.known("nothing", {}, None)
    for values in (None, [], {1: "x"}):
        with pytest.raises(ValueError, match="not by their keys"):
            mail.known("test", values, None)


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
