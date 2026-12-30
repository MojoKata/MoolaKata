"""The records a shared item sends a link (link-protocol.md §4.4.1, §6): for each kind, the tables
whose rows cross, each row found by its `changeSeq` (docs/schema.md §8.6) and ordered by the
date it belongs to, so a change travels oldest to newest across every item together (S11.4).

A source is one table's rows for the items of one kind, of two sorts:

- **its own**: rows that name the item, on the table or through a parent row (`via`), such as a
  transaction (its account) or a split (its transaction's account). One crosses when it was
  written after the change's `from`, or whole for an item sent whole.
- **reached**: rows the item's own rows use, such as the categories and instruments an
  account's transactions name, or the closes of what it holds (`reach`, the rows that use
  them). One crosses when it was written after `from`, or when every row that uses it was, so
  a row newly used crosses with the row that first uses it.

Each row crosses whole, in this server's schema, with its `changeSeq`, but for the columns a
kind keeps home (`omit`: a wallet's node wallet, an account's connection) and the entries a
kind sends small (`columns`: a gift's transaction)."""

import datetime as dt
import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import (
    Column,
    MetaData,
    Table,
    Text,
    and_,
    cast,
    false,
    func,
    literal,
    or_,
    select,
    true,
    tuple_,
    union_all,
)

from ..store.data_version import STAMP
from ..store.sortings import declare, ordered
from ..store.tables import metadata

# How many rows one query of a source reads at a time: tuning, so a part holds no more than a
# few of these besides its own records.
CHUNK = 200  # pragma: no mutate

# The rows a change streams, a source's records or the files (files.py): no table's, each read
# as a date (`_d`, blank for none), a key (`_k`) and the item it is sent for (`_i`), listed
# oldest first, then by key (docs/schema.md §9), as each part's `after` pages through them.
STREAM = Table(
    "ChangeRow",
    MetaData(),
    Column("_d", Text),
    Column("_k", Text, primary_key=True),
    Column("_i", Text, primary_key=True),
    info={"sortings": declare({"default": ("_d", "_k", "_i")})},
)


def T(name: str):
    return metadata.tables[name]


@dataclass(frozen=True)
class Source:
    """One table's rows for an item of `kind`.

    Its own rows: `item` the column naming the item, on the table or on the last of `via`, the
    tables it is reached through (each a table and its join to the one before). Reached rows:
    `reach`, each a query of the rows that use one (`rid`, the column of this table they name,
    `match`; `item`; `seq`, the using row's `changeSeq`). `date`: the column it is ordered by,
    on the table or the last of `via` (none: it comes first, before every dated record).
    `keep`: a further condition, given the items in the change; `needs`: whether an item sends
    it at all (a share's Include receipts); `omit`: columns sent empty; `columns`: the only
    columns sent, the rest empty; `mask`: the row as it crosses, given the items and what was
    read with it, `extra` (labeled columns a mask reads, never sent)."""

    kind: str
    table: str
    item: str = "id"
    date: str | None = None
    via: tuple = ()
    reach: tuple = ()
    match: str = "id"
    keep: Callable | None = None
    needs: Callable | None = None
    omit: tuple[str, ...] = ()
    columns: tuple[str, ...] | None = None
    mask: Callable | None = None
    extra: Callable | None = None

    @property
    def t(self):
        return T(self.table)

    def _extra(self) -> list:
        return self.extra() if self.extra is not None else []

    def _last(self):
        return T(self.via[-1][0]) if self.via else self.t

    def date_col(self):
        """The row's date as text ("" for none), so every source sorts alike."""
        if self.date is None:
            return literal("")
        holder = self.t if self.date in self.t.c else self._last()
        return func.coalesce(cast(holder.c[self.date], Text), "")

    def key_col(self):
        """A row's key: its id, or, for a table with none, its table and its primary key."""
        t = self.t
        if "id" in t.c:
            return t.c.id
        parts = [cast(c, Text) for c in t.primary_key.columns]
        out = literal(f"{t.name}:")
        for i, p in enumerate(parts):
            out = out + (literal("|") + p if i else p)
        return out

    def query(self, items, whole: list[str], changed: list[str], since: int | None, up_to: int):
        """The source's rows in the change, as a query of the date (`_d`), key (`_k`) and
        item (`_i`) each is ordered by, then its columns: every one up to `upTo` of an item
        sent whole, and of the rest those written after `from` or newly used."""
        whole, changed = self._needed(items, whole), self._needed(items, changed)
        t, seq, since = self.t, self.t.c[STAMP], since or 0
        cols = [c for c in t.c if not c.computed]
        if not (whole or changed):
            return select(
                literal("").label("_d"),
                literal("").label("_k"),
                literal("").label("_i"),
                *cols,
                *self._extra(),
            ).where(false())
        if self.reach:
            used = union_all(*(r() for r in self.reach)).subquery()
            per = (
                select(used.c.rid, used.c.item, func.min(used.c.seq).label("seq"))
                .where(used.c.item.in_(whole + changed), used.c.seq <= up_to)
                .group_by(used.c.rid, used.c.item)
                .subquery()
            )
            item = per.c.item
            q = select(self.date_col().label("_d"), self.key_col().label("_k"), item.label("_i"))
            q = q.add_columns(*cols, *self._extra())
            q = q.select_from(t.join(per, t.c[self.match] == per.c.rid))
            fresh = (seq > since) | (per.c.seq > since)
        else:
            joined = t
            for name, on in self.via:
                joined = joined.join(T(name), on())
            item = (self._last()).c[self.item]
            q = select(self.date_col().label("_d"), self.key_col().label("_k"), item.label("_i"))
            q = q.add_columns(*cols, *self._extra()).select_from(joined)
            fresh = seq > since
        terms = []
        if whole:
            terms.append(item.in_(whole))
        if changed:
            terms.append(item.in_(changed) & fresh)
        q = q.where(seq <= up_to, or_(*terms))
        if self.keep is not None:
            q = q.where(self.keep(items, item))
        return q

    def _needed(self, items, ids: list[str]) -> list[str]:
        if self.needs is None:
            return ids
        return [i for i in ids if i in items and self.needs(items[i])]

    def row(self, m, items) -> dict:
        out = {}
        for c in self.t.c:
            if c.computed:
                continue
            v = m[c.name]
            if c.name in self.omit or (
                self.columns is not None and c.name not in self.columns and c.name != STAMP
            ):
                v = None
            out[c.name] = plain(v)
        if self.mask is not None:
            out = self.mask(out, items, m)
        return out


def _on(a: str, ac: str, b: str, bc: str = "id"):
    return lambda: T(a).c[ac] == T(b).c[bc]


def _live(*tables: str):
    return and_(*(T(n).c.deleted == false() for n in tables))


def _path(rid, item, seq, *, frm, where=()):
    """One query of the rows that use a reached row: the column naming it, the item, and the
    using row's `changeSeq`, live rows only."""
    return lambda: (
        select(rid().label("rid"), item().label("item"), seq().label("seq"))
        .select_from(frm())
        .where(*where())
    )


def _by(table: str, col: str, item: str = "accountId"):
    """A reached row used by one column of an item's own table."""
    return _path(
        lambda: T(table).c[col],
        lambda: T(table).c[item],
        lambda: T(table).c[STAMP],
        frm=lambda: T(table),
        where=lambda: (_live(table), T(table).c[col].is_not(None)),
    )


def _by_txn(table: str, col: str, on: str = "transactionId"):
    """A reached row used by a row of an account's transactions (a split's category)."""
    return _path(
        lambda: T(table).c[col],
        lambda: T("Transaction").c.accountId,
        lambda: T(table).c[STAMP],
        frm=lambda: T(table).join(T("Transaction"), T(table).c[on] == T("Transaction").c.id),
        where=lambda: (_live(table, "Transaction"), T(table).c[col].is_not(None)),
    )


# ---------- what an account uses ----------

LOAN_CATEGORIES = (
    "budgetCategoryId",
    "interestCategoryId",
    "escrowCategoryId",
    "pmiCategoryId",
    "feesCategoryId",
    "principalCategoryId",
)


def _account_categories():
    return (
        _by("Transaction", "categoryId"),
        _by_txn("Split", "categoryId"),
        *(_by("Loan", c) for c in LOAN_CATEGORIES),
    )


def _account_instruments():
    """The instruments an account holds, trades or has held, and the underlyings of its
    options and strategies (S11.3.1.1.1)."""
    return (
        _by("Transaction", "instrumentId"),
        _by("Lot", "instrumentId"),
        _by("Holding", "instrumentId"),
        _by("HoldingCheck", "instrumentId"),
        _by("CorporateAction", "instrumentId"),
        _by("Strategy", "underlyingId"),
        _path(
            lambda: T("StrategyLeg").c.instrumentId,
            lambda: T("Strategy").c.accountId,
            lambda: T("StrategyLeg").c[STAMP],
            frm=lambda: T("StrategyLeg").join(
                T("Strategy"), T("StrategyLeg").c.strategyId == T("Strategy").c.id
            ),
            where=lambda: (_live("StrategyLeg", "Strategy"),),
        ),
        # An option's underlying, whether or not the account holds it.
        _path(
            lambda: T("OptionContract").c.underlyingId,
            lambda: T("Transaction").c.accountId,
            lambda: T("Transaction").c[STAMP],
            frm=lambda: T("Transaction").join(
                T("OptionContract"),
                T("OptionContract").c.instrumentId == T("Transaction").c.instrumentId,
            ),
            where=lambda: (_live("Transaction", "OptionContract"),),
        ),
    )


def _parents(paths):
    """The parents of the categories `paths` reach, so each is named as its source names it
    (S11.3.1.1.1: their names and parents)."""

    def one(p):
        def q():
            inner = p().subquery()
            c = T("Category")
            return (
                select(c.c.parentId.label("rid"), inner.c.item, inner.c.seq)
                .select_from(inner.join(c, c.c.id == inner.c.rid))
                .where(c.c.parentId.is_not(None))
            )

        return q

    return tuple(one(p) for p in paths)


def _public_tag(items, item):
    """A tag crosses only when it is public (S2.6.1, S11.5.2)."""
    return T("Tag").c.public == true()


def _tagged_public(table: str):
    """A row tagging something with a public tag (a transaction's, a document's)."""

    def keep(items, item):
        tag = T("Tag")
        return T(table).c.tagId.in_(select(tag.c.id).where(tag.c.public == true()))

    return keep


def _shared_together(items, item):
    """A relationship crosses only between two people both shared with one of the viewer's
    people (S11.3.1.1.2): those worked out from them are worked out on the receiving side."""
    persons = [it for it in items.values() if it.kind == "person"]
    pairs = [
        (a.id, b.id) for a in persons for b in persons if a.id != b.id and a.viewers & b.viewers
    ]
    if not pairs:
        return false()
    r = T("Relationship")
    return tuple_(r.c.person1Id, r.c.person2Id).in_(pairs)


def _documents(it) -> bool:
    """Whether an item sends any of its documents: a tick for either kind (S11.5.1)."""
    return it.sends_files


def _ticked_kind(document_id: Callable):
    """A document's row, or a row naming one, crosses with an item only when the item's share
    ticks the document's kind: Include receipts for a receipt, Include documents for any other
    (S11.5.1)."""

    def keep(items, item):
        d = T("Document")
        kind = select(d.c.kind).where(d.c.id == document_id()).scalar_subquery()
        receipts = [i for i, it in items.items() if it.ticks[0]]
        others = [i for i, it in items.items() if it.ticks[1]]
        return or_(
            and_(kind == "receipt", item.in_(receipts)),
            and_(kind != "receipt", item.in_(others)),
        )

    return keep


def _both(*keeps: Callable) -> Callable:
    return lambda items, item: and_(*(k(items, item) for k in keeps))


def _file_kind():
    d, td = T("Document"), T("TaxDocument")
    return [select(d.c.kind).where(d.c.id == td.c.documentId).scalar_subquery().label("_fileKind")]


def _file_unless_ticked(row: dict, items, m) -> dict:
    """A tax book's document names its file only while the share ticks the file's kind: without
    the tick the file stays home, and the document crosses alone (S11.5.1)."""
    it = items.get(m["_i"])
    if it is not None and it.sends(m["_fileKind"]):
        return row
    return {**row, "documentId": None}


def _account_not_shared(row: dict, items, m) -> dict:
    """A gift's transaction as a small entry: its date and amount, and its account only when
    that account is shared with the same people, else none: *an account not shared*
    (S11.3.1)."""
    plan = items.get(m["_i"])
    acct = items.get(row.get("accountId"))
    same = plan is not None and acct is not None and acct.kind == "account"
    if not (same and plan.viewers <= acct.viewers):
        row = {**row, "accountId": None}
    return row


def _alike(items, item_id: str) -> set[str]:
    """The accounts shared with every one of an item's people: the only ones whose
    transactions its rows name (S11.3.1)."""
    holder = items[item_id]
    return {a.id for a in items.values() if a.kind == "account" and holder.viewers <= a.viewers}


def stand_in(item_id: str, transaction_id: str) -> str:
    """A transaction of an account not shared with every one of an item's people, as the
    item's rows name it: the same for that item and transaction every time, and nothing else
    of it (S10.3.4, S11.3)."""
    return "~" + hashlib.sha256(f"{item_id}|{transaction_id}".encode()).hexdigest()[:12]


# The account of the transaction a budget's move names, read with the move.
TXN_ACCOUNT = "_txnAccount"


def _txn_account(table: str):
    def extra() -> list:
        txn = T("Transaction")
        return [
            select(txn.c.accountId)
            .where(txn.c.id == T(table).c.transactionId)
            .scalar_subquery()
            .label(TXN_ACCOUNT)
        ]

    return extra


def _txn_stood_in(col: str) -> Callable:
    """A budget's row naming a transaction (`col`, its account read with it): by its id only
    when its account is shared with the same people, else by a stand-in, so the copy learns no
    id of a transaction it isn't shared (S10.3.4)."""

    def mask(row: dict, items, m) -> dict:
        if row[col] and m[TXN_ACCOUNT] not in _alike(items, m["_i"]):
            return {**row, col: stand_in(m["_i"], row[col])}
        return row

    return mask


def _owned(table: str, *columns: str):
    """Whether each account a budget's row names (`columns`) is the budget owner's own, read
    with the row as `_own_<column>`."""

    def extra() -> list:
        acct, budget = T("Account"), T("Budget")
        owner = select(budget.c.ownerId).where(budget.c.id == T(table).c.budgetId)
        return [
            (
                select(acct.c.ownerId).where(acct.c.id == T(table).c[c]).scalar_subquery()
                == owner.scalar_subquery()
            ).label(f"_own_{c}")
            for c in columns
        ]

    return extra


def _on_link(items) -> set[str]:
    return {a.id for a in items.values() if a.kind == "account"}


def _accounts_named(*columns: str) -> Callable:
    """A budget's row naming accounts (`columns`): each by its id, the accounts it is built from
    named to everyone it is shared with (S10.3.4); another's account shared with its owner
    only when it crosses the link as an item of its own, as the budget names it to no one else
    (R3.4)."""

    def mask(row: dict, items, m) -> dict:
        shared = _on_link(items)
        out = dict(row)
        for c in columns:
            if row[c] and not m[f"_own_{c}"] and row[c] not in shared:
                out[c] = None
        return out

    return mask


def _then(*masks: Callable) -> Callable:
    """Masks applied in turn."""

    def mask(row: dict, items, m) -> dict:
        for f in masks:
            row = f(row, items, m)
        return row

    return mask


def _then_extra(*extras: Callable) -> Callable:
    return lambda: [c for e in extras for c in e()]


def _built_from_here(table: str, parent: str) -> Callable:
    """A row pairing a budget or portfolio (`parent`) with an account it is built from crosses
    when the account is its owner's own, or another's that crosses the link as an item of its
    own (R3.4, S10.3.4)."""

    def keep(items, item):
        t, acct, up = T(table), T("Account"), T(parent)
        own = select(acct.c.id).where(
            acct.c.ownerId == select(up.c.ownerId).where(up.c.id == item).scalar_subquery()
        )
        return or_(t.c.accountId.in_(own), t.c.accountId.in_(sorted(_on_link(items))))

    return keep


def _transactions_alike(items, item):
    """A budget's leave-out, naming a transaction, crosses only when its account is shared with
    the same people as the budget: its key is the pair, so it can't cross under a stand-in
    (S11.3.1)."""
    t, tx = T("BudgetLeaveOuts"), T("Transaction")
    terms = []
    for h in items.values():
        alike = sorted(_alike(items, h.id)) if h.kind == "budget" else []
        if alike:
            named = t.c.transactionId.in_(select(tx.c.id).where(tx.c.accountId.in_(alike)))
            terms.append(and_(item == h.id, named))
    return or_(*terms) if terms else false()


def _benchmark_since(items, item):
    """A portfolio's benchmark closes from the earliest day of its accounts (S11.3.1.1.5)."""
    pa, tx, price = T("PortfolioAccounts"), T("Transaction"), T("Price")
    first = (
        select(func.min(tx.c.date))
        .select_from(tx.join(pa, pa.c.accountId == tx.c.accountId))
        .where(pa.c.portfolioId == item, pa.c.deleted == false(), tx.c.deleted == false())
        .scalar_subquery()
    )
    return price.c.date >= first


def _benchmark():
    pf, ins = T("Portfolio"), T("Instrument")
    return _path(
        lambda: ins.c.id,
        lambda: pf.c.id,
        lambda: pf.c[STAMP],
        frm=lambda: pf.join(ins, ins.c.symbol == pf.c.benchmark),
        where=lambda: (_live("Portfolio", "Instrument"),),
    )


def _owners_typed(items, item):
    """The owner's own typed prices, never another user's (S4.10)."""
    acct, tp = T("Account"), T("TypedPrice")
    return tp.c.userId == select(acct.c.ownerId).where(acct.c.id == item).scalar_subquery()


def _kind_is(table: str, kind: str):
    return lambda items, item: T(table).c.kind == kind


def _giving_year():
    """A giving plan's donations are its owner's in its year (S7.9.1)."""
    return lambda: and_(
        T("Donation").c.ownerId == T("GivingPlan").c.ownerId,
        func.strftime("%Y", T("Donation").c.date) == cast(T("GivingPlan").c.year, Text),
    )


_INSTRUMENTS = _account_instruments()
_CATEGORIES = _account_categories()
_BUDGET_CATEGORIES = (
    _by("BudgetLine", "categoryId", "budgetId"),
    _by("BudgetMove", "fromCategoryId", "budgetId"),
    _by("BudgetMove", "toCategoryId", "budgetId"),
)
_GIFT_PERSONS = (
    _by("GiftPlanReceivers", "personId", "planId"),
    _by("GiftBudget", "personId", "planId"),
    _path(
        lambda: T("GiftPersons").c.personId,
        lambda: T("Gift").c.planId,
        lambda: T("GiftPersons").c[STAMP],
        frm=lambda: T("GiftPersons").join(T("Gift"), T("GiftPersons").c.giftId == T("Gift").c.id),
        where=lambda: (_live("GiftPersons", "Gift"),),
    ),
)


def _via_txn(table: str, col: str = "transactionId"):
    return (("Transaction", _on(table, col, "Transaction")),)


# What each kind sends as records (link-protocol.md §6, S11.3.1).
SOURCES: tuple[Source, ...] = (
    # An account: the account and its type's own rows, what it holds and trades, and what it
    # uses. Its Bitcoin node wallet and its connection stay home: they name this server's own
    # set-up, and a wallet's keys and addresses never cross (S11.3.1.1.1, S11.5.2).
    Source("account", "Account", omit=("connectionId", "syncAccount", "bitcoinNodeWallet")),
    Source("account", "Transaction", "accountId", "date", omit=("importId", "fitId")),
    Source("account", "Split", "accountId", "date", via=_via_txn("Split")),
    Source(
        "account", "Reimbursement", "accountId", "date", via=_via_txn("Reimbursement", "spendingId")
    ),
    Source("account", "TransferMatch", "accountId", "date", via=_via_txn("TransferMatch", "outId")),
    Source("account", "TransferMatch", "accountId", "date", via=_via_txn("TransferMatch", "inId")),
    Source("account", "Contribution", "accountId", "date", via=_via_txn("Contribution")),
    Source("account", "LotPick", "accountId", "date", via=_via_txn("LotPick", "saleId")),
    Source("account", "Lot", "accountId", "acquiredOn"),
    Source("account", "CorporateAction", "accountId", "date"),
    Source("account", "Holding", "accountId", "asOf", omit=("importId",)),
    Source("account", "HoldingCheck", "accountId", "asOf", omit=("importId",)),
    Source("account", "Strategy", "accountId", "openedOn"),
    Source(
        "account",
        "StrategyLeg",
        "accountId",
        "addedOn",
        via=(("Strategy", _on("StrategyLeg", "strategyId", "Strategy")),),
    ),
    Source("account", "Anchor", "accountId", "date", omit=("importId",)),
    Source("account", "Reconciliation", "accountId", "statementDate"),
    Source("account", "Loan", "accountId"),
    Source("account", "PayoffPlan", "accountId"),
    Source("account", "EducationPlan", "accountId"),
    Source("account", "QualifiedExpense", "accountId", "date"),
    Source("account", "Item", "accountId", "acquiredOn"),
    Source(
        "account",
        "ItemValuation",
        "accountId",
        "date",
        via=(("Item", _on("ItemValuation", "itemId", "Item")),),
    ),
    Source(
        "account",
        "Improvement",
        "accountId",
        "date",
        via=(("Item", _on("Improvement", "itemId", "Item")),),
    ),
    Source(
        "account",
        "ResidencePeriod",
        "accountId",
        "fromDate",
        via=(("Item", _on("ResidencePeriod", "itemId", "Item")),),
    ),
    # How many documents each transaction has, and the account's own (S11.5.1); the documents
    # themselves cross as files, with Include receipts.
    Source(
        "account",
        "DocumentLink",
        "accountId",
        "date",
        via=(("Transaction", _on("DocumentLink", "itemId", "Transaction")),),
        keep=_kind_is("DocumentLink", "transaction"),
    ),
    Source("account", "DocumentLink", "itemId", keep=_kind_is("DocumentLink", "account")),
    Source(
        "account",
        "TransactionTags",
        "accountId",
        "date",
        via=_via_txn("TransactionTags"),
        keep=_tagged_public("TransactionTags"),
    ),
    Source(
        "account",
        "Tag",
        reach=(_by_txn("TransactionTags", "tagId"),),
        keep=_public_tag,
    ),
    Source("account", "Category", reach=_CATEGORIES + _parents(_CATEGORIES)),
    Source("account", "Instrument", reach=_INSTRUMENTS),
    Source("account", "OptionContract", reach=_INSTRUMENTS, match="instrumentId"),
    # The closes of what it holds or has held, and its owner's typed prices for them
    # (S11.3.1.1.5, S4.10).
    Source("account", "Price", date="date", reach=_INSTRUMENTS, match="instrumentId"),
    Source(
        "account",
        "TypedPrice",
        date="date",
        reach=_INSTRUMENTS,
        match="instrumentId",
        keep=_owners_typed,
    ),
    # A person, and the relationships between two people both shared with the viewer.
    Source("person", "Person"),
    Source("person", "Relationship", "person1Id", keep=_shared_together),
    Source("person", "Relationship", "person2Id", keep=_shared_together),
    # A gift plan: the plan, its receivers (their names), givers, budgets and gifts; a gift's
    # transaction as a small entry; its documents and their links with Include receipts.
    Source("gift-plan", "GiftPlan"),
    Source("gift-plan", "GiftPlanReceivers", "planId"),
    Source("gift-plan", "GiftPlanGivers", "planId"),
    Source("gift-plan", "GiftBudget", "planId"),
    Source("gift-plan", "Gift", "planId"),
    Source(
        "gift-plan", "GiftPersons", "planId", via=(("Gift", _on("GiftPersons", "giftId", "Gift")),)
    ),
    Source(
        "gift-plan",
        "GiftReceivers",
        "planId",
        via=(("Gift", _on("GiftReceivers", "giftId", "Gift")),),
    ),
    Source("gift-plan", "Person", reach=_GIFT_PERSONS, columns=("id", "name", "sex", "deleted")),
    Source(
        "gift-plan",
        "Transaction",
        date="date",
        reach=(_by("Gift", "transactionId", "planId"),),
        columns=("id", "date", "amount", "accountId", "deleted"),
        mask=_account_not_shared,
    ),
    Source(
        "gift-plan",
        "DocumentLink",
        "planId",
        via=(("Gift", _on("DocumentLink", "itemId", "Gift")),),
        keep=_both(
            _kind_is("DocumentLink", "gift"),
            _ticked_kind(lambda: T("DocumentLink").c.documentId),
        ),
        needs=_documents,
    ),
    Source(
        "gift-plan",
        "Document",
        reach=(
            _path(
                lambda: T("DocumentLink").c.documentId,
                lambda: T("Gift").c.planId,
                lambda: T("DocumentLink").c[STAMP],
                frm=lambda: T("DocumentLink").join(
                    T("Gift"),
                    (T("DocumentLink").c.itemId == T("Gift").c.id)
                    & (T("DocumentLink").c.kind == "gift"),
                ),
                where=lambda: (_live("DocumentLink", "Gift"),),
            ),
        ),
        columns=("id", "kind", "fileName", "size", "date", "amount", "payee", "notes", "deleted"),
        keep=_ticked_kind(lambda: T("Document").c.id),
        needs=_documents,
    ),
    # A portfolio: which accounts it holds, by their ids (S10.3.4), and its benchmark's closes
    # from the earliest day of its accounts (S11.3.1.1.4, S11.3.1.1.5).
    Source("portfolio", "Portfolio"),
    Source(
        "portfolio",
        "PortfolioAccounts",
        "portfolioId",
        keep=_built_from_here("PortfolioAccounts", "Portfolio"),
    ),
    Source("portfolio", "Instrument", reach=(_benchmark(),)),
    Source(
        "portfolio",
        "Price",
        date="date",
        reach=(_benchmark(),),
        match="instrumentId",
        keep=_benchmark_since,
    ),
    # A budget's own rows, the accounts they name by their ids (S10.3.4), and the categories
    # they name; a transaction of an account not shared with the same people by a stand-in, or
    # not at all where it is a row's key. Its monthly totals cross apart.
    Source("budget", "Budget"),
    Source(
        "budget",
        "BudgetAccount",
        "budgetId",
        keep=_built_from_here("BudgetAccount", "Budget"),
        mask=_accounts_named("movedFromId", "paidFromId"),
        extra=_owned("BudgetAccount", "movedFromId", "paidFromId"),
    ),
    Source("budget", "BudgetLeaveOuts", "budgetId", keep=_transactions_alike),
    Source(
        "budget",
        "BudgetLine",
        "budgetId",
        "fromMonth",
        mask=_accounts_named("heldInId"),
        extra=_owned("BudgetLine", "heldInId"),
    ),
    Source(
        "budget",
        "BudgetMove",
        "budgetId",
        "month",
        mask=_then(_accounts_named("cardId"), _txn_stood_in("transactionId")),
        extra=_then_extra(_owned("BudgetMove", "cardId"), _txn_account("BudgetMove")),
    ),
    Source("budget", "BudgetReview", "budgetId", "month"),
    Source("budget", "Category", reach=_BUDGET_CATEGORIES + _parents(_BUDGET_CATEGORIES)),
    # A tax book's own rows, the accounts it counts and its dependents' by their ids (S10.3.4);
    # its documents' file names and files only with Include receipts (S11.5.1): without, a
    # document has no file name to cross, as its row holds none.
    Source("tax-book", "TaxBook"),
    Source("tax-book", "TaxBookFiler", "bookId"),
    Source("tax-book", "TaxBookAccount", "bookId"),
    Source("tax-book", "TaxBookDependent", "bookId"),
    Source(
        "tax-book",
        "TaxDependentAccounts",
        "bookId",
        via=(("TaxBookDependent", _on("TaxDependentAccounts", "dependentId", "TaxBookDependent")),),
    ),
    Source("tax-book", "Filing", "bookId", "dueDate"),
    Source("tax-book", "TaxBookChange", "bookId"),
    Source(
        "tax-book",
        "EstimatedPayment",
        "bookId",
        "dueDate",
        via=(("Filing", _on("EstimatedPayment", "filingId", "Filing")),),
    ),
    Source("tax-book", "TaxDocument", "bookId", mask=_file_unless_ticked, extra=_file_kind),
    Source(
        "tax-book",
        "Document",
        reach=(_by("TaxDocument", "documentId", "bookId"),),
        columns=("id", "kind", "fileName", "size", "date", "deleted"),
        keep=_ticked_kind(lambda: T("Document").c.id),
        needs=_documents,
    ),
    # A giving plan: the plan, its owner's organizations and the donations of its year.
    Source("giving-plan", "GivingPlan"),
    Source(
        "giving-plan",
        "Organization",
        "id",
        via=(("GivingPlan", lambda: T("Organization").c.ownerId == T("GivingPlan").c.ownerId),),
    ),
    Source("giving-plan", "Donation", "id", "date", via=(("GivingPlan", _giving_year()),)),
)


def sources(kinds: set[str]) -> list[Source]:
    return [s for s in SOURCES if s.kind in kinds]


def plain(v):
    """A column's value as JSON carries it, exactly: a date or time as ISO text, a number with
    a fraction as its digits. No binary column crosses (a document's thumbnail goes with its
    file, files.py)."""
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


@dataclass(frozen=True)
class Record:
    date: str
    key: str
    item: str
    table: str
    row: dict

    @property
    def at(self) -> tuple[str, str, str]:
        return (self.date, self.key, self.item)

    def entry(self) -> dict:
        return {"table": self.table, "itemId": self.item, "key": self.key, "row": self.row}


def read(
    s,
    src: Source,
    whole: list[str],
    changed: list[str],
    since: int | None,
    up_to: int,
    after: tuple[str, str, str] | None,
    items=None,
) -> Iterator[Record]:
    """A source's rows in the change, after `after` (date, key, item), oldest first, read a
    chunk at a time."""
    items = items or {}
    q = src.query(items, whole, changed, since, up_to).subquery()
    at = tuple_(q.c._d, q.c._k, q.c._i)
    while True:
        page = select(q)
        if after is not None:
            page = page.where(at > tuple_(*after))
        rows = s.execute(ordered(page, "default", model=STREAM, on=q).limit(CHUNK)).all()
        for r in rows:
            m = r._mapping
            yield Record(m["_d"], m["_k"], m["_i"], src.table, src.row(m, items))
        if len(rows) < CHUNK:
            return
        after = (rows[-1][0], rows[-1][1], rows[-1][2])


def count(s, src: Source, whole, changed, since, up_to, items=None) -> tuple[int, str | None]:
    """How many rows of the source the change holds, and the oldest date among them."""
    q = src.query(items or {}, whole, changed, since, up_to).subquery()
    n, oldest = s.execute(select(func.count(), func.min(func.nullif(q.c._d, "")))).one()
    return int(n or 0), oldest


def per_item(s, src: Source, whole, changed, since, up_to, items=None) -> set[str]:
    """The items the source has rows of in the change."""
    q = src.query(items or {}, whole, changed, since, up_to).subquery()
    return set(s.scalars(select(q.c._i).distinct()))
