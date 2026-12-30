"""Sharing an item with users and groups (requirements S10.3–S10.6, S5.1).

The Share dialog lists every active user and group with None, Read or Write; nothing changes
until Save, which replaces the item's grants as a whole. Removing a share ends the receiver's
access on their next request and deletes their own annotations on the item (their tags).

Each shareable kind keeps its shares in a table of its own (`AccountShare`, …,
docs/schema.md §7); `SHARE_ENTITIES` names them, and what reads shares of every kind goes
through `every_share`.
"""

from collections.abc import Callable, Iterator
from typing import Any

from sqlalchemy import false, select, update
from sqlalchemy.orm import Session

from . import access, clock
from .errors import Problem
from .store import scoping
from .store.entities.accounts import Account, Tag, Transaction, TransactionTag
from .store.entities.sharing import SHARE_ENTITIES, ItemShare, Portfolio, PortfolioAccount
from .store.entities.users import User
from .store.sortings import ordered
from .store.tables.shares import CLASS_NAMES, CLASSES, SHARES

ALLOWS = ("none", "read", "write")


def share_entity(kind: str) -> type[ItemShare]:
    """The table a kind's shares are kept in."""
    cls = SHARE_ENTITIES.get(kind)
    if cls is None:
        raise Problem(404, "not-found", "Not found")
    return cls


def allow_of(share: ItemShare) -> str:
    """What a share allows, by its access class's name (`read`, `write`)."""
    return CLASS_NAMES[share.accessClassId]


def class_of(allow: str) -> str:
    return CLASSES[allow]


def new_share(
    kind: str,
    target_id: str,
    allow: str,
    *,
    user_id: str | None = None,
    group_id: str | None = None,
    by: str,
    include_receipts: bool = False,
    include_documents: bool = False,
) -> ItemShare:
    """A new grant of an item, for code that makes shares outside the save (seeds, tests)."""
    from . import ids

    return share_entity(kind)(
        id=ids.new_id(SHARES[kind].info["prefix"]),
        targetId=target_id,
        accessClassId=class_of(allow),
        userId=user_id,
        groupId=group_id,
        createdById=by,
        includeReceipts=include_receipts,
        includeDocuments=include_documents,
    )


def every_share(
    s: Session, where: Callable[[type[ItemShare]], list[Any]] = lambda e: []
) -> Iterator[ItemShare]:
    """The live shares of every kind matching `where` (given each kind's entity), a kind at a
    time."""
    for e in SHARE_ENTITIES.values():
        yield from s.scalars(ordered(select(e).where(e.deleted == false(), *where(e)), "default"))


def item(s: Session, kind: str, item_id: str):
    from .store.entities.budgets import Budget
    from .store.entities.documents import Document
    from .store.entities.education import Person
    from .store.entities.giving import GivingPlan
    from .store.entities.projections import Projection
    from .store.entities.taxes import TaxBook

    cls = {
        "account": Account,
        "portfolio": Portfolio,
        "budget": Budget,
        "projection": Projection,
        "person": Person,
        "giving-plan": GivingPlan,
        "tax-book": TaxBook,
        "document": Document,
    }.get(kind)
    if cls is None:
        raise Problem(404, "not-found", "Not found")
    obj = s.get(cls, item_id)
    if obj is None or obj.deleted:
        raise Problem(404, "not-found", "Not found")
    return obj


def grants(s: Session, kind: str, item_id: str) -> list[ItemShare]:
    e = share_entity(kind)
    return list(
        s.scalars(ordered(select(e).where(e.targetId == item_id, e.deleted == false()), "default"))
    )


def portfolio_accounts(s: Session, portfolio_id: str) -> list[Account]:
    return list(
        s.scalars(
            ordered(
                select(Account)
                .join(PortfolioAccount, PortfolioAccount.accountId == Account.id)
                .where(
                    PortfolioAccount.portfolioId == portfolio_id,
                    PortfolioAccount.deleted == false(),
                    Account.deleted == false(),
                ),
                "default",
            )
        )
    )


def hidden_accounts(s: Session, p: Portfolio, user_ids: list[str]) -> dict[str, list[str]]:
    """For each person, the portfolio's accounts they can't see (S5.1.2)."""
    accounts = portfolio_accounts(s, p.id)
    out = {}
    for uid in user_ids:
        seen = {a.id for a, _ in access.accounts(s, uid)}
        missing = [a.id for a in accounts if a.id not in seen]
        if missing:
            out[uid] = missing
    return out


def drop_annotations(s: Session, user_id: str, account_id: str) -> None:
    """A removed receiver's private tags on the account's transactions are deleted (S10.4): the
    server's bookkeeping on the receiver's rows, whoever removed the share."""
    s.execute(
        update(TransactionTag)
        .where(
            TransactionTag.transactionId.in_(
                select(Transaction.id).where(Transaction.accountId == account_id)
            ),
            TransactionTag.tagId.in_(
                select(Tag.id).where(Tag.ownerId == user_id, Tag.public == false())
            ),
            TransactionTag.deletedAt.is_(None),
        )
        .values(deletedAt=clock.now(), deletedById=user_id)
        .execution_options(synchronize_session=False)
    )


def link_live(s: Session, link_id: str) -> bool:
    """Whether a link is live, as the server knows it for whoever asks (links are admin
    data)."""
    from .store.entities.links import Link

    state = s.scalars(
        scoping.unscoped(
            select(Link.state).where(Link.id == link_id, Link.deletedAt.is_(None)),
            "whether a link is live",
        )
    ).first()
    return state in ("active", "paused")


def remove_link_shares(s: Session, link_id: str, by: str) -> int:
    """When a link ends, by `by` (System when its peer ended it), the shares naming its users
    go (S10.3.3)."""
    ids_ = [u.id for u in s.scalars(ordered(select(User).where(User.linkId == link_id), "default"))]
    if not ids_:
        return 0
    n = 0
    for row in list(every_share(s, lambda e: [e.userId.in_(ids_)])):
        row.mark_deleted(by)
        n += 1
    return n
