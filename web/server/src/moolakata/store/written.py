"""What a write touched, for the live stream (requirements S12.6, S12.20.1.1): the accounts whose
transactions it wrote (a split's or a tag's through its transaction), the Activity entries it
made, and the kinds of record it wrote that may move the navigation's counts (S12.1.1.1).
Noted as each flush goes out, whatever wrote them (a save, an import, rules, the connector);
the database hands it to its listener once the write commits, and a write rolled back tells
no one."""

from sqlalchemy import event
from sqlalchemy.orm import Session


def written(session: Session) -> dict[str, set[str]]:
    return session.info.setdefault(
        "written", {"accounts": set(), "txns": set(), "activity": set(), "kinds": set()}
    )


@event.listens_for(Session, "after_flush")
def _note(session: Session, flush_context) -> None:
    from ..badges import MOVES
    from .entities.accounts import Split, Transaction, TransactionTag
    from .entities.core import Activity

    # `dirty` holds whatever had an attribute set, changed or not: only a real change counts.
    changed = [o for o in session.dirty if session.is_modified(o)]
    for obj in (*session.new, *changed, *session.deleted):
        # What may move the navigation's counts (S12.1.1.1), by the kinds of record written.
        if moves := {k.__name__ for k in type(obj).__mro__} & MOVES:
            written(session)["kinds"] |= moves
        if isinstance(obj, Transaction):
            written(session)["accounts"].add(obj.accountId)
        elif isinstance(obj, Split | TransactionTag):
            written(session)["txns"].add(obj.transactionId)
        elif isinstance(obj, Activity) and obj in session.new:
            written(session)["activity"].add(obj.id)
