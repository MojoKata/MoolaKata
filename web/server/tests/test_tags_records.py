"""Tags' records (requirements S2.6.1, S9.6.1, S10.4): a private tag is its user's alone and a
public one the household's, found by name only while live, and put on or taken off an item by
links that leave another's private tags on it theirs. Each test reads with an unscoped session,
as the server's own work does, so the user and item filters are what keep another's tags and
other items out."""

import datetime as dt
import itertools

import pytest
from conftest import make_user, sign_in
from edits import make
from test_accounts import new_account

from moolakata import clock, tags
from moolakata import words as msg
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


def test_a_private_tag_is_found_by_name_only_as_its_users_live_one(world):
    s, jane, john, _, _ = world
    work = tags.make(s, jane, "work")
    tags.make(s, john, "play")
    old = tags.make(s, jane, "old")
    old.mark_deleted(jane)
    s.flush()
    assert tags.private_named(s, jane, "work") is work
    assert tags.private_named(s, jane, "play") is None, "John's"
    assert tags.private_named(s, jane, "old") is None, "deleted"


def test_a_public_tag_is_found_by_name_by_anyone_and_never_as_a_private_one(world):
    """S2.6.1: a public tag is the household's, its name once the household's."""
    s, jane, john, _, _ = world
    home = tags.make(s, john, "home", public=True)
    tags.make(s, jane, "work")
    s.flush()
    assert tags.public_named(s, "home") is home
    assert tags.public_named(s, "work") is None, "Jane's private one"
    assert tags.private_named(s, john, "home") is None


def test_a_private_tag_isnt_made_while_a_public_one_has_its_name_nor_twice(world):
    """S2.6.1.2: a public tag may share its name with private tags, made after them; a private
    one isn't made while a public one has the name, case aside; and neither kind is made twice."""
    s, jane, john, _, _ = world
    tags.make(s, jane, "dining")
    dining = tags.make(s, john, "dining", public=True)
    assert dining.public and dining.ownerId == john
    for owner, name, public, code in (
        (jane, "DINING", False, "tag-public-taken"),
        (john, "dining", True, "tag-public-taken"),
        (jane, "dining", True, "tag-public-taken"),
    ):
        with pytest.raises(Problem) as e:
            tags.make(s, owner, name, public=public)
        assert (e.value.status, e.value.code) == (409, code)
    tags.make(s, jane, "work")
    with pytest.raises(Problem) as e:
        tags.make(s, jane, " Work ")
    assert (e.value.code, e.value.detail) == ("tag-taken", msg.text("tag-taken", {"name": "work"}))
    assert tags.make(s, john, "work").ownerId == john, "John's own private work"


def test_a_new_tags_color_is_the_count_of_tags_its_maker_sees_modulo_the_palette(world):
    """S2.6.1.5.1: in turn, the count of tags its maker sees then (their private tags and the
    household's public ones), modulo the palette's twelve, as its key (S12.8.1); another's
    private tags and deleted ones count for nothing."""
    s, jane, john, _, _ = world
    assert tags.make(s, jane, "a").color == "c1"
    assert tags.make(s, john, "b").color == "c1", "Jane's private tag is not John's to see"
    assert tags.make(s, john, "c", public=True).color == "c2"
    assert tags.make(s, jane, "d").color == "c3", "her a and John's public c"
    tags.make(s, jane, "gone").mark_deleted(jane)
    s.flush()
    assert tags.make(s, jane, "e").color == "c4"
    for n in "fghijklm":
        tags.make(s, jane, n)
    assert tags.make(s, jane, "n").color == "c1", "twelve seen: round again"
    assert tags.make(s, jane, "o", color="c6").color == "c6"


def test_tags_named_are_taken_only_as_those_the_user_sees_and_refused_at_tag_ids(world):
    """S2.6.1: a user's private tags and the household's public ones; another's private one and
    one deleted are refused, at the field the save sent them in, `tagIds` unless told."""
    s, jane, john, _, _ = world
    work = tags.make(s, jane, "work")
    coffee = tags.make(s, jane, "coffee")
    home = tags.make(s, john, "home", public=True)
    play = tags.make(s, john, "play")
    old = tags.make(s, jane, "old")
    old.mark_deleted(jane)
    s.flush()
    assert tags.usable(s, jane, [coffee.id, work.id, home.id]) == [coffee, work, home]
    for ids in ([work.id, play.id], [old.id]):
        with pytest.raises(Problem) as e:
            tags.usable(s, jane, ids)
        assert (e.value.status, e.value.code, e.value.detail) == (
            422,
            "tag-unknown",
            msg.text("tag-unknown"),
        )
        assert [(x.field, x.code, x.message) for x in e.value.errors] == [
            ("tagIds", "tag-unknown", msg.text("tag-unknown"))
        ]


def test_a_public_tag_on_an_item_is_everyones_and_a_private_one_its_users(world):
    """S2.6.1: a public tag shows with the item to everyone who reads it; set by Jane, it stays
    when John sets his, and comes off when he takes it off. Jane's private one stays hers."""
    s, jane, john, a, _ = world
    home = tags.make(s, john, "home", public=True)
    mine, his = tags.make(s, jane, "mine"), tags.make(s, john, "his")
    tags.set_on(s, "transaction", a, jane, [home.id, mine.id], jane)
    s.flush()
    assert tags.of(s, "transaction", john, [a]) == {a: [home]}
    tags.set_on(s, "transaction", a, john, [home.id, his.id], john)
    s.flush()
    assert tags.of(s, "transaction", jane, [a]) == {a: [home, mine]}
    tags.set_on(s, "transaction", a, john, [his.id], john)
    s.flush()
    assert tags.of(s, "transaction", jane, [a]) == {a: [mine]}
    assert tags.of(s, "transaction", john, [a]) == {a: [his]}


@pytest.mark.parametrize("kind", ["transaction", "document", "rule"])
def test_a_private_tag_made_public_keeps_its_color_and_what_carries_it(world, kind):
    """S2.6.1.1, S2.6.1.5.2: made public, the tag is the household's, with its color, on what
    it was on."""
    s, jane, john, a, _ = world
    item = _item(s, kind, jane, a)
    work = tags.make(s, jane, "work", color="c7")
    tags.add_on(s, kind, item, work.id)
    s.flush()
    assert tags.made_public(s, work, jane) is work
    s.flush()
    assert (work.public, work.color, work.deleted) == (True, "c7", False)
    assert tags.of(s, kind, john, [item]) == {item: [work]}


@pytest.mark.parametrize("kind", ["transaction", "document", "rule"])
def test_a_private_tag_made_public_where_one_has_its_name_moves_into_it(world, kind):
    """S2.6.1.1: every transaction, document and rule it is on takes the public tag instead, its
    color too, and the private one goes; one already carrying both keeps the one."""
    s, jane, john, a, b = world
    one, two = _item(s, kind, jane, a), _item(s, kind, jane, b)
    dining = tags.make(s, jane, "dining", color="c3")
    public = tags.make(s, john, "dining", public=True, color="c6")
    for item in (one, two):
        tags.add_on(s, kind, item, dining.id)
    tags.add_on(s, kind, two, public.id)
    s.flush()
    assert tags.made_public(s, dining, jane) is public
    s.flush()
    assert dining.deleted and dining.deletedById == jane and not dining.public
    assert tags.of(s, kind, jane, [one, two]) == {one: [public], two: [public]}
    assert public.color == "c6"


def _item(s, kind: str, owner: str, txn: str) -> str:
    """An item of a kind to carry tags: the transaction itself, or a document or a rule of the
    owner's."""
    if kind == "transaction":
        return txn
    from moolakata import ids
    from moolakata.store.entities.accounts import Rule
    from moolakata.store.entities.documents import Document

    if kind == "rule":
        r = Rule(id=ids.new_id("Rule"), ownerId=owner, position=0, payeeMatch=txn)
    else:
        r = Document(
            id=ids.new_id("Docmt"),
            ownerId=owner,
            fileName="r.jpg",
            mediaType="image/jpeg",
            size=1,
            sha256="0" * 64,
            fileId="f" * 26,
        )
    s.add(r)
    s.flush()
    return r.id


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


def test_a_tag_its_reader_does_not_see_is_not_found(world):
    """A tag read for a user who sees none by that id answers 404, never another's."""
    from moolakata.ui import tags as tags_ui

    s, jane, john, *_ = world
    theirs = tags.make(s, john, "Johns own")
    with pytest.raises(Problem) as e:
        tags_ui._one(s, jane, theirs.id)
    assert e.value.status == 404
