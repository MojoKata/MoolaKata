"""Keeping wallets current (requirements S1.6.2): which source a read asks, through Courier, a
Bitcoin node's watch-only wallet, the rounds a read extends the gap by, and how the hourly read
stops or fails."""

import datetime as dt
import threading
import types
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import edit, remove, saved, wallet
from sqlalchemy import select
from test_accounts import new_account

from moolakata import clock, ids, settings
from moolakata.bitcoin import sources, sync
from moolakata.ids import SYSTEM
from moolakata.prices import refresh
from moolakata.store.entities.accounts import Account, Instrument, Transaction
from moolakata.store.entities.prices import Price, TypedPrice
from moolakata.store.repos import ledger as repo

# Every read goes through a paired Courier (S19.7.2); the tests here stand in for its answers.
pytestmark = pytest.mark.usefixtures("courier_ready")
ZPUB = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868Rv"
    "UUkgDKf31mGDtKsAYz2oz2AGutZYs"
)
FIRST = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"  # receive 0
LONE = "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2"  # an address typed alone
T1 = dt.datetime(2026, 3, 2, 15, tzinfo=dt.UTC)


def deep(*args, **fields) -> sources.Tx:
    """A transaction as a read reports it 6 blocks deep: one a read records (S1.6.2.6)."""
    return sources.Tx(*args, **fields, confirmations=sync.CONFIRMATIONS)


def _source(server, kind: str) -> None:
    with server.db.tx(unscoped="test: Settings › Bitcoin saved") as s:
        settings.put(s, "bitcoinSource", kind, SYSTEM)


@pytest.fixture
def jane(server):
    _source(server, "esplora")
    make_user(server, "jane")
    return sign_in(server, "jane")


def _wallet(c, text: str = ZPUB, gap: int | None = None) -> str:
    w = new_account(c, name="Cold storage", type="crypto-wallet")
    saved(wallet(c, w["id"], text, gap))
    return w["id"]


def test_the_stub_is_dev_modes_and_any_other_source_is_read_through_courier(server):
    _source(server, "stub")
    with server.db.read(unscoped="test") as s, pytest.raises(sources.SourceError) as e:
        sync.source(server, s)
    # The wallet shows a read's failure in its own words (S1.6.2.5).
    assert e.value.code == "state.bitcoin-stub"
    _source(server, "esplora")
    with server.db.read(unscoped="test") as s:
        src = sync.source(server, s)
    assert isinstance(src, sources.CourierSource) and src.cfg.kind == "esplora"


def _node_settings(server) -> None:
    """Settings › Bitcoin naming a node and its RPC user; its password is Courier's (S16.7)."""
    with server.db.tx(unscoped="test: Settings › Bitcoin saved") as s:
        for key, value in {
            "bitcoinSource": "bitcoinNode",
            "bitcoinNodeHost": "192.168.1.20",
            "bitcoinNodePort": 8332,
            "bitcoinNodeTls": False,
            "bitcoinRpcUser": "rpc-user",
        }.items():
            settings.put(s, key, value, SYSTEM)


def test_a_node_is_asked_with_every_setting_and_never_a_password(server):
    _node_settings(server)
    with server.db.read(unscoped="test") as s:
        cfg = sync.config(s)
    assert cfg == sources.Config(
        kind="bitcoinNode", host="192.168.1.20", port=8332, tls=False, rpcUser="rpc-user"
    )
    assert cfg.body("moolakata-0123456789abcdef") == {
        "kind": "bitcoinNode",
        "host": "192.168.1.20",
        "port": 8332,
        "tls": False,
        "user": "rpc-user",
        "wallet": "moolakata-0123456789abcdef",
    }


def test_the_source_is_courier_s_to_reach_once_settings_bitcoin_is_saved(server, jane):
    """Courier's hosts name the node once Settings › Bitcoin is saved (S19.9); the server's own
    guard never opens it (S13.5)."""
    _node_settings(server)

    def named():
        with server.db.read(unscoped="test") as s:
            return sync.hosts(s)

    assert named() == (["192.168.1.20"], ["192.168.1.20"])
    _wallet(jane)
    assert "192.168.1.20" not in server.guard.snapshot()[0]
    with server.db.tx(unscoped="test") as s:
        s.delete(settings.row_of(s, "bitcoinSource"))
    assert named() == ([], [])


def test_no_wallet_is_read_now_until_settings_bitcoin_is_saved(server, jane):
    w = _wallet(jane)
    with server.db.tx(unscoped="test") as s:
        s.delete(settings.row_of(s, "bitcoinSource"))
    with pytest.raises(sources.SourceError) as e:
        sync.sync_account(server, w)
    # A read's failure is shown by its code, in its own words (S1.6.2.5).
    assert (e.value.code, e.value.values) == ("reason.bitcoin-unset", {})


def test_no_wallet_is_read_now_until_courier_is_paired_and_confirmed(server, jane, monkeypatch):
    w = _wallet(jane)
    monkeypatch.setattr(sync, "courier_ready", lambda s: False)
    with pytest.raises(sources.WaitsForCourier):
        sync.sync_account(server, w)


def test_a_bitcoin_node_is_sent_the_wallets_addresses_and_never_its_keys(server, jane, monkeypatch):
    """S1.6.2.3, S19.7.2: the account's own node wallet is named, and only addresses are
    sent: a key's derived ones and one typed alone, never the extended public key."""
    _node_settings(server)
    w = _wallet(jane, f"{ZPUB}\n{LONE}")
    calls = []

    def call(self, body, read_seconds=None):
        calls.append(body)
        return {"height": 919_402, "addresses": {}, "transactions": {}}

    monkeypatch.setattr(sources.CourierSource, "_call", call)
    assert sync.sync_account(server, w).made == 0
    with server.db.read(unscoped="test") as s:
        name = s.get(Account, w).bitcoinNodeWallet
    assert {c["source"]["wallet"] for c in calls} == {name}, "the wallet's name kept with it"
    sent = [a for c in calls for a in c["addresses"]]
    assert FIRST in sent and LONE in sent and len(sent) == len(set(sent)) == 41
    assert "zpub" not in str(calls) and "password" not in str(calls)


def test_a_bitcoin_node_reads_nothing_for_a_wallet_never_given_keys(server, jane, monkeypatch):
    _node_settings(server)
    w = new_account(jane, name="Empty", type="crypto-wallet")["id"]
    monkeypatch.setattr(
        sources.CourierSource, "_call", lambda self, body, *a: pytest.fail("called")
    )
    assert sync.sync_account(server, w).made == 0


class Growing:
    """An explorer that finds the last address asked for used, every time: the wallet's gap
    never closes."""

    def __init__(self):
        self.asked = 0

    def history(self, addresses):
        self.asked += 1
        return [sources.Tx(f"{self.asked:064x}", None, 1, 0, {addresses[-1]})]


def test_a_read_extends_the_gap_at_most_ten_rounds(server, jane, monkeypatch):
    w = _wallet(jane, gap=1)  # one address more a round, so the rounds are quick
    src = Growing()
    monkeypatch.setattr(sync, "source", lambda srv, s, a=None: src)
    assert sync.sync_account(server, w).made == 0, "nothing confirmed"
    assert src.asked == sync.ROUNDS


def test_the_hourly_read_stops_when_the_server_does(server, jane, monkeypatch):
    _wallet(jane)
    read = []
    monkeypatch.setattr(sync, "sync_account", lambda srv, a: read.append(a))
    stop = threading.Event()
    stop.set()
    assert sync.sync_all(server, types.SimpleNamespace(stop=stop)) is None
    assert read == []


def test_a_changed_node_certificate_is_kept_for_an_admin_and_reported(server, jane, monkeypatch):
    _wallet(jane)
    sha = "ab" * 32

    def changed(srv, account_id):
        raise sources.CertificateChanged(sha)

    monkeypatch.setattr(sync, "sync_account", changed)
    with pytest.raises(sources.SourceError) as e:
        sync.sync_all(server)
    assert e.value.code == "state.bitcoin-certificate-changed"
    with server.db.read(unscoped="test") as s:
        assert settings.get(s, "bitcoinNodeCertOffered") == sha


class Asked:
    """An explorer that finds nothing, keeping the addresses each read asked for; `fails`
    raises for a read that asks for one of its addresses, or, as `None`, for every read."""

    def __init__(
        self, fails: frozenset[str] | set[str] | None = frozenset(), error=None, then=None
    ):
        self.asked: list[list[str]] = []
        self.fails, self.error, self.then = fails, error, then

    def history(self, addresses):
        self.asked.append(sorted(addresses))
        if self.fails is None or self.fails & set(addresses):
            if self.then is not None:
                self.then()
            raise self.error
        return []


def test_the_hourly_read_reads_each_live_open_wallet_and_nothing_else(server, jane, monkeypatch):
    """Every wallet is read hourly (S1.6.2), but not one deleted or closed, and no account of
    another type."""
    _wallet(jane, LONE)
    gone = _wallet(jane, FIRST)
    record = jane.get(f"/ui/api/accounts/{gone}").json()
    assert remove(jane, "Acct", record, confirm=True).status_code == 200
    closed = _wallet(jane, gap=1)
    path = f"/ui/api/accounts/{closed}"
    assert edit(jane, "Acct", path, closedOn=clock.today().isoformat()).status_code == 200
    new_account(jane)  # a checking account
    src = Asked()
    monkeypatch.setattr(sync, "source", lambda srv, s, a=None: src)
    assert sync.sync_all(server) is None
    assert src.asked == [[LONE]]


def test_one_wallets_failure_is_reported_once_the_others_are_read(server, jane, monkeypatch):
    """One wallet's failure is its own: the others are still read, and the hourly task then
    fails in words that send an admin to the server's log (S1.6.2.5)."""
    _wallet(jane, LONE)
    _wallet(jane, FIRST)
    src = Asked({LONE}, RuntimeError("the explorer answered nonsense"))
    monkeypatch.setattr(sync, "source", lambda srv, s, a=None: src)
    with pytest.raises(sources.SourceError) as e:
        sync.sync_all(server)
    assert (e.value.code, e.value.values) == ("reason.bitcoin-wallet-unread", {})
    assert sorted(src.asked) == [[LONE], [FIRST]]


def test_a_failure_before_the_server_stops_is_still_reported(server, jane, monkeypatch):
    """The server stopping ends the hourly read, but a wallet that failed before it is still
    reported."""
    _wallet(jane, LONE)
    _wallet(jane, FIRST)
    stop = threading.Event()
    src = Asked(
        None,
        sources.SourceError("entry.words", words="the explorer could not be reached"),
        stop.set,
    )
    monkeypatch.setattr(sync, "source", lambda srv, s, a=None: src)
    with pytest.raises(sources.SourceError) as e:
        sync.sync_all(server, types.SimpleNamespace(stop=stop))
    assert (e.value.code, e.value.values) == (
        "entry.words",
        {"words": "the explorer could not be reached"},
    )
    assert len(src.asked) == 1, "the second wallet is not read once the server stops"


def test_a_fee_valued_later_moves_its_own_wallets_cash_only(server, jane):
    """Two of the owner's wallets both spend in one transaction: each fee is valued on its own
    wallet once bitcoin has a price (S1.6.2.6), its cash beside it."""
    from moolakata.prices import refresh

    refresh.install()
    one = new_account(jane, name="One", type="crypto-wallet")["id"]
    two = new_account(jane, name="Two", type="crypto-wallet")["id"]
    with server.db.tx(unscoped="test: a read, before a price") as s:
        sync.record(s, one, [deep("f" * 64, T1, -11_000, 1_000)])
        sync.record(s, two, [deep("f" * 64, T1, -2_000, 2_000)])
    with server.db.tx(unscoped="test: a price, and the next read") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(Price(instrumentId=btc.id, date=T1.date(), close=D("100000"), source="test"))
        s.flush()
        sync.revalue_fees(s, two)
        sync.revalue_fees(s, one)
    with server.db.read(unscoped="test") as s:
        cash = {t.accountId: t.amount for t in s.scalars(
            select(Transaction).where(Transaction.kind == "fee"))}  # fmt: skip
    assert cash == {one: D("-1.00"), two: D("-2.00")}


class Explorer:
    """An explorer whose answer is the same whatever is asked."""

    def __init__(self, *txs: sources.Tx):
        self.txs = list(txs)

    def history(self, addresses):
        return self.txs


def test_each_address_counts_the_transactions_that_touched_it(server, jane, monkeypatch):
    """An address's count is of the read's transactions that touched it, each once; one none
    touched counts none (S1.6.2)."""
    w = _wallet(jane)
    view = jane.get(f"/ui/api/accounts/{w}/wallet").json()
    second = next(r["address"] for r in view["addresses"] if (r["chain"], r["index"]) == (0, 1))
    both = sources.Tx("a" * 64, None, 70_000, 0, {FIRST, second})
    monkeypatch.setattr(
        sync,
        "source",
        lambda srv, s, a=None: Explorer(both, sources.Tx("b" * 64, None, 1, 0, {FIRST})),
    )
    assert sync.sync_account(server, w).made == 0, "nothing confirmed"
    counts = {
        r["address"]: r["txCount"]
        for r in jane.get(f"/ui/api/accounts/{w}/wallet").json()["addresses"]
    }
    assert len(counts) > 2
    assert counts == {**dict.fromkeys(counts, 0), FIRST: 2, second: 1}


def test_a_read_proposes_the_coins_moved_between_the_owners_wallets(server, jane, monkeypatch):
    """S1.7.1: coins that left one of the owner's wallets and arrived in another are proposed
    as a pair once the second is read."""
    hot = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    cold = _wallet(jane)
    with server.db.tx(unscoped="test: the hot wallet read") as s:
        sync.record(s, hot, [deep("a" * 64, T1, -(10_000_000 + 1_000), 1_000, {LONE})])
    monkeypatch.setattr(
        sync, "source", lambda srv, s, a=None: Explorer(deep("a" * 64, T1, 10_000_000, 0, {FIRST}))
    )
    assert sync.sync_account(server, cold).made == 1
    [pair] = jane.get("/ui/api/transfers/bitcoin").json()["items"]
    assert (pair["fromAccount"], pair["toAccount"], pair["sats"]) == (
        "Hot wallet",
        "Cold storage",
        10_000_000,
    )


@pytest.mark.parametrize(
    ("priced", "confirmed", "asked"),
    [
        (None, T1, ["prices"]),  # the first coins held, and no price yet
        (("BTC", "Bitcoin", "crypto"), T1, []),  # bitcoin has its price already
        (None, None, []),  # nothing recorded: no coins to price
        (("ETH", "Ethereum", "crypto"), T1, ["prices"]),  # another coin's price isn't bitcoin's
        # A fund listed as BTC isn't the coin: a coin and a share may share a ticker (S2.1).
        (("BTC", "Grayscale Bitcoin Mini Trust", "etf"), T1, ["prices"]),
    ],
)
def test_the_first_coins_recorded_ask_for_bitcoins_price_history(
    server, jane, monkeypatch, priced, confirmed, asked
):
    """S4.4: a read that records coins while bitcoin has no stored price yet runs the price
    task now, rather than leaving the coins unvalued until its daily run."""
    w = _wallet(jane)
    if priced is not None:
        with server.db.tx(unscoped="test: a price stored") as s:
            inst = repo.instrument(s, *priced)
            s.add(Price(instrumentId=inst.id, date=T1.date(), close=D("100000"), source="test"))
    ran = []
    monkeypatch.setattr(server.tasks, "run_now", lambda name, *a: ran.append(name) or True)
    monkeypatch.setattr(
        sync,
        "source",
        lambda srv, s, a=None: Explorer(deep("a" * 64, confirmed, 50_000, 0, {FIRST})),
    )
    assert sync.sync_account(server, w).made == (0 if confirmed is None else 1)
    assert ran == asked


def test_the_first_coins_ask_for_a_refresh_though_a_price_was_typed_and_it_stays(
    server, jane, monkeypatch
):
    """S4.4, S4.10: a price the owner typed is no stored close, so the first coins still start
    the price task; the close it stores for the typed price's day leaves the typed one as that
    day's price for its owner."""
    from moolakata import valuation

    refresh.install()  # stored closes are read, as the running server reads them
    me = jane.get("/ui/api/session").json()["user"]["id"]
    w = _wallet(jane)
    with server.db.tx(unscoped="test: a typed price") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(TypedPrice(instrumentId=btc.id, userId=me, date=T1.date(), close=D("90000")))

    def prices(name, *a):
        # The task's run: the day's close stored, as the refresh stores it.
        with server.db.tx(unscoped="test: the refresh") as s:
            s.add(Price(instrumentId=btc.id, date=T1.date(), close=D("100000"), source="test"))
        ran.append(name)
        return True

    ran: list[str] = []
    monkeypatch.setattr(server.tasks, "run_now", prices)
    monkeypatch.setattr(
        sync, "source", lambda srv, s, a=None: Explorer(deep("a" * 64, T1, 50_000, 0, {FIRST}))
    )
    assert sync.sync_account(server, w).made == 1
    assert ran == ["prices"]
    with server.db.read(unscoped="test") as s:
        p = valuation.prices(s, [btc.id], T1.date(), owner=me)[btc.id]
    assert (p.price, p.asOf, p.source) == (D("90000"), T1.date(), "manual")


def test_a_fee_is_valued_at_the_price_its_owner_typed(server, jane):
    """A network fee's sats are sold at the day's price for the wallet's owner (S8.19), a
    price they typed among them (S4.10)."""
    me = jane.get("/ui/api/session").json()["user"]["id"]
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    with server.db.tx(unscoped="test: a typed price, then a read") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(TypedPrice(instrumentId=btc.id, userId=me, date=T1.date(), close=D("90000")))
        s.flush()
        sync.record(s, w, [deep("f" * 64, T1, -11_000, 1_000)])
    with server.db.read(unscoped="test") as s:
        fee = {
            t.kind: (t.amount, t.price)
            for t in s.scalars(
                select(Transaction).where(
                    Transaction.accountId == w, Transaction.fitId.like("btcfee%")
                )
            )
        }
    assert fee == {"sell": (D("0.90"), D("90000")), "fee": (D("-0.90"), None)}


@pytest.mark.parametrize(
    ("sats", "typed", "value"),
    [
        (1_000, "90000", "0.90"),
        # At bitcoin's price of July 2010 a fee of 0.01 BTC is worth under half a cent.
        (1_000_000, "0.06", "0.00"),
    ],
)
def test_a_network_fee_is_a_sale_of_its_sats_beside_a_fee_of_its_cash(
    server, jane, sats, typed, value
):
    """S8.19: a fee paid in bitcoin sells its sats at the day's price for the wallet's owner
    (one they typed over an older close, S4.10), taken from the lots by the wallet's own lot
    method, beside a fee of the same amount, so the cash is unchanged; each named for the
    register and tied to the transfer that paid it."""
    refresh.install()  # stored closes value the fee, as the running server reads them
    me = jane.get("/ui/api/session").json()["user"]["id"]
    w = new_account(jane, name="Hot wallet", type="crypto-wallet", lotMethod="hifo")["id"]
    day, txid = T1.date(), "f" * 64
    with server.db.tx(unscoped="test: a close the day before, a typed price, then a read") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(
            Price(instrumentId=btc.id, date=day - dt.timedelta(1), close=D("80000"), source="test")
        )
        s.add(TypedPrice(instrumentId=btc.id, userId=me, date=day, close=D(typed)))
        s.flush()
        sync.record(s, w, [deep(txid, T1, -(10_000 + sats), sats)])
    with server.db.read(unscoped="test") as s:
        rows = {
            t.fitId: t for t in s.scalars(select(Transaction).where(Transaction.accountId == w))
        }
        fields = ("accountId", "date", "kind", "amount", "payee", "instrumentId", "quantity",
                  "price", "lotMethod", "optionTransactionId")  # fmt: skip
        fee = {
            k: tuple(getattr(t, f) for f in fields) for k, t in rows.items() if k != f"btc:{txid}"
        }
    sent, qty = rows[f"btc:{txid}"].id, D(sats) / sources.SAT
    # The wallet's sync is the server's own: System made each row (S10.1.10.1).
    assert {t.createdById for t in rows.values()} == {SYSTEM}
    assert fee == {
        f"btcfee:{txid}": (w, day, "sell", D(value), "Network fee: its sats sold",
                           btc.id, qty, D(typed), "hifo", sent),
        f"btcfeecash:{txid}": (w, day, "fee", -D(value), "Bitcoin network fee",
                               None, None, None, None, sent),
    }  # fmt: skip


def _fees(server, w) -> dict[dt.date, tuple]:
    """Each fee's sale and its cash, by day: (sale's amount, its price, the cash's amount)."""
    with server.db.read(unscoped="test") as s:
        rows = list(s.scalars(select(Transaction).where(Transaction.accountId == w)))
    cash = {t.fitId.removeprefix("btcfeecash:"): t.amount for t in rows if t.kind == "fee"}
    return {
        t.date: (t.amount, t.price, cash[t.fitId.removeprefix("btcfee:")])
        for t in rows
        if t.kind == "sell"
    }


def test_fees_waiting_are_valued_once_at_their_own_days_price(server, jane):
    """Fees recorded before bitcoin had a price wait at 0 and are each valued at their own
    day's price once it has one (S8.19, S4.10 for a price the owner typed); a day still without
    one leaves its fee waiting, whatever the days before or after it have, and a fee once
    valued keeps its value."""
    refresh.install()  # stored closes value the fee, as the running server reads them
    me = jane.get("/ui/api/session").json()["user"]["id"]
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    d1, d2, d3, later = (dt.date(2026, 3, n) for n in (2, 3, 4, 20))
    at = lambda d: dt.datetime.combine(d, dt.time(15), dt.UTC)  # noqa: E731
    with server.db.tx(unscoped="test: three reads, before a price") as s:
        for i, d in enumerate((d1, d2, d3)):
            sync.record(s, w, [deep(str(i) * 64, at(d), -11_000, 1_000)])
    waiting = (D(0), None, D(0))
    assert _fees(server, w) == dict.fromkeys((d1, d2, d3), waiting)
    with server.db.tx(unscoped="test: closes from the second day on") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        for d, close in ((d2, "100000"), (later, "120000")):
            s.add(Price(instrumentId=btc.id, date=d, close=D(close), source="test"))
        s.flush()
        sync.revalue_fees(s, w)
    valued = (D("1.00"), D("100000"), D("-1.00"))
    assert _fees(server, w) == {d1: waiting, d2: valued, d3: waiting}
    with server.db.tx(
        unscoped="test: the owner types the first day's, a close comes for the third"
    ) as s:
        s.add(TypedPrice(instrumentId=btc.id, userId=me, date=d1, close=D("90000")))
        s.add(Price(instrumentId=btc.id, date=d3, close=D("110000"), source="test"))
        s.flush()
        sync.revalue_fees(s, w)
    assert _fees(server, w) == {
        d1: (D("0.90"), D("90000"), D("-0.90")),
        d2: valued,
        d3: (D("1.10"), D("110000"), D("-1.10")),
    }


def test_a_fee_with_only_an_older_price_waits_for_its_own_days(server, jane):
    """S8.19: a fee's sats are sold at their market value that day; a price from days before
    isn't it, so the fee waits at 0, read after read, until that day's price comes, and is
    valued at it."""
    refresh.install()  # stored closes value the fee, as the running server reads them
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    paid = deep("f" * 64, T1, -11_000, 1_000)
    with server.db.tx(unscoped="test: a close the day before, then two reads") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        before = T1.date() - dt.timedelta(1)
        s.add(Price(instrumentId=btc.id, date=before, close=D("80000"), source="test"))
        s.flush()
        assert sync.record(s, w, [paid]).made == 1
        assert sync.record(s, w, [paid]).made == 0
    assert _fees(server, w) == {T1.date(): (D(0), None, D(0))}
    with server.db.tx(unscoped="test: the day's close, and the next read") as s:
        s.add(Price(instrumentId=btc.id, date=T1.date(), close=D("100000"), source="test"))
        s.flush()
        assert sync.record(s, w, [paid]).made == 0
    assert _fees(server, w) == {T1.date(): (D("1.00"), D("100000"), D("-1.00"))}


def test_a_fee_is_made_at_its_own_days_price_for_its_wallets_owner(server, jane):
    """S8.19, S4.10: a fee made with a transfer out is valued at once at bitcoin's price on the
    transfer's own day for the wallet's owner, here one they typed (no close that day, and none
    today), its cash beside it."""
    me = jane.get("/ui/api/session").json()["user"]["id"]
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    day = T1.date()
    with server.db.tx(unscoped="test: a typed price, a transfer out, its fee") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(TypedPrice(instrumentId=btc.id, userId=me, date=day, close=D("90000")))
        out = Transaction(id=ids.new_id("Txn"), accountId=w, createdById=SYSTEM, date=day,
                          kind="transfer-out", amount=D(0), instrumentId=btc.id,
                          quantity=D("0.0001"), lotMethod="fifo",
                          fitId="btc:" + "f" * 64)  # fmt: skip
        s.add(out)
        s.flush()
        sync._fee(s, s.get(Account, w), btc, out, 1_000, "f" * 64)
        s.flush()
        made = {
            t.kind: (t.amount, t.price)
            for t in s.scalars(select(Transaction).where(Transaction.fitId.like("btcfee%")))
        }
    assert made == {"sell": (D("0.90"), D("90000")), "fee": (D("-0.90"), None)}


def test_a_fee_once_valued_keeps_its_value_when_its_days_close_changes(server, jane):
    """A fee valued at its day's price is sold at it: a later correction of that day's close
    doesn't value it again (only fees waiting at 0 are valued, S8.19)."""
    refresh.install()  # stored closes value the fee, as the running server reads them
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    with server.db.tx(unscoped="test: the day's close, then a read") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        close = Price(instrumentId=btc.id, date=T1.date(), close=D("100000"), source="test")
        s.add(close)
        s.flush()
        sync.record(s, w, [deep("f" * 64, T1, -11_000, 1_000)])
    valued = {T1.date(): (D("1.00"), D("100000"), D("-1.00"))}
    assert _fees(server, w) == valued
    with server.db.tx(unscoped="test: the close corrected, and the next valuing") as s:
        s.get(Price, close.id).close = D("120000")
        s.flush()
        sync.revalue_fees(s, w)
    assert _fees(server, w) == valued


def test_a_waiting_fee_deleted_is_left_as_it_is(server, jane):
    """A fee's sale its owner deleted while it waited is not valued once bitcoin has a price,
    nor is its cash moved."""
    refresh.install()  # stored closes value the fee, as the running server reads them
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    with server.db.tx(unscoped="test: a read, before a price") as s:
        sync.record(s, w, [deep("f" * 64, T1, -11_000, 1_000)])
        sale = s.scalars(select(Transaction.id).where(Transaction.kind == "sell")).one()
    saved(remove(jane, "Txn", jane.get(f"/ui/api/transactions/{sale}").json()))
    with server.db.tx(unscoped="test: a price, and the next read") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(Price(instrumentId=btc.id, date=T1.date(), close=D("100000"), source="test"))
        s.flush()
        sync.revalue_fees(s, w)
    assert _fees(server, w) == {T1.date(): (D(0), None, D(0))}


def test_a_read_records_each_transfer_whole(server, jane):
    """S1.6.2.6: coins received are a transfer in, coins sent a transfer out taken from the lots
    by the wallet's own lot method; each at 0, its sats the quantity of bitcoin, named for the
    register, its txid in the memo with the fee its wallet paid. In a coinjoin the fee is the
    wallet's share, and a send of nothing but that share is the network fee alone."""
    w = new_account(jane, name="Hot wallet", type="crypto-wallet", lotMethod="hifo")["id"]
    got, sent, mixed = "a" * 64, "b" * 64, "c" * 64
    with server.db.tx(unscoped="test: the first read, before bitcoin is known") as s:
        sync.record(
            s,
            w,
            [
                deep(got, T1, 50_000_000, 300),  # the sender paid the fee
                deep(sent, T1, -(10_000_000 + 12_000), 12_000),
                # Others' inputs paid most of the coinjoin's fee; this wallet put in 1,500 net.
                deep(mixed, T1, -1_500, 12_000),
            ],
        )
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(
            select(Transaction).where(Transaction.accountId == w, Transaction.fitId.like("btc:%"))
        ).all()
        (btc,) = {t.instrumentId for t in rows}
        coin = s.get(Instrument, btc)
        assert (coin.symbol, coin.name, coin.instrumentClass) == ("BTC", "Bitcoin", "crypto")
        fields = ("date", "kind", "amount", "payee", "memo", "instrumentId", "quantity",
                  "lotMethod", "confirmedAt")  # fmt: skip
        recorded = {t.fitId: tuple(getattr(t, f) for f in fields) for t in rows}
    day = T1.date()
    assert recorded == {
        f"btc:{got}": (day, "transfer-in", D(0), "Received bitcoin", f"txid {got}",
                       btc, D("0.5"), None, T1),
        f"btc:{sent}": (day, "transfer-out", D(0), "Sent bitcoin",
                        f"txid {sent} · network fee 12,000 sats", btc, D("0.1"), "hifo", T1),
        f"btc:{mixed}": (day, "transfer-out", D(0), "Network fee",
                         f"txid {mixed} · network fee 1,500 sats (this wallet's share)",
                         btc, D(0), "hifo", T1),
    }  # fmt: skip


def test_a_transaction_is_recorded_six_deep_whatever_the_others_depth(server, jane):
    """S1.6.2.6, R3.11: a transaction is recorded once a read reports it 6 blocks deep; one not
    yet deep enough, or whose depth the source can't report, waits without holding back the
    others, and as block times aren't in order, one dated earlier may be the shallower."""
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]

    def tx(c: str, hours: int, depth: int | None) -> sources.Tx:
        return sources.Tx(c * 64, T1 + dt.timedelta(hours=hours), 10_000, 0, confirmations=depth)

    def read(*txs: sources.Tx) -> set[str]:
        with server.db.tx(unscoped="test: a read") as s:
            sync.record(s, w, list(txs))
            fits = s.scalars(select(Transaction.fitId).where(Transaction.accountId == w))
            return {f.removeprefix("btc:")[0] for f in fits}

    assert read(tx("a", 0, 5), tx("b", 1, 6), tx("c", 2, None), tx("d", 3, 7)) == {"b", "d"}
    assert read(tx("a", 0, 6), tx("c", 2, None)) == {"a", "b", "d"}, "its depth not known"
    assert read(tx("c", 2, 6)) == {"a", "b", "c", "d"}, "a read that reports it 6 deep"


def test_each_read_values_the_fees_that_waited(server, jane):
    """A fee recorded before bitcoin had a price is valued by the first read once it has one
    (S8.19), the same transaction read again."""
    refresh.install()  # stored closes value the fee, as the running server reads them
    w = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    paid = deep("f" * 64, T1, -11_000, 1_000)
    with server.db.tx(unscoped="test: a read, before a price") as s:
        sync.record(s, w, [paid])
    assert _fees(server, w) == {T1.date(): (D(0), None, D(0))}
    with server.db.tx(unscoped="test: a price, and the next read") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        s.add(Price(instrumentId=btc.id, date=T1.date(), close=D("100000"), source="test"))
        s.flush()
        assert sync.record(s, w, [paid]).made == 0
    assert _fees(server, w) == {T1.date(): (D("1.00"), D("100000"), D("-1.00"))}
