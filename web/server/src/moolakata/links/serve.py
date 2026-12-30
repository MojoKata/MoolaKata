"""What this server sends a linked server (requirements S11.3, S11.4, S11.5): each item shared
with that server's people, worked out here as each of them would see it, with the code its own
screens use, and only what changed since the last exchange.

An item travels as its row in its list (path "") and the documents its screens read, each the
answer this server's API gives the person it names, kept by path. The receiving server shows
these and never works them out again (S11.3.1), but for a budget's figures, which it works out
from the monthly totals sent for that person with this server's own code (S7.3.10)."""

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy import false, select

from .. import clock, exactjson
from ..errors import Problem
from ..store.entities.links import Link, LinkSent
from ..store.entities.users import User
from ..store.sortings import ordered, sort_key
from ..store.tables.shares import CLASSES
from . import changes, keys

# The eight shareable kinds (S10.3), each of which may go to named people on a linked server,
# and gift plans, which go to the linked readers they name (S7.8.5).
KINDS = (
    "account",
    "portfolio",
    "budget",
    "gift-plan",
    "giving-plan",
    "tax-book",
    "projection",
    "person",
    "document",
)


@dataclass
class Item:
    id: str
    kind: str
    name: str
    ownerName: str
    sharedAt: str
    viewers: set[str] = field(default_factory=set)  # the peer's user ids
    includeReceipts: bool = False
    includeDocuments: bool = False

    @property
    def ticks(self) -> tuple[bool, bool]:
        """What it sends of the documents its screens name, by their kind (S11.5.1): its
        receipts, and every other kind. A filed document shared is sent file and all, with no
        tick (S9.10)."""
        if self.kind == "document":
            return True, True
        return self.includeReceipts, self.includeDocuments

    @property
    def sends_files(self) -> bool:
        return any(self.ticks)

    @property
    def ticked(self) -> str:
        """Its ticks as the change records them sent: `R`, `D`, both, or none."""
        return "R" * self.ticks[0] + "D" * self.ticks[1]

    def sends(self, kind: str | None) -> bool:
        """Whether a document of this kind goes with it."""
        return self.ticks[0] if kind == "receipt" else self.ticks[1]


def _req(srv):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(server=srv)))


def _dump(x):
    if isinstance(x, list):
        return [_dump(i) for i in x]
    if isinstance(x, dict):
        return {k: _dump(v) for k, v in x.items()}
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


def _api_doc(x):
    """A route's answer as the linked window reads it: a list as every list answers, a page
    (S13.8.5), since the route was called directly rather than through its paging."""
    from ..ui.conventions import everything

    out = _dump(x)
    return everything().page(out) if isinstance(out, list) else out


def shared_items(srv, link_id: str) -> tuple[dict[str, Item], dict[str, User]]:
    """The items shared with this link's people, the oldest share's first, then the gift plans
    naming them as readers, and those people (here, remote users). What a link sends, and what
    Settings › Linked Servers lists as sent (S11.7)."""
    from .. import sharing

    with srv.db.read(unscoped="links.serve: shared items") as s:
        people = {
            u.id: u
            for u in s.scalars(
                ordered(
                    select(User).where(
                        User.linkId == link_id, User.deleted == false(), User.active
                    ),
                    "default",
                )
            )
        }
        out: dict[str, Item] = {}
        if not people:
            return out, people
        # The oldest share first, so an item is shared since its first share with them: each
        # share table's default, alike for every kind (`createdAt`, `id`).
        shares = sorted(
            sharing.every_share(
                s, lambda e: [e.userId.in_(list(people)), e.accessClassId == CLASSES["read"]]
            ),
            key=lambda g: sort_key(type(g))(g),
        )
        for g in shares:
            try:
                obj = sharing.item(s, g.kind, g.targetId)
            except Problem:
                continue
            if obj.deleted:  # a second guard behind `sharing.item`'s refusal
                continue
            if g.kind not in KINDS:
                continue
            # Every item names its owner, a person System made among them (S10.1.10).
            owner = s.get(User, obj.ownerId)
            it = out.setdefault(
                g.targetId,
                Item(
                    g.targetId,
                    g.kind,
                    obj.fileName if g.kind == "document" else obj.name,
                    owner.displayName,
                    g.createdAt.isoformat(),
                ),
            )
            it.viewers.add(people[g.userId].remoteId)
            it.includeReceipts = it.includeReceipts or g.includeReceipts
            it.includeDocuments = it.includeDocuments or g.includeDocuments
        _plans_read(s, people, out)
        return out, people


def _plans_read(s, people: dict[str, User], out: dict[str, Item]) -> None:
    """The gift plans that name this link's people as readers (S7.8.5), as their access view
    lets them read: never one for a user of that server (S11.5.2). Named by their occasion and
    receivers, from their givers."""
    from .. import access, gifts
    from ..store.entities.education import GiftPlan, GiftPlanReader

    rows = s.scalars(
        ordered(
            select(GiftPlanReader).where(
                GiftPlanReader.userId.in_(list(people)), GiftPlanReader.deleted == false()
            ),
            "default",
        )
    )
    for r in rows:
        if access.perms(s, GiftPlan, r.planId, r.userId) is None:
            continue
        x = gifts.plan_by_id(s, r.userId, r.planId)
        givers = sorted(
            u.displayName for u in (s.get(User, i) for i in gifts.giving_users(s, x.id)) if u
        )
        it = out.setdefault(
            x.id,
            Item(
                x.id,
                "gift-plan",
                gifts.name_of(s, x),
                gifts._and(givers) or "?",
                r.createdAt.isoformat(),
            ),
        )
        it.viewers.add(people[r.userId].remoteId)
        it.includeReceipts = x.plan.includeReceipts
        it.includeDocuments = x.plan.includeDocuments


def _paths(srv, it: Item) -> list[tuple[str, callable]]:
    """Each document an item's screens read: its API path and how this server answers it."""
    from ..ui import accounts, gifts, giving, portfolios, projections, taxes, taxpanels
    from ..ui import transactions as txns
    from ..ui.conventions import Paging

    r, i = _req(srv), it.id
    if it.kind == "account":
        out = [
            (f"/accounts/{i}", lambda c: accounts.get_account(i, r, c)),
            (f"/accounts/{i}/series?range=All", lambda c: accounts.account_series(i, r, c, "All")),
            (f"/accounts/{i}/holdings", lambda c: accounts.account_holdings(i, r, c)),
            (
                f"/transactions?account={i}",
                # The whole history: a long one travels in parts by date (S11.4).
                lambda c: txns.list_transactions(
                    r,
                    c,
                    Paging(offset=0, limit=ALL),
                    txns.TxnFilters(account=[i], payee=None, filter=None),
                    "-date",
                ),
            ),
        ]
        return out
    if it.kind == "portfolio":
        return [
            (f"/portfolios/{i}", lambda c: portfolios.get_portfolio(i, r, c)),
            (f"/portfolios/{i}/holdings", lambda c: portfolios.portfolio_holdings(i, r, c)),
            (f"/portfolios/{i}/returns", lambda c: portfolios.portfolio_returns(i, r, c)),
            (
                f"/portfolios/{i}/series?range=All",
                lambda c: portfolios.portfolio_series(i, r, c, "value", "All"),
            ),
        ]
    if it.kind == "budget":
        # Its figures cross as its monthly totals, worked out by the copy (`totals`, S7.3.10).
        return []
    if it.kind == "tax-book":
        return [
            (f"/tax-books/{i}", lambda c: taxes.get_book(i, r, c)),
            (f"/tax-books/{i}/panels", lambda c: taxpanels.get_panels(i, r, c)),
        ]
    if it.kind == "projection":
        return [(f"/projections/{i}", lambda c: projections.get_projection(i, r, c))]
    if it.kind == "giving-plan":
        from ..store.entities.giving import GivingPlan

        with srv.db.read(unscoped="links.serve: paths") as s:
            year = s.get(GivingPlan, i).year
        return [
            # Its row, the plan as its year's giving shows it, whose year the linked Giving
            # screen asks its documents by (S11.3.1.4).
            ("", lambda c: giving.get_giving(r, year, plan=i, c=c).plan),
            # The plan itself, though the viewer keeps one of their own that year (S7.9.1).
            (f"/giving?year={year}", lambda c: giving.get_giving(r, year, plan=i, c=c)),
            (
                f"/giving/donations?year={year}",
                lambda c: giving.list_donations(r, year, plan=i, c=c),
            ),
        ]
    if it.kind == "person":
        # A private person: their name and birthday (the row) and their relationships, to
        # those the viewer may see (S10.3, S10.10.2).
        from ..ui import people as people_ui

        return [(f"/persons/{i}/relations", lambda c: people_ui.person_relations(i, r, None, c))]
    if it.kind == "gift-plan":
        return [
            (f"/gifts?plan={i}", lambda c: gifts.list_gifts(r, None, None, i, c)),
            (f"/gift-plans/{i}/years", lambda c: gifts.plan_years(i, r, c)),
        ]
    return []


ROWS = {
    "account": "/accounts",
    "portfolio": "/portfolios",
    "budget": "/budgets",
    "tax-book": "/tax-books",
    "projection": "/projections",
    "gift-plan": "/gift-plans",
    "person": "/persons",
}


def _rows(srv, kind: str, c) -> dict[str, dict]:
    from ..ui import accounts, budgets, gifts, portfolios, projections, taxes
    from ..ui import people as people_ui

    r = _req(srv)
    fn = {
        "account": lambda: accounts.list_accounts(r, c),
        "portfolio": lambda: portfolios.list_portfolios(r, c),
        "budget": lambda: budgets.list_budgets(r, c),
        # The books the viewer holds or helps with: those waiting for them to accept aren't
        # rows of the list.
        "tax-book": lambda: taxes.list_books(r, c).books,
        "projection": lambda: projections.list_projections(r, c),
        "gift-plan": lambda: gifts.list_plans(r, c),
        "person": lambda: people_ui.list_persons(r, c),
    }.get(kind)
    if fn is None:
        return {}
    return {row["id"]: row for row in _dump(fn())}


def doc_keys(srv, link_id: str, items: dict[str, Item]) -> dict[tuple[str, str, str], callable]:
    """Each document the items' people should have, by its item, path and person, and how to
    work it out as that person sees it here, when it is wanted: one a person can't read raises
    `Problem`, and isn't sent. The items' rows in their lists (path "") are worked out once a
    kind and person, when the first is wanted."""
    from ..ui.deps import Caller

    with srv.db.read(unscoped="links.serve: doc keys") as s:
        people = {
            u.remoteId: u
            for u in s.scalars(
                ordered(
                    select(User).where(User.linkId == link_id, User.deleted == false()), "default"
                )
            )
        }
    out: dict[tuple[str, str, str], callable] = {}
    callers: dict[str, object] = {}
    lists: dict[tuple[str, str], dict[str, dict]] = {}

    def caller(viewer: str):
        if viewer not in callers:
            callers[viewer] = Caller(people[viewer], None, False)
        return callers[viewer]

    def row(it: Item, viewer: str):
        key = (it.kind, viewer)
        if key not in lists:
            try:
                lists[key] = _rows(srv, it.kind, caller(viewer))
            except Problem:
                lists[key] = {}
        if it.id not in lists[key]:
            raise Problem(404, "not-found", "Not in this person's list.")
        return lists[key][it.id]

    def doc(it: Item, viewer: str, fn):
        got = _api_doc(fn(caller(viewer)))
        if all(it.ticks):
            return got
        if it.kind == "gift-plan":
            return _without_documents(got, it)
        return _without_files(got, it) if it.kind == "tax-book" else got

    for it in items.values():
        for viewer in sorted(it.viewers):
            if viewer not in people:
                continue
            if it.kind in ROWS:
                out[(it.id, "", viewer)] = lambda it=it, v=viewer: row(it, v)
            for path, fn in _paths(srv, it):
                out[(it.id, path, viewer)] = lambda it=it, v=viewer, fn=fn: doc(it, v, fn)
            if it.kind == "budget":
                for key, fn in budget_totals(srv, it, items, viewer).items():
                    out[(it.id, TOTALS + key, viewer)] = lambda v=viewer, fn=fn: fn(caller(v))
    return out


TOTALS = "totals:"  # a budget's monthly totals, by key (link-protocol.md §6)


def budget_totals(srv, it: Item, items: dict[str, Item], viewer: str) -> dict[str, callable]:
    """A budget's monthly totals for one of the peer's people (`viewer`), by key, each worked
    out from a Caller for them when wanted (S11.3.1.2): a month's, the rest its figures read
    (`plan`), and its recurring series. One the person can't read raises `Problem`. Each
    account it counts is named by its id, shared with them or not (S10.3.4)."""
    from ..budgets import totals as bt
    from ..store.entities.budgets import Budget
    from ..ui import budgets

    # The accounts shared with them, whose transfers to sort their copy reads from its own
    # rows (S11.3).
    seen = frozenset(i for i, x in items.items() if x.kind == "account" and viewer in x.viewers)
    with srv.db.read(unscoped="links.serve: a budget's months") as s:
        b = s.get(Budget, it.id)
        if b is None or b.deleted:
            return {}
        months = bt.months_of(bt.Source(s, b), clock.today())

    def readable_by(c, work):
        from .. import access

        with srv.db.read(user=c.id) as us:
            access.budget(us, c.id, it.id)  # raises Problem when they can't read it
            return work(us)

    def month(m):
        def work(c, _us):
            with srv.db.read(unscoped="links.serve: a budget's totals") as s:
                src = bt.Source(s, s.get(Budget, it.id), c.id)
                return bt.crossing(src.month(m), seen, frozenset(src.built_from()))

        return lambda c: readable_by(c, lambda us: work(c, us))

    def plan(c):
        from ..store.entities.projections import Projection

        def work(us):
            with srv.db.read(unscoped="links.serve: a budget's plan") as s:
                src = bt.Source(s, s.get(Budget, it.id), c.id)
                pids = {ln.projectionId for ln in src.lines if ln.projectionId}
                # A projection is named only to one who may read it (S7.2.1).
                readable = set(us.scalars(select(Projection.id).where(Projection.id.in_(pids))))
                return bt.plan_crossing(src, months, readable)

        return readable_by(c, work)

    out: dict[str, callable] = {f"month:{m.isoformat()[:7]}": month(m) for m in months}
    out["plan"] = plan
    out["recurring"] = lambda c: _api_doc(budgets.budget_recurring(it.id, _req(srv), c))
    return out


def work_out(srv, link_id: str) -> tuple[dict[str, Item], dict[tuple[str, str, str], object]]:
    """Every item and document this link's people should have, as they would see it here, and
    each document's file their shares include (path `file:<id>`)."""
    items, _ = shared_items(srv, link_id)
    docs: dict[tuple[str, str, str], object] = {}
    for key, fn in doc_keys(srv, link_id, items).items():
        try:
            docs[key] = fn()
        except Problem:
            continue  # this person can't read this part: it isn't sent
    from . import files

    # Every file their shares send, each kind by its own tick (S11.5.1), as a change sends
    # them whole.
    with srv.db.read(unscoped="links.serve: work out files") as s:
        for f in files.due(s, items, sorted(items), [], 0, 2**62, None):
            f.pop(files.STORED)
            docs[(f["itemId"], f"file:{f['id']}", "")] = f
    return items, docs


def _without_documents(doc, it: Item):
    """A gift's documents (their names, notes and links) stay home without the tick for their
    kind (S11.5.1): Include receipts for a receipt, Include documents for any other. A row
    with none (a plan's year) crosses as it is."""
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        return {
            **doc,
            "items": [
                {**g, "documents": [d for d in g["documents"] if it.sends(d.get("kind"))]}
                if "documents" in g
                else g
                for g in doc["items"]
            ],
        }
    return doc


def _without_files(doc, it: Item):
    """A tax book's documents whose file's kind its share does not tick (S11.5.1): each still
    listed, its file, its name and its kind staying home."""
    if isinstance(doc, list):
        return [_without_files(x, it) for x in doc]
    if not isinstance(doc, dict):
        return doc
    out = {k: _without_files(v, it) for k, v in doc.items()}
    if "documentId" in out and "fileName" in out and not it.sends(out.get("fileKind")):
        out["documentId"] = out["fileName"] = None
        out["fileKind"] = None
    return out


def _thumbnail(r) -> str | None:
    """A document's thumbnail as it crosses: the WebP it is kept as (S9.5), as a data URL
    (S11.9.6.5)."""
    import base64

    return (
        "data:image/webp;base64," + base64.b64encode(r.thumbnail).decode() if r.thumbnail else None
    )


def document_files(srv, account_id: str) -> list[dict]:
    """An account's documents as they cross (S11.5.1): their dates, amounts, payees and the text
    read from them, with the length and hash of the file, which is fetched on its own."""

    from sqlalchemy import or_

    from ..store.entities.accounts import Transaction
    from ..store.entities.documents import Document, DocumentLink

    with srv.db.read(unscoped="links.serve: document files") as s:
        txns = list(
            s.scalars(
                ordered(
                    select(Transaction.id).where(
                        Transaction.accountId == account_id, Transaction.deleted == false()
                    ),
                    "oldest first",
                    model=Transaction,
                )
            )
        )
        # A document attached twice crosses once, named by the link made first (docs/schema.md
        # §9).
        links = s.scalars(
            ordered(
                select(DocumentLink).where(
                    DocumentLink.deleted == false(),
                    or_(
                        (DocumentLink.kind == "transaction") & DocumentLink.itemId.in_(txns),
                        (DocumentLink.kind == "account") & (DocumentLink.itemId == account_id),
                    ),
                ),
                "default",
            )
        ).all()
        out = {}
        for ln in links:
            r = s.get(Document, ln.documentId)
            # A file the source prunes leaves the copy at its next pull (S14.10.6).
            if r is None or r.deleted or r.filePrunedAt is not None or r.id in out:
                continue
            out[r.id] = {
                "id": r.id,
                "itemId": account_id,
                "length": r.size,
                "sha256": r.sha256,
                "thumbnail": _thumbnail(r),
                "meta": {
                    "date": r.date.isoformat() if r.date else None,
                    "amount": str(r.amount) if r.amount is not None else None,
                    "payee": r.payee,
                    "text": r.text,
                    "transactionId": ln.itemId if ln.kind == "transaction" else None,
                },
            }
        return list(out.values())


def tax_document_files(srv, book_id: str) -> list[dict]:
    """A tax book's document files as they cross with Include receipts (S11.5.1): each
    named by its form and issuer, with the length and hash of the file, fetched on its own."""

    from ..store.entities.documents import Document
    from ..store.entities.taxes import TaxDocument

    with srv.db.read(unscoped="links.serve: tax document files") as s:
        out = {}
        for d in s.scalars(
            ordered(
                select(TaxDocument).where(
                    TaxDocument.bookId == book_id,
                    TaxDocument.deleted == false(),
                    TaxDocument.documentId.is_not(None),
                ),
                "default",
            )
        ):
            r = s.get(Document, d.documentId)
            if r is None or r.deleted or r.filePrunedAt is not None or r.id in out:
                continue
            out[r.id] = {
                "id": r.id,
                "itemId": book_id,
                "length": r.size,
                "sha256": r.sha256,
                "thumbnail": _thumbnail(r),
                # The date, the name (its form and issuer) and the text read from it: a
                # document has no amount or transaction, and its own row crosses apart.
                "meta": {
                    "date": r.date.isoformat() if r.date else None,
                    "payee": " · ".join(x for x in (d.form, d.issuer) if x),
                    "text": r.text,
                },
            }
        return list(out.values())


def allowed_file(srv, link_id: str, document_id: str) -> bool:
    """Whether this link's people may have this file: a document of an account, a document file
    of a tax book or a gift's document, shared with them with Include receipts ticked."""
    from . import files

    items, _ = shared_items(srv, link_id)
    with srv.db.read(unscoped="links.serve: allowed file") as s:
        return files.allowed(s, items, document_id)


# What a paused link's change marks as sent for an item it removed: no document's hash, so an
# item shared again before the resume is sent whole then.
REMOVED = "removed"


def removals_for(srv, link_id: str) -> tuple[dict | None, list[str]]:
    """A paused link's change (S11.4, link-protocol.md §4.3.6): the items sent to the peer that
    are no longer shared with its people, and those still shared whose people some were taken
    off (`narrowed`: each item's id and the people it no longer names), and nothing else,
    signed, with no data, no files and no sequence of its own (`seq` is the last change sent).
    It is sent at every paused exchange until the resume, so one lost on the way is sent
    again; the next full change carries them again, and what changed while paused. Returns the
    change, or None, and the items it removes or narrows for the first time, for Activity."""
    items, _ = shared_items(srv, link_id)
    with srv.db.tx(unscoped="links.serve: removals for") as s:
        link = s.get(Link, link_id)
        rows = list(
            s.scalars(ordered(select(LinkSent).where(LinkSent.linkId == link_id), "default"))
        )
        # A row's viewer is one the peer's person it was worked out for; "" is an item's file.
        lost = [
            r
            for r in rows
            if r.itemId not in items or (r.viewer and r.viewer not in items[r.itemId].viewers)
        ]
        if not lost:
            return None, []
        gone = sorted({r.itemId for r in lost} - set(items))
        narrowed: dict[str, set[str]] = defaultdict(set)
        for r in lost:
            if r.itemId in items:
                narrowed[r.itemId].add(r.viewer)
        newly = sorted({r.itemId for r in lost if r.hash != REMOVED})
        for r in lost:
            # Gone from the peer at once, and from the change waiting to count as sent too.
            r.hash = REMOVED
            if r.pendingHash is not None:
                r.pendingHash = REMOVED
        # The files of the items removed: the receiving server knows a file by its id alone,
        # and deletes those named (link-protocol.md §4.3.6).
        files_gone = sorted(
            {
                r.path[len("file:") :]
                for r in lost
                if r.itemId not in items and r.path.startswith("file:")
            }
        )
        change = {
            # The last change sent, which it doesn't move: the copy takes it as following it.
            "upTo": max(link.sentUpTo, link.pendingUpTo or 0),
            "asOf": clock.now().isoformat(),
            "removed": gone,
            "narrowed": [{"id": i, "viewers": sorted(v)} for i, v in sorted(narrowed.items())],
            **({"filesRemoved": files_gone} if files_gone else {}),
        }
        own = keys.private_key(s, srv.keys.secrets)
    return changes.sign(own, change), newly


def sealing(srv, link_id: str):
    """What a file is sealed for this link with: the peer's copy key, the direction, and this
    server's sealing secret, derived from its link key for sealing alone (`sealed.seal_file`,
    `sealed.sealing_secret`)."""
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    # This server's link key is made the first time it is needed.
    with srv.db.tx(unscoped="links.serve: sealing") as s:
        link = s.get(Link, link_id)
        own = keys.private_key(s, srv.keys.secrets)
        copy_key = keys.unb64(link.peerCopyKey) if link.peerCopyKey else None
        peer = keys.unb64(link.peerKey)
    way = keys.direction(
        keys.fingerprint(keys.raw_public(own.public_key())), keys.fingerprint(peer)
    )
    from . import sealed

    raw = own.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    return copy_key, way, sealed.sealing_secret(raw)


def _sealed_of(srv, r, copy_key: bytes, way: str, secret: bytes):
    """A file's bytes sealed to the peer's copy key, the same each time it is sealed. They are
    read whole and their SHA-256 checked first (`documents.whole` raises the file's error), so
    bytes that are not the content its sealing is derived from are never sealed (S11.9.6)."""
    from .. import documents
    from . import sealed

    return sealed.seal_file(copy_key, way, r.id, r.sha256, secret, [documents.whole(srv, r)])


# Each file's sealed length and SHA-256 as last worked out, by the copy key, direction, the
# sealing secret's fingerprint, the file and the content it was sealed for: sealing it again
# gives the same bytes, so a file sent again is not sealed again just to name its hash.
_DIGESTS: dict[tuple, tuple[int, str]] = {}
DIGESTS_KEPT = 10_000  # pragma: no mutate


def sealed_digest(srv, sealed_for, file: dict, stored: dict) -> tuple[int, str] | None:
    """A file's sealed length and SHA-256, as its registry names them (link-protocol.md §4.4):
    worked out by sealing it, as `file` will seal it when asked. None when its bytes can't be
    read here: it is named in the change, and not to fetch. `sealed_for`: the link's
    `sealing`."""
    from types import SimpleNamespace

    from ..keys.files import FileError
    from . import sealed

    copy_key, way, secret = sealed_for
    if copy_key is None:
        return None
    key = (copy_key, way, hashlib.sha256(secret).hexdigest(), file["id"], file["sha256"])
    if key in _DIGESTS:
        return _DIGESTS[key]
    r = SimpleNamespace(id=file["id"], fileId=stored["fileId"], sha256=file["sha256"])
    h, n = hashlib.sha256(), 0
    try:
        for piece in _sealed_of(srv, r, copy_key, way, secret):
            h.update(piece)
            n += len(piece)
    except OSError, FileError, sealed.SealError:
        return None
    if len(_DIGESTS) >= DIGESTS_KEPT:
        _DIGESTS.clear()
    _DIGESTS[key] = (n, h.hexdigest())
    return _DIGESTS[key]


def fetch_entry(srv, sealed_for, file: dict, stored: dict) -> dict | None:
    """A file as its change's registry names it, for the receiving server to fetch and check
    without opening it: its id, its name, and the sealed length and SHA-256 of the blob that
    crosses. None for a copy with no key yet, or a file whose bytes can't be read here."""
    from ..people import one_line

    got = sealed_digest(srv, sealed_for, file, stored)
    if got is None:
        return None
    name = one_line(str(stored.get("fileName") or ""))[: changes.FILE_NAME_MOST]
    return {"id": file["id"], "name": name, "sealedLength": got[0], "sealedSha256": got[1]}


def sealed_document(srv, link_id: str, document_id: str):
    """One file sealed to the peer's copy key, written aside so its sealed bytes can be hashed
    and signed before they are sent; the caller removes the file once it is sent. It is read
    through this server's own decryption and is never on disk in the clear, and sealed as it is
    whenever it is asked for, so its sealed SHA-256 is the one its change's registry names.
    Returns the path and the sealed bytes' SHA-256."""

    from ..store.entities.documents import Document
    from . import sealed

    copy_key, way, secret = sealing(srv, link_id)
    with srv.db.read(unscoped="links.serve: sealed document") as s:
        r = s.get(Document, document_id)
    if copy_key is None:
        raise changes.ChangeError("No file is sent yet: the other server's copy has no access key.")
    if r is None:
        raise changes.ChangeError("No such file is kept on this server.")
    out = srv.config.data_dir / "links-out"
    path = out / sealed.random_name(".mkr")
    sealed.write(path, _sealed_of(srv, r, copy_key, way, secret))
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(sealed.READ):
            h.update(chunk)
    return path, h.hexdigest()


def stream_file(path):
    """A sealed file's bytes, then the file gone."""
    from . import sealed

    try:
        with open(path, "rb") as f:
            while chunk := f.read(sealed.READ):
                yield chunk
    finally:
        path.unlink(missing_ok=True)


PART_BYTES = 4 * 1024 * 1024  # a part of a change: about 4 MB of it (S11.4)
ALL = 10**9  # every record of a list document
DAY = re.compile(r"\b(\d{4}-\d{2}-\d{2})")


def _newest(entry) -> str:
    """The newest date an entry holds, for sending the oldest first."""
    found = DAY.findall(exactjson.dumps(entry))
    return max(found) if found else ""


def _size(entry) -> int:
    return len(exactjson.dumps(entry))


def pieces(doc: dict, most: int | None = None) -> list[dict]:
    """A long list document (an account's transactions, newest first by date then id) as
    pieces of whole records up to a date, oldest first: the first replaces the document, each
    after it adds its records ahead of those before (`append`). A day's records stay in one
    piece unless they are larger than a part, which is then cut between records, in the list's
    order (S11.4). Any other document is one piece."""
    body = doc.get("body")
    rows = body.get("items") if isinstance(body, dict) else None
    # A quarter of a part: the size a list is cut at, and its pieces are made to, a tuning
    # value no requirement names (S11.4 names the part's alone).
    most = most or PART_BYTES
    piece = most // 4  # pragma: no mutate
    if not isinstance(rows, list) or _size(doc) <= piece:
        return [doc]
    # The most a piece's records may take, so that it, wrapped as its document, fits a part.
    room = most - _size({**doc, "body": {**body, "items": []}, "append": True}) + 2
    pieces: list[list] = []
    end = len(rows)
    while end > 0:
        start, size = end, 0
        while start > 0 and (size < piece or start == end):
            start -= 1
            size += _size(rows[start])
        newest = _newest(rows[start])
        day = start  # where the newest day's records begin
        while day > 0 and _newest(rows[day - 1]) == newest:
            day -= 1
        older = next((i for i in range(start, end) if _newest(rows[i]) != newest), end)
        total = _size(rows[start:end])
        # Two lists' text joined: one's brackets make the comma and space between them.
        whole = total + _size(rows[day:start]) if day < start else total
        if whole <= room:
            start = day  # the whole day, as it fits
        elif older < end:
            start = older  # the day goes whole in the pieces after: this one ends before it
        else:
            # A day larger than a part: as many of its records as fit, by date then id.
            while start > day and total + _size(rows[start - 1]) + 2 <= room:
                start -= 1
                total += _size(rows[start]) + 2
        pieces.append(rows[start:end])
        end = start
    return [
        {**doc, "body": {**body, "items": rows_}, **({"append": True} if i else {})}
        for i, rows_ in enumerate(pieces)
    ]
