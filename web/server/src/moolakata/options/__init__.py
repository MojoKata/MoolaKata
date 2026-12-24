"""Options (requirements S3.2–S3.4, S3.6): contracts as instruments, and what a trade's cash
comes to."""

import datetime as dt
import re
from dataclasses import replace
from decimal import Decimal

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from .. import ids
from ..store.db import read_once
from ..store.entities.accounts import Instrument, OptionContract
from ..store.repos import ledger as repo
from ..store.sortings import ordered

ACTIONS = ("buy-to-open", "sell-to-open", "buy-to-close", "sell-to-close")
CENT = Decimal("0.01")


def symbol(underlying: str, expiry: dt.date, right: str, strike: Decimal) -> str:
    """A contract's symbol as people read it: MSFT 20NOV26 480 P."""
    k = f"{strike.normalize():f}"
    return f"{underlying} {expiry:%d%b%y}".upper() + f" {k} {'C' if right == 'call' else 'P'}"


# An option's symbol as stored (`symbol`): its root, its expiry as DDMMMYY, its strike, C or P.
_STORED = re.compile(
    r"(?<!\S)(\S+) (\d\d)(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d\d) "
    r"(\d+(?:\.\d+)?) ([CP])(?=$|[\s,.;:)])"
)


def shown(text: str) -> str:
    """Text naming a contract, with its symbol as people are shown it (S2.1): the stored
    `AAPL 18DEC26 250 C` reads `AAPL 18 Dec 26 250 C`; any other symbol as it is. For the
    server's own words (refusals, Issues, alerts, activity), never an export, which keeps the
    stored form."""
    return _STORED.sub(lambda m: f"{m[1]} {m[2]} {m[3].capitalize()} {m[4]} {m[5]} {m[6]}", text)


def occ(underlying: str, c: OptionContract) -> str:
    """The contract's OCC ticker, as option data sources name it: O:MSFT261120P00480000."""
    strike = int((c.strike * 1000).to_integral_value())
    side = "C" if c.right == "call" else "P"
    return f"O:{underlying}{c.expiry:%y%m%d}{side}{strike:08d}"


def contract_of(s: Session, instrument_id: str) -> OptionContract | None:
    """An option's contract; None for an instrument that isn't one. A read asks once each."""
    kept = read_once(s, "contracts")
    if kept is not None and instrument_id in kept:
        return kept[instrument_id]
    c = s.scalars(
        select(OptionContract).where(
            OptionContract.instrumentId == instrument_id, OptionContract.deleted == false()
        )
    ).first()
    if kept is not None:
        kept[instrument_id] = c
    return c


def contract(
    s: Session,
    underlying: str,
    right: str,
    strike: Decimal,
    expiry: dt.date,
    multiplier: int = 100,
) -> tuple[Instrument, OptionContract]:
    """The option instrument for these terms, made the first time."""
    under = repo.instrument(s, underlying, None, "equity")
    sym = symbol(under.symbol, expiry, right, strike)
    inst = repo.instrument(s, sym, None, "option")
    c = contract_of(s, inst.id)
    if c is None:
        c = OptionContract(
            id=ids.new_id("OptCt"),
            instrumentId=inst.id,
            underlyingId=under.id,
            right=right,
            strike=strike,
            expiry=expiry,
            multiplier=multiplier,
        )
        s.add(c)
        s.flush()
    if not inst.name:
        inst.name = (
            f"{under.symbol} {'call' if right == 'call' else 'put'} {strike.normalize():f}, "
            f"expiring {expiry:%b %-d, %Y}"
        )
    return inst, c


def opened_against(led, without: frozenset[str] = frozenset()) -> dict[str, Decimal]:
    """The account's trades to open that meet their contract held the other way (S3.2), by
    trade, with the contracts so held (below 0 when short), in the order the lots take them;
    as it stood `without` some of its transactions, to tell which a save or an import made."""
    if without:
        led = replace(led, transactions=[t for t in led.transactions if t.id not in without])
    return led.replay().against


def against_words(held: Decimal) -> tuple[str, str]:
    """How many of a contract the account holds the other way, and which way: `2`, `short`."""
    return f"{abs(held).normalize():f}", "short" if held < 0 else "long"


def cash(action: str, contracts: Decimal, premium: Decimal, fees: Decimal, mult: int) -> Decimal:
    """What a trade does to the account's cash: paid out to buy, received to sell, less fees."""
    gross = (contracts * premium * mult).quantize(CENT)
    if action in ("buy-to-open", "buy-to-close"):
        return -gross - fees
    return gross - fees


# ---------- expiry, assignment and exercise (S3.4, S3.6) ----------


def settle(
    s: Session,
    user_id: str,
    account,
    inst,
    how: str,
    day: dt.date,
    contracts=None,
    *,
    counted: bool = False,
):
    """Record an option's end: expired, assigned (a short one) or exercised (a long one). An
    assignment or exercise also makes the stock trade at the strike, with the premium folded
    into its basis or proceeds as the IRS rules say (S3.4); returns the transactions made.
    `counted` is a count a person gave: none (blank, or no number) is refused as 0 is."""
    from ..errors import refuse
    from ..store.entities.accounts import Lot, Transaction

    c = contract_of(s, inst.id)
    if c is None:
        raise refuse("instrumentId", "not-an-option", "That isn't an option.")
    replay = repo.load(s, account).replay()
    held = replay.quantity(inst.id)
    if not held:
        raise refuse(
            "instrumentId", "nothing-open", "Not open: nothing of it is open in this account."
        )
    # All of them only when the caller says nothing (an automatic expiry); a count given is
    # 1 to those held, a whole number, and 0 or none is refused, not taken for all (R3.11).
    n = abs(held) if contracts is None else Decimal(contracts)
    if (counted and contracts is None) or n <= 0 or n > abs(held) or n != n.to_integral_value():
        raise refuse("contracts", "contracts-invalid", f"At most {abs(held)} contracts.")
    long = held > 0
    if how == "exercise" and not long:
        raise refuse("how", "short-exercise", "A short option is assigned, not exercised.")
    if how == "assign" and long:
        raise refuse("how", "long-assign", "A long option is exercised, not assigned.")
    repo.within_open(account, day)
    made = []
    end = Transaction(
        id=ids.new_id("Txn"),
        accountId=account.id,
        date=day,
        kind=how if how != "expired" else "expire",
        amount=Decimal(0),
        payee=f"{({'expired': 'Expired', 'assign': 'Assigned', 'exercise': 'Exercised'})[how]} "
        f"{inst.symbol}",
        instrumentId=inst.id,
        quantity=n,
        createdById=user_id,
    )
    s.add(end)
    s.flush()
    made.append(end)
    if how == "expired":
        return made
    paid = (c.strike * n * c.multiplier).quantize(CENT)  # the strike on every contract
    buys = (how == "exercise" and c.right == "call") or (how == "assign" and c.right == "put")
    parts = deliverable(s, c, day, account.ownerId)
    extra = ((c.deliverableCash or Decimal(0)) * n).quantize(CENT)
    word = "assigned" if how == "assign" else "exercised"
    given = extra_given = Decimal(0)
    for i, (under, per, weight) in enumerate(parts):
        shares = per * n
        # The strike and the deliverable's cash are spread over its parts by their value
        # that day (S3.10.4); the last takes what rounding leaves of each, so the parts come
        # to all of it. The premium goes into the basis or proceeds as the account is
        # replayed, so an edit to the opening trade follows through (S3.4).
        last = i == len(parts) - 1
        cash = paid - given if last else (paid * weight).quantize(CENT)
        given += cash
        extra_part = extra - extra_given if last else (extra * weight).quantize(CENT)
        extra_given += extra_part
        stock = Transaction(
            id=ids.new_id("Txn"),
            accountId=account.id,
            date=day,
            kind="buy" if buys else "sell",
            amount=-cash if buys else cash,
            payee=f"{'Buy' if buys else 'Sell'} {under.symbol} at {c.strike.normalize():f} "
            f"({word})",
            instrumentId=under.id,
            quantity=shares,
            price=(cash / shares).quantize(Decimal("0.0001")),  # a part has shares (S3.10.2)
            lotMethod=None if buys else account.lotMethod,
            optionTransactionId=end.id,
            createdById=user_id,
        )
        if not buys and extra_part:
            stock.proceedsAdjustment = -extra_part  # cash the deliverable carries goes with it
        s.add(stock)
        s.flush()
        if buys:
            # Cash the deliverable brings comes off the basis.
            s.add(
                Lot(
                    id=ids.new_id("Lot"),
                    accountId=account.id,
                    instrumentId=under.id,
                    transactionId=stock.id,
                    acquiredOn=day,
                    quantity=shares,
                    costBasis=cash - extra_part,
                )
            )
        made.append(stock)
    if extra:
        cash_txn = Transaction(
            id=ids.new_id("Txn"),
            accountId=account.id,
            date=day,
            kind="deposit" if buys else "withdrawal",
            amount=extra if buys else -extra,
            payee=f"Deliverable cash ({word} {inst.symbol})",
            optionTransactionId=end.id,
            createdById=user_id,
        )
        s.add(cash_txn)
        s.flush()
        made.append(cash_txn)
    return made


def deliverable(s: Session, c: OptionContract, day: dt.date, owner: str) -> list:
    """What one contract delivers: (instrument, shares, its share of the value). An adjusted
    contract's parts are weighed by their value that day, or by their shares without prices."""
    import json

    from .. import valuation

    if not c.deliverable:
        return [(s.get(Instrument, c.underlyingId), Decimal(c.multiplier), Decimal(1))]
    rows = [
        (s.get(Instrument, x["instrumentId"]), Decimal(str(x["shares"])))
        for x in json.loads(c.deliverable)
    ]
    found = valuation.prices(s, [i.id for i, _ in rows], day, owner=owner)
    priced = all(i.id in found for i, _ in rows)
    worth = [(i, q, found[i.id].price * q if priced else q) for i, q in rows]
    total = sum(v for _, _, v in worth) or Decimal(1)
    return [(i, q, v / total) for i, q, v in worth]


def expire_due(s: Session, today: dt.date) -> int:
    """Options past their expiry that the underlying's close on the expiry day itself left out
    of the money expire the day after (S3.6); those in the money, or without that day's
    close, wait for the user, who is asked."""
    from ..ledger import types as atypes
    from ..store.entities.accounts import Account

    done = 0
    kinds = [t for t in atypes.GROUPS if atypes.investing(t)]  # only these hold options
    for a in s.scalars(
        ordered(
            select(Account).where(Account.deleted == false(), Account.type.in_(kinds)), "default"
        )
    ):
        replay = repo.load(s, a).replay()
        for iid in replay.positions():
            c = contract_of(s, iid)
            if c is None or c.expiry >= today:
                continue
            close = market_close(s, c, c.expiry)
            if close is None or close[1] != c.expiry:
                continue  # only the expiry day's close decides (S3.6)
            if in_the_money(c, close[0]) or repo.after_closing(a, c.expiry):
                # In the money, the user is asked; in an account closed before its expiry,
                # nothing moves after it closed (S1.2).
                continue
            settle(s, a.ownerId, a, s.get(Instrument, iid), "expired", c.expiry)
            done += 1
    return done


def market_close(s: Session, c: OptionContract, day: dt.date):
    """What a contract delivers, per share of its multiplier, at the market's stored closes of
    the day alone, and the oldest close used: what decides an automatic expiry (S3.6).
    No one's typed price, statement or trade. None without closes."""
    from .. import valuation

    return _worth_a_share(c, lambda ids: valuation.closes(s, ids, day))


def per_share(s: Session, c: OptionContract, day: dt.date | None, owner: str):
    """What a contract delivers, per share of its multiplier, at a day's closes, and the
    oldest close used: the underlying's price, or for an adjusted contract its deliverable's
    value (its shares and cash) divided by the multiplier (S3.10.5). None without closes."""
    from .. import valuation

    return _worth_a_share(c, lambda ids: valuation.prices(s, ids, day, owner=owner))


def _worth_a_share(c: OptionContract, priced):
    """What a contract delivers, per share of its multiplier, at the prices `priced` finds
    for a list of instruments, and the oldest of them; None without one for every part."""
    import json

    if not c.deliverable:
        p = priced([c.underlyingId]).get(c.underlyingId)
        return (p.price, p.asOf) if p is not None else None
    rows = json.loads(c.deliverable)
    found = priced([x["instrumentId"] for x in rows])
    if any(x["instrumentId"] not in found for x in rows):
        return None
    worth = sum(found[x["instrumentId"]].price * Decimal(str(x["shares"])) for x in rows)
    worth += c.deliverableCash or 0
    return worth / c.multiplier, min(found[x["instrumentId"]].asOf for x in rows)


def in_the_money(c: OptionContract, price: Decimal) -> bool:
    return price > c.strike if c.right == "call" else price < c.strike
