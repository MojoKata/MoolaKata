"""A file's row made a transaction (requirements S1.3.2): every field the file gives kept as it
reads, the payee shown with its spaces made single, a trade's fees 0 when the file gives none
(R3.11), a sale's lots chosen by the account's lot method, a deposit to a retirement account a
contribution of its year (S8.6), and a lot made by each buy, reinvestment and reward (S2.2), a
reward's basis its value that day (S8.5)."""

import datetime as dt
from decimal import Decimal as D

from moolakata import ids
from moolakata.importers.parsed import Row
from moolakata.store.entities.accounts import Account, Import, Instrument, Lot
from moolakata.store.repos import ledger

DAY = dt.date(2026, 3, 2)


def _account(s, uid, kind, **kw):
    """An account of `kind` and an import of a file into it."""
    a = Account(id=ids.new_id("Acct"), ownerId=uid, name=kind, type=kind, **kw)
    s.add(a)
    s.flush()
    imp = Import(id=ids.new_id("Imprt"), accountId=a.id, userId=uid, format="ofx",
                 fileName=f"{kind}.ofx", fileHash=kind)  # fmt: skip
    s.add(imp)
    s.flush()
    return a, imp


def _instrument(s, symbol, cls):
    inst = Instrument(id=ids.new_id("Instr"), symbol=symbol, instrumentClass=cls)
    s.add(inst)
    s.flush()
    return inst


def _fields(t):
    return (t.kind, t.amount, t.payee, t.payeeRaw, t.memo, t.fitId, t.quantity, t.price, t.fees,
            t.dividendType, t.splitRatio, t.lotMethod, t.contributionYear)  # fmt: skip


def _lot(s, t):
    lots = s.query(Lot).filter(Lot.transactionId == t.id).all()
    return [(x.accountId, x.instrumentId, x.acquiredOn, x.quantity, x.costBasis, x.basisMissing,
             x.acquiredMissing) for x in lots]  # fmt: skip


def test_a_files_trade_row_is_kept_as_it_reads_with_its_lot(unscoped):
    """S1.3.2, S2.2, R3.11: a trade's fields as the file gives them, its fees 0 when it gives
    none and a dividend's or split's none; a sale takes the account's lot method, a buy none;
    a buy and a reinvestment make a lot of their shares at what they cost."""
    s, uid = unscoped
    a, imp = _account(s, uid, "brokerage", lotMethod="hifo")
    vti = _instrument(s, "VTI", "etf")

    def add(kind, amount, **kw):
        row = Row(date=DAY, kind=kind, amount=D(amount), security="VTI", **kw)
        return ledger._add_row(s, a, uid, imp, row, vti)

    buy = add("buy", "-1004.95", quantity=D(10), price=D(100), fees=D("4.95"), fitId="b1",
              payee="  VANGUARD   TOTAL ", memo="Bought")  # fmt: skip
    plain = add("buy", "-500.00", quantity=D(5), price=D(100))
    sold = add("sell", "300.00", quantity=D(-3), price=D(100))
    again = add("reinvest", "-50.00", quantity=D("0.5"), price=D(100))
    paid = add("dividend", "50.00", dividendType="qualified")
    split = add("split", "0.00", splitRatio=D(2))
    assert [_fields(t) for t in (buy, plain, sold, again, paid, split)] == [
        ("buy", D("-1004.95"), "VANGUARD TOTAL", "  VANGUARD   TOTAL ", "Bought", "b1", D(10),
         D(100), D("4.95"), None, None, None, None),
        ("buy", D("-500.00"), None, None, None, None, D(5), D(100), D(0), None, None, None, None),
        ("sell", D("300.00"), None, None, None, None, D(-3), D(100), D(0), None, None, "hifo",
         None),
        ("reinvest", D("-50.00"), None, None, None, None, D("0.5"), D(100), D(0), None, None, None,
         None),
        ("dividend", D("50.00"), None, None, None, None, None, None, None, "qualified", None, None,
         None),
        ("split", D("0.00"), None, None, None, None, None, None, None, None, D(2), None, None),
    ]  # fmt: skip
    assert {(t.createdById, t.importId, t.accountId, t.instrumentId) for t in (buy, sold)} == {
        (uid, imp.id, a.id, vti.id)
    }
    assert _lot(s, buy) == [(a.id, vti.id, DAY, D(10), D("1004.95"), False, False)]
    assert _lot(s, plain) == [(a.id, vti.id, DAY, D(5), D("500.00"), False, False)]
    assert _lot(s, again) == [(a.id, vti.id, DAY, D("0.5"), D("50.00"), False, False)]
    assert _lot(s, sold) == _lot(s, paid) == _lot(s, split) == []


def test_a_reward_is_a_lot_worth_its_coins_that_day_else_one_without_a_basis(unscoped):
    """S8.5, S2.2: coins received as income make a lot whose basis is their value that day, to
    the cent; with no price that day, the lot's basis is missing."""
    s, uid = unscoped
    a, imp = _account(s, uid, "crypto-exchange")
    btc = _instrument(s, "BTC", "crypto")

    def reward(price):
        row = Row(date=DAY, kind="reward", amount=D("0.00"), security="BTC",
                  quantity=D("0.00512345"), price=price)  # fmt: skip
        return ledger._add_row(s, a, uid, imp, row, btc)

    priced, unpriced = reward(D("43210.98")), reward(None)
    assert (priced.fees, unpriced.fees) == (D(0), D(0))
    assert _lot(s, priced) == [(a.id, btc.id, DAY, D("0.00512345"), D("221.39"), False, False)]
    assert _lot(s, unpriced) == [(a.id, btc.id, DAY, D("0.00512345"), None, True, False)]


def test_a_deposit_to_a_retirement_account_is_a_contribution_of_its_year(unscoped):
    """S8.6: a file's deposit to a retirement account counts toward its own year; a withdrawal
    from one, or a deposit elsewhere, is no contribution."""
    s, uid = unscoped
    ira, ira_imp = _account(s, uid, "ira")
    bank, bank_imp = _account(s, uid, "checking")

    def add(account, imp, kind, amount):
        row = Row(date=DAY, kind=kind, amount=D(amount), payee="Payroll")
        return ledger._add_row(s, account, uid, imp, row, None)

    made = [add(ira, ira_imp, "deposit", "1000.00"), add(ira, ira_imp, "withdrawal", "-100.00"),
            add(bank, bank_imp, "deposit", "500.00")]  # fmt: skip
    assert [t.contributionYear for t in made] == [2026, None, None]
    assert [t.fees for t in made] == [None, None, None]
