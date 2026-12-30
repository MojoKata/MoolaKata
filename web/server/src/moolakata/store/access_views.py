"""The `<Table>Access` views (docs/schema.md §7): who reads each record, and what more they may do.

Every table says how it is seen (`Seen`, in its `info`). A view has one row per record and user
who reads it, and four 0/1 columns: `writable` (changes what it holds), `deletable`,
`shareable` (changes its sharing) and `configurable` (its settings, what it covers, its
secrets). Every permission implies `writable`. A fifth, `mine`, is no permission: it says the
record is the user's own (its owner, a tax book's accepted filer, one's own person), worked out
here once beside the permissions, and nothing is ever allowed by it. Only live records have
rows: the views read the Effective views (§4.2). Roots, children, share tables, per-user tables
and admin data have generated views; the rest are written here by hand, one function each,
citing their requirement.

A few base views hold what every rule uses once: `AccessUser` (the active, live users),
`AccessMember` (live memberships of active groups) and `AccessAdmin` (the admins). A share's
permissions are its access class's (`AccessClass`), read through `_grants`.
"""

from collections.abc import Callable

from sqlalchemy import Boolean, Column, MetaData, Table, Text

from .. import ids
from .tables._base import Seen
from .views import define_once, view_name

PERMISSIONS = ("writable", "deletable", "shareable", "configurable")
# What a view holds of each record and user: the permissions, and whether it is theirs.
COLUMNS = (*PERMISSIONS, "mine")
SUFFIX = "Access"
_views = MetaData()


def access_name(table: str) -> str:
    return f"{table}{SUFFIX}"


def seen(table: Table) -> Seen:
    return table.info["seen"]


def access_table(table: Table) -> Table:
    """The view as a selectable, for Core and ORM joins."""
    return define_once(
        _views,
        access_name(table.name),
        Column("targetId", Text, primary_key=True),
        Column("userId", Text, primary_key=True),
        *(Column(p, Boolean) for p in COLUMNS),
    )


def has_view(table: Table) -> bool:
    return seen(table).how in ("root", "child", "rule", "share", "per-user", "admin")


def _src(table: Table, alias: str) -> tuple[str, str]:
    """FROM and WHERE for a table's live rows: its Effective view, or the table itself when it
    is never soft-deleted."""
    if table.info.get("softDelete"):
        return f'"{view_name(table.name)}" AS {alias}', f'NOT {alias}."effectiveDeleted"'
    return f'"{table.name}" AS {alias}', "1"


def _cols(*values: str) -> str:
    names = ("targetId", "userId", *COLUMNS)
    return ", ".join(f'{v} AS "{n}"' for v, n in zip(values, names, strict=True))


def _collapse(body: str) -> str:
    """One row per record and user, the highest of each permission (and of `mine`) over every
    path."""
    perms = ", ".join(f'max("{p}") AS "{p}"' for p in COLUMNS)
    return f'SELECT "targetId", "userId", {perms} FROM (\n{body}\n) GROUP BY "targetId", "userId"'


def _view(name: str, select: str) -> str:
    return f'CREATE VIEW "{name}" AS\n{select}'


# ---- Generated views ----


def share_name(table: str) -> str:
    """A shareable kind's share table (`AccountShare`)."""
    return f"{table}Share"


def _grants(table: str) -> str:
    """Each user's shares of a kind's items, directly or through an active group (S10.3,
    S10.5), with what the share's access class allows; a linked server's user only ever reads
    (S10.3.3)."""
    shares = f'"{view_name(share_name(table))}"'
    direct = ", ".join(f'c.{p} AND u.local AS "{p}"' for p in PERMISSIONS)
    grouped = ", ".join(f"c.{p}" for p in PERMISSIONS)
    return (
        f'SELECT s."targetId" AS "targetId", s."userId" AS "userId", {direct}\n'
        f'FROM {shares} AS s\nJOIN "AccessClass" AS c ON c.id = s."accessClassId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = s."userId"\nWHERE NOT s."effectiveDeleted"\n'
        "UNION ALL\n"
        f'SELECT s."targetId", m."userId", {grouped}\n'
        f'FROM {shares} AS s\nJOIN "AccessClass" AS c ON c.id = s."accessClassId"\n'
        'JOIN "AccessMember" AS m ON m."groupId" = s."groupId"\nWHERE NOT s."effectiveDeleted"'
    )


def _root(table: Table) -> str:
    """S10.3: the owner holds everything; a share gives what its access class allows."""
    return _collapse(_root_body(table.name))


# What a child holds of its parent's row: its parent's `writable` for changing and deleting it,
# its `configurable`, never `shareable`, and whether the parent is the user's own.
_INHERITED = ("p.writable", "p.writable", "0", "p.configurable", "p.mine")


def _child(table: Table, parent: Table, key: str) -> str:
    """Seen as its parent is; deleting it is a change of the parent (S10.3)."""
    src, live = _src(table, "c")
    return (
        f"SELECT {_cols('c.id', 'p."userId"', *_INHERITED)}"
        f'\nFROM {src}\nJOIN "{access_name(parent.name)}" AS p ON p."targetId" = c."{key}"'
        f"\nWHERE {live}"
    )


def _per_user(table: Table, key: str, configurable: bool) -> str:
    src, live = _src(table, "t")
    cfg = "1" if configurable else "0"
    return (
        f"SELECT {_cols('t.id', f't."{key}"', '1', '1', '0', cfg, '1')}\nFROM {src}\n"
        f'JOIN "AccessUser" AS u ON u."userId" = t."{key}" AND u.local\nWHERE {live}'
    )


def _admin(table: Table) -> str:
    src, live = _src(table, "t")
    return (
        f"SELECT {_cols('t.id', 'a."userId"', '1', '1', '1', '1', '0')}\nFROM {src}\n"
        f'CROSS JOIN "AccessAdmin" AS a\nWHERE {live}'
    )


# ---- Base views ----


def _access_user() -> str:
    """The users who hold anything: live and active (S10.1.7; a linked server's user deactivated
    there is inactive here, S10.3.3), never System, which holds nothing and reads nothing
    (S10.1.10)."""
    return (
        'SELECT u.id AS "userId", u."linkId" IS NULL AS local, u."linkId" AS "linkId", '
        'u."personId" AS "personId"\nFROM "UserEffective" AS u\n'
        f"WHERE NOT u.\"effectiveDeleted\" AND u.active AND u.id != '{ids.SYSTEM}'"
    )


def _access_member() -> str:
    """Live memberships of active, live groups, for active users (S10.5); every local user is
    a member of the built-in Everyone group, by being one (S10.1.8)."""
    return (
        'SELECT m."userId" AS "userId", m."groupId" AS "groupId", g."builtIn" AS "builtIn"\n'
        'FROM "UserGroupsEffective" AS m\n'
        'JOIN "GroupEffective" AS g ON g.id = m."groupId" AND NOT g."effectiveDeleted" '
        "AND g.active AND g.\"builtIn\" IS NOT 'everyone'\n"
        'JOIN "AccessUser" AS u ON u."userId" = m."userId" AND u.local\n'
        'WHERE NOT m."effectiveDeleted"\n'
        "UNION ALL\n"
        'SELECT u."userId", g.id, g."builtIn"\n'
        'FROM "GroupEffective" AS g\nJOIN "AccessUser" AS u ON u.local\n'
        'WHERE NOT g."effectiveDeleted" AND g.active AND g."builtIn" = \'everyone\''
    )


def _access_admin() -> str:
    """Being an admin is a live membership of the active Admins group (S10.1.8)."""
    return 'SELECT DISTINCT "userId" FROM "AccessMember" WHERE "builtIn" = \'admins\''


# ---- Written by hand ----


def _tax_book() -> str:
    """S8.14.1: the plain rule, and its accepted filers, who hold it as its owners."""
    body = _root_body("TaxBook")
    filers = (
        f"SELECT {_cols('b.id', 'f."userId"', '1', '1', '1', '1', '1')}\n"
        'FROM "TaxBookEffective" AS b\n'
        'JOIN "TaxBookFilerEffective" AS f ON f."bookId" = b.id AND NOT f."effectiveDeleted" '
        'AND f."acceptedAt" IS NOT NULL\n'
        'JOIN "AccessUser" AS u ON u."userId" = f."userId" AND u.local\n'
        'WHERE NOT b."effectiveDeleted"'
    )
    return _collapse(f"{body}\nUNION ALL\n{filers}")


def _root_body(table: str) -> str:
    """The plain rule (S10.3): the owner's row, all four and theirs; and each grant of it,
    as its access class allows."""
    owner = (
        f"SELECT {_cols('t.id', 't."ownerId"', '1', '1', '1', '1', '1')}\n"
        f'FROM "{view_name(table)}" AS t\n'
        'JOIN "AccessUser" AS u ON u."userId" = t."ownerId" AND u.local\n'
        'WHERE NOT t."effectiveDeleted"'
    )
    shared = (
        f"SELECT {_cols('t.id', 'g."userId"', *(f'g.{p}' for p in PERMISSIONS), '0')}\n"
        f'FROM "{view_name(table)}" AS t\n'
        f'JOIN (\n{_grants(table)}\n) AS g ON g."targetId" = t.id\n'
        'WHERE NOT t."effectiveDeleted"'
    )
    return f"{owner}\nUNION ALL\n{shared}"


def _person() -> str:
    """S10.10.2: the person's own user, admins, and whoever added them until they join (or
    for good, when they are a linked server's user) hold them; every local user reads one who
    isn't private; a share of them, or a gift plan they receive in, shows them, read only, to
    those it is shared with or who read the plan (S7.7.1)."""
    # Theirs: their own person, or one they added who hasn't joined (or for good, a linked
    # server's user). An admin holds everyone without them being theirs.
    own = (
        'u."personId" = p.id\n'
        '  OR (u."userId" = p."ownerId" AND NOT EXISTS (\n'
        '    SELECT 1 FROM "UserEffective" AS x WHERE x."personId" = p.id\n'
        '    AND NOT x."effectiveDeleted" AND x."linkId" IS NULL))'
    )
    holders = (
        f"SELECT {_cols('p.id', 'u."userId"', '1', '1', '1', '1', f'({own})')}\n"
        'FROM "PersonEffective" AS p\n'
        f'JOIN "AccessUser" AS u ON u.local AND (\n  {own}\n'
        '  OR u."userId" IN (SELECT "userId" FROM "AccessAdmin"))\n'
        'WHERE NOT p."effectiveDeleted"'
    )
    public = (
        f"SELECT {_cols('p.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "PersonEffective" AS p\nJOIN "AccessUser" AS u ON u.local\n'
        'WHERE NOT p."effectiveDeleted" AND NOT p.private'
    )
    shared = (
        f"SELECT {_cols('p.id', 's."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "PersonEffective" AS p\n'
        f'JOIN (\n{_grants("Person")}\n) AS s ON s."targetId" = p.id\n'
        'WHERE NOT p."effectiveDeleted"'
    )
    through_plans = (
        f"SELECT {_cols('p.id', 'a."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "PersonEffective" AS p\n'
        'JOIN "GiftPlanReceiversEffective" AS r ON r."personId" = p.id '
        'AND NOT r."effectiveDeleted"\n'
        'JOIN "GiftPlanAccess" AS a ON a."targetId" = r."planId"\n'
        'WHERE NOT p."effectiveDeleted"'
    )
    return _collapse("\nUNION ALL\n".join((holders, public, shared, through_plans)))


def _not_receiving(plan: str, user: str) -> str:
    """A receiver is never a giver (S7.8.5): a user whose person is one of the plan's receivers
    holds nothing of it, however they are named (directly, or through a group); and a linked
    server's user reads nothing of a plan for a user of that server (S11.5.2)."""
    return (
        "NOT EXISTS (\n"
        '  SELECT 1 FROM "GiftPlanReceiversEffective" AS x\n'
        f'  JOIN "AccessUser" AS o ON o."personId" = x."personId"\n'
        f'  WHERE x."planId" = {plan} AND NOT x."effectiveDeleted"\n'
        f'  AND (o."userId" = {user}."userId" OR ({user}."linkId" IS NOT NULL '
        f'AND o."linkId" = {user}."linkId")))'
    )


def _gift_plan() -> str:
    """S7.7.5, S7.8.5: its givers hold it, each local user it names and each member of a group
    it names while they are in it, but never one of its receivers; the users of a linked server
    it names as its readers read it. It is shared with no one."""
    giver = ("1", "1", "0", "0", "1")
    direct = (
        f"SELECT {_cols('p.id', 'u."userId"', *giver)}\n"
        'FROM "GiftPlanEffective" AS p\n'
        'JOIN "GiftPlanGiversEffective" AS g ON g."planId" = p.id AND NOT g."effectiveDeleted"\n'
        'JOIN "AccessUser" AS u ON u."userId" = g."userId" AND u.local\n'
        f'WHERE NOT p."effectiveDeleted" AND {_not_receiving("p.id", "u")}'
    )
    grouped = (
        f"SELECT {_cols('p.id', 'u."userId"', *giver)}\n"
        'FROM "GiftPlanEffective" AS p\n'
        'JOIN "GiftPlanGroupsEffective" AS g ON g."planId" = p.id AND NOT g."effectiveDeleted"\n'
        'JOIN "AccessMember" AS m ON m."groupId" = g."groupId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = m."userId"\n'
        f'WHERE NOT p."effectiveDeleted" AND {_not_receiving("p.id", "u")}'
    )
    readers = (
        f"SELECT {_cols('p.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "GiftPlanEffective" AS p\n'
        'JOIN "GiftPlanReadersEffective" AS r ON r."planId" = p.id AND NOT r."effectiveDeleted"\n'
        'JOIN "AccessUser" AS u ON u."userId" = r."userId" AND NOT u.local\n'
        f'WHERE NOT p."effectiveDeleted" AND {_not_receiving("p.id", "u")}'
    )
    return _collapse("\nUNION ALL\n".join((direct, grouped, readers)))


def _for_recipient(gift: str, user: str) -> str:
    """A gift not yet received is for someone who never sees it (S7.8.5)."""
    return (
        f"NOT ({gift}.status <> 'received' AND EXISTS (\n"
        f'  SELECT 1 FROM "GiftPersonsEffective" AS w WHERE w."giftId" = {gift}.id\n'
        f'  AND NOT w."effectiveDeleted" AND w."personId" = {user}."personId"))'
    )


def _gift() -> str:
    """S7.8.5: a direct gift is its maker's; a gift within a plan is held by the plan's givers
    and read by its linked readers, its maker among them only while they give in it; a
    received one is read by its receivers. The person a gift is for never sees it until it is
    received."""
    maker = (
        f"SELECT {_cols('g.id', 'g."ownerId"', '1', '1', '0', '0', '1')}\n"
        'FROM "GiftEffective" AS g\n'
        'JOIN "AccessUser" AS u ON u."userId" = g."ownerId" AND u.local\n'
        'WHERE NOT g."effectiveDeleted" AND g."planId" IS NULL\n'
        f"AND {_for_recipient('g', 'u')}"
    )
    planned = (
        f"SELECT {
            _cols(
                'g.id',
                'a."userId"',
                'a.writable',
                'a.writable',
                '0',
                '0',
                'a."userId" = g."ownerId"',
            )
        }\n"
        'FROM "GiftEffective" AS g\n'
        'JOIN "GiftPlanAccess" AS a ON a."targetId" = g."planId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = a."userId"\n'
        f'WHERE NOT g."effectiveDeleted" AND {_for_recipient("g", "u")}'
    )
    received = (
        f"SELECT {_cols('g.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "GiftEffective" AS g\n'
        'JOIN "GiftReceiversEffective" AS r ON r."giftId" = g.id AND NOT r."effectiveDeleted"\n'
        'JOIN "AccessUser" AS u ON u."userId" = r."userId" AND u.local\n'
        "WHERE NOT g.\"effectiveDeleted\" AND g.status = 'received'"
    )
    return _collapse("\nUNION ALL\n".join((maker, planned, received)))


def _donation() -> str:
    """S7.9.1, S10.3: its owner's; read by whoever reads the owner's giving plan for its year,
    and changed or deleted by whoever writes it (an entry of the plan)."""
    owner = (
        f"SELECT {_cols('d.id', 'd."ownerId"', '1', '1', '0', '0', '1')}\n"
        'FROM "DonationEffective" AS d\n'
        'JOIN "AccessUser" AS u ON u."userId" = d."ownerId" AND u.local\n'
        'WHERE NOT d."effectiveDeleted"'
    )
    writes = "max(a.writable)"
    readers = (
        f"SELECT {_cols('d.id', 'a."userId"', writes, writes, '0', '0', '0')}\n"
        'FROM "DonationEffective" AS d\n'
        'JOIN "GivingPlanEffective" AS p ON p."ownerId" = d."ownerId" '
        'AND p.year = CAST(substr(d.date, 1, 4) AS INTEGER) AND NOT p."effectiveDeleted"\n'
        'JOIN "GivingPlanAccess" AS a ON a."targetId" = p.id AND a."userId" <> d."ownerId"\n'
        'WHERE NOT d."effectiveDeleted"\n'
        'GROUP BY d.id, a."userId"'
    )
    return f"{owner}\nUNION ALL\n{readers}"


def _organization() -> str:
    """S7.9.1, S10.3: its owner's; read by whoever reads one of the owner's giving plans, and
    changed or deleted by whoever writes one (an entry of the plan)."""
    owner = (
        f"SELECT {_cols('o.id', 'o."ownerId"', '1', '1', '0', '0', '1')}\n"
        'FROM "OrganizationEffective" AS o\n'
        'JOIN "AccessUser" AS u ON u."userId" = o."ownerId" AND u.local\n'
        'WHERE NOT o."effectiveDeleted"'
    )
    writes = "max(a.writable)"
    readers = (
        f"SELECT {_cols('o.id', 'a."userId"', writes, writes, '0', '0', '0')}\n"
        'FROM "OrganizationEffective" AS o\n'
        'JOIN "GivingPlanEffective" AS p ON p."ownerId" = o."ownerId" '
        'AND NOT p."effectiveDeleted"\n'
        'JOIN "GivingPlanAccess" AS a ON a."targetId" = p.id AND a."userId" <> o."ownerId"\n'
        'WHERE NOT o."effectiveDeleted"\n'
        'GROUP BY o.id, a."userId"'
    )
    return f"{owner}\nUNION ALL\n{readers}"


# What a document's link of each kind names, and the share that carries documents across a link
# with it (S11.5): the account it is in, or the gift's or donation's plan. A share carries a
# document by its kind: a receipt with Include receipts, any other with Include documents
# (S11.5.1).
def _ticked(share: str, doc: str) -> str:
    return (
        f"(({doc}.kind = 'receipt' AND {share}.\"includeReceipts\") "
        f"OR ({doc}.kind <> 'receipt' AND {share}.\"includeDocuments\"))"
    )


_TARGETS = {
    "transaction": ("Transaction", '"TransactionEffective"', "accountId"),
    "account": ("Account", None, None),
    "item": ("Item", '"ItemEffective"', "accountId"),
    "expense": ("QualifiedExpense", '"QualifiedExpenseEffective"', "accountId"),
}


def _document_target() -> str:
    """Each live link of a document, with each user who reads what it names, whether they may
    change that, and whether it carries documents to them (always here; across a link only
    with the share's tick for the document's kind, S11.5.1; a person's documents never cross,
    S9.6)."""
    parts = []
    for kind, (table, src, key) in _TARGETS.items():
        account = 'ln."itemId"' if key is None else f'x."{key}"'
        join = "" if key is None else f'JOIN {src} AS x ON x.id = ln."itemId"\n'
        parts.append(
            'SELECT ln.id AS "linkId", ln."documentId" AS "documentId", t."userId" AS "userId", '
            "t.writable AS writable,\n"
            '  u.local OR EXISTS (SELECT 1 FROM "AccountShareEffective" AS s '
            f'WHERE s."targetId" = {account} AND s."userId" = t."userId" AND {_ticked("s", "doc")} '
            'AND NOT s."effectiveDeleted") AS carried\n'
            'FROM "DocumentLinkEffective" AS ln\n'
            'JOIN "Document" AS doc ON doc.id = ln."documentId"\n'
            f"{join}"
            f'JOIN "{access_name(table)}" AS t ON t."targetId" = ln."itemId"\n'
            'JOIN "AccessUser" AS u ON u."userId" = t."userId"\n'
            f"WHERE NOT ln.\"effectiveDeleted\" AND ln.kind = '{kind}'"
        )
    parts.append(
        'SELECT ln.id, ln."documentId", t."userId", t.writable,\n'
        '  u.local OR EXISTS (SELECT 1 FROM "GiftPlanEffective" AS pl\n'
        f'    WHERE pl.id = g."planId" AND {_ticked("pl", "doc")} AND NOT pl."effectiveDeleted")\n'
        'FROM "DocumentLinkEffective" AS ln\nJOIN "GiftEffective" AS g ON g.id = ln."itemId"\n'
        'JOIN "Document" AS doc ON doc.id = ln."documentId"\n'
        'JOIN "GiftAccess" AS t ON t."targetId" = ln."itemId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = t."userId"\n'
        "WHERE NOT ln.\"effectiveDeleted\" AND ln.kind = 'gift'"
    )
    parts.append(
        'SELECT ln.id, ln."documentId", t."userId", t.writable,\n'
        '  u.local OR EXISTS (SELECT 1 FROM "GivingPlanEffective" AS pl\n'
        '    JOIN "GivingPlanShareEffective" AS s ON s."targetId" = pl.id '
        f'AND s."userId" = t."userId" AND {_ticked("s", "doc")} AND NOT s."effectiveDeleted"\n'
        '    WHERE pl."ownerId" = d."ownerId" '
        "AND pl.year = CAST(substr(d.date, 1, 4) AS INTEGER))\n"
        'FROM "DocumentLinkEffective" AS ln\nJOIN "DonationEffective" AS d ON d.id = ln."itemId"\n'
        'JOIN "Document" AS doc ON doc.id = ln."documentId"\n'
        'JOIN "DonationAccess" AS t ON t."targetId" = ln."itemId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = t."userId"\n'
        "WHERE NOT ln.\"effectiveDeleted\" AND ln.kind = 'donation'"
    )
    parts.append(
        'SELECT ln.id, ln."documentId", t."userId", t.writable, u.local\n'
        'FROM "DocumentLinkEffective" AS ln\n'
        'JOIN "PersonAccess" AS t ON t."targetId" = ln."itemId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = t."userId"\n'
        "WHERE NOT ln.\"effectiveDeleted\" AND ln.kind = 'person'"
    )
    return "\nUNION ALL\n".join(parts)


def _document() -> str:
    """S9.6: its owner's; read by whoever reads what it is kept with, and changed (attached,
    filled in) by whoever may change that; a tax document's file likewise, by whoever reads or
    may change its document; and shared as any item is, with users, groups and a linked
    server's people (S10.3), its file and all, with no tick. Only its owner deletes it or
    changes its sharing."""
    owner = (
        f"SELECT {_cols('r.id', 'r."ownerId"', '1', '1', '1', '0', '1')}\n"
        'FROM "DocumentEffective" AS r\n'
        'JOIN "AccessUser" AS u ON u."userId" = r."ownerId" AND u.local\n'
        'WHERE NOT r."effectiveDeleted"'
    )
    kept = (
        f"SELECT {_cols('r.id', 't."userId"', 't.writable', '0', '0', '0', '0')}\n"
        'FROM "DocumentEffective" AS r\n'
        'JOIN "DocumentTarget" AS t ON t."documentId" = r.id AND t.carried\n'
        'WHERE NOT r."effectiveDeleted"'
    )
    # A tax document's file goes with its book: read by whoever reads the
    # document (filers, helpers, read shares), changed by whoever may change it; across a link
    # only with the book's tick for the file's kind (S11.5.1).
    documents = (
        f"SELECT {_cols('r.id', 'a."userId"', 'a.writable', '0', '0', '0', '0')}\n"
        'FROM "DocumentEffective" AS r\n'
        'JOIN "TaxDocumentEffective" AS d ON d."documentId" = r.id AND NOT d."effectiveDeleted"\n'
        'JOIN "TaxDocumentAccess" AS a ON a."targetId" = d.id\n'
        'JOIN "AccessUser" AS u ON u."userId" = a."userId"\n'
        'WHERE NOT r."effectiveDeleted" AND (u.local OR EXISTS (SELECT 1 FROM '
        '"TaxBookShareEffective" AS s WHERE s."targetId" = d."bookId" AND s."userId" = a."userId" '
        f'AND {_ticked("s", "r")} AND NOT s."effectiveDeleted"))'
    )
    # Its own shares (S9.6): never more than reading and changing what it holds; only its
    # owner deletes it or shares it.
    shared = (
        f"SELECT {_cols('r.id', 'g."userId"', 'g.writable', '0', '0', '0', '0')}\n"
        'FROM "DocumentEffective" AS r\n'
        f'JOIN (\n{_grants("Document")}\n) AS g ON g."targetId" = r.id\n'
        'WHERE NOT r."effectiveDeleted"'
    )
    return _collapse("\nUNION ALL\n".join((owner, kept, documents, shared)))


def _document_link() -> str:
    """S9.3: a link is seen with the document by whoever reads what it names; whoever may
    change that detaches it."""
    return _collapse(
        f"SELECT {_cols('t."linkId"', 't."userId"', 't.writable', 't.writable', '0', '0', '0')}\n"
        'FROM "DocumentTarget" AS t\n'
        'JOIN "DocumentAccess" AS r ON r."targetId" = t."documentId" AND r."userId" = t."userId"'
    )


def _reimbursement() -> str:
    """S2: seen from either side's transaction; paired and unpaired by whoever may change
    both."""
    sides = (
        'SELECT r.id AS rid, t."userId" AS "userId", t.writable AS writable, t.mine AS mine\n'
        'FROM "ReimbursementEffective" AS r\n'
        'JOIN "TransactionAccess" AS t ON t."targetId" = r."spendingId"\n'
        'WHERE NOT r."effectiveDeleted"\n'
        "UNION ALL\n"
        'SELECT r.id, t."userId", t.writable, t.mine\nFROM "ReimbursementEffective" AS r\n'
        'JOIN "TransactionAccess" AS t ON t."targetId" = r."paybackId"\n'
        'WHERE NOT r."effectiveDeleted"'
    )
    both = "CASE WHEN count(*) = 2 THEN min(writable) ELSE 0 END"
    mine = "CASE WHEN count(*) = 2 THEN min(mine) ELSE 0 END"
    return (
        f"SELECT {_cols('rid', '"userId"', both, both, '0', '0', mine)}\nFROM (\n{sides}\n)\n"
        'GROUP BY rid, "userId"'
    )


def _transfer_match() -> str:
    """S1.6: a pair proposed to its owner, while both transactions are theirs to read;
    confirmed or turned down when both are theirs to change."""
    both = "o.writable AND i.writable"
    return (
        f"SELECT {_cols('m.id', 'm."ownerId"', both, both, '0', '0', '1')}\n"
        'FROM "TransferMatchEffective" AS m\n'
        'JOIN "TransactionAccess" AS o ON o."targetId" = m."outId" AND o."userId" = m."ownerId"\n'
        'JOIN "TransactionAccess" AS i ON i."targetId" = m."inId" AND i."userId" = m."ownerId"\n'
        'WHERE NOT m."effectiveDeleted"'
    )


def _relationship() -> str:
    """S10.10.4: seen by whoever reads both people; added and changed by one of the two, or an
    admin."""
    mine = (
        'u."personId" IN (r."person1Id", r."person2Id") '
        'OR u."userId" IN (SELECT "userId" FROM "AccessAdmin")'
    )
    own = 'u."personId" IN (r."person1Id", r."person2Id")'
    return (
        f"SELECT {_cols('r.id', 'a."userId"', mine, mine, '0', '0', own)}\n"
        'FROM "RelationshipEffective" AS r\n'
        'JOIN "PersonAccess" AS a ON a."targetId" = r."person1Id"\n'
        'JOIN "PersonAccess" AS b ON b."targetId" = r."person2Id" AND b."userId" = a."userId"\n'
        'JOIN "AccessUser" AS u ON u."userId" = a."userId"\n'
        'WHERE NOT r."effectiveDeleted"'
    )


def _wash_sale() -> str:
    """S3.8: part of its sale's figures, seen with the sale; worked out, never changed."""
    return (
        f"SELECT {_cols('w.id', 't."userId"', '0', '0', '0', '0', 't.mine')}\n"
        'FROM "WashSale" AS w\nJOIN "TransactionAccess" AS t ON t."targetId" = w."saleId"'
    )


def _alert() -> str:
    """S12.11.2: one's own; and for an admin the admins' alerts, but those they hold as the
    owner of what failed. Read only: what a user does with one is their AlertState."""
    own = (
        f"SELECT {_cols('a.id', 'a."userId"', '0', '0', '0', '0', '1')}\n"
        'FROM "Alert" AS a\nJOIN "AccessUser" AS u ON u."userId" = a."userId" AND u.local'
    )
    admins = (
        f"SELECT {_cols('a.id', 'm."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "Alert" AS a\nCROSS JOIN "AccessAdmin" AS m\n'
        'WHERE a."userId" IS NULL AND NOT EXISTS (\n'
        '  SELECT 1 FROM "Alert" AS x WHERE x."userId" = m."userId"\n'
        '  AND x."causeKey" = a."causeKey" || \':\' || m."userId"\n'
        '  AND x."openedAt" IS NOT NULL AND x."resolvedAt" IS a."resolvedAt")'
    )
    return f"{own}\nUNION ALL\n{admins}"


def _tag() -> str:
    """S2.6.1: a private tag is its user's alone, to read, rename, recolor and delete. A
    public one is the household's: every user reads it, a linked server's among them, as it
    shows with what carries it (S11.5.1); its maker and the admins rename, recolor and delete
    it."""
    own = (
        f"SELECT {_cols('t.id', 't."ownerId"', '1', '1', '0', '0', '1')}\n"
        'FROM "TagEffective" AS t\n'
        'JOIN "AccessUser" AS u ON u."userId" = t."ownerId" AND u.local\n'
        'WHERE NOT t."effectiveDeleted"'
    )
    readers = (
        f"SELECT {_cols('t.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "TagEffective" AS t\nJOIN "AccessUser" AS u\n'
        'WHERE NOT t."effectiveDeleted" AND t.public'
    )
    admins = (
        f"SELECT {_cols('t.id', 'm."userId"', '1', '1', '0', '0', '0')}\n"
        'FROM "TagEffective" AS t\nCROSS JOIN "AccessAdmin" AS m\n'
        'WHERE NOT t."effectiveDeleted" AND t.public'
    )
    return _collapse("\nUNION ALL\n".join((own, readers, admins)))


def _learned(table: str) -> str:
    """What imports learn of an institution, the account owner's: the owner's alone to delete;
    read and taught by whoever may write one of the owner's accounts, as an import into it uses
    and teaches the owner's (S1.3.2, S1.3.3.4)."""
    owner = (
        f"SELECT {_cols('m.id', 'm."ownerId"', '1', '1', '0', '0', '1')}\n"
        f'FROM "{table}Effective" AS m\n'
        'JOIN "AccessUser" AS u ON u."userId" = m."ownerId" AND u.local\n'
        'WHERE NOT m."effectiveDeleted"'
    )
    writers = (
        f"SELECT DISTINCT {_cols('m.id', 'a."userId"', '1', '0', '0', '0', '0')}\n"
        f'FROM "{table}Effective" AS m\n'
        'JOIN "AccountEffective" AS t ON t."ownerId" = m."ownerId" AND NOT t."effectiveDeleted"\n'
        'JOIN "AccountAccess" AS a ON a."targetId" = t.id AND a.writable '
        'AND a."userId" <> m."ownerId"\n'
        'WHERE NOT m."effectiveDeleted"'
    )
    return _collapse(f"{owner}\nUNION ALL\n{writers}")


def _import_mapping() -> str:
    """S1.3.2: a CSV's column mapping, per institution, the account owner's."""
    return _learned("ImportMapping")


def _statement_layout() -> str:
    """S1.3.3.4: what statement import learned of an institution's layout, the account
    owner's."""
    return _learned("StatementLayout")


def _tax_book_filer() -> str:
    """S8.14.1: seen with its tax book; the user it names reads and answers it before they
    accept."""
    book = _child_body("TaxBookFiler", "TaxBook", "bookId")
    invited = (
        f"SELECT {_cols('f.id', 'f."userId"', '1', '0', '0', '0', '1')}\n"
        'FROM "TaxBookFilerEffective" AS f\n'
        'JOIN "AccessUser" AS u ON u."userId" = f."userId" AND u.local\n'
        'WHERE NOT f."effectiveDeleted" AND f."acceptedAt" IS NULL'
    )
    return _collapse(f"{book}\nUNION ALL\n{invited}")


def _child_body(table: str, parent: str, key: str) -> str:
    return (
        f"SELECT {_cols('c.id', 'p."userId"', *_INHERITED)}"
        f'\nFROM "{view_name(table)}" AS c\n'
        f'JOIN "{access_name(parent)}" AS p ON p."targetId" = c."{key}"\n'
        'WHERE NOT c."effectiveDeleted"'
    )


# An Activity entry's subject, by its kind: the root whose view says who reads it (S10.8).
SUBJECTS = {
    "account": "Account",
    "portfolio": "Portfolio",
    "budget": "Budget",
    "person": "Person",
    "gift-plan": "GiftPlan",
    "giving-plan": "GivingPlan",
    "tax-book": "TaxBook",
    "projection": "Projection",
    "document": "Document",
}


def _activity() -> str:
    """S10.8: the changes concerning a user: those they made or own, those about what they
    read, a share of theirs removed, for admins those about users, groups, links, Settings
    and keys, and for every local user those about the categories. Read only."""
    zero = ("0", "0", "0", "0", "0")
    mine = (
        f'SELECT {_cols("e.id", 'u."userId"', "0", "0", "0", "0", "1")}\nFROM "Activity" AS e\n'
        'JOIN "AccessUser" AS u ON u.local AND u."userId" IN (e."actorId", e."ownerId")'
    )
    subjects = [
        f'SELECT {_cols("e.id", 'a."userId"', *zero)}\nFROM "Activity" AS e\n'
        f'JOIN "{access_name(table)}" AS a ON a."targetId" = e."subjectId"\n'
        f"WHERE e.\"subjectKind\" = '{kind}'"
        for kind, table in SUBJECTS.items()
    ]
    removed = (
        f'SELECT {_cols("e.id", 'u."userId"', *zero)}\nFROM "Activity" AS e\n'
        'JOIN "AccessUser" AS u ON u.local AND (\n'
        "  json_extract(e.detail, '$.granteeId') = u.\"userId\"\n"
        "  OR json_extract(e.detail, '$.granteeId') IN (\n"
        '    SELECT "groupId" FROM "AccessMember" AS m WHERE m."userId" = u."userId"))\n'
        "WHERE e.kind = 'share.removed'"
    )
    admins = (
        f'SELECT {_cols("e.id", 'm."userId"', *zero)}\nFROM "Activity" AS e\n'
        'CROSS JOIN "AccessAdmin" AS m\n'
        'WHERE e."forAdmins" AND (e."subjectKind" IS NULL '
        "OR e.\"subjectKind\" IN ('user', 'group', 'link'))"
    )
    # The categories are every user's (S7.2), so is what happens to them (S10.8). SQL reads
    # its words and names in any case, so a change of case changes nothing: hence the marks.
    cols = _cols("e.id", 'u."userId"', *zero)  # pragma: no mutate
    joined = 'FROM "Activity" AS e\nJOIN "AccessUser" AS u ON u.local\n'  # pragma: no mutate
    categories = f"SELECT {cols}\n{joined}WHERE e.\"subjectKind\" = 'category'"  # pragma: no mutate
    every = (mine, *subjects, removed, admins, categories)
    return _collapse("\nUNION ALL\n".join(every))  # pragma: no mutate


def _user() -> str:
    """S10.4, S11.3: every active user reads this household's active users, as a linked server
    is sent them; local users also read the linked servers' active users; admins read every
    user and change them; each user reads their own, and changes it (Profile) when local."""
    zero = ("0", "0", "0", "0", "0")
    local = (
        f"SELECT {_cols('x."userId"', 'u."userId"', *zero)}\n"
        'FROM "AccessUser" AS x\nJOIN "AccessUser" AS u ON x.local'
    )
    remote = (
        f"SELECT {_cols('x."userId"', 'u."userId"', *zero)}\n"
        'FROM "AccessUser" AS x\nJOIN "AccessUser" AS u ON NOT x.local AND u.local'
    )
    # System is no one's to read or change, an admin's either: it is never listed (S10.1.10).
    admins = (
        f"SELECT {_cols('x.id', 'm."userId"', '1', '1', '0', '0', '0')}\n"
        'FROM "UserEffective" AS x\nCROSS JOIN "AccessAdmin" AS m\n'
        f"WHERE NOT x.\"effectiveDeleted\" AND x.id != '{ids.SYSTEM}'"
    )
    own = (
        f"SELECT {_cols('u."userId"', 'u."userId"', 'u.local', '0', '0', '0', '1')}\n"
        'FROM "AccessUser" AS u'
    )
    return _collapse("\nUNION ALL\n".join((local, remote, admins, own)))


def _group() -> str:
    """S10.4: every local user reads the active groups; admins read and change them all."""
    readers = (
        f"SELECT {_cols('g.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "GroupEffective" AS g\nJOIN "AccessUser" AS u ON u.local\n'
        'WHERE NOT g."effectiveDeleted" AND g.active'
    )
    admins = (
        f"SELECT {_cols('g.id', 'm."userId"', '1', '1', '0', '0', '0')}\n"
        'FROM "GroupEffective" AS g\nCROSS JOIN "AccessAdmin" AS m\n'
        'WHERE NOT g."effectiveDeleted"'
    )
    return _collapse(f"{readers}\nUNION ALL\n{admins}")


def _share(table: Table, target: Table) -> str:
    """S10.4: whoever may share an item reads and changes its shares; a receiver reads the
    shares that reach them, directly or through a group (*via*)."""
    src, live = _src(table, "s")
    holders = (
        f"SELECT {_cols('s.id', 'a."userId"', '1', '1', '0', '0', 'a.mine')}\nFROM {src}\n"
        f'JOIN "{access_name(target.name)}" AS a ON a."targetId" = s."targetId" AND a.shareable\n'
        f"WHERE {live}"
    )
    direct = (
        f"SELECT {_cols('s.id', 'u."userId"', '0', '0', '0', '0', '0')}\nFROM {src}\n"
        f'JOIN "AccessUser" AS u ON u."userId" = s."userId"\nWHERE {live}'
    )
    grouped = (
        f"SELECT {_cols('s.id', 'm."userId"', '0', '0', '0', '0', '0')}\nFROM {src}\n"
        f'JOIN "AccessMember" AS m ON m."groupId" = s."groupId"\nWHERE {live}'
    )
    return _collapse("\nUNION ALL\n".join((holders, direct, grouped)))


def _admins_and_readers(table: str) -> str:
    """Admins hold it; every local user reads it."""
    readers = (
        f"SELECT {_cols('t.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        f'FROM "{view_name(table)}" AS t\nJOIN "AccessUser" AS u ON u.local\n'
        'WHERE NOT t."effectiveDeleted"'
    )
    admins = (
        f"SELECT {_cols('t.id', 'm."userId"', '1', '1', '1', '1', '0')}\n"
        f'FROM "{view_name(table)}" AS t\nCROSS JOIN "AccessAdmin" AS m\n'
        'WHERE NOT t."effectiveDeleted"'
    )
    return _collapse(f"{readers}\nUNION ALL\n{admins}")


def _connector() -> str:
    """S16.1: whether a connector is paired, and the key a user's credentials are sealed to,
    are every user's to read; admins pair it and end it."""
    return _admins_and_readers("Connector")


def _link() -> str:
    """S10.4, S11: a linked server's name and state show to every user (its people in the
    Share dialog, its window); admins make, change and end it."""
    return _admins_and_readers("Link")


def _connection() -> str:
    """S16.2: its owner's, credentials and all; the admins read each connection's state on
    the connector's page, never its credentials (sealed to the connector)."""
    owner = _per_user_body("Connection", "ownerId", True)
    admins = (
        f"SELECT {_cols('t.id', 'm."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "ConnectionEffective" AS t\nCROSS JOIN "AccessAdmin" AS m\n'
        'WHERE NOT t."effectiveDeleted"'
    )
    return _collapse(f"{owner}\nUNION ALL\n{admins}")


def _per_user_body(table: str, key: str, configurable: bool) -> str:
    cfg = "1" if configurable else "0"
    return (
        f"SELECT {_cols('t.id', f't."{key}"', '1', '1', '0', cfg, '1')}\n"
        f'FROM "{view_name(table)}" AS t\n'
        f'JOIN "AccessUser" AS u ON u."userId" = t."{key}" AND u.local\n'
        'WHERE NOT t."effectiveDeleted"'
    )


def _linked_item() -> str:
    """S11.9: read by the local users the linked server names as its viewers, and admins."""
    viewers = (
        f"SELECT {_cols('i.id', 'u."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "LinkedItem" AS i, json_each(i.viewers) AS v\n'
        'JOIN "AccessUser" AS u ON u."userId" = v.value AND u.local'
    )
    admins = (
        f"SELECT {_cols('i.id', 'm."userId"', '0', '0', '0', '0', '0')}\n"
        'FROM "LinkedItem" AS i\nCROSS JOIN "AccessAdmin" AS m'
    )
    return _collapse(f"{viewers}\nUNION ALL\n{admins}")


BASES: dict[str, Callable[[], str]] = {
    "AccessUser": _access_user,
    "AccessMember": _access_member,
    "AccessAdmin": _access_admin,
    "DocumentTarget": _document_target,
}

WRITTEN: dict[str, Callable[[], str]] = {
    "TaxBook": _tax_book,
    "Person": _person,
    "GiftPlan": _gift_plan,
    "Gift": _gift,
    "Donation": _donation,
    "Organization": _organization,
    "Document": _document,
    "DocumentLink": _document_link,
    "Tag": _tag,
    "Reimbursement": _reimbursement,
    "TransferMatch": _transfer_match,
    "Relationship": _relationship,
    "WashSale": _wash_sale,
    "Alert": _alert,
    "ImportMapping": _import_mapping,
    "StatementLayout": _statement_layout,
    "TaxBookFiler": _tax_book_filer,
    "Activity": _activity,
    "User": _user,
    "Group": _group,
    "LinkedItem": _linked_item,
    "Connector": _connector,
    "Connection": _connection,
    "Link": _link,
}


def select_sql(table: Table) -> str:
    """The SELECT a table's view is made of."""
    how = seen(table)
    if how.how == "root":
        return _root(table)
    if how.how == "child":
        fk = next(f for f in table.foreign_keys if f.parent.name == how.key)
        return _child(table, fk.column.table, how.key)
    if how.how == "share":
        fk = next(f for f in table.foreign_keys if f.parent.name == how.key)
        return _share(table, fk.column.table)
    if how.how == "per-user":
        return _per_user(table, how.key, how.configurable)
    if how.how == "admin":
        return _admin(table)
    if how.how == "rule":
        return WRITTEN[table.name]()
    raise ValueError(f"{table.name} is {how.how}: it has no view")


def all_sql(metadata: MetaData) -> dict[str, str]:
    """Every access view's CREATE VIEW, by view name, the bases first."""
    out = {name: _view(name, make()) for name, make in BASES.items()}
    for t in metadata.sorted_tables:
        if has_view(t):
            out[access_name(t.name)] = _view(access_name(t.name), select_sql(t))
    return out


def drop_all_sql(connection) -> list[str]:
    names = set(BASES)
    rows = connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'view'")
    return [
        f'DROP VIEW IF EXISTS "{r[0]}"'
        for r in rows.fetchall()
        if r[0] in names or r[0].endswith(SUFFIX)
    ]


def create_all_sql(metadata: MetaData) -> list[str]:
    # In any order: SQLite makes a view before what it reads exists, and reads it only when
    # it is queried.
    return list(all_sql(metadata).values())
