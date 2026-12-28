"""Massive, formerly Polygon.io (requirements S4.3, S4.5): option contracts' daily closes, by
their OCC ticker (O:MSFT261120P00480000). A free key, sealed for MoolaKata Courier, which
fetches it (S19.7.1); the free plan serves end-of-day options data at 5 requests a minute."""

import datetime as dt

from .base import TickerSource, register


@register
class Massive(TickerSource):
    name = "massive"
    label = "Massive (Polygon.io)"
    classes = frozenset({"option"})
    needs_key = True
    key_url = "https://massive.com/dashboard/api-keys"
    hosts = ("api.polygon.io",)
    courier = True
    terms = (
        "Free plan: end-of-day option prices, 5 requests a minute, for personal use. An "
        "option's ticker is its OCC symbol."
    )
    terms_checked = dt.date(2026, 10, 1)
