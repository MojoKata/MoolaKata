"""Each setting's refusals (S16, R3.11): a value of the wrong type, blank where blank isn't
allowed, or out of its range is refused at its key, with its code and the words Settings shows
there; never read as a default."""

import datetime as dt

import pytest
from conftest import make_user

from moolakata import palette, settings
from moolakata.errors import Problem
from moolakata.ids import SYSTEM

LONG = "x" * 61
PREFIX = "data:image/png;base64,"
AT_MOST = PREFIX + "A" * (settings.AVATAR_MAX - len(PREFIX))  # an image avatar at its bound


@pytest.mark.parametrize(
    ("key", "value", "words"),
    [
        # A whole number: never a bool, a float or text.
        ("smtpPort", True, "a whole number"),
        ("smtpPort", 25.0, "a whole number"),
        ("smtpPort", "25", "a whole number"),
        # A blank is refused, never read as the default (R3.11).
        ("smtpPort", None, "cannot be empty"),
        ("mailDailyMost", "", "cannot be empty"),
        ("keepStatementsYears", "ten", "a whole number"),
        ("signupEnabled", 1, "on or off"),
        ("signupEnabled", None, "on or off"),
        ("serverName", 7, "text"),
        ("serverName", "   ", "cannot be empty"),
        ("serverName", LONG, "at most 60 characters"),
        ("smtpUsername", "u" * 201, "at most 200 characters"),
        ("smtpUsername", 5, "text"),
        ("priceRefreshTime", "24:00", "a time of day as HH:MM"),
        ("priceRefreshTime", "6:00", "a time of day as HH:MM"),
        ("backupTime", 230, "a time of day as HH:MM"),
        ("priceRefreshZone", "Mars/Olympus", "a time zone name, such as America/New_York"),
        ("priceRefreshZone", "", "a time zone name, such as America/New_York"),
        ("priceRefreshZone", 5, "a time zone name, such as America/New_York"),
        ("priceRefreshZone", "../etc/passwd", "a time zone name, such as America/New_York"),
        (
            "linkAddress",
            "http://money.example.lan",
            "an https address with no query, such as https://money.example.lan",
        ),
        (
            "connectorAddress",
            "https://money.example.lan/?a=1",
            "an https address with no query, such as https://money.example.lan",
        ),
        (
            "linkAddress",
            "https://money.example.lan/#top",
            "an https address with no query, such as https://money.example.lan",
        ),
        ("publicUrl", "ftp://money.example.lan", "an address such as https://money.example.lan"),
        ("publicUrl", "https://money example", "an address such as https://money.example.lan"),
        ("signupDomains", "example.com", "a list of email domains"),
        ("signupDomains", ["example.com", 3], "a list of email domains"),
        ("signupDomains", ["localhost"], "'localhost' is not an email domain"),
        ("signupDomains", [" "], "'' is not an email domain"),
        ("networkAppRanges", "10.0.0.0/8", "a list of address ranges"),
        ("networkAppRanges", [None], "a list of address ranges"),
        (
            "networkLinkRanges",
            ["10.0.0.0/33"],
            "'10.0.0.0/33' is not an address or a range such as 192.168.1.0/24",
        ),
        ("smtpHost", "smtp example.com", "a host name or address, such as smtp.example.com"),
        ("bitcoinNodeHost", 7, "a host name or address, such as smtp.example.com"),
        # S13.5: only IPv4 is reached, so a host typed as an IPv6 address is refused at Save.
        ("smtpHost", "2001:db8::25", "a host name or an IPv4 address"),
        ("bitcoinNodeHost", "[fe80::1]", "a host name or an IPv4 address"),
        (
            "courierAddress",
            "https://[fd00::3]:37376",
            "an address with a host name or an IPv4 address",
        ),
        ("publicUrl", "https://u@[::1]/", "an address with a host name or an IPv4 address"),
        ("smtpSecurity", "ssl", "one of starttls, tls, none"),
        ("smtpSecurity", None, "one of starttls, tls, none"),
        (
            "smtpFrom",
            "money@example",
            "an email address, such as Doe Household <money@example.com>",
        ),
        ("smtpFrom", 5, "an email address, such as Doe Household <money@example.com>"),
        ("householdAvatar", "MK", "initials or an image"),
        ("householdAvatar", {"kind": "emoji"}, "initials or an image"),
        ("householdAvatar", {"kind": "initials", "initials": " "}, "one to three letters"),
        ("householdAvatar", {"kind": "initials", "initials": "ABCD"}, "one to three letters"),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "green"},
            "one of the palette's colors",
        ),
        ("householdAvatar", {"kind": "initials", "initials": ["MK"]}, "one to three letters"),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": 3881815},
            "one of the palette's colors",
        ),
        # S16.1.1, S12.8.1.2: a color that is none of the palette's own keys is refused, a
        # color's value or a key past the palette alike, and before the letters, so both wrong
        # are said at the color first.
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "#3b7a57"},
            "one of the palette's colors",
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "c13"},
            "one of the palette's colors",
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "MK", "color": "C5"},
            "one of the palette's colors",
        ),
        (
            "householdAvatar",
            {"kind": "initials", "initials": "ABCD", "color": "c0"},
            "one of the palette's colors",
        ),
    ],
)
def test_a_value_out_of_its_setting_is_refused_at_its_key(key, value, words):
    with pytest.raises(Problem) as e:
        settings.coerce(key, value)
    p = e.value
    # Each problem its own code (S13.8.3): a blank, a length, or a value of another kind.
    code = (
        "setting-required"
        if words == "cannot be empty"
        else "setting-too-long"
        if words.endswith(" characters")
        else "invalid-setting"
    )
    assert (p.status, p.code, p.detail) == (422, code, f"{key}: {words}")
    [error] = p.errors
    said = {
        "cannot be empty": "This field is required.",
        "'localhost' is not an email domain": "Must be email domains: 'localhost' is not one.",
        "'' is not an email domain": "Must be email domains: '' is not one.",
        "'10.0.0.0/33' is not an address or a range such as 192.168.1.0/24": (
            "Must be addresses or ranges such as 192.168.1.0/24: '10.0.0.0/33' is not one."
        ),
        "a host name or an IPv4 address": settings.NO_IPV6,
        "an address with a host name or an IPv4 address": settings.NO_IPV6,
    }.get(words, f"Must be {words}.")
    assert (error.field, error.code, error.message) == (key, code, said)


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
    assert p.detail == "householdAvatar: a PNG, JPEG or WebP image of up to 192 KB"
    [error] = p.errors
    assert error.message == "Must be a PNG, JPEG or WebP image of up to 192 KB."
    assert settings.coerce("householdAvatar", {"kind": "image", "image": AT_MOST})["image"] == (
        AT_MOST
    )


@pytest.mark.parametrize(
    ("key", "value", "lo", "hi", "words"),
    [
        ("smtpPort", 0, 1, 65535, "At least 1."),
        ("smtpPort", 65536, 1, 65535, "At most 65535."),
        ("backupCopies", 2, 3, 365, "At least 3."),
        ("lockoutFailures", 101, 3, 100, "At most 100."),
        ("keepStatementsYears", 0, 1, 100, "At least 1."),
    ],
)
def test_a_number_out_of_its_range_is_worded_as_its_field_marks_it(key, value, lo, hi, words):
    with pytest.raises(Problem) as e:
        settings.coerce(key, value)
    p = e.value
    assert p.detail == f"{key}: between {lo} and {hi}"
    [error] = p.errors
    code = "setting-too-small" if words.startswith("At least") else "setting-too-large"
    assert (error.field, error.code, error.message) == (key, code, words)


def test_a_key_that_is_no_setting_is_refused_at_itself():
    with pytest.raises(Problem) as e:
        settings.coerce("smtpPassword2", "x")
    p = e.value
    assert (p.status, p.code, p.detail) == (
        422,
        "unknown-setting",
        "There is no setting 'smtpPassword2'.",
    )
    [error] = p.errors
    assert (error.field, error.code, error.message) == (
        "smtpPassword2",
        "setting-not-found",
        "There is no such setting.",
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
# duration (S12.13), its range's ends named as durations.
TIMINGS = [
    ("sessionIdleMinutes", 480, 60, 10080, "1h", "1w"),
    ("sessionAbsoluteMinutes", 43200, 1440, 524160, "1d", "52w"),
    ("lockoutMinutes", 15, 1, 1440, "1m", "1d"),
    ("linkReleaseMinutes", 60, 5, 1440, "5m", "1d"),
    ("alertSourceMinutes", 2880, 60, 20160, "1h", "2w"),
]
NOT_A_DURATION = "a duration in whole minutes"


@pytest.mark.parametrize(("key", "default", "lo", "hi", "least", "most"), TIMINGS)
def test_a_timing_is_minutes_in_its_range(key, default, lo, hi, least, most):
    assert settings.DEFINITIONS[key].default == default
    assert settings.coerce(key, lo) == lo
    assert settings.coerce(key, hi) == hi
    for value, code, detail, words in [
        (lo - 1, "setting-too-small", f"at least {least}", f"At least {least}."),
        (hi + 1, "setting-too-large", f"at most {most}", f"At most {most}."),
        ("8h", "invalid-setting", NOT_A_DURATION, f"Must be {NOT_A_DURATION}."),
        (90.0, "invalid-setting", NOT_A_DURATION, f"Must be {NOT_A_DURATION}."),
        (True, "invalid-setting", NOT_A_DURATION, f"Must be {NOT_A_DURATION}."),
        (None, "invalid-setting", NOT_A_DURATION, f"Must be {NOT_A_DURATION}."),
    ]:
        with pytest.raises(Problem) as e:
            settings.coerce(key, value)
        p = e.value
        assert (p.status, p.code, p.detail) == (422, code, f"{key}: {detail}")
        [error] = p.errors
        assert (error.field, error.code, error.message) == (key, code, words)


def test_the_timings_in_hours_and_days_are_gone():
    for old in ("sessionIdleHours", "sessionAbsoluteDays", "alertSourceHours"):
        assert old not in settings.DEFINITIONS


# The checks are built when the module is imported, so a test through `coerce` runs checks made
# before it began; these build their own, to state each kind of check's rule on its own.


def refusal(check, value) -> tuple[str, str]:
    """What `check` refuses `value` with: its detail and the words at its field."""
    with pytest.raises(settings.Invalid) as e:
        check(value)
    return str(e.value), e.value.words


def test_a_whole_number_takes_both_ends_of_its_range_and_names_the_end_it_passed():
    check = settings._int(3, 100)
    assert [check(v) for v in (3, 4, 99, 100)] == [3, 4, 99, 100]
    assert refusal(check, 2) == ("between 3 and 100", "At least 3.")
    assert refusal(check, 101) == ("between 3 and 100", "At most 100.")


def test_a_timing_takes_both_ends_and_its_steps_and_names_what_it_missed_as_durations():
    # S16.6: Watchlist quotes every 15 minutes to a day, in steps of 15 minutes (S12.13).
    check = settings._minutes(15, settings.DAY, 15)
    assert [check(v) for v in (15, 30, 1425, 1440)] == [15, 30, 1425, 1440]
    assert refusal(check, 14) == ("at least 15m", "At least 15m.")
    assert refusal(check, 1441) == ("at most 1d", "At most 1d.")
    assert refusal(check, 20) == ("in steps of 15m", "Must be in steps of 15m.")
    for value in (True, False, 30.0, "30m", None):
        assert refusal(check, value) == (
            "a duration in whole minutes",
            "Must be a duration in whole minutes.",
        ), value


def test_a_timing_with_no_step_takes_any_whole_minute():
    check = settings._minutes(1, settings.DAY)
    assert [check(v) for v in (1, 7, 61)] == [1, 7, 61]


def test_a_text_is_kept_trimmed_up_to_its_length_and_never_blank():
    # R3.11: a blank is refused, never kept as an empty name.
    check = settings._text(5)
    assert [check(v) for v in ("a", " abcde ")] == ["a", "abcde"]
    for blank in ("", "   "):
        assert refusal(check, blank) == ("cannot be empty", "This field is required.")
    assert refusal(check, "abcdef") == ("at most 5 characters", "Must be at most 5 characters.")
    assert refusal(check, None) == ("text", "Must be text.")


def test_an_optional_text_left_blank_is_none_and_otherwise_a_text():
    check = settings._optional_text(5)
    assert [check(v) for v in (None, "", " ab ", "abcde")] == [None, None, "ab", "abcde"]
    assert refusal(check, "abcdef") == ("at most 5 characters", "Must be at most 5 characters.")
    assert refusal(check, 5) == ("text", "Must be text.")


def test_an_optional_whole_number_is_none_or_a_whole_number_in_its_range():
    # S16.17: keepStatementsYears is none (kept for ever) or 1 to 100 years.
    check = settings._optional_int(1, 100)
    assert [check(v) for v in (None, 1, 100)] == [None, 1, 100]
    assert refusal(check, 0) == ("between 1 and 100", "At least 1.")
    assert refusal(check, 101) == ("between 1 and 100", "At most 100.")
    assert refusal(check, "") == ("a whole number", "Must be a whole number.")


def test_a_choice_takes_each_of_its_options_and_names_them_all_when_refused():
    check = settings._choice("starttls", "tls", "none")
    assert [check(v) for v in ("starttls", "tls", "none")] == ["starttls", "tls", "none"]
    for value in ("ssl", "", None, "TLS"):
        assert refusal(check, value) == (
            "one of starttls, tls, none",
            "Must be one of starttls, tls, none.",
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
