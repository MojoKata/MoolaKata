"""Exact amounts (R1.9, R3.3, S14.3): an amount that isn't one is refused in words its field
shows, and money's rounding (half to even, to the cent or to a quantity's 18 places) is its own,
whatever decimal context the calling code has set."""

import decimal
from decimal import Decimal

import pytest

from moolakata import money


@pytest.mark.parametrize(
    ("sent", "words"),
    [
        ("abc", "'abc' is not a number"),
        ("1.2.3", "'1.2.3' is not a number"),
        ("NaN", "amounts must be finite"),
        ("Infinity", "amounts must be finite"),
        ("-Infinity", "amounts must be finite"),
        (Decimal("NaN"), "amounts must be finite"),
    ],
)
def test_an_amount_that_isnt_a_finite_number_is_refused_saying_why(sent, words):
    """The refusal's words are what the field shows (R3.11): the text sent, or that it must be
    finite."""
    with pytest.raises(money.AmountError) as refused:
        money.parse(sent)
    assert str(refused.value) == words


def test_no_cents_are_written_as_none():
    assert money.cents_str(None) is None
    assert money.cents_str(0) == "0.00"


def test_money_rounds_in_its_own_context_whatever_the_callers_is():
    """A caller holding its arithmetic to a few digits, and trapping any inexact result, still
    rounds to the cent or the quantum as money does: the rounding is named, never inherited."""
    with decimal.localcontext() as strict:
        strict.prec = 5
        strict.traps[decimal.Inexact] = True
        assert money.to_cents(Decimal("0.125")) == 12
        assert money.to_cent(Decimal("0.125")) == Decimal("0.12")
        assert money.quantity(Decimal("0.1234567890123456789")) == Decimal("0.123456789012345679")
        assert money.quantity_str(Decimal("1.23456789")) == "1.23456789"


def test_money_rounds_half_to_even_where_the_threads_context_was_set_to_round_otherwise():
    """Code that changes its thread's rounding in place (`getcontext().rounding = ...`) changes
    none of money's: a half cent still goes to the even cent, a half quantum to the even one."""
    ctx = decimal.getcontext()
    was = ctx.rounding
    ctx.rounding = decimal.ROUND_HALF_UP
    try:
        assert money.to_cents(Decimal("0.125")) == 12
        assert money.to_cent(Decimal("0.125")) == Decimal("0.12")
        assert money.quantity(Decimal("25E-19")) == Decimal("2E-18")
    finally:
        ctx.rounding = was
