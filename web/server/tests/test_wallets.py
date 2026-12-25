"""Self-custody wallets (requirements S1.6.1, S1.6.3): extended public keys and addresses, the
addresses derived from a key, and keys and seed phrases refused."""

import logging

import pytest
from conftest import make_user, sign_in
from edits import edit, save_settings, saved, wallet
from test_accounts import new_account

from moolakata.bitcoin import keys
from moolakata.ids import SYSTEM

# The BIP84, BIP49 and BIP44 test wallets ("abandon abandon … about"), whose addresses are
# published with those standards.
ZPUB = (
    "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868Rv"
    "UUkgDKf31mGDtKsAYz2oz2AGutZYs"
)
YPUB = (
    "ypub6Ww3ibxVfGzLrAH1PNcjyAWenMTbbAosGNB6VvmSEgytSER9azLDWCxoJwW7Ke7icmizBMXrzBx9979Ff"
    "aHxHcrArf3zbeJJJUZPf663zsP"
)
XPUB = (
    "xpub6BosfCnifzxcFwrSzQiqu2DBVTshkCXacvNsWGYJVVhhawA7d4R5WSWGFNbi8Aw6ZRc1brxMyWMzG3DSSS"
    "SoekkudhUd9yLb6qx39T9nMdj"
)
SEED = "abandon " * 11 + "about"
WIF = "5HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTLvyTJ"
HEX = "0c28fca386c7a227600b2fe50b7cae11ec86d3bf1fbe471be89827e19d72aa1d"
XPRV = (
    "xprv9s21ZrQH143K3QTDL4LXw2F7HEK3wJUD2nW2nRk4stbPy6cq3jPPqjiChkVvvNKmPGJxWUtg6LnF5kejMR"
    "NNU3TGtRBeJgk33yuGBxrMPHi"
)


def test_keys_derive_the_published_addresses():
    z = keys.extended(ZPUB)
    assert z.address(0, 0) == "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
    assert z.address(0, 1) == "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"
    assert z.address(1, 0) == "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"
    assert keys.extended(YPUB).address(0, 0) == "37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf"
    assert keys.extended(XPUB).address(0, 0) == "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA"


def test_addresses_are_checked():
    assert keys.address_script("bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu") == "p2wpkh"
    assert keys.address_script("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy") == "p2sh"
    assert keys.address_script("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2") == "p2pkh"
    tr = "bc1p5d7rjq7g6rdk2yhzks9smlaqtedr4dekq08ge8ztwac72sfr9rusxg3297"
    assert keys.address_script(tr) == "p2tr"
    for bad, code in (
        ("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN3", "address-invalid"),  # checksum
        ("tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx", "testnet"),
        ("hello", "address-invalid"),
    ):
        with pytest.raises(keys.Refused) as e:
            keys.address_script(bad)
        assert e.value.code == code


@pytest.mark.parametrize(
    "text,what",
    [
        (SEED, "seed phrase"),
        (SEED.upper(), "seed phrase"),
        (" ".join(["zoo"] * 23 + ["wrong"]), "seed phrase"),
        (WIF, "private key (WIF)"),
        ("KwdMAjGmerYanjeui5SHS7JkmpZvVipYvB2LJGU1ZxJwYvP98617", "private key (WIF)"),
        (HEX, "private key (64 hex digits)"),
        (XPRV, "extended private key"),
        (ZPUB + "\n" + WIF, "private key (WIF)"),
        ("\n".join(f"{i}. {w}" for i, w in enumerate(SEED.split(), 1)), "seed phrase"),
        (" ".join(f"{i}) {w}" for i, w in enumerate(SEED.split(), 1)), "seed phrase"),
        (",".join(SEED.split()), "seed phrase"),
        (f"wpkh({WIF})", "private key (WIF)"),
        (f"wpkh([d34db33f/84h/0h/0h]{XPRV}/0/*)#qwer1234", "extended private key"),
        (f"tr({HEX})", "private key (64 hex digits)"),
    ],
)
def test_secrets_are_recognized(text, what):
    assert keys.secret_kind(text) == what


def test_a_bad_key_or_address_is_refused_at_the_field_in_its_own_words():
    from moolakata.errors import Problem
    from moolakata.ui import wallets

    with pytest.raises(Problem) as e:
        wallets.checked("hello", 20)
    err = e.value.errors[0]
    assert (err.field, err.code, err.message) == (
        "walletKeys",
        "address-invalid",
        "Not a bitcoin address: check it was copied whole.",
    )


def _many_addresses(n: int) -> str:
    """`n` distinct, valid addresses, one a line, made by encoding rather than derived: deriving
    a thousand from a key takes seconds, and the cap counts entries whatever made them."""
    return "\n".join(keys.segwit_encode(0, i.to_bytes(20, "big")) for i in range(n))


@pytest.mark.parametrize(
    ("text", "gap", "field", "code", "message"),
    [
        (
            lambda: "x" * 200_001,
            20,
            "walletKeys",
            "too-long",
            "At most 200,000 characters of keys and addresses.",
        ),
        (
            lambda: SEED,
            20,
            "walletKeys",
            "secret-refused",
            "Secrets are not accepted: that looks like a seed phrase. Nothing was saved. Enter an "
            "extended public key (xpub, ypub or zpub), a public descriptor or addresses instead.",
        ),
        (
            lambda: _many_addresses(1001),
            20,
            "walletKeys",
            "too-many",
            "At most 1,000 keys and addresses a wallet.",
        ),
        (
            lambda: ZPUB,
            0,
            "gapLimit",
            "gap-invalid",
            "Must be from 1 to 200 unused addresses: 20 is usual.",
        ),
        (
            lambda: ZPUB,
            201,
            "gapLimit",
            "gap-invalid",
            "Must be from 1 to 200 unused addresses: 20 is usual.",
        ),
    ],
    ids=["too-long", "secret", "too-many", "gap-0", "gap-201"],
)
def test_a_wallets_form_is_refused_at_its_field_in_its_own_words(text, gap, field, code, message):
    """S1.6.1, S1.6.3: each refusal is shown at the field that holds the problem (R3.7), in
    words the user reads; a secret's names what it looked like, never the text itself."""
    from moolakata.errors import Problem
    from moolakata.ui import wallets

    with pytest.raises(Problem) as e:
        wallets.checked(text(), gap)
    err = e.value.errors[0]
    assert (err.field, err.code, err.message) == (field, code, message)


def test_a_wallets_form_takes_each_bound_itself():
    """S1.6.1: 200,000 characters, 1,000 keys and addresses, and a gap limit of 1 or 200 are
    all taken; only past them is refused."""
    from moolakata.ui import wallets

    padded = ZPUB + " " * (wallets.MAX_TEXT - len(ZPUB))
    assert len(padded) == wallets.MAX_TEXT
    assert [e.value for e in wallets.checked(padded, 20)] == [ZPUB]
    assert len(wallets.checked(_many_addresses(wallets.MAX_ENTRIES), 20)) == wallets.MAX_ENTRIES
    assert len(wallets.checked(ZPUB, 1)) == len(wallets.checked(ZPUB, 200)) == 1


def test_public_data_is_not_mistaken_for_a_secret():
    assert keys.secret_kind(ZPUB) is None
    assert (
        keys.secret_kind(
            "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu 37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf"
        )
        is None
    )


@pytest.fixture(autouse=True)
def bitcoin_saved(request):
    """Settings › Bitcoin as an admin saved it: no wallet is read before (S16.7)."""
    if "server" not in request.fixturenames:
        return
    from moolakata import settings

    srv = request.getfixturevalue("server")
    with srv.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinSource", "esplora", SYSTEM)


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def test_a_wallet_watches_a_keys_addresses_up_to_the_gap_limit(jane):
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    r = wallet(jane, w["id"], ZPUB)
    assert r.status_code == 200, r.text
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert v["keys"][0]["script"] == "p2wpkh" and v["keys"][0]["gapLimit"] == 20
    assert v["watched"] == 40, "20 receive and 20 change"
    first = v["addresses"][0]
    assert (first["address"], first["chain"], first["index"]) == (
        "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu",
        0,
        0,
    )
    assert len(v["addresses"]) == 20, "the first 10 a chain are shown"
    # An address added, the gap limit narrowed: the key keeps its addresses.
    saved(wallet(jane, w["id"], ZPUB + "\n3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", 5))
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert [k["kind"] for k in v["keys"]] == ["xpub", "address"]
    assert v["keys"][0]["gapLimit"] == 5 and v["watched"] == 41
    # The key taken out: its addresses go with it.
    saved(wallet(jane, w["id"], "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"))
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert v["watched"] == 1 and v["addresses"][0]["chain"] is None
    assert jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()["watched"] == 1


def test_a_wallet_made_with_its_keys_and_gap_limit_watches_them_from_the_start(jane):
    """S1.6.1: a wallet's keys, addresses and gap limit sent with the new account are its own
    as it is made."""
    text = ZPUB + "\n3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"
    w = new_account(jane, name="Cold storage", type="crypto-wallet", walletKeys=text, gapLimit=5)
    got = jane.get(f"/ui/api/accounts/{w['id']}").json()
    assert (got["walletKeys"], got["gapLimit"]) == (text, 5)
    assert jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()["watched"] == 11


def test_a_seed_phrase_or_private_key_is_refused_and_never_repeated(jane, caplog):
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    caplog.set_level(logging.DEBUG)
    for text in (SEED, WIF, HEX, XPRV):
        r = wallet(jane, w["id"], text)
        assert r.status_code == 422
        assert r.json()["errors"][0]["code"] == "secret-refused"
        assert r.json()["errors"][0]["field"] == "walletKeys"
        assert text.split()[0] not in r.text
    assert not any(SEED.split()[1] in m or WIF in m or HEX in m for m in caplog.messages)
    assert jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()["watched"] == 0


def test_only_a_wallet_holds_keys(jane):
    """S1.6.1: keys sent for any other account are refused at its keys' field as not of its
    type (R3.11), in words the user reads (R3.7)."""
    b = new_account(jane, name="Brokerage", type="brokerage")
    r = wallet(jane, b["id"], ZPUB)
    assert r.status_code == 422
    err = r.json()["errors"][0]
    assert (err["field"], err["code"], err["message"]) == (
        "walletKeys",
        "not-of-kind",
        "Not a field of the kind chosen.",
    )
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    r = wallet(jane, w["id"], ZPUB[:-1] + "a")
    assert r.json()["errors"][0]["code"] == "key-invalid"


def test_a_wallets_keys_all_taken_out_leave_it_watching_nothing(jane):
    """S1.6.1: the keys' field emptied is a wallet with no keys, never text to read as one."""
    w = new_account(jane, name="Cold storage", type="crypto-wallet", walletKeys=ZPUB)
    saved(wallet(jane, w["id"], ""))
    assert jane.get(f"/ui/api/accounts/{w['id']}").json()["walletKeys"] is None
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert (v["keys"], v["watched"]) == ([], 0)


def test_a_wallets_keys_changed_are_an_activity_entry_naming_who_and_which_wallet(server, jane):
    """S10.8: each save of a wallet's keys is one entry: who saved them, about the wallet's
    account, seen by its owner."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Activity).where(Activity.kind == "wallet.changed")).all()
        got = [(x.actorId, x.subjectKind, x.subjectId, x.ownerId, x.forAdmins) for x in rows]
    me = _me(jane)
    assert got == [(me, "account", w["id"], me, False)]


def test_a_wallets_first_keys_open_the_egress_guard_to_its_explorer(server, jane):
    """S13.5: the save that gives a wallet its keys lets the explorer that reads them through
    the egress guard, as it commits."""
    from urllib.parse import urlsplit

    from moolakata.bitcoin import sources

    host = urlsplit(sources.DEFAULT_ESPLORA).hostname
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    assert host not in server.guard.snapshot()[0]
    saved(wallet(jane, w["id"], ZPUB))
    assert host in server.guard.snapshot()[0]


# ---------- reading wallets from an explorer or node (S1.6.2)

import dataclasses  # noqa: E402
import datetime as dt  # noqa: E402
from decimal import Decimal as D  # noqa: E402

from test_bitcoin_sync import deep  # noqa: E402

from moolakata.bitcoin import sources, sync  # noqa: E402

FIRST = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"  # receive 0
SECOND = "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"  # receive 1
CHANGE = "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"  # change 0
T1 = dt.datetime(2026, 3, 2, 15, tzinfo=dt.UTC)
T2 = dt.datetime(2026, 6, 9, 15, tzinfo=dt.UTC)


class Fake:
    """An explorer that knows a few transactions: 0.5 BTC in at receive 0; then 0.2 sent from
    it, the change at change 0; and 0.1 in at receive 19, past the first gap."""

    def __init__(self, far: str):
        self.far = far
        self.asked: list[list[str]] = []

    def test(self):
        return "Fake answered: block 1"

    def history(self, addresses):
        self.asked.append(addresses)
        out = []
        if FIRST in addresses:
            out.append(deep("a" * 64, T1, 50_000_000, 0, {FIRST}))
            out.append(
                deep("b" * 64, T2, -20_001_000, 1_000, {FIRST, CHANGE}),
            )
        if self.far in addresses:
            out.append(deep("c" * 64, T2, 10_000_000, 0, {self.far}))
        out.append(sources.Tx("d" * 64, None, 5_000, 0, {FIRST}))  # unconfirmed
        shallow = deep("e" * 64, T2, 7_000, 0, {FIRST})
        shallow.confirmations = 3  # waits for 6
        out.append(shallow)
        return out


def test_a_sync_records_each_transaction_once_and_extends_the_gap(server, jane, monkeypatch):
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    far = keys.extended(ZPUB).address(0, 19)
    fake = Fake(far)
    monkeypatch.setattr(sync, "source", lambda srv, s: fake)
    r = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["recorded"] == 3, "two received, one sent; the unconfirmed one waits"
    v = out["wallet"]
    assert v["used"] == 3
    assert v["watched"] == 40 + 20 + 1, "receive 19 used: 20 more past it; change 0: one more"
    items = jane.get("/ui/api/transactions", params={"account": w["id"]}).json()["items"]
    got = sorted((t["kind"], t["quantity"], t["date"]) for t in items)
    assert got == [
        ("fee", None, "2026-06-09"),
        ("sell", "0.00001", "2026-06-09"),
        ("transfer-in", "0.1", "2026-06-09"),
        ("transfer-in", "0.5", "2026-03-02"),
        ("transfer-out", "0.2", "2026-06-09"),
    ], "the fee's sats are sold, beside a fee of their value (S8.19)"
    assert jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync").json()["recorded"] == 0
    held = next(
        p for p in jane.get("/ui/api/positions").json()["open"] if p["accountId"] == w["id"]
    )
    assert held["symbol"] == "BTC" and held["quantity"] == "0.39999"
    assert held["cost"] is None, "coins received carry no basis until it is entered"


def test_a_closed_wallets_check_leaves_out_what_came_after_it_closed_and_says_so(
    server, jane, monkeypatch
):
    """S1.2, S1.6.2.6: a closed wallet has no money moving after the day it closed: a check
    records what was confirmed up to that day and leaves out, counted, what came after."""
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    saved(edit(jane, "Acct", f"/ui/api/accounts/{w['id']}", closedOn="2026-03-02"))
    monkeypatch.setattr(sync, "source", lambda srv, s: Fake(keys.extended(ZPUB).address(0, 19)))
    r = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 200, r.text
    assert (r.json()["recorded"], r.json()["afterClosing"]) == (1, 2), "March's; June's two"
    items = jane.get("/ui/api/transactions", params={"account": w["id"]}).json()["items"]
    assert [(t["kind"], t["date"]) for t in items] == [("transfer-in", "2026-03-02")]


def test_a_coinjoins_fee_is_the_wallets_share_never_the_whole(server, jane):
    # Others' inputs paid most of the 12,000-sat fee; the wallet put in 1,500 net, so its
    # share is 1,500, and nothing else left it.
    from moolakata.store.entities.accounts import Transaction

    w = new_account(jane, name="Mixer", type="crypto-wallet")
    with server.db.tx(unscoped="test") as s:
        sync.record(s, w["id"], [deep("f" * 64, T2, -1_500, 12_000, {FIRST})])
    with server.db.read(unscoped="test") as s:
        rows = {t.kind: t for t in s.query(Transaction).filter_by(accountId=w["id"])}
    assert rows["transfer-out"].quantity == 0 and rows["transfer-out"].payee == "Network fee"
    assert str(rows["sell"].quantity) == "0.000015"
    assert "this wallet's share" in rows["transfer-out"].memo


def test_a_failing_source_says_what_to_fix_without_naming_an_address(server, jane, monkeypatch):
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))

    class Down:
        def history(self, addresses):
            raise sources.SourceError("https://mempool.space/api did not answer (ConnectTimeout).")

    monkeypatch.setattr(sync, "source", lambda srv, s: Down())
    r = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 502 and r.json()["code"] == "source-failed"
    assert FIRST not in r.text
    with pytest.raises(sources.SourceError):
        sync.sync_all(server)


def test_the_stub_source_gives_dev_wallets_a_history(server, jane, admin_client):
    from moolakata import settings

    server.config = dataclasses.replace(server.config, stubs=True)
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    # The stub too waits for Settings › Bitcoin (S16.7, S17.7), and is a source saved there.
    with server.db.tx(unscoped="test") as s:
        s.delete(settings.row_of(s, "bitcoinSource"))
    assert sync.sync_all(server) is None and sync_count(server, w["id"]) == 0
    assert save_settings(admin_client, {"bitcoinSource": "stub"}).status_code == 200
    sync.sync_all(server)
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert v["used"] > 0 and v["checkedAt"]
    first = sync_count(server, w["id"])
    sync.sync_all(server)
    assert sync_count(server, w["id"]) == first > 0


def sync_count(server, account_id):
    from sqlalchemy import func, select

    from moolakata.store.entities.accounts import Transaction

    with server.db.read(unscoped="test") as s:
        return s.scalar(
            select(func.count())
            .select_from(Transaction)
            .where(Transaction.accountId == account_id, Transaction.fitId.like("btc:%"))
        )


def test_esplora_transactions_are_netted_over_the_wallets_addresses():
    t = sources._esplora_tx(
        {
            "txid": "e" * 64,
            "fee": 1_000,
            "status": {"confirmed": True, "block_time": 1_780_000_000},
            "vin": [{"prevout": {"scriptpubkey_address": FIRST, "value": 50_000_000}}],
            "vout": [
                {"scriptpubkey_address": "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", "value": 20_000_000},
                {"scriptpubkey_address": CHANGE, "value": 29_999_000},
            ],
        },
        {FIRST, CHANGE},
        900_009,
    )
    assert (t.net, t.fee, t.addresses) == (-20_001_000, 1_000, {FIRST, CHANGE})
    assert t.confirmedAt == dt.datetime.fromtimestamp(1_780_000_000, dt.UTC)


def _raw(ins, outs, segwit=False) -> bytes:
    b = (2).to_bytes(4, "little") + (b"\x00\x01" if segwit else b"")
    b += bytes([len(ins)])
    for txid, idx in ins:
        b += bytes.fromhex(txid)[::-1] + idx.to_bytes(4, "little") + b"\x00" + b"\xff" * 4
    b += bytes([len(outs)])
    for script, value in outs:
        b += value.to_bytes(8, "little") + bytes([len(script)]) + script
    if segwit:
        b += b"\x00" * len(ins)
    return b + b"\x00" * 4


def _electrum_answers():
    """An Electrum server's answers for a wallet with 0.5 BTC in at receive 0, then 0.2 sent
    from it, the change at change 0."""
    import hashlib

    first, change = keys.script_of(FIRST), keys.script_of(CHANGE)
    other = keys.script_of("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy")
    fund = _raw([("11" * 32, 0)], [(first, 50_000_000)], segwit=True)
    spend = _raw([("ab" * 32, 0)], [(other, 20_000_000), (change, 29_999_000)], segwit=True)
    header = bytes(68) + (1_780_000_000).to_bytes(4, "little") + bytes(8)
    hist = {
        first: [
            {"tx_hash": "ab" * 32, "height": 900_000},
            {"tx_hash": "cd" * 32, "height": 900_100},
        ],
        change: [{"tx_hash": "cd" * 32, "height": 900_100}],
    }
    by_hash = {hashlib.sha256(s).digest()[::-1].hex(): v for s, v in hist.items()}
    raws = {"ab" * 32: fund, "cd" * 32: spend, "11" * 32: _raw([("22" * 32, 0)], [(other, 1)])}

    def answer(method, *params):
        if method == "server.version":
            return ["Fulcrum 1.11", "1.4"]
        if method == "blockchain.scripthash.get_history":
            return by_hash.get(params[0], [])
        if method == "blockchain.block.header":
            return header.hex()
        if method == "blockchain.headers.subscribe":
            return {"height": 900_105, "hex": header.hex()}
        if method == "blockchain.transaction.get":
            return raws[params[0]].hex()
        raise AssertionError(method)

    return answer


ELECTRUM_GOT = {"ab" * 32: (50_000_000, 0, 106), "cd" * 32: (-20_001_000, 1_000, 6)}


def _got(txs):
    return {t.txid: (t.net, t.fee, t.confirmations) for t in txs}


def test_an_electrum_servers_history_is_read_from_raw_transactions(monkeypatch):
    answer = _electrum_answers()
    monkeypatch.setattr(sources.Electrum, "call", lambda self, m, *p, **kw: answer(m, *p))
    e = sources.Electrum(sources.Config(kind="electrum", host="node.lan"), guard=None)
    assert _got(e.history([FIRST, SECOND, CHANGE])) == ELECTRUM_GOT


class Wire:
    """An Electrum server's end of the connection: each request answered by `answer`, by its
    id, as one line; `before(request)` gives lines sent ahead of the answer, such as a header
    notice, and `reply(request, out)` the answer's own line."""

    def __init__(self, answer, before=None, reply=None, chunk=65536):
        self.answer, self.before, self.reply, self.chunk = answer, before, reply, chunk
        self.out = b""
        self.asked: list[str] = []
        self.closed = False

    def sendall(self, data: bytes):
        import json

        if self.closed:
            raise OSError(9, "Bad file descriptor")
        req = json.loads(data)
        self.asked.append(req["method"])
        for line in (self.before or (lambda r: []))(req):
            self.out += json.dumps(line).encode() + b"\n"
        res = {
            "jsonrpc": "2.0",
            "id": req["id"],
            "result": self.answer(req["method"], *req["params"]),
        }
        if self.reply:
            res = self.reply(req, res)
        self.out += (res if isinstance(res, bytes) else json.dumps(res).encode()) + b"\n"

    def recv(self, n: int) -> bytes:
        got, self.out = self.out[: self.chunk], self.out[self.chunk :]
        return got

    def close(self):
        self.closed = True


def _electrum(wire) -> sources.Electrum:
    e = sources.Electrum(sources.Config(kind="electrum", host="node.lan", tls=False), guard=None)
    e.sock = wire
    return e


NOTICE = {"jsonrpc": "2.0", "method": "blockchain.headers.subscribe", "params": [{"height": 1}]}


def test_a_header_notice_mid_read_is_never_taken_for_an_answer():
    """S1.6.2.3: a new block found while a wallet is read is noticed, not read as an answer."""
    pushed = []

    def before(req):
        # The tip subscribed, a block is found before the next transaction's answer.
        if req["method"] == "blockchain.transaction.get" and not pushed:
            pushed.append(req["id"])
            return [NOTICE, NOTICE]
        return []

    wire = Wire(_electrum_answers(), before, chunk=40)
    assert _got(_electrum(wire).history([FIRST, SECOND, CHANGE])) == ELECTRUM_GOT
    assert pushed and wire.closed


@pytest.mark.parametrize(
    "reply, words",
    [
        (lambda req, res: res | {"id": req["id"] + 7}, "answered another request"),
        (lambda req, res: res | {"id": None}, "answered another request"),
        # Only a line without an id is a notice: one with an id answers a request, naming a
        # method or not.
        (
            lambda req, res: res | {"id": req["id"] + 7, "method": "blockchain.headers.subscribe"},
            "answered another request",
        ),
        (lambda req, res: [res], "could not be read"),
        (lambda req, res: b"{not json", "could not be read"),
        (lambda req, res: res | {"result": None}, "is not what was asked"),
        (lambda req, res: res | {"result": {"height": 1}}, "is not what was asked"),
    ],
)
def test_an_electrum_answer_not_to_the_request_is_refused(reply, words):
    def only_the_transactions(req, res):
        return reply(req, res) if req["method"] == "blockchain.transaction.get" else res

    e = _electrum(Wire(_electrum_answers(), reply=only_the_transactions))
    with pytest.raises(sources.SourceError, match=words) as got:
        e.history([FIRST, SECOND, CHANGE])
    assert FIRST not in str(got.value)


def test_an_answer_a_read_cant_use_is_the_wallets_reported_failure(server, jane, monkeypatch):
    """S1.6.2.5: a source's answer that can't be read fails that wallet's read as its own
    failure: Check now says so, and the hourly read reports it, never a server error."""
    answer = _electrum_answers()

    def short(method, *params):
        out = answer(method, *params)
        return "02000000" if method == "blockchain.transaction.get" else out

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    monkeypatch.setattr(sync, "source", lambda srv, s: _electrum(Wire(short)))
    r = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 502 and r.json()["code"] == "source-failed", r.text
    assert "could not be read" in r.json()["detail"] and FIRST not in r.text
    with pytest.raises(sources.SourceError, match="could not be read"):
        sync.sync_all(server)


class Node(sources.BitcoinNode):
    """A Bitcoin node as its wallets keep it: each named wallet's descriptors, made once."""

    def __init__(self, wallets: dict[str, list]):
        self.wallets = wallets

    def wallet(self, name, wanted):
        self.wallets.setdefault(name, []).extend(d for d, _ in wanted)

    def history_of(self, name):
        return [], set()


def test_each_wallets_bitcoin_node_wallet_has_a_random_name_kept_with_it(
    server, jane, keyed_config, master_key, monkeypatch
):
    """S1.6.2.3: a wallet account's Bitcoin node wallet is `moolakata-` and a random name,
    never its id (schema.md §2), kept with the account: read again under it after a
    restart."""
    import re

    from moolakata.app import Server
    from moolakata.store.maintenance import open_store

    one = new_account(jane, name="One", type="crypto-wallet")
    two = new_account(jane, name="Two", type="crypto-wallet")
    saved(wallet(jane, one["id"], ZPUB))
    saved(wallet(jane, two["id"], FIRST))
    node: dict[str, list] = {}
    monkeypatch.setattr(sync, "source", lambda srv, s: Node(node))
    sync.sync_account(server, one["id"])
    sync.sync_account(server, two["id"])
    names = list(node)
    assert len(names) == 2 and all(re.fullmatch(r"moolakata-[0-9a-f]{16}", n) for n in names)
    for a in (one, two):
        assert a["id"].split("_")[1] not in " ".join(names)
    # Its keys changed, and the server started again: the same wallet, read under its name.
    saved(wallet(jane, one["id"], f"{ZPUB}\n{XPUB}"))
    server.db.dispose()
    again = Server(config=keyed_config, store=open_store(keyed_config, master_key), ready=True)
    sync.sync_account(again, one["id"])
    sync.sync_account(again, two["id"])
    assert list(node) == names
    assert len(node[names[0]]) == 2 + 2 + 2, "the zpub's two chains twice, then the xpub's"
    again.db.dispose()


def test_no_two_accounts_share_a_bitcoin_node_wallet(server, jane):
    """S1.6.2.3: a second account given a wallet's name is refused by the database, a deleted
    account's too, so no account is ever read under another's wallet; any number have none."""
    from sqlalchemy.exc import IntegrityError

    from moolakata.store.entities.accounts import Account

    one = new_account(jane, name="One", type="crypto-wallet")
    two = new_account(jane, name="Two", type="crypto-wallet")
    new_account(jane, name="Three", type="crypto-wallet")  # none, as Two: no clash
    saved(wallet(jane, one["id"], FIRST))
    with server.db.read(unscoped="test") as s:
        name = s.get(Account, one["id"]).bitcoinNodeWallet
    assert name
    with (
        pytest.raises(IntegrityError, match="UNIQUE"),
        server.db.tx(unscoped="test: the same name again") as s,
    ):
        s.get(Account, two["id"]).bitcoinNodeWallet = name
    with server.db.tx(unscoped="test: the first deleted") as s:
        s.get(Account, one["id"]).mark_deleted(SYSTEM)
    with (
        pytest.raises(IntegrityError, match="UNIQUE"),
        server.db.tx(unscoped="test: its name again") as s,
    ):
        s.get(Account, two["id"]).bitcoinNodeWallet = name


def test_a_wallet_with_no_keys_ever_has_no_bitcoin_node_wallet(server, jane, monkeypatch):
    w = new_account(jane, name="Empty", type="crypto-wallet")
    node: dict[str, list] = {}
    monkeypatch.setattr(sync, "source", lambda srv, s: Node(node))
    assert sync.sync_account(server, w["id"]).made == 0 and node == {}


def test_a_bitcoin_node_gets_the_keys_as_watch_only_descriptors():
    from moolakata.store.entities.accounts import WalletKey

    k = WalletKey(id="WKey_x", accountId="a", kind="xpub", value=ZPUB, script="p2wpkh")
    (recv, top), (chg, _) = sources.descriptors(k, 24)
    assert recv.startswith("wpkh(xpub6") and recv.endswith("/0/*)") and top == 24
    assert chg.endswith("/1/*)")
    y = WalletKey(id="WKey_y", accountId="a", kind="xpub", value=YPUB, script="p2sh-p2wpkh")
    assert sources.descriptors(y, 3)[0][0].startswith("sh(wpkh(xpub")
    a = WalletKey(id="WKey_z", accountId="a", kind="address", value=FIRST, script="p2wpkh")
    assert sources.descriptors(a, None) == [(f"addr({FIRST})", None)]


def test_a_named_node_is_reachable_and_a_public_explorer_is_not_named():
    assert sources.Config().hosts() == (["mempool.space"], [])
    own = sources.Config(esploraUrl="http://192.168.1.20:3006/api")
    assert own.hosts() == (["192.168.1.20"], ["192.168.1.20"])
    node = sources.Config(kind="electrum", host="umbrel.local")
    assert node.hosts() == (["umbrel.local"], ["umbrel.local"])


def test_settings_bitcoin_keeps_the_password_secret_and_tests_the_source(server, admin_client):
    c = admin_client
    r = save_settings(
        c,
        {
            "bitcoinSource": "bitcoinNode",
            "bitcoinNodeHost": "192.168.1.20",
            "bitcoinNodePort": 8332,
        },
    )
    assert r.status_code == 200, r.text
    r = save_settings(c, {"bitcoinPassword": "rpc-pass-1"})
    assert r.status_code == 200 and "rpc-pass-1" not in r.text
    v = c.get("/ui/api/settings/bitcoin").json()
    assert v["password"]["setBy"] and "rpc-pass-1" not in str(v)
    with server.db.read(unscoped="test") as s:
        cfg = sync.config(s, server.keys.secrets)
    assert (cfg.kind, cfg.host, cfg.port, cfg.password) == (
        "bitcoinNode",
        "192.168.1.20",
        8332,
        "rpc-pass-1",
    )
    bad = save_settings(c, {"bitcoinSource": "infura"})
    assert bad.status_code == 422
    stub = save_settings(c, {"bitcoinSource": "stub"})
    assert stub.status_code == 422, "the stub is dev mode's"
    server.config = dataclasses.replace(server.config, stubs=True)
    r = c.post("/ui/api/settings/bitcoin/test")
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == "The stub source answered: block 919,402"
    # A new host clears the password, so it is never sent there (S16.7).
    assert save_settings(c, {"bitcoinNodeHost": "192.168.1.30"}).status_code == 200
    assert c.get("/ui/api/settings/bitcoin").json()["password"] is None


# ---------- the rest (S1.6.2.4, S1.6.2.7, S1.7.1)


def test_a_transfer_between_the_owners_wallets_carries_its_lots(server, jane, monkeypatch):
    from moolakata import ids
    from moolakata.store.entities.accounts import Lot, Transaction
    from moolakata.store.repos import ledger as repo

    one = new_account(jane, name="Hot wallet", type="crypto-wallet")
    two = new_account(jane, name="Cold storage", type="crypto-wallet")
    with server.db.tx(unscoped="test") as s:
        btc = repo.instrument(s, "BTC", "Bitcoin", "crypto")
        buy = Transaction(
            createdById=SYSTEM,
            id=ids.new_id("Txn"),
            accountId=one["id"],
            date=dt.date(2025, 1, 5),
            kind="transfer-in",
            amount=0,
            instrumentId=btc.id,
            quantity=D("0.3"),
        )
        s.add(buy)
        s.flush()
        s.add(
            Lot(
                id=ids.new_id("Lot"),
                accountId=one["id"],
                instrumentId=btc.id,
                transactionId=buy.id,
                acquiredOn=dt.date(2025, 1, 5),
                quantity=D("0.3"),
                costBasis=D("27000"),
            )
        )
        for acct, kind, day in ((one, "transfer-out", 10), (two, "transfer-in", 11)):
            s.add(
                Transaction(
                    createdById=SYSTEM,
                    id=ids.new_id("Txn"),
                    accountId=acct["id"],
                    date=dt.date(2026, 6, day),
                    lotMethod="fifo" if kind in ("sell", "transfer-out") else None,
                    kind=kind,
                    amount=0,
                    instrumentId=btc.id,
                    quantity=D("0.1"),
                    fitId="btc:" + "c" * 64,  # both sides of one transaction on the chain
                )
            )
        from moolakata.bitcoin import transfers

        users = jane.get("/ui/api/session").json()["user"]["id"]
        assert transfers.propose(s, users) == 1
    [pair] = jane.get("/ui/api/transfers/bitcoin").json()["items"]
    assert (pair["fromAccount"], pair["toAccount"], pair["sats"]) == (
        "Hot wallet",
        "Cold storage",
        10_000_000,
    )
    r = jane.post(
        f"/ui/api/transfers/bitcoin/{pair['id']}",
        json={"confirm": True},
        headers={"If-Match": f'"{pair["version"]}"'},
    )
    assert r.status_code == 200 and r.json() == []
    held = {
        p["accountName"]: p
        for p in jane.get("/ui/api/positions").json()["open"]
        if p["symbol"] == "BTC"
    }
    cold = held["Cold storage"]
    assert (cold["quantity"], cold["cost"]) == ("0.1", 9000), "the basis came with the coins"
    assert cold["lots"][0]["acquiredOn"] == "2025-01-05", "and the day they were acquired"
    assert held["Hot wallet"]["cost"] == 18000


def test_a_transaction_that_leaves_the_chain_is_marked_and_kept_or_deleted(
    server, jane, monkeypatch
):
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    fake = Fake(keys.extended(ZPUB).address(0, 19))
    monkeypatch.setattr(sync, "source", lambda srv, s: fake)
    jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")

    class Reorged(Fake):
        def history(self, addresses):
            return [t for t in super().history(addresses) if t.txid != "a" * 64]

    monkeypatch.setattr(sync, "source", lambda srv, s: Reorged(fake.far))

    def gone():
        jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
        items = jane.get("/ui/api/transactions", params={"account": w["id"]}).json()["items"]
        return [t for t in items if t["offChainAt"]]

    assert gone() == [], "one read that misses it is not enough"
    assert [t["quantity"] for t in gone()] == ["0.5"], "two in a row: marked, never deleted"
    from moolakata import alerts

    alerts.evaluate(server)
    titles = [a["title"] for a in jane.get("/ui/api/alerts").json()["open"]]
    assert "Cold storage: a bitcoin transaction is no longer on the chain" in titles
    t = jane.get("/ui/api/transactions", params={"account": w["id"]}).json()["items"]
    t = next(x for x in t if x["offChainAt"])
    r = jane.post(f"/ui/api/transactions/{t['id']}/keep", headers={"If-Match": f'"{t["version"]}"'})
    assert r.status_code == 200 and r.json()["offChainAt"] is None
    assert gone() == [] and gone() == [], "a transaction kept stays kept"


def test_an_address_two_keys_derive_is_watched_once(server, jane):
    # The same zpub typed with one of its own addresses: neither is refused, nor stops a sync.
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    first = keys.extended(ZPUB).address(0, 0)
    saved(wallet(jane, w["id"], f"{first}\n{ZPUB}"))
    view = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    watched = [a["address"] for a in view["addresses"]]
    assert watched.count(first) == 1


def test_an_address_typed_as_well_then_taken_out_is_the_keys_again(server, jane):
    """S1.6.1: the key's own address, once the typed one holding it goes, is derived again."""
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], f"{FIRST}\n{ZPUB}"))
    assert jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()["watched"] == 40
    saved(wallet(jane, w["id"], ZPUB))
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert v["watched"] == 40
    assert (FIRST, 0, 0) in {(a["address"], a["chain"], a["index"]) for a in v["addresses"]}


def test_a_used_address_another_key_holds_counts_for_the_keys_gap(server, jane, monkeypatch):
    """S1.6.1: the gap runs from the key's last used address, whichever key's row holds it."""

    class Used:
        def history(self, addresses):
            return [deep("a" * 64, T1, 50_000, 0, {FIRST})] if FIRST in addresses else []

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], f"{FIRST}\n{ZPUB}"))
    monkeypatch.setattr(sync, "source", lambda srv, s: Used())
    v = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync").json()["wallet"]
    assert v["used"] == 1
    assert v["watched"] == 41, "receive 0 used: receive 1 to 20 past it, change 0 to 19"


def test_a_descriptor_watches_the_chains_it_names(server, jane):
    """S1.6.1.4: a descriptor's addresses are derived on its own chains only, and one the
    wallet's extended key derives too is watched once."""
    raw = keys.b58check_decode(ZPUB)
    xpub = keys.b58check_encode(bytes.fromhex("0488b21e") + raw[4:])
    receive = f"wpkh([73c5da0a/84'/0'/0']{xpub}/0/*)"
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], receive))
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert v["keys"][0]["kind"] == "descriptor" and v["watched"] == 20
    assert {a["chain"] for a in v["addresses"]} == {0}
    assert v["addresses"][0]["address"] == FIRST
    saved(wallet(jane, w["id"], f"{ZPUB}\n{receive}"))
    assert jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()["watched"] == 40


def test_one_wallet_failing_leaves_the_others_read(server, jane, monkeypatch):
    one = new_account(jane, name="One", type="crypto-wallet")
    two = new_account(jane, name="Two", type="crypto-wallet")
    read = []

    def sync_one(srv, account_id):
        read.append(account_id)
        if account_id == one["id"]:
            raise RuntimeError("an answer it could not read")

    monkeypatch.setattr(sync, "sync_account", sync_one)
    with pytest.raises(sync.SourceError):
        sync.sync_all(server)
    assert set(read) == {one["id"], two["id"]}


def test_a_node_certificate_is_trusted_once_confirmed(server, admin_client):
    from moolakata import alerts, settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinNodeCertOffered", "ab" * 32, SYSTEM)
    alerts.evaluate(server)
    titles = [a["title"] for a in admin_client.get("/ui/api/alerts").json()["open"]]
    assert "The bitcoin node's certificate changed" in titles
    r = admin_client.post("/ui/api/settings/bitcoin/certificate", json={"sha256": "nope"})
    assert r.json()["code"] == "fingerprint-invalid"
    v = admin_client.post("/ui/api/settings/bitcoin/certificate", json={"sha256": "AB" * 32}).json()
    assert (v["certificate"], v["certificateOffered"]) == ("ab" * 32, None)
    alerts.evaluate(server)
    titles = [a["title"] for a in admin_client.get("/ui/api/alerts").json()["open"]]
    assert "The bitcoin node's certificate changed" not in titles


@pytest.mark.parametrize("key", ["bitcoinNodeCert", "bitcoinNodeCertOffered"])
def test_what_the_server_keeps_for_itself_is_no_setting_a_save_writes(server, admin_client, key):
    """The certificate pins are written by their own routes (S1.6.2.4): a save naming one is
    refused, made or changed, and Settings never sends them."""
    from moolakata import settings

    r = save_settings(admin_client, {key: "ab" * 32})
    assert (r.status_code, r.json()["errors"][0]["code"]) == (422, "setting-internal"), r.text
    with server.db.tx(unscoped="test") as s:
        settings.put(s, key, "cd" * 32, SYSTEM)
        s.flush()
        row = settings.row_of(s, key)
        ref = {"id": row.id, "version": row.version}
    r = save_settings(admin_client, {key: "ab" * 32})
    assert (r.status_code, r.json()["errors"][0]["code"]) == (422, "setting-internal"), r.text
    op = {"op": "update", "entity": "Setng", **ref, "fields": {"value": "ab" * 32}}
    r = admin_client.post("/ui/api/save", json={"ops": [op]})
    assert (r.status_code, r.json()["errors"][0]["code"]) == (422, "setting-internal"), r.text
    with server.db.read(unscoped="test") as s:
        assert settings.get(s, key) == "cd" * 32
    v = admin_client.get("/ui/api/settings").json()
    assert key not in v["values"] and key not in v["records"]
    assert all(key not in keys for keys in v["sections"].values())


def test_no_wallet_is_read_until_settings_bitcoin_is_saved(server, jane):
    # S16.7, R3.5: nothing asked of a public explorer before an admin chooses it.
    from moolakata import settings
    from moolakata.bitcoin import sync

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    with server.db.tx(unscoped="test") as s:
        s.delete(settings.row_of(s, "bitcoinSource"))
    r = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 409 and r.json()["code"] == "bitcoin-not-set"
    assert sync.sync_all(server) is None
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "bitcoinSource", "esplora", SYSTEM)
    with server.db.read(unscoped="test") as s:
        assert sync.chosen(s)


def test_saving_the_suggested_source_turns_reading_on(server, admin_client):
    """The section's first save writes the source at its default, mempool.space, and that is what
    turns wallet reading on (S16.7)."""
    from edits import save_settings

    from moolakata import settings

    with server.db.tx(unscoped="test") as s:
        s.delete(settings.row_of(s, "bitcoinSource"))
    assert settings.DEFINITIONS["bitcoinSource"].default == "esplora"
    assert save_settings(admin_client, {"bitcoinSource": "esplora"}).status_code == 200
    with server.db.read(unscoped="test") as s:
        assert sync.chosen(s)


def test_a_wallets_keys_are_bounded(jane):
    # The text and the number of keys and addresses are capped, so no wallet stalls the
    # server (S1.6.1).
    w = new_account(jane, name="Huge", type="crypto-wallet")
    r = wallet(jane, w["id"], "x" * 200_001)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "too-long"
    from moolakata.ui import wallets

    # Distinct, valid addresses, made by encoding rather than derived: deriving a thousand from
    # a key takes seconds, and the cap counts entries whatever made them.
    many = [keys.segwit_encode(0, i.to_bytes(20, "big")) for i in range(wallets.MAX_ENTRIES + 1)]
    assert len(set(many)) == len(many) and all(keys.address_script(a) for a in many)
    lines = "\n".join(many)
    r = wallet(jane, w["id"], lines)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "too-many", r.text


# ---------- a key taken out (S1.6.1.3)

TYPED = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"


def _off_chain(server, account_id) -> dict[str, tuple[bool, bool]]:
    """Each recorded transaction by txid: (marked no longer on the chain, has a key link)."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Transaction, TransactionWalletKey

    with server.db.read(unscoped="test") as s:
        linked = set(s.scalars(select(TransactionWalletKey.transactionId)))
        return {
            r.fitId[4:]: (r.offChainAt is not None, r.id in linked)
            for r in s.scalars(
                select(Transaction).where(
                    Transaction.accountId == account_id, Transaction.fitId.like("btc:%")
                )
            )
        }


def test_taking_a_key_out_never_marks_its_transactions_off_the_chain(server, jane, monkeypatch):
    """A zpub's three transactions recorded, the zpub replaced by another key, two reads: none is
    marked, so no alert invites deleting coins still there. Typed in again, it is read again, and a
    transaction the chain dropped meanwhile is marked."""
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    fake = Fake(keys.extended(ZPUB).address(0, 19))
    monkeypatch.setattr(sync, "source", lambda srv, s: fake)
    assert sync.sync_account(server, w["id"]).made == 3
    saved(wallet(jane, w["id"], YPUB))
    sync.sync_account(server, w["id"])
    sync.sync_account(server, w["id"])
    assert _off_chain(server, w["id"]) == dict.fromkeys(
        ["a" * 64, "b" * 64, "c" * 64], (False, True)
    )

    class Reorged(Fake):
        def history(self, addresses):
            return [t for t in super().history(addresses) if t.txid != "a" * 64]

    monkeypatch.setattr(sync, "source", lambda srv, s: Reorged(fake.far))
    sync.sync_account(server, w["id"])  # a miss while unread is no miss
    saved(wallet(jane, w["id"], ZPUB))
    sync.sync_account(server, w["id"])
    assert not _off_chain(server, w["id"])["a" * 64][0], "one read that misses it is not enough"
    sync.sync_account(server, w["id"])
    assert _off_chain(server, w["id"])["a" * 64] == (True, True)


class Chain:
    """A chain the test changes, read as an explorer reads it: each transaction touching
    `addresses` that is still on it."""

    def __init__(self, txs: list[sources.Tx]):
        self.all = {t.txid: t for t in txs}
        self.on = set(self.all)

    def test(self):
        return "Chain answered"

    def history(self, addresses):
        asked = set(addresses)
        return [dataclasses.replace(self.all[t]) for t in sorted(self.on)
                if self.all[t].addresses & asked]  # fmt: skip


@pytest.mark.parametrize("seed", range(6))
def test_no_transaction_still_on_the_chain_is_ever_marked_whatever_keys_come_and_go(
    server, jane, monkeypatch, seed
):
    """Generated: keys taken out and typed in again, transactions leaving the chain and coming back,
    reads between. A model says what each read must leave marked: a transaction is judged only while
    a key that read it is in the wallet, and marked after two judged reads in a row miss it; one
    back on the chain is unmarked. Every recorded transaction is linked to a key."""
    import random

    rnd = random.Random(seed)
    z = keys.extended(ZPUB)
    r0, r1 = z.address(0, 0), z.address(0, 1)
    of_key = {ZPUB: {r0, r1}, TYPED: {TYPED}}
    chain = Chain([
        deep("1" * 64, T1, 1_000, 0, {r0}),
        deep("2" * 64, T1, 2_000, 0, {r1}),
        deep("3" * 64, T1, 3_000, 0, {TYPED}),
        deep("4" * 64, T2, 4_000, 0, {r0, TYPED}),
    ])  # fmt: skip
    monkeypatch.setattr(sync, "source", lambda srv, s: chain)
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    live = [ZPUB, TYPED]
    saved(wallet(jane, w["id"], "\n".join(live)))
    read_by: dict[str, set[str]] = {}  # txid: the keys that have read it
    missed: dict[str, int] = {}
    marked: set[str] = set()
    for step in range(12):
        op = rnd.choice(["keys", "drop", "back", "read", "read"])
        if op == "keys":
            live = rnd.choice([[ZPUB], [TYPED], [ZPUB, TYPED]])
            saved(wallet(jane, w["id"], "\n".join(live)))
        elif op == "drop" and chain.on:
            chain.on.discard(rnd.choice(sorted(chain.on)))
        elif op == "back":
            chain.on = set(chain.all)
        else:
            sync.sync_account(server, w["id"])
            watched = set().union(*(of_key[k] for k in live))
            for txid, t in chain.all.items():
                if txid in chain.on and t.addresses & watched:
                    read_by.setdefault(txid, set()).update(
                        k for k in live if of_key[k] & t.addresses
                    )
                    missed[txid] = 0
                    marked.discard(txid)
                elif txid not in read_by or txid in marked:
                    continue
                elif read_by[txid] & set(live):
                    missed[txid] = missed.get(txid, 0) + 1
                    if missed[txid] >= 2:
                        marked.add(txid)
                else:
                    missed[txid] = 0
            got = _off_chain(server, w["id"])
            assert set(got) == set(read_by), f"step {step}"
            assert {t for t, (m, _) in got.items() if m} == marked, f"step {step}: {op}"
            assert all(linked for _, linked in got.values()), "every one linked to a key"
            assert not marked & chain.on, "nothing still on the chain is marked"


def _links(server, account_id) -> set[str]:
    """The accounts whose keys the account's transactions are linked to."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Transaction, TransactionWalletKey, WalletKey

    with server.db.read(unscoped="test") as s:
        return set(
            s.scalars(
                select(WalletKey.accountId)
                .join(TransactionWalletKey)
                .join(Transaction, Transaction.id == TransactionWalletKey.transactionId)
                .where(Transaction.accountId == account_id)
            )
        )


def test_a_transfer_between_two_wallets_is_linked_to_each_ones_own_keys(server, jane, monkeypatch):
    """One transaction, recorded in both wallets it moved coins between: each record is linked
    to its own wallet's keys only, so taking a key out of one never judges the other's."""
    r0 = keys.extended(ZPUB).address(0, 0)
    chain = Chain([deep("5" * 64, T1, 1_000, 0, {r0, TYPED})])
    monkeypatch.setattr(sync, "source", lambda srv, s: chain)
    hot = new_account(jane, name="Hot wallet", type="crypto-wallet")
    cold = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, hot["id"], ZPUB))
    saved(wallet(jane, cold["id"], TYPED))
    sync.sync_account(server, hot["id"])
    sync.sync_account(server, cold["id"])
    sync.sync_account(server, hot["id"])
    assert _links(server, hot["id"]) == {hot["id"]}
    assert _links(server, cold["id"]) == {cold["id"]}


def test_a_deleted_link_brings_a_transaction_no_key(server, jane, monkeypatch):
    """A link marked deleted counts as none: the transaction is judged again, as one no key brought
    is, and marked once two reads miss it."""
    from sqlalchemy import update

    from moolakata import clock
    from moolakata.store.entities.accounts import TransactionWalletKey

    r0 = keys.extended(ZPUB).address(0, 0)
    chain = Chain([deep("6" * 64, T1, 1_000, 0, {r0})])
    monkeypatch.setattr(sync, "source", lambda srv, s: chain)
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    sync.sync_account(server, w["id"])
    saved(wallet(jane, w["id"], TYPED))  # the key that read it taken out
    with server.db.tx(unscoped="test") as s:
        s.execute(update(TransactionWalletKey).values(deletedAt=clock.now(), deletedById=SYSTEM))
    chain.on.clear()
    sync.sync_account(server, w["id"])
    sync.sync_account(server, w["id"])
    assert _off_chain(server, w["id"])["6" * 64][0], "judged, and marked"


def test_a_read_judges_only_its_own_wallets_live_transactions(server, jane, monkeypatch):
    """Another wallet's transactions are not in this one's read, nor is a deleted one: neither
    is ever counted as missed by it, even one with no key link, which a read judges."""
    from sqlalchemy import select, update

    from moolakata import clock
    from moolakata.store.entities.accounts import Transaction, TransactionWalletKey

    r0 = keys.extended(ZPUB).address(0, 0)
    chain = Chain([deep("7" * 64, T1, 1_000, 0, {TYPED}),
                   deep("8" * 64, T1, 2_000, 0, {r0})])  # fmt: skip
    monkeypatch.setattr(sync, "source", lambda srv, s: chain)
    hot = new_account(jane, name="Hot wallet", type="crypto-wallet")
    cold = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, hot["id"], ZPUB))
    saved(wallet(jane, cold["id"], TYPED))
    sync.sync_account(server, hot["id"])
    sync.sync_account(server, cold["id"])
    with server.db.tx(unscoped="test") as s:
        s.execute(
            update(Transaction)
            .where(Transaction.fitId == "btc:" + "8" * 64)
            .values(deletedAt=clock.now(), deletedById=SYSTEM)
        )
    chain.on.discard("8" * 64)
    with server.db.tx(unscoped="test") as s:
        s.execute(update(TransactionWalletKey).values(deletedAt=clock.now(), deletedById=SYSTEM))
    for _ in range(3):
        sync.sync_account(server, hot["id"])
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(Transaction).where(Transaction.fitId.like("btc:%")))
        got = {r.fitId[4:5]: (r.offChainMissedAt, r.offChainAt) for r in rows}
    assert got == {"7": (None, None), "8": (None, None)}


def test_a_kept_transaction_leaves_the_others_judged(server, jane, monkeypatch):
    """One the owner kept stays kept, and the read goes on to judge those after it."""
    from sqlalchemy import update

    from moolakata import clock
    from moolakata.store.entities.accounts import Transaction

    r0 = keys.extended(ZPUB).address(0, 0)
    chain = Chain([deep("1" * 64, T1, 1_000, 0, {r0}),
                   deep("2" * 64, T2, 2_000, 0, {r0})])  # fmt: skip
    monkeypatch.setattr(sync, "source", lambda srv, s: chain)
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    sync.sync_account(server, w["id"])
    with server.db.tx(unscoped="test") as s:
        s.execute(
            update(Transaction)
            .where(Transaction.fitId == "btc:" + "1" * 64)
            .values(offChainKeptAt=clock.now())
        )
    chain.on.clear()
    sync.sync_account(server, w["id"])
    sync.sync_account(server, w["id"])
    got = _off_chain(server, w["id"])
    assert (got["1" * 64][0], got["2" * 64][0]) == (False, True)


# ---------- a wallet's keys, their addresses and who may read them (S1.6.1)

BIP49_FIRST = "37VucYSaXLCAsxYyAPfbSi9eh4iEcbShgf"  # YPUB's receive 0
BIP44_FIRST = "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA"  # XPUB's receive 0


def _me(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def test_each_key_of_a_wallet_watches_its_own_addresses_in_its_own_script(jane):
    """S1.6.1: a zpub, a ypub and an xpub in one wallet each watch their own 20 receive and 20
    change addresses, written in the key's own script (native segwit, wrapped segwit, legacy)."""
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], f"{ZPUB}\n{YPUB}\n{XPUB}"))
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert v["watched"] == 120
    assert [(k["kind"], k["addresses"]) for k in v["keys"]] == [("xpub", 40)] * 3
    first = {a["keyId"]: a["address"] for a in v["addresses"] if (a["chain"], a["index"]) == (0, 0)}
    assert [first[k["id"]] for k in v["keys"]] == [FIRST, BIP49_FIRST, BIP44_FIRST]


def test_an_address_typed_after_the_key_that_derives_it_is_watched_once(jane):
    """S1.6.1: an address the wallet's key already watches, typed in a later save, adds no
    second row: the key's row holds it."""
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    saved(wallet(jane, w["id"], f"{ZPUB}\n{FIRST}"))
    v = jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()
    assert [k["kind"] for k in v["keys"]] == ["xpub", "address"]
    assert v["watched"] == 40
    assert [a["address"] for a in v["addresses"]].count(FIRST) == 1


def test_an_address_used_in_another_wallet_never_moves_this_ones_gap(server, jane, monkeypatch):
    """S1.6.1: the gap runs from the last address used in this wallet; the same address used in
    another of the owner's wallets doesn't count."""
    far = keys.extended(ZPUB).address(0, 19)

    class Used:
        def history(self, addresses):
            return [deep("a" * 64, T1, 50_000, 0, {far})] if far in addresses else []

    hot = new_account(jane, name="Hot", type="crypto-wallet")
    saved(wallet(jane, hot["id"], far))
    monkeypatch.setattr(sync, "source", lambda srv, s: Used())
    assert jane.post(f"/ui/api/accounts/{hot['id']}/wallet/sync").json()["wallet"]["used"] == 1
    cold = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, cold["id"], ZPUB))
    v = jane.get(f"/ui/api/accounts/{cold['id']}/wallet").json()
    assert (v["watched"], v["used"]) == (40, 0)


def test_keys_taken_out_in_one_save_are_deleted_at_its_one_moment_by_its_saver(
    server, jane, monkeypatch
):
    """S1.6.1.3, schema.md §4.1: each key taken out is deleted, not erased, by the one who saved,
    and every key one save takes out shares that save's moment, however the clock moves while
    it is made."""
    from sqlalchemy import select

    from moolakata import clock
    from moolakata.store.entities.accounts import WalletKey

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], f"{ZPUB}\n{YPUB}"))
    start = clock.now()
    ticks = iter(range(1, 1_000_000))
    # Each read of the clock a millisecond on, so a moment read per key would differ.
    monkeypatch.setattr(clock, "now", lambda: start + dt.timedelta(milliseconds=next(ticks)))
    saved(wallet(jane, w["id"], XPUB))
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(WalletKey).where(WalletKey.accountId == w["id"])).all()
        gone = {k.value: (k.deletedById, k.deletedAt) for k in rows if k.deleted}
    assert set(gone) == {ZPUB, YPUB}
    assert {by for by, _ in gone.values()} == {_me(jane)}
    [at] = {when for _, when in gone.values()}
    assert at.replace(tzinfo=dt.UTC) >= start


def test_extend_returns_how_many_addresses_it_added(server, jane):
    """A key's addresses extended: the count added, 0 when none is (`sync_account` reads it to
    stop once a round adds nothing). A typed address is added once; an xpub past a used address
    adds the gap's worth beyond it."""
    from sqlalchemy import select

    from moolakata import ids
    from moolakata.bitcoin import wallet as bw
    from moolakata.store.entities.accounts import WalletAddress, WalletKey

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    with server.db.tx(unscoped="test") as s:
        [z] = bw.keys_of(s, w["id"])
        assert bw.extend(s, z) == 0, "nothing used: the 20 a chain are there"
        second = s.scalars(
            select(WalletAddress).where(
                WalletAddress.keyId == z.id, WalletAddress.chain == 0, WalletAddress.idx == 1
            )
        ).one()
        second.used = True
        assert bw.extend(s, z) == 2, "receive 1 used: receive 20 and 21; change none"
        assert bw.extend(s, z) == 0
        [e] = keys.parse(TYPED)
        k = WalletKey(id=ids.new_id("WKey"), accountId=w["id"], kind=e.kind, value=e.value,
                      script=e.script, gapLimit=20)  # fmt: skip
        s.add(k)
        s.flush()
        assert bw.extend(s, k) == 1
        assert bw.extend(s, k) == 0, "watched once"


@pytest.mark.parametrize("gap, kept", [(0, False), (1, True), (200, True), (201, False)])
def test_the_table_holds_a_gap_limit_from_1_to_200_as_the_form_does(server, jane, gap, kept):
    """S1.6.1.2: from 1 to 200, in the table as at the form's field."""
    import sqlalchemy.exc

    from moolakata import ids
    from moolakata.store.entities.accounts import WalletKey

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    [e] = keys.parse(TYPED)
    with server.db.tx(unscoped="test: a key written as it is stored") as s:
        s.add(WalletKey(id=ids.new_id("WKey"), accountId=w["id"], kind=e.kind, value=e.value,
                        script=e.script, gapLimit=gap))  # fmt: skip
        if kept:
            s.flush()
        else:
            with pytest.raises(sqlalchemy.exc.IntegrityError, match="ck_WalletKey_gapLimit"):
                s.flush()
            s.rollback()


def test_only_a_wallet_is_read_or_synced_and_the_refusal_says_so(server, jane):
    """S1.6.1: a wallet's keys and addresses are a self-custody wallet's alone."""
    b = new_account(jane, name="Brokerage", type="brokerage")
    words = "Only a self-custody wallet holds keys and addresses."
    for r in (
        jane.get(f"/ui/api/accounts/{b['id']}/wallet"),
        jane.post(f"/ui/api/accounts/{b['id']}/wallet/sync"),
    ):
        assert r.status_code == 422
        assert (r.json()["code"], r.json()["errors"]) == (
            "not-a-wallet",
            [{"field": None, "code": "not-a-wallet", "message": words}],
        ), r.text


def test_a_wallet_shared_to_read_is_read_but_never_synced_by_its_reader(server, jane):
    """S10.4: one the wallet is shared with at Read sees it, but reading it from the chain
    changes it, so only one who writes it may."""
    from edits import share

    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    john_id = make_user(server, "john").id
    john = sign_in(server, "john")
    assert share(jane, "account", w["id"], users={john_id: "read"}).status_code == 200
    assert john.get(f"/ui/api/accounts/{w['id']}/wallet").json()["watched"] == 40
    r = john.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 403
    assert (r.json()["code"], r.json()["detail"]) == (
        "share-read-only",
        "You can read this account but not change it.",
    ), r.text


# ---------- the wallet as Settings shows it (S1.6.1, S1.6.4)

FOURTH = keys.extended(ZPUB).address(0, 3)  # receive 3


class Paid:
    """An explorer where 1.5 BTC came in at receive 0 and 1 BTC at receive 3, and nothing else."""

    def history(self, addresses):
        paid = ((FIRST, "a", 150_000_000), (FOURTH, "b", 100_000_000))
        return [deep(t * 64, T1, sats, 0, {a}) for a, t, sats in paid if a in addresses]


def _synced(jane, monkeypatch, text: str) -> tuple[str, dict]:
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], text))
    monkeypatch.setattr(sync, "source", lambda srv, s: Paid())
    r = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync")
    assert r.status_code == 200, r.text
    return w["id"], r.json()["wallet"]


def test_a_wallet_holds_its_bitcoin_in_whole_sats_never_another_coin_or_a_share_named_btc(
    server, jane, monkeypatch
):
    """S1.6.4: what a wallet holds is its ledger's bitcoin, in whole sats: never another coin,
    nor a listed share whose ticker is BTC too (S2.1); none while no bitcoin is known at all."""
    from moolakata.store.repos import ledger as repo

    with server.db.tx(unscoped="test") as s:
        repo.instrument(s, "ADA", "Cardano", "crypto")
        repo.instrument(s, "BTC", "Grayscale Bitcoin Mini Trust", "etf")
    w = new_account(jane, name="Cold storage", type="crypto-wallet")
    saved(wallet(jane, w["id"], ZPUB))
    assert jane.get(f"/ui/api/accounts/{w['id']}/wallet").json()["balanceSats"] == 0
    monkeypatch.setattr(sync, "source", lambda srv, s: Paid())
    v = jane.post(f"/ui/api/accounts/{w['id']}/wallet/sync").json()["wallet"]
    assert v["balanceSats"] == 250_000_000, "2.5 BTC"


def test_each_key_lists_its_own_addresses_and_used_ones_and_a_descriptor_its_k_of_n(
    server, jane, monkeypatch
):
    """S1.6.1, S1.6.1.4: each key is listed with the addresses it watches and the used ones
    among them, its own alone; a descriptor with its signatures needed and its keys, an
    extended key or an address with neither."""
    from test_descriptors import TR_XPUB, as_xpub

    multi = (
        f"wsh(sortedmulti(2,[aaaaaaaa/48'/0'/0'/2']{as_xpub(ZPUB)}/<0;1>/*,"
        f"{TR_XPUB}/<0;1>/*,{XPUB}/<0;1>/*))"
    )
    _, v = _synced(jane, monkeypatch, f"{ZPUB}\n{multi}\n{TYPED}")
    got = {k["kind"]: (k["threshold"], k["keyCount"], k["addresses"], k["used"]) for k in v["keys"]}
    assert got == {
        "xpub": (None, None, 24 + 20, 2),  # receive 3 used: receive 0 to 23
        "descriptor": (2, 3, 20 + 20, 0),
        "address": (None, None, 1, 0),
    }


def test_a_chain_shows_its_used_addresses_and_the_ten_past_its_last_used_each_as_last_read(
    server, jane, monkeypatch
):
    """S1.6.1: of a key's chain, the addresses up to ten past its last used one are shown, and
    a typed address always; each with when it was last read."""
    _, v = _synced(jane, monkeypatch, f"{ZPUB}\n{TYPED}")
    shown = {}
    for a in v["addresses"]:
        shown.setdefault(a["chain"], []).append(a["index"])
    assert shown == {0: list(range(14)), 1: list(range(10)), None: [None]}
    assert v["checkedAt"] is not None
    assert {a["checkedAt"] for a in v["addresses"]} == {v["checkedAt"]}, "one read read them all"


def test_a_wallets_version_is_its_own_keys_alone(server, jane):
    """S13.8.6: a wallet's keys carry one version, their own: it goes up with every change to
    them, a key added, taken out or replaced by another, and never with another wallet's
    keys."""
    one = new_account(jane, name="Cold storage", type="crypto-wallet")
    two = new_account(jane, name="Hot", type="crypto-wallet")
    saved(wallet(jane, one["id"], ZPUB))

    def version() -> int:
        return jane.get(f"/ui/api/accounts/{one['id']}/wallet").json()["version"]

    before = version()
    saved(wallet(jane, two["id"], YPUB))
    assert version() == before
    seen = [before]
    for text in (f"{ZPUB}\n{XPUB}", ZPUB, XPUB, YPUB):  # added, taken out, replaced twice
        saved(wallet(jane, one["id"], text))
        seen.append(version())
    assert seen == sorted(set(seen)), f"it went up with each change: {seen}"


def test_a_wallets_keys_changed_on_a_stopped_clock_still_move_its_version(jane):
    """S13.8.6, S12.9: a wallet's keys changed alone move its version and stamp it with the
    save's moment, a stopped clock's included, where the stamp is already that moment."""
    from moolakata import clock

    stopped = dt.datetime(2026, 3, 2, 15, tzinfo=dt.UTC)
    clock.fix(stopped)
    try:
        w = new_account(jane, name="Cold storage", type="crypto-wallet")
        path = f"/ui/api/accounts/{w['id']}"
        seen = [jane.get(path).json()["version"]]
        for text in (ZPUB, f"{ZPUB}\n{XPUB}"):
            saved(wallet(jane, w["id"], text))
            seen.append(jane.get(path).json()["version"])
    finally:
        clock.fix(None)
    assert seen == sorted(set(seen)), f"it went up with each change: {seen}"


def test_an_accounts_save_that_changes_nothing_moves_nothing(jane):
    """S13.8.11: a save of an account as it was, a wallet's or another's, leaves its version
    where it was."""
    for kind in ("checking", "crypto-wallet"):
        a = new_account(jane, name="As it was", type=kind)
        path = f"/ui/api/accounts/{a['id']}"
        before = jane.get(path).json()
        assert saved(edit(jane, "Acct", path, name="As it was"))["version"] == before["version"]
