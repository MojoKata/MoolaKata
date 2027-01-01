"""Every email is one of MoolaKata Courier's templates, and the server holds none of their words
(requirements S19.7.3.4): it checks every email where the code makes it against the templates
without their words, `courier/moolakata_courier/mail_schema.json`, the one file of Courier's in
its image, and lists each by its kind (S16.2). Held here: the keys each place in the server's
source sends, written out, are the template's; the server's check and Courier's agree on every
kind of value, each limit and each link; and neither the source nor the image reads the words.
Courier's tests hold its words to the schema both ways (courier/tests/
test_mail_template_values.py)."""

import ast

import pytest
from courier_words import templates

from moolakata import mail, mailcheck, paths, settings

T = templates()
ADDRESS = "https://money.example.lan"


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


def test_the_server_sends_each_template_with_its_keys_and_no_other():
    sent = sent_by_the_server()
    schema = mailcheck.templates()
    assert set(sent) == set(schema) == set(T.TEMPLATES), "every template sent, and only these"
    for name, keysets in sorted(sent.items()):
        for keys in keysets:
            assert keys == set(schema[name]["values"]), name


def test_each_kind_is_a_short_name_of_its_own():
    names = [mailcheck.kind(n) for n in mailcheck.templates()]
    assert len(names) == 18 and len(set(names)) == len(names), "each kind's name its own"
    for name in names:
        # A short name in Sentence case, no product name, no sentence of the email's own.
        assert name[0].isupper() and len(name.split()) <= 6 and "MoolaKata" not in name, name
        assert not name.endswith("."), name
    assert mailcheck.kind("gone") == "gone", "one no longer known, by its name"


def test_the_server_holds_no_words_of_an_email():
    """S19.7.3.4: nothing in the server's source reads Courier's words, and its image carries
    the schema alone of Courier's."""
    for f in sorted(paths.PACKAGE.rglob("*.py")):
        assert "mail_templates" not in f.read_text(), f
    dockerfile = (paths.WEB / "install" / "Dockerfile").read_text()
    assert "mail_templates" not in dockerfile
    assert "COPY courier/moolakata_courier/mail_schema.json courier/moolakata_courier/" in (
        dockerfile
    )
    assert mailcheck.SCHEMA_FILE == T.SCHEMA_FILE


def _good(name: str) -> dict:
    out = {}
    for key, kind in T.TEMPLATES[name].values.items():
        if isinstance(kind, T.Link):
            out[key] = f"{ADDRESS}/ui/{key}#token"
        elif isinstance(kind, T.Items):
            out[key] = [{f: "x" for f in kind.fields}]
        else:
            out[key] = kind.example()
    return out


def _cases():
    """Each template's values as they should be, and each way a value can be wrong."""
    for name in sorted(T.TEMPLATES):
        good = _good(name)
        yield name, good
        yield name, {**good, "extra": 1}
        yield name, {k: v for k, v in good.items() if k != next(iter(good))}
        for key, kind in T.TEMPLATES[name].values.items():
            bad = {
                T.Text: ["", " ", 5, None, "x" * (getattr(kind, "most", 0) + 1), "a\nb"],
                T.Link: ["", 5, "https://elsewhere.lan/x", f"{ADDRESS}/a b", "x" * 2001, None],
                T.Count: [True, "1", getattr(kind, "lo", 0) - 1, getattr(kind, "hi", 0) + 1],
                T.Day: ["2026-13-01", "2026-W52-1", 20261228, "Dec 28"],
                T.Items: [[], "x", [{}], [{"title": "x"}] * 101, [5]],
            }[type(kind)]
            for v in bad:
                yield name, {**good, key: v}
    yield "nothing", {}
    yield 5, {}
    yield "test", None


def _outcome(check, name, values, address=ADDRESS):
    """What a check makes of the values: their email, or the code it refuses them with; the
    words of each refusal are its own table's (S17.3.11)."""
    try:
        return "ok", check(name, values, address)
    except (mailcheck.Invalid, T.Invalid) as e:
        return e.code, None


def test_the_servers_check_and_couriers_agree_on_every_value():
    """S19.7.3.4: the server refuses where the code makes an email exactly what Courier would
    refuse when handed it, with the same code; what one takes, the other takes."""
    seen = set()
    for name, values in _cases():
        ours, theirs = _outcome(mailcheck.check, name, values), _outcome(T.check, name, values)
        assert ours == theirs, (name, values)
        seen.add(ours[0])
    assert seen >= {"ok", "mail-template-unknown", "mail-value-missing", "mail-value-extra",
                    "mail-value-not-text", "mail-value-not-count", "mail-value-too-long",
                    "mail-link-elsewhere"}  # fmt: skip


@pytest.mark.parametrize("address", [None, ""])
def test_with_no_server_address_every_link_is_refused_alike(address):
    """S16.1, S19.7.3.4: with no public address set, no link is at the server's address: both
    checks refuse each template's link, naming the address it lacks, and take a template
    with none."""
    linked = 0
    for name in sorted(T.TEMPLATES):
        good = _good(name)
        ours = _outcome(mailcheck.check, name, good, address)
        assert ours == _outcome(T.check, name, good, address), name
        if any(isinstance(k, T.Link) for k in T.TEMPLATES[name].values.values()):
            linked += 1
            assert ours[0] == "mail-link-elsewhere", name
        else:
            assert ours[0] == "ok", name
    assert linked, "a template with a link"


def test_an_email_courier_would_refuse_is_a_fault_where_it_is_made(server):
    with pytest.raises(mailcheck.Invalid) as e, server.db.tx(unscoped="test") as s:
        server.services.mailer.send(s, mail.Email("a@x.lan", "account-active", {"name": "A"}))
    assert e.value.code == "mail-value-missing"
    assert server.services.mailer.outbox() == []
    with pytest.raises(ValueError, match="no value kind 'shade'"):
        mailcheck._value("k", {"kind": "shade"}, 1, None)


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
