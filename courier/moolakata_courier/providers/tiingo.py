"""Tiingo (requirements S4.3): US stocks, ETFs and mutual funds' daily closes and NAVs. A free
key, sent in a header and never in the address; for personal use."""

import datetime as dt
from decimal import Decimal
from urllib.parse import quote

from .base import Provider, Ref, SourceError, register

API = "https://api.tiingo.com"


@register
class Tiingo(Provider):
    name = "tiingo"
    label = "Tiingo"
    classes = frozenset({"equity", "etf", "mutual-fund"})
    hosts = ("api.tiingo.com",)
    limits = ((50, 3600), (1000, 86400))
    needs_key = True

    def _headers(self) -> dict:
        if not self.key:
            raise SourceError("source-key-needed", source=self.label)
        return {"Authorization": f"Token {self.key}", "Content-Type": "application/json"}

    def closes(self, ref: Ref, start: dt.date, end: dt.date) -> list[tuple[dt.date, Decimal]]:
        url = (
            f"{API}/tiingo/daily/{quote(ref.symbol.lower())}/prices"
            f"?startDate={start.isoformat()}&endDate={end.isoformat()}"
        )
        rows = self.get_json(url, headers=self._headers())
        if not rows:
            return []
        out = []
        for row in rows:
            close = row.get("close")
            if close is None:
                continue
            out.append((dt.date.fromisoformat(row["date"][:10]), Decimal(str(close))))
        return sorted(out)
