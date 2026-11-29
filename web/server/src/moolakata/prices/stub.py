"""The dev stub (requirements S17.7): deterministic random walks for every class, so dev mode
never calls a real provider. Available only in dev mode."""

import datetime as dt
import hashlib
import math
from decimal import Decimal

from .. import clock
from .base import Intraday, Ref, TickerSource, register

START = dt.date(2020, 1, 1)


def _seed(symbol: str) -> int:
    return int.from_bytes(hashlib.sha256(symbol.encode()).digest()[:4])


# Metal spot near real levels, so dev mode's metals look right (dollars a troy ounce).
LEVELS = {"XAU": 2600, "XAG": 30, "XPT": 950, "XPD": 1000}


def walk(symbol: str, day: dt.date) -> Decimal:
    """The same price for the same symbol and day, every time."""
    seed = _seed(symbol)
    base = LEVELS.get(symbol, 20 + seed % 480)
    n = (day - START).days
    drift = 0.00025 + (seed % 7) * 0.00003
    wave = math.sin(n / (17 + seed % 23)) * 0.04 + math.sin(n / (61 + seed % 31)) * 0.07
    noise = ((n * 2654435761 + seed) % 1000 - 500) / 50000
    return Decimal(str(round(base * math.exp(drift * n + wave + noise), 2)))


@register
class Stub(TickerSource):
    name = "stub"
    label = "Dev stub"
    classes = frozenset(
        {"equity", "etf", "mutual-fund", "bond", "crypto", "metal", "option", "other"}
    )
    terms = "Dev mode only: made-up prices."
    dev_only = True
    quote_delay = 0

    def intraday(self, ref: Ref) -> Intraday | None:
        """Today's walk, wandering a little through the day: the same at the same minute."""
        if ref.instrumentClass not in ("equity", "etf", "crypto"):
            return None
        now = clock.now().replace(second=0, microsecond=0)
        wobble = 1 + math.sin(now.hour * 60 + now.minute + _seed(ref.symbol) % 97) * 0.004
        price = walk(ref.symbol, now.date()) * Decimal(str(round(wobble, 6)))
        return Intraday(price.quantize(Decimal("0.01")), now)

    def history(self, ref: Ref, start: dt.date, end: dt.date) -> list[tuple[dt.date, Decimal]]:
        out = []
        day = start
        trading = ref.instrumentClass == "crypto"
        # A close exists once its market day has closed: today's comes tomorrow.
        end = min(end, clock.today() - dt.timedelta(days=0 if trading else 1))
        while day <= end:
            if trading or day.weekday() < 5:
                price = walk(ref.symbol, day)
                if ref.instrumentClass == "option":
                    # Option premiums are a few dollars a share.
                    price = (price / 60).quantize(Decimal("0.01"))
                out.append((day, price))
            day += dt.timedelta(days=1)
        return out
