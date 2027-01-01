"""Prices through Courier, on the server's side (requirements S19.7.1, S4.4): the call
made for a batch of one source's instruments, and Courier's answer checked before anything is
used: only what was asked, prices above zero within their column's places, times inside what was
asked and not in the future; a call Courier refuses or cannot take, worded for Settings; and the
rounds every source is asked in, waiting on limits that allow more within five minutes and
setting aside those that do not. Courier's own side: courier/tests/."""

import datetime as dt
import threading
from decimal import Decimal as D

import pytest
from couriers import confirmed

from moolakata import clock
from moolakata import words as msg
from moolakata.courier.client import CourierError
from moolakata.prices import asking
from moolakata.prices import courier as via_courier
from moolakata.prices.base import SourceError
from moolakata.prices.cboe import Cboe
from moolakata.prices.coinbase import Coinbase
from moolakata.prices.tiingo import Tiingo
from moolakata.store.entities.prices import PriceSource
from moolakata.tasks import Stopping, TaskContext

NOW = dt.datetime(2026, 10, 14, 22, tzinfo=dt.UTC)
d = dt.date
ASK = asking.Ask("Instr_1", "VTI", "etf", d(2026, 10, 12), d(2026, 10, 14))


@pytest.fixture
def now():
    clock.fix(NOW)
    yield NOW
    clock.fix(None)


def answer(*entries, source="cboe", want="closes") -> dict:
    return {"source": source, "want": want, "answers": list(entries)}


def entry(outcome="ok", symbol="VTI", cls="etf", **kw) -> dict:
    return {"symbol": symbol, "class": cls, "outcome": outcome, **kw}


def closes(*pairs) -> list[dict]:
    return [{"price": p, "time": t} for t, p in pairs]


def test_closes_inside_what_was_asked_are_taken_as_exact_decimals(now):
    out = via_courier.check(Cboe, "closes", [ASK], answer(
        entry(prices=closes(("2026-10-14", "251.25"), ("2026-10-12", "250.5")))))  # fmt: skip
    got = out[ASK.key]
    assert got.outcome == "ok"
    assert got.closes == [(d(2026, 10, 12), D("250.5")), (d(2026, 10, 14), D("251.25"))]
    assert type(got.closes[0][1]) is D


@pytest.mark.parametrize(
    "prices",
    [
        closes(("2026-10-11", "250")),  # before what was asked
        closes(("2026-10-15", "250")),  # after it, and in the future
        closes(("2026-10-13", "0")),  # not above zero
        closes(("2026-10-13", "-1")),
        closes(("2026-10-13", "1e3")),  # not plain decimal text
        closes(("2026-10-13", "NaN")),
        closes(("2026-10-13", "1." + "1" * 19)),  # past the column's places
        closes(("2026-10-13", "1" * 16)),  # past a quadrillion
        closes(("2026-10-13", 250)),  # a number, never a float or an int: text
        closes(("2026-10-13", "250"), ("2026-10-13", "251")),  # one day twice
        closes(("soon", "250")),
        [{"price": "250"}],
        ["250"],
        closes(*[(f"2026-10-{12 + k % 3}", "1") for k in range(4)]),  # more than the days
        "250",
    ],
)
def test_a_close_that_fails_its_check_fails_the_symbol_and_is_never_stored(now, prices):
    got = via_courier.check(Cboe, "closes", [ASK], answer(entry(prices=prices)))[ASK.key]
    assert (got.outcome, got.error, got.closes) == ("failed", via_courier.FAILS_CHECK, [])


def test_what_was_not_asked_is_ignored_and_what_was_asked_and_not_answered_is_unasked(now):
    other = asking.Ask("Instr_2", "VT", "etf", d(2026, 10, 12), d(2026, 10, 14))
    twin = asking.Ask("Instr_3", "VT", "etf", d(2026, 10, 12), d(2026, 10, 14))
    out = via_courier.check(Cboe, "closes", [ASK, other, twin], answer(
        entry(symbol="SPY", prices=closes(("2026-10-13", "1"))),  # never asked
        entry(cls="equity", prices=closes(("2026-10-13", "1"))),  # another class
        "nonsense",
        entry(symbol="VT", outcome="not-listed"),
        entry(symbol="VT", prices=closes(("2026-10-13", "1"))),  # answered already
    ))  # fmt: skip
    assert out[ASK.key].outcome == "unasked"
    assert out[other.key].outcome == out[twin.key].outcome == "not-listed"


@pytest.mark.parametrize(
    ("given", "outcome", "error", "seconds"),
    [
        (entry("not-listed"), "not-listed", None, 0),
        (entry("no-close"), "no-close", None, 0),
        (entry("unasked"), "unasked", None, 0),
        (entry("failed", error="Tiingo answered\nHTTP 500"), "failed",
         msg.entry("said-words", words="Tiingo answered HTTP 500"), 0),
        (entry("failed", error="x" * 300), "failed", msg.entry("said-words", words="x" * 200), 0),
        (entry("failed"), "failed", msg.entry("said-price-courier-failed"), 0),
        (entry("failed", error=5), "failed", msg.entry("said-price-courier-failed"), 0),
        (entry("limited", until="2026-10-14T22:01:00+00:00"), "limited", None, 60),
        (entry("limited", until="2026-10-14T21:00:00+00:00"), "limited", None, 0),
        (entry("limited", until="3026-10-14T22:00:00+00:00"), "limited", None, 86400),
        (entry("limited", until="2026-10-14T22:01:00"), "failed", via_courier.FAILS_CHECK, 0),
        (entry("limited", until="in a minute"), "failed", via_courier.FAILS_CHECK, 0),
        (entry("limited"), "failed", via_courier.FAILS_CHECK, 0),
        (entry("everything"), "failed", via_courier.FAILS_CHECK, 0),
        (entry(prices=[]), "no-close", None, 0),
    ],
)  # fmt: skip
def test_each_outcome_is_taken_as_courier_says_it_within_its_bounds(
    now, given, outcome, error, seconds
):
    got = via_courier.check(Tiingo, "closes", [ASK], answer(given, source="tiingo"))[ASK.key]
    assert (got.outcome, got.error, got.seconds) == (outcome, error, seconds)


def test_a_quote_is_one_price_at_a_moment_not_in_the_future_with_its_sources_delay(now):
    ask = asking.Ask("Instr_1", "BTC", "crypto")

    def check(prices, delay=0):
        out = answer(entry(symbol="BTC", cls="crypto", prices=prices, delay=delay),
                     source="coinbase", want="quote")  # fmt: skip
        return via_courier.check(Coinbase, "quote", [ask], out)[ask.key]

    got = check([{"price": "98000.12", "time": "2026-10-14T21:59:01+00:00"}])
    assert got.outcome == "ok" and got.quote.price == D("98000.12")
    assert got.quote.at == dt.datetime(2026, 10, 14, 21, 59, 1, tzinfo=dt.UTC)
    # A moment a little past the server's clock is Courier's clock: held to now.
    got = check([{"price": "5", "time": "2026-10-14T22:00:30+00:00"}])
    assert got.quote.at == NOW
    for bad, delay in (
        ([{"price": "5", "time": "2026-10-14T22:02:00+00:00"}], 0),  # in the future
        ([{"price": "5", "time": "2026-09-01T22:00:00+00:00"}], 0),  # no quote of now
        ([{"price": "5", "time": "2026-10-14T21:59:01"}], 0),  # no offset
        ([{"price": "5", "time": "x" * 41}], 0),
        ([{"price": "0", "time": "2026-10-14T21:59:01+00:00"}], 0),
        ([{"price": "5", "time": "2026-10-14T21:59:01+00:00"}], 15),  # another delay
        ([{"price": "5", "time": "2026-10-14T21:59:01+00:00"}] * 2, 0),
        (["5"], 0),
        ("5", 0),
    ):
        got = check(bad, delay)
        assert (got.outcome, got.quote) == ("failed", None), bad


@pytest.mark.parametrize(
    "out",
    [
        {"source": "tiingo", "want": "closes", "answers": []},  # another source's
        {"source": "cboe", "want": "quote", "answers": []},  # another want
        {"source": "cboe", "want": "closes", "answers": "VTI"},
        {"source": "cboe", "want": "closes"},
    ],
)
def test_an_answer_of_another_shape_fails_the_call(now, out):
    with pytest.raises(SourceError, match="answer for CBOE delayed quotes cannot be read"):
        via_courier.check(Cboe, "closes", [ASK], out)


def test_the_call_names_the_source_what_is_wanted_and_each_symbol_with_its_days(
    server, now, monkeypatch
):
    calls = []

    def call(srv, peer, name, body, read_seconds=None):
        calls.append((name, body, read_seconds, peer.address))
        return answer(entry(prices=closes(("2026-10-13", "250")))), None

    monkeypatch.setattr(via_courier.client, "call", call)
    fetch = via_courier.CourierAsk(server, Cboe)
    with pytest.raises(SourceError, match="waiting for Courier"):
        fetch.ask("closes", [ASK])
    confirmed(server)
    got = fetch.ask("closes", [ASK])
    assert got[ASK.key].closes == [(d(2026, 10, 13), D(250))]
    assert calls == [("prices", {"source": "cboe", "want": "closes", "symbols": [
        {"symbol": "VTI", "class": "etf", "from": "2026-10-12", "to": "2026-10-14"}]},
        60.0, "https://courier:37376")]  # fmt: skip
    calls.clear()
    monkeypatch.setattr(
        via_courier.client, "call",
        lambda srv, peer, name, body, read_seconds=None: calls.append(body) or (
            answer(entry(symbol="BTC", cls="crypto", outcome="no-close"), source="coinbase",
                   want="quote"), None),
    )  # fmt: skip
    quoted = via_courier.CourierAsk(server, Coinbase).ask(
        "quote", [asking.Ask("i", "BTC", "crypto")]
    )
    assert quoted["i"].outcome == "no-close"
    assert calls == [{"source": "coinbase", "want": "quote",
                      "symbols": [{"symbol": "BTC", "class": "crypto"}]}]  # fmt: skip


@pytest.mark.parametrize(
    ("code", "words"),
    [
        ("unreachable", "Courier could not be reached"),
        ("locked", "Courier is locked"),
        ("price-key-unset", "Tiingo's key is not in Courier: set it again"),
        ("price-key-elsewhere", "Tiingo's key is not in Courier: set it again"),
        ("source-unknown", "Courier has no provider for this source: update it"),
        ("answer-unsigned", "Courier's answer is not signed by its key"),
        ("call-invalid", "Courier refused (call-invalid)"),
    ],
)
def test_a_call_courier_refuses_or_cannot_take_is_worded_for_settings(
    server, now, monkeypatch, code, words
):
    def refused(*a, **kw):
        raise CourierError(code, said="Courier's own words")

    monkeypatch.setattr(via_courier.client, "call", refused)
    confirmed(server)
    with pytest.raises(SourceError) as e:
        via_courier.CourierAsk(server, Tiingo).ask("closes", [ASK])
    assert str(e.value) == words


# ---------- the rounds ----------


class Scripted:
    """A source asked in rounds, answering each call from a script: a list, a call each, of
    what it answers each key, or an exception for the whole call."""

    def __init__(self, *script):
        self.script, self.asked = list(script), []

    def ask(self, want, asks):
        self.asked.append([a.key for a in asks])
        step = self.script.pop(0) if self.script else {}
        if isinstance(step, BaseException):
            raise step
        return {a.key: step.get(a.key, asking.Got("ok")) for a in asks}


def src(name: str) -> PriceSource:
    return PriceSource(id=f"Src_{name}", name=name, enabled=True, preference="{}",
                       createdById="system")  # fmt: skip


def run(items, built, ctx=None, later=None):
    seen = []

    def answered(ask, s, got):
        seen.append((ask.key, s.name, got.outcome))
        return got.outcome == "ok"

    passed = []

    def passing(ask, s):
        passed.append((ask.key, s.name))

    asking.ask_all(None, ctx, "closes", items, answered, passing, later=later, built=built)
    return seen, passed


def test_a_source_held_back_within_five_minutes_is_waited_for_and_asked_again(monkeypatch):
    a, b = src("a"), src("b")
    ctx, waited = _ticking(monkeypatch)
    built = {a.id: Scripted({"k1": asking.Got("limited", seconds=90)}, {}), b.id: Scripted()}
    items = [(asking.Ask("k1", "X", "etf"), [a, b])]
    seen, passed = run(items, built, ctx)
    assert waited == [60, 30]  # woken each minute to see whether the server stops
    assert seen == [("k1", "a", "ok")] and passed == [] and built[a.id].asked == [["k1"], ["k1"]]


def _ticking(monkeypatch, stop_at_wait: bool = False):
    """A task's context whose waits pass at once on a clock of the test's, each kept; with
    `stop_at_wait`, the server stops during the first."""
    ticks = [100.0]
    monkeypatch.setattr(asking, "monotonic", lambda: ticks[0])
    waited = []

    class Stop(threading.Event):
        def wait(self, timeout=None):
            waited.append(timeout)
            ticks[0] += timeout
            return stop_at_wait

    return TaskContext("prices", Stop()), waited


def test_a_source_held_back_holds_back_the_rest_of_its_batches_with_it(monkeypatch):
    monkeypatch.setattr(asking, "BATCH", 2)
    ctx, waited = _ticking(monkeypatch)
    a = src("a")
    held = {"k0": asking.Got("limited", seconds=30), "k1": asking.Got("limited", seconds=30)}
    built = {a.id: Scripted(held)}
    items = [(asking.Ask(f"k{n}", "X", "etf"), [a]) for n in range(3)]
    seen, _ = run(items, built, ctx)
    # Its third instrument is not asked while the first two wait: all three are, after it.
    assert built[a.id].asked == [["k0", "k1"], ["k0", "k1"], ["k2"]]
    assert waited == [30] and [k for k, _, _ in seen] == ["k0", "k1", "k2"]


def test_the_server_stopping_while_a_source_waits_on_its_limits_ends_the_rounds(monkeypatch):
    ctx, waited = _ticking(monkeypatch, stop_at_wait=True)
    a = src("a")
    built = {a.id: Scripted({"k1": asking.Got("limited", seconds=90)})}
    with pytest.raises(Stopping):
        run([(asking.Ask("k1", "X", "etf"), [a])], built, ctx)
    assert waited == [60] and built[a.id].asked == [["k1"]]


def test_a_source_held_back_longer_or_outside_a_task_is_set_aside_for_the_run():
    a, b = src("a"), src("b")
    for ctx, seconds in (
        (TaskContext("prices", threading.Event()), 301),
        (None, 5),
    ):
        built = {
            a.id: Scripted(
                {
                    "k1": asking.Got("limited", seconds=seconds),
                    "k2": asking.Got("limited", seconds=seconds),
                }
            ),
            b.id: Scripted(),
        }
        later = {}
        items = [(asking.Ask(k, "X", "etf"), [a, b]) for k in ("k1", "k2")]
        seen, passed = run(items, built, ctx, later)
        assert later == {a.id: seconds}
        assert seen == [("k1", "b", "ok"), ("k2", "b", "ok")]
        assert passed == [("k1", "a"), ("k2", "a")]


def test_a_call_that_fails_fails_the_source_for_the_rest_of_the_run():
    a, b = src("a"), src("b")
    built = {a.id: Scripted(SourceError("said-price-courier-locked")), b.id: Scripted()}
    items = [(asking.Ask(k, "X", "etf"), [a, b]) for k in ("k1", "k2")]
    seen, _ = run(items, built)
    assert seen == [("k1", "a", "failed"), ("k2", "a", "failed"), ("k1", "b", "ok"),
                    ("k2", "b", "ok")]  # fmt: skip
    assert built[a.id].asked == [["k1", "k2"]]  # asked once


def test_a_source_that_breaks_unexpectedly_is_failed_and_logged(caplog):
    a = src("a")
    built = {a.id: Scripted(ValueError("unexpected"))}
    with caplog.at_level("WARNING", logger="moolakata.prices"):
        seen, _ = run([(asking.Ask("k1", "X", "etf"), [a])], built)
    assert seen == [("k1", "a", "failed")]
    assert caplog.records[0].getMessage() == "a failed: ValueError('unexpected')"


def test_what_the_calls_time_did_not_reach_is_asked_again_and_nothing_reached_fails_it():
    a = src("a")
    built = {
        a.id: Scripted(
            {"k2": asking.Got("unasked")},
            {},
        )
    }
    items = [(asking.Ask(k, "X", "etf"), [a]) for k in ("k1", "k2")]
    seen, _ = run(items, built)
    assert seen == [("k1", "a", "ok"), ("k2", "a", "ok")]
    assert built[a.id].asked == [["k1", "k2"], ["k2"]]
    # A call that answers nothing, and holds nothing back, would answer the same again.
    stuck = {a.id: Scripted({"k1": asking.Got("unasked")})}
    seen, _ = run([(asking.Ask("k1", "X", "etf"), [a])], stuck)
    assert seen == [("k1", "a", "failed")] and len(stuck[a.id].asked) == 1


def test_a_source_is_called_once_for_each_batch_of_its_instruments(monkeypatch):
    monkeypatch.setattr(asking, "BATCH", 2)
    a = src("a")
    built = {a.id: Scripted()}
    items = [(asking.Ask(f"k{n}", "X", "etf"), [a]) for n in range(5)]
    run(items, built)
    assert built[a.id].asked == [["k0", "k1"], ["k2", "k3"], ["k4"]]


def test_a_stop_ends_the_rounds():
    a = src("a")
    stop = threading.Event()
    stop.set()
    ctx = TaskContext("prices", stop)
    with pytest.raises(Stopping):
        run([(asking.Ask("k1", "X", "etf"), [a])], {a.id: Scripted()}, ctx)
    with pytest.raises(Stopping):
        run([(asking.Ask("k1", "X", "etf"), [a])], {a.id: Scripted(Stopping())})
