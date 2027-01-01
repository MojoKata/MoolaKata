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

from moolakata import ids, words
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
        row = s.get(PriceSource, tiingo)
        assert (row.lastErrorCode, row.lastErrorValues) == ("said-price-fails-check", "{}")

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


def _set_key(server, admin_client, confirmed_pairing, value: str, minute: int = 0):
    """A key sealed for Tiingo's host as a browser seals it, skipping the browser's own check of
    its shape, and posted as the Set Key dialog posts it: the route's answer."""
    from moolakata_courier import keys

    sealed_at = f"2026-12-27T21:{minute:02}:00+00:00"
    sealing = keys.unb64(confirmed_pairing["sealingKey"])
    box = seal(sealing, "priceKey:tiingo", "api.tiingo.com", value, sealed_at)
    return admin_client.post(
        "/ui/api/settings/courier/credentials/priceKey:tiingo",
        json={"box": box, "host": "api.tiingo.com", "sealedAt": sealed_at},
    )


def _key_row(admin_client, source_id: str) -> dict:
    view = admin_client.get("/ui/api/price-sources").json()
    return next(x for x in view["sources"] if x["id"] == source_id)["key"]


@pytest.mark.parametrize(
    "value", ["k-12345", "k" * 201, "k-123 456", "k-123\t456", "k-1234\u00a05"]
)
def test_a_key_courier_finds_not_in_a_keys_shape_is_refused_at_the_dialogs_field(
    server, admin_client, courier, listening, confirmed_pairing, value
):
    """S4.2.3, S19.6.2: Courier checks a source's key as the browser does when it opens the box
    (8 to 200 characters, no spaces of any kind), and the Set Key dialog's Save is refused at
    its field, in the browser's words, with its own code; the box ends, and nothing is filed."""
    tiingo = source(server, "tiingo", {"etf": 1})
    r = _set_key(server, admin_client, confirmed_pairing, value)
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["field"], error["code"], error["message"]) == (
        "apiKey",
        "price-key-invalid",
        words.text("price-key-invalid"),
    )
    assert courier.store.credential("priceKey:tiingo") is None
    key = _key_row(admin_client, tiingo)
    assert (key["waiting"], key["problem"], key["setAt"]) == (False, "price-key-invalid", None)


@pytest.mark.parametrize("value", ["k" * 8, "k" * 200, "Kz-9_/+=.:~" * 3])
def test_a_key_in_a_keys_shape_is_filed_at_the_save_itself(
    server, admin_client, courier, listening, confirmed_pairing, value
):
    """S19.6.2: an unlocked Courier is handed the box in the save's own request, at either end
    of a key's length and with any printable characters but a space."""
    tiingo = source(server, "tiingo", {"etf": 1})
    assert _set_key(server, admin_client, confirmed_pairing, value).status_code == 200
    assert courier.store.credential("priceKey:tiingo").value == value
    key = _key_row(admin_client, tiingo)
    assert key["setAt"] and key["waiting"] is False and key["problem"] is None


def _remove_source(server, admin_client, source_id: str):
    from edits import remove

    with server.db.read(unscoped="test") as s:
        version = s.get(PriceSource, source_id).version
    r = remove(admin_client, "Src", {"id": source_id, "version": version})
    assert r.status_code == 200, r.text


def test_removing_a_source_has_courier_forget_its_key_in_the_same_request(
    server, admin_client, courier, listening, confirmed_pairing
):
    """S19.6.3: a source removed takes its key with it: Courier is told to forget its copy once
    the save commits, not at its next status check."""
    tiingo = source(server, "tiingo", {"etf": 1})
    assert _set_key(server, admin_client, confirmed_pairing, "k-tiingo-1").status_code == 200
    assert courier.store.credential("priceKey:tiingo") is not None
    _remove_source(server, admin_client, tiingo)
    assert courier.store.credential("priceKey:tiingo") is None


def test_a_source_removed_while_courier_is_away_has_its_key_forgotten_at_the_next_check(
    server, admin_client, courier, listening, confirmed_pairing, monkeypatch
):
    """S19.6.3: Courier out of reach at the removal keeps the key until the minute's status
    check, which finds no source naming its host and has Courier forget it."""
    from moolakata.courier import client
    from moolakata.courier.client import CourierError

    tiingo = source(server, "tiingo", {"etf": 1})
    assert _set_key(server, admin_client, confirmed_pairing, "k-tiingo-1").status_code == 200
    reach = client.call

    def away(*a, **k):
        raise CourierError("unreachable", "Courier did not answer.")

    monkeypatch.setattr(client, "call", away)
    _remove_source(server, admin_client, tiingo)
    assert courier.store.credential("priceKey:tiingo") is not None
    monkeypatch.setattr(client, "call", reach)
    manage.check(server)
    assert courier.store.credential("priceKey:tiingo") is None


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
