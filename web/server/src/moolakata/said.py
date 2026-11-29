"""Words that name amounts (requirements S12.3): the words as text, each amount in them a
placeholder, and the amounts beside them as data, so the browser draws each one as an amount
(blurred in privacy mode, in the person's formats) and nothing builds markup from the words.

A placeholder is `{n}`, the n-th amount; `{n:+}` shows its sign, and `{n:0}` whole dollars.
Words with amounts double a brace of their own (`esc`), as a name someone typed may hold one;
words with none are as they are."""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from . import money

PLACE = re.compile(r"\{\{|\}\}|\{(\d+)(?::([+0]+))?\}")


@dataclass(frozen=True)
class Said:
    text: str
    amounts: tuple[Decimal, ...] = ()

    def plain(self) -> str:
        """The words with their amounts written in, for what is no screen: a log, an email,
        an export."""
        if not self.amounts:
            return self.text

        def one(m: re.Match) -> str:
            if m[1] is None:
                return m[0][0]  # a brace of the words' own
            v, how = self.amounts[int(m[1])], m[2] or ""
            if "0" in how:
                v = v.quantize(Decimal(1), ROUND_HALF_UP)
                shown = f"${abs(v):,.0f}"
            else:
                shown = f"${money.grouped(abs(v))}"
            sign = "−" if v < 0 else ("+" if "+" in how and v > 0 else "")
            return sign + shown

        return PLACE.sub(one, self.text)


def said(text: str, *amounts: Decimal) -> Said:
    """Words with their amounts: `said("Giving is {0:0} behind pace", behind)`."""
    places = {int(m[1]) for m in PLACE.finditer(text) if m[1] is not None}
    assert places == set(range(len(amounts))), (text, amounts)
    return Said(text, tuple(Decimal(a) for a in amounts))


def esc(text: str) -> str:
    """Someone's words (a name, a payee) put into a Said's text: its braces doubled."""
    return text.replace("{", "{{").replace("}", "}}")


def words(x: Said | str) -> Said:
    """Words that may name no amount, as Said."""
    return x if isinstance(x, Said) else Said(x)
