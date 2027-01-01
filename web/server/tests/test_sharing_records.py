"""The records sharing reads and writes (S10.3 to S10.5, S5.1): an item and its kind's share
table found or not found, a grant made outside the save, an item's live grants, a portfolio's
live accounts, a removed receiver's tags, and the shares a link takes with it when it ends."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, make, saved, tag
from edits import share as shared
from sqlalchemy import select
from test_accounts import add, new_account

from moolakata import clock, ids, people, sharing
from moolakata.errors import Problem
from moolakata.ids import SYSTEM
from moolakata.store.entities.accounts import Account, Tag, TransactionTag
from moolakata.store.entities.links import Link
from moolakata.store.entities.sharing import SHARE_ENTITIES
from moolakata.store.entities.users import User

T1 = dt.datetime(2026, 9, 1, 9, 0, tzinfo=dt.UTC)
T2 = dt.datetime(2026, 9, 2, 17, 30, tzinfo=dt.UTC)


def people_of(server, *names):
    users = {n: make_user(server, n) for n in names}
    return users, {n: sign_in(server, n) for n in names}


def grant(c, kind, item_id, users):
    r = shared(c, kind, item_id, users=users)
    assert r.status_code == 200, r.text


def not_found(call):
    with pytest.raises(Problem) as e:
        call()
    return (e.value.status, e.value.code, e.value.detail)


GONE = (404, "resource-not-found", "Not found")


def test_an_unknown_kind_or_a_missing_or_deleted_item_is_not_found(server):
    """S13.8.3: a kind nothing is shared as, an item that isn't there and one deleted are each
    the same 404 "Not found", so none tells them apart."""
    _, c = people_of(server, "jane")
    a = new_account(c["jane"])
    with server.db.tx(unscoped="test") as s:
        assert sharing.share_entity("account") is SHARE_ENTITIES["account"]
        assert not_found(lambda: sharing.share_entity("vault")) == GONE
        assert sharing.item(s, "account", a["id"]).id == a["id"]
        assert not_found(lambda: sharing.item(s, "vault", a["id"])) == GONE
        assert not_found(lambda: sharing.item(s, "account", ids.new_id("Acct"))) == GONE
        s.get(Account, a["id"]).mark_deleted(SYSTEM)
        s.flush()
        assert not_found(lambda: sharing.item(s, "account", a["id"])) == GONE


def test_a_share_made_outside_the_save_names_who_made_it_and_its_receipts_only_when_asked():
    """S10.4, S10.3: a grant a seed makes is in its kind's table, names who made it (the audit
    trail) and carries Include receipts only when asked to."""
    admin = "User_a"
    plain = sharing.new_share("budget", "Bdgt_x", "read", user_id=admin, by=admin)
    receipts = sharing.new_share("account", "Acct_x", "write", group_id="Group_x", by=admin,
                                 include_receipts=True)  # fmt: skip
    assert type(plain) is SHARE_ENTITIES["budget"]
    assert (plain.targetId, sharing.allow_of(plain), plain.userId, plain.groupId) == (
        "Bdgt_x", "read", admin, None)  # fmt: skip
    assert (plain.createdById, plain.includeReceipts) == (admin, False)
    assert (receipts.groupId, sharing.allow_of(receipts), receipts.createdById) == (
        "Group_x", "write", admin)  # fmt: skip
    assert receipts.includeReceipts is True


def test_an_items_grants_are_its_live_shares(server):
    """S10.4: the Share dialog reads an item's grants; one taken away (None) is gone from them."""
    u, c = people_of(server, "jane", "john", "bart")
    a = new_account(c["jane"])
    grant(c["jane"], "account", a["id"], {u["john"].id: "read", u["bart"].id: "write"})
    grant(c["jane"], "account", a["id"], {u["john"].id: "read", u["bart"].id: "none"})
    with server.db.tx(unscoped="test") as s:
        got = sharing.grants(s, "account", a["id"])
        assert [(g.userId, sharing.allow_of(g)) for g in got] == [(u["john"].id, "read")]


def test_a_portfolios_accounts_are_its_live_members_by_name_in_any_row_order(server):
    """S5.1: a portfolio's accounts are those it holds now, by name; one taken out of it, one
    deleted and another portfolio's are not among them, whichever order the database gives
    the rows in (SQLite's `reverse_unordered_selects` turns it round)."""
    _, c = people_of(server, "jane")
    names = ("Zeta", "Alpha", "Mid", "Gone", "Other")
    zeta, alpha, mid, gone, other = (new_account(c["jane"], name=n) for n in names)
    family = [zeta["id"], alpha["id"], mid["id"], gone["id"]]
    p = make(c["jane"], "Portf", name="Family", accountIds=family).json()
    make(c["jane"], "Portf", name="Spare", accountIds=[other["id"], zeta["id"]])
    saved(change(c["jane"], "Portf", p, accountIds=[zeta["id"], alpha["id"], gone["id"]]))
    reads = []
    with server.db.tx(unscoped="test") as s:
        s.get(Account, gone["id"]).mark_deleted(SYSTEM)
        s.flush()
        try:
            for reverse in ("OFF", "ON"):
                s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
                reads.append([a.name for a in sharing.portfolio_accounts(s, p["id"])])
        finally:
            s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = OFF")
    assert reads == [["Alpha", "Zeta"], ["Alpha", "Zeta"]]


def test_a_removed_receivers_own_live_tags_on_the_account_are_deleted_as_theirs(
    server, monkeypatch
):
    """S10.4: taking John's share away deletes his tags on the account's transactions, at
    that moment and as his own; Jane's tag stays, and his tag removed earlier keeps when and
    by whom it was removed."""
    u, c = people_of(server, "jane", "john")
    a = new_account(c["jane"])
    t = add(c["jane"], a["id"], "-5.00", payee="Shop")
    grant(c["jane"], "account", a["id"], {u["john"].id: "write"})
    monkeypatch.setattr(clock, "_fixed", T1)
    old = tag(c["john"], "old")
    t = saved(change(c["john"], "Txn", t, tagIds={"add": [old], "remove": []}))
    t = saved(change(c["john"], "Txn", t, tagIds={"add": [], "remove": [old]}))
    t = saved(change(c["john"], "Txn", t, tagIds={"add": [tag(c["john"], "johns")], "remove": []}))
    saved(change(c["jane"], "Txn", t, tagIds={"add": [tag(c["jane"], "janes")], "remove": []}))
    monkeypatch.setattr(clock, "_fixed", T2)
    grant(c["jane"], "account", a["id"], {u["john"].id: "none"})
    with server.db.tx(unscoped="test") as s:
        rows = s.execute(
            select(Tag.name, TransactionTag.deletedAt, TransactionTag.deletedById)
            .join(Tag, Tag.id == TransactionTag.tagId)
            .where(TransactionTag.transactionId == t["id"])
            .order_by(Tag.name)
        ).all()
    at = {name: (when and when.replace(tzinfo=dt.UTC), by) for name, when, by in rows}
    assert at == {"janes": (None, None), "johns": (T2, u["john"].id), "old": (T1, u["john"].id)}


def _linked(s, link_id, name):
    """A user of the linked server at the other end of `link_id`."""
    user = User(id=ids.new_id("User"), personId=people.make(s, name, "female", owner_id=SYSTEM).id,
                username=name.lower(), displayName=name, linkId=link_id,
                remoteId=name.lower(), alertEmails="none")  # fmt: skip
    s.add(user)
    return user.id


def test_an_ended_links_shares_go_and_only_theirs(server):
    """S10.3.3: when a link ends, every share naming one of its users is deleted (by whoever
    ended it) and counted; shares with local users stay, and a link with no users takes
    none."""
    u, c = people_of(server, "jane", "john")
    with server.db.tx(unscoped="test") as s:
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        empty = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add_all([link, empty])
        s.flush()
        ann, bob = _linked(s, link.id, "Ann"), _linked(s, link.id, "Bob")
    checking, savings = new_account(c["jane"]), new_account(c["jane"], name="Savings")
    grant(c["jane"], "account", checking["id"], {ann: "read", u["john"].id: "read"})
    grant(c["jane"], "account", savings["id"], {bob: "read"})
    with server.db.tx(unscoped="test") as s:
        assert sharing.remove_link_shares(s, empty.id, u["jane"].id) == 0
        assert sharing.remove_link_shares(s, link.id, by=u["jane"].id) == 2
        s.flush()
        left = {(sh.userId, sh.deleted, sh.deletedById) for e in SHARE_ENTITIES.values()
                for sh in s.scalars(select(e).where(e.targetId.in_([checking["id"],
                                                                    savings["id"]])))}  # fmt: skip
    assert left == {(ann, True, u["jane"].id), (bob, True, u["jane"].id),
                    (u["john"].id, False, None)}  # fmt: skip


def test_a_deleted_link_is_not_live_though_its_state_says_active(server):
    """S10.3.3: a grant to a linked server's user needs the link live; a deleted link is not,
    whatever its state says (a row made by hand: the lifecycle ends a link before deleting
    it)."""
    with server.db.tx(unscoped="test") as s:
        live = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        gone = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add_all([live, gone])
        s.flush()
        gone.mark_deleted(SYSTEM)
        s.flush()
        assert sharing.link_live(s, live.id) is True
        assert sharing.link_live(s, gone.id) is False
