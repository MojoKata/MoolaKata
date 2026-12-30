"""The navigation's count badges (requirements S12.1.1.1): what waits on the person to act on,
never what is new since they looked. Each entry's count is the one its screen or the
Dashboard's line shows, and the live stream sends `badges` to whoever's counts a write moved
(S12.6)."""

from sqlalchemy.orm import Session

# The records whose write may move a count, by their entity's name or one it is a kind of: the
# transactions, their accounts and who may change them (Transactions, Taxes' gains), documents
# and what keeps them (Documents), the tax books, their filings, dependents and changes (Taxes),
# gift plans and gifts (Gifts), and alerts opened, resolved or dismissed (Alerts).
MOVES = frozenset({
    "Transaction", "Split", "Account", "Lot", "LotPick", "WashSale", "Relationship",
    "ItemShare", "UserGroup", "Document", "DocumentLink", "TaxDocument", "TaxBook",
    "TaxBookFiler", "TaxBookAccount", "TaxBookChange", "TaxBookDependent", "Filing",
    "GiftPlan", "GiftPlanGiver", "GiftPlanReceiver", "GiftPlanGroup", "Gift", "GiftReceiver",
    "GiftPerson", "Person", "Alert", "AlertState",
})  # fmt: skip


def counts(srv, user_id: str, admin: bool) -> dict[str, int]:
    """The entries' counts, keyed by their labels lowercased; an entry with none is left out."""
    from . import access, alerts, categories, clock, documents, gifts
    from .auth import signup
    from .ui.dashboard import taxes_attention

    today = clock.today()
    with srv.db.read(unscoped="app: badges") as s:
        open_ = alerts.waiting(s, user_id, admin)
        waiting = len(signup.waiting(s)) if admin else 0
        # Occasions inside their lead time with a receiver nothing is bought for yet (S7.7.3).
        due = sum(1 for u in gifts.upcoming(s, user_id, today) if u.due)
    # As the Dashboard reads them: in the user's own session, of the accounts and tax books
    # they may change.
    with srv.db.read(user=user_id) as s:
        writable = [a.id for a, p in access.accounts(s, user_id) if p.writable]
        found = {
            "transactions": categories.to_categorize(s, writable),
            "gifts": due,
            "taxes": len(taxes_attention(s, user_id, today)) + _to_review(s, user_id),
            "documents": documents.in_inbox(s, user_id),
            "alerts": open_,
            "users and groups": waiting,
        }
    return {k: v for k, v in found.items() if v}


# The Issues (S8.4) a person acts on and that clear once they have: a possible wash sale left
# for the preparer (S3.8.5), a sale without a lot to match or with no cost basis (its gain is
# unknown until the cost is typed, and the return's figures wait on it), an option's end not
# recorded, a sale of shares moved in without their day bought, their share of a joint
# carryover, and a person claimed on two books. Lots still held without a basis stay on the
# Dashboard: they touch no return yet, and old lots moved in would keep the badge high. What
# only informs (an account left out, Form 8615, a gift's basis) is no one's to clear.
TO_REVIEW = frozenset({
    "possible-wash-sale", "sale-without-lot", "sale-basis", "option-unresolved",
    "sale-acquired-missing", "carryover-share", "claimed-twice", "claimed-elsewhere",
})  # fmt: skip


def _to_review(s: Session, user_id: str) -> int:
    """The Issues to review in the tax books the user may change whose year no federal return
    has closed yet: once one has, what was to decide was decided."""
    from .store import scoping
    from .store.entities.taxes import TaxBook
    from .taxes import books as taxbooks
    from .taxes import closed, panels

    mine = [b.id for b, held in taxbooks.visible(s, user_id) if held.writable]
    total = 0
    # Worked out as the server, as the book's own Issues are (S8.14.2).
    with scoping.as_server(s, "a tax book's issues to review, for one who changes it") as w:
        for book_id in mine:
            b = w.get(TaxBook, book_id)
            if closed.closing_filing(w, b) is not None:
                continue
            rows, washes = panels.form_8949(w, b, panels.spouse_accounts(w, b))
            found = [i for i in panels.issues(w, b, rows, washes) if i.kind in TO_REVIEW]
            # A sale counts once, whether its lot, its basis or its day bought is missing, or
            # several of them, or it took from several lots (S12.1.1.1).
            total += sum(1 for i in found if i.sale is None)
            total += len({i.sale for i in found if i.sale is not None})
    return total
