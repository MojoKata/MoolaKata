"""Loans (requirements S1.9): a loan account's terms, its schedule and summary, payments
recorded or linked from a bank account and split by the schedule, and the servicer's balance
against the computed one."""

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import false, func, or_, select

from .. import access, activity, assets, clock, exactjson, loans
from ..access import Perms
from ..errors import FieldError, Problem, not_of_kind, refuse
from ..ledger import transfers
from ..loans import payoff
from ..projections import assumptions
from ..said import said
from ..store.entities.accounts import (
    Account,
    Category,
    Loan,
    PayoffPlan,
    Transaction,
)
from ..store.entities.assets import Item
from ..store.sortings import ordered, sort_key
from . import save
from .conventions import (
    ExactRoute,
    IdOf,
    Model,
    Money,
    Rate,
    Ratio,
    ResetRate,
    SaidText,
)
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["loans"])


class Reset(Model):
    date: dt.date
    rate: ResetRate


class Recast(Model):
    date: dt.date
    fee: Money = Decimal(0)


class TermsIn(Model):
    principal: Money
    startDate: dt.date
    termMonths: int
    rate: Rate
    method: str = "amortized"
    payment: Money | None = None
    escrowTax: Money | None = None
    escrowInsurance: Money | None = None
    pmi: Money | None = None
    drawMonths: int | None = None
    resets: list[Reset] = Field(default_factory=list)
    recasts: list[Recast] = Field(default_factory=list)
    originalValue: Money | None = None
    # A mortgage's points (S1.9.6): the amount, the day paid, and `purchase` or `refinance`.
    points: Money | None = None
    pointsPaidOn: dt.date | None = None
    pointsPurpose: str | None = None
    securedById: str | None = None  # the property or vehicle it is secured by
    # How its payments count in budgets (S1.9.7): split by the schedule, each part in the
    # category named for it, or whole in `budgetCategoryId`. The parts' are kept while whole.
    budgetCounting: str = "split"
    budgetCategoryId: str | None = None
    interestCategoryId: str | None = None
    escrowCategoryId: str | None = None
    pmiCategoryId: str | None = None
    feesCategoryId: str | None = None
    principalCategoryId: str | None = None
    # A payment day with none recorded (S1.9.3): `recorded` here, so it is missed; `assumed`
    # as scheduled; none: Automatic.
    paymentsMode: str | None = None


class ResetView(Model):
    date: dt.date
    rate: ResetRate


class RecastView(Model):
    date: dt.date
    fee: Money


class TermsOut(Model):
    # Its own models for the dated rows, so the contract has one schema for each direction.
    principal: Money
    startDate: dt.date
    termMonths: int
    rate: Rate
    method: str
    payment: Money | None
    escrowTax: Money | None
    escrowInsurance: Money | None
    pmi: Money | None
    drawMonths: int | None
    resets: list[ResetView]
    recasts: list[RecastView]
    originalValue: Money | None
    points: Money | None
    pointsPaidOn: dt.date | None
    pointsPurpose: str | None
    securedById: str | None
    budgetCounting: str
    budgetCategoryId: str | None
    interestCategoryId: str | None
    escrowCategoryId: str | None
    pmiCategoryId: str | None
    feesCategoryId: str | None
    principalCategoryId: str | None
    paymentsMode: str | None
    computedPayment: Money
    id: str
    version: int


class RowOut(Model):
    date: dt.date
    payment: Money
    principal: Money
    interest: Money
    escrow: Money
    pmi: Money
    balance: Money
    past: bool
    overpayment: Money
    status: str  # paid, assumed (as scheduled), missed, or ahead


class ServicerCheck(Model):
    date: dt.date
    servicer: Money
    computed: Money
    difference: Money


class Equity(Model):
    """What the loan is secured by, and the borrower's stake in it (S1.9.5)."""

    itemId: str
    itemName: str
    accountId: str
    value: Money
    owed: Money  # every live loan secured by it
    equity: Money
    ltv: Money  # this loan's balance, in percent of the value
    pmiRequest: dt.date | None  # PMI can be dropped on request: 80% of the original value
    pmiEnds: dt.date | None  # and goes by itself: 78%


class Following(Model):
    planId: str
    name: str
    since: dt.date
    expected: Money  # what the plan has had overpaid since it was chosen
    actual: Money  # what was overpaid
    ahead: Money  # actual less expected: below zero is behind


class LoanView(Model):
    terms: TermsOut | None
    balance: Money
    rate: ResetRate
    payment: Money
    total: Money
    nextDate: dt.date | None
    payoffDate: dt.date | None
    originalPayoff: dt.date | None
    interestPaid: Money
    interestAhead: Money
    principalThisYear: Money
    overpaid: Money
    interestOnlyUntil: dt.date | None = None  # a HELOC in its draw period (S1.9.1)
    # The Payments setting as it reads, `recorded` or `assumed`, and what Automatic reads as
    # (S1.9.3); none until the terms are set.
    paymentsResolved: str | None = None
    paymentsAutomatic: str | None = None
    missed: int  # recorded here: payment days passed their grace with none recorded
    overdue: Money  # what those were due
    rows: list[RowOut]
    servicer: ServicerCheck | None
    equity: Equity | None = None
    following: Following | None = None
    version: int = 0  # the loan's terms: 0 until they are set (S13.8.6)


class SplitOut(Model):
    """How the schedule splits a payment (S1.9.3), and the category each part is recorded in;
    the overpayment is principal beyond the schedule's, part of `principal`."""

    principal: Money
    interest: Money
    escrowTax: Money
    escrowInsurance: Money
    pmi: Money
    fees: Money
    overpayment: Money
    categories: dict[str, str]


class PairWith(Model):
    """A payment already on the loan that a bank transaction is the other half of (S1.7)."""

    id: str
    version: int
    date: dt.date


class Candidate(Model):
    transactionId: str
    accountName: str
    date: dt.date
    amount: Money
    payee: str | None
    # A payment recorded on the loan alone that this transaction answers: linking pairs the
    # two, making no second payment.
    pairWith: PairWith | None = None


def _account(s, c: Caller, account_id: str, need: str = "read") -> tuple[Account, Perms]:
    a, held = access.account(s, c.id, account_id, need)
    if not loans.is_loan(a.type):
        raise Problem(409, "not-a-loan", "This account is not a loan.")
    return a, held


def _terms_out(s, row: Loan) -> TermsOut:
    t = loans.terms_of(s, row)
    return TermsOut(
        principal=row.principal,
        startDate=row.startDate,
        termMonths=row.termMonths,
        rate=row.rate,
        method=row.method,
        payment=row.payment,
        escrowTax=row.escrowTax,
        escrowInsurance=row.escrowInsurance,
        pmi=row.pmi,
        drawMonths=row.drawMonths,
        resets=[ResetView(date=d, rate=r) for d, r in t.resets],
        recasts=[RecastView(date=d, fee=f) for d, f in t.recasts],
        originalValue=row.originalValue,
        points=row.points,
        pointsPaidOn=row.pointsPaidOn,
        pointsPurpose=row.pointsPurpose,
        securedById=row.securedById,
        budgetCounting=row.budgetCounting,
        budgetCategoryId=row.budgetCategoryId,
        **{f: getattr(row, f) for f in loans.BUDGET_PARTS},
        paymentsMode=row.paymentsMode,
        computedPayment=loans.scheduled_payment(t),
        id=row.id,
        version=row.version,
    )


def view(s, a: Account) -> LoanView:
    row = loans.loan_of(s, a)
    today = clock.today()
    if row is None:
        return LoanView(
            terms=None,
            balance=Decimal(0),
            rate=Decimal(0),
            payment=Decimal(0),
            total=Decimal(0),
            nextDate=None,
            payoffDate=None,
            originalPayoff=None,
            interestPaid=Decimal(0),
            interestAhead=Decimal(0),
            principalThisYear=Decimal(0),
            overpaid=Decimal(0),
            missed=0,
            overdue=Decimal(0),
            rows=[],
            servicer=None,
        )
    terms = loans.terms_of(s, row)
    mode, automatic = loans.modes(s, a, row)
    payments, draws = loans.history(s, a, today)
    sm, rows = loans.summary(terms, payments, draws, today, mode)
    check = loans.servicer_check(s, a, (payments, draws))
    servicer = None
    if check is not None:
        servicer = ServicerCheck(
            date=check.date,
            servicer=check.servicer,
            computed=check.computed,
            difference=check.difference,
        )
    return LoanView(
        version=row.version,
        terms=_terms_out(s, row),
        balance=sm.balance,
        rate=sm.rate,
        payment=sm.payment,
        total=sm.total,
        nextDate=sm.nextDate,
        payoffDate=sm.payoffDate,
        originalPayoff=sm.originalPayoff,
        interestPaid=sm.interestPaid,
        interestAhead=sm.interestAhead,
        principalThisYear=sm.principalThisYear,
        overpaid=sm.overpaid,
        interestOnlyUntil=sm.interestOnlyUntil,
        paymentsResolved=mode,
        paymentsAutomatic=automatic,
        missed=sm.missed,
        overdue=sm.overdue,
        rows=[RowOut(**r.__dict__) for r in rows],
        servicer=servicer,
        equity=_equity(s, row, terms, sm.balance, rows, today),
        following=_following(s, a, terms, rows, payments, draws, today),
    )


def _equity(s, row: Loan, terms, owed, rows, today) -> Equity | None:
    if not row.securedById:
        return None
    it = s.get(Item, row.securedById)
    if it is None or it.deleted:
        return None
    d = assets.details(s, [it])[it.id]
    sp = assets.spots(s, [it], today).get(it.metal or "")
    worth = assets.value_on(it, d, today, sp.price if sp else None)
    others = s.scalars(
        ordered(
            select(Loan).where(
                Loan.securedById == it.id, Loan.deleted == false(), Loan.id != row.id
            ),
            "default",
        )
    ).all()
    owed_all = owed + sum(
        (-loans.value(s, s.get(Account, o.accountId), today) for o in others), Decimal(0)
    )
    # The one the schedule's PMI reads: typed, else the home's basis when the loan was made.
    original = terms.originalValue
    request = ends = None
    if terms.pmi and original:
        for r in rows:
            if request is None and r.balance <= original * Decimal("0.80"):
                request = r.date
            if r.balance <= original * Decimal("0.78"):
                ends = r.date
                break
    return Equity(
        itemId=it.id,
        itemName=it.name,
        accountId=it.accountId,
        value=worth,
        owed=owed_all,
        equity=worth - owed_all,
        ltv=(owed / worth * 100).quantize(Decimal("0.1")) if worth else Decimal(0),
        pmiRequest=request,
        pmiEnds=ends,
    )


# A split payment's parts, as a refusal names each (S1.9.7.1), and those only a mortgage has.
MORTGAGE_PARTS = ("escrowCategoryId", "pmiCategoryId")
PART_NAMES = {
    "interestCategoryId": "interest",
    "escrowCategoryId": "escrow",
    "pmiCategoryId": "PMI",
    "feesCategoryId": "fees",
    "principalCategoryId": "principal",
}


def _check(body: TermsIn, account_type: str) -> list[FieldError]:
    e = []
    # A HELOC opens with nothing drawn; any other loan borrowed something (S1.9.1, R3.11).
    if account_type == "heloc" and body.principal < 0:
        e.append(FieldError("principal", "principal-invalid", "Must be zero or more."))
    if account_type != "heloc" and body.principal <= 0:
        e.append(FieldError("principal", "principal-invalid", "Must be more than zero."))
    if not 1 <= body.termMonths <= 600:
        e.append(FieldError("termMonths", "term-invalid", "Must be between 1 and 600 months."))
    if not 0 <= body.rate <= 40:
        e.append(FieldError("rate", "rate-invalid", "Must be between 0% and 40%."))
    if body.method not in ("amortized", "daily"):
        e.append(FieldError("method", "method-invalid", "Must be monthly or daily."))
    if body.drawMonths is not None and not 0 <= body.drawMonths < body.termMonths:
        e.append(FieldError("drawMonths", "draw-invalid", "Must be shorter than the term."))
    if body.budgetCounting not in ("split", "whole"):
        e.append(
            FieldError(
                "budgetCounting", "counting-invalid", "Must be split by the schedule, or whole."
            )
        )
    elif body.budgetCounting == "split":
        # Split, each part counts in its own category (S1.9.7): one sent is refused, not dropped.
        e += not_of_kind({"budgetCategoryId": body.budgetCategoryId})
    elif body.budgetCounting == "whole" and not body.budgetCategoryId:
        # A blank is refused, never read as Loan payments (R3.11): the form offers that default.
        e.append(
            FieldError(
                "budgetCategoryId",
                "category-missing",
                "Must be the category the whole payment counts in.",
            )
        )
    if body.budgetCounting == "split":
        # Escrow and PMI are a mortgage's: another loan's split names no category for them
        # (S1.9.7.1, R3.11).
        e += [
            FieldError(f, "category-missing", f"Must be the category {what} counts in.")
            for f, what in PART_NAMES.items()
            if not getattr(body, f) and (account_type == "mortgage" or f not in MORTGAGE_PARTS)
        ]
    if body.paymentsMode is not None and body.paymentsMode not in loans.MODES:
        e.append(
            FieldError(
                "paymentsMode",
                "payments-mode-invalid",
                "Must be automatic, recorded here, or assumed.",
            )
        )
    for f in ("payment", "escrowTax", "escrowInsurance", "pmi", "originalValue"):
        v = getattr(body, f)
        if v is not None and v < 0:
            e.append(FieldError(f, "amount-invalid", "Must be zero or more."))
    # What the loan's type doesn't have is refused at it (R3.11): escrow, PMI, points and the
    # home's original value are a mortgage's, a draw period a HELOC's (S1.9.1); a student or
    # personal loan is secured by nothing (S1.9.5).
    has = set()
    if account_type == "mortgage":
        has |= set(MORTGAGE_FIELDS)
    if account_type == "heloc":
        has.add("drawMonths")
    if account_type in SECURED:
        has.add("securedById")
    e += not_of_kind(
        {f: getattr(body, f) for f in (*MORTGAGE_FIELDS, "drawMonths", "securedById")}, has
    )
    return e + (_check_points(body) if account_type == "mortgage" else [])


# What only a mortgage has, and the types a loan may be secured by an item for (S1.9.5).
MORTGAGE_FIELDS = ("escrowTax", "escrowInsurance", "pmi", "originalValue", "points",
                   "pointsPaidOn", "pointsPurpose")  # fmt: skip
SECURED = ("mortgage", "heloc", "auto-loan", "loan")


def _check_points(body: TermsIn) -> list[FieldError]:
    """A mortgage's points come whole: the amount, the day paid, and what they paid for
    (S1.9.6); none is blank, never read as none (R3.11)."""
    given = (body.points, body.pointsPaidOn, body.pointsPurpose)
    if all(v is None for v in given):
        return []
    e = []
    if body.points is None:
        e.append(
            FieldError(
                "points",
                "points-missing",
                "Must have the points paid, or clear their day and purpose.",
            )
        )
    elif body.points <= 0:
        e.append(FieldError("points", "amount-invalid", "Must be more than zero."))
    if body.pointsPaidOn is None:
        e.append(FieldError("pointsPaidOn", "required", "Must be the day they were paid."))
    elif body.pointsPaidOn > loans.add_months(body.startDate, 1):
        # Points are paid at closing: by the first payment at the latest.
        e.append(
            FieldError(
                "pointsPaidOn", "points-day-invalid", "Must be by the first payment, at closing."
            )
        )
    if body.pointsPurpose not in ("purchase", "refinance"):
        e.append(
            FieldError(
                "pointsPurpose",
                "points-purpose-invalid",
                "Must be buying the home, or a refinance.",
            )
        )
    return e


@router.get("/accounts/{account_id}/loan", response_model=LoanView)
def get_loan(account_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        a, _ = _account(s, c, account_id)
        return view(s, a)


def _terms(s, c: Caller, a: Account, body: TermsIn) -> dict:
    """The terms' columns, checked as the account's own route checks them."""
    errors = _check(body, a.type)
    if errors:
        raise Problem(422, errors[0].code, errors[0].message, errors)
    if body.securedById:
        it = s.get(Item, body.securedById)
        if it is None or it.deleted:
            raise refuse("securedById", "not-found", "No such item.")
        access.account(s, c.id, it.accountId, "read")
    for f in ("budgetCategoryId", *loans.BUDGET_PARTS):
        cat_id = getattr(body, f)
        if not cat_id:
            continue
        cat = s.get(Category, cat_id)
        if cat is None or cat.deleted or cat.kind == "transfer":
            raise refuse(f, "category-unknown", "Must be a category from the list.")
        # Principal is saved, not spent: it counts in a savings category (S1.9.7.1).
        if f == "principalCategoryId" and cat.kind != "savings":
            raise refuse(
                f, "category-not-savings", "Must be a savings category: principal counts in one."
            )
    return {
        "principal": body.principal,
        "startDate": body.startDate,
        "termMonths": body.termMonths,
        "rate": body.rate,
        "method": body.method,
        "payment": body.payment,
        "escrowTax": body.escrowTax,
        "escrowInsurance": body.escrowInsurance,
        "pmi": body.pmi,
        "drawMonths": body.drawMonths,
        "resets": exactjson.dumps(
            [{"date": r.date.isoformat(), "rate": str(r.rate)} for r in body.resets]
        ),
        "recasts": exactjson.dumps(
            [{"date": r.date.isoformat(), "fee": str(r.fee)} for r in body.recasts]
        ),
        "originalValue": body.originalValue,
        "points": body.points,
        "pointsPaidOn": body.pointsPaidOn,
        "pointsPurpose": body.pointsPurpose,
        "securedById": body.securedById,
        "budgetCounting": body.budgetCounting,
        "budgetCategoryId": body.budgetCategoryId,
        **{f: getattr(body, f) for f in loans.BUDGET_PARTS},
        "paymentsMode": body.paymentsMode,
    }


def _changed_terms(s, c: Caller, a: Account) -> None:
    activity.record(
        s,
        "account.updated",
        actor=c.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
        detail={"fields": ["terms"]},
    )


def _categories(s) -> dict[str, str]:
    keys = set(loans.PARTS.values())
    return {
        c.builtIn: c.id
        for c in s.scalars(ordered(select(Category).where(Category.builtIn.in_(keys)), "default"))
    }


@router.get("/accounts/{account_id}/loan/split", response_model=SplitOut)
def suggest_split(
    account_id: str,
    request: Request,
    date: dt.date,
    amount: Money,
    c: Caller = Depends(caller),
):
    """How the schedule would split a payment of this amount on this day: the parts a payment's
    draft records, a split of its transaction (S1.9.3)."""
    if amount <= 0:
        raise refuse("amount", "amount-invalid", "Must be more than zero.")
    with server(request).db.read(user=c.id) as s:
        a, _ = _account(s, c, account_id)
        row = loans.loan_of(s, a)
        if row is None:
            raise Problem(409, "no-terms", "Set the loan's terms first.")
        if date < row.startDate:
            # Refused as the save refuses it, so no split is offered for it (S1.9.3).
            raise refuse("date", "date-before-loan", loans.before_start("payment", row.startDate))
        payments, draws = loans.history(s, a)
        # Recording it makes Automatic read as recorded here: a late one pays the oldest day
        # missed (S1.9.3).
        catch_up = (row.paymentsMode or loans.RECORDED) == loans.RECORDED
        p = loans.split_new(loans.terms_of(s, row), payments, draws, date, amount, catch_up)
        cats = _categories(s)
        return SplitOut(
            principal=p.principal,
            interest=p.interest,
            escrowTax=p.escrowTax,
            escrowInsurance=p.escrowInsurance,
            pmi=p.pmi,
            fees=p.fees,
            overpayment=p.overpayment,
            categories={part: cats[key] for part, key in loans.PARTS.items() if key in cats},
        )


@router.get("/accounts/{account_id}/loan/candidates", response_model=list[Candidate])
def candidates(account_id: str, request: Request, c: Caller = Depends(caller)):
    """Bank transactions of the last 90 days that look like this loan's payment (within 2% of
    it, not yet a transfer, and not filed under some other category, as rent is), to link
    with one click."""
    with server(request).db.read(user=c.id) as s:
        a, _ = _account(s, c, account_id)
        row = loans.loan_of(s, a)
        if row is None:
            return []
        payments, draws = loans.history(s, a)
        mode, _ = loans.modes(s, a, row)
        sm, _ = loans.summary(loans.terms_of(s, row), payments, draws, clock.today(), mode)
        want = sm.total
        if not want:
            return []
        banks = [
            x
            for x, p in access.accounts(s, c.id)
            if p.writable and not loans.is_loan(x.type) and x.id != a.id
        ]
        names = {x.id: x.name for x in banks}
        rows = s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId.in_(list(names)),
                    Transaction.deleted == false(),
                    Transaction.transferId.is_(None),
                    Transaction.amount < 0,
                    Transaction.date >= clock.today() - dt.timedelta(days=90),
                    or_(
                        Transaction.categoryId.is_(None),
                        Transaction.categoryId == _categories(s).get("transfer.loan"),
                    ),
                ),
                "oldest first",
            )
        ).all()
        unpaired = _unpaired_payments(s, a)
        out = []
        for t in rows:
            if abs(-t.amount - want) > want * Decimal("0.02"):
                continue
            # The other half first, by S1.7's rule: a payment of the same amount within days.
            twin = transfers.best(t, unpaired)
            if twin is None and any(
                abs((p.date - t.date).days) <= transfers.DAYS for p in unpaired
            ):
                # A payment of another amount those days is most likely this one: linking it
                # would count it twice.
                continue
            out.append(
                Candidate(
                    transactionId=t.id,
                    accountName=names[t.accountId],
                    date=t.date,
                    amount=-t.amount,
                    payee=t.payee,
                    pairWith=PairWith(id=twin.id, version=twin.version, date=twin.date)
                    if twin
                    else None,
                )
            )
        return sorted(out, key=lambda x: x.date, reverse=True)


@router.get("/accounts/{account_id}/loan/halves", response_model=list[Candidate])
def halves(
    account_id: str,
    request: Request,
    account: str,
    date: dt.date,
    amount: Money,
    c: Caller = Depends(caller),
):
    """The bank transactions already in `account` that a payment of `amount` on `date` from
    it would be the other half of, by S1.7's rule (the same amount out, within days, not yet a
    transfer): the payment dialog pairs with one rather than recording it again."""
    with server(request).db.read(user=c.id) as s:
        _account(s, c, account_id)
        bank, held = access.account(s, c.id, account)
        if not held.writable:
            return []
        lo, hi = transfers.window(SimpleNamespace(date=date))
        rows = s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId == bank.id,
                    Transaction.deleted == false(),
                    Transaction.transferId.is_(None),
                    Transaction.date >= lo,
                    Transaction.date <= hi,
                ),
                "oldest first",
            )
        ).all()
        me = SimpleNamespace(id=None, accountId=account_id, amount=amount, date=date)
        found = transfers.candidates(me, rows)
        oldest = sort_key(Transaction, "oldest first")
        return [
            Candidate(
                transactionId=t.id, accountName=bank.name, date=t.date, amount=-t.amount,
                payee=t.payee,
            )
            for t in sorted(found, key=lambda t: (abs((t.date - date).days), oldest(t)))
        ]  # fmt: skip


def _unpaired_payments(s, a: Account) -> list[Transaction]:
    """The loan's payments recorded on it alone: money in, not yet a transfer."""
    return list(
        s.scalars(
            ordered(
                select(Transaction).where(
                    Transaction.accountId == a.id,
                    Transaction.deleted == false(),
                    Transaction.transferId.is_(None),
                    Transaction.amount > 0,
                ),
                "oldest first",
            )
        )
    )


# ---- The payoff planner (S6.10) ----


class Lump(Model):
    # Each may come blank, to be refused at its field rather than as a malformed request.
    date: dt.date | None = None
    amount: Money | None = None


class PlanIn(Model):
    monthly: Money = Decimal(0)
    monthlyFrom: dt.date | None = None
    monthlyUntil: dt.date | None = None
    yearly: Money = Decimal(0)
    yearlyMonth: int = 12
    lumps: list[Lump] = Field(default_factory=list)
    biweekly: bool = False
    roundTo: Money = Decimal(0)
    recast: bool = False
    recastFee: Money = Decimal(0)
    investClass: str = "usStocks"


class LumpView(Model):
    date: dt.date
    amount: Money


class PlanView(Model):
    """The inputs as saved; its own models, so the contract has one schema for each direction."""

    monthly: Money
    monthlyFrom: dt.date | None
    monthlyUntil: dt.date | None
    yearly: Money
    yearlyMonth: int
    lumps: list[LumpView]
    biweekly: bool
    roundTo: Money
    recast: bool
    recastFee: Money
    investClass: str


class Point(Model):
    date: dt.date
    balance: Money


class OutcomeOut(Model):
    payoffDate: dt.date | None
    months: int
    interest: Money
    paid: Money
    payment: Money
    paymentAfter: Money
    fees: Money
    monthsSaved: int
    interestSaved: Money  # against the schedule, less any recast fees
    balances: list[Point]


class InvestedOut(Model):
    assetClass: str
    setName: str  # the default set its rate comes from (S6.10.4)
    rate: Ratio
    contributed: Money
    value: Money
    gain: Money


class PayoffOut(Model):
    schedule: OutcomeOut
    plan: OutcomeOut
    recast: OutcomeOut | None
    invested: InvestedOut
    planRows: list[RowOut]
    recastRows: list[RowOut]
    # An ARM's future rates are the user's assumption, and shown as such (S6.10.6).
    assumedRates: list[ResetView]


class SavedPlanIn(Model):
    name: str
    inputs: PlanIn


class SavedPlan(Model):
    id: str
    name: str
    inputs: PlanView
    following: bool
    followingSince: dt.date | None
    createdAt: dt.datetime
    version: int
    headline: SaidText  # "Paid off Apr 2049 · {0:0} interest saved", its amount as data


def _plan(body: PlanIn) -> payoff.Plan:
    return payoff.Plan(
        monthly=body.monthly,
        monthlyFrom=body.monthlyFrom,
        monthlyUntil=body.monthlyUntil,
        yearly=body.yearly,
        yearlyMonth=body.yearlyMonth,
        lumps=[(x.date, x.amount) for x in body.lumps],
        biweekly=body.biweekly,
        roundTo=body.roundTo,
        recast=body.recast,
        recastFee=body.recastFee,
        investClass=body.investClass,
    )


def _check_plan(body: PlanIn) -> None:
    e = []
    for f in ("monthly", "yearly", "roundTo", "recastFee"):
        if getattr(body, f) < 0:
            e.append(FieldError(f, "amount-invalid", "Must be zero or more."))
    if not 1 <= body.yearlyMonth <= 12:
        e.append(FieldError("yearlyMonth", "month-invalid", "Must be a month, 1 to 12."))
    if body.monthlyFrom and body.monthlyUntil and body.monthlyUntil < body.monthlyFrom:
        e.append(FieldError("monthlyUntil", "until-before-from", "Must be after the start."))
    for i, x in enumerate(body.lumps):
        # A lump sum needs both; one missing either is refused, never left out (S6.10.1).
        for f in ("date", "amount"):
            if getattr(x, f) is None:
                e.append(
                    FieldError(
                        f"lumps.{i}.{f}",
                        "lump-incomplete",
                        "Must have a date and an amount, or remove the lump sum.",
                    )
                )
        if x.amount is not None and x.amount <= 0:
            e.append(FieldError(f"lumps.{i}.amount", "amount-invalid", "Must be more than zero."))
    if body.investClass not in assumptions.CLASS_KEYS:
        e.append(FieldError("investClass", "class-invalid", "Must be one of the asset classes."))
    if e:
        raise Problem(422, e[0].code, e[0].message, e)


def _months(a: dt.date | None, b: dt.date | None) -> int:
    if a is None or b is None:
        return 0
    return (b.year - a.year) * 12 + b.month - a.month


def _outcome_out(o: payoff.Outcome, base: payoff.Outcome) -> OutcomeOut:
    return OutcomeOut(
        payoffDate=o.payoffDate,
        months=o.months,
        interest=o.interest,
        paid=o.paid,
        payment=o.payment,
        paymentAfter=o.paymentAfter,
        fees=o.fees,
        monthsSaved=_months(o.payoffDate, base.payoffDate),
        interestSaved=base.interest - o.interest - o.fees,
        balances=[Point(date=r.date, balance=r.balance) for r in o.rows if not r.past],
    )


def _compute(s, c: Caller, a: Account, plan: payoff.Plan) -> payoff.Result:
    row = loans.loan_of(s, a)
    if row is None:
        raise Problem(409, "no-terms", "Set the loan's terms first.")
    figures = assumptions.load(s, c.id)
    rate = float(figures["classes"][plan.investClass]["return"])
    payments, draws = loans.history(s, a)
    mode, _ = loans.modes(s, a, row)
    return payoff.plan_outcomes(
        loans.terms_of(s, row), payments, draws, clock.today(), plan, rate, mode
    )


def _rows(rows) -> list[RowOut]:
    return [RowOut(**r.__dict__) for r in rows if not r.past]


@router.post("/accounts/{account_id}/loan/payoff", response_model=PayoffOut)
def plan_payoff(account_id: str, body: PlanIn, request: Request, c: Caller = Depends(caller)):
    """A plan's overpayments against the schedule: the new payoff date, months and interest
    saved, a recast after its lump sums, and the same money invested instead."""
    _check_plan(body)
    with server(request).db.read(user=c.id) as s:
        a, _ = _account(s, c, account_id)
        plan = _plan(body)
        r = _compute(s, c, a, plan)
        row = loans.loan_of(s, a)
        today = clock.today()
        return PayoffOut(
            schedule=_outcome_out(r.schedule, r.schedule),
            plan=_outcome_out(r.plan, r.schedule),
            recast=_outcome_out(r.recast, r.schedule) if r.recast else None,
            invested=InvestedOut(
                assetClass=plan.investClass,
                setName=assumptions.name_of(s, c.id),
                rate=r.invested.rate,
                contributed=r.invested.contributed,
                value=r.invested.value,
                gain=r.invested.value - r.invested.contributed,
            ),
            planRows=_rows(r.plan.rows),
            recastRows=_rows(r.recast.rows) if r.recast else [],
            assumedRates=[
                ResetView(date=d, rate=x) for d, x in loans.terms_of(s, row).resets if d > today
            ],
        )


def _plans(s, a: Account) -> list[PayoffPlan]:
    return list(
        s.scalars(
            ordered(
                select(PayoffPlan).where(
                    PayoffPlan.accountId == a.id, PayoffPlan.deleted == false()
                ),
                "default",
            )
        )
    )


def _saved(s, c: Caller, a: Account, p: PayoffPlan) -> SavedPlan:
    plan_in = PlanIn(**exactjson.loads(p.inputs))
    inputs = PlanView(**plan_in.model_dump())
    headline = ""
    if loans.loan_of(s, a) is not None:
        r = _compute(s, c, a, _plan(plan_in))
        # The plan shortened: only shortening moves the payoff month (S6.10.5).
        shortened = r.plan
        saved = r.schedule.interest - shortened.interest
        when = f"{shortened.payoffDate:%b %Y}" if shortened.payoffDate else "—"
        headline = said(f"Paid off {when} · {{0:0}} interest saved", saved)
    return SavedPlan(
        id=p.id,
        name=p.name,
        inputs=inputs,
        following=p.following,
        followingSince=p.followingSince,
        createdAt=p.createdAt,
        version=p.version,
        headline=headline,
    )


def _following(s, a: Account, terms, rows, payments, draws, today) -> Following | None:
    p = s.scalars(
        select(PayoffPlan).where(
            PayoffPlan.accountId == a.id,
            PayoffPlan.deleted == false(),
            PayoffPlan.following.is_(True),
        )
    ).first()
    if p is None or p.followingSince is None:
        return None
    inputs = PlanIn(**exactjson.loads(p.inputs))
    expected = payoff.expected_extra(terms, _plan(inputs), p.followingSince, today, payments, draws)
    actual = sum((r.overpayment for r in rows if r.past and r.date > p.followingSince), Decimal(0))
    return Following(
        planId=p.id,
        name=p.name,
        since=p.followingSince,
        expected=expected,
        actual=actual,
        ahead=actual - expected,
    )


@router.get("/accounts/{account_id}/loan/plans", response_model=list[SavedPlan])
def list_plans(account_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        a, _ = _account(s, c, account_id)
        return [_saved(s, c, a, p) for p in _plans(s, a)]


def _check_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 80:
        raise refuse("name", "name-invalid", "Must be a name of 1 to 80 characters.")
    return name


def _get_plan(s, c: Caller, account_id: str, plan_id: str) -> tuple[Account, PayoffPlan]:
    a, _ = _account(s, c, account_id, "write")
    p = s.get(PayoffPlan, plan_id)
    if p is None or p.deleted or p.accountId != a.id:
        raise Problem(404, "not-found", "No such plan.")
    return a, p


class FollowIn(Model):
    following: bool


@router.post("/accounts/{account_id}/loan/plans/{plan_id}/follow", response_model=SavedPlan)
def follow_plan(
    account_id: str, plan_id: str, body: FollowIn, request: Request, c: Caller = Depends(caller)
):
    """Marks the plan being followed, tracked from today, or stops following it; the one
    followed before stops. An action: it changes every plan of the loan."""
    with server(request).db.tx(user=c.id) as s:
        a, p = _get_plan(s, c, account_id, plan_id)
        for other in _plans(s, a):
            if other.following and other.id != p.id:
                other.following, other.followingSince = False, None
        if body.following and not p.following:
            p.following, p.followingSince = True, clock.today()
        elif not body.following:
            p.following, p.followingSince = False, None
        s.flush()
        return _saved(s, c, a, p)


# ---------- a loan's terms and its saved plans in a draft (S12.15, S13.8.11) ----------


class LoanRecord(TermsIn):
    """A loan's terms as a draft saves them: set when the loan is made, corrected later (an
    ARM's resets, a recast)."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]


TERM_FIELDS = tuple(f for f in TermsIn.model_fields if f not in ("resets", "recasts"))


def _loan_account(ctx, account_id: str) -> Account:
    return _account(ctx.s, ctx.caller, account_id, "write")[0]


def _start_fits(ctx, row: Loan) -> None:
    """Once every op is in: the loan starts on or before its first payment or draw (S1.9.3), a
    start after one refused at the start, naming that day."""

    def check() -> None:
        first = ctx.s.scalar(
            select(func.min(Transaction.date)).where(
                Transaction.accountId == row.accountId,
                Transaction.deleted == false(),
                Transaction.amount != 0,
            )
        )
        if first is not None and first < row.startDate:
            raise refuse(
                "startDate",
                "start-after-payment",
                f"Must be on or before the first payment or draw ({first:%b %-d, %Y}).",
            )

    ctx.verify(f"start-fits:{row.accountId}", check)


def _loan_create(ctx, record_id: str, body: LoanRecord) -> None:
    a = _loan_account(ctx, body.accountId)
    if loans.loan_of(ctx.s, a) is not None:
        raise refuse(
            "accountId", "loan-exists", "Already set: this loan has its terms. Change them.", 409
        )
    row = Loan(id=record_id, accountId=a.id, **_terms(ctx.s, ctx.caller, a, body))
    ctx.s.add(row)
    _changed_terms(ctx.s, ctx.caller, a)
    _start_fits(ctx, row)


def _loan_editable(ctx, record_id: str) -> Loan:
    row = ctx.s.get(Loan, record_id)
    if row is None or row.deleted:
        raise Problem(404, "not-found", "Not found")
    _loan_account(ctx, row.accountId)
    return row


def _loan_current(ctx, row: Loan) -> dict:
    return {
        "accountId": row.accountId,
        "resets": exactjson.loads(row.resets),
        "recasts": exactjson.loads(row.recasts),
        **{f: getattr(row, f) for f in TERM_FIELDS},
    }


def _loan_update(ctx, row: Loan, body: LoanRecord) -> None:
    if body.accountId != row.accountId:
        raise refuse("accountId", "loan-fixed", "Can't move terms to another loan.")
    a = _loan_account(ctx, row.accountId)
    for k, v in _terms(ctx.s, ctx.caller, a, body).items():
        setattr(row, k, v)
    _changed_terms(ctx.s, ctx.caller, a)
    _start_fits(ctx, row)


def _loan_delete(ctx, row: Loan) -> None:
    raise refuse(
        None, "loan-delete", "Can't change a loan's terms this way: delete the account instead."
    )


def _loan_read(ctx, record_id: str) -> LoanView:
    row = ctx.s.get(Loan, record_id)
    a, _ = _account(ctx.s, ctx.caller, row.accountId)
    return view(ctx.s, a)


class PayoffRecord(SavedPlanIn):
    """A saved overpayment plan as a draft saves it (S1.9.6)."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]


def _payoff_create(ctx, record_id: str, body: PayoffRecord) -> None:
    name = _check_name(body.name)
    _check_plan(body.inputs)
    a = _loan_account(ctx, body.accountId)
    ctx.s.add(
        PayoffPlan(
            id=record_id,
            accountId=a.id,
            name=name,
            inputs=exactjson.unmark(body.inputs.model_dump_json()),
            createdById=ctx.caller.id,
        )
    )
    activity.record(
        ctx.s,
        "loan.plan-saved",
        actor=ctx.caller.id,
        subject_kind="account",
        subject_id=a.id,
        owner=a.ownerId,
    )


def _payoff_editable(ctx, record_id: str) -> PayoffPlan:
    p = ctx.s.get(PayoffPlan, record_id)
    if p is None or p.deleted:
        raise Problem(404, "not-found", "No such plan.")
    _loan_account(ctx, p.accountId)
    return p


def _payoff_update(ctx, p: PayoffPlan, body: PayoffRecord) -> None:
    if body.accountId != p.accountId:
        raise refuse("accountId", "plan-fixed", "Can't move a plan to another loan.")
    _check_plan(body.inputs)
    p.name = _check_name(body.name)
    p.inputs = exactjson.unmark(body.inputs.model_dump_json())


def _payoff_read(ctx, record_id: str) -> SavedPlan:
    p = ctx.s.get(PayoffPlan, record_id)
    a, _ = _account(ctx.s, ctx.caller, p.accountId)
    return _saved(ctx.s, ctx.caller, a, p)


save.register(
    save.Kind(
        prefix="Loan",
        entity=Loan,
        fields=LoanRecord,
        create=_loan_create,
        editable=_loan_editable,
        current=_loan_current,
        update=_loan_update,
        delete=_loan_delete,
        read=_loan_read,
    )
)
save.register(
    save.Kind(
        prefix="Pyoff",
        entity=PayoffPlan,
        fields=PayoffRecord,
        create=_payoff_create,
        editable=_payoff_editable,
        current=lambda ctx, p: {
            "accountId": p.accountId,
            "name": p.name,
            "inputs": exactjson.loads(p.inputs),
        },
        update=_payoff_update,
        delete=lambda ctx, p: p.mark_deleted(ctx.caller.id),
        read=_payoff_read,
    )
)
