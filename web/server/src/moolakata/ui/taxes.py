"""Tax books (requirements S8.14–S8.17, S12.2.10): the books a user holds or helps with, their
filers and the accounts they count, filings with their estimated payments and the figures they
carry forward, and tax documents received and filed, against the documents expected."""

import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from sqlalchemy import false, func, select

from .. import access, activity, clock, documents, exactjson, people
from ..access import Perms
from ..errors import FieldError, Problem, not_of_kind, refuse, refuse_all
from ..store import scoping
from ..store.entities.accounts import Account, Transaction
from ..store.entities.taxes import (
    EstimatedPayment,
    Filing,
    TaxBook,
    TaxBookAccount,
    TaxBookDependent,
    TaxBookFiler,
    TaxDocument,
)
from ..store.entities.users import User
from ..store.rows import by_key
from ..store.sortings import ordered, sort_key
from ..taxes import books, closed, dependents
from . import save
from .conventions import Access, ExactRoute, IdOf, Model, Money, SaidText
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["taxes"])

RECEIVED_FORMS = (
    "W-2",
    "1099 (composite)",
    "1099-B",
    "1099-DIV",
    "1099-INT",
    "1099-R",
    "1099-Q",
    "1099-SA",
    "1099-DA",
    "1099-NEC",
    "1098",
    "1098-E",
    "1098-T",
    "Childcare provider statement",
    "1095",
    "K-1",
    "5498",
    "5498-SA",
    "Property-tax bill",
    "Other",
)
FILED_FORMS = (
    "Return as filed",
    "E-file acknowledgment",
    "Extension",
    "Notice or letter",
    "Reply",
    "Transcript",
    "Preparer's worksheets",
    "Other",
)


class Filer(Model):
    id: str
    name: str
    accepted: bool


class BookRow(Model):
    id: str
    year: int
    filers: list[Filer]
    access: Access
    label: str
    version: int


def _filers(s, b: TaxBook) -> list[Filer]:
    """The book's filers as they are named (S10.10.7): by (sex, name), men first."""
    # By name and sex though a filer is made inactive since (R3.14).
    fs = books.in_couple_order(s, books.filers(s, b))
    nm = books.names(s, [f.userId for f in fs])
    return [Filer(id=f.userId, name=nm[f.userId], accepted=f.acceptedAt is not None) for f in fs]


def _book_label(b: TaxBook, fs: list[Filer]) -> str:
    who = " & ".join(f.name.split(" ")[0] for f in fs)
    return f"{b.year} · {who}" + (" (joint)" if len(fs) > 1 else "")


def _row(s, b: TaxBook, held: Perms) -> BookRow:
    fs = _filers(s, b)
    label = _book_label(b, fs)
    return BookRow(
        id=b.id, year=b.year, filers=fs, access=Access.of(held), label=label, version=b.version
    )


class WaitingBook(Model):
    """A book the user is named in as a filer and hasn't accepted (S8.14.1): its year and
    filers, to accept, and nothing more. They read no row of it, so it carries no access."""

    id: str
    year: int
    filers: list[Filer]
    label: str


class BooksView(Model):
    books: list[BookRow]
    waiting: list[WaitingBook]


@router.get("/tax-books", response_model=BooksView)
def list_books(request: Request, c: Caller = Depends(caller)):
    """The books the user holds or helps with, and those they are named in, to accept."""
    with server(request).db.read(user=c.id) as s:
        found = access.listing(s, TaxBook, c.id, sorting="default")
        waiting = s.scalars(
            ordered(
                select(TaxBookFiler.bookId).where(
                    TaxBookFiler.userId == c.id,
                    TaxBookFiler.acceptedAt.is_(None),
                    TaxBookFiler.deleted == false(),
                ),
                "default",
                model=TaxBookFiler,
            )
        ).all()
        rows = sorted(found, key=sort_key(TaxBook, of=lambda r: r[0]))
        held = [_row(s, b, p) for b, p in rows]
        out: list[tuple[TaxBook, WaitingBook]] = []
        if waiting:
            # A book they are named in shows its year and filers, to accept, and nothing more
            # until they do (S8.14.1): read as the server.
            with scoping.as_server(s, "tax books waiting for a filer to accept") as srv:
                for b in srv.scalars(
                    ordered(
                        select(TaxBook).where(TaxBook.id.in_(waiting), TaxBook.deleted == false()),
                        "default",
                    )
                ):
                    fs = _filers(srv, b)
                    book = WaitingBook(id=b.id, year=b.year, filers=fs, label=_book_label(b, fs))
                    out.append((b, book))
        out.sort(key=sort_key(TaxBook, of=lambda r: r[0]))
        return BooksView(books=held, waiting=[r[1] for r in out])


class NewBookOut(BookRow):
    dependentsLeftOut: list[str]  # last year's, past a qualifying child's age (S8.14.5.4)


def _make_book(s, c: Caller, body, book_id: str) -> tuple[TaxBook, list[str]]:
    """A book for a year and its filers: the caller, alone or with their spouse. With
    *from last year*, it copies last year's accounts left out or added, and its dependents a
    year older, leaving out and naming those past a qualifying child's age (S8.14.4)."""
    year = clock.today().year
    if not year - 10 <= body.year <= year + 1:
        raise refuse("year", "year-invalid", "Must be a recent tax year.")
    who = list(dict.fromkeys(body.filers or [c.id]))
    if c.id not in who:
        raise refuse("filers", "filers-without-you", "Must include you as a filer.")
    if len(who) > 2:
        raise refuse("filers", "filers-invalid", "Must be one filer, or two who are married.")
    if len(who) == 2 and not people.joint_filers(s, who[0], who[1], body.year):
        raise refuse(
            "filers",
            "not-married",
            "Two filers file together only if married on the last day of the year.",
        )
    _one_a_year(s, c.id, body.year, "filers")
    # One save, one moment: the book, its filers, what it copies and its Activity entry.
    now = clock.now()
    b = TaxBook(
        id=book_id,
        createdAt=now,
        updatedAt=now,
        ownerId=c.id,
        year=body.year,
        bitcoinFees=body.bitcoinFees,
        fromLastYear=body.fromLastYear,
        copyPending=body.fromLastYear,
        magi=body.magi,
        **_carryover_shares(body),
    )
    s.add(b)
    s.flush()
    for u in who:
        s.add(
            TaxBookFiler(
                bookId=b.id, userId=u, createdAt=now, acceptedAt=now if u == c.id else None
            )
        )
    s.flush()
    left = _from_last_year(s, b, now)
    told = activity.record(
        s, "tax-book.created", actor=c.id, subject_kind="tax-book", subject_id=b.id, owner=c.id
    )
    told.at = told.createdAt = told.updatedAt = now
    s.flush()
    return b, left


def _one_a_year(s, user_id: str, year: int, field: str, but: str | None = None) -> None:
    """A filer is on one book a year (S8.14.1): a named invitation not yet accepted blocks
    nothing."""
    other = books.accepted_on(s, user_id, year, but)
    if other is not None:
        fs = _filers(s, other)
        with_ = [f.name.split(" ")[0] for f in fs if f.id != user_id]
        whose = f" with {' and '.join(with_)}" if with_ else ""
        raise refuse(
            field, "filer-has-a-book", f"Already a filer: you are on {year}'s tax book{whose}."
        )


def _from_last_year(s, b: TaxBook, now: dt.datetime) -> list[str]:
    """What a new book copies from last year's (S8.14.4): their accounts added or left out,
    and their dependents a year older, from each of last year's books (two after filing
    separately), once every filer has accepted the new book; until then it waits. The names of
    the dependents it left out. The copy is the server's work: the filer who accepts last
    may never have seen the other filer's book."""
    if not b.copyPending or not books.accepted(s, b):
        return []
    left: list[str] = []
    with scoping.as_server(s, "a new tax book copies its filers' last year") as srv:
        book = srv.get(TaxBook, b.id)
        book.copyPending = False
        have = set()
        for ly in books.last_years(srv, book):
            for o in srv.scalars(
                ordered(
                    select(TaxBookAccount).where(
                        TaxBookAccount.bookId == ly.book.id, TaxBookAccount.deleted == false()
                    ),
                    "default",
                )
            ):
                if o.accountId in have:
                    continue
                have.add(o.accountId)
                srv.add(
                    TaxBookAccount(
                        bookId=book.id,
                        accountId=o.accountId,
                        counted=o.counted,
                        addedById=o.addedById,
                        createdAt=now,
                    )
                )
            srv.flush()
            left += [n for n in dependents.carry_over(srv, ly.book, book, now) if n not in left]
    return left


@router.post("/tax-books/{book_id}/accept", response_model=BookRow)
def accept(book_id: str, request: Request, c: Caller = Depends(caller)):
    """A filer named by someone else accepts; then the book counts their accounts."""
    with server(request).db.tx(user=c.id) as s:
        # Their own invitation, which they read before accepting (S8.14.1).
        f = s.scalars(
            select(TaxBookFiler).where(
                TaxBookFiler.bookId == book_id,
                TaxBookFiler.userId == c.id,
                TaxBookFiler.deleted == false(),
            )
        ).first()
        if f is None:
            raise Problem(404, "not-found", "Not found")
        book = s.scalars(
            scoping.unscoped(select(TaxBook.year).where(TaxBook.id == book_id), "its year")
        ).first()
        if f.acceptedAt is None:
            _one_a_year(s, c.id, book, "bookId", but=book_id)
        now = clock.now()  # one moment for the acceptance and what it copies
        f.acceptedAt = f.acceptedAt or now
        s.flush()
        b = s.get(TaxBook, book_id)  # theirs now, as a filer's: their filer row is live
        _from_last_year(s, b, now)
        s.flush()
        return _row(s, b, access.perms(s, TaxBook, b.id, c.id) or access.OWNER)


@router.post("/tax-books/{book_id}/decline", status_code=204)
def decline(book_id: str, request: Request, c: Caller = Depends(caller)):
    """A filer named by someone else declines (S8.14.1): they are taken off the book, which
    stays its owner's, and its owner is told in Activity."""
    with server(request).db.tx(user=c.id) as s:
        f = s.scalars(
            select(TaxBookFiler).where(
                TaxBookFiler.bookId == book_id,
                TaxBookFiler.userId == c.id,
                TaxBookFiler.deleted == false(),
                TaxBookFiler.acceptedAt.is_(None),
            )
        ).first()
        if f is None:
            raise Problem(404, "not-found", "Not found")
        with scoping.as_server(s, "a filer declines a tax book") as srv:
            row = srv.get(TaxBookFiler, f.id)
            book = srv.get(TaxBook, book_id)
            row.mark_deleted(c.id)
            activity.record(
                srv,
                "tax-book.declined",
                actor=c.id,
                subject_kind="tax-book",
                subject_id=book_id,
                owner=book.ownerId,
                detail={"year": book.year},
            )
    return Response(status_code=204)


# ---- A book in full ----


class AccountRef(Model):
    id: str
    name: str
    type: str
    ownerName: str
    # Its change in this book (TaxBookAccount), a record of the save: added or left out.
    rowId: str | None = None
    rowVersion: int = 0


class PaymentView(Model):
    """A payment as shown; its own model, so the contract has one schema each way."""

    id: str | None
    version: int
    quarter: int
    dueDate: dt.date | None
    amount: Money
    paidOn: dt.date | None
    transactionId: str | None


class CarriedView(Model):
    agi: Money | None = None
    totalTax: Money | None = None
    overpaymentApplied: Money | None = None
    capitalLossShort: Money | None = None
    capitalLossLong: Money | None = None
    basis8606: dict[str, Money] | None = None  # each filer's, by user id (S8.17)
    charitableCarryover: Money | None = None


class Carried(Model):
    agi: Money | None = None
    totalTax: Money | None = None
    overpaymentApplied: Money | None = None
    capitalLossShort: Money | None = None
    capitalLossLong: Money | None = None
    # Form 8606 is a person's own: a joint return carries each filer's basis (S8.17).
    basis8606: dict[IdOf("User"), Money] | None = None  # type: ignore[valid-type]
    charitableCarryover: Money | None = None


def _carried_json(carried: Carried) -> str:
    """The figures as stored: amounts as text, each filer's 8606 basis by user id."""
    out: dict = {}
    for k, v in carried.model_dump().items():
        if isinstance(v, dict):
            out[k] = {u: str(x) for u, x in v.items()}
        elif v is not None:
            out[k] = str(v)
    return exactjson.dumps(out)


class DocumentOut(Model):
    id: str
    direction: str
    form: str
    issuer: str | None
    accountId: str | None
    accountName: str | None
    filingId: str | None
    documentId: str | None
    fileName: str | None
    fileKind: str | None  # its file's kind (S9.9), which decides what crosses a link (S11.5.1)
    notes: str | None
    version: int


class FilingOut(Model):
    id: str
    jurisdiction: str
    place: str | None
    form: str
    label: str
    amendsId: str | None
    filingStatus: str | None
    preparedBy: str | None
    sentBy: str | None
    progress: str
    dueDate: dt.date | None
    extensionFiledOn: dt.date | None
    extendedDue: dt.date | None
    filedOn: dt.date | None
    confirmation: str | None
    resultKind: str | None
    resultAmount: Money | None
    resultTransactionId: str | None
    resultPaid: str | None  # the matched transaction, described
    overdue: bool
    payments: list[PaymentView]
    carried: CarriedView
    documents: list[DocumentOut]
    version: int


class ExpectedOut(Model):
    form: str
    issuer: str | None
    accountId: str | None
    why: SaidText
    document: DocumentOut | None


class LastYear(Model):
    filing: str
    figures: CarriedView
    filers: str  # whose book it was, of this book's filers (S8.17)
    joint: bool  # a joint return's, split between its filers (S8.18)
    names: dict[str, str]  # the names of those whose 8606 basis it carries
    # The filing's own result, the refund or the amount owed (S8.15.4, S8.17).
    resultKind: str | None
    resultAmount: Money | None


class DependentOut(Model):
    id: str
    personId: str
    name: str
    relation: str | None  # to the filers on Dec 31: daughter
    claimedAs: str
    months: int
    student: bool
    age: int | None  # on Dec 31; none without a birth year
    under17: bool
    under13: bool
    agesOut: list[str]
    claimedElsewhere: bool  # on another book of the year too
    accountIds: list[str]  # counted accounts in their name
    version: int


class Form8615Out(Model):
    name: str
    unearned: Money
    threshold: Money
    accounts: list[str]


class BookDetail(BookRow):
    bitcoinFees: str  # network fees on own transfers: sale or not-taxed (S8.19)
    fromLastYear: bool  # started from last year: its documents are expected again (S8.14.4)
    # A filer's share of last year's joint return's capital-loss carryover (S8.18), typed.
    carryoverShareShort: Money | None
    carryoverShareLong: Money | None
    magi: Money | None  # the return's modified AGI, typed (S8.6)
    dependents: list[DependentOut]
    # Last year's dependents this book left out, past a qualifying child's age (S8.14.5.4).
    dependentsLeftOut: list[str]
    form8615: list[Form8615Out]  # dependent children past the year's threshold
    claimedElsewhere: list[str]  # the book's filers claimed on another book of the year
    accounts: list[AccountRef]
    leftOut: list[AccountRef]
    addable: list[AccountRef]  # accounts the caller can see, not counted
    filings: list[FilingOut]
    expected: list[ExpectedOut]
    received: list[DocumentOut]  # received documents not on the expected list
    lastYear: list[LastYear]
    federalDue: dt.date
    # What a federal filing's *Extended to* offers as its default (R3.11, S8.15.3).
    federalExtendedDue: dt.date


def _dependent(d: dependents.Dependent) -> DependentOut:
    return DependentOut(
        id=d.row.id,
        personId=d.person.id,
        name=d.person.name,
        relation=d.relation,
        claimedAs=d.row.claimedAs,
        months=d.row.months,
        student=d.row.student,
        age=d.age,
        under17=d.under17,
        under13=d.under13,
        agesOut=d.agesOut,
        claimedElsewhere=d.claimedElsewhere,
        accountIds=d.accountIds,
        version=d.row.version,
    )


def _acct(s, a: Account, book_id: str) -> AccountRef:
    row = by_key(s, TaxBookAccount, bookId=book_id, accountId=a.id)
    live = row is not None and not row.deleted
    return AccountRef(
        id=a.id,
        name=a.name,
        type=a.type,
        ownerName=s.get(User, a.ownerId).displayName,
        rowId=row.id if live else None,
        rowVersion=row.version if live else 0,
    )


def _doc(s, d: TaxDocument) -> DocumentOut:
    a = s.get(Account, d.accountId) if d.accountId else None
    from ..store.entities.documents import Document

    r = s.get(Document, d.documentId) if d.documentId else None
    return DocumentOut(
        id=d.id,
        direction=d.direction,
        form=d.form,
        issuer=d.issuer,
        accountId=d.accountId,
        accountName=a.name if a else None,
        filingId=d.filingId,
        documentId=d.documentId,
        fileName=r.fileName if r is not None and not r.deleted else None,
        fileKind=r.kind if r is not None and not r.deleted else None,
        notes=d.notes,
        version=d.version,
    )


def _label(f: Filing) -> str:
    where = "Federal" if f.jurisdiction == "federal" else (f.place or f.jurisdiction.title())
    return f"{where} · {f.form}" + (" (amended)" if f.amendsId else "")


def _paid(s, t_id: str | None) -> str | None:
    t = s.get(Transaction, t_id) if t_id else None
    if t is None or t.deleted:
        return None
    a = s.get(Account, t.accountId)
    return f"{a.name} · {t.date:%b %-d} · {t.payee or ''} {t.amount:+,.2f}".replace("  ", " ")


def _filing(s, f: Filing, docs: list[TaxDocument], today: dt.date) -> FilingOut:
    pays = s.scalars(
        ordered(
            select(EstimatedPayment).where(
                EstimatedPayment.filingId == f.id, EstimatedPayment.deleted == false()
            ),
            "default",
        )
    )
    return FilingOut(
        id=f.id,
        jurisdiction=f.jurisdiction,
        place=f.place,
        form=f.form,
        label=_label(f),
        amendsId=f.amendsId,
        filingStatus=f.filingStatus,
        preparedBy=f.preparedBy,
        sentBy=f.sentBy,
        progress=f.progress,
        dueDate=f.dueDate,
        extensionFiledOn=f.extensionFiledOn,
        extendedDue=f.extendedDue,
        filedOn=f.filedOn,
        confirmation=f.confirmation,
        resultKind=f.resultKind,
        resultAmount=f.resultAmount,
        resultTransactionId=f.resultTransactionId,
        resultPaid=_paid(s, f.resultTransactionId),
        overdue=books.overdue(f, today),
        payments=[
            PaymentView(
                id=p.id,
                version=p.version,
                quarter=p.quarter,
                dueDate=p.dueDate,
                amount=p.amount,
                paidOn=p.paidOn,
                transactionId=p.transactionId,
            )
            for p in pays
        ],
        carried=CarriedView(
            **{k: v for k, v in exactjson.loads(f.carried).items() if k in Carried.model_fields}
        ),
        documents=[_doc(s, d) for d in docs if d.filingId == f.id],
        version=f.version,
    )


def detail(s, c: Caller, b: TaxBook, held: Perms) -> BookDetail:
    """A book the caller reads, in full: its accounts, documents and dependents are the
    book's, worked out as the server over every filer's accounts (S8.14.2)."""
    with scoping.as_server(s, "a tax book in full, for one who reads it") as srv:
        return _detail(srv, c, srv.get(TaxBook, b.id), held)


def _detail(s, c: Caller, b: TaxBook, held: Perms) -> BookDetail:
    today = clock.today()
    cnt = books.counted(s, b)
    docs = books.documents(s, b)
    exp = books.expected(s, b)
    matched = {e.document.id for e in exp if e.document is not None}
    counted_ids = {a.id for a in cnt.accounts}
    addable = [
        a
        for a, _ in access.accounts(s, c.id)
        if a.id not in counted_ids and a.id not in {x.id for x in cnt.leftOut}
    ]
    base = _row(s, b, held)
    deps = dependents.listed(s, b)
    return BookDetail(
        **base.model_dump(),
        bitcoinFees=b.bitcoinFees,
        fromLastYear=b.fromLastYear,
        carryoverShareShort=b.carryoverShareShort,
        carryoverShareLong=b.carryoverShareLong,
        magi=b.magi,
        dependents=[_dependent(d) for d in deps],
        dependentsLeftOut=dependents.left_out(s, b),
        form8615=[
            Form8615Out(**f.__dict__) for f in dependents.form_8615(s, b, deps, cnt.accounts)
        ],
        claimedElsewhere=[p.name for p in dependents.filers_claimed_elsewhere(s, b)],
        accounts=[_acct(s, a, b.id) for a in cnt.accounts],
        leftOut=[_acct(s, a, b.id) for a in cnt.leftOut],
        addable=[_acct(s, a, b.id) for a in addable],
        filings=[_filing(s, f, docs, today) for f in books.filings(s, b)],
        expected=[
            ExpectedOut(
                form=e.form,
                issuer=e.issuer,
                accountId=e.accountId,
                why=e.why,
                document=_doc(s, e.document) if e.document else None,
            )
            for e in exp
        ],
        received=[_doc(s, d) for d in docs if d.direction == "received" and d.id not in matched],
        lastYear=[
            LastYear(
                filing=_label(f),
                figures=CarriedView(
                    **{k: v for k, v in figures.items() if k in Carried.model_fields}
                ),
                filers=" and ".join(books.names(s, ly.filers)[u] for u in ly.filers),
                joint=ly.joint,
                names=books.names(s, list(figures.get("basis8606") or {})),
                resultKind=f.resultKind,
                resultAmount=f.resultAmount,
            )
            for f, figures, ly in books.carried_from_last_year(s, b)
        ],
        federalDue=books.federal_due(s, b.year),
        federalExtendedDue=books.federal_extended_due(b.year),
    )


@router.get("/tax-books/{book_id}", response_model=BookDetail)
def get_book(book_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        b, held = books.get(s, c.id, book_id)
        return detail(s, c, b, held)


class BookAccountRecord(Model):
    """An account a tax book counts or leaves out beyond what its filers' own say (S8.14.2):
    one the caller can see added (a custodial account in a child's name), or one of the
    filers' own left out. Deleted, the book counts it as its filers' accounts say."""

    bookId: IdOf("TaxBk")  # type: ignore[valid-type]
    accountId: IdOf("Acct")  # type: ignore[valid-type]
    counted: bool


def _book_account_filer(ctx, book_id: str):
    b, held = books.get(ctx.s, ctx.caller.id, book_id, "read")
    if not held.configurable:  # a helper edits filings, never what the book counts (S8.14.3)
        raise refuse(None, "filers-only", "Only its filers add or leave out accounts.", 403)
    return b


def _book_account_create(ctx, record_id: str, body: BookAccountRecord) -> None:
    s, c = ctx.s, ctx.caller
    b = _book_account_filer(ctx, body.bookId)
    access.account(s, c.id, body.accountId)
    have = by_key(s, TaxBookAccount, bookId=b.id, accountId=body.accountId)
    if have is not None and not have.deleted:
        raise refuse("accountId", "account-in-book", "Already in the book: change it.", 409)
    s.add(
        TaxBookAccount(
            id=record_id,
            bookId=b.id,
            accountId=body.accountId,
            counted=body.counted,
            addedById=c.id,
        )
    )


def _book_account_editable(ctx, record_id: str) -> TaxBookAccount:
    row = ctx.s.get(TaxBookAccount, record_id)
    if row is None or row.deleted:
        raise Problem(404, "not-found", "Not found")
    _book_account_filer(ctx, row.bookId)
    return row


def _book_account_update(ctx, row: TaxBookAccount, body: BookAccountRecord) -> None:
    if (body.bookId, body.accountId) != (row.bookId, row.accountId):
        raise refuse(
            "accountId",
            "account-fixed",
            "Cannot move this tax book's account to another book or account.",
        )
    row.counted, row.addedById = body.counted, ctx.caller.id


def _book_account_read(ctx, record_id: str) -> BookDetail:
    row = ctx.s.get(TaxBookAccount, record_id)
    b, held = books.get(ctx.s, ctx.caller.id, row.bookId, "read")
    return detail(ctx.s, ctx.caller, b, held)


save.register(
    save.Kind(
        prefix="TxBkA",
        entity=TaxBookAccount,
        fields=BookAccountRecord,
        create=_book_account_create,
        editable=_book_account_editable,
        current=lambda ctx, row: {
            "bookId": row.bookId,
            "accountId": row.accountId,
            "counted": row.counted,
        },
        update=_book_account_update,
        delete=lambda ctx, row: row.mark_deleted(ctx.caller.id),
        read=_book_account_read,
    )
)


# ---- Dependents (S8.14.5) ----


class CandidateOut(Model):
    personId: str
    name: str
    relation: str | None
    age: int | None
    suggest: str  # how they'd be claimed: qualifying child or relative
    suggestIfStudent: str  # the same, were they a full-time student


@router.get("/tax-books/{book_id}/dependent-candidates", response_model=list[CandidateOut])
def dependent_candidates(book_id: str, request: Request, c: Caller = Depends(caller)):
    """The household's people the caller sees, with their relation to the filers on Dec 31
    and how the family tree suggests claiming them (S8.14.5.1)."""
    with server(request).db.read(user=c.id) as s:
        b, _ = books.get(s, c.id, book_id, "write")
        return [
            CandidateOut(
                personId=x.person.id,
                name=x.person.name,
                relation=x.relation,
                age=x.age,
                suggest=dependents.suggest(x.descendant, x.age, False),
                suggestIfStudent=dependents.suggest(x.descendant, x.age, True),
            )
            for x in dependents.candidates(s, c.id, b)
        ]


class DependentIn(Model):
    personId: str
    claimedAs: str = "qualifying child"
    months: int = 12
    student: bool = False
    accountIds: list[str] = Field(default_factory=list)


def _dependent_values(s, c: Caller, b: TaxBook, body: DependentIn, row_id: str | None) -> dict:
    e: list[FieldError] = []
    if body.claimedAs not in dependents.CLAIMS:
        e.append(
            FieldError("claimedAs", "claimed-as-invalid", "Must be qualifying child or relative.")
        )
    if not 0 <= body.months <= 12:
        e.append(FieldError("months", "months-invalid", "Must be from 0 to 12."))
    refuse_all(e)
    try:
        p = people.get(s, c.id, body.personId)
    except Problem:
        raise refuse(
            "personId", "person-unknown", "Must be one of the household's people."
        ) from None
    # One the book already claims stays, though no longer offered (R3.14).
    kept = [d.personId for d in dependents.of_book(s, b) if d.id == row_id]
    refuse_all(people.unchoosable(s, "personId", [p.id], kept))
    if p.id in dependents.filer_people(s, b):
        raise refuse("personId", "dependent-filer", "A filer is not their own dependent.")
    for d in dependents.of_book(s, b):
        if d.personId == p.id and d.id != row_id:
            raise refuse("personId", "dependent-twice", "Already a dependent in this book.")
    counted = {a.id for a in books.counted(s, b).accounts}
    if any(i not in counted for i in body.accountIds):
        raise refuse("accountIds", "account-not-counted", "Must be accounts this book counts.")
    return {
        "personId": p.id,
        "claimedAs": body.claimedAs,
        "months": body.months,
        "student": body.student,
    }


def _own_dependent(s, c: Caller, dep_id: str) -> tuple[TaxBookDependent, TaxBook, str]:
    d = s.get(TaxBookDependent, dep_id)
    if d is None or d.deleted:
        raise Problem(404, "not-found", "Not found")
    b, held = books.get(s, c.id, d.bookId, "write")
    return d, b, held


# ---- Filings (S8.15) ----


STATUSES = (
    "Single",
    "Married filing jointly",
    "Married filing separately",
    "Head of household",
    "Qualifying surviving spouse",
)


def _filing_values(s, c: Caller, b: TaxBook, body: FilingRecord) -> dict:
    e: list[FieldError] = []
    place = (body.place or "").strip()
    if body.jurisdiction != "federal" and not place:
        e.append(FieldError("place", "place-missing", "This field is required."))
    if not body.form.strip():
        e.append(FieldError("form", "form-missing", "This field is required."))
    if body.progress not in ("not started", "in progress", "filed", "accepted", "rejected"):
        e.append(FieldError("progress", "progress-invalid", "Must say where it is."))
    if body.filingStatus and body.filingStatus not in STATUSES:
        e.append(
            FieldError("filingStatus", "status-invalid", "Must be one of the filing statuses.")
        )
    if body.sentBy and body.sentBy not in ("e-file", "paper"):
        e.append(FieldError("sentBy", "sent-invalid", "Must be e-file or paper."))
    if body.resultKind and body.resultKind not in ("refund", "owed", "none"):
        e.append(
            FieldError(
                "resultKind", "result-invalid", "Must be a refund, an amount owed or nothing."
            )
        )
    # A federal return has no state or locality; only a refund or an amount owed has an
    # amount and the transaction it was paid or received in (S8.15). Sent, refused (R3.11).
    e += not_of_kind(
        {
            "place": body.place if body.jurisdiction == "federal" else None,
            **(
                {}
                if body.resultKind in ("refund", "owed")
                else {
                    "resultAmount": body.resultAmount,
                    "resultTransactionId": body.resultTransactionId,
                }
            ),
        }
    )
    if body.progress in ("filed", "accepted") and not body.filedOn:
        e.append(FieldError("filedOn", "filed-on-missing", "This field is required."))
    # An extension is judged by its new due date, which is typed, never read from a blank
    # (R3.11, S8.15.3): a federal filing's field offers the default.
    if body.extensionFiledOn and not body.extendedDue:
        e.append(FieldError("extendedDue", "extended-due-missing", "This field is required."))
    # An original return's due date is typed, never read from a blank (R3.11, S8.15.3): a
    # federal filing's field offers the tax tables' date as its default. An amended return
    # has none of its own.
    if not body.amendsId and body.dueDate is None:
        e.append(FieldError("dueDate", "due-date-missing", "This field is required."))
    bases = body.carried.basis8606 or {}
    on = {f.userId for f in books.filers(s, b)}
    for u, v in bases.items():
        if u not in on:
            e.append(
                FieldError(
                    "carried.basis8606", "filer-unknown", "Must be one of the book's filers."
                )
            )
        elif v < 0:
            e.append(FieldError("carried.basis8606", "amount-invalid", "Must be zero or more."))
    refuse_all(e)
    if body.amendsId:
        amended = s.get(Filing, body.amendsId)
        if amended is None or amended.deleted or amended.bookId != b.id:
            raise refuse("amendsId", "filing-unknown", "Must be one of this book's filings.")
        # An amendment follows the return it amends (S8.15, S2.8.1): never filed before it.
        if body.filedOn and amended.filedOn and body.filedOn < amended.filedOn:
            raise refuse(
                "filedOn",
                "filed-before-original",
                "Must be on or after the day the return it amends was filed.",
            )
    if body.resultTransactionId:
        t = s.get(Transaction, body.resultTransactionId)
        if t is None or t.deleted:
            raise refuse("resultTransactionId", "not-found", "No such transaction.")
        access.account(s, c.id, t.accountId)
    return {
        "jurisdiction": body.jurisdiction,
        "place": place or None,
        "form": body.form.strip(),
        "amendsId": body.amendsId or None,
        "filingStatus": body.filingStatus or None,
        "preparedBy": (body.preparedBy or "").strip() or None,
        "sentBy": body.sentBy or None,
        "progress": body.progress,
        "dueDate": body.dueDate,
        "extensionFiledOn": body.extensionFiledOn,
        "extendedDue": body.extendedDue,
        "filedOn": body.filedOn,
        "confirmation": (body.confirmation or "").strip() or None,
        "resultKind": body.resultKind or None,
        "resultAmount": body.resultAmount,
        "resultTransactionId": body.resultTransactionId or None,
        "carried": _carried_json(body.carried),
    }


def _amending(s, c: Caller, b: TaxBook, f: Filing) -> None:
    """A filing made an amended federal return settles the edits made anyway before it
    (S8.15); one changed afterwards settles nothing more."""
    if f.jurisdiction == "federal" and f.amendsId:
        closed.settle(s, b, c.id, "amended")


def _own_filing(s, c: Caller, filing_id: str) -> tuple[Filing, TaxBook, str]:
    f = s.get(Filing, filing_id)
    if f is None or f.deleted:
        raise Problem(404, "not-found", "Not found")
    b, held = books.get(s, c.id, f.bookId, "write")
    return f, b, held


# ---- Tax documents (S8.16) ----


class DocumentIn(Model):
    direction: str = "received"
    form: str
    issuer: str | None = None
    accountId: str | None = None
    filingId: str | None = None
    documentId: str | None = None
    notes: str | None = None


def _doc_values(s, c: Caller, b: TaxBook, body: DocumentIn, had: str | None = None) -> dict:
    e: list[FieldError] = []
    if body.direction not in ("received", "filed"):
        e.append(FieldError("direction", "direction-invalid", "Must be received or filed."))
    if not body.form.strip():
        e.append(FieldError("form", "form-missing", "This field is required."))
    if body.direction == "filed" and not body.filingId:
        e.append(FieldError("filingId", "filing-missing", "This field is required."))
    # A document filed is kept in a filing; one received, in the tax book (S8.16): a filing
    # sent with it is refused at it (R3.11).
    if body.direction == "received":
        e += not_of_kind({"filingId": body.filingId})
    refuse_all(e)
    if body.filingId:
        f = s.get(Filing, body.filingId)
        if f is None or f.deleted or f.bookId != b.id:
            raise refuse("filingId", "filing-unknown", "Must be one of this book's filings.")
    if body.accountId:
        access.account(s, c.id, body.accountId)
    if body.documentId and body.documentId != had:
        documents.to_attach(s, c.id, body.documentId)
    return {
        "direction": body.direction,
        "form": body.form.strip(),
        "issuer": (body.issuer or "").strip() or None,
        "accountId": body.accountId or None,
        "filingId": body.filingId,
        "documentId": body.documentId or None,
        "notes": body.notes or None,
    }


def _own_doc(s, c: Caller, doc_id: str) -> tuple[TaxDocument, TaxBook, str]:
    d = s.get(TaxDocument, doc_id)
    if d is None or d.deleted:
        raise Problem(404, "not-found", "Not found")
    b, held = books.get(s, c.id, d.bookId, "write")
    return d, b, held


class Forms(Model):
    received: list[str]
    filed: list[str]
    statuses: list[str]


@router.get("/tax-forms", response_model=Forms)
def forms(request: Request, c: Caller = Depends(caller)):
    return Forms(received=list(RECEIVED_FORMS), filed=list(FILED_FORMS), statuses=list(STATUSES))


# ---------- filings and their estimated payments in a dialog's draft (S12.15, S13.8.11) ----------


class FilingRecord(Model):
    """A filing as a draft saves it: its estimated payments are records of their own
    (`EstPy`), so each keeps its matched transaction."""

    bookId: IdOf("TaxBk")  # type: ignore[valid-type]
    jurisdiction: Literal["federal", "state", "local"] = "federal"
    place: str | None = None
    form: str = "Form 1040"
    amendsId: IdOf("Filng") | None = None  # type: ignore[valid-type]
    filingStatus: str | None = None
    preparedBy: str | None = None
    sentBy: str | None = None
    progress: str = "not started"
    dueDate: dt.date | None = None
    extensionFiledOn: dt.date | None = None
    extendedDue: dt.date | None = None
    filedOn: dt.date | None = None
    confirmation: str | None = None
    resultKind: str | None = None
    resultAmount: Money | None = None
    resultTransactionId: IdOf("Txn") | None = None  # type: ignore[valid-type]
    carried: Carried = Field(default_factory=Carried)


class PaymentRecord(Model):
    """An estimated tax payment of a filing (S8.15), matched to its transaction."""

    filingId: IdOf("Filng")  # type: ignore[valid-type]
    quarter: int
    dueDate: dt.date | None = None
    amount: Money
    paidOn: dt.date | None = None
    transactionId: IdOf("Txn") | None = None  # type: ignore[valid-type]


FILING_FIELDS = tuple(f for f in FilingRecord.model_fields if f not in ("bookId", "carried"))


def _filing_create(ctx, record_id: str, body: FilingRecord) -> None:
    s, c = ctx.s, ctx.caller
    b, _ = books.get(s, c.id, body.bookId)
    f = Filing(id=record_id, bookId=b.id, **_filing_values(s, c, b, body))
    s.add(f)
    s.flush()
    _amending(s, c, b, f)


def _filing_editable(ctx, record_id: str) -> Filing:
    return _own_filing(ctx.s, ctx.caller, record_id)[0]


def _filing_current(ctx, f: Filing) -> dict:
    carried = {k: v for k, v in exactjson.loads(f.carried).items() if k in Carried.model_fields}
    return {"bookId": f.bookId, "carried": carried, **{k: getattr(f, k) for k in FILING_FIELDS}}


def _filing_update(ctx, f: Filing, body: FilingRecord) -> None:
    s, c = ctx.s, ctx.caller
    if body.bookId != f.bookId:
        raise refuse("bookId", "filing-fixed", "Cannot move a filing to another book.")
    if body.amendsId == f.id:
        raise refuse("amendsId", "amends-itself", "A filing cannot amend itself.")
    b, _ = books.get(s, c.id, f.bookId, "write")
    was = f.jurisdiction == "federal" and f.amendsId is not None
    values = _filing_values(s, c, b, body)
    # The return an amendment amends was filed first (S8.15, S2.8.1): its filing day moves no
    # later than the earliest of its amendments filed.
    amended_on = s.scalar(
        select(func.min(Filing.filedOn)).where(
            Filing.amendsId == f.id, Filing.deleted == false(), Filing.filedOn.is_not(None)
        )
    )
    if body.filedOn and amended_on and body.filedOn > amended_on:
        raise refuse(
            "filedOn",
            "filed-after-amendment",
            f"Must be on or before the day its amended return was filed ({amended_on:%b %-d, %Y}).",
        )
    for k, v in values.items():
        setattr(f, k, v)
    if not was:
        _amending(s, c, b, f)


def _filing_delete(ctx, f: Filing) -> None:
    """Its estimated payments go with it (schema.md §4)."""
    f.mark_deleted(ctx.caller.id)


def _filing_read(ctx, record_id: str) -> FilingOut:
    s = ctx.s
    f = s.get(Filing, record_id)
    docs = list(
        s.scalars(ordered(select(TaxDocument).where(TaxDocument.bookId == f.bookId), "default"))
    )
    return _filing(s, f, [d for d in docs if not d.deleted], clock.today())


def _payment_values(ctx, body: PaymentRecord) -> dict:
    e: list[FieldError] = []
    if not 1 <= body.quarter <= 4:
        e.append(FieldError("quarter", "quarter-invalid", "Must be 1 to 4."))
    if body.amount < 0:
        e.append(FieldError("amount", "amount-invalid", "Must be zero or more."))
    refuse_all(e)
    if body.transactionId:
        t = ctx.s.get(Transaction, body.transactionId)
        if t is None or t.deleted:
            raise refuse("transactionId", "not-found", "No such transaction.")
        access.account(ctx.s, ctx.caller.id, t.accountId)
    return body.model_dump(exclude={"filingId"})


def _payment_create(ctx, record_id: str, body: PaymentRecord) -> None:
    _own_filing(ctx.s, ctx.caller, body.filingId)
    ctx.s.add(EstimatedPayment(id=record_id, filingId=body.filingId, **_payment_values(ctx, body)))


def _payment_editable(ctx, record_id: str) -> EstimatedPayment:
    p = ctx.s.get(EstimatedPayment, record_id)
    if p is None or p.deleted:
        raise Problem(404, "not-found", "Not found")
    _own_filing(ctx.s, ctx.caller, p.filingId)
    return p


PAYMENT_FIELDS = ("quarter", "dueDate", "amount", "paidOn", "transactionId")


def _payment_update(ctx, p: EstimatedPayment, body: PaymentRecord) -> None:
    if body.filingId != p.filingId:
        raise refuse("filingId", "payment-fixed", "Cannot move a payment to another filing.")
    for k, v in _payment_values(ctx, body).items():
        setattr(p, k, v)


def _payment_read(ctx, record_id: str) -> PaymentView:
    p = ctx.s.get(EstimatedPayment, record_id)
    return PaymentView(id=p.id, version=p.version, **{k: getattr(p, k) for k in PAYMENT_FIELDS})


save.register(
    save.Kind(
        prefix="Filng",
        entity=Filing,
        fields=FilingRecord,
        create=_filing_create,
        editable=_filing_editable,
        current=_filing_current,
        update=_filing_update,
        delete=_filing_delete,
        read=_filing_read,
    )
)
save.register(
    save.Kind(
        prefix="EstPy",
        entity=EstimatedPayment,
        fields=PaymentRecord,
        create=_payment_create,
        editable=_payment_editable,
        current=lambda ctx, p: {
            "filingId": p.filingId,
            **{k: getattr(p, k) for k in PAYMENT_FIELDS},
        },
        update=_payment_update,
        delete=lambda ctx, p: p.mark_deleted(ctx.caller.id),
        read=_payment_read,
    )
)


# ---------- a book, its dependents and documents in a dialog's draft (S12.15, S13.8.11) ----------


class BookRecord(Model):
    """A tax book as a draft saves it (S8.14): its year and filers are chosen when it is made;
    how it reads bitcoin network fees may change (S8.19)."""

    year: int
    filers: list[IdOf("User")] = Field(  # type: ignore[valid-type]
        default_factory=list, json_schema_extra={"uniqueItems": True}
    )
    fromLastYear: bool = True
    bitcoinFees: Literal["sale", "not-taxed"] = "sale"
    # A filer's share of last year's joint return's capital-loss carryover, filing separately
    # (S8.17, S8.18): typed, the Summary counts it.
    carryoverShareShort: Money | None = None
    carryoverShareLong: Money | None = None
    # The return's modified AGI, typed from it, which its Roth IRA contributions are read
    # against (S8.6): none until typed.
    magi: Money | None = None


class DependentRecord(DependentIn):
    """A dependent of a book (S8.14.5), with the accounts in their name it counts."""

    bookId: IdOf("TaxBk")  # type: ignore[valid-type]
    accountIds: list[str] = Field(default_factory=list, json_schema_extra={"uniqueItems": True})


class TaxDocumentRecord(DocumentIn):
    """A tax document of a book (S8.16), received or filed, with its file."""

    bookId: IdOf("TaxBk")  # type: ignore[valid-type]


def _book_create(ctx, record_id: str, body: BookRecord) -> None:
    _, left = _make_book(ctx.s, ctx.caller, body, record_id)
    ctx.notes[record_id] = left


def _book_editable(ctx, record_id: str) -> TaxBook:
    return books.get(ctx.s, ctx.caller.id, record_id, "write")[0]


def _book_current(ctx, b: TaxBook) -> dict:
    filers = [
        f.userId
        for f in ctx.s.scalars(
            ordered(select(TaxBookFiler).where(TaxBookFiler.bookId == b.id), "default")
        )
    ]
    return {"year": b.year, "filers": filers, "fromLastYear": b.fromLastYear,
            "bitcoinFees": b.bitcoinFees, "carryoverShareShort": b.carryoverShareShort,
            "carryoverShareLong": b.carryoverShareLong, "magi": b.magi}  # fmt: skip


def _book_update(ctx, b: TaxBook, body: BookRecord) -> None:
    """How the book reads bitcoin network fees on transfers between the owner's accounts
    (S8.19): a sale, the default, or not taxed, as a preparer may read them; a joint
    carryover's share (S8.18); and the return's modified AGI (S8.6)."""
    current = _book_current(ctx, b)
    for fixed in ("year", "filers", "fromLastYear"):
        if getattr(body, fixed) != current[fixed]:
            raise refuse(fixed, "book-fixed", "Cannot change a book's year or filers.")
    b.bitcoinFees = body.bitcoinFees
    for share, v in _carryover_shares(body).items():
        setattr(b, share, v)
    b.magi = body.magi


def _carryover_shares(body: BookRecord) -> dict[str, Decimal | None]:
    """A filer's share of last year's joint carryover (S8.18), as the book is made or changed:
    each a loss carried over, none until typed."""
    shares = {k: getattr(body, k) for k in ("carryoverShareShort", "carryoverShareLong")}
    for share, v in shares.items():
        if v is not None and v < 0:
            raise refuse(
                share, "amount-invalid", "Must be a loss carried over, as a positive amount."
            )
    return shares


def _book_delete(ctx, b: TaxBook) -> None:
    books.get(ctx.s, ctx.caller.id, b.id, "deletable")
    b.mark_deleted(ctx.caller.id)


def _book_read(ctx, record_id: str) -> NewBookOut:
    b, held = books.get(ctx.s, ctx.caller.id, record_id)
    return NewBookOut(**_row(ctx.s, b, held).model_dump(),
                      dependentsLeftOut=ctx.notes.get(record_id, []))  # fmt: skip


def _dep_create(ctx, record_id: str, body: DependentRecord) -> None:
    s, c = ctx.s, ctx.caller
    b, _ = books.get(s, c.id, body.bookId)
    d = TaxBookDependent(id=record_id, bookId=b.id, **_dependent_values(s, c, b, body, record_id))
    s.add(d)
    s.flush()
    dependents.set_accounts(s, d, list(body.accountIds), clock.now(), c.id)


def _dep_editable(ctx, record_id: str) -> TaxBookDependent:
    return _own_dependent(ctx.s, ctx.caller, record_id)[0]


def _dep_current(ctx, d: TaxBookDependent) -> dict:
    return {"bookId": d.bookId, "personId": d.personId, "claimedAs": d.claimedAs,
            "months": d.months, "student": d.student,
            "accountIds": dependents.account_ids(ctx.s, d)}  # fmt: skip


def _dep_update(ctx, d: TaxBookDependent, body: DependentRecord) -> None:
    s, c = ctx.s, ctx.caller
    if body.bookId != d.bookId:
        raise refuse("bookId", "dependent-fixed", "Cannot move a dependent to another book.")
    _, b, _ = _own_dependent(s, c, d.id)
    for k, v in _dependent_values(s, c, b, body, d.id).items():
        setattr(d, k, v)
    dependents.set_accounts(s, d, list(body.accountIds), clock.now(), c.id)


def _dep_read(ctx, record_id: str) -> DependentOut:
    d = ctx.s.get(TaxBookDependent, record_id)
    b, _ = books.get(ctx.s, ctx.caller.id, d.bookId)
    return next(_dependent(x) for x in dependents.listed(ctx.s, b) if x.row.id == record_id)


def _doc_create(ctx, record_id: str, body: TaxDocumentRecord) -> None:
    s, c = ctx.s, ctx.caller
    b, _ = books.get(s, c.id, body.bookId)
    s.add(TaxDocument(id=record_id, bookId=b.id, **_doc_values(s, c, b, body)))


def _doc_editable(ctx, record_id: str) -> TaxDocument:
    return _own_doc(ctx.s, ctx.caller, record_id)[0]


DOC_FIELDS = ("direction", "form", "issuer", "accountId", "filingId", "documentId", "notes")


def _doc_update(ctx, d: TaxDocument, body: TaxDocumentRecord) -> None:
    """Its form, issuer, account, notes and file; a file is checked as one to attach only
    when it is newly given, so a co-filer changes a document the other filer filed."""
    s, c = ctx.s, ctx.caller
    if body.bookId != d.bookId:
        raise refuse("bookId", "document-fixed", "Cannot move a document to another book.")
    _, b, _ = _own_doc(s, c, d.id)
    for k, v in _doc_values(s, c, b, body, d.documentId).items():
        setattr(d, k, v)


def _doc_read(ctx, record_id: str) -> DocumentOut:
    return _doc(ctx.s, ctx.s.get(TaxDocument, record_id))


save.register(
    save.Kind(
        prefix="TaxBk",
        entity=TaxBook,
        fields=BookRecord,
        create=_book_create,
        editable=_book_editable,
        current=_book_current,
        update=_book_update,
        delete=_book_delete,
        read=_book_read,
    )
)
save.register(
    save.Kind(
        prefix="TxDep",
        entity=TaxBookDependent,
        fields=DependentRecord,
        create=_dep_create,
        editable=_dep_editable,
        current=_dep_current,
        update=_dep_update,
        delete=lambda ctx, d: d.mark_deleted(ctx.caller.id),
        read=_dep_read,
    )
)
save.register(
    save.Kind(
        prefix="TxDoc",
        entity=TaxDocument,
        fields=TaxDocumentRecord,
        create=_doc_create,
        editable=_doc_editable,
        current=lambda ctx, d: {"bookId": d.bookId, **{f: getattr(d, f) for f in DOC_FIELDS}},
        update=_doc_update,
        delete=lambda ctx, d: d.mark_deleted(ctx.caller.id),
        read=_doc_read,
    )
)
