"""Words that name amounts (requirements S12.3): the server keeps each amount as data beside the
words, a place for it in them, so the browser draws it as an amount; written out, for an export
or an email, they read as before."""

from decimal import Decimal as D

import pytest

from moolakata.said import Said, esc, said, words
from moolakata.ui.conventions import SaidOut, said_out


def test_each_place_is_its_amount_written_out():
    s = said(
        "Owed {0}, moved {1:+}, {2:0} a year, {3:+0} in all",
        D("1234.5"),
        D("12"),
        D("2400.4"),
        D("-7.6"),
    )
    assert s.amounts == (D("1234.5"), D("12"), D("2400.4"), D("-7.6"))
    assert s.plain() == "Owed $1,234.50, moved +$12.00, $2,400 a year, −$8 in all"


def test_a_name_s_own_braces_are_doubled_and_read_back_as_one():
    s = said(f"{esc('Rent {flat}')} {{0}}", D(5))
    assert s.text == "Rent {{flat}} {0}"
    assert s.plain() == "Rent {flat} $5.00"


def test_words_with_no_amount_are_as_they_are():
    assert said("Q1 paid").plain() == "Q1 paid"
    assert words("a {brace}").plain() == "a {brace}"
    assert Said("{0}").plain() == "{0}"


def test_every_amount_has_its_place_and_every_place_its_amount():
    with pytest.raises(AssertionError):
        said("Owed {0}")
    with pytest.raises(AssertionError):
        said("Owed", D(1))
    with pytest.raises(AssertionError):
        said("Owed {1}", D(1))


def test_sent_as_text_when_they_name_none_else_as_words_and_amounts():
    """The API sends a line's amounts as data (R1.9's exact decimals), never formatted."""
    assert said_out("Federal return is past its due date") == "Federal return is past its due date"
    assert said_out(said("Paid off · {0:0} interest saved", D("41210.4"))) == SaidOut(
        text="Paid off · {0:0} interest saved", amounts=[D("41210.4")]
    )


def test_whole_dollars_round_half_up_away_from_zero():
    """`{n:0}` rounds a half to the dollar away from zero, as money is written, never to
    the even dollar."""
    s = said("{0:0} and {1:0} and {2:0}", D("2.5"), D("-2.5"), D("3.5"))
    assert s.plain() == "$3 and −$3 and $4"


def test_a_shown_sign_is_a_plus_for_any_gain_and_none_for_nothing():
    """`{n:+}` puts a plus before every amount above zero, a cent or a dollar included, and no
    sign before zero."""
    s = said("{0:+} {1:+} {2:+} {3:+0}", D("1"), D("0.01"), D("0"), D("0.6"))
    assert s.plain() == "+$1.00 +$0.01 $0.00 +$1"
