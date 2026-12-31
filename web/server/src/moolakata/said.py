"""Words a screen shows that name amounts (requirements S12.3, S17.3.11): a code of the message
table and its values, so the words are the table's, and the screen draws each amount from the
words' pieces as an amount (blurred in privacy mode, in the person's formats); nothing builds
words or markup at the call site. A list of entries, each its own code and values, is a value of
the table's `list` type (`words.entry`)."""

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
