import datetime as dt
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from moolakata import clock, exactjson, ids, money


def test_ids_have_the_schema_form_and_sort_by_time():
    made = [ids.new_id("Txn") for _ in range(5000)]
    assert made == sorted(made)
    assert len(set(made)) == len(made)
    for i in made[:50]:
        assert len(i) == len("Txn_") + 26
        assert ids.is_id(i, "Txn")
        assert ids.decode(i[4:]).version == 7


def test_encoding_matches_the_schema_example():
    u = uuid.UUID("0199d4b2-6f3a-7c21-9b4e-5a1d3c8e7f02")
    assert ids.encode(u) == "01k7ab4vstfggspkjt3my8wzr2"
    assert ids.decode("01k7ab4vstfggspkjt3my8wzr2") == u


@pytest.mark.parametrize(
    "bad",
    [
        "01K7AB4VSTFGGSPKJT3MY8WZR2",
        "01k7ab4vstfggspkjt3my8wzri",
        "01k7ab4vstfggspkjt3my8wzrl",
        "01k7ab4vstfggspkjt3my8wzro",
        "01k7ab4vstfggspkjt3my8wzru",
        "81k7ab4vstfggspkjt3my8wzr2",
        "01k7ab4vst",
    ],
)
def test_each_id_has_exactly_one_spelling(bad):
    with pytest.raises(ValueError):
        ids.decode(bad)


def test_the_largest_id_decodes_whatever_its_digits_after_the_first():
    """schema.md §2: only the first digit is held to 0-7 (26 × 5 = 130 bits); every other
    digit takes the whole alphabet."""
    top = "7" + "z" * 25
    assert ids.decode(top) == uuid.UUID(int=(1 << 128) - 1)
    assert ids.encode(uuid.UUID(int=(1 << 128) - 1)) == top
    assert ids.is_id(f"Txn_{top}", "Txn")


# The clock and the system's chance are the id's outside inputs, given here so its bits can be
# read exactly; `_last` starts before them, as on a fresh start.
def _made_at(monkeypatch, ns: int, chance: int) -> None:
    monkeypatch.setattr(ids, "time", SimpleNamespace(time_ns=lambda: ns))
    monkeypatch.setattr(ids, "os", SimpleNamespace(urandom=lambda n: bytes([chance]) * n))
    monkeypatch.setattr(ids, "_last", (0, 0))


def test_an_id_holds_the_millisecond_it_was_made_and_62_bits_of_chance(monkeypatch):
    """schema.md §2: a UUIDv7 (RFC 9562) whose first 48 bits are the millisecond it was made in
    (what `time_of` reads, S13.8.11.2) and whose last 62 are chance, every one of them."""
    ms = 1_765_000_000_123
    _made_at(monkeypatch, ms * 1_000_000 + 999_999, 0xFF)
    u = ids.uuid7()
    assert u.int >> 80 == ms
    assert u.version == 7 and u.variant == uuid.RFC_4122
    assert u.int & ((1 << 62) - 1) == (1 << 62) - 1


def test_ids_made_in_one_millisecond_count_up_by_one_through_every_counter_value(monkeypatch):
    """schema.md §2: ids sort by when they were made. Made faster than the clock moves, each
    takes the next of the 12-bit counter's 4,096 values and keeps the millisecond it was made
    in until the counter is spent; only then does the next take the next millisecond."""
    ms = 1_765_000_000_123
    _made_at(monkeypatch, ms * 1_000_000, 0)  # chance of 0: the counter starts at 0
    made = [ids.uuid7() for _ in range(4097)]
    assert [(u.int >> 80, (u.int >> 64) & 0xFFF) for u in made] == [
        *((ms, n) for n in range(4096)),
        (ms + 1, 0),
    ]


def test_ids_made_repeatable_come_from_chance_again_once_turned_off():
    """S12.9: the generated mockup's build makes the same ids for the same records on its fixed
    clock; turned off, the same record made twice takes two ids."""
    clock.fix(dt.datetime(2026, 11, 2, 9, 30, tzinfo=dt.UTC))
    try:
        ids.repeatable()
        first = ids.new_id("Acct")
        ids.repeatable()
        assert ids.new_id("Acct") == first
        ids.repeatable(False)
        after = ids.new_id("Acct")
        ids.repeatable(False)
        again = ids.new_id("Acct")
    finally:
        clock.fix(None)
        ids.repeatable(False)
    assert len({first, after, again}) == 3


def _made_repeatable(when: dt.datetime, prefixes: list[str]) -> list[str]:
    clock.fix(when)
    try:
        ids.repeatable()
        return [ids.new_id(p) for p in prefixes]
    finally:
        clock.fix(None)
        ids.repeatable(False)


def test_ids_made_repeatable_hold_the_clocks_millisecond_and_each_kinds_own_count():
    """S12.9, schema.md §2: the generated mockup's ids come from its fixed clock and a count per
    prefix in place of chance, and are still UUIDv7s (RFC 9562's variant) holding the clock's
    millisecond, which `time_of` reads back, with the kind's count, from 1, in the counter:
    each kind counts on its own."""
    when = dt.datetime(2026, 11, 2, 9, 30, 15, 125_000, tzinfo=dt.UTC)
    made = _made_repeatable(when, ["Acct", "Txn", "Acct", "Txn", "Txn", "Acct", "Acct"])
    assert len(set(made)) == len(made)
    counted = []
    for record_id in made:
        u = ids.decode(record_id.partition("_")[2])
        assert u.version == 7 and u.variant == uuid.RFC_4122
        assert u.int >> 80 == int(when.timestamp()) * 1000 + 125
        assert ids.time_of(record_id) == when
        counted.append((ids.prefix_of(record_id), (u.int >> 64) & 0xFFF))
    assert counted == [
        ("Acct", 1),
        ("Txn", 1),
        ("Acct", 2),
        ("Txn", 2),
        ("Txn", 3),
        ("Acct", 3),
        ("Acct", 4),
    ]


def test_ids_made_repeatable_spread_their_count_over_all_62_bits_of_chance():
    """schema.md §2: a repeatable id's last 62 bits stand in for chance, each of them taken
    (some ids set it, some don't), never touching the variant's two bits above them."""
    made = _made_repeatable(dt.datetime(2026, 11, 2, tzinfo=dt.UTC), ["Acct"] * 100 + ["Txn"] * 100)
    low = [ids.decode(i.partition("_")[2]).int & ((1 << 64) - 1) for i in made]
    assert {n >> 62 for n in low} == {0b10}
    every, none = 0, (1 << 62) - 1
    for n in low:
        every |= n & ((1 << 62) - 1)
        none &= n
    assert (every, none) == ((1 << 62) - 1, 0)


def test_an_ids_prefix_is_what_comes_before_its_first_underscore():
    """schema.md §2: a prefix holds no underscore, so the first one ends it, as `is_id` reads it."""
    assert ids.prefix_of("Acct_01m87csva1frytapg0xjcvx7cw") == "Acct"
    assert ids.prefix_of("Acct_a_b") == "Acct"
    assert ids.prefix_of("nothing") == "nothing"


def test_amounts_refuse_floats_and_excess_places():
    assert money.parse("1234.50") == Decimal("1234.50")
    for bad in (1.5, True, None, "abc", "NaN", "Infinity"):
        with pytest.raises(money.AmountError):
            money.parse(bad)
    with pytest.raises(money.AmountError, match="2 decimal places"):
        money.parse("1.005", places=2)


def test_an_amount_is_an_exact_number_as_json_reads_it_and_the_refusal_says_so():
    """R1.9, S13.8.2: an exact number literal, read as a Decimal, is an amount; the refusal of
    anything else names that form, never a string."""
    from moolakata import exactjson

    assert money.parse(exactjson.loads("1234.50")) == Decimal("1234.50")
    with pytest.raises(money.AmountError) as refused:
        money.parse([1234.5])
    assert str(refused.value) == "amounts are exact numbers, such as 1234.50"


def test_cents_round_half_even():
    assert money.to_cents(Decimal("0.125")) == 12
    assert money.to_cents(Decimal("0.135")) == 14
    assert money.cents_str(123450) == "1234.50"
    assert money.cents_str(-5) == "-0.05"
    assert money.quantity_str(Decimal("12.500000000000000000")) == "12.5"
    assert money.quantity_str(Decimal("1E+2")) == "100"


@pytest.mark.parametrize("d", ["-0", "-0.00", "-0.004", "-0.005", "0", "0.004"])
def test_an_amount_that_rounds_to_zero_is_written_without_a_sign(d):
    """A short option worth nothing is worth 0.00, never -0.00: in the API, the exports and
    every sentence or printed form."""
    from moolakata import exactjson
    from moolakata.taxes import exports
    from moolakata.ui import conventions

    assert money.money_str(Decimal(d)) == "0.00"
    assert money.grouped(Decimal(d)) == "0.00"
    assert exactjson.dumps([conventions._money_out(Decimal(d))]) == "[0.00]"
    assert exports._money(Decimal(d)) == "0.00"


def test_a_written_amount_keeps_its_sign_and_groups_its_thousands():
    assert money.money_str(Decimal("-0.006")) == "-0.01"
    assert money.grouped(Decimal("-1234.5")) == "-1,234.50"
    assert money.grouped(Decimal("1234567.891")) == "1,234,567.89"


def test_an_exact_number_is_written_with_a_point_and_a_zero_without_its_sign():
    """S13.8.2: a decimal is a number with its own digits and always a decimal point, so a
    reader tells it from an integer; a negative zero is written as zero."""
    values = [Decimal(v) for v in ("-0", "-0.0", "0", "5", "1234.50", "-12.3")]
    assert exactjson.dumps(values) == "[0.0, 0.0, 0.0, 5.0, 1234.50, -12.3]"


@pytest.mark.xfail(
    strict=True, reason="a negative zero with places, -0.00, is written with its sign (#851)"
)
def test_every_negative_zero_is_written_without_its_sign():
    """S13.8.2: a zero is written as zero whatever its exponent, so the same value never reads
    two ways."""
    for v in ("-0", "-0.0", "-0E+2", "-0.00", "-0.000", "-0E-7"):
        written = exactjson.text(Decimal(v))
        assert not written.startswith("-") and Decimal(written) == 0, (v, written)


def test_exact_json_is_written_with_the_options_it_is_given():
    """`dumps` is `json.dumps` with exact numbers: the key order and separators asked for
    are kept (the live stream writes its data in key order, S12.6)."""
    data = {"b": Decimal("1.5"), "a": [1, None]}
    assert exactjson.dumps(data, sort_keys=True, separators=(",", ":")) == '{"a":[1,null],"b":1.5}'
