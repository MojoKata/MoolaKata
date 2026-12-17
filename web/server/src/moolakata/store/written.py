"""What a write touched, for the live stream (requirements S12.6, S12.20.1.1): the accounts whose
transactions it wrote (a split's or a tag's through its transaction) and the Activity entries it
made. Noted as each flush goes out, whatever wrote them (a save, an import, rules, the
connector); the database hands it to its listener once the write commits, and a write rolled
back tells no one."""

from sqlalchemy import event
from sqlalchemy.orm import Session


def written(session: Session) -> dict[str, set[str]]:
    return session.info.setdefault("written", {"accounts": set(), "txns": set(), "activity": set()})


@event.listens_for(Session, "after_flush")
def _note(session: Session, flush_context) -> None:
    from .entities.accounts import Split, Transaction, TransactionTag
    from .entities.core import Activity

    # `dirty` holds whatever had an attribute set, changed or not: only a real change counts.
    changed = [o for o in session.dirty if session.is_modified(o)]
    for obj in (*session.new, *changed, *session.deleted):
        if isinstance(obj, Transaction):
            written(session)["accounts"].add(obj.accountId)
        elif isinstance(obj, Split | TransactionTag):
            written(session)["txns"].add(obj.transactionId)
        elif isinstance(obj, Activity) and obj in session.new:
            written(session)["activity"].add(obj.id)
