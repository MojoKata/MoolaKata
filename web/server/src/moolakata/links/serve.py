"""What this server sends a linked server (requirements S11.3, S11.4, S11.5): each item shared
with that server's people, worked out here as each of them would see it, with the code its own
screens use, and only what changed since the last exchange.

An item travels as its row in its list (path "") and the documents its screens read, each the
answer this server's API gives the person it names, kept by path. The receiving server shows
these and never works anything out again (S11.3.1)."""

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy import delete, false, select

from .. import clock, exactjson
from ..errors import Problem
from ..store.entities.links import Link, LinkSent
from ..store.entities.users import User
from ..store.sortings import ordered, sort_key
from ..store.tables.shares import CLASSES
from . import changes, keys

# The seven shareable kinds (S10.3), each of which may go to named people on a linked server,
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


def _req(srv):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(server=srv)))


def _dump(x):
    if isinstance(x, list):
        return [_dump(i) for i in x]
    if isinstance(x, dict):
        return {k: _dump(v) for k, v in x.items()}
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


def _document(x):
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
                    obj.name,
                    owner.displayName,
                    g.createdAt.isoformat(),
                ),
            )
            it.viewers.add(people[g.userId].remoteId)
            it.includeReceipts = it.includeReceipts or g.includeReceipts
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


def _paths(srv, it: Item) -> list[tuple[str, callable]]:
    """Each document an item's screens read: its API path and how this server answers it."""
    from ..ui import accounts, budgets, gifts, giving, portfolios, projections, taxes, taxpanels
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
                    txns.TxnFilters(
                        account=[i],
                        category=None,
                        start=None,
                        end=None,
                        min_amount=None,
                        max_amount=None,
                        payee=None,
                        tag=None,
                    ),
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
        return [
            (f"/budgets/{i}/month", lambda c: budgets.budget_month(i, r, c, None)),
            (f"/budgets/{i}/trends", lambda c: budgets.budget_trends(i, r, c, None, None, 12)),
            (f"/budgets/{i}/cash-flow", lambda c: budgets.budget_cash_flow(i, r, c, None)),
            (f"/budgets/{i}/recurring", lambda c: budgets.budget_recurring(i, r, c)),
        ]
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


def work_out(srv, link_id: str) -> tuple[dict[str, Item], dict[tuple[str, str, str], object]]:
    """Every item and document this link's people should have, as they would see it here."""
    from ..ui.deps import Caller

    items, people = shared_items(srv, link_id)
    docs: dict[tuple[str, str, str], object] = {}
    by_viewer: dict[str, list[Item]] = defaultdict(list)
    for it in items.values():
        for v in it.viewers:
            by_viewer[v].append(it)
    remote = {u.remoteId: u for u in people.values()}
    for viewer, its in by_viewer.items():
        c = Caller(remote[viewer], None, False)
        rows: dict[str, dict[str, dict]] = {}
        for it in its:
            if it.kind not in rows:
                try:
                    rows[it.kind] = _rows(srv, it.kind, c)
                except Problem:
                    rows[it.kind] = {}
            if it.id in rows[it.kind]:
                docs[(it.id, "", viewer)] = rows[it.kind][it.id]
            for path, fn in _paths(srv, it):
                try:
                    doc = _document(fn(c))
                except Problem:
                    continue  # this person can't read this part: it isn't sent
                if it.kind == "gift-plan" and not it.includeReceipts:
                    doc = _without_documents(doc)
                docs[(it.id, path, viewer)] = doc
    for it in items.values():
        if it.kind == "account" and it.includeReceipts:
            for f in receipt_files(srv, it.id):
                docs[(it.id, f"file:{f['id']}", "")] = f
        if it.kind == "tax-book" and it.includeReceipts:
            for f in document_files(srv, it.id):
                docs[(it.id, f"file:{f['id']}", "")] = f
    return items, docs


def _without_documents(doc):
    """A gift's documents (their names, notes and links) stay home without Include receipts
    (S11.5.1); a row with none (a plan's year) crosses as it is."""
    if isinstance(doc, dict) and isinstance(doc.get("items"), list):
        return {
            **doc,
            "items": [{**g, "documents": []} if "documents" in g else g for g in doc["items"]],
        }
    return doc


def _thumbnail(r) -> str | None:
    """A receipt's thumbnail as it crosses: the WebP it is kept as (S9.5), as a data URL
    (S11.9.6.5)."""
    import base64

    return (
        "data:image/webp;base64," + base64.b64encode(r.thumbnail).decode() if r.thumbnail else None
    )


def receipt_files(srv, account_id: str) -> list[dict]:
    """An account's receipts as they cross (S11.5.1): their dates, amounts, payees and the text
    read from them, with the length and hash of the file, which is fetched on its own."""

    from sqlalchemy import or_

    from ..store.entities.accounts import Transaction
    from ..store.entities.receipts import Receipt, ReceiptLink

    with srv.db.read(unscoped="links.serve: receipt files") as s:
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
        # A receipt attached twice crosses once, named by the link made first (docs/schema.md
        # §9).
        links = s.scalars(
            ordered(
                select(ReceiptLink).where(
                    ReceiptLink.deleted == false(),
                    or_(
                        (ReceiptLink.kind == "transaction") & ReceiptLink.itemId.in_(txns),
                        (ReceiptLink.kind == "account") & (ReceiptLink.itemId == account_id),
                    ),
                ),
                "default",
            )
        ).all()
        out = {}
        for ln in links:
            r = s.get(Receipt, ln.receiptId)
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


def document_files(srv, book_id: str) -> list[dict]:
    """A tax book's document files as they cross with Include receipts (S11.5.1): each
    named by its form and issuer, with the length and hash of the file, fetched on its own."""

    from ..store.entities.receipts import Receipt
    from ..store.entities.taxes import TaxDocument

    with srv.db.read(unscoped="links.serve: tax document files") as s:
        out = {}
        for d in s.scalars(
            ordered(
                select(TaxDocument).where(
                    TaxDocument.bookId == book_id,
                    TaxDocument.deleted == false(),
                    TaxDocument.receiptId.is_not(None),
                ),
                "default",
            )
        ):
            r = s.get(Receipt, d.receiptId)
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


def allowed_file(srv, link_id: str, receipt_id: str) -> bool:
    """Whether this link's people may have this file: a receipt of an account, or a document
    file of a tax book, shared with them with Include receipts ticked."""
    items, _ = shared_items(srv, link_id)
    files = {"account": receipt_files, "tax-book": document_files}
    return any(
        it.kind in files
        and it.includeReceipts
        and any(f["id"] == receipt_id for f in files[it.kind](srv, it.id))
        for it in items.values()
    )


def _hash(body) -> str:
    return hashlib.sha256(
        exactjson.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def change_for(srv, link_id: str, have: int, full: bool) -> list[dict]:
    """The signed changes that bring the peer from its `have` up to now: everything when it
    asks, or when its sequence isn't the one last sent; else only what changed. Empty when
    nothing has; more than one when it is large, oldest first (S11.4)."""
    items, docs = work_out(srv, link_id)
    with srv.db.tx(unscoped="links.serve: change for") as s:
        link = s.get(Link, link_id)
        full = full or have != link.sentSeq
        sent = {
            (r.itemId, r.path, r.viewer): r.hash
            for r in s.scalars(
                ordered(select(LinkSent).where(LinkSent.linkId == link_id), "default")
            )
        }
        if full:
            sent = {}
        hashes = {k: _hash(v) for k, v in docs.items()}
        sent_items = {k[0] for k in sent}
        change: dict = {"asOf": clock.now().isoformat(), "full": full}
        changed_all = [k for k, h in hashes.items() if sent.get(k) != h]
        gone_all = [k for k in sent if k not in hashes and k[0] in items]
        is_file = lambda k: k[1].startswith("file:")  # noqa: E731
        changed_docs = [k for k in changed_all if not is_file(k)]
        gone_docs = [k for k in gone_all if not is_file(k)]
        changed_files = [k for k in changed_all if is_file(k)]
        gone_files = [k for k in gone_all if is_file(k)]
        gone_items = sorted(sent_items - set(items))
        touched = {k[0] for k in changed_all} | {k[0] for k in gone_all}
        new_items = [i for i in items if i not in sent_items]
        item_rows = [items[i] for i in sorted(set(new_items) | touched) if i in items]
        if not full and not changed_all and not gone_all and not gone_items and not item_rows:
            return []
        change["items"] = [
            {
                "id": it.id,
                "kind": it.kind,
                "name": it.name,
                "ownerName": it.ownerName,
                "sharedAt": it.sharedAt,
                "viewers": sorted(it.viewers),
                "includeReceipts": it.includeReceipts,
                "version": link.sentSeq + 1,
            }
            for it in (items.values() if full else item_rows)
        ]
        change["removed"] = gone_items
        change["docs"] = [
            {"itemId": k[0], "path": k[1], "viewer": k[2], "body": docs[k]} for k in changed_docs
        ]
        change["files"] = [docs[k] for k in changed_files]
        change["filesRemoved"] = [k[1][5:] for k in gone_files]
        change["docsRemoved"] = [{"itemId": k[0], "path": k[1], "viewer": k[2]} for k in gone_docs]
        parts = split(change)
        for part in parts:
            link.sentSeq += 1
            part["seq"] = link.sentSeq
        s.execute(delete(LinkSent).where(LinkSent.linkId == link_id))
        for (item_id, path, viewer), h in hashes.items():
            s.add(LinkSent(linkId=link_id, itemId=item_id, path=path, viewer=viewer, hash=h))
        own = keys.private_key(s, srv.keys.secrets)
        # Sealed to the peer's copy key, so only its copy reads what it holds (S11.9.6); with
        # no copy key yet, only the registry travels.
        copy_key = keys.unb64(link.peerCopyKey) if link.peerCopyKey else None
        way = keys.direction(
            keys.fingerprint(keys.raw_public(own.public_key())),
            keys.fingerprint(keys.unb64(link.peerKey)),
        )
    return [changes.sign(own, changes.seal_part(part, copy_key, way)) for part in parts]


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
            r.hash = REMOVED
        change = {
            "seq": link.sentSeq,
            "asOf": clock.now().isoformat(),
            "removed": gone,
            "narrowed": [{"id": i, "viewers": sorted(v)} for i, v in sorted(narrowed.items())],
        }
        own = keys.private_key(s, srv.keys.secrets)
    return changes.sign(own, change), newly


def sealed_receipt(srv, link_id: str, receipt_id: str):
    """One receipt sealed to the peer's copy key, written aside so its sealed bytes can be
    hashed and signed before they are sent; the caller removes the file once it is sent. The
    receipt is read through this server's own decryption and is never on disk in the clear.
    Returns the path and the sealed bytes' SHA-256."""

    from .. import receipts
    from ..store.entities.receipts import Receipt
    from . import sealed

    with srv.db.read(unscoped="links.serve: sealed receipt") as s:
        link = s.get(Link, link_id)
        r = s.get(Receipt, receipt_id)
        own = keys.public_of(s, srv.keys.secrets)
        copy_key = keys.unb64(link.peerCopyKey) if link.peerCopyKey else None
        peer = keys.unb64(link.peerKey)
    if copy_key is None:
        raise changes.ChangeError("the peer's copy has no access key yet")
    if r is None:
        raise changes.ChangeError("this server has no such receipt")
    out = srv.config.data_dir / "links-out"
    path = out / sealed.random_name(".mkr")
    way = keys.direction(keys.fingerprint(own), keys.fingerprint(peer))
    sealed.write(
        path, sealed.seal(copy_key, sealed.RECEIPT, way, receipt_id, receipts.read_file(srv, r))
    )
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


PART_BYTES = 4 * 1024 * 1024  # a change larger than this travels in parts
ALL = 10**9  # every record of a list document
DAY = re.compile(r"\b(\d{4}-\d{2}-\d{2})")


def _newest(entry) -> str:
    """The newest date an entry holds, for sending the oldest first."""
    found = DAY.findall(exactjson.dumps(entry))
    return max(found) if found else ""


def _size(entry) -> int:
    return len(exactjson.dumps(entry))


def _records(doc: dict) -> list[dict]:
    """A long list document (an account's transactions, newest first by date then id) as
    pieces of whole records up to a date, oldest first: the first replaces the document, each
    after it adds its records ahead of those before (`append`). A day's records stay in one
    piece unless they are larger than a part, which is then cut between records, in the list's
    order (S11.4). Any other document is one piece."""
    body = doc.get("body")
    rows = body.get("items") if isinstance(body, dict) else None
    # A quarter of a part: the size a list is cut at, and its pieces are made to, a tuning
    # value no requirement names (S11.4 names the part's alone).
    piece = PART_BYTES // 4  # pragma: no mutate
    if not isinstance(rows, list) or _size(doc) <= piece:
        return [doc]
    # The most a piece's records may take, so that it, wrapped as its document, fits a part.
    room = PART_BYTES - _size({**doc, "body": {**body, "items": []}, "append": True}) + 2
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


def split(change: dict) -> list[dict]:
    """A large change as parts that travel oldest to newest (S11.4): the first carries the
    items and what was removed, then the documents and files, each by the newest date it
    holds, a long document in pieces of whole records up to a date, so the copy fills from
    its earliest records and is usable up to a date while the rest arrives. Each part says
    how far it reaches and how much of the whole has come."""
    entries = [("docs", d) for d in change.get("docs") or []] + [
        ("files", f) for f in change.get("files") or []
    ]
    total = sum(_size(e) for _, e in entries)
    if total <= PART_BYTES:
        return [change]
    entries = [("docs", p) for kind, d in entries if kind == "docs" for p in _records(d)] + [
        (kind, f) for kind, f in entries if kind == "files"
    ]
    total = sum(_size(e) for _, e in entries)
    # Stable: a document's pieces keep their order where their dates tie with another's.
    entries.sort(key=lambda e: _newest(e[1]))
    head = {k: v for k, v in change.items() if k not in ("docs", "files")}
    parts: list[dict] = []
    cur: dict = {**head, "docs": [], "files": []}
    size = sent = 0
    through = ""
    for kind, e in entries:
        n = _size(e)
        if (cur["docs"] or cur["files"]) and size + n > PART_BYTES:
            cur["progress"] = {"through": through or None, "bytes": sent, "total": total}
            parts.append(cur)
            cur = {
                "asOf": change["asOf"],
                "full": False,
                "items": [],
                "removed": [],
                "docsRemoved": [],
                "filesRemoved": [],
                "docs": [],
                "files": [],
            }
            size = 0
        cur[kind].append(e)
        size += n
        sent += n
        through = max(through, _newest(e))
    cur["progress"] = {"through": through or None, "bytes": sent, "total": total}
    parts.append(cur)
    return parts
