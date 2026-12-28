"""Tiingo (requirements S4.3): US stocks, ETFs and mutual funds' daily closes and NAVs. A free
key, sealed for MoolaKata Courier, which fetches it (S19.7.1); for personal use."""

import datetime as dt

from .base import TickerSource, register


@register
class Tiingo(TickerSource):
    name = "tiingo"
    label = "Tiingo"
    classes = frozenset({"equity", "etf", "mutual-fund"})
    needs_key = True
    key_url = "https://www.tiingo.com/account/api/token"
    hosts = ("api.tiingo.com",)
    courier = True
    terms = (
        "Free plan: 500 symbols a month, 50 requests an hour and 1,000 a day, for "
        "personal use. Mutual fund NAVs post around midnight Eastern."
    )
    terms_checked = dt.date(2026, 10, 1)
