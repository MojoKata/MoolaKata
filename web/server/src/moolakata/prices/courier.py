"""Prices through Courier (requirements S19.7.1): the server asks Courier by source for
what it wants of some symbols, and checks the answer before it uses anything: only a symbol and
class it asked for, a price above zero within its column's places (S14.3), and a time inside
what it asked and not in the future. A value that fails the check is dropped, and the symbol's
answer named failed for it; the server never reads a source's own answer (S19.2.4)."""

import datetime as dt
import re
from decimal import Decimal

from sqlalchemy import false, select

from .. import clock, words
from ..courier import client, manage
from ..courier.client import CourierError
from ..money import QUANTITY_PLACES
from ..store.entities.courier import CourierCredential
from ..store.entities.prices import PriceSource
from .asking import Ask, Got
from .base import SOURCES, Intraday, SourceError, TickerSource

# How long Courier's answer may take: it answers within a minute (S19.7.1).
ANSWER_SECONDS = 60.0
# Courier's clock is its own: a quote's moment may be this far past the server's.
SKEW = dt.timedelta(seconds=60)
# A quote through the day older than this is no quote of now.
OLDEST_QUOTE = dt.timedelta(days=31)
# Up to a quadrillion dollars, in plain decimal digits; its places are counted on their own
# against the column's (S14.3), so the pattern is the code's alone.
PRICE = re.compile(r"(\d{1,15})(?:\.(\d+))?")
LONGEST_HOLD = 86400.0  # a hold past a day is a day: the next daily run asks again
FAILS_CHECK = words.entry("reason.price-fails-check")
OUTCOMES = ("ok", "not-listed", "no-close", "limited", "unasked", "failed")

# Courier's refusals of the call as a whole, by the table's codes for Settings (S19.8).
WORDS = {
    "unreachable": "state.price-courier-unreachable",
    "certificate-mismatch": "state.courier-certificate",
    "answer-unsigned": "state.price-courier-unsigned",
    "answer-invalid": "state.price-courier-invalid",
    "locked": "state.courier-locked",
    "source-unknown": "state.price-source-unknown",
}


# Courier holds no key for the source, or one set for another host (courier/protocol.md §7).
NEEDS_KEY = ("price-key-unset", "price-key-elsewhere")


def ready(s) -> bool:
    """Whether a Courier is paired and confirmed, so prices can be asked of it (S19.5.2): with
    none, the sources it fetches are not asked, and Settings › Prices says so."""
    row = manage.paired(s)
    return row is not None and row.confirmedAt is not None


def credential(s, cls: type[TickerSource]) -> CourierCredential | None:
    """A source's key as the Courier paired now holds it, or its box waits for it (S19.6.2)."""
    row = manage.paired(s)
    if row is None:
        return None
    return s.scalars(
        select(CourierCredential).where(
            CourierCredential.courierId == row.id,
            CourierCredential.setting == cls.setting(),
            CourierCredential.deleted == false(),
        )
    ).first()


def has_key(s, cls: type[TickerSource]) -> bool:
    """A key sealed for the source: set in Courier, or its box waiting for it."""
    c = credential(s, cls)
    return c is not None and (c.setAt is not None or c.sealedBox is not None)


def _key_host(cls: type[TickerSource]):
    """The host a source's key is sealed for while the source is added, for its setting in
    Courier's credentials (S19.6.3): a box for a source not added is refused."""

    def named(s) -> str | None:
        added = s.scalars(
            select(PriceSource.id).where(
                PriceSource.name == cls.name, PriceSource.deleted == false()
            )
        ).first()
        return cls.key_host() if added is not None else None

    return named


for _cls in SOURCES.values():
    if _cls.courier and _cls.needs_key:
        manage.CREDENTIALS[_cls.setting()] = _key_host(_cls)


def _price(v) -> Decimal | None:
    m = PRICE.fullmatch(v) if isinstance(v, str) else None
    if m is None or len(m.group(2) or "") > QUANTITY_PLACES:
        return None
    d = Decimal(v)
    return d if d > 0 else None


def _moment(v) -> dt.datetime | None:
    if not isinstance(v, str) or len(v) > 40:
        return None
    try:
        t = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    return t.astimezone(dt.UTC) if t.tzinfo else None


def _closes(ask: Ask, prices) -> list[tuple[dt.date, Decimal]] | None:
    """A close for each market day inside what was asked, once each; None for any that is
    not."""
    assert ask.start is not None and ask.end is not None
    if not isinstance(prices, list) or len(prices) > (ask.end - ask.start).days + 1:
        return None
    out: dict[dt.date, Decimal] = {}
    last = min(ask.end, clock.today())
    for p in prices:
        if not isinstance(p, dict) or not isinstance(p.get("time"), str):
            return None
        try:
            day = dt.date.fromisoformat(p["time"])
        except ValueError:
            return None
        price = _price(p.get("price"))
        if price is None or not ask.start <= day <= last or day in out:
            return None
        out[day] = price
    return sorted(out.items())


def _quote(cls: type[TickerSource], entry: dict) -> Intraday | None:
    prices = entry.get("prices")
    if entry.get("delay") != cls.quote_delay or not isinstance(prices, list) or len(prices) != 1:
        return None
    p = prices[0]
    if not isinstance(p, dict):
        return None
    price, at = _price(p.get("price")), _moment(p.get("time"))
    now = clock.now()
    if price is None or at is None or not now - OLDEST_QUOTE <= at <= now + SKEW:
        return None
    return Intraday(price, min(at, now))


def _error(v) -> dict:
    """A failure as Courier words it, for Settings: one line of its words, kept short, one
    value said as it came (S17.3.11)."""
    if not isinstance(v, str) or not v.strip():
        return words.entry("state.price-courier-failed")
    return words.entry("entry.words", words=" ".join(v.split())[:200])


def check(cls: type[TickerSource], want: str, asks: list[Ask], out: dict) -> dict[str, Got]:
    """Courier's answer, checked field by field (S19.7.1): what it says of each instrument
    asked, an entry for one not asked ignored, and one asked that it does not answer not
    asked."""
    answers = out.get("answers")
    if out.get("source") != cls.name or out.get("want") != want or not isinstance(answers, list):
        raise SourceError("state.price-answer-unread", label=cls.label)
    by: dict[tuple[str, str], list[Ask]] = {}
    for a in asks:
        by.setdefault((a.symbol, a.cls), []).append(a)
    got: dict[str, Got] = {}
    for entry in answers:
        if not isinstance(entry, dict):
            continue
        named = by.get((entry.get("symbol"), entry.get("class")))  # type: ignore[arg-type]
        if not named or named[0].key in got:
            continue  # not asked, or answered already
        g = _entry(cls, want, named[0], entry)
        for a in named:
            got[a.key] = g
    return {a.key: got.get(a.key, Got("unasked")) for a in asks}


def _entry(cls: type[TickerSource], want: str, ask: Ask, entry: dict) -> Got:
    outcome = entry.get("outcome")
    if outcome not in OUTCOMES:
        return Got("failed", error=FAILS_CHECK)
    if outcome == "failed":
        return Got("failed", error=_error(entry.get("error")))
    if outcome == "limited":
        until = _moment(entry.get("until"))
        if until is None:
            return Got("failed", error=FAILS_CHECK)
        seconds = (until - clock.now()).total_seconds()
        return Got("limited", seconds=min(max(seconds, 0.0), LONGEST_HOLD))
    if outcome != "ok":
        return Got(outcome)
    if want == "quote":
        q = _quote(cls, entry)
        return Got("ok", quote=q) if q is not None else Got("failed", error=FAILS_CHECK)
    closes = _closes(ask, entry.get("prices"))
    if closes is None:
        return Got("failed", error=FAILS_CHECK)
    return Got("ok", closes=closes) if closes else Got("no-close")


class CourierAsk:
    """A source Courier fetches: one `prices` call for a batch of its instruments."""

    def __init__(self, server, cls: type[TickerSource]) -> None:
        self.server, self.cls = server, cls

    def ask(self, want: str, asks: list[Ask]) -> dict[str, Got]:
        srv, cls = self.server, self.cls
        # The Courier paired and its state have no access view: named or not, the reason
        # changes nothing read.
        with srv.db.read(unscoped="prices.courier: ask") as s:  # pragma: no mutate
            row = manage.paired(s)
            if row is None or row.confirmedAt is None:
                raise SourceError("state.price-waiting")
            peer = manage.peer(s, row)
        symbols = []
        for a in asks:
            item = {"symbol": a.symbol, "class": a.cls}
            if want == "closes":
                assert a.start is not None and a.end is not None
                item |= {"from": a.start.isoformat(), "to": a.end.isoformat()}
            symbols.append(item)
        body = {"source": cls.name, "want": want, "symbols": symbols}
        try:
            out, _ = client.call(srv, peer, "prices", body, read_seconds=ANSWER_SECONDS)
        except CourierError as e:
            if e.code in NEEDS_KEY:
                raise SourceError("state.price-key-missing", label=cls.label) from None
            if e.code in WORDS:
                raise SourceError(WORDS[e.code]) from None
            raise SourceError("state.price-courier-refused", code=e.code) from None
        return check(cls, want, asks, out)
