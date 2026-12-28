"""Dev mode's canned price feeds (requirements S19.10.2, S17.7): every provider answers from the
same deterministic walks as the server's stub price source, for the classes it serves, with no
call out, no key and no limit, so dev mode and its tests run offline. Only a Courier started with
`MOOLAKATA_COURIER_CANNED=1` (dev mode's) answers from them."""

import datetime as dt
import hashlib
import math
from decimal import Decimal

from .base import Provider, Ref

START = dt.date(2020, 1, 1)
# Metal spot near real levels, so dev mode's metals look right (dollars a troy ounce).
LEVELS = {"XAU": 2600, "XAG": 30, "XPT": 950, "XPD": 1000}


def _seed(symbol: str) -> int:
    return int.from_bytes(hashlib.sha256(symbol.encode()).digest()[:4])


def walk(symbol: str, day: dt.date) -> Decimal:
    """The same price for the same symbol and day, every time, as the server's stub has it."""
    seed = _seed(symbol)
    base = LEVELS.get(symbol, 20 + seed % 480)
    n = (day - START).days
    drift = 0.00025 + (seed % 7) * 0.00003
    wave = math.sin(n / (17 + seed % 23)) * 0.04 + math.sin(n / (61 + seed % 31)) * 0.07
    noise = ((n * 2654435761 + seed) % 1000 - 500) / 50000
    return Decimal(str(round(base * math.exp(drift * n + wave + noise), 2)))


def canned(provider: type[Provider]) -> type[Provider]:
    """The provider as dev mode's Courier runs it: its name, classes and delay, its answers
    canned."""

    class Canned(provider):  # type: ignore[valid-type, misc]
        def closes(self, ref: Ref, start: dt.date, end: dt.date) -> list[tuple[dt.date, Decimal]]:
            out = []
            day = start
            trading = ref.cls == "crypto"
            # A close exists once its market day has closed: today's comes tomorrow.
            end = min(end, self.today() - dt.timedelta(days=0 if trading else 1))
            while day <= end:
                if trading or day.weekday() < 5:
                    price = walk(ref.symbol, day)
                    if ref.cls == "option":
                        # Option premiums are a few dollars a share.
                        price = (price / 60).quantize(Decimal("0.01"))
                    out.append((day, price))
                day += dt.timedelta(days=1)
            return out

        def quote(self, ref: Ref) -> tuple[Decimal, dt.datetime] | None:
            """Today's walk, wandering a little through the day: the same at the same minute."""
            if provider.quote_delay is None or ref.cls not in ("equity", "etf", "crypto"):
                return None
            now = self.now().replace(second=0, microsecond=0)
            wobble = 1 + math.sin(now.hour * 60 + now.minute + _seed(ref.symbol) % 97) * 0.004
            price = walk(ref.symbol, now.date()) * Decimal(str(round(wobble, 6)))
            return price.quantize(Decimal("0.01")), now

    Canned.__name__ = f"Canned{provider.__name__}"
    return Canned
