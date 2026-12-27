"""Option trades (requirements S3.2, S3.3): the four opening and closing trades, recorded with
the contract they are in."""

import datetime as dt
from dataclasses import replace
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BeforeValidator, WithJsonSchema
from sqlalchemy import select

from .. import access, activity, money, options, washes
from ..errors import REQUIRED, FieldError, Problem, not_of_kind, refuse, refuse_all, text_problems
from ..ledger import types as atypes
from ..said import said
from ..store.entities.accounts import Account, CorporateAction, Instrument, Transaction
from ..store.repos import ledger as repo
from ..store.sortings import ordered
from ..taxes import closed
from . import save
from .conventions import ExactRoute, IdOf, Model, Money, Quantity
from .deps import Caller, caller, server
from .transactions import TxnOut, shape

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["options"])


def make_trade(ctx, record_id: str, body) -> Transaction:
    """An option trade (S3.2) as a transaction's draft makes it: its kind the trade, `symbol`
    the underlying, `quantity` the contracts and `price` the premium a share, with the
    contract's right, strike, expiry and multiplier; its amount the cash the trade comes to.
    With `instrumentId`, the trade is in that contract as it is, its terms not asked: a
    position's Close… names it so, which reaches an adjusted contract (its own root and
    deliverable, S3.10.2) that no underlying, right, strike and expiry make."""
    s, c = ctx.s, ctx.caller
    e: list[FieldError] = []
    given = None
    if body.instrumentId is not None:
        inst = s.get(Instrument, body.instrumentId)
        given = options.contract_of(s, inst.id) if inst is not None and not inst.deleted else None
        if given is None:
            raise refuse("instrumentId", "not-an-option", "That is not an option.")
    else:
        if body.right not in ("call", "put"):
            e.append(FieldError("right", "right-invalid", "Must be a call or a put."))
        # The underlying is found or made in capitals (repo.instrument): msft is MSFT.
        underlying = (body.symbol or "").strip()
        e += text_problems("symbol", "symbol", underlying, 12)
        if body.strike is None:
            e.append(FieldError("strike", "strike-required", REQUIRED))
        elif body.strike <= 0:
            e.append(FieldError("strike", "strike-not-positive", "Must be more than zero."))
    # A blank is missing, and nothing else is said of it; a value given has each of its
    # problems said (R3.11).
    contracts = body.quantity
    if contracts is None:
        e.append(FieldError("quantity", "contracts-required", REQUIRED))
    else:
        if contracts <= 0:
            e.append(FieldError("quantity", "contracts-not-positive", "Must be more than zero."))
        if contracts != contracts.to_integral_value():
            e.append(
                FieldError(
                    "quantity", "contracts-not-whole", "Must be a whole number of contracts."
                )
            )
    if body.price is None:
        e.append(FieldError("price", "premium-required", REQUIRED))
    elif body.price < 0:
        e.append(FieldError("price", "premium-negative", "Must be zero or more, a share."))
    # A blank is refused, never read as no fees (R3.11): 0 is typed.
    fees = body.fees
    if fees is None:
        e.append(FieldError("fees", "fees-required", REQUIRED))
    elif fees < 0:
        e.append(FieldError("fees", "fees-negative", "Must be zero or more."))
    expiry = given.expiry if given is not None else body.expiry
    if expiry is None:
        e.append(FieldError("expiry", "expiry-required", "This field is required."))
    elif body.kind.endswith("to-open") and expiry < body.date:
        e.append(FieldError("expiry", "expired", "Must be after the trade: it expired before it."))
    # None is a trade that names no multiplier: 100. A 0 typed is refused, never read as 100
    # (R3.11).
    multiplier = 100 if body.multiplier is None else body.multiplier
    if given is None and not 1 <= multiplier <= 10000:
        e.append(
            FieldError(
                "multiplier",
                "multiplier-invalid",
                "Must be the shares a contract delivers, such as 100.",
            )
        )
    # A contract named by its id is traded as it is, its terms not asked; what only another
    # kind of transaction has is no option trade's (S3.2). Sent, each is refused (R3.11).
    others = ("costBasis", "transferLots", "dividendType", "contributionYear",
              "contributionSource", "splitRatio")  # fmt: skip
    terms = ("symbol", "right", "strike", "expiry", "multiplier") if given is not None else ()
    e += not_of_kind({f: getattr(body, f) for f in (*terms, *others)})
    refuse_all(e)
    # The save asked for write on the account before this ran (`save.may_create`).
    a, _ = access.account(s, c.id, body.accountId)
    if not atypes.investing(a.type):
        raise refuse(
            "kind", "kind-needs-investing", "Must be an investing account: options belong in one."
        )
    if given is not None:
        contract = given
    else:
        inst, contract = options.contract(
            s, underlying, body.right, body.strike, body.expiry, multiplier
        )
    if body.kind.endswith("to-close"):
        # What the account held of it at the end of the close's day: a close dated before its
        # open has nothing to close.
        held = repo.load(s, a).replay(body.date).quantity(inst.id)
        want_long = body.kind == "sell-to-close"
        if (want_long and held < contracts) or (not want_long and -held < contracts):
            raise refuse(
                "quantity",
                "nothing-to-close",
                (
                    f"Too many: the account holds {abs(held)} {'long' if held >= 0 else 'short'} "
                    "contracts of it."
                ),
            )
    amount = options.cash(body.kind, contracts, body.price, fees, contract.multiplier)
    if body.amount != amount:
        raise refuse(
            "amount", "amount-mismatch", said("Does not match: the trade comes to {0}.", amount)
        )
    t = Transaction(
        id=record_id,
        accountId=a.id,
        date=body.date,
        kind=body.kind,
        amount=amount,
        payee=(body.payee or "").strip()
        or f"{body.kind.replace('-', ' ').capitalize()} {inst.symbol}",
        memo=body.memo,
        instrumentId=inst.id,
        quantity=contracts,
        price=body.price,
        fees=fees,
        createdById=c.id,
    )
    s.add(t)
    s.flush()
    held_one_way(ctx, t)
    activity.record(
        s,
        "option.traded",
        actor=c.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
    )
    return t


def held_one_way(ctx, t: Transaction, field: str = "kind") -> None:
    """Once every op is in: a contract is held one way at a time (S3.2). A trade to open while
    the account holds it the other way is refused, as is one that leaves a later trade to open
    meeting it so; refused at `field`, the action of a trade."""

    # A save makes one change a record, so the record checked here is never one it deletes.
    def check() -> None:
        s = ctx.s
        led = repo.load(s, s.get(Account, t.accountId))
        now = options.opened_against(led)
        was = options.opened_against(led, frozenset({t.id})) if now else {}
        made = [(i, held) for i, held in now.items() if i not in was]
        if not made:
            return
        tid, held = made[0]
        count, side = options.against_words(held)
        if tid == t.id:
            close = "Buy to Close" if held < 0 else "Sell to Close"
            raise refuse(
                field,
                "held-other-way",
                f"Not this way: this account is {side} {count} of these. Record {close}.",
            )
        raise _left_against(field, led, tid, held)

    ctx.verify(f"held-one-way:{t.id}", check)


def kept_one_way(ctx, t: Transaction) -> None:
    """A delete leaves each contract held one way at a time (S3.2): once every op is in, a
    trade to open that meets its contract held the other way, and didn't before the account's
    first delete of the save, refuses it, naming that trade."""
    if not t.instrumentId or options.contract_of(ctx.s, t.instrumentId) is None:
        return
    s, account = ctx.s, ctx.s.get(Account, t.accountId)
    was = options.opened_against(repo.load(s, account))

    def check() -> None:
        led = repo.load(s, account)
        made = [(i, held) for i, held in options.opened_against(led).items() if i not in was]
        if made:
            raise _left_against(None, led, *made[0])

    ctx.verify(f"kept-one-way:{account.id}", check)


def _left_against(field: str | None, led, tid: str, held: Decimal) -> Problem:
    """The refusal of a change that leaves a later trade to open meeting its contract held
    the other way, naming the trade by its action and day."""
    _, side = options.against_words(held)
    later = next(x for x in led.transactions if x.id == tid)
    verb = "buys" if later.kind == "buy-to-open" else "sells"
    when = f"{later.date:%b} {later.date.day}, {later.date.year}"
    return refuse(
        field,
        "held-other-way",
        (
            f"Not enough held: this would leave the account {side} when it {verb} these "
            f"to open on {when}."
        ),
    )


def moved(ctx, t: Transaction) -> None:
    """Once every op is in: contracts moved in or out (S3.9.1) are whole, and no more move out
    than the account holds at the end of that day, as a close takes (S3.2). Shares moved are
    left as they are."""
    if t.kind not in ("transfer-in", "transfer-out") or not t.instrumentId:
        return
    if options.contract_of(ctx.s, t.instrumentId) is None:
        return

    def check() -> None:
        s = ctx.s
        contracts = abs(t.quantity)
        if contracts != contracts.to_integral_value():
            raise refuse("quantity", "contracts-not-whole", "Must be a whole number of contracts.")
        if t.kind == "transfer-out":
            led = repo.load(s, s.get(Account, t.accountId))
            others = replace(led, transactions=[x for x in led.transactions if x.id != t.id])
            held = others.replay(t.date).quantity(t.instrumentId)
            if held < contracts:
                raise refuse(
                    "quantity",
                    "more-than-held",
                    f"Too many: the account holds {abs(held)} "
                    f"{'long' if held >= 0 else 'short'} contracts of it.",
                )

    ctx.verify(f"moved:{t.id}", check)
    held_one_way(ctx, t, "quantity")


def _count_in(v: object) -> Decimal | None:
    """A count of contracts as sent: one that doesn't read (blank, no number) is None, refused
    at its field in its own words, as 0 is (R3.11)."""
    try:
        return money.parse(v, places=money.QUANTITY_PLACES)
    except money.AmountError:
        return None


class Settle(Model):
    how: str  # expired, assign, exercise
    date: dt.date
    # 1 to those held; never blank for all.
    contracts: Annotated[
        Decimal | None,
        BeforeValidator(_count_in),
        WithJsonSchema({"type": "number", "format": "decimal", "examples": [1]}),
    ] = None


@router.post(
    "/accounts/{account_id}/options/{instrument_id}/settle",
    response_model=list[TxnOut],
    status_code=201,
)
def settle(
    account_id: str,
    instrument_id: str,
    body: Settle,
    request: Request,
    c: Caller = Depends(caller),
    confirm: bool = False,
):
    """An option's end: it expired, was assigned, or was exercised (S3.4, S3.6)."""
    if body.how not in ("expired", "assign", "exercise"):
        raise refuse("how", "how-invalid", "Must be expired, assigned or exercised.")
    with server(request).db.tx(user=c.id) as s:
        a, held = access.account(s, c.id, account_id, "write")
        inst = s.get(Instrument, instrument_id)
        if inst is None or inst.deleted:
            raise refuse("instrumentId", "not-found", "No such option.")
        if confirm:
            closed.confirm(s)
        made = options.settle(s, c.id, a, inst, body.how, body.date, body.contracts, counted=True)
        washes.recompute(s, a.ownerId)
        activity.record(
            s,
            "option.settled",
            actor=c.id,
            subject_kind="account",
            subject_id=a.id,
            owner=a.ownerId,
        )
        return shape(s, c.id, made, {a.id: held})


# ---- Adjusted contracts (S3.10.2) ----


class OpenContract(Model):
    instrumentId: str
    symbol: str
    right: str
    strike: Quantity
    expiry: dt.date
    root: str | None
    held: list[str]  # the accounts it is open in, with how many: "Short 2 in Options"


class Adjustable(Model):
    underlying: str
    underlyingId: str
    contracts: list[OpenContract]


@router.get("/options/adjustable", response_model=list[Adjustable])
def adjustable(request: Request, c: Caller = Depends(caller)):
    """The caller's open contracts, by underlying, that an adjustment from the OCC's memo can
    change: in the accounts they may change."""
    by: dict[str, dict] = {}
    with server(request).db.read(user=c.id) as s:
        for a, p in access.accounts(s, c.id):
            if not p.writable or not atypes.investing(a.type):
                continue
            for iid, qty in repo.load(s, a).replay().positions().items():
                oc = options.contract_of(s, iid)
                if oc is None:
                    continue
                under = s.get(Instrument, oc.underlyingId)
                group = by.setdefault(
                    under.id, {"underlying": under.symbol, "underlyingId": under.id, "c": {}}
                )
                row = group["c"].setdefault(
                    iid,
                    {
                        "instrumentId": iid,
                        "symbol": s.get(Instrument, iid).symbol,
                        "right": oc.right,
                        "strike": oc.strike,
                        "expiry": oc.expiry,
                        "root": oc.root,
                        "held": [],
                    },
                )
                side = "Short" if qty < 0 else "Long"
                row["held"].append(f"{side} {abs(qty).normalize():f} in {a.name}")
    return [
        Adjustable(
            underlying=g["underlying"],
            underlyingId=g["underlyingId"],
            contracts=[OpenContract(**x) for x in g["c"].values()],
        )
        for g in sorted(by.values(), key=lambda g: g["underlying"])
    ]


class DeliverablePart(Model):
    symbol: str
    shares: Quantity


class ContractAdjustment(Model):
    instrumentId: str
    root: str
    strike: Quantity
    deliverable: list[DeliverablePart]
    cash: Money = Decimal(0)


class Adjustment(Model):
    date: dt.date
    contracts: list[ContractAdjustment]


class Adjusted(Model):
    contracts: int
    accounts: int


@router.post("/options/adjust", response_model=Adjusted)
def adjust_contracts(body: Adjustment, request: Request, c: Caller = Depends(caller)):
    """Each open contract to its new root, strike and deliverable, from the OCC's memo; its
    lots carry over in every account the caller may change, nothing sold (S3.10.2)."""
    from ..options import adjust

    if not body.contracts:
        raise refuse("contracts", "contracts-missing", "At least one contract.")
    moved = 0
    touched: set[str] = set()
    with server(request).db.tx(user=c.id) as s:
        # An account closed before the adjustment's day is passed by: nothing moves in it
        # after it closed (S1.2).
        mine = [
            a
            for a, p in access.accounts(s, c.id)
            if p.writable and atypes.investing(a.type) and not repo.after_closing(a, body.date)
        ]
        for i, x in enumerate(body.contracts):
            oc = options.contract_of(s, x.instrumentId)
            if oc is None:
                raise refuse(
                    f"contracts.{i}.instrumentId", "not-an-option", "Must be an open contract."
                )
            root = x.root.strip().upper()
            if not adjust.ADJUSTED_ROOT.match(root) and root != (oc.root or "").upper():
                raise refuse(
                    f"contracts.{i}.root", "root-invalid", "Must be the new root, such as XYZ1."
                )
            if x.strike <= 0:
                raise refuse(
                    f"contracts.{i}.strike", "strike-not-positive", "Must be a strike above 0."
                )
            parts = adjust.check_deliverable(
                s,
                [{"symbol": p.symbol, "shares": p.shares} for p in x.deliverable],
                f"contracts.{i}.deliverable",
            )
            if not parts:
                raise refuse(
                    f"contracts.{i}.deliverable",
                    "deliverable-missing",
                    "This field is required.",
                )
            old = s.get(Instrument, x.instrumentId)
            new, _ = adjust.adjusted_contract(s, oc, root, x.strike, parts, x.cash)
            for a in mine:
                if adjust.carry(s, c.id, a, old, new, Decimal(1), body.date):
                    moved += 1
                    touched.add(a.id)
        for a in mine:
            if a.id in touched:
                activity.record(
                    s,
                    "option.adjusted",
                    actor=c.id,
                    subject_kind="account",
                    subject_id=a.id,
                    owner=a.ownerId,
                )
        s.flush()
        owners = {a.ownerId for a in mine if a.id in touched}
        for o in owners:
            washes.recompute(s, o)
    return Adjusted(contracts=moved, accounts=len(touched))


# ---- Corporate actions (S2.4) ----


class CorporateActionRecord(Model):
    """A corporate action as its dialog's draft saves it (S2.4)."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]
    instrumentId: IdOf("Instr")  # type: ignore[valid-type]
    kind: str  # split, symbol-change, spin-off, merger
    date: dt.date
    ratio: Quantity | None = None  # new shares for each one held
    newSymbol: str | None = None
    basisShare: Quantity | None = None  # a spin-off: the percent of basis that moves
    cashPerShare: Money | None = None  # a merger's cash for each share held
    newPrice: Quantity | None = None  # a new share's price that day, for a merger's cash


class CorporateActionOut(Model):
    id: str
    accountId: str
    instrumentId: str
    symbol: str
    kind: str
    date: dt.date
    ratio: Quantity | None
    newSymbol: str | None
    basisShare: Quantity | None
    cashPerShare: Money | None
    newPrice: Quantity | None
    transactions: list[TxnOut]  # the ones made from it
    version: int


class HeldOn(Model):
    """A holding as it stood on a day, that a corporate action may be recorded on."""

    accountId: str
    accountName: str
    instrumentId: str
    symbol: str
    instrumentClass: str
    side: str  # long or short
    # An option's stock: a split of it reaches the option (S3.10.1).
    underlyingId: str | None = None
    underlyingSymbol: str | None = None


@router.get("/corporate-actions/holdings", response_model=list[HeldOn])
def held_on(request: Request, on: dt.date, c: Caller = Depends(caller)):
    """What the caller's investing accounts held at the end of a day, as the dialog offers it:
    an action recorded late reaches a holding sold since (S2.4.1, S2.8)."""
    out = []
    with server(request).db.read(user=c.id) as s:
        for a, _ in access.accounts(s, c.id):
            if not atypes.investing(a.type):
                continue
            for iid, qty in repo.load(s, a).replay(on).positions().items():
                inst = s.get(Instrument, iid)
                oc = options.contract_of(s, iid)
                under = s.get(Instrument, oc.underlyingId) if oc is not None else None
                out.append(
                    HeldOn(
                        accountId=a.id,
                        accountName=a.name,
                        instrumentId=iid,
                        symbol=inst.symbol,
                        instrumentClass=inst.instrumentClass,
                        side="short" if qty < 0 else "long",
                        underlyingId=under.id if under else None,
                        underlyingSymbol=under.symbol if under else None,
                    )
                )
    return sorted(out, key=lambda h: (h.accountName.lower(), h.symbol))


ACTION_FIELDS = (
    "kind", "date", "ratio", "newSymbol", "basisShare", "cashPerShare", "newPrice"
)  # fmt: skip


def _action_create(ctx, record_id: str, body: CorporateActionRecord) -> None:
    """A split, symbol change, spin-off or merger: lots reshaped or moved, never sold and
    bought again; a merger's cash is a gain only as far as the gain goes."""
    from .. import corporate

    s, c = ctx.s, ctx.caller
    if body.kind not in corporate.KINDS:
        raise refuse("kind", "kind-invalid", "Must be a split, symbol change, spin-off or merger.")
    a, _ = access.account(s, c.id, body.accountId)
    if not atypes.investing(a.type):
        raise refuse(
            "kind", "kind-needs-investing", "Must be an investing account: these belong in one."
        )
    inst = s.get(Instrument, body.instrumentId)
    if inst is None or inst.deleted or inst.instrumentClass == "option":
        raise refuse("instrumentId", "instrument-unknown", "Must be a holding from the list.")
    action = CorporateAction(
        id=record_id,
        accountId=a.id,
        instrumentId=inst.id,
        createdById=c.id,
        **{f: getattr(body, f) for f in ACTION_FIELDS},
    )
    action.newSymbol = (body.newSymbol or "").strip().upper() or None
    s.add(action)
    s.flush()
    made = corporate.record(
        s, c.id, a, inst, body.kind, body.date, body.ratio, action.newSymbol, body.basisShare,
        body.cashPerShare, body.newPrice,
    )  # fmt: skip
    for t in made:
        t.corporateActionId = action.id
    washes.recompute(s, a.ownerId)
    activity.record(
        s,
        "account.corporate-action",
        actor=c.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
        detail={"name": corporate.WORDS[body.kind].lower()},
    )


def _action_editable(ctx, record_id: str) -> CorporateAction:
    action = ctx.s.get(CorporateAction, record_id)
    if action is None or action.deleted:
        raise Problem(404, "not-found", "Not found")
    access.account(ctx.s, ctx.caller.id, action.accountId, "write")
    return action


def _action_current(ctx, action: CorporateAction) -> dict:
    return {
        "accountId": action.accountId,
        "instrumentId": action.instrumentId,
        **{f: getattr(action, f) for f in ACTION_FIELDS},
    }


def _action_update(ctx, action: CorporateAction, body: CorporateActionRecord) -> None:
    raise refuse(
        None,
        "action-fixed",
        "Cannot change a corporate action: delete it, and record it again if it differs.",
    )


def _made_from(s, action_id: str) -> list[Transaction]:
    """The transactions an action made, in the order made (ids are made in order). None of a
    live action's is deleted: deleting one deletes the action (S2.4)."""
    return list(
        s.scalars(
            ordered(
                select(Transaction).where(Transaction.corporateActionId == action_id), "as made"
            )
        )
    )


def _action_delete(ctx, action: CorporateAction) -> None:
    """Undone: its transactions deleted with it, the lots back as they were."""
    from .transactions import delete_txn

    # Read for its account: write on it was asked by `_action_editable` before this ran.
    a, _ = access.account(ctx.s, ctx.caller.id, action.accountId)
    action.mark_deleted(ctx.caller.id)
    for t in _made_from(ctx.s, action.id):
        # Deleting one of a pair deletes the other with it.
        if not t.deleted:
            delete_txn(ctx, t, a)


def _action_read(ctx, record_id: str) -> CorporateActionOut:
    s = ctx.s
    action = s.get(CorporateAction, record_id)
    _, held = access.account(s, ctx.caller.id, action.accountId)
    inst = s.get(Instrument, action.instrumentId)
    return CorporateActionOut(
        id=action.id,
        accountId=action.accountId,
        instrumentId=action.instrumentId,
        symbol=inst.symbol,
        transactions=shape(s, ctx.caller.id, _made_from(s, action.id), {action.accountId: held}),
        version=action.version,
        **{f: getattr(action, f) for f in ACTION_FIELDS},
    )


save.register(
    save.Kind(
        prefix="CorpA",
        entity=CorporateAction,
        fields=CorporateActionRecord,
        create=_action_create,
        editable=_action_editable,
        current=_action_current,
        update=_action_update,
        delete=_action_delete,
        read=_action_read,
    )
)
