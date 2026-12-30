"""Bitcoin moved between the owner's wallets (requirements S1.7.1): a pair turned down is never
proposed again."""

import datetime as dt
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import change, remove, saved
from sqlalchemy import select
from test_accounts import add, new_account
from test_bitcoin_sync import deep

from moolakata import clock
from moolakata.bitcoin import sync
from moolakata.bitcoin import transfers as btcmatch
from moolakata.store.entities.accounts import Account, Lot, Transaction, TransferMatch

T1 = dt.datetime(2026, 3, 2, 15, tzinfo=dt.UTC)


def test_a_pair_turned_down_is_not_proposed_again(server):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    hot = new_account(jane, name="Hot wallet", type="crypto-wallet")["id"]
    cold = new_account(jane, name="Cold storage", type="crypto-wallet")["id"]
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, [deep("a" * 64, T1, -(10_000_000 + 1_000), 1_000)])
        sync.record(s, cold, [deep("a" * 64, T1, 10_000_000, 0)])
        assert btcmatch.propose(s, me) == 1
    [pair] = jane.get("/ui/api/transfers/bitcoin").json()["items"]
    r = jane.post(
        f"/ui/api/transfers/bitcoin/{pair['id']}",
        json={"confirm": False},
        headers={"If-Match": f'"{pair["version"]}"'},
    )
    assert r.status_code == 200 and r.json() == []
    with server.db.tx(unscoped="test: the next read") as s:
        assert btcmatch.propose(s, me) == 0
    assert jane.get("/ui/api/transfers/bitcoin").json()["items"] == []
    again = jane.post(
        f"/ui/api/transfers/bitcoin/{pair['id']}",
        json={"confirm": True},
        headers={"If-Match": f'"{pair["version"] + 1}"'},
    )
    assert again.status_code == 404, "a pair turned down is answered"


def _two_wallets(server, name="jane"):
    make_user(server, name)
    who = sign_in(server, name)
    me = who.get("/ui/api/session").json()["user"]["id"]
    hot = new_account(who, name="Hot wallet", type="crypto-wallet")["id"]
    cold = new_account(who, name="Cold storage", type="crypto-wallet")["id"]
    return who, me, hot, cold


def _side(s, account_id, fit):
    return s.scalars(
        select(Transaction).where(Transaction.accountId == account_id, Transaction.fitId == fit)
    ).one()


SENT = deep("a" * 64, T1, -(10_000_000 + 1_000), 1_000)
GOT = deep("a" * 64, T1, 10_000_000, 0)


def test_two_wallets_sides_pair_by_their_transaction_whatever_their_dates(server):
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        _side(s, cold, "btc:" + "a" * 64).date += dt.timedelta(days=9)
        assert btcmatch.propose(s, me) == 1, "one transaction on the chain: days do not matter"


def test_two_different_transactions_never_pair_however_close(server):
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [deep("b" * 64, T1, 10_000_000, 0)])
        assert btcmatch.propose(s, me) == 0, "the same amount on the same day, but not the same"


def test_a_side_with_no_transaction_on_the_chain_pairs_within_days(server):
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: a wallet read, a line typed") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        line = _side(s, cold, "btc:" + "a" * 64)
        line.fitId = None  # as an exchange's line: no transaction on the chain
        line.date += dt.timedelta(days=btcmatch.DAYS + 1)
        assert btcmatch.propose(s, me) == 0, "past the days"
        line.date -= dt.timedelta(days=1)
        assert btcmatch.propose(s, me) == 1, "within them"


def test_the_same_transaction_in_two_owners_wallets_is_never_paired(server):
    _, jane, hot, _ = _two_wallets(server)
    _, bob, _, bobs = _two_wallets(server, "bob")
    with server.db.tx(unscoped="test: each wallet read") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, bobs, [GOT])
        assert btcmatch.propose(s, jane) == 0
        assert btcmatch.propose(s, bob) == 0


def test_a_new_date_never_changes_a_pair_proposed_or_confirmed(server):
    who, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        assert btcmatch.propose(s, me) == 1
    [pair] = who.get("/ui/api/transfers/bitcoin").json()["items"]
    with server.db.tx(unscoped="test: re-dated, as a time zone correction does") as s:
        _side(s, hot, "btc:" + "a" * 64).date -= dt.timedelta(days=1)
        assert btcmatch.propose(s, me) == 0
    assert [p["id"] for p in who.get("/ui/api/transfers/bitcoin").json()["items"]] == [pair["id"]]
    r = who.post(
        f"/ui/api/transfers/bitcoin/{pair['id']}",
        json={"confirm": True},
        headers={"If-Match": f'"{pair["version"]}"'},
    )
    assert r.status_code == 200
    with server.db.tx(unscoped="test: re-dated again") as s:
        _side(s, cold, "btc:" + "a" * 64).date += dt.timedelta(days=2)
        assert btcmatch.propose(s, me) == 0
        matches = s.scalars(select(TransferMatch).where(TransferMatch.ownerId == me)).all()
        assert [(m.id, m.state) for m in matches] == [(pair["id"], "confirmed")]


def test_a_pair_turned_down_frees_both_sides_to_pair_with_another(server):
    """Turned down, a pair is never proposed again, but its sides may still pair otherwise
    (S1.7.1): coins sent to an exchange pair with its next line of the same amount."""
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: a wallet read, an exchange's lines") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT, deep("b" * 64, T1 + dt.timedelta(days=1), 10_000_000, 0)])
        _side(s, hot, "btc:" + "a" * 64).fitId = None  # the exchange's side: none on the chain
        assert btcmatch.propose(s, me) == 1
        [first] = s.scalars(select(TransferMatch).where(TransferMatch.ownerId == me)).all()
        assert first.inId == _side(s, cold, "btc:" + "a" * 64).id, "the nearer day first"
        btcmatch.reject(s, first)
        assert btcmatch.propose(s, me) == 1
        [then] = btcmatch.pending(s, me)
        assert (then.outId, then.inId) == (first.outId, _side(s, cold, "btc:" + "b" * 64).id)


def test_an_owners_sides_taken_are_those_of_their_own_live_pairs_not_turned_down(server):
    """A side in a pair proposed or confirmed is taken; one in a pair turned down or deleted, or
    in another owner's pair, isn't."""
    _, me, hot, cold = _two_wallets(server)
    _, bob, bobs_hot, bobs_cold = _two_wallets(server, "bob")
    sent = {c: deep(c * 64, T1, -(10_000_000 + 1_000), 1_000) for c in "abcd"}
    got = {c: deep(c * 64, T1, 10_000_000, 0) for c in "abcd"}
    with server.db.tx(unscoped="test: each wallet read") as s:
        sync.record(s, hot, [sent[c] for c in "abcd"])
        sync.record(s, cold, [got[c] for c in "abcd"])
        sync.record(s, bobs_hot, [sent["a"]])
        sync.record(s, bobs_cold, [got["a"]])
        assert btcmatch.propose(s, me) == 4 and btcmatch.propose(s, bob) == 1
        pairs = {
            s.get(Transaction, m.outId).fitId[4:5]: m
            for m in s.scalars(select(TransferMatch).where(TransferMatch.ownerId == me))
        }
        btcmatch.confirm(s, me, pairs["b"])
        btcmatch.reject(s, pairs["c"])
        pairs["d"].mark_deleted(me)
        s.flush()
        assert btcmatch._taken(s, me) == {pairs[c].outId for c in "ab"} | {
            pairs[c].inId for c in "ab"
        }


def test_a_rows_transaction_on_the_chain_is_its_txid_and_none_for_any_other_line(server):
    """A wallet's row records its transaction as `btc:<txid>`; a fee's rows (`btcfee:`), an
    import's line and a typed one have none."""
    _, _, hot, _ = _two_wallets(server)
    with server.db.tx(unscoped="test: a wallet read") as s:
        sync.record(s, hot, [SENT])
        rows = s.scalars(select(Transaction).where(Transaction.accountId == hot)).all()
        assert {t.fitId: btcmatch._chain(t) for t in rows} == {
            "btc:" + "a" * 64: "a" * 64,
            "btcfee:" + "a" * 64: None,
            "btcfeecash:" + "a" * 64: None,
        }
        side = _side(s, hot, "btc:" + "a" * 64)
        for fit in ("FIT-20260302-1", None):
            side.fitId = fit
            assert btcmatch._chain(side) is None, fit


def _exchange_line(s, exchange, tx):
    """An exchange's line of `tx`, as its file has it: no transaction on the chain."""
    sync.record(s, exchange, [tx])
    line = _side(s, exchange, f"btc:{tx.txid}")
    line.fitId = None
    return line


def test_a_side_deleted_or_in_a_wallet_deleted_is_never_proposed(server):
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        got = _side(s, cold, "btc:" + "a" * 64)
        got.mark_deleted(me)
        assert btcmatch.propose(s, me) == 0, "its document deleted"
        got.restore()
        s.get(Account, cold).mark_deleted(me)  # its rows are deleted with it, not marked
        assert btcmatch.propose(s, me) == 0, "the wallet that received deleted"
        s.get(Account, cold).restore()
        assert btcmatch.propose(s, me) == 1


def test_cash_moved_in_and_out_is_never_proposed(server):
    """Only shares, funds or coins are offered as a pair (S1.7.1): a file's send and receive of
    its account's own currency is cash moved, of no instrument and no quantity."""
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: two exchanges' cash lines") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        for t in (_side(s, hot, "btc:" + "a" * 64), _side(s, cold, "btc:" + "a" * 64)):
            t.fitId, t.instrumentId, t.quantity = None, None, None
        assert btcmatch.propose(s, me) == 0


def test_a_pair_deleted_frees_its_sides_but_a_side_linked_stays_linked(server):
    """A pair deleted no longer holds its sides, so they are proposed again; a side already
    linked to its other half, by a pair confirmed, never is, whatever became of the pair."""
    _, me, hot, cold = _two_wallets(server)
    sent = {c: deep(c * 64, T1, -(10_000_000 + 1_000), 1_000) for c in "ab"}
    got = {c: deep(c * 64, T1, 10_000_000, 0) for c in "ab"}
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, list(sent.values()))
        sync.record(s, cold, list(got.values()))
        assert btcmatch.propose(s, me) == 2
        pairs = {
            s.get(Transaction, m.outId).fitId[4:5]: m
            for m in s.scalars(select(TransferMatch).where(TransferMatch.ownerId == me))
        }
        btcmatch.confirm(s, me, pairs["a"])
        for m in pairs.values():
            m.mark_deleted(me)
        s.flush()
        assert btcmatch.propose(s, me) == 1
        [again] = btcmatch.pending(s, me)
        assert (again.outId, again.inId) == (pairs["b"].outId, pairs["b"].inId)


def test_a_side_of_a_pair_deleted_frees_the_other_to_pair_again_at_once(server):
    """A pair is deleted with either of its sides, though its own row stays unmarked; the
    delete proposes the side left again (S1.7.1), so the hourly read, as the server, finds
    nothing more to pair: coins sent whose document was deleted pair with an exchange's line of
    the same amount."""
    who, me, hot, cold = _two_wallets(server)
    exchange = new_account(who, name="Exchange", type="crypto-exchange")["id"]
    with server.db.tx(unscoped="test: both wallets read, an exchange's line") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        assert btcmatch.propose(s, me) == 1
        line = _exchange_line(s, exchange, deep("c" * 64, T1, 10_000_000, 0)).id
        sent, got = _side(s, hot, "btc:" + "a" * 64).id, _side(s, cold, "btc:" + "a" * 64).id
    saved(remove(who, "Txn", who.get(f"/ui/api/transactions/{got}").json()))
    with server.db.tx(unscoped="test: the hourly read") as s:
        [first] = s.scalars(select(TransferMatch).where(TransferMatch.inId == got)).all()
        assert not first.deleted, "deleted with its side, not marked"
        assert btcmatch.propose(s, me) == 0, "proposed already, by the delete"
    [pair] = who.get("/ui/api/transfers/bitcoin").json()["items"]
    assert (pair["fromAccount"], pair["toAccount"]) == ("Hot wallet", "Exchange")
    with server.db.read(unscoped="test: the pair made") as s:
        assert s.get(TransferMatch, pair["id"]).outId == sent
        assert s.get(TransferMatch, pair["id"]).inId == line


def test_a_side_in_a_pair_proposed_is_never_proposed_with_another(server):
    who, me, hot, cold = _two_wallets(server)
    exchange = new_account(who, name="Exchange", type="crypto-exchange")["id"]
    with server.db.tx(unscoped="test: both wallets read, an exchange's line") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        assert btcmatch.propose(s, me) == 1
        _exchange_line(s, exchange, deep("c" * 64, T1, 10_000_000, 0))
        assert btcmatch.propose(s, me) == 0, "the coins sent are already in a pair"


def test_coins_sent_pair_with_their_own_transaction_before_a_line_with_none(server):
    """A wallet's send pairs with the document of the same transaction on the chain, though a
    line with none (an exchange's) of the same amount is nearer in days."""
    who, me, hot, cold = _two_wallets(server)
    exchange = new_account(who, name="Exchange", type="crypto-exchange")["id"]
    with server.db.tx(unscoped="test: both wallets read, an exchange's line") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        _side(s, cold, "btc:" + "a" * 64).date += dt.timedelta(days=2)
        _exchange_line(s, exchange, deep("c" * 64, T1, 10_000_000, 0))
        assert btcmatch.propose(s, me) == 1
        [pair] = btcmatch.pending(s, me)
        assert pair.inId == _side(s, cold, "btc:" + "a" * 64).id


def test_a_line_with_no_transaction_pairs_only_the_same_amount_in_another_account(server):
    """A side with no transaction on the chain pairs only with the same quantity of the same
    coin, in another account: never with coins of another amount, nor with its own account's,
    nor, its quantity unknown (a file without it), with any amount at all."""
    who, me, hot, cold = _two_wallets(server)
    exchange = new_account(who, name="Exchange", type="crypto-exchange")["id"]
    _, bob, bobs_hot, bobs_cold = _two_wallets(server, "bob")
    one = deep("a" * 64, T1, -(100_000_000 + 1_000), 1_000)  # 1 BTC sent
    with server.db.tx(unscoped="test: a wallet read, lines with no transaction") as s:
        sync.record(s, hot, [one])
        sync.record(s, cold, [deep("b" * 64, T1, 50_000_000, 0)])
        _side(s, cold, "btc:" + "b" * 64).fitId = None
        assert btcmatch.propose(s, me) == 0, "half the amount"
        sync.record(s, hot, [deep("c" * 64, T1, 100_000_000, 0)])
        _side(s, hot, "btc:" + "c" * 64).fitId = None
        assert btcmatch.propose(s, me) == 0, "the same amount, in the same account"
        line = _exchange_line(s, exchange, deep("d" * 64, T1, 100_000_000, 0))
        line.quantity = None
        assert btcmatch.propose(s, me) == 0, "a line received of no quantity"
    with server.db.tx(unscoped="test: the other way") as s:
        sync.record(s, bobs_cold, [deep("e" * 64, T1, 100_000_000, 0)])  # 1 BTC received
        sync.record(s, bobs_hot, [one])
        sent = _side(s, bobs_hot, "btc:" + "a" * 64)
        sent.fitId, sent.quantity = None, None
        assert btcmatch.propose(s, bob) == 0, "a line sent of no quantity"


@pytest.mark.parametrize("quantity", [None, D(0)], ids=["none", "0"])
def test_lines_that_moved_no_quantity_are_never_proposed_as_a_pair(server, quantity):
    """S1.7.1: a line sent and a line received of the same coin, in two accounts on the same
    day, moved nothing when neither has a quantity, or both have 0: never a pair."""
    who, me, _, _ = _two_wallets(server)
    one = new_account(who, name="Exchange", type="crypto-exchange")["id"]
    two = new_account(who, name="Another exchange", type="crypto-exchange")["id"]
    with server.db.tx(unscoped="test: two exchanges' lines") as s:
        sent = _exchange_line(s, one, deep("a" * 64, T1, -(100_000_000 + 1_000), 1_000))
        got = _exchange_line(s, two, deep("b" * 64, T1, 100_000_000, 0))
        assert btcmatch.propose(s, me) == 1, "with their quantities, they pair"
        s.delete(s.scalars(select(TransferMatch)).one())
        s.flush()
        sent.quantity = got.quantity = quantity
        assert btcmatch.propose(s, me) == 0


def test_each_side_pairs_once_however_many_match_it(server):
    """Three sends of an amount and two documents of it, none of the sends with a transaction on
    the chain: two pairs, each document in one, and the third send waits."""
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: lines with no transaction, a wallet read") as s:
        sync.record(s, hot, [deep(c * 64, T1, -(10_000_000 + 1_000), 1_000) for c in "abc"])
        for c in "abc":
            _side(s, hot, f"btc:{c * 64}").fitId = None
        sync.record(s, cold, [deep(c * 64, T1, 10_000_000, 0) for c in "de"])
        assert btcmatch.propose(s, me) == 2
        pairs = btcmatch.pending(s, me)
        assert sorted(m.inId for m in pairs) == sorted(
            _side(s, cold, f"btc:{c * 64}").id for c in "de"
        )
        assert len({m.outId for m in pairs}) == 2


def test_a_pair_shows_the_coins_moved_in_sats_and_in_bitcoin(server):
    who, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: both wallets read") as s:
        sync.record(s, hot, [deep("a" * 64, T1, -(150_000_000 + 1_000), 1_000)])
        sync.record(s, cold, [deep("a" * 64, T1, 150_000_000, 0)])
        assert btcmatch.propose(s, me) == 1
    [pair] = who.get("/ui/api/transfers/bitcoin").json()["items"]
    assert (pair["sats"], pair["quantity"], pair["symbol"]) == (150_000_000, "1.5", "BTC")


@pytest.fixture
def at():
    """The server's clock set where a test needs it, and released after."""
    yield clock.fix
    clock.fix(None)


def test_a_pair_confirmed_opens_the_lots_the_shares_left_with_in_place_of_the_documents(server, at):
    """S1.7.1, S2.2: confirmed, the shares arrive as the lots they left with, each with its day
    and basis, one without a basis still missing it; the document's own lot is deleted by the one
    who confirmed, one it lost before keeps its deletion, and no other lot changes."""
    before, then = (dt.datetime(2026, 2, d, 12, tzinfo=dt.UTC) for d in (1, 2))
    at(before)
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    schwab = new_account(jane, name="Schwab", type="brokerage")["id"]
    fid = new_account(jane, name="Fidelity", type="brokerage", mask="2222")["id"]
    add(jane, schwab, "15000.00", "2019-01-02", kind="deposit")
    add(jane, schwab, "-15000.00", "2019-03-04", kind="buy", symbol="VTI", quantity="100",
        price="150", fees="0")  # fmt: skip
    # Moved in with no basis: a lot that arrives still missing one.
    add(jane, schwab, "0.00", "2020-05-01", kind="transfer-in", symbol="VTI", quantity="50",
        fees="0")  # fmt: skip
    add(jane, schwab, "0.00", "2026-01-09", kind="transfer-out", symbol="VTI", quantity="150",
        fees="0")  # fmt: skip
    typed = [{"acquiredOn": "2018-01-02", "quantity": q, "costBasis": "1"} for q in ("140", "10")]
    into = add(jane, fid, "0.00", "2026-01-10", kind="transfer-in", symbol="VTI",
               quantity="150", fees="0", transferLots=typed)  # fmt: skip
    into = jane.get(f"/ui/api/transactions/{into['id']}").json()
    saved(change(jane, "Txn", into, confirm=True, transferLots=[{**typed[0], "quantity": "150"}]))
    at(then)
    with server.db.tx(unscoped="test: the pair confirmed") as s:
        [pair] = btcmatch.pending(s, me)
        btcmatch.confirm(s, me, pair)
    with server.db.read(unscoped="test: the lots read") as s:
        lots = s.scalars(select(Lot).where(Lot.transactionId == into["id"])).all()
        live = sorted((x for x in lots if not x.deleted), key=lambda x: x.acquiredOn)
        assert [
            (x.accountId, x.acquiredOn, x.quantity, x.costBasis, x.basisMissing) for x in live
        ] == [
            (fid, dt.date(2019, 3, 4), D("100"), D("15000.00"), False),
            (fid, dt.date(2020, 5, 1), D("50"), None, True),
        ]
        gone = sorted(
            (x.quantity, x.deletedAt.replace(tzinfo=dt.UTC), x.deletedById)
            for x in lots
            if x.deleted
        )
        assert gone == [(D("10"), before, me), (D("150"), then, me)]
        theirs = s.scalars(select(Lot).where(Lot.accountId == schwab)).all()
        assert len(theirs) == 2 and not any(x.deleted for x in theirs), "no other lot changes"


def test_a_lot_moved_on_whose_day_bought_is_missing_arrives_still_missing_it(server):
    """S2.2: what is known of a lot goes with it wherever it goes; S1.7.1: a pair confirmed
    arrives with the lots it left with. Shares moved in without their lots, then moved on, arrive
    still missing their day bought: their lots aren't shown as typed, and the day they first
    arrived is no day bought."""
    from moolakata.ui.transactions import _lots_of

    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    schwab = new_account(jane, name="Schwab", type="brokerage")["id"]
    fid = new_account(jane, name="Fidelity", type="brokerage", mask="2222")["id"]
    add(jane, schwab, "0.00", "2020-05-01", kind="transfer-in", symbol="VTI", quantity="50",
        fees="0")  # fmt: skip
    add(jane, schwab, "0.00", "2026-01-09", kind="transfer-out", symbol="VTI", quantity="50",
        fees="0")  # fmt: skip
    into = add(jane, fid, "0.00", "2026-01-10", kind="transfer-in", symbol="VTI", quantity="50",
               fees="0")  # fmt: skip
    with server.db.tx(unscoped="test: the pair confirmed") as s:
        [pair] = btcmatch.pending(s, me)
        btcmatch.confirm(s, me, pair)
    with server.db.read(unscoped="test: the lots read") as s:
        live = s.scalars(
            select(Lot).where(Lot.transactionId == into["id"], Lot.deleted.is_(False))
        ).all()
        assert [(x.quantity, x.basisMissing, x.acquiredMissing) for x in live] == [
            (D("50"), True, True)
        ]
        # As an edit of the transfer reads its lots: none typed while a day bought is missing.
        assert _lots_of(s, s.get(Transaction, into["id"])) is None


def test_an_edit_of_a_confirmed_document_keeps_the_lots_it_carried_in(server):
    """S1.7.1, S2.2: the document of a pair confirmed holds the lots its shares left with; an edit
    of something else (its memo) as a dialog sends it leaves them as they are."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    schwab = new_account(jane, name="Schwab", type="brokerage")["id"]
    fid = new_account(jane, name="Fidelity", type="brokerage", mask="2222")["id"]
    add(jane, schwab, "15000.00", "2019-01-02", kind="deposit")
    add(jane, schwab, "-10000.00", "2019-03-04", kind="buy", symbol="VTI", quantity="100",
        price="100", fees="0")  # fmt: skip
    add(jane, schwab, "-4000.00", "2020-03-04", kind="buy", symbol="VTI", quantity="20",
        price="200", fees="0")  # fmt: skip
    add(jane, schwab, "0.00", "2026-01-09", kind="transfer-out", symbol="VTI", quantity="120",
        fees="0")  # fmt: skip
    into = add(jane, fid, "0.00", "2026-01-10", kind="transfer-in", symbol="VTI",
               quantity="120", fees="0")  # fmt: skip
    with server.db.tx(unscoped="test: the pair confirmed") as s:
        [pair] = btcmatch.pending(s, me)
        btcmatch.confirm(s, me, pair)

    def lots():
        with server.db.read(unscoped="test: the lots read") as s:
            return sorted(
                (x.acquiredOn, x.quantity, x.costBasis, x.acquiredMissing)
                for x in s.scalars(
                    select(Lot).where(Lot.transactionId == into["id"], Lot.deleted.is_(False))
                )
            )

    carried = [
        (dt.date(2019, 3, 4), D("100"), D("10000.00"), False),
        (dt.date(2020, 3, 4), D("20"), D("4000.00"), False),
    ]
    assert lots() == carried
    read = jane.get(f"/ui/api/transactions/{into['id']}").json()
    saved(change(jane, "Txn", read, memo="Moved to Fidelity"))
    assert lots() == carried


def test_a_line_of_no_instrument_is_cash_and_never_a_pair_whatever_its_quantity(server):
    """Only shares, funds or coins are offered as a pair (S1.7.1): a send and a document of no
    instrument are cash moved, even with a quantity on them (no save makes one)."""
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: two lines of no instrument, each with a quantity") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        for t in (_side(s, hot, "btc:" + "a" * 64), _side(s, cold, "btc:" + "a" * 64)):
            t.instrumentId = None
        s.flush()
        assert btcmatch.propose(s, me) == 0


def test_the_oldest_sends_pair_first_and_the_latest_waits(server):
    """Three sends of an amount on three days and two documents of it, none with a transaction
    on the chain, all within days: the sends pair oldest first, so the latest waits."""
    _, me, hot, cold = _two_wallets(server)
    with server.db.tx(unscoped="test: lines with no transaction, a wallet read") as s:
        sync.record(s, hot, [deep(c * 64, T1, -(10_000_000 + 1_000), 1_000) for c in "abc"])
        sends = {}
        for n, c in enumerate("abc"):
            t = _side(s, hot, f"btc:{c * 64}")
            t.fitId, t.date = None, T1.date() - dt.timedelta(days=2 - n)
            sends[t.id] = c
        sync.record(s, cold, [deep(c * 64, T1, 10_000_000, 0) for c in "de"])
        s.flush()
        assert btcmatch.propose(s, me) == 2
        assert sorted(sends[m.outId] for m in btcmatch.pending(s, me)) == ["a", "b"]


def test_the_pairs_waiting_are_the_owners_own(server):
    """Read without a person's scope, an owner's pairs waiting are theirs alone, not another
    owner's (S1.7.1)."""
    _, me, hot, cold = _two_wallets(server)
    _, bob, bhot, bcold = _two_wallets(server, "bob")
    with server.db.tx(unscoped="test: each owner's wallets read") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        sync.record(s, bhot, [deep("b" * 64, T1, -(10_000_000 + 1_000), 1_000)])
        sync.record(s, bcold, [deep("b" * 64, T1, 10_000_000, 0)])
        assert btcmatch.propose(s, me) == 1 and btcmatch.propose(s, bob) == 1
        assert [m.outId for m in btcmatch.pending(s, me)] == [_side(s, hot, "btc:" + "a" * 64).id]


def test_a_send_of_a_pair_deleted_frees_its_document_to_pair_again_at_once(server):
    """S1.7.1: a pair goes with its send too: the delete proposes the document left again, here
    with an exchange's send of the same amount."""
    who, me, hot, cold = _two_wallets(server)
    exchange = new_account(who, name="Exchange", type="crypto-exchange")["id"]
    with server.db.tx(unscoped="test: both wallets read, an exchange's send") as s:
        sync.record(s, hot, [SENT])
        sync.record(s, cold, [GOT])
        assert btcmatch.propose(s, me) == 1
        line = _exchange_line(s, exchange, deep("c" * 64, T1, -(10_000_000 + 1_000), 1_000)).id
        sent, got = _side(s, hot, "btc:" + "a" * 64).id, _side(s, cold, "btc:" + "a" * 64).id
    saved(remove(who, "Txn", who.get(f"/ui/api/transactions/{sent}").json()))
    [pair] = who.get("/ui/api/transfers/bitcoin").json()["items"]
    assert (pair["fromAccount"], pair["toAccount"]) == ("Exchange", "Cold storage")
    with server.db.read(unscoped="test: the pair made") as s:
        assert (s.get(TransferMatch, pair["id"]).outId, s.get(TransferMatch, pair["id"]).inId) == (
            line,
            got,
        )
