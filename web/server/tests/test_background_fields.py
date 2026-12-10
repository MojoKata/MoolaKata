"""The server's background work writes no field governed by `version` on a Locked table
(docs/schema.md §2): background.py records what each background session writes, and every
test's teardown fails on such a write. These tests keep that check whole: every write session's
label is named background or not, and a write of each kind is told apart."""

import background
from background import BACKGROUND, OTHER, WRONG, write_labels
from test_store import new_user

from moolakata import ids
from moolakata.ids import SYSTEM
from moolakata.store import scoping


def test_every_write_session_of_the_servers_own_is_named_background_or_not():
    """A new background session, or one renamed, is named here before it runs unchecked."""
    assert not BACKGROUND & OTHER
    assert write_labels() == BACKGROUND | OTHER


def _taken() -> list:
    out = sorted(set(WRONG))
    WRONG.clear()
    return out


def test_a_background_write_of_a_field_a_draft_is_saved_against_is_caught(db):
    """A category's name is governed by `version` on a Locked table: written by a background
    session or by the server's work inside one, or its row deleted there, it is caught. A row
    made there is held by no draft yet (the Admins group, made by whoever asks for it first),
    and a write elsewhere, a return's gains as filed (watched by none) and a counted table's
    fields are not caught."""
    from moolakata.store.entities.accounts import Category
    from moolakata.store.entities.taxes import Filing, TaxBook
    from moolakata.store.entities.users import User

    background.install()
    with db.tx(unscoped="test") as s:
        u = new_user(s)
        cat = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Coffee", kind="expense")
        book = TaxBook(id=ids.new_id("TaxBk"), ownerId=u.id, year=2025)
        s.add_all([cat, book])
        s.flush()
        f = Filing(id=ids.new_id("Filng"), bookId=book.id, jurisdiction="federal", form="1040")
        s.add(f)
    assert _taken() == []
    with db.tx(unscoped="prices.refresh: refresh") as s:
        s.get(Category, cat.id).name = "Cafés"
        s.get(Filing, f.id).filedGains = "{}"
        s.get(User, u.id).displayName = "Jane Doe"
        tea = Category(createdById=SYSTEM, id=ids.new_id("Cat"), name="Tea", kind="expense")
        s.add(tea)
    assert _taken() == [("prices.refresh: refresh", "Category", "name")]
    with db.tx(unscoped="prices.refresh: refresh") as s:
        s.delete(s.get(Category, tea.id))
    assert _taken() == [("prices.refresh: refresh", "Category", "the row")]
    with db.tx(unscoped="alerts: evaluate") as s, scoping.as_server(s, "inner work") as srv:
        srv.get(Category, cat.id).name = "Coffee"
    assert _taken() == [("alerts: evaluate", "Category", "name")]
    with db.tx(unscoped="test") as s:
        s.get(Category, cat.id).name = "Cafés"
    with db.tx(unscoped="runtime: build") as s:
        s.get(Category, cat.id).name = "Coffee"
    assert _taken() == []
