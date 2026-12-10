"""A write session names whom it is for or why it is the server's (requirements S14.1.4,
schema.md §7.6)."""

import pytest
from sqlalchemy import delete

from moolakata.store import scoping
from moolakata.store.entities.core import QueuedEmail


def test_a_write_that_names_neither_a_user_nor_why_is_refused_before_it_begins(db):
    """One that does neither writes nothing: refused at its opening (#878), so a delete in it
    (the mail queue's expiry, say) never runs; one that names why goes through (GH #813)."""
    with pytest.raises(scoping.Unscoped, match=r"names why it reads as the server"), db.tx() as s:
        s.execute(delete(QueuedEmail))
    with db.tx(unscoped="test: the queue emptied") as s:
        assert s.execute(delete(QueuedEmail)).rowcount == 0
