"""CBOE's delayed quotes (requirements S4.3, S4.5), from the JSON behind cboe.com's quote
pages, 15 minutes delayed, with no key, fetched by MoolaKata Courier (S19.7.1). It is not an
official API: CBOE offers it for personal, non-commercial use, and may change it. Options by
their underlying's chain, stocks and ETFs listed on an exchange, and a Watchlist's stocks and
ETFs through the day (S4.4.1)."""

import datetime as dt

from .base import TickerSource, register


@register
class Cboe(TickerSource):
    name = "cboe"
    label = "CBOE delayed quotes"
    classes = frozenset({"option", "equity", "etf"})
    hosts = ("cdn-api.cboe.com",)
    courier = True
    terms = (
        "Not an official API: the delayed quotes behind cboe.com's pages, 15 minutes "
        "delayed, which CBOE offers for personal, non-commercial use and may change. Stocks "
        "and ETFs listed on an exchange, and options; not mutual funds."
    )
    terms_checked = dt.date(2026, 10, 14)
    quote_delay = 15
