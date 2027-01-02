"""Each setting's refusals (S16, R3.11): a value of the wrong type, blank where blank isn't
allowed, or out of its range is refused at its key, with its code and the words Settings shows
there; never read as a default."""

import datetime as dt

import pytest
from conftest import make_user

from moolakata import palette, settings
from moolakata import words as msg
from moolakata.errors import Problem
from moolakata.ids import SYSTEM

LONG = "x" * 61
PREFIX = "data:image/png;base64,"
AT_MOST = PREFIX + "A" * (settings.AVATAR_MAX - len(PREFIX))  # an image avatar at its bound


@pytest.mark.parametrize(
    ("key", "value", "refused"),
    [
        # A whole number: never a bool, a float or text.
        ("smtpPort", True, ("setting-not-whole", {})),
        ("smtpPort", 25.0, ("setting-not-whole", {})),
        ("smtpPort", "25", ("setting-not-whole", {})),
        # A blank is refused, never read as the default (R3.11).
        ("smtpPort", None, ("setting-required", {})),
        ("mailDailyMost", "", ("setting-required", {})),
        ("keepStatementsYears", "ten", ("setting-not-whole", {})),
        ("signupEnabled", 1, ("setting-on-off", {})),
        ("signupEnabled", None, ("setting-on-off", {})),
        ("serverName", 7, ("setting-text-invalid", {})),
        ("serverName", "   ", ("setting-required", {})),
        ("serverName", LONG, ("setting-too-long", {"most": 60})),
        ("smtpUsername", "u" * 201, ("setting-too-long", {"most": 200})),
        ("smtpUsername", 5, ("setting-text-invalid", {})),
        ("priceRefreshTime", "24:00", ("setting-time-invalid", {})),
        ("priceRefreshTime", "6:00", ("setting-time-invalid", {})),
        ("backupTime", 230, ("setting-time-invalid", {})),
        ("priceRefreshZone", "Mars/Olympus", ("setting-time-zone-invalid", {})),
        ("priceRefreshZone", "", ("setting-time-zone-invalid", {})),
        ("priceRefreshZone", 5, ("setting-time-zone-invalid", {})),
        ("priceRefreshZone", "../etc/passwd", ("setting-time-zone-invalid", {})),
        (
            "linkAddress",
            "http://money.example.lan",
            ("setting-link-url-invalid", {}),
        ),
        (
            "connectorAddress",
            "https://money.example.lan/?a=1",
            ("setting-link-url-invalid", {}),
        ),
        (
            "linkAddress",
            "https://money.example.lan/#top",
            ("setting-link-url-invalid", {}),
        ),
        ("publicUrl", "ftp://money.example.lan", ("setting-url-invalid", {})),
        ("publicUrl", "https://money example", ("setting-url-invalid", {})),
        ("signupDomains", "example.com", ("setting-domains-invalid", {})),
        ("signupDomains", ["example.com", 3], ("setting-domains-invalid", {})),
        ("signupDomains", ["localhost"], ("setting-domain-invalid", {"domain": "localhost"})),
        ("signupDomains", [" "], ("setting-domain-invalid", {"domain": ""})),
        ("networkAppRanges", "10.0.0.0/8", ("setting-ranges-invalid", {})),
        ("networkAppRanges", [None], ("setting-ranges-invalid", {})),
        (
            "networkLinkRanges",
            ["10.0.0.0/33"],
            ("setting-range-invalid", {"range": "10.0.0.0/33"}),
        ),
        ("smtpHost", "smtp example.com", ("setting-host-invalid", {})),
        ("bitcoinNodeHost", 7, ("setting-host-invalid", {})),
        # S13.5: only IPv4 is reached, so a host typed as an IPv6 address is refused at Save.
        ("smtpHost", "2001:db8::25", ("setting-no-ipv6", {})),
        ("bitcoinNodeHost", "[fe80::1]", ("setting-no-ipv6", {})),
        (
            "courierAddress",
            "https://[fd00::3]:37376",
            ("setting-no-ipv6", {}),
        ),
        ("publicUrl", "https://u@[::1]/", ("setting-no-ipv6", {})),
        ("smtpSecurity", "ssl", ("setting-choice-invalid", {"options": "starttls, tls, none"})),
        ("smtpSecurity", None, ("setting-choice-invalid", {"options": "starttls, tls, none"})),
        (
            "smtpFrom",
            "money@example",
            ("setting-email-invalid", {}),
        ),
        ("smtpFrom", 5, ("setting-email-invalid", {})),
        ("householdAvatar", "MK", ("setting-avatar-kind-invalid", {})),
        ("householdAvatar", {"kind": "emoji"}, ("setting-avatar-kind-invalid", {})),
        (
            "householdAvatar",
            {"kind": "initials", "initials": " "},
            ("setting-initials-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "ABCD"},
            ("setting-initials-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "green"},
            ("setting-color-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": ["MK"]},
            ("setting-initials-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": 3881815},
            ("setting-color-invalid", {}),
        ),
        # S16.1.1, S12.8.1.2: a color that is none of the palette's own keys is refused, a
        # color's value or a key past the palette alike, and before the letters, so both wrong
        # are said at the color first.
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "#3b7a57"},
            ("setting-color-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "c13"},
            ("setting-color-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "C5"},
            ("setting-color-invalid", {}),
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "ABCD", "color": "c0"},
            ("setting-color-invalid", {}),
        ),
    ],
)
def test_a_value_out_of_its_setting_is_refused_at_its_key(key, value, refused):
    """Each problem its own code and values (S13.8.3, S17.3.11), at the setting's key."""
    code, values = refused
    with pytest.raises(Problem) as e:
        settings.coerce(key, value)
    p = e.value
    assert (p.status, p.code, p.values) == (422, code, values)
    [error] = p.errors
    assert (error.field, error.code, error.values) == (key, code, values)


@pytest.mark.parametrize(
    "image",
    [None, "https://x/y.png", "data:image/svg+xml;base64,PHN2Zz4=", AT_MOST + "A"],
)
def test_an_image_avatar_refused_names_the_image_a_person_may_pick(image):
    # S16.1: the household's in the words a user's is refused with (S12.2.16): its kind and the
    # size of image picked, whatever the reason.
    with pytest.raises(Problem) as e:
        settings.coerce("householdAvatar", {"kind": "image", "image": image})
    p = e.value
    assert p.code == "setting-avatar-image-invalid"
    [error] = p.errors
    assert (error.field, error.code) == ("householdAvatar", "setting-avatar-image-invalid")
    assert settings.coerce("householdAvatar", {"kind": "image", "image": AT_MOST})["image"] == (
        AT_MOST
    )


@pytest.mark.parametrize(
    ("key", "value", "code", "values"),
    [
        ("smtpPort", 0, "setting-too-small", {"least": 1}),
        ("smtpPort", 65536, "setting-too-large", {"most": 65535}),
        ("backupCopies", 2, "setting-too-small", {"least": 3}),
        ("lockoutFailures", 101, "setting-too-large", {"most": 100}),
        ("keepStatementsYears", 0, "setting-too-small", {"least": 1}),
    ],
)
def test_a_number_out_of_its_range_names_the_end_it_passed(key, value, code, values):
    """As its field marks it while typed (R3.11): the end passed, never the range."""
    with pytest.raises(Problem) as e:
        settings.coerce(key, value)
    p = e.value
    assert (p.code, p.values) == (code, values)
    [error] = p.errors
    assert (error.field, error.code, error.values) == (key, code, values)


def test_a_key_that_is_no_setting_is_refused_at_itself():
    with pytest.raises(Problem) as e:
        settings.coerce("smtpPassword2", "x")
    p = e.value
    assert (p.status, p.code, p.detail) == (
        422,
        "setting-key-unknown",
        msg.text("setting-key-unknown", {"key": "'smtpPassword2'"}),
    )
    [error] = p.errors
    assert (error.field, error.code, error.message) == (
        "smtpPassword2",
        "setting-not-found",
        msg.text("setting-not-found"),
    )


@pytest.mark.parametrize(
    ("key", "value", "kept"),
    [
        ("priceRefreshZone", "Europe/Paris", "Europe/Paris"),
        ("priceRefreshTime", "23:59", "23:59"),
        ("serverName", "  home  ", "home"),
        ("smtpUsername", "", None),  # an optional text left blank is none
        ("keepStatementsYears", None, None),  # none: kept for ever (S16.17)
        ("keyReminderMonths", 0, 0),  # 0 is off (S15.8.2), its own range's low end
        ("smtpHost", "", None),
        ("smtpHost", " SMTP.Example.com ", "smtp.example.com"),
        ("smtpFrom", None, None),
        ("smtpFrom", "", None),
        ("smtpFrom", " Doe Household <money@example.com> ", "Doe Household <money@example.com>"),
        ("signupDomains", [" @Example.COM "], ["example.com"]),
        # An empty entry among the ranges is passed over; a single address is its own range.
        (
            "networkAppRanges",
            ["", " 10.1.2.3 ", "192.168.1.7/24"],
            ["10.1.2.3/32", "192.168.1.0/24"],
        ),
        ("linkAddress", None, None),
        ("linkAddress", "https://money.example.lan/", "https://money.example.lan"),
        (
            "householdAvatar",
            {"kind": "initials", "initials": " ab "},
            {"kind": "initials", "initials": "ab", "color": "c5"},
        ),
        (
            "householdAvatar",
            {"kind": "image", "image": "data:image/png;base64,AAAA"},
            {"kind": "image", "image": "data:image/png;base64,AAAA"},
        ),
        (
            "householdAvatar",
            {"kind": "image", "image": AT_MOST},
            {"kind": "image", "image": AT_MOST},
        ),
    ],
)
def test_a_value_in_its_setting_is_kept_as_settings_shows_it(key, value, kept):
    assert settings.coerce(key, value) == kept


# The timings (S16.3, S16.9, S16.16): each held in whole minutes, typed and shown as a
# duration (S12.13), its range's ends said as durations in words.
TIMINGS = [
    ("sessionIdleMinutes", 480, 60, 10080, "1 hour", "1 week"),
    ("sessionAbsoluteMinutes", 43200, 1440, 524160, "1 day", "52 weeks"),
    ("lockoutMinutes", 15, 1, 1440, "1 minute", "1 day"),
    ("linkReleaseMinutes", 60, 5, 1440, "5 minutes", "1 day"),
    ("alertSourceMinutes", 2880, 60, 20160, "1 hour", "2 weeks"),
]


@pytest.mark.parametrize(("key", "default", "lo", "hi", "least", "most"), TIMINGS)
def test_a_timing_is_minutes_in_its_range(key, default, lo, hi, least, most):
    assert settings.DEFINITIONS[key].default == default
    assert settings.coerce(key, lo) == lo
    assert settings.coerce(key, hi) == hi
    for value, code, values in [
        (lo - 1, "setting-duration-too-small", {"least": lo * 60}),
        (hi + 1, "setting-duration-too-large", {"most": hi * 60}),
        ("8h", "setting-duration-invalid", {}),
        (90.0, "setting-duration-invalid", {}),
        (True, "setting-duration-invalid", {}),
        (None, "setting-duration-invalid", {}),
    ]:
        with pytest.raises(Problem) as e:
            settings.coerce(key, value)
        p = e.value
        assert (p.status, p.code, p.values) == (422, code, values)
        [error] = p.errors
        assert (error.field, error.code, error.values) == (key, code, values)
    # The words are the point here: its ends said in words (S12.13)
    assert msg.text("setting-duration-too-small", {"least": lo * 60}).endswith(f" {least}")
    assert msg.text("setting-duration-too-large", {"most": hi * 60}).endswith(f" {most}")


def test_the_timings_in_hours_and_days_are_gone():
    for old in ("sessionIdleHours", "sessionAbsoluteDays", "alertSourceHours"):
        assert old not in settings.DEFINITIONS


# The checks are built when the module is imported, so a test through `coerce` runs checks made
# before it began; these build their own, to state each kind of check's rule on its own.


def refusal(check, value) -> tuple[str, dict]:
    """What `check` refuses `value` with: its code and values (S17.3.11)."""
    with pytest.raises(settings.Invalid) as e:
        check(value)
    return e.value.code, e.value.values


def test_a_whole_number_takes_both_ends_of_its_range_and_names_the_end_it_passed():
    check = settings._int(3, 100)
    assert [check(v) for v in (3, 4, 99, 100)] == [3, 4, 99, 100]
    assert refusal(check, 2) == ("setting-too-small", {"least": 3})
    assert refusal(check, 101) == ("setting-too-large", {"most": 100})


def test_a_timing_takes_both_ends_and_its_steps_and_names_what_it_missed_as_durations():
    # S16.6: Watchlist quotes every 15 minutes to a day, in steps of 15 minutes (S12.13).
    check = settings._minutes(15, settings.DAY, 15)
    assert [check(v) for v in (15, 30, 1425, 1440)] == [15, 30, 1425, 1440]
    assert refusal(check, 14) == ("setting-duration-too-small", {"least": 900})
    assert refusal(check, 1441) == ("setting-duration-too-large", {"most": 86400})
    assert refusal(check, 20) == ("setting-duration-not-in-steps", {"each": 900})
    assert msg.text("setting-duration-not-in-steps", {"each": 900}) == (
        "Value must be in steps of 15 minutes"
    )
    for value in (True, False, 30.0, "30m", None):
        assert refusal(check, value) == ("setting-duration-invalid", {}), value


def test_a_timing_with_no_step_takes_any_whole_minute():
    check = settings._minutes(1, settings.DAY)
    assert [check(v) for v in (1, 7, 61)] == [1, 7, 61]


def test_a_text_is_kept_trimmed_up_to_its_length_and_never_blank():
    # R3.11: a blank is refused, never kept as an empty name.
    check = settings._text(5)
    assert [check(v) for v in ("a", " abcde ")] == ["a", "abcde"]
    for blank in ("", "   "):
        assert refusal(check, blank) == ("setting-required", {})
    assert refusal(check, "abcdef") == ("setting-too-long", {"most": 5})
    assert refusal(check, None) == ("setting-text-invalid", {})


def test_an_optional_text_left_blank_is_none_and_otherwise_a_text():
    check = settings._optional_text(5)
    assert [check(v) for v in (None, "", " ab ", "abcde")] == [None, None, "ab", "abcde"]
    assert refusal(check, "abcdef") == ("setting-too-long", {"most": 5})
    assert refusal(check, 5) == ("setting-text-invalid", {})


def test_an_optional_whole_number_is_none_or_a_whole_number_in_its_range():
    # S16.17: keepStatementsYears is none (kept for ever) or 1 to 100 years.
    check = settings._optional_int(1, 100)
    assert [check(v) for v in (None, 1, 100)] == [None, 1, 100]
    assert refusal(check, 0) == ("setting-too-small", {"least": 1})
    assert refusal(check, 101) == ("setting-too-large", {"most": 100})
    assert refusal(check, "") == ("setting-not-whole", {})


def test_a_choice_takes_each_of_its_options_and_names_them_all_when_refused():
    check = settings._choice("starttls", "tls", "none")
    assert [check(v) for v in ("starttls", "tls", "none")] == ["starttls", "tls", "none"]
    for value in ("ssl", "", None, "TLS"):
        assert refusal(check, value) == (
            "setting-choice-invalid",
            {"options": "starttls, tls, none"},
        ), value


@pytest.mark.parametrize("key", ["publicUrl", "linkAddress"])
def test_an_address_left_blank_is_none(key):
    assert settings.coerce(key, "") is None


def test_an_address_loses_only_its_trailing_slashes():
    assert settings.coerce("publicUrl", "https://money.example.lan/TAX//") == (
        "https://money.example.lan/TAX"
    )
    assert settings.coerce("publicUrl", "https://money.example.lan/TAX") == (
        "https://money.example.lan/TAX"
    )


@pytest.mark.parametrize("key", palette.KEYS)
@pytest.mark.parametrize("initials", ["A", "AB", "ABC"])
def test_initials_are_one_to_three_letters_on_a_key_of_the_palette(initials, key):
    # S16.1.1: the household's avatar on each of the palette's colors, kept as its key.
    value = {"kind": "initials", "initials": initials, "color": key}
    assert settings.coerce("householdAvatar", value) == value


@pytest.mark.parametrize(
    ("sent", "kept"),
    [("c5", "c5"), ("c12", "c12"), ("c13", "c1"), ("c14", "c2"), ("c24", "c12"), ("c25", "c1"),
     (f"c{12 * 10**30 + 3}", "c3")],
)  # fmt: skip
def test_a_linked_servers_avatar_key_past_the_palette_is_folded_onto_it(sent, kept):
    # S12.8.1.3, link-protocol.md §4.2: a peer on a newer release may send a key past this
    # server's palette; it is never refused, and is kept as ((k - 1) mod N) + 1.
    value = {"kind": "initials", "initials": "JC", "color": sent}
    assert settings.avatar(value) == {**value, "color": kept}


MALFORMED = [
    "#7a4b9c", "#808080", "#fff", "violet", "c0", "c", "C5", "c05", "c-1", "c1 ", 5, None, ["c1"],
]  # fmt: skip


@pytest.mark.parametrize("sent", MALFORMED)
def test_a_linked_servers_avatar_color_that_is_no_key_is_green(sent):
    # S12.8.1.4: an avatar's color never stops a link: a color's value, or anything else that
    # isn't a key, is the default, green; one left out too.
    value = {"kind": "initials", "initials": "JC", "color": sent}
    assert settings.avatar(value) == {**value, "color": "c5"}
    assert settings.avatar({"kind": "initials", "initials": "JC"})["color"] == "c5"


def test_a_new_servers_avatar_is_on_green():
    # S16.1.1: green, the palette's fifth color.
    assert settings.DEFINITIONS["householdAvatar"].default["color"] == "c5"


def test_every_setting_is_held_by_its_key_in_its_section_with_a_default_its_check_keeps():
    # S16: each setting is declared once, with its section, default and check; only the
    # bitcoin node's certificate pair is the server's own (S1.6.2), never shown or saved by
    # an admin. The declarations run at import, so this holds what they built.
    defs = settings.DEFINITIONS
    assert all(d.key == k for k, d in defs.items())
    assert {d.section for d in defs.values()} == {
        "general", "email", "sessions", "signup", "passwords", "prices", "bitcoin", "links",
        "connector", "courier", "network", "imports", "documents", "storage", "backups", "alerts",
        "keys",
    }  # fmt: skip
    assert defs["smtpPort"].section == "email" and defs["smtpPort"].default == 587
    assert all(d.check(d.default) == d.default for d in defs.values())
    assert {k for k, d in defs.items() if d.internal} == {
        "bitcoinNodeCert",
        "bitcoinNodeCertOffered",
    }


EMAIL = {k: d.default for k, d in settings.DEFINITIONS.items() if d.section == "email"}


def test_a_setting_reads_its_live_row_and_stands_at_its_default_once_that_is_deleted(unscoped):
    # R3.7: a change applies to the very next read; a deleted row is the setting put back to
    # its default (Settings' Reset), and another key's row is no row of this one.
    s, admin = unscoped
    settings.put(s, "smtpHost", "mail.home.lan", SYSTEM)
    settings.put(s, "smtpPort", 2525, admin)
    s.flush()
    assert settings.saved(s, "smtpPort") and not settings.saved(s, "smtpUsername")
    assert settings.section(s, "email") == EMAIL | {"smtpHost": "mail.home.lan", "smtpPort": 2525}
    settings.row_of(s, "smtpPort").mark_deleted(admin)
    s.flush()
    assert settings.row_of(s, "smtpPort") is None
    assert not settings.saved(s, "smtpPort")
    assert settings.get(s, "smtpPort") == 587
    assert settings.section(s, "email") == EMAIL | {"smtpHost": "mail.home.lan"}


def test_a_save_names_who_made_it_on_a_new_row_and_on_a_changed_one(unscoped):
    s, admin = unscoped
    settings.put(s, "smtpPort", 2525, admin)
    settings.put(s, "smtpHost", "mail.home.lan", SYSTEM)
    settings.put(s, "smtpHost", "smtp.home.lan", admin)
    s.flush()
    assert settings.row_of(s, "smtpPort").updatedById == admin
    assert settings.row_of(s, "smtpHost").updatedById == admin


def test_a_section_is_read_for_whoever_s_request_it_serves(server):
    # Settings are admin data (schema.md §7.1), but the server reads a section for any user's
    # request: a member's session reads what an admin saved.
    bea = make_user(server, "bea")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpPort", 2525, SYSTEM)
    with server.db.read(user=bea.id) as s:
        assert settings.section(s, "email") == EMAIL | {"smtpPort": 2525}


def test_a_time_of_day_is_read_to_the_minute(unscoped):
    s, _ = unscoped
    settings.put(s, "backupTime", "06:45", SYSTEM)
    s.flush()
    assert settings.time_of(s, "backupTime") == dt.time(6, 45)
