"""The tax panels and exports (requirements S8.1–S8.13, S8.2) for one tax book."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response

from .. import clock
from ..money import grouped
from ..store import scoping
from ..taxes import books, closed, dependents, exports, panels
from .conventions import ExactRoute, Model, Money, Quantity, Ratio, SaidText, plain
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["taxes"])


class RowOut(Model):
    description: str
    acquired: dt.date | None
    sold: dt.date
    proceeds: Money
    basis: Money | None
    code: str
    adjustment: Money
    gain: Money | None
    longTerm: bool
    box: str
    account: str
    collectible: bool
    kind: Literal["holding", "return-of-capital", "option", "item"]
    lotMissing: bool  # sold without a lot to match: `acquired` is missing, not VARIOUS
    inherited: bool  # column (b) reads INHERITED; `acquired` is the day it came (S8.13)


class WashOut(Model):
    sold: dt.date
    symbol: str
    account: str
    loss: Money
    disallowed: Money
    replacedOn: dt.date
    replacementAccount: str
    replacementQty: Quantity
    adjustedBasis: Money | None
    review: bool
    # A review's, every S3.8.5 case it may fall under, in the list's order: "short-sale",
    # "option-loss", "through-option", "option", "short-cover", "stock-bought".
    rules: list[str]


class BoxTotal(Model):
    box: str
    proceeds: Money
    basis: Money
    adjustment: Money
    gain: Money


class ScheduleDOut(Model):
    boxes: list[BoxTotal]
    shortTerm: Money
    longTerm: Money
    collectibles: Money
    carryoverShort: Money
    carryoverLong: Money
    net: Money


class Amount(Model):
    label: str
    amount: Money


class PayerOut(Model):
    """An account's income by its 1099's boxes (S8.5)."""

    label: str
    form: str  # 1099-INT, 1099-DIV or 1099-DIV/INT
    interest: Money
    ordinary: Money
    qualified: Money
    capitalGain: Money
    returnOfCapital: Money


class IncomeOut(Model):
    payers: list[PayerOut]
    interestTotal: Money
    ordinary: Money
    qualified: Money
    capitalGainDistributions: Money
    returnOfCapital: Money
    foreignTax: list[Amount]  # by payer (1099-DIV box 7)
    cryptoIncome: list[Amount]  # coins received as income, by account (S8.5)


class ContributionOut(Model):
    account: str
    kind: str
    owner: str
    contributed: Money
    limit: Money | None
    # What the person put in all their accounts under the same limit (S8.6), and which those
    # are; `over` holds that total against the limit.
    personTotal: Money
    across: str | None
    over: bool
    note: SaidText
    # A Roth IRA's: the most the return's MAGI allows its owner in Roth IRAs, once the MAGI and
    # the filing status are known, and whether what they put in theirs passes it (S8.6).
    rothAllowed: Money | None = None
    rothOver: bool = False


class RmdOut(Model):
    account: str
    owner: str
    age: int
    balance: Money
    factor: Ratio
    due: Money


class MovementOut(Model):
    """A rollover, or a conversion to Roth with its taxed part by Form 8606 (S8.6)."""

    date: dt.date
    fromAccount: str
    toAccount: str
    amount: Money
    taxable: Money | None
    waiting: str | None  # what the taxed part waits for


class BasisOut(Model):
    """A filer's Form 8606 basis (S8.6): carried from last year, none until typed, and this
    year's nondeductible contributions, with how many are still to decide."""

    owner: str
    carried: Money | None
    nondeductible: Money
    undecided: int


class RetirementOut(Model):
    contributions: list[ContributionOut]
    distributions: list[Amount]
    rmds: list[RmdOut]
    # A year whose RMDs the law waived says so where one would be due (S8.6).
    rmdWaived: SaidText | None = None
    bases: list[BasisOut]
    conversions: list[MovementOut]
    rollovers: list[MovementOut]


class TagOut(Model):
    tag: str
    label: str
    total: Money
    count: int
    withDocuments: int


class Quarter(Model):
    jurisdiction: str
    quarter: int
    amount: Money


class DonationRow(Model):
    date: dt.date
    name: str
    kindLabel: str
    amount: Money
    deductible: bool
    needsAck: bool
    acknowledged: bool


class GivingOut(Model):
    deductible: list[DonationRow]
    apart: list[DonationRow]  # QCDs, grants, gifts to non-deductible organizations
    deductibleTotal: Money
    missingAcks: int
    notes: list[SaidText]


class EducationOut(Model):
    account: str
    beneficiary: str
    contributions: list[Amount]
    stateDeduction: Money | None
    distributions: Money
    expenses: Money
    rolledOver: Money  # to a Roth IRA or another 529 (S1.8.3)
    notCovered: Money


class DependentAge(Model):
    name: str
    relation: str | None
    age: int | None  # on Dec 31
    under17: bool
    under13: bool
    agesOut: list[str]


class StudentOut(Model):
    name: str
    received1098T: bool
    withdrawals529: Money


class GiftTaxOut(Model):
    giver: str
    person: str
    given: Money
    exclusion: Money


class LoanOut(Model):
    account: str
    form: str
    interest: Money
    pmi: Money
    propertyTax: Money
    securedBy: str | None
    points: Money  # deducted this year: a purchase's all, a refinance's share (S1.9.6)
    pointsPurpose: str | None  # purchase or refinance, when this year has any


class LivedInOut(Model):
    name: str
    years: Ratio  # within the five years before the sale (S8.13)


class ResidenceOut(Model):
    name: str
    sold: dt.date
    gain: Money
    yearsOwned: Ratio
    livedIn: list[LivedInOut]  # each person's who lived in it as their main home


class IssueOut(Model):
    kind: str
    text: SaidText
    link: str | None


class TxfLeftOut(Model):
    """The sales the TXF file leaves out, by why, to be entered from the CSV (S8.2)."""

    digital: int  # in a digital asset's box, G to L
    collectible: int  # code C
    noLot: int  # sold without a lot to match: no day bought to write
    noBasis: int  # sold from a lot without its basis: no basis to write
    personalUse: int  # code L, a loss on personal-use property


class Panels(Model):
    year: int
    rows: list[RowOut]
    washes: list[WashOut]
    scheduleD: ScheduleDOut
    income: IncomeOut
    retirement: RetirementOut
    deductions: list[TagOut]
    dependents: list[DependentAge]  # in Deductions and credits (S8.14.5.3)
    estimated: list[Quarter]
    lastYearTax: Money | None  # beside the estimated payments
    giving: GivingOut
    education: list[EducationOut]
    students: list[StudentOut]  # dependent students (S8.14.5.3)
    giftTax: list[GiftTaxOut]
    elections: list[SaidText]
    loans: list[LoanOut]
    residences: list[ResidenceOut]
    issues: list[IssueOut]
    leftOut: list[str]
    txfLeftOut: TxfLeftOut
    covers: str


def _rows(s, b):
    return panels.form_8949(s, b, panels.spouse_accounts(s, b))


def _rows_of(s, b):
    """Form 8949's rows of a book the caller reads, worked out as the server (S8.14.2)."""
    with scoping.as_server(s, "a tax book's 8949, for one who reads it") as srv:
        return _rows(srv, srv.get(type(b), b.id))


def build(s, b) -> Panels:
    """A book's panels, worked out as the server over its filers' accounts (S8.14.2): the
    caller's access to the book is checked first."""
    with scoping.as_server(s, "a tax book's panels, for one who reads it") as srv:
        return _build(srv, srv.get(type(b), b.id))


def _build(s, b) -> Panels:
    rows, washes = _rows(s, b)
    d = panels.schedule_d(s, b, rows)
    inc = panels.income(s, b)
    ret = panels.retirement(s, b)
    tags, quarters = panels.deductions(s, b)
    gifts_ = panels.giving_panel(s, b)
    flagged, elections = panels.gifts_panel(s, b)
    # Last year's total tax beside the estimated payments (S8.17): two returns' summed, joint
    # after separate.
    last_tax = None
    for figures, _ in books.federal_figures(s, b):
        if figures.get("totalTax"):
            last_tax = (last_tax or Decimal(0)) + Decimal(str(figures["totalTax"]))

    def donation(g) -> DonationRow:
        return DonationRow(
            date=g.date,
            name=g.name,
            kindLabel=panels.giving.KINDS[g.kind],
            amount=g.amount,
            deductible=g.deductible,
            needsAck=g.needsAck,
            acknowledged=g.acknowledged,
        )

    return Panels(
        year=b.year,
        rows=[RowOut(**{k: getattr(r, k) for k in RowOut.model_fields}) for r in rows],
        washes=[WashOut(**{k: getattr(w, k) for k in WashOut.model_fields}) for w in washes],
        scheduleD=ScheduleDOut(
            boxes=[
                BoxTotal(box=k, proceeds=v[0], basis=v[1], adjustment=v[2], gain=v[3])
                for k, v in d.byBox.items()
            ],
            shortTerm=d.shortTerm,
            longTerm=d.longTerm,
            collectibles=d.collectibles,
            carryoverShort=d.carryoverShort,
            carryoverLong=d.carryoverLong,
            net=d.net,
        ),
        income=IncomeOut(
            payers=[
                PayerOut(
                    label=x.label,
                    form=x.form,
                    interest=x.interest,
                    ordinary=x.ordinary,
                    qualified=x.qualified,
                    capitalGain=x.capitalGain,
                    returnOfCapital=x.returnOfCapital,
                )
                for x in inc.payers
            ],
            interestTotal=inc.interest,
            ordinary=inc.ordinary,
            qualified=inc.qualified,
            capitalGainDistributions=inc.capitalGainDistributions,
            returnOfCapital=inc.returnOfCapital,
            foreignTax=[Amount(label=k, amount=v) for k, v in inc.foreignTax],
            cryptoIncome=[Amount(label=k, amount=v) for k, v in inc.crypto],
        ),
        retirement=RetirementOut(
            contributions=[
                ContributionOut(
                    account=c.account,
                    kind=c.kind,
                    owner=c.owner,
                    contributed=c.contributed,
                    limit=c.limit,
                    personTotal=c.personTotal,
                    across=panels.GROUP_LABELS.get(c.group)
                    if c.personTotal != c.contributed
                    else None,
                    over=c.limit is not None and c.personTotal > c.limit,
                    note=c.note,
                    rothAllowed=c.rothAllowed,
                    rothOver=c.rothAllowed is not None and c.rothTotal > c.rothAllowed,
                )
                for c in ret.contributions
            ],
            distributions=[Amount(label=k, amount=v) for k, v in ret.distributions],
            rmds=[RmdOut(**r.__dict__) for r in ret.rmds],
            rmdWaived=ret.rmdWaived,
            bases=[
                BasisOut(
                    owner=b.owner,
                    carried=b.carried,
                    nondeductible=b.nondeductible,
                    undecided=b.undecided,
                )
                for b in ret.bases
            ],
            conversions=[_movement(m) for m in ret.conversions],
            rollovers=[_movement(m) for m in ret.rollovers],
        ),
        deductions=[TagOut(**t.__dict__) for t in tags],
        dependents=[
            DependentAge(
                name=d.person.name,
                relation=d.relation,
                age=d.age,
                under17=d.under17,
                under13=d.under13,
                agesOut=d.agesOut,
            )
            for d in dependents.listed(s, b)
        ],
        estimated=[Quarter(jurisdiction=j, quarter=q, amount=a) for j, q, a in quarters],
        lastYearTax=last_tax,
        giving=GivingOut(
            deductible=[donation(g) for g in gifts_ if g.deductible],
            apart=[donation(g) for g in gifts_ if not g.deductible],
            deductibleTotal=sum((g.amount for g in gifts_ if g.deductible), Decimal(0)),
            missingAcks=sum(1 for g in gifts_ if g.needsAck and not g.acknowledged),
            notes=panels.giving.tax_notes(gifts_),
        ),
        education=[
            EducationOut(
                account=e.account,
                beneficiary=e.beneficiary,
                contributions=[Amount(label=k, amount=v) for k, v in e.contributions],
                stateDeduction=e.stateDeduction,
                distributions=e.distributions,
                expenses=e.expenses,
                rolledOver=e.rolledOver,
                notCovered=e.notCovered,
            )
            for e in panels.education_panel(s, b)
        ],
        students=[StudentOut(**x.__dict__) for x in panels.students(s, b)],
        giftTax=[GiftTaxOut(**g.__dict__) for g in flagged],
        elections=elections,
        loans=[
            LoanOut(
                account=x.account,
                form=x.kind,
                interest=x.interest,
                pmi=x.pmi,
                propertyTax=x.propertyTax,
                securedBy=x.securedBy,
                points=x.points,
                pointsPurpose=x.pointsPurpose,
            )
            for x in panels.loans_panel(s, b)
        ],
        residences=[
            ResidenceOut(**{**r.__dict__, "livedIn": [LivedInOut(**x.__dict__) for x in r.livedIn]})
            for r in panels.residences(s, b)
        ],
        issues=[
            IssueOut(kind=i.kind, text=i.text, link=i.link)
            for i in panels.issues(s, b, rows, washes)
        ],
        leftOut=[a.name for a in books.counted(s, b).leftOut],
        txfLeftOut=TxfLeftOut(**exports.txf_left_out(rows)),
        covers=exports.covers(b.bitcoinFees),
    )


@router.get("/tax-books/{book_id}/panels", response_model=Panels)
def get_panels(book_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        b, _ = books.get(s, c.id, book_id)
        return build(s, b)


@router.post("/tax-books/{book_id}/no-amendment", response_model=Panels)
def no_amendment(book_id: str, request: Request, c: Caller = Depends(caller)):
    """No amendment needed (S8.15): settles the edits made since the federal return was filed,
    with who said so and when."""
    with server(request).db.tx(user=c.id) as s:
        b, _ = books.get(s, c.id, book_id, "write")
        closed.settle(s, b, c.id, "not-needed")
        s.flush()
        return build(s, b)


def _download(body: bytes | str, name: str, kind: str) -> Response:
    data = body.encode() if isinstance(body, str) else body
    return Response(
        data,
        media_type=kind,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/tax-books/{book_id}/exports/8949.csv", response_class=Response)
def export_csv(book_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        b, _ = books.get(s, c.id, book_id)
        rows, _ = _rows_of(s, b)
        return _download(
            exports.csv_8949(rows, b.year, b.bitcoinFees), f"form-8949-{b.year}.csv", "text/csv"
        )


@router.get("/tax-books/{book_id}/exports/moolakata.txf", response_class=Response)
def export_txf(book_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        b, _ = books.get(s, c.id, book_id)
        rows, _ = _rows_of(s, b)
        return _download(
            exports.txf(rows, clock.today()), f"moolakata-{b.year}.txf", "application/x-txf"
        )


@router.get("/tax-books/{book_id}/exports/summary.pdf", response_class=Response)
def export_pdf(book_id: str, request: Request, c: Caller = Depends(caller)):
    """A summary for a preparer: what each panel holds, with its sources."""
    with server(request).db.read(user=c.id) as s:
        b, _ = books.get(s, c.id, book_id)
        p = build(s, b)
        filers = " & ".join(f.name for f in _filers(s, b))
        d = panels.schedule_d(s, b, _rows(s, b)[0])
        sections = [
            (
                "About this summary",
                [
                    f"Tax year {b.year} for {filers}, prepared by MoolaKata on "
                    f"{clock.today():%B %-d, %Y}.",
                    "This summary gathers figures and their sources. It does not compute the tax, "
                    "choose a filing status, or file.",
                    exports.covers(b.bitcoinFees),
                    *(f"Left out of this book: {x}" for x in p.leftOut),
                ],
            ),
            ("Capital gains (Form 8949, Schedule D)", exports.schedule_d_lines(d)),
            (
                "Wash sales",
                [
                    f"{w.symbol} sold {w.sold:%b %-d} in {w.account}: {grouped(w.disallowed)} of a "
                    f"{grouped(w.loss)} loss disallowed; replaced {w.replacedOn:%b %-d} in "
                    f"{w.replacementAccount}"
                    for w in p.washes
                ]
                or ["None found."],
            ),
            (
                "Income",
                [
                    *(
                        f"Interest from {x.label}: {grouped(x.interest)}"
                        for x in p.income.payers
                        if x.interest
                    ),
                    f"Ordinary dividends {grouped(p.income.ordinary)} (qualified "
                    f"{grouped(p.income.qualified)}); capital-gain distributions "
                    f"{grouped(p.income.capitalGainDistributions)}",
                ],
            ),
            (
                "Retirement",
                [
                    *(
                        f"{x.account} ({x.kind}, {x.owner}): contributed {grouped(x.contributed)}"
                        + (f" of {grouped(x.limit)}" if x.limit else "")
                        for x in p.retirement.contributions
                    ),
                    *(
                        f"Distributions from {x.label}: {grouped(x.amount)}"
                        for x in p.retirement.distributions
                    ),
                    *(f"RMD due from {x.account}: {grouped(x.due)}" for x in p.retirement.rmds),
                    *([plain(p.retirement.rmdWaived)] if p.retirement.rmdWaived else []),
                ]
                or ["Nothing this year."],
            ),
            (
                "Deductions and credits",
                [
                    f"{t.label}: {grouped(t.total)} ({t.count} transactions, "
                    f"{t.withDocuments} with documents)"
                    for t in p.deductions
                ]
                + [
                    f"Estimated payment, {q.jurisdiction} Q{q.quarter}: {grouped(q.amount)}"
                    for q in p.estimated
                ]
                or ["None."],
            ),
            (
                "Charitable giving",
                [
                    f"Deductible: {grouped(p.giving.deductibleTotal)}; "
                    f"{p.giving.missingAcks} acknowledgments missing.",
                    *(plain(n) for n in p.giving.notes),
                ],
            ),
            (
                "Loans",
                [
                    f"{x.account} ({x.form}): interest {grouped(x.interest)}, "
                    f"PMI {grouped(x.pmi)}, property tax through escrow {grouped(x.propertyTax)}"
                    for x in p.loans
                ]
                or ["None."],
            ),
            (
                "Education and gifts",
                [
                    *(
                        f"{e.account} for {e.beneficiary}: distributions "
                        f"{grouped(e.distributions)}, qualified expenses {grouped(e.expenses)}, "
                        f"rolled over {grouped(e.rolledOver)}, not covered {grouped(e.notCovered)}"
                        for e in p.education
                    ),
                    *(
                        f"Form 709: {g.giver} gave {g.person} {grouped(g.given)}, above the "
                        f"{grouped(g.exclusion)} exclusion"
                        for g in p.giftTax
                    ),
                    *(plain(e) for e in p.elections),
                ]
                or ["None."],
            ),
            ("To look at", [plain(i.text) for i in p.issues] or ["Nothing."]),
        ]
        body = exports.pdf(f"Tax summary {b.year}: {filers}", sections)
        return _download(body, f"tax-summary-{b.year}.pdf", "application/pdf")


def _filers(s, b):
    from .taxes import _filers as filers_of

    return filers_of(s, b)


def _movement(m) -> MovementOut:
    return MovementOut(date=m.date, fromAccount=m.fromAccount, toAccount=m.toAccount,
                       amount=m.amount, taxable=m.taxable, waiting=m.waiting)  # fmt: skip
