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


# Words from outside the table (a linked server's, Courier's, the Connector's, a library's):
# one value, kept verbatim (S17.3.11).
GIVEN = "said-words"


def given(text: str) -> Said:
    """Words made outside the table, said as they came."""
    return Said(GIVEN, {"words": text})


def of(e: Exception) -> Said:
    """An error's words as a row keeps them: the table's by its own code (`reason`, else its
    code) and values, or the words it came with, from outside the table, as they came."""
    if getattr(e, "said", None) is not None:
        return given(e.said)
    code = getattr(e, "reason", None) or getattr(e, "code", None)
    if code and words.known(code):
        return Said(code, dict(getattr(e, "values", None) or {}))
    return given(str(e))


class Reason(Exception):
    """A failure whose reason another message gives (why a release could not be fetched, why
    a host is refused): its code of the table and its values, its words the table's, and as an
    entry, the value a message names its reason by (`{why, list}`, S17.3.11)."""

    def __init__(self, code: str, /, **values: Any) -> None:
        assert words.known(code), code
        self.code, self.values = code, values
        super().__init__(words.text(code, values))

    @property
    def entry(self) -> dict[str, Any]:
        return words.entry(self.code, **self.values)


def entry_of(e: Exception) -> dict[str, Any]:
    """An error's words as an entry of a list value: by its own code and values while the
    table makes them (a Reason's, a client's `reason`), else its words as they came, one value
    kept verbatim (S17.3.11)."""
    code = getattr(e, "reason", None) or getattr(e, "code", None)
    if getattr(e, "said", None) is None and isinstance(code, str) and words.known(code):
        return words.entry(code, **(getattr(e, "values", None) or {}))
    return words.entry("said-words", words=str(getattr(e, "message", None) or e))


def text_of(x: Said | None) -> str | None:
    """Words as one text, or None when there are none."""
    return None if x is None else x.plain()


def kept(x: Said | None) -> tuple[str | None, str, str | None]:
    """Words as a row keeps them (docs/schema.md §11): their code, their values as JSON, a
    value no JSON holds (a date, an amount) as its text, as the formatter takes it, and the
    words made now, read when the table no longer makes them (S17.3.11)."""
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


def keep(row: Any, name: str, x: Said | None) -> None:
    """Words kept on a row as its three columns `<name>Code`, `<name>Values` and `<name>Text`
    (docs/schema.md §11); None clears them."""
    code, values, text = kept(x)
    setattr(row, f"{name}Code", code)
    setattr(row, f"{name}Values", values)
    setattr(row, f"{name}Text", text)


def read(row: Any, name: str) -> Said | str | None:
    """Words a row keeps as its three columns, read back (`stored`)."""
    return stored(
        getattr(row, f"{name}Code"), getattr(row, f"{name}Values"), getattr(row, f"{name}Text")
    )


def written(x: Said | str | None) -> str | None:
    """Words read back as one text: for a log, an email, another message's value."""
    return x.plain() if isinstance(x, Said) else x


def read_text(row: Any, name: str) -> str | None:
    """Words a row keeps as one text (`read`, `written`)."""
    return written(read(row, name))
