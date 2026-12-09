"""Which Activity entries a user's list holds (S10.8): `_visible` asks Activity's access view,
a second guard behind the session's scoping, so it is tested in an unscoped session, where
only it stands between a user and another's entries."""

from conftest import make_user
from sqlalchemy import select

from moolakata import activity
from moolakata.store.entities.core import Activity
from moolakata.ui.activity import _filtered, _visible
from moolakata.ui.deps import Caller


def _signed_out(s, who: str) -> str:
    """An entry made and owned by one user, about them: the id of it."""
    entry = activity.record(s, "signout", actor=who, subject_kind="user", subject_id=who, owner=who)
    return entry.id


def test_a_user_sees_their_own_entries_and_not_another_users(server):
    """Two entries of Jane's (so one is never the only one she sees) and one of John's: each
    is given exactly their own."""
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    with server.db.tx(unscoped="test") as s:
        mine = {_signed_out(s, jane.id), _signed_out(s, jane.id)}
        his = {_signed_out(s, john.id)}
    with server.db.read(unscoped="test") as s:
        for who, theirs in ((jane, mine), (john, his)):
            c = Caller(user=who, session=None, admin=False)
            assert set(s.scalars(select(Activity.id).where(_visible(s, c)))) == theirs


def test_the_account_filter_keeps_only_entries_about_an_account(server):
    """Filtered to an account, the list holds the entries about that account (S10.8): its kind
    is checked beside its id, so an entry of another kind carrying the same id is left out.
    No writer makes such an entry; it is made by hand to test the second guard."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        about = activity.record(
            s, "account.renamed", actor=jane.id, subject_kind="account", subject_id="Acct_1"
        ).id
        activity.record(
            s, "portfolio.renamed", actor=jane.id, subject_kind="portfolio", subject_id="Acct_1"
        )
    with server.db.read(unscoped="test") as s:
        assert list(s.scalars(_filtered(select(Activity.id), "Acct_1", None))) == [about]
