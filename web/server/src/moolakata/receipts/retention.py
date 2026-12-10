"""File retention and pruning (requirements S14.10): when each file of a receipt or statement
expires, worked out from when the records it is attached to ended (docs/schema.md §6) and their
retention periods, never stored; what Settings › Storage shows; and file pruning, which removes
expired files and those only deleted receipts name, and keeps every record.

A record's end and period, by what the file is attached to:

- a transaction: ends on its date, or at the sale of the last share of a lot it made (open
  until then); its period is its category's (a subcategory takes its parent's), the longest of
  its splits', and none for a transfer or an uncategorised one;
- an account (a statement): ends with the statement's period (its date), or without one with
  the account's last transaction once closed; its period is Settings › Storage's *Keep
  statements for*. Another document on it (a loan's closing disclosure) ends when the account
  closes (a loan paid off), and takes the statements' period;
- a physical-asset item ends at its sale, and has no period: it has no category, so its files
  are kept for ever (S14.10.2, G#675);
- a qualified expense or a donation ends on its date; a gift given or received at the later of
  its year's end and its purchase, else stays open; each takes its transaction's
  period, and has none without one.

A deleted record ended no later than its deletion. A file expires at the latest end plus the
longest period; with Keep on, attached to nothing, or with any record without a period, it is
kept for ever; while any record hasn't ended, it is kept while it is open.
"""

import contextlib
import datetime as dt
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy import false, select, true
from sqlalchemy.orm import Session

from .. import clock, settings
from ..loans import is_loan
from ..store import views
from ..store.entities.accounts import Account, Category, Lot, Split, Transaction
from ..store.entities.assets import Item
from ..store.entities.education import Gift, QualifiedExpense
from ..store.entities.giving import Donation
from ..store.entities.receipts import Receipt, ReceiptLink
from ..store.repos import ledger as repo
from ..store.sortings import ordered
from . import file_path

log = logging.getLogger("moolakata.receipts")

SOON_DAYS = 90
OPEN_WHAT = {
    "transaction": "the lot",
    "account": "the account",
    "gift": "the gift",
}


def add_years(day: dt.date, years: int) -> dt.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # Feb 29
        return day.replace(year=day.year + years, day=28)


@dataclass
class Retention:
    state: str  # forever, open, until, expired, pruned
    until: dt.date | None = None
    soon: bool = False  # within 90 days
    openWhat: str | None = None
    category: str | None = None  # the category, or Statements, that sets the period
    years: int | None = None
    link: str | None = None  # the link whose record sets the period
    # The record setting it is a loan's (an account's) document, not a statement (S9.3): kept
    # while the loan is open, then the statements' period.
    document: bool = False

    @property
    def label(self) -> str:
        if self.state == "forever":
            return "Kept for ever"
        if self.state == "open":
            return f"Kept while {self.openWhat or 'what it belongs to'} is open"
        if self.state == "expired":
            return f"Expired {self.until:%b %Y}, prunable"
        if self.state == "until":
            return f"Kept until {self.until:%b %Y}"
        return "File pruned"


class Context:
    """What working out many files' retention reads once: categories, the statements' period,
    and each account's replayed lots."""

    def __init__(self, s: Session, today: dt.date | None = None):
        self.s = s
        self.today = today or clock.today()
        self.cats = {c.id: c for c in s.scalars(ordered(select(Category), "default"))}
        self.statements = settings.get(s, "keepStatementsYears")
        self._lot_ends: dict[str, dict[str, dt.date | None]] = {}

    def years(self, category_id: str | None) -> tuple[int | None, str | None]:
        """A category's period and the category that sets it; a subcategory without its own
        takes its parent's. Categories have two levels (the category save refuses a third), so
        a parent is a top-level one."""
        c = self.cats.get(category_id)
        if c is not None and c.keepReceiptsYears is None and c.parentId:
            c = self.cats.get(c.parentId)
        if c is None or c.keepReceiptsYears is None:
            return None, None
        return c.keepReceiptsYears, c.name

    def lot_ends(self, account_id: str) -> dict[str, dt.date | None]:
        """Each lot's end in an account: the sale of its last share, None while open."""
        if account_id not in self._lot_ends:
            a = self.s.get(Account, account_id)
            ends: dict[str, dt.date | None] = {}
            if a is not None:
                rp = repo.load(self.s, a).replay()
                open_ids = {x.lotId for x in rp.open if x.lotId}
                for d in rp.disposals:
                    if d.lotId and d.lotId not in open_ids:
                        ends[d.lotId] = max(ends.get(d.lotId) or d.soldOn, d.soldOn)
                for lot_id in open_ids:
                    ends[lot_id] = None
            self._lot_ends[account_id] = ends
        return self._lot_ends[account_id]


def _deleted(s, row, end: dt.date | None) -> dt.date | None:
    """A record's end: the earlier of its declared end and when it was deleted, itself or
    with what it belongs to, as its Effective view says (an account's transactions and items
    with the account; schema.md §6.2)."""
    table = sa.inspect(type(row)).local_table
    if views.parents(table):
        view = views.view_table(table)
        at = s.scalar(select(view.c.effectiveDeletedAt).where(view.c.id == row.id))
    else:
        at = row.deletedAt
    if at is None:
        return end
    gone = at.date()
    return gone if end is None else min(end, gone)


def _transaction(ctx: Context, t: Transaction | None) -> tuple[dt.date | None, int | None, str]:
    """(end, period, category) of a transaction; a missing one ended long ago."""
    if t is None:
        return dt.date.min, None, ""
    end: dt.date | None = t.date
    for lot in ctx.s.scalars(ordered(select(Lot).where(Lot.transactionId == t.id), "default")):
        lot_end = ctx.lot_ends(t.accountId).get(lot.id, t.date)
        end = None if lot_end is None or end is None else max(end, lot_end)
    end = _deleted(ctx.s, t, end)
    if t.transferId is not None or t.kind.startswith("transfer"):
        return end, None, ""
    splits = list(
        ctx.s.scalars(
            ordered(
                select(Split).where(Split.transactionId == t.id, Split.deleted == false()),
                "default",
            )
        )
    )
    parts = [(x.categoryId, x.amount) for x in splits] if splits else [(t.categoryId, t.amount)]
    found = [(ctx.years(c), abs(amount)) for c, amount in parts]
    if any(y is None for (y, _), _ in found):
        return end, None, ""
    # The longest period sets it, named by its part's category: among parts kept as long, the
    # largest amount's, then the first by name (S14.10.2).
    (years, name), _ = min(found, key=lambda f: (-f[0][0], -f[1], f[0][1]))
    return end, years, name


def _link(ctx: Context, link: ReceiptLink, r: Receipt) -> tuple[dt.date | None, int | None, str]:
    s = ctx.s
    if link.kind == "transaction":
        return _transaction(ctx, s.get(Transaction, link.itemId))
    if link.kind == "account":
        # A statement ends with its period, which its date is (S1.3.3); one without a date
        # stays while its account is open, as another document on it does (S14.10.1.2).
        a = s.get(Account, link.itemId)
        if a is None:
            return dt.date.min, ctx.statements, "Statements"
        end = r.date if link.statement and r.date is not None else a.closedOn
        return _deleted(s, a, end), ctx.statements, "Statements"
    row = {
        "item": Item,
        "expense": QualifiedExpense,
        "gift": Gift,
        "donation": Donation,
    }[link.kind]
    x = s.get(row, link.itemId)
    if x is None:
        return dt.date.min, None, ""
    if link.kind == "item":
        # No category, so no period: kept for ever, sold or not (S14.10.2, G#675).
        return _deleted(s, x, x.soldOn), None, ""
    txn = s.get(Transaction, x.transactionId) if x.transactionId else None
    _, years, name = _transaction(ctx, txn)
    if link.kind == "gift":
        if x.status in ("given", "received"):
            # Every gift but an idea has its year (S7.8.2).
            day = dt.date(x.occasionYear, 12, 31)
            end = max(day, txn.date) if txn is not None else day
        else:
            end = None
    else:
        end = x.date
    return _deleted(s, x, end), years, name


def retention(ctx: Context, r: Receipt, ignore_keep: bool = False) -> Retention:
    """When the file expires (S14.10.2); `ignore_keep`: as it would without Keep, which its
    dialog shows beside the toggle (S14.10.3)."""
    if r.filePrunedAt is not None:
        return Retention("pruned")
    if r.keep and not ignore_keep:
        return Retention("forever")
    links = list(
        ctx.s.scalars(
            ordered(
                select(ReceiptLink).where(
                    ReceiptLink.receiptId == r.id, ReceiptLink.deleted == false()
                ),
                "default",
            )
        )
    )
    if not links:
        return Retention("forever")
    found = [(_link(ctx, x, r), x.kind, x.id) for x in links]
    if any(years is None for (_, years, _), _, _ in found):
        return Retention("forever")
    docs = {x.id: x for x in links if x.kind == "account" and not x.statement}
    # Among records still open, the first by name, then by the link's id, never the order the
    # rows came in (S14.10.2).
    open_ = [(name, by, kind) for (end, _, name), kind, by in found if end is None]
    if open_:
        _, by, kind = min(open_)
        if by not in docs:
            return Retention("open", openWhat=OPEN_WHAT.get(kind))
        a = ctx.s.get(Account, docs[by].itemId)
        what = "the loan" if a is not None and is_loan(a.type) else "the account"
        return Retention("open", openWhat=what, category="Statements", years=ctx.statements,
                         link=by, document=True)  # fmt: skip
    end = max(e for (e, _, _), _, _ in found)
    # The longest period sets it; among links kept as long, the one whose record ends latest,
    # then the first category by name, then the link's id (S14.10.2).
    (_, years, name), _, by = min(
        found, key=lambda f: (-f[0][1], -f[0][0].toordinal(), f[0][2], f[2])
    )
    if end == dt.date.min:
        end = r.createdAt.date()
    until = add_years(end, years)
    doc = by in docs
    if until <= ctx.today:
        return Retention("expired", until, category=name, years=years, link=by, document=doc)
    soon = (until - ctx.today).days <= SOON_DAYS
    return Retention("until", until, soon, category=name, years=years, link=by, document=doc)


# ---------- Settings › Storage (S14.10.4) ----------


def _size(receipts_dir: Path, file_id: str) -> int:
    p = file_path(receipts_dir, file_id)
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _dir_bytes(path: Path) -> int:
    if not path.is_dir():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


@dataclass
class Group:
    files: int = 0
    bytes: int = 0


@dataclass
class Storage:
    receiptsBytes: int
    expired: Group
    later: Group  # expiring later, or kept while open
    forever: Group
    pruned: int
    byYear: dict[int, dict[str, Group]] = field(default_factory=dict)  # coming years
    expiredBy: dict[str, Group] = field(default_factory=dict)  # by category, to prune
    # Files in the receipts directory that no receipt row names, deleted rows included: left
    # behind when an older database was restored under files written later (S14.6), or half
    # written under a temporary name when the server stopped (S14.10.5).
    orphans: Group = field(default_factory=Group)
    # Files only deleted receipts name, which keep no file (S9.7): prunable on their own.
    deleted: Group = field(default_factory=Group)


def storage(s: Session, receipts_dir: Path, today: dt.date | None = None) -> Storage:
    ctx = Context(s, today)
    out = Storage(_dir_bytes(receipts_dir), Group(), Group(), Group(), 0)
    years: dict[int, dict[str, Group]] = defaultdict(lambda: defaultdict(Group))
    seen_files: set[str] = set()
    pruned = select(sa.func.count()).select_from(Receipt).where(Receipt.filePrunedAt.is_not(None))
    out.pruned = s.scalar(pruned) or 0
    for r in s.scalars(ordered(select(Receipt).where(Receipt.deleted == false()), "default")):
        rt = retention(ctx, r)
        if rt.state == "pruned":
            continue
        # A file shared by several receipts counts once, with the first.
        size = 0 if r.fileId in seen_files else _size(receipts_dir, r.fileId)
        seen_files.add(r.fileId)
        g = {"expired": out.expired, "forever": out.forever}.get(rt.state, out.later)
        g.files += 1
        g.bytes += size
        if rt.state == "expired":
            e = out.expiredBy.setdefault(rt.category, Group())
            e.files += 1
            e.bytes += size
        elif rt.state == "until":
            y = years[rt.until.year][rt.category]
            y.files += 1
            y.bytes += size
    out.byYear = {k: dict(v) for k, v in sorted(years.items())}
    for r in deleted_only(s):
        out.deleted.files += 1
        out.deleted.bytes += 0 if r.fileId in seen_files else _size(receipts_dir, r.fileId)
        seen_files.add(r.fileId)
    for p in orphan_files(s, receipts_dir):
        out.orphans.files += 1
        out.orphans.bytes += p.stat().st_size
    return out


# A receipt's file, and one a write left under its temporary name (`keys.files.write`) when the
# server stopped before renaming it (S14.10.5).
SWEPT = (".mkr", ".tmp")


def _named(s: Session) -> set[str]:
    """The files' names receipt rows give, deleted rows included (S9.7)."""
    return {
        f"{fid}.mkr"
        for (fid,) in s.execute(ordered(select(Receipt.fileId), "default", model=Receipt))
    }


def orphan_files(s: Session, receipts_dir: Path) -> list[Path]:
    """The files no receipt row names, a temporary one a write left among them."""
    if not receipts_dir.is_dir():
        return []
    named = _named(s)
    return sorted(p for p in receipts_dir.iterdir() if p.suffix in SWEPT and p.name not in named)


def remove_orphans(srv, s: Session) -> tuple[int, int]:
    """Remove the orphan files, by the receipts folder's one sweep rule (filestore.py): never
    one an upload is still writing, nor one younger than the grace. The count and bytes freed."""
    gone = srv.files.of(srv.config.receipts_dir).sweep(lambda: _named(s), SWEPT)
    return len(gone), sum(size for _, size in gone)


def deleted_only(s: Session) -> list[Receipt]:
    """The deleted receipts with a file no live receipt needs (S9.7, S14.10.5)."""
    needed = select(Receipt.fileId).where(
        Receipt.deleted == false(), Receipt.filePrunedAt.is_(None)
    )
    return list(
        s.scalars(
            ordered(
                select(Receipt).where(
                    Receipt.deleted == true(),
                    Receipt.filePrunedAt.is_(None),
                    Receipt.fileId.not_in(needed),
                ),
                "oldest first",
            )
        )
    )


def prunable(
    s: Session, categories: list[str] | None, deleted: bool = False, today: dt.date | None = None
):
    """The expired receipts, of the categories named (all when none are), and with `deleted`
    the deleted receipts whose file no live one needs."""
    ctx = Context(s, today)
    out = []
    for r in s.scalars(ordered(select(Receipt).where(Receipt.deleted == false()), "oldest first")):
        rt = retention(ctx, r)
        if rt.state == "expired" and (categories is None or rt.category in categories):
            out.append(r)
    return out + (deleted_only(s) if deleted else [])


def mark_pruned(s: Session, rows: list[Receipt], by: str) -> set[str]:
    """Mark the receipts pruned, with every receipt naming a file no live receipt still needs;
    the files to remove once this is committed (`remove_pruned`), so a rollback never leaves
    a row *not pruned* over a file that is gone (S14.10.5)."""
    now = clock.now()
    for r in rows:
        r.filePrunedAt, r.filePrunedById, r.thumbnail = now, by, None
    s.flush()
    out = set()
    for file_id in {r.fileId for r in rows if r.fileId}:
        # Needed only by a live receipt: a deleted one doesn't count (S14.10.5).
        if _needed(s, file_id):
            continue
        # Every receipt naming the file goes with it, deleted ones included, so none is left
        # counted as a deleted receipt's file that is gone (S14.10.4).
        for other in s.scalars(
            ordered(
                select(Receipt).where(Receipt.fileId == file_id, Receipt.filePrunedAt.is_(None)),
                "default",
            )
        ):
            other.filePrunedAt, other.filePrunedById, other.thumbnail = now, by, None
        out.add(file_id)
    return out


def _needed(s: Session, file_id: str) -> bool:
    return (
        s.scalar(
            select(Receipt.id).where(
                Receipt.fileId == file_id,
                Receipt.filePrunedAt.is_(None),
                Receipt.deleted == false(),
            )
        )
        is not None
    )


def file_sizes(srv, file_ids: set[str]) -> int:
    """The bytes the files take, those still there."""
    total = 0
    for file_id in file_ids:
        with contextlib.suppress(FileNotFoundError):
            total += file_path(srv.config.receipts_dir, file_id).stat().st_size
    return total


def remove_pruned(srv, file_ids: set[str]) -> int:
    """Once the prune is committed, remove each file no live receipt names, checked again (an
    upload of the same bytes may have reused it since), and none an upload is reusing this
    moment (filestore.py); the bytes freed. A removal that fails leaves a file no record
    names, for Settings › Storage's orphans (S16.17)."""
    receipts_dir = srv.config.receipts_dir
    store = srv.files.of(receipts_dir)
    freed = 0
    for file_id in sorted(file_ids):
        with srv.db.read(unscoped="storage: whether a pruned file is still needed") as s:
            if _needed(s, file_id):
                continue
        try:
            freed += store.remove(file_path(receipts_dir, file_id).name)
        except OSError:
            log.warning("a pruned receipt file could not be removed; it is left as an orphan")
    return freed
