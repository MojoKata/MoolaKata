"""Tax books (requirements S8.14–S8.17): who holds one (its accepted filers as owners, others
through a share), the accounts it counts, the federal due date, the documents expected from the
accounts held and last year's, and what last year's filings carried forward."""

import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import false, func, select
from sqlalchemy.orm import Session

from .. import access
from ..projections import taxtables
from ..said import Said, esc, said, words
from ..store import scoping
from ..store.entities.accounts import Account, Transaction
from ..store.entities.education import Person
from ..store.entities.taxes import (
    Filing,
    TaxBook,
    TaxBookAccount,
    TaxBookFiler,
    TaxDocument,
)
from ..store.entities.users import User
from ..store.sortings import ordered, sort_key
from ..store.tables import people as tp


def filers(s: Session, book: TaxBook) -> list[TaxBookFiler]:
    return list(
        s.scalars(
            ordered(
                select(TaxBookFiler).where(
                    TaxBookFiler.bookId == book.id, TaxBookFiler.deleted == false()
                ),
                "default",
            )
        )
    )


def visible(s: Session, user_id: str) -> list[tuple[TaxBook, access.Perms]]:
    """The books the user holds or helps with (TaxBookAccess), newest first."""
    return access.listing(s, TaxBook, user_id, sorting="default")


def get(s: Session, user_id: str, book_id: str, need: str = "read") -> tuple[TaxBook, access.Perms]:
    """`need`: *read*, *write*, or a permission's name (what it counts: *configurable*;
    deleting it: *deletable*)."""
    from ..errors import Problem

    p = access.perms(s, TaxBook, book_id, user_id)
    b = s.get(TaxBook, book_id) if p is not None else None
    if b is None:
        raise Problem(404, "not-found", "Not found")
    want = {"read": None, "write": "writable"}.get(need, need)
    if want is not None and not getattr(p, want):
        if want == "deletable":
            # A helper with write changes it, yet only its filers delete it (S8.14.3).
            raise Problem(403, "filers-only", "Only its filers delete a tax book.")
        raise Problem(
            403, "read-only", "Cannot change this tax book: it is shared with you to read only."
        )
    return b, p


def overrides(s: Session, book: TaxBook) -> list[TaxBookAccount]:
    """The book's choices of what it counts (S8.14.2): each account left out, or added and by
    whom."""
    return list(
        s.scalars(
            ordered(
                select(TaxBookAccount).where(
                    TaxBookAccount.bookId == book.id, TaxBookAccount.deleted == false()
                ),
                "default",
            )
        )
    )


@dataclass
class Counted:
    accounts: list[Account]  # counted, each once
    leftOut: list[Account]  # the filers' own, left out
    added: list[str]  # ids counted though not the filers' own


def counted(s: Session, book: TaxBook) -> Counted:
    """The accepted filers' own accounts, each once even when they share them with each
    other, plus those added, less those left out (S8.14.2)."""
    who = [f.userId for f in filers(s, book) if f.acceptedAt is not None]
    own = list(
        s.scalars(
            ordered(
                select(Account).where(Account.ownerId.in_(who), Account.deleted == false()),
                "default",
            )
        )
    )
    rows = overrides(s, book)
    over = {o.accountId: o.counted for o in rows}
    adders = {o.accountId: o.addedById for o in rows}
    kept = [a for a in own if over.get(a.id, True)]
    left = [a for a in own if not over.get(a.id, True)]
    added = [i for i, on in over.items() if on and i not in {a.id for a in own}]
    extra = [
        a
        for a in (s.get(Account, i) for i in added)
        if a is not None and not a.deleted and _still_seen(s, a, adders[a.id], who)
    ]
    return Counted(kept + extra, left, [a.id for a in extra])


def _still_seen(s: Session, a: Account, adder: str, who: list[str]) -> bool:
    """An added account counts only while the filer who added it can still see it, and only
    while they are an accepted filer (S8.14.2)."""
    return adder in who and access.perms(s, Account, a.id, adder) is not None


def federal_due(s: Session, year: int) -> dt.date:
    """The federal return's due date for a tax year, from the tax tables (the following
    year's April 15), moved past a weekend or a legal holiday (Emancipation Day among them)."""
    from .dates import next_business_day

    f = taxtables.figures(s, year)
    month, day = f["federalDueMonth"], f["federalDueDay"]
    return next_business_day(dt.date(year + 1, int(month), int(day)))


def federal_extended_due(year: int) -> dt.date:
    """Where a federal extension (Form 4868) moves the return's due date: six months on, Oct
    15 of the following year, moved as the due date is (S8.15.3)."""
    from .dates import next_business_day

    return next_business_day(dt.date(year + 1, 10, 15))


def filings(s: Session, book: TaxBook) -> list[Filing]:
    return list(
        s.scalars(
            ordered(
                select(Filing).where(Filing.bookId == book.id, Filing.deleted == false()), "default"
            )
        )
    )


def due_of(f: Filing) -> dt.date | None:
    return f.extendedDue or f.dueDate


def overdue(f: Filing, today: dt.date) -> bool:
    """Past its due date, not filed, and no extension that still runs (S8.15)."""
    due = due_of(f)
    return (
        due is not None
        and due < today
        and f.progress not in ("filed", "accepted")
        and f.amendsId is None
    )


def documents(s: Session, book: TaxBook) -> list[TaxDocument]:
    return list(
        s.scalars(
            ordered(
                select(TaxDocument).where(
                    TaxDocument.bookId == book.id, TaxDocument.deleted == false()
                ),
                "default",
            )
        )
    )


@dataclass
class Expected:
    form: str
    issuer: str | None
    accountId: str | None
    why: Said | str  # what makes it expected, its amounts as data (S12.3)
    document: TaxDocument | None = None  # received, when it is


def _paid_in(s: Session, a: Account, year: int) -> bool:
    """Whether money came into the account in the year, beyond trades."""
    return _moved(s, a, year, Transaction.amount > 0)


def _paid_out(s: Session, a: Account, year: int) -> bool:
    """Whether money left the account in the year, beyond trades."""
    return _moved(s, a, year, Transaction.amount < 0)


def _moved(s: Session, a: Account, year: int, which) -> bool:
    """Whether the account has a cash transaction in the year for which `which` holds."""
    q = (
        select(func.count())
        .select_from(Transaction)
        .where(
            Transaction.accountId == a.id,
            Transaction.deleted == false(),
            Transaction.date >= dt.date(year, 1, 1),
            Transaction.date <= dt.date(year, 12, 31),
            Transaction.instrumentId.is_(None),
            which,
        )
    )
    return bool(s.scalar(q))


def _interest(s: Session, a: Account, year: int) -> Decimal:
    return s.scalar(
        select(func.sum(Transaction.amount)).where(
            Transaction.accountId == a.id,
            Transaction.deleted == false(),
            Transaction.kind == "interest",
            Transaction.date >= dt.date(year, 1, 1),
            Transaction.date <= dt.date(year, 12, 31),
        )
    ) or Decimal(0)


def expected(s: Session, book: TaxBook) -> list[Expected]:
    """The documents expected (S8.8, S8.16.1): from each counted account, and every one
    received last year; each matched to what was received."""
    y = book.year
    out: list[Expected] = []
    for a in counted(s, book).accounts:
        inst = a.institution or a.name
        forms: list[tuple[str, str]] = []
        if a.type == "brokerage":
            forms.append(("1099 (composite)", "a taxable brokerage account"))
        elif a.type in ("checking", "savings", "money-market", "cd"):
            if _interest(s, a, y) >= 10:
                forms.append(("1099-INT", said("{0:0} or more of interest", Decimal(10))))
        elif a.type in ("ira", "roth-ira"):
            if _paid_in(s, a, y):
                forms.append(("5498", "contributions"))
            if _paid_out(s, a, y):
                forms.append(("1099-R", "distributions"))
        elif a.type in ("401k", "403b", "457b"):
            if _paid_out(s, a, y):
                forms.append(("1099-R", "distributions"))
        elif a.type == "hsa":
            forms.append(("5498-SA", "an HSA"))
            if _paid_out(s, a, y):
                forms.append(("1099-SA", "distributions"))
        elif a.type == "529":
            if _paid_out(s, a, y):
                forms.append(("1099-Q", "withdrawals"))
        elif a.type in ("mortgage", "heloc"):
            forms.append(("1098", "mortgage interest"))
        elif a.type == "student-loan":
            forms.append(("1098-E", "student-loan interest"))
        elif a.type == "crypto-exchange":
            forms.append(("1099-DA", "a crypto exchange"))
        for form, why in forms:
            w = words(why)
            told = (
                Said(f"From {esc(a.name)}: {w.text}", w.amounts)
                if w.amounts
                else f"From {a.name}: {w.text}"
            )
            out.append(Expected(form, inst, a.id, told))
    # Last year's received documents are expected again, when the book starts from last year
    # (S8.14.4).
    lys = last_years(s, book) if book.fromLastYear else []
    with scoping.as_server(s, "last year's documents, by filer", expire=False) as srv:
        kept = [(ly.book, documents(srv, ly.book)) for ly in lys]
    for prev, docs in kept:
        for d in docs:
            if d.direction != "received":
                continue
            if any(
                e.form == d.form
                and (
                    (e.accountId is not None and e.accountId == d.accountId)
                    or (e.issuer is not None and e.issuer == d.issuer)
                )
                for e in out
            ):
                continue
            out.append(Expected(d.form, d.issuer, d.accountId, f"Received in {prev.year}"))
    # A dependent's documents (S8.14.5.3): a student's 1098-T, and a childcare provider's
    # statement when childcare was paid for one under 13.
    from . import dependents

    deps = dependents.listed(s, book)
    # Last year's 1098-Ts, expected again from their college, stand for the first students.
    known = sum(e.form == "1098-T" for e in out)
    for d in [d for d in deps if d.row.student][known:]:
        out.append(Expected("1098-T", None, None, f"For {d.person.name}: a student"))
    young = [d.person.name for d in deps if d.under13]
    if young and dependents.childcare_paid(s, book, [a.id for a in counted(s, book).accounts]):
        out.append(
            Expected(
                "Childcare provider statement",
                None,
                None,
                f"For {' and '.join(young)}: childcare paid",
            )
        )
    received = [d for d in documents(s, book) if d.direction == "received"]
    used: set[str] = set()
    for e in out:
        for d in received:
            if d.id in used or d.form != e.form:
                continue
            if (
                (e.accountId and d.accountId == e.accountId)
                or (e.issuer and d.issuer and d.issuer.lower() == e.issuer.lower())
                or (e.accountId is None and e.issuer is None)
            ):
                e.document = d
                used.add(d.id)
                break
    return out


def accepted(s: Session, book: TaxBook) -> bool:
    """Whether every filer named has accepted the book."""
    return all(f.acceptedAt is not None for f in filers(s, book))


def accepted_on(s: Session, user_id: str, year: int, but: str | None = None) -> TaxBook | None:
    """The year's book the user is an accepted filer of, `but` one aside: a filer has one book
    a year (S8.14.1)."""
    for b in s.scalars(
        ordered(
            select(TaxBook)
            .join(TaxBookFiler)  # on its one foreign key, bookId
            .where(
                TaxBook.year == year,
                TaxBook.deleted == false(),
                TaxBookFiler.userId == user_id,
                TaxBookFiler.deleted == false(),
                TaxBookFiler.acceptedAt.is_not(None),
            ),
            "default",
        )
    ):
        if b.id != but:
            return b
    return None


@dataclass
class LastYear:
    """One of last year's books, and which of this book's filers it was theirs (S8.17)."""

    book: TaxBook
    filers: list[str]  # user ids
    joint: bool  # filed by more filers than this book's who were on it: theirs to split


def last_years(s: Session, book: TaxBook) -> list[LastYear]:
    """Last year's books: for each filer of this one, the book they were an accepted filer of
    (one book a year each, S8.14.1); one book, or two after filing separately. Nothing until
    every filer of this one has accepted it: nothing of a filer's year before shows till then."""
    if not accepted(s, book):
        return []
    # Read as the server: each filer's own last year is theirs, though the reader (a spouse,
    # a helper) may never have been shown the other's book.
    with scoping.as_server(s, "a tax book's last year, by filer", expire=False) as srv:
        return _last_years(srv, book)


def _last_years(s: Session, book: TaxBook) -> list[LastYear]:
    by: dict[str, tuple[TaxBook, list[str]]] = {}
    # Each book's filers in the order a couple is named, as its carried-over names read
    # (S10.10.7).
    for f in in_couple_order(s, filers(s, book)):
        b = accepted_on(s, f.userId, book.year - 1)
        if b is not None:
            by.setdefault(b.id, (b, []))[1].append(f.userId)
    out = []
    for b, who in by.values():
        # Filed by more filers than this book's who were on it (so jointly): a carryover to
        # split.
        on = [x for x in filers(s, b) if x.acceptedAt is not None]
        out.append(LastYear(b, who, joint=len(who) < len(on)))
    return sorted(out, key=sort_key(TaxBook, of=lambda ly: ly.book))


def carried_from_last_year(s: Session, book: TaxBook) -> list[tuple[Filing, dict, LastYear]]:
    """Each of last year's books' carried figures, by filing, with its result."""
    out = []
    lys = last_years(s, book)
    with scoping.as_server(s, "last year's carried figures, by filer", expire=False) as srv:
        found = [(f, ly) for ly in lys for f in filings(srv, ly.book)]
    for f, ly in found:
        # A filing's carried figures hold only those typed (S8.17): none typed, none carried;
        # its result, the refund or amount owed, is carried with them (S8.15.4).
        figures = json.loads(f.carried)
        if figures or f.resultKind:
            out.append((f, figures, ly))
    return out


def federal_figures(s: Session, book: TaxBook) -> list[tuple[dict, LastYear]]:
    """Each of last year's books' federal figures as carried: an amended return's, once there
    is one, else the original's."""
    out = []
    lys = last_years(s, book)
    with scoping.as_server(s, "last year's federal figures, by filer", expire=False) as srv:
        by_book = {ly.book.id: filings(srv, ly.book) for ly in lys}
    for ly in lys:
        federal = [f for f in by_book[ly.book.id] if f.jurisdiction == "federal"]
        pick = [f for f in federal if f.amendsId] or federal
        for f in pick[-1:]:
            out.append((json.loads(f.carried), ly))
    return out


def carryover(s: Session, book: TaxBook) -> tuple[Decimal, Decimal, bool]:
    """The capital-loss carryover into the book (S8.17), short and long: last year's federal
    returns' summed (joint after separate). A joint return's, filing separately after it, is
    the filers' to split (S8.18): the book's share once typed, none until then, and whether it
    is still to type. The book has one share, of every joint return it splits, counted once."""
    short = long_ = Decimal(0)
    split = carried = False
    for figures, ly in federal_figures(s, book):
        if ly.joint:
            split = True
            # Figures are saved as typed, "0.00" too: only a carryover above 0 is one to split.
            carried = carried or any(
                Decimal(str(figures.get(k) or 0)) for k in ("capitalLossShort", "capitalLossLong")
            )
            continue
        short += Decimal(str(figures.get("capitalLossShort") or 0))
        long_ += Decimal(str(figures.get("capitalLossLong") or 0))
    if split:
        short += book.carryoverShareShort or Decimal(0)
        long_ += book.carryoverShareLong or Decimal(0)
    typed = book.carryoverShareShort is not None or book.carryoverShareLong is not None
    return short, long_, carried and not typed


def names(s: Session, ids: list[str]) -> dict[str, str]:
    """Each user's name, whether or not the reader still reads the user (one made inactive): a
    book the reader sees names whoever it names (R3.14), and only the name is read."""
    stmt = select(User.id, User.displayName).where(User.id.in_(ids))
    return dict(s.execute(scoping.unscoped(stmt, "the users a tax book names (R3.14)")).all())


def in_couple_order(s: Session, fs: list[TaxBookFiler]) -> list[TaxBookFiler]:
    """The filers in the order a couple is named (S10.10.7): by their people's sex and name,
    men first (a user's name is their person's, S10.10.1), however the reader reaches them."""
    stmt = select(User.id.label("userId"), Person.id, Person.sex, Person.name)
    stmt = stmt.join(Person, Person.id == User.personId)
    stmt = stmt.where(User.id.in_([f.userId for f in fs]))
    stmt = scoping.unscoped(stmt, "the order a tax book's filers are named in")
    who = {r.userId: r for r in s.execute(stmt)}
    return sorted(fs, key=sort_key(tp.Person, "couple", of=lambda f: who[f.userId]))
