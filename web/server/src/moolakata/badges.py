"""The navigation's count badges (requirements S12.1.1.1): what waits on the person to act on,
never what is new since they looked. Each entry's count is the one its screen or the
Dashboard's line shows, and the live stream sends `badges` to whoever's counts a write moved
(S12.6)."""

from sqlalchemy.orm import Session

# The records whose write may move a count, by their entity's name or one it is a kind of: the
# transactions, their accounts and who may change them (Transactions, Taxes' gains), receipts
# and what keeps them (Receipts), the tax books, their filings and changes (Taxes), and gift
# plans and gifts (Gifts).
MOVES = frozenset({
    "Transaction", "Split", "Account", "Lot", "LotPick", "WashSale", "Relationship",
    "ItemShare", "UserGroup", "Receipt", "ReceiptLink", "TaxDocument", "TaxBook",
    "TaxBookFiler", "TaxBookAccount", "TaxBookChange", "Filing", "GiftPlan", "GiftPlanGiver",
    "GiftPlanReceiver", "GiftPlanGroup", "Gift", "GiftReceiver", "GiftPerson", "Person",
})  # fmt: skip


def counts(srv, user_id: str, admin: bool) -> dict[str, int]:
    """The entries' counts, keyed by their labels lowercased; an entry with none is left out."""
    from . import access, alerts, categories, clock, gifts, receipts
    from .auth import signup
    from .ui.dashboard import taxes_attention

    today = clock.today()
    with srv.db.read(unscoped="app: badges") as s:
        unseen = alerts.unseen(s, user_id, admin)
        waiting = len(signup.waiting(s)) if admin else 0
        # Occasions inside their lead time with a receiver nothing is bought for yet (S7.7.3).
        due = sum(1 for u in gifts.upcoming(s, user_id, today) if u.due)
    # As the Dashboard reads them: in the user's own session, of the accounts and tax books
    # they may change.
    with srv.db.read(user=user_id) as s:
        writable = [a.id for a, p in access.accounts(s, user_id) if p.writable]
        found = {
            "transactions": categories.to_categorise(s, writable),
            "gifts": due,
            "taxes": len(taxes_attention(s, user_id, today)) + _to_review(s, user_id),
            "receipts": receipts.in_inbox(s, user_id),
            "alerts": unseen,
            "users and groups": waiting,
        }
    return {k: v for k, v in found.items() if v}


def _to_review(s: Session, user_id: str) -> int:
    """The possible wash sales left for the preparer (S3.8.5) in the tax books the user may
    change whose year no federal return has closed yet: once one has, the preparer decided."""
    from .store import scoping
    from .store.entities.taxes import TaxBook
    from .taxes import books as taxbooks
    from .taxes import closed, panels

    mine = [b.id for b, held in taxbooks.visible(s, user_id) if held.writable]
    total = 0
    # Worked out as the server, as the book's own Gains and Issues are (S8.14.2).
    with scoping.as_server(s, "a tax book's possible wash sales, for one who changes it") as w:
        for book_id in mine:
            b = w.get(TaxBook, book_id)
            if closed.closing_filing(w, b) is not None:
                continue
            _, washes = panels.form_8949(w, b, panels.spouse_accounts(w, b))
            total += sum(1 for x in washes if x.review)
    return total
