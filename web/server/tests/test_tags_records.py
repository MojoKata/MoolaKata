"""Tags' records (requirements S2.6, S10.4): a tag is its owner's alone, found by name only
while live, and put on or taken off an item by links that leave another's tags on it theirs.
Each test reads with an unscoped session, as the server's own work does, so the owner and
item filters are what keep another's tags and other items out."""

import datetime as dt
import itertools

import pytest
from conftest import make_user, sign_in
from edits import make
from test_accounts import new_account

from moolakata import clock, tags
from moolakata.errors import Problem
from moolakata.store.entities.accounts import TransactionTag


@pytest.fixture
def world(server):
    """Jane's two transactions, a and b, and John, who owns tags of his own."""
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c = sign_in(server, "jane")
    acct = new_account(c)
    a, b = (
        make(c, "Txn", accountId=acct["id"], date="2026-09-01", amount=amount).json()["id"]
        for amount in ("-4.00", "-5.00")
    )
    with server.db.tx(unscoped="test") as s:
        yield s, jane.id, john.id, a, b
        s.rollback()


def test_a_tag_of_exactly_40_characters_is_kept():
    """S2.6: a tag of up to 40 characters; 41 is refused (test_tag_uses)."""
    assert tags.clean(" " + "W" * 40 + " ") == "w" * 40


def test_a_tag_is_found_by_name_only_as_its_owners_live_one(world):
    s, jane, john, _, _ = world
    work = tags.make(s, jane, "work")
    tags.make(s, john, "play")
    old = tags.make(s, jane, "old")
    old.mark_deleted(jane)
    s.flush()
    assert tags.named(s, jane, "work") is work
    assert tags.named(s, jane, "play") is None, "John's"
    assert tags.named(s, jane, "old") is None, "deleted"


def test_tags_named_are_taken_only_as_the_owners_live_ones_and_refused_at_tag_ids(world):
    """S10.4: a user's tags are their own; one deleted is gone. The refusal is at the field
    the save sent them in, `tagIds` unless told."""
    s, jane, john, _, _ = world
    work = tags.make(s, jane, "work")
    coffee = tags.make(s, jane, "coffee")
    play = tags.make(s, john, "play")
    old = tags.make(s, jane, "old")
    old.mark_deleted(jane)
    s.flush()
    assert tags.owned(s, jane, [coffee.id, work.id]) == [coffee, work]
    for ids in ([work.id, play.id], [old.id]):
        with pytest.raises(Problem) as e:
            tags.owned(s, jane, ids)
        assert (e.value.status, e.value.code, e.value.detail) == (
            422,
            "tag-unknown",
            "Tags of your own.",
        )
        assert [(x.field, x.code, x.message) for x in e.value.errors] == [
            ("tagIds", "tag-unknown", "Tags of your own.")
        ]


def test_an_items_tags_are_the_owners_on_that_item_by_name(world):
    s, jane, john, a, b = world
    work, coffee, home = (tags.make(s, jane, n) for n in ("work", "coffee", "home"))
    mine = tags.make(s, john, "mine")
    for item, tag in ((a, work), (a, coffee), (b, home), (a, mine)):
        assert tags.add_on(s, "transaction", item, tag.id)
    s.flush()
    assert tags.of(s, "transaction", jane, [a]) == {a: [coffee, work]}
    assert tags.of(s, "transaction", jane, [a, b]) == {a: [coffee, work], b: [home]}
    assert tags.of(s, "transaction", john, [a]) == {a: [mine]}
    assert tags.of(s, "transaction", jane, []) == {}


def test_setting_an_owners_tags_leaves_anothers_and_happens_at_one_instant(world, monkeypatch):
    """S10.4: Jane's tags set on a transaction leave John's on it his. What one change takes
    off is deleted, by its owner, at the instant what it puts on is made."""
    s, jane, john, a, _ = world
    work, coffee = tags.make(s, jane, "work"), tags.make(s, jane, "coffee")
    mine = tags.make(s, john, "mine")
    for tag in (work, mine):
        tags.add_on(s, "transaction", a, tag.id)
    s.flush()
    # A clock that moves on at every reading, so a second reading can't pass for the first.
    ticks = itertools.count()
    start = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "now", lambda: start + dt.timedelta(seconds=next(ticks)))
    tags.set_on(s, "transaction", a, jane, [coffee.id], jane)
    s.flush()
    assert tags.of(s, "transaction", jane, [a]) == {a: [coffee]}
    assert tags.of(s, "transaction", john, [a]) == {a: [mine]}
    links = {x.tagId: x for x in s.query(TransactionTag).filter_by(transactionId=a)}
    assert links[work.id].deleted and links[work.id].deletedById == jane
    assert links[work.id].deletedAt == links[coffee.id].createdAt
    assert not links[mine.id].deleted


def test_a_tag_put_on_an_item_is_new_unless_that_tag_is_already_on_that_item(world):
    s, jane, _, a, b = world
    work, coffee = tags.make(s, jane, "work"), tags.make(s, jane, "coffee")
    assert tags.add_on(s, "transaction", a, work.id)
    s.flush()
    assert tags.add_on(s, "transaction", b, work.id), "on another item"
    assert tags.add_on(s, "transaction", a, coffee.id), "another tag"
    s.flush()
    assert not tags.add_on(s, "transaction", a, work.id), "already on"
    assert tags.of(s, "transaction", jane, [a, b]) == {a: [coffee, work], b: [work]}


def test_a_tag_deleted_takes_itself_off_its_live_items_at_its_own_instant(world, monkeypatch):
    """S2.6: a tag deleted comes off everything that carried it, by its owner and at the one
    instant of its own deletion; another tag on the item stays, and a link taken off earlier
    keeps when and by whom."""
    s, jane, john, a, b = world
    work, coffee = tags.make(s, jane, "work"), tags.make(s, jane, "coffee")
    for item, tag in ((a, work), (a, coffee), (b, work)):
        tags.add_on(s, "transaction", item, tag.id)
    s.flush()
    links = {(x.transactionId, x.tagId): x for x in s.query(TransactionTag)}
    earlier = dt.datetime(2026, 8, 1, tzinfo=dt.UTC)
    links[b, work.id].mark_deleted(john, earlier)
    s.flush()
    # A clock that moves on at every reading, so a second reading can't pass for the first.
    ticks = itertools.count()
    start = dt.datetime(2026, 9, 1, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "now", lambda: start + dt.timedelta(seconds=next(ticks)))
    tags.dropped_with(s, work, jane)
    s.flush()
    assert (work.deletedAt, work.deletedById) == (start, jane)
    assert (links[a, work.id].deletedAt, links[a, work.id].deletedById) == (start, jane)
    assert (links[b, work.id].deletedAt, links[b, work.id].deletedById) == (earlier, john)
    assert not links[a, coffee.id].deleted
    assert tags.of(s, "transaction", jane, [a, b]) == {a: [coffee]}


def test_a_deleted_tag_is_on_no_item_even_where_its_link_was_left_live(world):
    """S2.6: a deleted tag is on nothing. Deleting one takes its links off too; a link left
    live all the same (a row made by hand) still shows no deleted tag."""
    s, jane, _, a, _ = world
    work, coffee = tags.make(s, jane, "work"), tags.make(s, jane, "coffee")
    for tag in (work, coffee):
        tags.add_on(s, "transaction", a, tag.id)
    s.flush()
    work.mark_deleted(jane)
    s.flush()
    assert tags.of(s, "transaction", jane, [a]) == {a: [coffee]}
