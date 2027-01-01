"""Courier's emails (requirements S19.7.3, S19.3.5.1): each template takes exactly the values it
names, each of its kind and within its limit, its links only at the server's address Courier
holds, and writes its email from them, each value as it came in the text part and escaped in the
HTML part. Table-driven over every template and every key it takes: each kind's refusals (a
value missing, extra, of another kind, past its limit, holding a line break, a link elsewhere)
for every key of that kind, and the words that turn on a value (one or many, a day, an hour)."""

import html

import pytest
from moolakata_courier import mail_templates as T

ADDRESS = "https://money.example.lan"
ENTRY = {"title": "Statement & <due>", "about": "Checking · Dec 2026"}


def good(name: str) -> dict:
    """Values the template takes, each key's its own, so each is found where it is written."""
    out = {}
    for key, kind in T.TEMPLATES[name].values.items():
        if isinstance(kind, T.Text):
            out[key] = f"{key} & <co>"
        elif isinstance(kind, T.Link):
            out[key] = f"{ADDRESS}/ui/{key}#token"
        elif isinstance(kind, T.Items):
            out[key] = [ENTRY, {"title": "Second", "about": "Savings"}]
        else:
            out[key] = kind.example()
    return out


def _texts(kinds: dict, values: dict):
    """Each text value, an entry's too, by its key: written as it came (a day is written out)."""
    for k, kind in kinds.items():
        if isinstance(kind, T.Text):
            yield k, values[k]
        elif isinstance(kind, T.Items):
            for entry in values[k]:
                yield from _texts(kind.fields, entry)


@pytest.mark.parametrize("name", sorted(T.TEMPLATES))
def test_each_kinds_example_is_a_value_it_takes(name):
    sample = {k: kind.example() for k, kind in T.TEMPLATES[name].values.items()}
    assert T.check(name, sample, "https://money.example.lan/") == sample


@pytest.mark.parametrize("name", sorted(T.TEMPLATES))
def test_each_template_writes_each_value_into_both_parts_escaped_in_the_html(name):
    values = good(name)
    assert T.check(name, values, ADDRESS) == values
    made = T.render(name, values)
    assert made.subject.startswith(T.PREFIX) and made.text.endswith("\n")
    assert made.html.startswith("<!DOCTYPE html>")
    assert f"<title>{html.escape(made.subject.removeprefix(T.PREFIX))}</title>" in made.html
    for key, v in _texts(T.TEMPLATES[name].values, values):
        assert v in made.text, key
        assert html.escape(v) in made.html, key
        assert v == html.escape(v) or v not in made.html, key
    for key, v in values.items():
        if isinstance(T.TEMPLATES[name].values[key], T.Link):
            assert v in made.text.splitlines(), "a link alone on its line"
            assert made.html.count(f'href="{html.escape(v, quote=True)}"') == 2, "a button too"


def faults(kind) -> list[tuple]:
    """Each way a value of `kind` is refused: what it is, the value, its code, and the word its
    refusal names where that is not the key (an entry's field)."""
    if isinstance(kind, T.Text):
        return [
            ("past its limit", "x" * (kind.most + 1), "mail-value-too-long"),
            ("a line break", "two\nlines", "mail-value-not-one-line"),
            ("a line separator", "two\u2028lines", "mail-value-not-one-line"),
            ("blank", "  ", "mail-value-not-text"),
            ("a number", 5, "mail-value-not-text"),
            ("null", None, "mail-value-not-text"),
        ]
    if isinstance(kind, T.Link):
        out = [
            ("elsewhere", "https://evil.example/ui/x", "mail-link-elsewhere"),
            ("at a longer host", f"{ADDRESS}.evil.example/ui", "mail-link-elsewhere"),
            ("at another scheme", "http://money.example.lan/ui", "mail-link-elsewhere"),
            ("holding a space", f"{ADDRESS}/ui/a b", "mail-link-elsewhere"),
            ("holding a line break", f"{ADDRESS}/ui/a\n", "mail-link-elsewhere"),
            ("past its limit", f"{ADDRESS}/" + "x" * T.LINK_MOST, "mail-value-too-long"),
            ("empty", "", "mail-value-not-link"),
            ("a number", 5, "mail-value-not-link"),
        ]
        return out if kind.blank else [*out, ("null", None, "mail-value-not-link")]
    if isinstance(kind, T.Count):
        return [
            ("below its range", kind.lo - 1, "mail-value-not-count"),
            ("above its range", kind.hi + 1, "mail-value-not-count"),
            ("a yes or no", True, "mail-value-not-count"),
            ("text", str(kind.lo), "mail-value-not-count"),
            ("a fraction", kind.lo + 0.5, "mail-value-not-count"),
            ("null", None, "mail-value-not-count"),
        ]
    if isinstance(kind, T.Day):
        return [
            ("no such day", "2026-02-30", "mail-value-not-day"),
            ("without dashes", "20261228", "mail-value-not-day"),
            ("an ISO week", "2026-W52-1", "mail-value-not-day"),
            ("with a time", "2026-12-28T07:00", "mail-value-not-day"),
            ("a number", 20261228, "mail-value-not-day"),
            ("null", None, "mail-value-not-day"),
        ]
    assert isinstance(kind, T.Items), kind
    return [
        ("empty", [], "mail-value-not-list"),
        ("not a list", ENTRY, "mail-value-not-list"),
        ("past its most", [ENTRY] * (kind.most + 1), "mail-list-too-long"),
        ("an entry not values", ["Statement due"], "mail-values-not-keyed", "alerts"),
        ("an entry missing a field", [{"title": "Statement due"}], "mail-value-missing", "about"),
        ("an entry with another field", [{**ENTRY, "link": ADDRESS}], "mail-value-extra", "link"),
        ("its field too long", [{**ENTRY, "title": "x" * 201}], "mail-value-too-long", "title"),
        (
            "its field a line break",
            [{**ENTRY, "about": "a\nb"}],
            "mail-value-not-one-line",
            "about",
        ),
    ]


CASES = [
    pytest.param(name, key, value, code, named[0] if named else key, id=f"{name}-{key}-{what}")
    for name in sorted(T.TEMPLATES)
    for key, kind in T.TEMPLATES[name].values.items()
    for what, value, code, *named in faults(kind)
]


@pytest.mark.parametrize(("name", "key", "value", "code", "named"), CASES)
def test_a_value_of_another_kind_or_past_its_limit_is_refused_by_its_key(
    name, key, value, code, named
):
    """Refused by the key it is about, an entry's by its field."""
    with pytest.raises(T.Invalid) as e:
        T.check(name, {**good(name), key: value}, ADDRESS)
    assert e.value.code == code
    named_in = {e.value.values.get("key"), e.value.values.get("entry")}
    named_in |= set(str(e.value.values.get("keys", "")).split(", "))
    assert named in named_in, e.value.values


def test_each_refusal_names_its_problem_by_its_code_and_values():
    """Each refusal's words are Courier's table's, made by their code (S17.3.11): the code
    names the problem, the values what it is about."""

    def said(name, values, address=ADDRESS) -> tuple[str, dict]:
        with pytest.raises(T.Invalid) as e:
            T.check(name, values, address)
        return e.value.code, e.value.values

    invite = good("invitation")
    email = {"email": "invitation", "entry": "none"}
    alerts = {"email": "", "entry": "alerts"}
    assert said("invitation", {**invite, "household": "x" * 61}) == (
        "mail-value-too-long",
        {"key": "household", "most": 60},
    )
    assert said("invitation", {**invite, "days": 0}) == (
        "mail-value-not-count",
        {"key": "days", "least": 1, "most": 30},
    )
    assert said("invitation", {**invite, "link": "https://evil.example/"}) == (
        "mail-link-elsewhere",
        {"key": "link", "at": ADDRESS},
    )
    assert said("invitation", invite, None) == (
        "mail-link-elsewhere",
        {"key": "link", "at": "none"},
    )
    assert said("invitation", {k: v for k, v in invite.items() if k != "link"}) == (
        "mail-value-missing",
        {"keys": "link", "n": 1, **email},
    )
    assert said("invitation", {"name": "Dave"}) == (
        "mail-value-missing",
        {"keys": "by, household, username, link, days", "n": 5, **email},
    )
    assert said("invitation", {**invite, "text": "x", "html": "y"}) == (
        "mail-value-extra",
        {"keys": "html, text", **email},
    )
    assert said("invitation", "name=Dave") == ("mail-values-not-keyed", email)
    digest = good("alert-digest")
    assert said("alert-digest", {**digest, "alerts": [{"title": "t"}]}) == (
        "mail-value-missing",
        {"keys": "about", "n": 1, **alerts},
    )
    assert said("alert-digest", {**digest, "alerts": [ENTRY] * 101}) == (
        "mail-list-too-long",
        {"key": "alerts", "most": 100},
    )
    assert said("access-token", {**good("access-token"), "until": "2026-W52-1"}) == (
        "mail-value-not-day",
        {"key": "until"},
    )
    for name in ("a-letter-of-its-own", None, 5):
        with pytest.raises(T.Invalid) as e:
            T.check(name, {}, ADDRESS)
        assert (e.value.code, e.value.values) == ("mail-template-unknown", {"name": str(name)})


def test_a_value_at_its_limit_or_null_where_it_may_be_is_taken():
    values = {**good("invitation"), "household": "x" * 60, "days": 30}
    assert T.check("invitation", values, ADDRESS) == values
    alert = {**good("alert"), "link": None}
    assert T.check("alert", alert, ADDRESS)["link"] is None
    link = f"{ADDRESS}/" + "x" * (T.LINK_MOST - len(ADDRESS) - 1)
    assert T.check("signup-approved", {**good("signup-approved"), "link": link}, ADDRESS)


@pytest.mark.parametrize(
    ("name", "over", "subject", "said", "unsaid"),
    [
        ("alert", {"link": None}, "Alert: title & <co>", ["title & <co>\nabout & <co>"],
         ["fix & <co>:", ADDRESS]),
        ("alert", {}, "Alert: title & <co>", [f"fix & <co>:\n\n{ADDRESS}/ui/link#token"], []),
        ("alert-digest", {"alerts": [ENTRY], "more": 0}, "1 new alert",
         ["- Statement & <due> (Checking · Dec 2026)\n"], ["more"]),
        ("alert-digest", {"more": 3}, "5 new alerts",
         ["- Statement & <due> (Checking · Dec 2026)\n- Second (Savings)\n- and 3 more\n"], []),
        ("invitation", {"days": 1}, "by & <co> invited you", ["for a day."], []),
        ("invitation", {"days": 7}, "by & <co> invited you", ["for a week."], []),
        ("invitation", {"days": 30}, "by & <co> invited you", ["for 30 days."], []),
        ("reset-password", {"hours": 1}, "Reset your password", ["for an hour."], []),
        ("reset-password", {"hours": 24}, "Reset your password", ["for a day."], []),
        ("reset-password", {"hours": 48}, "Reset your password", ["for 48 hours."], []),
        ("password-changed", {"revoked": 0}, "Your password was changed",
         ["every session was signed out. If"], ["access token"]),
        ("password-changed", {"revoked": 1}, "Your password was changed",
         ["signed out and its access token revoked."], []),
        ("password-changed", {"revoked": 3}, "Your password was changed",
         ["signed out and its 3 access tokens revoked."], []),
        ("recovery-code-sign-in", {"left": 1}, "A sign-in with a recovery code", ["1 is left."],
         []),
        ("recovery-code-sign-in", {"left": 0}, "A sign-in with a recovery code", ["0 are left."],
         []),
        ("access-token", {"until": "2026-03-05"}, "An access token was made",
         ["until Mar 5, 2026."], []),
        ("two-step-off-by-admin", {}, "Two-step sign-in was turned off",
         ["by & <co>, an admin, turned it off for you."], []),
        ("new-address-sign-in", {"days": 90}, "A sign-in from a new address",
         ["in the last 90 days."], []),
        ("test", {}, "Test email", ["This is a test email from server & <co>."], []),
    ],
)  # fmt: skip
def test_the_words_that_turn_on_a_value(name, over, subject, said, unsaid):
    values = T.check(name, {**good(name), **over}, ADDRESS)
    made = T.render(name, values)
    assert made.subject == T.PREFIX + subject
    for words in said:
        assert words in made.text, made.text
    for words in unsaid:
        assert words not in made.text, made.text


def test_a_list_is_bullets_in_both_parts():
    made = T.render("alert-digest", T.check("alert-digest", good("alert-digest"), ADDRESS))
    assert (
        "<ul><li>Statement &amp; &lt;due&gt; (Checking · Dec 2026)</li><li>Second (Savings)</li>"
        "</ul>"
    ) in made.html


@pytest.mark.parametrize(
    ("address", "ok"),
    [
        ("https://money.example.lan", True),
        ("http://192.168.1.20:8080", True),
        ("https://money.example.lan/moolakata", True),
        ("https://money.example.lan/", True),
        ("ftp://money.example.lan", False),
        ("https://money.example.lan/?x=1", False),
        ("https://money.example.lan/#top", False),
        ("https://jane@money.example.lan", False),
        ("https://money example.lan", False),
        ("https://", False),
        ("https://money.example.lan/" + "x" * 480, False),
        (None, False),
        (5, False),
    ],
)
def test_the_servers_address_is_http_or_https_a_host_and_a_path_at_most(address, ok):
    assert T.address_ok(address) is ok


# The words every message keeps (R3.12, R3.15, S19.7.3.1): the server's rules for its own text,
# its tests' helpers on the path (conftest), held for Courier's words here.


def _sample(name: str) -> dict:
    return {k: kind.example() for k, kind in T.TEMPLATES[name].values.items()}


@pytest.mark.parametrize("name", sorted(T.TEMPLATES))
def test_each_templates_words_keep_the_rules_of_every_message(name):
    """A subject that starts "MoolaKata · ", no "MoolaKata" in the text or HTML part (a
    household's or a person's name, and the server's address, come only as values), no
    contraction, US English, nothing exclaimed, and a link's button in Title Case."""
    import re

    import uitext
    from test_contractions import found_in
    from test_spelling import words_in

    made = T.render(name, T.check(name, _sample(name), ADDRESS))
    assert made.subject.startswith("MoolaKata · ") and "\n" not in made.subject
    assert "MoolaKata" not in made.subject.removeprefix("MoolaKata · ")
    assert "MoolaKata" not in made.text and "MoolaKata" not in made.html
    shown = html.unescape(re.sub(r"<[^>]*>", " ", made.html))  # the HTML part's words
    for words in (made.subject, made.text, shown):
        assert found_in(words) == [], name
        assert [w for line in words.splitlines() for w in words_in(line)] == [], name
        assert "!" not in words, "no exclaiming"
    _, blocks = T.TEMPLATES[name].make(_sample(name))
    for label in [b.label for b in blocks if isinstance(b, T.Go)]:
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


class _Read(dict):
    """Values that keep which keys the words read."""

    def __init__(self, values: dict, read: set, at: str = "") -> None:
        super().__init__(values)
        self.read, self.at = read, at

    def __getitem__(self, key):
        self.read.add(self.at + key)
        v = super().__getitem__(key)
        if isinstance(v, list):
            return [_Read(e, self.read, f"{self.at}{key}.") if isinstance(e, dict) else e
                    for e in v]  # fmt: skip
        return v

    def get(self, key, default=None):
        if key not in self:
            self.read.add(self.at + key)
            return default
        return self[key]


def _declared(kinds: dict, at: str = "") -> set[str]:
    out = set()
    for k, kind in kinds.items():
        out.add(at + k)
        if isinstance(kind, T.Items):
            out |= _declared(kind.fields, f"{at}{k}.")
    return out


def test_the_schema_and_the_words_are_one_list_of_templates():
    """S19.7.3.4: every template the schema declares has its words, and none more."""
    assert set(T.SCHEMA) == set(T.TEMPLATES) and len(T.SCHEMA) == 18
    for name, spec in T.SCHEMA.items():
        assert T.TEMPLATES[name].kind == spec["kind"]
        assert set(T.TEMPLATES[name].values) == set(spec["values"])


@pytest.mark.parametrize("name", sorted(T.TEMPLATES))
def test_each_templates_words_read_the_keys_its_schema_declares_and_no_other(name):
    """S19.7.3.4: the words use only the keys the schema declares, and every one of them, a
    list's entries' fields too (a link that may be null read whether or not it is)."""
    kinds = T.TEMPLATES[name].values
    read: set[str] = set()
    values = good(name)
    T.TEMPLATES[name].make(_Read(T.check(name, values, ADDRESS), read))
    assert read == _declared(kinds), name


def test_a_schema_with_a_kind_of_its_own_is_refused():
    with pytest.raises(ValueError, match="no value kind 'shade'"):
        T.kind_of({"kind": "shade"})
