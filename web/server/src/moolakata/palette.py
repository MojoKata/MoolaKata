"""The palette (requirements S12.8.1): twelve colours by key, `c1` to `c12`, each theme setting
every key's colour and the colour of text on it. What takes a colour (a tag, the household's
avatar, a linked household's window) keeps its key, never the colour, so a theme can change a
key's shade and nothing kept changes. A key is an index: one past this server's palette, from a
source on a newer release, is folded onto one it has, never refused."""

import re

from .errors import refuse

SIZE = 12
KEYS = tuple(f"c{n}" for n in range(1, SIZE + 1))
KEY = re.compile(r"c([1-9][0-9]*)")
REFUSED = "One of the palette's colours."


def in_turn(n: int) -> str:
    """The nth colour in turn, from 0, modulo the palette's size (S2.6.1.5.1)."""
    return KEYS[n % SIZE]


def folded(v: object) -> str | None:
    """A key as this palette holds it: `c<k>` is the ((k − 1) mod N) + 1th colour, so a key
    past the palette has one of this server's colours (S12.8.1). Anything else is no key."""
    m = KEY.fullmatch(v) if isinstance(v, str) else None
    return in_turn(int(m.group(1)) - 1) if m else None


def among(column: str) -> str:
    """A table's check that a column holds one of the palette's own keys."""
    return f"{column} IN ({', '.join(f"'{k}'" for k in KEYS)})"


def check(field: str, v: object) -> str:
    """A key chosen here, one of the palette's own; anything else refused at its field."""
    if v not in KEYS:
        raise refuse(field, "colour-invalid", REFUSED)
    return v  # type: ignore[return-value]
