"""The prices job (requirements S19.7.1, S4.4; docs/courier/protocol.md §4.7): the server asks one
source at a time for what it wants of some symbols (closes over a range of dates, the latest
close, or a quote through the day), and Courier asks the source's provider, reads its answers and
answers each symbol in one plain shape: its price as exact decimal text and its time, or that
the source does not list it, knows no close of it, failed for it, or was held back by its limits.
Courier never waits on a limit and answers within a minute: what its time does not reach is
answered as not asked, for the server to ask again."""

import datetime as dt
import logging
import re
import time

from .. import egress, texts
from ..calls import Call, register
from ..providers import PROVIDERS
from ..providers.base import Fetch, Limited, NotListed, OutOfTime, Provider, Ref, SourceError
from ..providers.canned import canned
from ..signing import Refused

log = logging.getLogger("moolakata.courier")

WANTS = ("closes", "latest", "quote")
MOST_SYMBOLS = 200
# The time a call may spend asking before it answers what is left as not asked: a provider's
# call in flight can take 30 seconds more (10 to connect, 20 to read), and the server waits a
# minute for the answer (S19.7.1). A tuning value.
BUDGET = 25.0
SYMBOL = re.compile(r"[A-Za-z0-9.:^_/ -]{1,40}")
CLASS = re.compile(r"[a-z-]{1,20}")


def _provider(body: dict) -> type[Provider] | None:
    name = body.get("source")
    return PROVIDERS.get(name) if isinstance(name, str) else None


def _hosts(body: dict) -> frozenset[str]:
    p = _provider(body)
    return frozenset(p.hosts) if p else frozenset()


def _day(v) -> dt.date | None:
    if not isinstance(v, str):
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        return None


def _asks(body: dict, want: str) -> list[tuple[Ref, dt.date | None, dt.date | None]]:
    """The symbols asked for, each with its class and, for closes, its dates; a call that names
    them otherwise is refused whole."""
    wrong = Refused("call-invalid", reason="prices-symbols-invalid")
    symbols = body.get("symbols")
    if not isinstance(symbols, list) or not 1 <= len(symbols) <= MOST_SYMBOLS:
        raise wrong
    out = []
    for item in symbols:
        if not isinstance(item, dict):
            raise wrong
        symbol, cls = item.get("symbol"), item.get("class")
        if not isinstance(symbol, str) or not SYMBOL.fullmatch(symbol):
            raise wrong
        if not isinstance(cls, str) or not CLASS.fullmatch(cls):
            raise wrong
        start = end = None
        if want == "closes":
            start, end = _day(item.get("from")), _day(item.get("to"))
            if start is None or end is None or start > end:
                raise wrong
        out.append((Ref(symbol, cls), start, end))
    return out


def _key(c, provider: type[Provider]) -> str | None:
    """The source's key, sent only to the host it is bound to (S19.6.3)."""
    if not provider.needs_key:
        return None
    held = c.store.credential(provider.setting())
    host = provider.key_host()
    if held is None:
        raise Refused(
            "needs-credential",
            reason="price-key-unset",
            extra={"host": host, "bound": None},
            source=provider.label,
        )
    if held.host != host:
        raise Refused(
            "needs-credential",
            reason="price-key-elsewhere",
            extra={"host": host, "bound": held.host},
            source=provider.label,
            bound=held.host,
            host=host,
        )
    return held.value


def _answer(p: Provider, want: str, ref: Ref, start, end) -> dict:
    """One symbol's answer, in the plain shape (S19.7.1)."""
    out = {"symbol": ref.symbol, "class": ref.cls}
    if ref.cls not in p.classes:
        return {**out, "outcome": "not-listed"}
    if want == "quote":
        q = p.quote(ref)
        if q is None:
            return {**out, "outcome": "no-close"}
        price, at = q
        prices = [{"price": str(price), "time": at.astimezone(dt.UTC).isoformat()}]
        return {**out, "outcome": "ok", "prices": prices, "delay": p.quote_delay}
    found = p.latest(ref) if want == "latest" else p.closes(ref, start, end)
    if not found:
        return {**out, "outcome": "no-close"}
    prices = [{"price": str(price), "time": day.isoformat()} for day, price in found]
    return {**out, "outcome": "ok", "prices": prices}


def run(c, body: dict) -> dict:
    provider = _provider(body)
    if provider is None:
        raise Refused("source-unknown")
    want = body.get("want")
    if want not in WANTS:
        raise Refused("call-invalid", reason="prices-want-invalid")
    if want == "quote" and provider.quote_delay is None:
        raise Refused("call-invalid", reason="source-no-quotes", source=provider.label)
    asks = _asks(body, want)
    if c.canned:
        # Dev mode's Courier (S19.10.2): its answers canned, with no key, limit or call out.
        p = canned(provider)(Fetch(None, lambda: None, c.clock, BUDGET), None)
        return _run(p, provider, want, asks)
    key = _key(c, provider)
    with egress.Client(c.guard, provider.hosts) as client:
        fetch = Fetch(
            client, lambda: c.store.take(provider.name, provider.limits, c.clock()), c.clock,
            BUDGET, lambda: time.monotonic(),
        )  # fmt: skip
        return _run(provider(fetch, key), provider, want, asks)


def _run(p: Provider, provider: type[Provider], want: str, asks) -> dict:
    answers = []
    held: dict | None = None  # what the rest is answered once the limits or the time say stop
    for ref, start, end in asks:
        base = {"symbol": ref.symbol, "class": ref.cls}
        if held is not None:
            answers.append({**base, **held})
            continue
        try:
            answers.append(_answer(p, want, ref, start, end))
        except Limited as e:
            until = dt.datetime.fromtimestamp(e.until, dt.UTC).isoformat()
            held = {"outcome": "limited", "until": until}
            answers.append({**base, **held})
        except OutOfTime:
            held = {"outcome": "unasked"}
            answers.append({**base, **held})
        except NotListed:
            answers.append({**base, "outcome": "not-listed"})
        except SourceError as e:
            answers.append({**base, "outcome": "failed", **_failed(e.reason, e.values)})
        except Exception as e:
            # An answer its parser could not read: the kind of failure is logged, never what
            # the answer held (S19.7).
            log.warning("%s gave an answer that could not be read: %s", provider.name,
                        type(e).__name__)  # fmt: skip
            unread = _failed("source-unread", {"source": provider.label})
            answers.append({**base, "outcome": "failed", **unread})
    told = sum(1 for a in answers if a["outcome"] == "ok")
    log.info("prices from %s: %d of %d answered", provider.name, told, len(answers))
    return {"source": provider.name, "want": want, "answers": answers}


def _failed(reason: str, values: dict) -> dict:
    """A symbol's failure as its answer carries it: its words (`error`), their code and values
    (S17.3.11)."""
    return {"error": texts.text(reason, values), "reason": reason, "values": texts.wire(values)}


register(Call("prices", run, job=True, hosts=_hosts))
