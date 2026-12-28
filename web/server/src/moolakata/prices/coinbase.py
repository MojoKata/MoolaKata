"""Coinbase's public prices (requirements S4.3): major coins in US dollars, with no key, fetched
by MoolaKata Courier (S19.7.1): daily candles, and for a Watchlist the latest trade (S4.4.1)."""

import datetime as dt

from .base import TickerSource, register


@register
class Coinbase(TickerSource):
    name = "coinbase"
    label = "Coinbase"
    classes = frozenset({"crypto"})
    hosts = ("api.exchange.coinbase.com",)
    courier = True
    terms = "Public market data, no key. Daily candles close at 00:00 UTC."
    terms_checked = dt.date(2026, 10, 1)
    quote_delay = 0
