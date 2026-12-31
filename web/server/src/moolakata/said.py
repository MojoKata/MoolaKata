"""Words a screen shows that name amounts (requirements S12.3, S17.3.11): a code of the message
table and its values, so the words are the table's, and the screen draws each amount from the
words' pieces as an amount (blurred in privacy mode, in the person's formats); nothing builds
words or markup at the call site. A list of entries, each its own code and values, is a value of
the table's `list` type (`words.entry`)."""

import json
from dataclasses import dataclass, field
from typing import Any

from . import words


@dataclass(frozen=True)
class Said:
    code: str
    values: dict[str, Any] = field(default_factory=dict)

    def plain(self) -> str:
        """The words with their amounts written in, for what is no screen: a log, an email,
        an export."""
        return words.text(self.code, self.values)

    @property
    def text(self) -> str:
        return self.plain()


def said(code: str, **values: Any) -> Said:
    """Words of the table by their code and values: `said("said-giving-behind", behind=x)`."""
    assert words.known(code), code
    return Said(code, values)


def kept(x: Said | None) -> tuple[str | None, str, str | None]:
    """Words as a row keeps them (an alert's, a document's failed reading, a mail's): their
    code, their values as JSON, a value no JSON holds (a date, an amount) as its text, as the
    formatter takes it, and the words made now, read when the table no longer makes them
    (S17.3.11)."""
    if x is None:
        return None, "{}", None
    return (
        x.code,
        json.dumps(x.values, default=str, sort_keys=True, ensure_ascii=False),
        x.plain(),
    )


def stored(code: str | None, values: str, text: str | None) -> Said | str | None:
    """Words a row keeps, read back: made again while the table has the code and the values
    fit its template, else the words made when they were stored."""
    given = json.loads(values) if code else {}
    if words.fits(code, given):
        return Said(code, given)
    return text
