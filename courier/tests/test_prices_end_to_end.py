"""Prices through a real Courier from a real MoolaKata (requirements S19.7.1, S19.6.2, S4.4): a
source's key sealed as the browser seals it, filed by Courier bound to its host and sent there
alone; the daily refresh and the Watchlist's quotes asked of Courier and stored once checked;
dev mode's canned feeds; and with no Courier confirmed, nothing asked."""

import datetime as dt
import json

import httpx
import pytest
from calling import seal
from moolakata_courier import egress
from moolakata_courier.providers import canned
from sqlalchemy import select
from test_end_to_end import at

from moolakata import ids
from moolakata.courier import manage
from moolakata.ids import SYSTEM
from moolakata.prices import quotes
from moolakata.prices import refresh as pricing
from moolakata.prices.base import SourceError
from moolakata.store.entities.prices import Price, PriceSource, Quote, WatchedInstrument
from moolakata.store.repos import ledger as repo


@pytest.fixture
def confirmed_pairing(server, admin_client, courier, listening):
    """Paired from Settings' code and confirmed, as an admin leaves it: Settings › Courier."""
    shown = courier.pair(admin_client.post("/ui/api/settings/courier/pairings").json()["code"])
    at(server, listening.port)
    manage.check(server)
    assert admin_client.get("/ui/api/settings/courier").json()["fingerprint"] == shown
    r = admin_client.post("/ui/api/settings/courier/confirm")
    assert r.status_code == 200, r.text
    return r.json()


def source(server, name: str, classes: dict) -> str:
    with server.db.tx(unscoped="test") as s:
        row = PriceSource(id=ids.new_id("Src"), name=name, enabled=True,
                          preference=json.dumps(classes), createdById=SYSTEM)  # fmt: skip
        s.add(row)
        return row.id


def watched(server, symbol: str, cls: str) -> str:
    from server_conftest import make_user

    user = make_user(server, f"w{symbol.lower()}")
    with server.db.tx(unscoped="test") as s:
        inst = repo.instrument(s, symbol, None, cls)
        s.add(WatchedInstrument(userId=user.id, instrumentId=inst.id))
        return inst.id


def closes(server, instrument_id: str) -> dict:
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Price).where(Price.instrumentId == instrument_id))
        return {p.date: (p.close, p.source) for p in rows}


def test_a_key_sealed_in_settings_reaches_its_host_alone_and_the_refresh_stores_what_comes_back(
    server,
    admin_client,
    courier,
    listening,
    confirmed_pairing,
    monkeypatch,
):
    tiingo = source(server, "tiingo", {"etf": 1})
    vti = watched(server, "VTI", "etf")
    sealing = confirmed_pairing["sealingKey"]
    from moolakata_courier import keys

    sealed_at = "2026-12-27T21:00:00+00:00"
    box = seal(keys.unb64(sealing), "priceKey:tiingo", "api.tiingo.com", "k-tiingo-1", sealed_at)
    r = admin_client.post(
        "/ui/api/settings/courier/credentials/priceKey:tiingo",
        json={"box": box, "host": "api.tiingo.com", "sealedAt": sealed_at},
    )
    assert r.status_code == 200, r.text
    manage.check(server)
    assert courier.store.credential("priceKey:tiingo").host == "api.tiingo.com"
    view = admin_client.get("/ui/api/price-sources").json()
    [row] = [x for x in view["sources"] if x["id"] == tiingo]
    assert row["key"]["setAt"] and row["key"]["waiting"] is False and "k-tiingo-1" not in str(view)
    yesterday = (dt.datetime.now(dt.UTC) - dt.timedelta(days=1)).date()
    asked = []

    def outside(guard, hosts, typed):
        def handle(request: httpx.Request) -> httpx.Response:
            asked.append(request)
            egress.Guard(lambda h: ["93.184.216.34"], own=()).check(request.url.host, hosts)
            body = [{"date": f"{yesterday.isoformat()}T00:00:00.000Z", "close": 301.5},
                    {"date": "1999-01-01T00:00:00.000Z", "close": 1}]  # fmt: skip
            return httpx.Response(200, content=json.dumps(body).encode())

        return httpx.MockTransport(handle)

    monkeypatch.setattr(egress, "network", outside)
    # A close outside what was asked fails the symbol's answer: nothing is stored.
    with pytest.raises(SourceError, match="fails the server's checks"):
        pricing.refresh(server)
    assert closes(server, vti) == {}
    with server.db.read(unscoped="test") as s:
        assert s.get(PriceSource, tiingo).lastError == "an answer that fails the server's checks"

    def honest(guard, hosts, typed):
        def handle(request: httpx.Request) -> httpx.Response:
            asked.append(request)
            body = [{"date": f"{yesterday.isoformat()}T00:00:00.000Z", "close": 301.5}]
            return httpx.Response(200, content=json.dumps(body).encode())

        return httpx.MockTransport(handle)

    monkeypatch.setattr(egress, "network", honest)
    assert pricing.refresh(server)["stored"] == 1
    assert closes(server, vti) == {yesterday: (pricing.Decimal("301.5"), "tiingo")}
    assert {r.url.host for r in asked} == {"api.tiingo.com"}
    assert all(r.headers["authorization"] == "Token k-tiingo-1" for r in asked)
    # Courier's status names the job's last call (S19.8).
    manage.check(server)
    jobs = admin_client.get("/ui/api/settings/courier").json()
    assert [j["name"] for j in jobs["jobs"]] == ["prices"]
    assert {h["host"] for h in jobs["hosts"]} == {"api.tiingo.com"}


def test_dev_modes_courier_prices_and_quotes_from_its_canned_feeds(
    server,
    admin_client,
    courier,
    listening,
    confirmed_pairing,
):
    courier.canned = True
    source(server, "cboe", {"etf": 1})
    source(server, "coinbase", {"crypto": 1})
    vti, btc = watched(server, "VTI", "etf"), watched(server, "BTC", "crypto")
    assert pricing.refresh(server)["stored"] > 100  # a year of each
    got = closes(server, vti)
    day = max(got)
    assert got[day] == (canned.walk("VTI", day), "cboe")
    assert closes(server, btc)[day][1] == "coinbase"
    assert quotes.refresh(server)["quoted"] >= 1  # the coin, at any hour
    with server.db.read(unscoped="test") as s:
        q = s.scalars(select(Quote).where(Quote.instrumentId == btc)).one()
        assert q.source == "coinbase" and q.delayMinutes == 0


def test_with_courier_unpaired_no_source_it_fetches_is_asked(
    server,
    admin_client,
    courier,
    listening,
    confirmed_pairing,
):
    courier.canned = True
    cboe = source(server, "cboe", {"etf": 1})
    watched(server, "VTI", "etf")
    admin_client.post("/ui/api/settings/courier/unpair")
    assert pricing.refresh(server)["stored"] == 0
    with server.db.read(unscoped="test") as s:
        assert s.get(PriceSource, cboe).lastRunAt is None
    assert admin_client.get("/ui/api/price-sources").json()["courier"] == "none"
