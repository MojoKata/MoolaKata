"""Access tokens (requirements S10.9.1, S10.9.4): a token's id and the text shown for it, the
text it is found by, its expiry, a password's revoking every live one of its user's, and the
email that tells of one made. `test_tokens.py` holds the screens' side."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import make
from told import mails

from moolakata import clock, ids, settings, tokens
from moolakata.store.entities.users import AccessToken, User


@pytest.fixture
def jane_id(server):
    return make_user(server, "jane").id


def test_a_token_made_without_an_id_gets_a_token_id_its_text_names(server, jane_id):
    """schema.md §2: a token's id has the `Token` prefix, and the text shown once is
    `mkt_<id>.<secret>` with the id's tail, which finds it."""
    with server.db.tx(unscoped="test") as s:
        t, text = tokens.make(s, jane_id, "Laptop", "all", [], 30)
        assert ids.is_id(t.id, "Token")
        tail, secret = text.removeprefix("mkt_").split(".")
        assert text.startswith("mkt_") and tail == t.id.removeprefix("Token_")
        assert t.secretHash == tokens._hash(secret)
        found = tokens.find(s, text)
        assert found is not None and found[0].id == t.id and found[1].id == jane_id


def test_text_with_more_than_one_dot_is_no_token(server, jane_id):
    """A bearer's text is `mkt_<id>.<secret>`, neither part holding a dot: any other text is
    no token (None), never an error."""
    with server.db.tx(unscoped="test") as s:
        _, text = tokens.make(s, jane_id, "Laptop", "all", [], 30)
        assert tokens.find(s, text) is not None
        assert tokens.find(s, text + ".more") is None
        assert tokens.find(s, "mkt_a.b.c") is None


def test_a_token_is_found_until_its_expirys_instant_and_not_from_it(server, jane_id):
    """S10.9.4: a token stops when it expires, counted from its instant on (`<=`)."""
    with server.db.tx(unscoped="test") as s:
        t, text = tokens.make(s, jane_id, "Laptop", "all", [], 30)
        expires = t.expiresAt
    try:
        with server.db.read(unscoped="test") as s:
            clock.fix(expires - dt.timedelta(microseconds=1))
            assert tokens.find(s, text) is not None
            clock.fix(expires)
            assert tokens.find(s, text) is None
    finally:
        clock.fix(None)


def test_a_password_change_revokes_every_live_token_of_its_user_alone(server, jane_id):
    """S10.9.4: changing or resetting a password stops its user's live tokens, each deleted at
    that moment by its user (schema.md: who deleted a row is kept), and only theirs; one
    revoked before keeps when and by whom it was, and isn't counted."""
    john_id = make_user(server, "john").id
    earlier = dt.datetime(2026, 11, 1, 9, 0, tzinfo=dt.UTC)
    at = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)
    with server.db.tx(unscoped="test") as s:
        laptop, _ = tokens.make(s, jane_id, "Laptop", "all", [], 365)
        phone, _ = tokens.make(s, jane_id, "Phone", "all", [], 365)
        old, _ = tokens.make(s, jane_id, "Old", "all", [], 365)
        johns, _ = tokens.make(s, john_id, "John's", "all", [], 365)
        old.mark_deleted(john_id, earlier)
        made = {t.name: t.id for t in (laptop, phone, old, johns)}
    clock.fix(at)
    try:
        with server.db.tx(unscoped="test") as s:
            assert tokens.revoke_all(s, jane_id) == 2
    finally:
        clock.fix(None)
    with server.db.read(unscoped="test") as s:
        kept = {
            name: (t.deletedAt, t.deletedById)
            for name, t in ((n, s.get(AccessToken, i)) for n, i in made.items())
        }
    assert kept == {
        "Laptop": (at, jane_id),
        "Phone": (at, jane_id),
        "Old": (earlier, john_id),
        "John's": (None, None),
    }


def test_a_token_kept_with_no_items_written_reads_no_chosen_items():
    t = AccessToken(
        id="Token_x",
        userId="User_x",
        name="Bare",
        scope="chosen",
        secretHash="",
        expiresAt=dt.datetime(2027, 1, 1, tzinfo=dt.UTC),
        items="",
    )
    assert tokens.chosen(t) == {"account": set(), "portfolio": set()}


def test_the_email_telling_of_a_token_made_says_what_to_do_if_it_wasnt_you(server):
    """S10.1.9: making a token is emailed, with what to do if the user didn't make it."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    made = make(jane, "Token", name="Claude on my laptop").json()
    with server.db.read(unscoped="test") as s:
        expires = s.get(AccessToken, made["id"]).expiresAt
        server_name = settings.get(s, "serverName")
        shown = s.get(User, s.get(AccessToken, made["id"]).userId).displayName
    told = mails(server)[-1]
    assert told.get_body(("plain",)).get_content() == (
        f'Hello {shown},\n\nAn access token named "Claude on my laptop" was just made '
        f"for jane on {server_name}. It lets an agent read what you can see until "
        f"{expires:%b %-d, %Y}.\n\nIf you did not make it, revoke it in Profile › Access "
        "tokens, change your password, and tell an admin.\n"
    )
