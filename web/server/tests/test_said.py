"""Words that name amounts (requirements S12.3, S17.3.11): a code of the message table and its
values, sent with the words in pieces, each amount its own piece and data, so the browser draws
it as an amount; written out, for an export or an email, they are the table's words. A list's
entries each carry their own pieces."""

from decimal import Decimal as D

import pytest

from moolakata import words
from moolakata.said import Said, said
from moolakata.ui.conventions import SaidOut, said_out


def test_words_are_the_tables_by_their_code_and_values():
    s = said("said-giving-behind", behind=D("1250.4"), share=D("62.5"))
    assert s == Said("said-giving-behind", {"behind": D("1250.4"), "share": D("62.5")})
    assert s.plain() == s.text == "Giving is $1,250 behind pace · 62% of the target"


def test_a_code_not_in_the_table_is_refused():
    with pytest.raises(AssertionError):
        said("no-such-words")


def test_sent_as_text_when_a_route_made_them_else_as_code_values_and_pieces():
    """The API sends an amount as its digits (R1.9's exact decimals), never formatted, and the
    words in pieces, the amount its own piece with its style."""
    assert said_out("Federal return is past its due date") == "Federal return is past its due date"
    got = said_out(said("said-goods-8283", at=D("500")))
    assert got == SaidOut(
        text="Goods given this year come to over $500: Form 8283 goes with the return",
        code="said-goods-8283",
        values={"at": "500.00"},
        parts=[
            "Goods given this year come to over ",
            {"value": "at", "text": "$500", "type": "money", "style": "whole"},
            ": Form 8283 goes with the return",
        ],
    )
    assert got.plain() == got.text


def test_a_lists_entries_carry_their_own_pieces():
    moves = [words.entry("said-year-move", year=2024, move=D("5")),
             words.entry("said-year-move", year=2025, move=D("-7"))]  # fmt: skip
    got = said_out(said("question.filed-gains-changed", moves=moves, n=2, deleted="no"))
    assert got.text.startswith("Change the realized gains of 2024 by +$5.00 and 2025 by −$7.00")
    entries = got.values["moves"]
    assert [e["values"]["move"] for e in entries] == ["5.00", "-7.00"]
    assert entries[1]["parts"][-1] == {
        "value": "move", "text": "−$7.00", "type": "money", "style": "signed"
    }  # fmt: skip
    assert {"value": "moves", "text": "2024 by +$5.00 and 2025 by −$7.00", "type": "list",
            "style": None} in got.parts  # fmt: skip


def test_whole_dollars_round_half_up_away_from_zero():
    """`whole` rounds a half to the dollar away from zero, as money is written, never to the
    even dollar."""
    for v, shown in ((D("2.5"), "$3"), (D("-2.5"), "−$3"), (D("3.5"), "$4")):
        assert said("said-goods-8283", at=v).plain().endswith(f"over {shown}: Form 8283 goes "
                                                              "with the return")  # fmt: skip


def test_a_shown_sign_is_a_plus_for_any_gain_and_none_for_nothing():
    """`signed` puts a plus before every amount above zero, a cent included, and no sign before
    zero."""
    for v, shown in ((D("1"), "+$1.00"), (D("0.01"), "+$0.01"), (D("0"), "$0.00")):
        assert said("said-year-move", year=2026, move=v).plain() == f"2026 by {shown}"
