"""This server's link key on its own (links/keys.py; requirements S11.1.3, S14.4): the text a key
travels as, the short fingerprint admins compare, who made it, that it is opened without the
write lock, and its public half worked out once."""

from sqlalchemy import select

from moolakata.links import keys
from moolakata.store.entities.core import Secret
from moolakata.store.entities.users import User


def test_a_keys_text_is_base64url_without_padding_and_reads_back():
    """A key or signature travels in a header or a link code as base64url with its `=`
    padding left off, and reads back whole (link-protocol.md §3)."""
    for raw, text in (
        (b"a", "YQ"),  # two padding characters left off
        (b"ab", "YWI"),  # one
        (b"abc", "YWJj"),  # none
        (b"\x00\x00\x17", "AAAX"),  # ends in a character that isn't padding
        (b"\xfb\xff", "-_8"),  # the URL-safe alphabet
    ):
        assert keys.b64(raw) == text
        assert keys.unb64(text) == raw


def test_a_fingerprint_is_shown_to_admins_as_its_first_four_groups_of_four():
    """S11.1.3: what an admin compares with the other server's admin."""
    fp = keys.fingerprint(b"a link key")
    assert len(fp) == 64
    assert keys.short("0123456789abcdef" * 4) == "0123 4567 89ab cdef"
    assert keys.short(fp) == f"{fp[0:4]} {fp[4:8]} {fp[8:12]} {fp[12:16]}"


def test_the_link_key_is_made_once_and_sealed_naming_who_made_it(server):
    """The private half is a sealed secret (S14.4), its row naming the admin whose action made
    it (its audit trail); asked again, the same key is opened."""
    with server.db.tx(unscoped="test") as s:
        ada = s.scalars(select(User).where(User.username == "admin")).one().id
        made = keys.private_key(s, server.keys.secrets, ada)
    with server.db.read(unscoped="test") as s:
        row = s.scalars(select(Secret).where(Secret.recordType == "Setting")).one()
        assert (row.recordId, row.field, row.setById) == ("link", "privateKey", ada)
    assert keys.raw_public(keys.signing_key(server).public_key()) == keys.raw_public(
        made.public_key()
    )


def test_the_link_key_once_made_is_opened_while_another_write_holds_the_lock(server):
    """S13.7.5.4: a call takes no write lock before it is checked, so signing or checking one
    never waits on another server's write: once made, the key is opened in a read."""
    made = keys.signing_key(server)  # the first time, made in a write
    with server.db.tx(unscoped="test: another write holds the lock"):
        again = keys.signing_key(server)
    assert keys.raw_public(again.public_key()) == keys.raw_public(made.public_key())


def test_the_link_keys_public_half_is_worked_out_once_and_held(server):
    """A call is checked against the public half and its fingerprint without opening the
    private key each time: worked out at the first call, held for the server's life."""
    public, fp = held = keys.own_public(server)
    assert public == keys.raw_public(keys.signing_key(server).public_key())
    assert fp == keys.fingerprint(public)
    assert server.link_public is held
    assert keys.own_public(server) is held
