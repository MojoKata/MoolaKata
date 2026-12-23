"""The palette (requirements S12.8.1): twelve colours by key, `c1` to `c12`, each theme setting
every key's colour and the colour of text on it. What takes a colour (a tag, the household's
avatar, a linked household's window) keeps its key, never the colour, so a theme can change a
key's shade and nothing kept changes. A key is an index: one past this server's palette, from a
source on a newer release, is folded onto one it has, never refused."""

import math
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


# Each key's colour as the themes draw it (theme/tokens.css), for finding the key nearest a
# colour sent as a value by an older release (S12.8.1.4).
SHADES = (
    "#b2403d",
    "#a35303",
    "#886602",
    "#6a7300",
    "#1f812d",
    "#03aa8e",
    "#07a1cb",
    "#226bc0",
    "#5a5ec0",
    "#7a53b4",
    "#93499e",
    "#a84078",
)
HEX = re.compile(r"#[0-9a-fA-F]{6}")
# Below this chroma a colour is a grey, with no hue to be nearest to.
GREY = 0.03


def _hue(colour: str) -> tuple[float, float]:
    """A `#rrggbb` colour's OKLCH chroma and hue, in degrees."""

    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(int(colour[i : i + 2], 16) / 255) for i in (1, 3, 5))
    lms = (
        0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
        0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
        0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b,
    )
    lo, mo, so = (x ** (1 / 3) for x in lms)
    a = 1.9779984951 * lo - 2.4285922050 * mo + 0.4505937099 * so
    bb = 0.0259040371 * lo + 0.7827717662 * mo - 0.8086757660 * so
    return math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def nearest(v: object) -> str | None:
    """The key whose hue is nearest a `#rrggbb` colour, as an older release sends one
    (S12.8.1.4); a grey, or anything not such a colour, has none."""
    if not isinstance(v, str) or not HEX.fullmatch(v):
        return None
    chroma, hue = _hue(v)
    if chroma < GREY:
        return None

    def apart(shade: str) -> float:
        d = abs(_hue(shade)[1] - hue)
        return min(d, 360 - d)

    return KEYS[min(range(SIZE), key=lambda i: apart(SHADES[i]))]


def among(column: str) -> str:
    """A table's check that a column holds one of the palette's own keys."""
    return f"{column} IN ({', '.join(f"'{k}'" for k in KEYS)})"


def check(field: str, v: object) -> str:
    """A key chosen here, one of the palette's own; anything else refused at its field."""
    if v not in KEYS:
        raise refuse(field, "colour-invalid", REFUSED)
    return v  # type: ignore[return-value]
