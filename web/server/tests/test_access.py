"""The access views (docs/schema.md §7): every table declared, every view made, its queries
searched by index, and, while the Python rules remain, the views agreeing with them for every
user and record of a household built to reach every rule."""

import hashlib
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from moolakata import access, clock, ids
from moolakata import words as msg
from moolakata.app import Server
from moolakata.config import Config
from moolakata.ids import SYSTEM
from moolakata.keys import master
from moolakata.store import access_views
from moolakata.store.maintenance import open_store
from moolakata.store.tables import metadata

# ---- The household ----


@pytest.fixture(scope="module")
def household(tmp_path_factory):
    """The dev seed (admin, jane, john, the Household group, a linked server), and what it
    doesn't reach: an inactive user, a member of an active and of an inactive group, a filer
    who hasn't accepted, a gift plan for john given in by a group he is in, a document kept with a
    gift and
    with transactions on both sides of a share, and a linked server's user with and without
    *Include receipts*."""
    from moolakata.dev import seed
    from moolakata.store.repos.ledger import ensure_categories

    tmp = tmp_path_factory.mktemp("access")
    config = Config(
        name="test",
        mode="proxy",
        data_dir=tmp / "data",
        backup_dir=tmp / "backups",
        socket_path=tmp / "run" / "sock",
    )
    key = b"\x07" * 16
    master.create_keyring(config, key)
    store = open_store(config, key)
    srv = Server(config=config, store=store, ready=True)
    with srv.db.tx(unscoped="test") as s:
        ensure_categories(s)
    seed.seed(srv)
    with srv.db.tx(unscoped="test") as s:
        names = edge_cases(s)
    yield srv, names
    store.db.dispose()


def edge_cases(s) -> dict[str, str]:
    from moolakata.links.manage import apply_directory
    from moolakata.people import make as make_person
    from moolakata.sharing import new_share
    from moolakata.store.entities.accounts import (
        Account,
        Reimbursement,
        Transaction,
        TransferMatch,
        WashSale,
    )
    from moolakata.store.entities.budgets import Budget
    from moolakata.store.entities.documents import Document, DocumentLink
    from moolakata.store.entities.education import (
        Gift,
        GiftPerson,
        GiftPlan,
        GiftPlanGiver,
        GiftPlanGroup,
        GiftPlanReceiver,
    )
    from moolakata.store.entities.links import Link
    from moolakata.store.entities.sharing import SHARE_ENTITIES
    from moolakata.store.entities.taxes import TaxBook, TaxBookFiler
    from moolakata.store.entities.users import Group, User, UserGroup

    now = clock.now()
    users = {u.username: u for u in s.scalars(select(User).where(User.linkId.is_(None)))}
    jane, john = users["jane"], users["john"]

    def user(name: str, active: bool = True) -> User:
        from moolakata.auth import passwords
        from moolakata.dev.seed import PASSWORD

        p = make_person(s, name.title(), "female", SYSTEM)
        u = User(
            id=ids.new_id("User"),
            personId=p.id,
            username=name,
            displayName=name.title(),
            email=f"{name}@doe.example",
            active=active,
            passwordHash=passwords.hash_password(PASSWORD),
        )
        s.add(u)
        s.flush()
        return u

    def group(name: str, active: bool, *members: User) -> Group:
        g = Group(id=ids.new_id("Group"), name=name, active=active)
        s.add(g)
        s.flush()
        for m in members:
            s.add(UserGroup(userId=m.id, groupId=g.id, createdAt=now))
        return g

    def share(kind, item_id, allow, user=None, grp=None, receipts=False):
        s.add(
            new_share(
                kind,
                item_id,
                allow,
                user_id=user.id if user else None,
                group_id=grp.id if grp else None,
                by=jane.id,
                include_receipts=receipts,
            )
        )

    AccountShare = SHARE_ENTITIES["account"]

    def janes(entity, **where):
        q = select(entity).where(entity.ownerId == jane.id, entity.deleted.is_(False))
        for k, v in where.items():
            q = q.where(getattr(entity, k) == v)
        return s.scalars(q.order_by(entity.id)).first()

    accounts = list(
        s.scalars(select(Account).where(Account.ownerId == jane.id).order_by(Account.name))
    )
    shared = next(a for a in accounts if a.name == "Everyday checking")
    unshared = next(
        a
        for a in accounts
        if not s.scalars(select(AccountShare).where(AccountShare.targetId == a.id)).first()
        and s.scalars(select(Transaction).where(Transaction.accountId == a.id)).first()
    )

    bart = user("bart", active=False)
    barts = Account(id=ids.new_id("Acct"), ownerId=bart.id, name="Bart's", type="checking")
    s.add(barts)
    share("account", shared.id, "read", user=bart)

    dave = user("dave")
    helpers = group("Helpers", True, dave)
    former = group("Former helpers", False, dave)
    book = janes(TaxBook)
    budget = janes(Budget)
    share("tax-book", book.id, "read", grp=helpers)
    share("budget", budget.id, "write", grp=former)

    erin = user("erin")
    invitation = TaxBookFiler(bookId=book.id, userId=erin.id, createdAt=now)
    s.add(invitation)

    household = s.scalars(select(Group).where(Group.name == "Household")).one()
    pat = make_person(s, "Pat Roe", "female", SYSTEM)

    def gift_plan(receiver):
        # Jane and the Household group give in it (S7.7.5).
        gp = GiftPlan(id=ids.new_id("GfPln"), occasion="birthday")
        s.add(gp)
        s.flush()
        s.add(GiftPlanReceiver(planId=gp.id, personId=receiver, createdAt=now))
        s.add(GiftPlanGiver(planId=gp.id, userId=jane.id, createdAt=now))
        s.add(GiftPlanGroup(planId=gp.id, groupId=household.id, createdAt=now))
        return gp

    plan = gift_plan(john.personId)
    pats_plan = gift_plan(pat.id)
    surprise = Gift(id=ids.new_id("Gift"), ownerId=jane.id, description="A watch")
    s.add(surprise)
    s.flush()
    s.add(GiftPerson(giftId=surprise.id, personId=john.personId, createdAt=now))

    def txn(account):
        return s.scalars(
            select(Transaction)
            .where(Transaction.accountId == account.id, Transaction.deleted.is_(False))
            .order_by(Transaction.id)
        ).first()

    document = Document(
        id=ids.new_id("Docmt"),
        ownerId=jane.id,
        fileName="jeweler.pdf",
        mediaType="application/pdf",
        size=1,
        sha256=hashlib.sha256(b"x").hexdigest(),
        fileId="0" * 32,
    )
    s.add(document)
    s.flush()
    links = {}
    for name, kind, item in (
        ("shared link", "transaction", txn(shared).id),
        ("unshared link", "transaction", txn(unshared).id),
        ("gift link", "gift", surprise.id),
    ):
        ln = DocumentLink(documentId=document.id, kind=kind, itemId=item, linkedById=jane.id)
        s.add(ln)
        links[name] = ln.id

    # The rows joining two transactions, one on each side of the share (1e).
    # A trade in an account of hers no one else reads, as a wash sale's sale and a transfer's
    # side are; and the joint account's first transaction.
    shared_ids = set(s.scalars(select(AccountShare.targetId)))
    unshared_ids = [a.id for a in accounts if a.id not in shared_ids]
    mine = s.scalars(
        select(Transaction)
        .where(
            Transaction.accountId.in_(unshared_ids),
            Transaction.instrumentId.is_not(None),
            Transaction.quantity.is_not(None),
            Transaction.deleted.is_(False),
        )
        .order_by(Transaction.id)
    ).first()
    ours = txn(shared)
    reimbursement = Reimbursement(
        createdById=SYSTEM,
        id=ids.new_id("Rmbrs"),
        spendingId=mine.id,
        paybackId=ours.id,
        amount=Decimal("1.00"),
    )
    match = TransferMatch(id=ids.new_id("XfrMt"), ownerId=jane.id, outId=mine.id, inId=ours.id)
    wash = WashSale(
        id=ids.new_id("WashS"),
        ownerId=jane.id,
        saleId=mine.id,
        replacementId=ours.id,
        quantity=Decimal(1),
        disallowed=Decimal("1.00"),
        heldFrom=mine.date,
        createdAt=now,
    )
    s.add_all([reimbursement, match, wash])

    link = s.scalars(select(Link).order_by(Link.id)).first()
    apply_directory(
        s,
        link,
        {
            "users": [
                {"id": "r-jeremy", "username": "jeremy", "displayName": "Jeremy", "sex": "male"},
                {"id": "r-ann", "username": "ann", "displayName": "Ann", "sex": "female"},
            ]
        },
    )
    remote = {u.remoteId: u for u in s.scalars(select(User).where(User.linkId == link.id))}
    share("account", shared.id, "read", user=remote["r-jeremy"])
    share("account", shared.id, "read", user=remote["r-ann"], receipts=True)
    s.flush()
    admin = s.scalars(select(User).where(User.username == "admin")).one()
    # S2.6.1: a private tag is its user's; a public one every user's to read.
    from moolakata import tags

    private_tag = tags.make(s, jane.id, "jane's own")
    public_tag = tags.make(s, jane.id, "household", public=True)
    return {
        **links,
        "private tag": private_tag.id,
        "public tag": public_tag.id,
        "shared": shared.id,
        "barts": barts.id,
        "erins invitation": invitation.id,
        "reimbursement": reimbursement.id,
        "match": match.id,
        "wash": wash.id,
        "johns person": john.personId,
        "admin": admin.id,
        "former": former.id,
        "bart": bart.id,
        "dave": dave.id,
        "erin": erin.id,
        "jeremy": remote["r-jeremy"].id,
        "ann": remote["r-ann"].id,
        "document": document.id,
        "gift": surprise.id,
        "plan": plan.id,
        "pats plan": pats_plan.id,
        "book": book.id,
        "budget": budget.id,
        "unshared": unshared.id,
        "jane": jane.id,
        "john": john.id,
    }


def rows(s, table: str) -> dict[tuple[str, str], tuple[int, int, int, int]]:
    """Each row's four permissions (`mine` is checked by its own tests)."""
    return {
        (r[0], r[1]): tuple(int(x) for x in r[2:])
        for r in s.execute(
            text(
                f'SELECT "targetId", "userId", writable, deletable, shareable, configurable '
                f'FROM "{access_views.access_name(table)}"'
            )
        )
    }


# ---- Declarations and views ----


def test_every_view_has_one_row_per_record_and_user(household):
    srv, _ = household
    with srv.db.read(unscoped="test") as s:
        for t in metadata.sorted_tables:
            if not access_views.has_view(t):
                continue
            name = access_views.access_name(t.name)
            dup = s.execute(
                text(
                    f'SELECT count(*) FROM (SELECT 1 FROM "{name}" '
                    'GROUP BY "targetId", "userId" HAVING count(*) > 1)'
                )
            ).scalar()
            assert dup == 0, name
            broken = s.execute(
                text(
                    f'SELECT count(*) FROM "{name}" WHERE '
                    "(deletable OR shareable OR configurable) AND NOT writable"
                )
            ).scalar()
            assert broken == 0, f"{name}: a permission without writable"


def test_a_child_is_searched_by_its_index_never_scanned(household):
    """Joined as a caller joins it, a child's view adds no scan of the child table to a query
    by its id or its parent's key."""
    srv, _ = household

    def scans(s, t, sql):
        plan = [r[3] for r in s.execute(text("EXPLAIN QUERY PLAN " + sql), {"x": "x", "u": "u"})]
        return [p for p in plan if p in ("SCAN c", f"SCAN {t.name}")], plan

    with srv.db.read(unscoped="test") as s:
        for t in metadata.sorted_tables:
            how = access_views.seen(t)
            if how.how != "child":
                continue
            name = access_views.access_name(t.name)
            for where in ("c.id = :x", f'c."{how.key}" = :x'):
                bare = f'SELECT c.id FROM "{t.name}" AS c WHERE {where}'
                joined = (
                    f'{bare} AND EXISTS (SELECT 1 FROM "{name}" AS a '
                    'WHERE a."targetId" = c.id AND a."userId" = :u)'
                )
                before, _ = scans(s, t, bare)
                after, plan = scans(s, t, joined)
                assert len(after) <= len(before), f"{t.name} ({where}): {plan}"


# ---- Who holds what, written out ----

R, W, D, S, C = "read", "writable", "deletable", "shareable", "configurable"
EVERY = (W, D, S, C)

# (table, record, user, what they hold: None when they don't read it).
HOLDS = [
    ("Account", "unshared", "jane", EVERY),
    ("Account", "unshared", "john", None),
    ("Account", "shared", "john", (R,)),  # through the Household group
    ("Account", "shared", "bart", None),  # inactive
    ("Account", "shared", "jeremy", (R,)),  # a linked server's user reads, never more
    ("Account", "barts", "bart", None),  # an inactive user holds nothing, not even theirs
    ("TaxBook", "book", "jane", EVERY),
    ("TaxBook", "book", "dave", (R,)),  # an active group's share
    ("TaxBook", "book", "erin", None),  # a filer who hasn't accepted
    ("TaxBookFiler", "erins invitation", "erin", (W,)),  # answered before accepting
    ("Budget", "budget", "dave", None),  # an inactive group's share gives nothing
    ("GiftPlan", "plan", "john", None),  # never shown to its receiver (S7.8.5)
    ("GiftPlan", "plan", "jane", (W, D)),
    ("GiftPlan", "pats plan", "john", (W, D)),  # a giver through the group
    ("Gift", "gift", "jane", (W, D)),
    ("Gift", "gift", "john", None),  # the person it is for
    ("Document", "document", "jane", (W, D, S)),  # its owner shares it (S9.6)
    ("Document", "document", "john", (R,)),  # through the shared account
    ("Document", "document", "jeremy", None),  # without Include receipts
    ("Document", "document", "ann", (R,)),  # with it
    ("Tag", "private tag", "jane", (W, D)),  # her own
    ("Tag", "private tag", "john", None),
    ("Tag", "private tag", "admin", None),  # an admin holds no one's private tag
    ("Tag", "private tag", "jeremy", None),  # never crosses a link
    ("Tag", "public tag", "jane", (W, D)),  # its maker
    ("Tag", "public tag", "admin", (W, D)),
    ("Tag", "public tag", "john", (R,)),
    ("Tag", "public tag", "jeremy", (R,)),  # a linked server's user reads it with its carrier
    ("Tag", "public tag", "bart", None),  # inactive
    ("DocumentLink", "shared link", "john", (R,)),
    ("DocumentLink", "unshared link", "john", None),  # never the other account's
    ("DocumentLink", "gift link", "john", None),
    ("DocumentLink", "unshared link", "jane", (W, D)),
    ("Reimbursement", "reimbursement", "jane", (W, D)),
    ("Reimbursement", "reimbursement", "john", (R,)),  # from the side he reads
    ("TransferMatch", "match", "jane", (W, D)),
    ("TransferMatch", "match", "john", None),  # its owner's alone
    ("WashSale", "wash", "jane", (R,)),  # a cache: read with its sale, never changed
    ("WashSale", "wash", "john", None),
    ("Person", "johns person", "erin", (R,)),  # every local user, as he is not private
    ("Person", "johns person", "john", EVERY),
    ("Person", "johns person", "admin", EVERY),  # admins hold every person
    ("User", "bart", "admin", (W, D)),  # admins read inactive users too
    ("User", "bart", "john", None),
    ("User", "jeremy", "jeremy", (R,)),  # one's own row; changed only by a local user
    ("Group", "former", "dave", None),  # an inactive group
    ("Group", "former", "admin", (W, D)),
]


def test_who_holds_what(household):
    """Every rule, on a household built to reach each one."""
    srv, n = household
    wrong = []
    with srv.db.read(unscoped="test") as s:
        for table, record, user, want in HOLDS:
            row = rows(s, table).get((n[record], n[user]))
            got = (
                None
                if row is None
                else (R, *(p for p, x in zip((W, D, S, C), row, strict=True) if x))
            )
            expected = None if want is None else tuple(dict.fromkeys((R, *want)))
            if got != expected:
                wrong.append((table, record, user, expected, got))
    assert not wrong, wrong


# (table, record, user, whether it is theirs).
MINE = [
    ("Account", "unshared", "jane", 1),
    ("Account", "shared", "john", 0),  # shared with him
    ("TaxBook", "book", "jane", 1),
    ("TaxBook", "book", "dave", 0),
    ("TaxBookFiler", "erins invitation", "erin", 1),
    ("Gift", "gift", "jane", 1),
    ("Document", "document", "jane", 1),
    ("Document", "document", "john", 0),
    ("Tag", "public tag", "jane", 1),  # its maker's
    ("Tag", "public tag", "admin", 0),
    ("Reimbursement", "reimbursement", "jane", 1),  # both sides hers
    ("Reimbursement", "reimbursement", "john", 0),
    ("TransferMatch", "match", "jane", 1),
    ("WashSale", "wash", "jane", 1),  # its sale's
    ("Person", "johns person", "john", 1),  # his own person
    ("Person", "johns person", "admin", 0),  # an admin holds everyone, theirs or not
    ("Person", "johns person", "erin", 0),
    ("User", "jeremy", "jeremy", 1),
    ("User", "bart", "admin", 0),
]


def mine_rows(s, table: str) -> dict[tuple[str, str], int]:
    return {
        (r[0], r[1]): int(r[2])
        for r in s.execute(
            text(f'SELECT "targetId", "userId", mine FROM "{access_views.access_name(table)}"')
        )
    }


def test_whose_it_is(household):
    srv, n = household
    with srv.db.read(unscoped="test") as s:
        wrong = [
            (table, record, user, want, got)
            for table, record, user, want in MINE
            if (got := mine_rows(s, table).get((n[record], n[user]))) != want
        ]
    assert not wrong, wrong


# Tables whose `ownerId` isn't the whole of whose they are: a tax book's accepted filers, the
# person a user is, the actor of an activity entry.
OWNED_OTHERWISE = {"TaxBook", "Person", "Activity"}


def test_mine_is_the_owners_row_and_a_childs_its_parents(household):
    """`mine` is a fact of the row: the owner's row and no other for a record
    with an owner; for a child, its parent's; never a grantee's row of a share."""
    srv, _ = household
    with srv.db.read(unscoped="test") as s:
        for t in metadata.sorted_tables:
            how = access_views.seen(t)
            if not access_views.has_view(t):
                continue
            view = access_views.access_name(t.name)
            if "ownerId" in t.c and t.name not in OWNED_OTHERWISE:
                off = s.execute(
                    text(
                        f'SELECT count(*) FROM "{view}" AS a JOIN "{t.name}" AS t '
                        'ON t.id = a."targetId" WHERE a.mine != (a."userId" IS t."ownerId")'
                    )
                ).scalar()
                assert off == 0, f"{view}: mine is not the owner's row"
            if how.how in ("child", "share"):
                fk = next(f for f in t.foreign_keys if f.parent.name == how.key)
                parent = access_views.access_name(fk.column.table.name)
                holder = "AND a.shareable" if how.how == "share" else ""
                off = s.execute(
                    text(
                        f'SELECT count(*) FROM "{view}" AS c JOIN "{t.name}" AS t '
                        f'ON t.id = c."targetId" LEFT JOIN "{parent}" AS a '
                        f'ON a."targetId" = t."{how.key}" AND a."userId" = c."userId" {holder} '
                        "WHERE c.mine != coalesce(a.mine, 0)"
                    )
                ).scalar()
                assert off == 0, f"{view}: mine is not its parent's"


# ---- Who may make a record ----


def _parent_rules(table):
    """Each rule of a kind's creation that names a parent: (key, parent table, fields that
    pick it, permission)."""
    from moolakata.store.tables._base import AllOf, ByKind, Via, creates_of

    rule = creates_of(table)
    for r in rule.rules if isinstance(rule, AllOf) else (rule,):
        if isinstance(r, Via):
            fk = next(f for f in table.foreign_keys if f.parent.name == r.key)
            yield r.key, fk.column.table, {}, r.permission
        elif isinstance(r, ByKind):
            for kind, name in r.tables:
                parent = next(t for t in metadata.sorted_tables if t.name == name)
                yield r.key, parent, {r.kind: kind}, r.permission


# What the household holds no record to try with: (kind's prefix, key, parent, status).
UNTRIED = {
    # Every budget a user reads they may change (the Household group's share is at Write).
    ("BdgLn", "budgetId", "Budget", 403),
    ("BdgMv", "budgetId", "Budget", 403),
    # A gift plan read without changing it is a linked reader's, who never saves here
    # (S7.8.5); a 529's qualified expenses: none in the household.
    ("GfBdg", "planId", "GiftPlan", 403),
    # Every donation others read is in a giving plan shared with them to write (S10.3.2).
    ("DcLnk", "itemId", "Donation", 403),
    ("DcLnk", "itemId", "QualifiedExpense", 403),
    ("DcLnk", "itemId", "QualifiedExpense", 404),
}

TRIERS = ("john", "dave", "erin", "jane")


def _candidate(s, n, sql: str) -> tuple[str, str] | None:
    """The first record and user, among the household's, the query finds."""
    for who in TRIERS:
        row = s.execute(text(sql), {"u": n[who]}).first()
        if row is not None:
            return row[0], n[who]
    return None


def test_each_kind_is_made_only_with_what_its_parent_must_hold(household):
    """For every kind the save takes whose rule names a parent: one the user can't read
    answers 404, one they read without the permission 403, before the kind's own code. The
    403 names the key and why (a reader: `share-read-only`), never the session's
    `write-refused` from the flush."""
    from types import SimpleNamespace

    from sqlalchemy import inspect

    from moolakata import contract
    from moolakata.errors import Problem
    from moolakata.ui import save

    contract.openapi_document()  # every kind registered
    srv, n = household
    tried, untried = 0, set()
    for prefix, kind in sorted(save.KINDS.items()):
        table = inspect(kind.entity).local_table
        for key, parent, pick, permission in _parent_rules(table):
            view = access_views.access_name(parent.name)
            queries = {
                404: f'SELECT t.id FROM "{parent.name}" AS t WHERE NOT EXISTS (SELECT 1 FROM '
                f'"{view}" AS a WHERE a."targetId" = t.id AND a."userId" = :u) ORDER BY t.id',
                403: f'SELECT "targetId" FROM "{view}" WHERE "userId" = :u AND NOT "{permission}" '
                'ORDER BY "targetId"',
            }
            for status, sql in queries.items():
                with srv.db.read(unscoped="test: a record to try") as s:
                    found = _candidate(s, n, sql)
                if found is None:
                    untried.add((prefix, key, parent.name, status))
                    continue
                item, user = found
                with srv.db.read(user=user) as s:
                    ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=user, admin=False))
                    with pytest.raises(Problem) as e:
                        save.may_create(ctx, kind, {**pick, key: item})
                assert e.value.status == status, (prefix, key, parent.name, status)
                if status == 403:
                    assert e.value.code != "write-refused", (prefix, key)
                    assert [x.field for x in e.value.errors] == [key], (prefix, key)
                tried += 1
    assert tried > 60
    assert untried == UNTRIED


# ---- Scoped sessions ----


def test_a_users_session_reads_only_what_their_views_give(household):
    """Lists, a get, a joined table and an alias are all scoped; the same statement, cached,
    gives each user their own; the server's session reads everything."""
    from sqlalchemy.orm import aliased

    from moolakata.store.entities.accounts import Account, Transaction

    srv, n = household

    def ids_of(user=None, unscoped=None):
        with srv.db.read(user=user, unscoped=unscoped) as s:
            accounts = set(s.scalars(select(Account.id)))
            joined = set(
                s.scalars(select(Transaction.id).join(Account, Account.id == Transaction.accountId))
            )
            a = aliased(Account)
            aliased_ids = set(s.scalars(select(a.id)))
            got = s.get(Account, n["unshared"])
            return accounts, joined, aliased_ids, got

    every, all_txns, _, unshared = ids_of(unscoped="test: every account")
    assert unshared is not None
    for user in ("jane", "john", "jeremy", "bart"):
        with srv.db.read(unscoped="test: the view") as s:
            view = rows(s, "Account")
            txns = rows(s, "Transaction")
        accounts, joined, aliased_ids, got = ids_of(user=n[user])
        assert accounts == {k[0] for k in view if k[1] == n[user]}, user
        assert aliased_ids == accounts, user
        assert joined == {k[0] for k in txns if k[1] == n[user]} & all_txns, user
        assert (got is not None) == ((n["unshared"], n[user]) in view), user
    assert accounts < every


def test_need_answers_404_unread_and_403_without_the_permission(household):
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Account

    srv, n = household
    with srv.db.read(user=n["john"]) as s:
        shared = s.scalars(select(Account).where(Account.name == "Everyday checking")).one()
        got, p = access.need(s, Account, shared.id, n["john"])
        assert got.id == shared.id and p == access.READ
        with pytest.raises(ValueError):  # nothing is allowed by `mine`: it is no permission
            access.need(s, Account, shared.id, n["john"], "mine")
        with pytest.raises(Problem) as e:
            access.need(s, Account, shared.id, n["john"], "writable", "account")
        assert e.value.status == 403
        with pytest.raises(Problem) as e:
            access.need(s, Account, n["unshared"], n["john"])
        assert e.value.status == 404
        listed = access.listing(s, Account, n["john"], sorting="default")
        assert {a.id for a, _ in listed} == {k[0] for k in rows(s, "Account") if k[1] == n["john"]}
    with srv.db.read(unscoped="test: holders") as s:
        held = access.holders_of(s, Account, shared.id)
        assert held[n["jane"]] == access.OWNER and n["john"] in held


# ---- The write check at flush ----


def test_a_users_session_writes_only_what_their_views_allow(household):
    """Past the routes: a change needs writable, a setting configurable, a delete deletable,
    a new record writable on itself; each refusal undoes the whole transaction."""
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Account, Transaction

    srv, n = household

    def first(s, name):
        a = s.scalars(select(Account).where(Account.name == name)).one()
        t = s.scalars(
            select(Transaction).where(Transaction.accountId == a.id).order_by(Transaction.id)
        ).first()
        return a, t

    def refused(change):
        with pytest.raises(Problem) as e, srv.db.tx(user=n["john"]) as s:
            change(s)
        assert e.value.status == 403 and e.value.code == "write-refused"

    # Everyday checking: read through the Household group; Emergency savings: write.
    refused(lambda s: setattr(first(s, "Everyday checking")[1], "memo", "mine now"))
    refused(lambda s: setattr(first(s, "Emergency savings")[0], "name", "renamed"))
    refused(lambda s: first(s, "Emergency savings")[0].mark_deleted(n["john"]))

    def add_to_read_only(s):
        a, t = first(s, "Everyday checking")
        s.add(Transaction(createdById=SYSTEM,
                          id=ids.new_id("Txn"), accountId=a.id, date=t.date, kind=t.kind,
                          amount=t.amount))  # fmt: skip

    refused(add_to_read_only)
    with srv.db.tx(user=n["john"]) as s:
        _, t = first(s, "Emergency savings")
        was, t.memo = t.memo, "allowed"
    with srv.db.tx(user=n["john"]) as s:
        first(s, "Emergency savings")[1].memo = was


def _defined_at_once(name: str, n: int = 16) -> tuple[list, list]:
    """`n` threads asking at the same moment for a view's table first defined then: what
    each got, and what any raised."""
    import threading

    from sqlalchemy import Column, MetaData, Text

    from moolakata.store import views

    metadata, start = MetaData(), threading.Barrier(n)
    got, failed = [], []

    def ask():
        start.wait()
        try:
            got.append(views.define_once(metadata, name, Column("id", Text)))
        except Exception as e:
            failed.append(e)

    threads = [threading.Thread(target=ask) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return got, failed


def test_a_views_table_is_defined_once_by_requests_asking_at_once():
    """Issue #34: two requests that first needed a view's table at once each defined it, and
    SQLAlchemy refused the second ("already defined"), a 500. They now wait on one another
    and share the one definition."""
    for round_ in range(20):
        got, failed = _defined_at_once(f"Probe{round_}")
        assert failed == [] and len({id(t) for t in got}) == 1


# ---- The refusals and the listing, as a caller gets them ----


def test_a_record_not_read_answers_not_found_never_whether_it_exists(household):
    """A record the user can't read answers the one 404 every missing record answers."""
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Account

    srv, n = household
    with srv.db.read(user=n["john"]) as s, pytest.raises(Problem) as e:
        access.account(s, n["john"], n["unshared"])
    assert (e.value.status, e.value.code, e.value.detail) == (
        404,
        "resource-not-found",
        msg.text("resource-not-found"),
    )
    with srv.db.read(unscoped="test: what john is refused") as s, pytest.raises(Problem) as e:
        access.need(s, Account, n["unshared"], n["john"])
    assert (e.value.status, e.value.code, e.value.detail) == (
        404,
        "resource-not-found",
        msg.text("resource-not-found"),
    )


def test_a_reader_asking_more_is_told_what_they_may_not_do_naming_the_kind(household):
    """S10.3: a share to read gives reading alone. Writing answers that this kind of record is
    read but not changed; sharing, that only its owner shares it; anything else of the owner's,
    that only the kind's owner does it. The kind is the caller's word, else the entity's."""
    from moolakata.errors import Problem
    from moolakata.store.entities.accounts import Account
    from moolakata.store.entities.budgets import Budget
    from moolakata.store.entities.sharing import Portfolio

    srv, n = household

    def refused(ask) -> tuple[int, str, str]:
        with pytest.raises(Problem) as e:
            ask()
        return e.value.status, e.value.code, e.value.detail

    with srv.db.read(user=n["john"]) as s:
        retirement = s.scalars(select(Portfolio).where(Portfolio.name == "Retirement")).one()
        checking = s.scalars(select(Account).where(Account.name == "Everyday checking")).one()
        budget = s.get(Budget, n["budget"])
        assert access.perms(s, Portfolio, retirement.id, n["john"]) == access.READ
        assert not access.perms(s, Budget, budget.id, n["john"]).configurable
        assert refused(lambda: access.portfolio(s, n["john"], retirement.id, "write")) == (
            403,
            "share-read-only",
            msg.text("share-read-only", {"what": "portfolio"}),
        )
        assert refused(lambda: access.portfolio(s, n["john"], retirement.id, "shareable")) == (
            403,
            "sharing-owner-only",
            msg.text("sharing-owner-only"),
        )
        assert refused(lambda: access.budget(s, n["john"], budget.id, "configurable")) == (
            403,
            "record-owner-only",
            msg.text("record-owner-only", {"what": "budget"}),
        )
        assert refused(lambda: access.need(s, Account, checking.id, n["john"], "writable")) == (
            403,
            "share-read-only",
            msg.text("share-read-only", {"what": "account"}),
        )


def _both_row_orders(s, read):
    """What `read` gives with SQLite returning unordered rows first as it would, then reversed
    (PRAGMA reverse_unordered_selects): an order the code doesn't state shows as a difference."""
    got = []
    try:
        for reverse in (0, 1):
            s.execute(text(f"PRAGMA reverse_unordered_selects = {reverse}"))
            got.append(read())
    finally:
        s.execute(text("PRAGMA reverse_unordered_selects = 0"))
    return got


def test_the_accounts_a_user_reads_are_listed_by_name(household):
    srv, n = household
    with srv.db.read(user=n["jane"]) as s:
        orders = _both_row_orders(s, lambda: [a.name for a, _ in access.accounts(s, n["jane"])])
    assert len(orders[0]) > 2
    assert orders == [sorted(orders[0])] * 2
