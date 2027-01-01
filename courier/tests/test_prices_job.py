"""The prices job (requirements S19.7.1, S4.4; docs/courier/protocol.md §4.7): a signed call for
one source, answered per symbol in the plain shape; the source's key sent only to the host it is
bound to; its limits kept in the store across a restart, never waited on; the job's time
answered as not asked; a call or an answer that is not what it should be refused or failed,
never passed on; each provider held to its own hosts; and dev mode's canned feeds."""

import datetime as dt
import json
from types import SimpleNamespace

import httpx
import pytest
from calling import Server
from moolakata_courier import egress, store, texts
from moolakata_courier.jobs import prices as job
from moolakata_courier.providers import PROVIDERS
from moolakata_courier.providers import canned as canned_feeds

NOW = dt.datetime(2026, 10, 14, 22, tzinfo=dt.UTC)  # a Wednesday, 6:00 PM in New York
SEALED = "2026-10-01T00:00:00+00:00"


class Outside:
    """The internet as a provider meets it: each request first checked by the guard against the
    job's hosts (any host resolving to a public address), then answered as the test says."""

    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, guard, hosts, typed):
        checking = egress.Guard(lambda host: ["93.184.216.34"], own=())

        def handle(request: httpx.Request) -> httpx.Response:
            checking.check(request.url.host, hosts, typed)
            self.asked.append(request)
            status, body = self.answer(request)
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            return httpx.Response(status, content=raw)

        return httpx.MockTransport(handle)


@pytest.fixture
def ready(courier, monkeypatch):
    """A Courier paired and unlocked, its clock at NOW, and a server to call it."""
    server = Server()
    server.store_key = server.paired(courier)
    courier.clock = lambda: NOW.timestamp()
    return server


def outside(monkeypatch, answer) -> Outside:
    o = Outside(answer)
    monkeypatch.setattr(egress, "network", o)
    return o


def ask(server, courier, body, **kw):
    return server.call(courier, "prices", body, t=NOW.timestamp(), **kw)


def tiingo_rows(*closes):
    return [
        {"date": f"2026-10-{13 + i:02d}T00:00:00.000Z", "close": c} for i, c in enumerate(closes)
    ]


def test_closes_are_answered_per_symbol_in_the_plain_shape_with_the_key_in_its_header(
    courier, ready, monkeypatch
):
    courier.store.file("priceKey:tiingo", "api.tiingo.com", "k-tiingo", SEALED, "Usr_1")

    def answer(request):
        if "/vti/" in request.url.path:
            return 200, tiingo_rows(250.5, 251.25)
        if "/none/" in request.url.path:
            return 200, []
        if "/gone/" in request.url.path:
            return 500, {}
        return 200, [{"date": "soon", "close": 1}]

    o = outside(monkeypatch, answer)
    body = {
        "source": "tiingo",
        "want": "closes",
        "symbols": [
            {"symbol": "VTI", "class": "etf", "from": "2026-10-13", "to": "2026-10-14"},
            {"symbol": "NONE", "class": "etf", "from": "2026-10-13", "to": "2026-10-14"},
            {"symbol": "GONE", "class": "equity", "from": "2026-10-13", "to": "2026-10-14"},
            {"symbol": "ODD", "class": "mutual-fund", "from": "2026-10-13", "to": "2026-10-14"},
            {"symbol": "BTC", "class": "crypto", "from": "2026-10-13", "to": "2026-10-14"},
        ],
    }
    status, out, _ = ask(ready, courier, body)
    assert status == 200, out
    assert out["source"] == "tiingo" and out["want"] == "closes"
    vti, none, gone, odd, btc = out["answers"]
    assert vti == {
        "symbol": "VTI",
        "class": "etf",
        "outcome": "ok",
        "prices": [
            {"price": "250.5", "time": "2026-10-13"},
            {"price": "251.25", "time": "2026-10-14"},
        ],
    }
    assert none["outcome"] == "no-close"
    assert gone == {
        "symbol": "GONE",
        "class": "equity",
        "outcome": "failed",
        "error": texts.text("source-http-refused", {"source": "Tiingo", "status": 500}),
        "code": "source-http-refused",
        "values": {"source": "Tiingo", "status": 500},
    }
    # An answer its parser cannot read fails that symbol, never the call.
    assert odd["outcome"] == "failed"
    assert (odd["code"], odd["values"]) == ("source-unread", {"source": "Tiingo"})
    # A class the source does not serve is one it does not list, and nothing is asked.
    assert btc == {"symbol": "BTC", "class": "crypto", "outcome": "not-listed"}
    assert len(o.asked) == 4
    assert all(r.headers["authorization"] == "Token k-tiingo" for r in o.asked)
    assert all("k-tiingo" not in str(r.url) for r in o.asked)
    # Nothing it carried is kept: its last call and outcome only (S19.7, S19.8).
    assert courier.last["prices"]["outcome"] == "ok"
    assert "k-tiingo" not in json.dumps(out)


def test_the_latest_close_and_a_quote_through_the_day(courier, ready, monkeypatch):
    def answer(request):
        if request.url.path.endswith("/ticker"):
            return 200, {"price": "98000.12", "time": "2026-10-14T21:59:01Z"}
        return 200, [
            [int(dt.datetime(2026, 10, 12, tzinfo=dt.UTC).timestamp()), 1, 2, 1, 97000.5, 9],
            [int(dt.datetime(2026, 10, 13, tzinfo=dt.UTC).timestamp()), 1, 2, 1, 98000, 9],
        ]

    outside(monkeypatch, answer)
    status, out, _ = ask(
        ready,
        courier,
        {"source": "coinbase", "want": "quote", "symbols": [{"symbol": "btc", "class": "crypto"}]},
    )
    assert status == 200
    assert out["answers"] == [
        {
            "symbol": "btc",
            "class": "crypto",
            "outcome": "ok",
            "delay": 0,
            "prices": [{"price": "98000.12", "time": "2026-10-14T21:59:01+00:00"}],
        }
    ]
    status, out, _ = ask(
        ready,
        courier,
        {"source": "coinbase", "want": "latest", "symbols": [{"symbol": "btc", "class": "crypto"}]},
    )
    assert out["answers"][0]["prices"] == [{"price": "98000", "time": "2026-10-13"}]
    # A quote nobody can read is no price now.
    outside(monkeypatch, lambda r: (200, {"price": "0", "time": "2026-10-14T21:59:01Z"}))
    status, out, _ = ask(
        ready,
        courier,
        {"source": "coinbase", "want": "quote", "symbols": [{"symbol": "btc", "class": "crypto"}]},
    )
    assert out["answers"][0]["outcome"] == "no-close"


def test_a_symbol_the_source_does_not_list_is_answered_so(courier, ready, monkeypatch):
    outside(monkeypatch, lambda r: (403, {}))
    _status, out, _ = ask(
        ready,
        courier,
        {"source": "cboe", "want": "quote", "symbols": [{"symbol": "VFIAX", "class": "etf"}]},
    )
    assert out["answers"] == [{"symbol": "VFIAX", "class": "etf", "outcome": "not-listed"}]


def test_a_key_is_sent_only_to_the_host_it_is_bound_to(courier, ready, monkeypatch):
    o = outside(monkeypatch, lambda r: (200, tiingo_rows(1)))
    body = {
        "source": "tiingo",
        "want": "closes",
        "symbols": [{"symbol": "VTI", "class": "etf", "from": "2026-10-13", "to": "2026-10-13"}],
    }
    status, out, _ = ask(ready, courier, body)
    assert status == 403 and out["host"] == "api.tiingo.com"
    assert (out["code"], out["values"]) == ("price-key-unset", {"source": "Tiingo"})
    courier.store.file("priceKey:tiingo", "api.tiingo.example", "k", SEALED, None)
    status, out, _ = ask(ready, courier, body)
    assert status == 403
    assert (out["code"], out["values"]) == (
        "price-key-elsewhere",
        {"source": "Tiingo", "bound": "api.tiingo.example", "host": "api.tiingo.com"},
    )
    assert out["bound"] == "api.tiingo.example" and o.asked == []
    assert courier.last["prices"]["outcome"] == "price-key-elsewhere"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"source": "nowhere", "want": "closes", "symbols": []}, "source-unknown"),
        ({"source": 5, "want": "closes"}, "source-unknown"),
        ({"source": "coinbase", "want": "everything"}, "prices-want-invalid"),
        ({"source": "tiingo", "want": "quote", "symbols": []}, "source-no-quotes"),
        ({"source": "coinbase", "want": "quote", "symbols": []}, "prices-symbols-invalid"),
        ({"source": "coinbase", "want": "quote", "symbols": "BTC"}, "prices-symbols-invalid"),
        ({"source": "coinbase", "want": "quote", "symbols": ["BTC"]}, "prices-symbols-invalid"),
        (
            {
                "source": "coinbase",
                "want": "quote",
                "symbols": [{"symbol": "x" * 41, "class": "crypto"}],
            },
            "prices-symbols-invalid",
        ),
        (
            {
                "source": "coinbase",
                "want": "quote",
                "symbols": [{"symbol": "BTC\n", "class": "crypto"}],
            },
            "prices-symbols-invalid",
        ),
        (
            {"source": "coinbase", "want": "quote", "symbols": [{"symbol": "BTC"}]},
            "prices-symbols-invalid",
        ),
        (
            {
                "source": "coinbase",
                "want": "quote",
                "symbols": [{"symbol": "BTC", "class": "Crypto!"}],
            },
            "prices-symbols-invalid",
        ),
        (
            {
                "source": "coinbase",
                "want": "closes",
                "symbols": [{"symbol": "BTC", "class": "crypto"}],
            },
            "prices-symbols-invalid",
        ),
        (
            {
                "source": "coinbase",
                "want": "closes",
                "symbols": [
                    {"symbol": "BTC", "class": "crypto", "from": "2026-10-14", "to": "2026-10-13"}
                ],
            },
            "prices-symbols-invalid",
        ),
        (
            {
                "source": "coinbase",
                "want": "closes",
                "symbols": [
                    {"symbol": "BTC", "class": "crypto", "from": "soon", "to": "2026-10-13"}
                ],
            },
            "prices-symbols-invalid",
        ),
        (
            {
                "source": "coinbase",
                "want": "quote",
                "symbols": [{"symbol": "BTC", "class": "crypto"}] * 201,
            },
            "prices-symbols-invalid",
        ),
    ],
)
def test_a_call_that_names_its_symbols_otherwise_is_refused_whole(
    courier, ready, monkeypatch, body, code
):
    o = outside(monkeypatch, lambda r: (200, {}))
    status, out, _ = ask(ready, courier, body)
    assert (status, out["code"]) == (403, code) and o.asked == []


def test_a_locked_courier_answers_no_prices(courier, ready):
    courier.store.lock()
    status, out, _ = ask(ready, courier, {"source": "coinbase", "want": "quote", "symbols": []})
    assert (status, out["code"]) == (423, "locked")


def test_the_limits_hold_back_what_is_left_and_are_kept_across_a_restart(
    courier, ready, monkeypatch
):
    """S19.7.1: Courier never waits on a limit; what the limits hold back is answered `limited`
    with when they allow more, and the store keeps the calls made (S19.4.1)."""
    monkeypatch.setattr(PROVIDERS["cboe"], "limits", ((2, 60),))
    o = outside(
        monkeypatch,
        lambda r: (200, {"data": {"current_price": 5, "last_trade_time": "2026-10-14T15:59:59"}}),
    )
    symbols = [{"symbol": s, "class": "equity"} for s in ("A", "B", "C", "D")]
    _status, out, _ = ask(ready, courier, {"source": "cboe", "want": "quote", "symbols": symbols})
    until = (NOW + dt.timedelta(seconds=60)).isoformat()
    assert [a["outcome"] for a in out["answers"]] == ["ok", "ok", "limited", "limited"]
    assert out["answers"][2]["until"] == until == out["answers"][3]["until"]
    assert len(o.asked) == 2
    # A restart keeps to them: the calls made are in the store.
    courier.store.lock()
    again = store.Store(courier.store.path)
    with pytest.raises(store.Missing):
        again.take("cboe", ((2, 60),), NOW.timestamp())  # locked, as at every start
    again.unlock(ready.store_key)
    assert again.take("cboe", ((2, 60),), NOW.timestamp() + 1) == NOW.timestamp() + 60
    again.lock()


def test_the_store_counts_each_window_and_frees_the_oldest_call_first(tmp_path):
    import os

    s = store.Store(tmp_path / "store.db")
    s.unlock(os.urandom(32), make=True)
    limits = ((2, 10), (3, 100))
    assert s.take("p", (), 0) is None  # no limits: never held
    assert s.take("p", limits, 0) is None and s.take("p", limits, 1) is None
    assert s.take("p", limits, 2) == 10  # the first call leaves the 10 seconds' window at 10
    assert s.take("p", limits, 10) is None
    assert s.take("p", limits, 11) == 100  # the 100 seconds' window is full: three calls
    assert s.take("other", limits, 11) is None  # each provider its own
    assert s.take("p", limits, 200) is None  # long gone
    rows = s._c().execute("SELECT count(*) FROM ProviderCall WHERE provider = 'p'").fetchone()
    assert rows[0] == 1  # what no window still holds is dropped
    s.delete()


def test_what_the_jobs_time_does_not_reach_is_answered_as_not_asked(courier, ready, monkeypatch):
    times = iter([0.0, 0.0, 100.0, 100.0])
    monkeypatch.setattr(job, "time", SimpleNamespace(monotonic=lambda: next(times)))
    outside(monkeypatch, lambda r: (200, {"price": "5", "time": "2026-10-14T21:59:01Z"}))
    symbols = [{"symbol": s, "class": "crypto"} for s in ("btc", "eth", "sol")]
    body = {"source": "coinbase", "want": "quote", "symbols": symbols}
    _status, out, _ = ask(ready, courier, body)
    assert [a["outcome"] for a in out["answers"]] == ["ok", "unasked", "unasked"]


def test_an_answer_too_large_or_from_elsewhere_fails_and_is_never_read(courier, ready, monkeypatch):
    outside(monkeypatch, lambda r: (200, b"[" + b"1," * (11 * 1024 * 1024) + b"1]"))
    _status, out, _ = ask(
        ready,
        courier,
        {"source": "coinbase", "want": "quote", "symbols": [{"symbol": "btc", "class": "crypto"}]},
    )
    assert out["answers"][0]["outcome"] == "failed"
    assert (out["answers"][0]["code"], out["answers"][0]["values"]) == (
        "source-unreached",
        {"source": "Coinbase", "kind": "TooLarge"},
    )


def test_each_provider_reaches_its_own_hosts_alone(courier, ready, monkeypatch):
    """S19.1.2: a provider that asked another host than it declares is refused by the guard."""
    monkeypatch.setattr("moolakata_courier.providers.coinbase.EXCHANGE", "https://elsewhere.test")
    outside(monkeypatch, lambda r: (200, {"price": "5", "time": "2026-10-14T21:59:01Z"}))
    _status, out, _ = ask(
        ready,
        courier,
        {"source": "coinbase", "want": "quote", "symbols": [{"symbol": "btc", "class": "crypto"}]},
    )
    assert (out["answers"][0]["code"], out["answers"][0]["values"]) == (
        "source-unreached",
        {"source": "Coinbase", "kind": "Refused"},
    )
    assert job._hosts({"source": "coinbase"}) == {"api.exchange.coinbase.com"}
    assert job._hosts({"source": "nowhere"}) == frozenset()
    for name, p in PROVIDERS.items():
        assert job._hosts({"source": name}) == set(p.hosts)


def test_dev_modes_courier_answers_from_canned_feeds_calling_nothing_and_needing_no_key(
    courier, ready, monkeypatch
):
    o = outside(monkeypatch, lambda r: (500, {}))
    courier.canned = True
    body = {
        "source": "tiingo",
        "want": "closes",
        "symbols": [
            {"symbol": "VTI", "class": "etf", "from": "2026-10-09", "to": "2026-10-14"},
            {
                "symbol": "O:VTI261120C00300000",
                "class": "option",
                "from": "2026-10-09",
                "to": "2026-10-09",
            },
        ],
    }
    status, out, _ = ask(ready, courier, body)
    assert status == 200 and o.asked == []
    vti = out["answers"][0]
    # Market days before today: Friday, Monday and Tuesday; today's close comes tomorrow.
    assert [p["time"] for p in vti["prices"]] == ["2026-10-09", "2026-10-12", "2026-10-13"]
    assert vti["prices"][0]["price"] == str(canned_feeds.walk("VTI", dt.date(2026, 10, 9)))
    # Tiingo serves no options: the canned feeds keep to each source's classes.
    assert out["answers"][1]["outcome"] == "not-listed"
    body = {
        "source": "cboe",
        "want": "closes",
        "symbols": [
            {
                "symbol": "O:VTI261120C00300000",
                "class": "option",
                "from": "2026-10-09",
                "to": "2026-10-09",
            }
        ],
    }
    opt = ask(ready, courier, body)[1]["answers"][0]["prices"][0]["price"]
    assert opt == str(
        (canned_feeds.walk("O:VTI261120C00300000", dt.date(2026, 10, 9)) / 60).quantize(
            canned_feeds.Decimal("0.01")
        )
    )
    quote = {
        "source": "coinbase",
        "want": "quote",
        "symbols": [{"symbol": "BTC", "class": "crypto"}, {"symbol": "X", "class": "option"}],
    }
    btc, x = ask(ready, courier, quote)[1]["answers"]
    assert btc["outcome"] == "ok" and btc["prices"][0]["time"] == NOW.isoformat()
    assert x["outcome"] == "not-listed"
    fund = {"source": "cboe", "want": "quote", "symbols": [{"symbol": "O:X", "class": "option"}]}
    assert ask(ready, courier, fund)[1]["answers"][0]["outcome"] == "no-close"
    coins = {
        "source": "coinbase",
        "want": "closes",
        "symbols": [{"symbol": "BTC", "class": "crypto", "from": "2026-10-13", "to": "2026-10-14"}],
    }
    days = [p["time"] for p in ask(ready, courier, coins)[1]["answers"][0]["prices"]]
    assert days == ["2026-10-13", "2026-10-14"]  # a coin trades every day, today's too


def test_the_canned_feeds_are_the_servers_stub_walks():
    from moolakata.prices import stub

    for symbol in ("VTI", "XAU", "BTC", "O:VTI261120C00300000"):
        for day in (dt.date(2020, 1, 1), dt.date(2026, 10, 13)):
            assert canned_feeds.walk(symbol, day) == stub.walk(symbol, day)


def test_the_servers_declarations_are_couriers_providers():
    """S4.2.1: the server knows each source by what it declares, and Courier's provider declares
    the same: its classes, hosts, key and quote delay."""
    from moolakata.prices import SOURCES

    fetched = {name for name, cls in SOURCES.items() if cls.courier}
    assert fetched == set(PROVIDERS)
    for name, p in PROVIDERS.items():
        cls = SOURCES[name]
        assert (cls.label, cls.classes, cls.hosts, cls.needs_key, cls.quote_delay) == (
            p.label,
            p.classes,
            p.hosts,
            p.needs_key,
            p.quote_delay,
        ), name
        if p.needs_key:
            assert (cls.setting(), cls.key_host()) == (p.setting(), p.key_host())


# The browser's and Courier's shared test vector (S19.6.2): a fixed sealing key, and a box the
# browser's own sealing code (web/ui/app/sealed.js) sealed to it; web/ui/tests/sealed.test.js
# opens one Courier's side sealed, so the two are held to the same box.
VECTOR_PRIVATE = "AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA"
BROWSER_BOX = (
    "T44fR_q0I3x6vBRxqisLWJc_OwMjo1ndNQByPVd5s1ypO8CO_cNS7Cj-H-oQhTXqN1JXzyxWP071kN2VN8sr3R7a2Y"
    "xDcoL2TJa98rvkJ_rEOSiYaRnw8aOcuhL6OOdEg66STOt-HmYEhkfGo5li-zgp-pZXmzcr4Q5H8JV5bioztVpdaOz"
    "Nsxo_mBZy-aGwuopIfYZ5lYj_VArXhmvwwPeu90vgkeeRuQK4p1teKc5Kephjhg"
)


def test_a_box_the_browser_sealed_opens_in_courier_for_its_setting_alone():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from moolakata_courier import keys
    from moolakata_courier.sealed import open_box

    sealing = X25519PrivateKey.from_private_bytes(keys.unb64(VECTOR_PRIVATE))
    assert open_box(BROWSER_BOX, sealing, "priceKey:tiingo") == {
        "setting": "priceKey:tiingo",
        "host": "api.tiingo.com",
        "value": "k-from-the-browser",
        "sealedAt": "2026-12-28T06:55:00+00:00",
    }
    with pytest.raises(ValueError):
        open_box(BROWSER_BOX, sealing, "priceKey:massive")
