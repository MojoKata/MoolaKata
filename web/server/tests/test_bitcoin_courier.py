"""A wallet read through Courier, on the server's side (requirements S19.7.2, S1.6.2): Courier's
plain answer checked field by field before anything in it is used, a transaction read in two
batches merged only where one knew what the other did not, the batches sent once each as the
gap limit grows, and Courier's refusals in the wallet's own words, naming Courier when it is
Courier that could not be reached."""

import datetime as dt

import pytest

from moolakata import words
from moolakata.bitcoin import sources
from moolakata.courier.client import CourierError

FIRST = "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
CHANGE = "bc1q8c6fshw2dlwun7ekn9qwf37cu2rn755upcp6el"
OTHER = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"
NOW = 1_780_000_000


def answer(**over) -> dict:
    """Courier's answer for FIRST: one transaction paying it."""
    tx = {
        "height": 900_000,
        "time": NOW,
        "inputs": [{"address": OTHER, "sats": 60_000}],
        "outputs": [{"address": FIRST, "sats": 50_000}],
        "fee": 10_000,
    }
    out = {"height": 900_009, "addresses": {FIRST: ["a" * 64]}, "transactions": {"a" * 64: tx}}
    return {**out, **over}


def tx(**over) -> dict:
    return {**answer()["transactions"]["a" * 64], **over}


def test_a_well_formed_answer_is_taken_whole():
    height, txs, used = sources.check(answer(), [FIRST, CHANGE])
    assert (height, used) == (900_009, {FIRST})
    assert txs["a" * 64] == sources.Read(900_000, NOW, [(OTHER, 60_000)], [(FIRST, 50_000)], 10_000)
    # A bech32 address asked in capitals is the one answered in lower case (S1.6.1.1).
    assert sources.check(answer(), [FIRST.upper()])[2] == {FIRST}


@pytest.mark.parametrize(
    "bad, why",
    [
        ([1], ("reason.bitcoin-not-object", {})),
        (answer(height=True), ("reason.bitcoin-height", {})),
        (answer(height=10**9), ("reason.bitcoin-height", {})),
        (answer(addresses=[]), ("reason.bitcoin-unlisted", {})),
        (answer(transactions=None), ("reason.bitcoin-unlisted", {})),
        (answer(transactions={"A" * 64: tx()}), ("reason.bitcoin-txid", {})),
        (answer(transactions={"a" * 64: []}), ("reason.bitcoin-txid", {})),
        (answer(transactions={"a" * 64: tx(height=900_010)}), ("reason.bitcoin-block-past", {})),
        (answer(transactions={"a" * 64: tx(height="1")}), ("reason.bitcoin-block-past", {})),
        (answer(transactions={"a" * 64: tx(time=5)}), ("reason.bitcoin-block-time", {})),
        (
            answer(transactions={"a" * 64: tx(time=2**40)}),
            ("reason.bitcoin-block-time", {}),
        ),
        (answer(transactions={"a" * 64: tx(fee=-1)}), ("reason.bitcoin-fee", {})),
        (
            answer(transactions={"a" * 64: tx(inputs={})}),
            ("reason.bitcoin-side-not-list", {"side": "inputs"}),
        ),
        (
            answer(transactions={"a" * 64: tx(outputs=[3])}),
            ("reason.bitcoin-side-not-list", {"side": "outputs"}),
        ),
        (
            answer(transactions={"a" * 64: tx(outputs=[{"address": FIRST}])}),
            ("reason.bitcoin-amount-missing", {}),
        ),
        (
            answer(transactions={"a" * 64: tx(inputs=[{"address": FIRST}])}),
            ("reason.bitcoin-amount-missing", {}),
        ),
        (
            answer(transactions={"a" * 64: tx(outputs=[{"address": 3, "sats": 1}])}),
            ("reason.bitcoin-address-not-text", {}),
        ),
        (
            answer(transactions={"a" * 64: tx(outputs=[{"address": "x" * 101, "sats": 1}])}),
            ("reason.bitcoin-address-not-text", {}),
        ),
        (
            answer(
                transactions={"a" * 64: tx(outputs=[{"address": FIRST, "sats": 21 * 10**14 + 1}])}
            ),
            ("reason.bitcoin-amount", {}),
        ),
        (
            answer(transactions={"a" * 64: tx(outputs=[{"address": FIRST, "sats": 1.0}])}),
            ("reason.bitcoin-amount", {}),
        ),
        (answer(addresses={CHANGE: ["a" * 64]}), ("reason.bitcoin-address-unasked", {})),
        (answer(addresses={FIRST: "a"}), ("reason.bitcoin-address-txs", {})),
        (
            answer(addresses={FIRST: ["b" * 64]}),
            ("reason.bitcoin-tx-untouched", {}),
        ),
        (answer(addresses={}), ("reason.bitcoin-tx-unlisted", {})),
    ],
)
def test_an_answer_that_is_not_courier_s_plain_shape_is_refused_whole(bad, why):
    with pytest.raises(sources.SourceError) as e:
        sources.check(bad, [FIRST])
    code, values = why
    assert e.value.code == "state.bitcoin-answer-unusable"
    assert e.value.values == {"why": [words.entry(code, **values)]}


def test_an_answer_listing_an_address_with_a_transaction_of_another_is_refused():
    other = answer(addresses={FIRST: ["a" * 64], CHANGE: ["a" * 64]})
    with pytest.raises(sources.SourceError) as e:
        sources.check(other, [FIRST, CHANGE])
    assert e.value.code == "state.bitcoin-answer-unusable"
    assert e.value.values == {"why": [words.entry("reason.bitcoin-tx-untouched")]}


def test_a_transaction_read_twice_keeps_what_either_knew_and_refuses_what_they_disagree_on():
    first = sources.Read(None, None, [(None, None), (FIRST, 5)], [(CHANGE, 3)], None)
    later = sources.Read(900_000, NOW, [(OTHER, 7), (FIRST, 5)], [(CHANGE, 3)], 9)
    assert first.merged(later) == sources.Read(
        900_000, NOW, [(OTHER, 7), (FIRST, 5)], [(CHANGE, 3)], 9
    )
    assert later.merged(first).fee == 9 and later.merged(first).inputs[0] == (OTHER, 7)
    for clash in (
        sources.Read(1, NOW, [(OTHER, 7)], [(CHANGE, 3)], None),
        sources.Read(1, NOW, [(OTHER, 7), (CHANGE, 5)], [(CHANGE, 3)], None),
        sources.Read(1, NOW, [(OTHER, 7), (FIRST, 6)], [(CHANGE, 3)], None),
    ):
        with pytest.raises(sources.SourceError) as e:
            later.merged(clash)
        assert e.value.code == "state.bitcoin-answer-unusable"
        assert e.value.values == {"why": [words.entry("reason.bitcoin-read-twice")]}


def test_a_fee_is_worked_out_when_courier_does_not_say_it_and_every_input_is_known():
    txs = {
        "a" * 64: sources.Read(9, NOW, [(FIRST, 10_000), (OTHER, 5_000)], [(OTHER, 14_000)], None),
        "b" * 64: sources.Read(9, NOW, [(FIRST, 10_000), (None, None)], [(OTHER, 9_000)], None),
    }
    got = {t.txid: t for t in sources.effects(txs, 9, {FIRST})}
    assert (got["a" * 64].net, got["a" * 64].fee) == (-10_000, 1_000)
    # An input of someone else's the source could not say: the fee is not made up.
    assert (got["b" * 64].net, got["b" * 64].fee) == (-10_000, 0)


class Calls:
    """Courier's `bitcoin` call as the server makes it: each body kept, each answered by
    `answer(body)`."""

    def __init__(self, answer) -> None:
        self.bodies: list[dict] = []
        self.answer = answer

    def __call__(self, body):
        self.bodies.append(body)
        return self.answer(body)


@pytest.mark.parametrize(
    "cfg, wait",
    [
        (sources.Config(kind="bitcoinNode", host="node.lan"), sources.NODE_READ_SECONDS),
        (sources.Config(kind="electrum", host="node.lan"), None),
        (sources.Config(), None),
    ],
)
def test_only_a_nodes_read_waits_past_the_clients_20_seconds(monkeypatch, cfg, wait):
    """S1.6.2.3: a node answers its import of new addresses only once it has rescanned, so its
    read waits for Courier's wait on it; every other read and Test keep the client's own."""
    waits = []

    def call(src, body, read_seconds=None):
        waits.append(read_seconds)
        return {"height": 5} if body.get("test") else answer(addresses={}, transactions={})

    monkeypatch.setattr(sources.CourierSource, "_call", call)
    src = sources.CourierSource(None, cfg, "moolakata-0123456789abcdef")
    src.history([FIRST])
    src.test()
    assert waits == [wait, None]
    assert sources.NODE_READ_SECONDS > 600


def test_each_address_is_sent_once_in_batches_and_every_answer_is_the_history(monkeypatch):
    addresses = [f"1{'A' * 30}{i:03d}" for i in range(250)]  # any text, as Courier is a stand-in
    addresses[0] = FIRST

    def answered(body):
        if FIRST in body["addresses"]:
            return answer(height=900_009)
        return {"height": 900_012, "addresses": {}, "transactions": {}}

    calls = Calls(answered)
    monkeypatch.setattr(sources.CourierSource, "_call", lambda src, body, *a: calls(body))
    src = sources.CourierSource(None, sources.Config())
    (t,) = src.history(addresses)
    assert [len(b["addresses"]) for b in calls.bodies] == [100, 100, 50]
    assert all(
        b["source"] == {"kind": "esplora", "url": sources.DEFAULT_ESPLORA} for b in calls.bodies
    )
    # The tip is the latest any batch saw.
    assert (t.net, t.confirmations, t.addresses) == (50_000, 13, {FIRST})
    # The next round sends only what was derived since.
    more = [f"3{'B' * 30}{i:03d}" for i in range(3)]
    assert len(src.history(addresses + more)) == 1
    assert calls.bodies[-1]["addresses"] == more and len(calls.bodies) == 4
    assert src.history(addresses + more) and len(calls.bodies) == 4


def _error(code: str, message: str = "", **detail) -> CourierError:
    return CourierError(code, 403, {"code": code, **detail}, said=message)


@pytest.mark.parametrize(
    "error, kind, words",
    [
        (
            _error("bitcoin-source-http-refused", "mempool.space answered 503."),
            sources.SourceError,
            ("entry.words", {"words": "mempool.space answered 503."}),
        ),
        (_error("source-silent"), sources.SourceError, ("state.bitcoin-no-answer", {})),
        (
            _error("node-password-elsewhere", "set for old.lan", host="node.lan", bound="old.lan"),
            sources.SourceError,
            ("state.bitcoin-password-unset", {}),
        ),
        (
            _error("locked", "Courier is locked."),
            sources.SourceError,
            ("state.bitcoin-courier-locked", {}),
        ),
        (
            CourierError("unreachable", said="Courier cannot be reached at https://courier:37376."),
            sources.SourceError,
            (
                "state.bitcoin-courier-unreached",
                {
                    "why": [
                        {
                            "code": "entry.words",
                            "values": {
                                "words": "Courier cannot be reached at https://courier:37376."
                            },
                        }
                    ]
                },
            ),
        ),
        (
            _error("bitcoin-source-missing", "A bitcoin call names its source."),
            sources.SourceError,
            (
                "state.bitcoin-courier-refused",
                {
                    "code": "bitcoin-source-missing",
                    "why": [
                        {
                            "code": "entry.words",
                            "values": {"words": "A bitcoin call names its source."},
                        }
                    ],
                },
            ),
        ),
    ],
)
def test_a_refusal_of_courier_s_is_the_wallets_failure_in_its_own_words(error, kind, words):
    got = sources._refused(error)
    assert type(got) is kind and (got.code, got.values) == words


def test_a_changed_certificate_is_kept_only_as_a_fingerprint():
    got = sources._refused(_error("certificate-untrusted", "changed", certificate="ab" * 32))
    assert isinstance(got, sources.CertificateChanged) and got.sha256 == "ab" * 32
    hostile = sources._refused(_error("certificate-unconfirmed", "", certificate="<b>x</b>"))
    assert hostile.sha256 == "" and hostile.code == "state.bitcoin-certificate-changed"


@pytest.mark.parametrize(
    "cfg, said, words",
    [
        (sources.Config(), {"height": 919_402}, "Esplora answered: block 919,402"),
        (
            sources.Config(kind="bitcoinNode", host="node.lan"),
            {"height": 5},
            "The Bitcoin node answered: block 5",
        ),
        (
            sources.Config(kind="stub"),
            {"height": 919_402},
            "The stub source answered: block 919,402",
        ),
        (
            sources.Config(kind="electrum", host="node.lan", tls=False),
            {"height": 7, "server": "Fulcrum 1.11", "certificate": "ab" * 32},
            "Fulcrum 1.11 answered: block 7",
        ),
        (
            sources.Config(kind="electrum", host="node.lan", certSha256="AB" * 32),
            {"height": 7, "server": "Fulcrum\x1b[2J", "certificate": "ab" * 32},
            f"The Electrum server answered: block 7 · certificate SHA-256 {'ab' * 32}",
        ),
        (
            sources.Config(kind="electrum", host="node.lan"),
            {"height": 7, "server": None, "certificate": "ab" * 32},
            f"The Electrum server answered: block 7 · certificate SHA-256 {'ab' * 32} "
            "(not trusted yet: confirm it)",
        ),
        (
            sources.Config(kind="electrum", host="node.lan"),
            {"height": 7, "certificate": "not hex"},
            "The Electrum server answered: block 7",
        ),
    ],
)
def test_test_says_the_chains_height_and_an_electrum_servers_certificate(
    monkeypatch, cfg, said, words
):
    calls = Calls(lambda body: said)
    monkeypatch.setattr(sources.CourierSource, "_call", lambda src, body, *a: calls(body))
    assert sources.CourierSource(None, cfg).test().plain() == words
    assert calls.bodies[0]["test"] is True


def test_a_test_answer_that_is_no_height_is_refused(monkeypatch):
    for said in ([], {"height": -1}):
        monkeypatch.setattr(sources.CourierSource, "_call", lambda src, body, *a, s=said: s)
        with pytest.raises(sources.SourceError) as e:
            sources.CourierSource(None, sources.Config()).test()
        assert e.value.code == "state.bitcoin-answer-unusable"


def test_with_no_courier_confirmed_nothing_is_asked(server):
    src = sources.CourierSource(server, sources.Config())
    with pytest.raises(sources.WaitsForCourier) as e:
        src.history([FIRST])
    assert e.value.code == "state.bitcoin-courier-unpaired"


def test_the_stubs_source_carries_the_servers_moment(monkeypatch):
    from moolakata import clock

    at = dt.datetime(2026, 10, 12, 16, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", at)
    assert sources.Config(kind="stub").body() == {"kind": "stub", "at": at.isoformat()}
    assert sources.Config(kind="stub").hosts() == ([], [])
    electrum = sources.Config(kind="electrum", host="node.lan", certSha256="AB" * 32)
    assert electrum.body()["certificate"] == "ab" * 32
    assert sources.Config(kind="electrum", host="node.lan").body()["certificate"] is None
