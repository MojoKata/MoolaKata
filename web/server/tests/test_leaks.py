"""No answer names a record its reader can't read: every GET route, called by each user of a
household with partial access, is read for ids, and each id of a table with an access view must be
in that user's view."""

import dataclasses
import re
from contextlib import contextmanager

import pytest
from conftest import sign_in
from sqlalchemy import MetaData, Table, Text, select, text
from test_access import household  # noqa: F401

from moolakata import activity, contract
from moolakata.dev.seed import PASSWORD
from moolakata.ids import SYSTEM
from moolakata.store import access_views
from moolakata.store.entities.sharing import SHARE_ENTITIES
from moolakata.store.entities.users import Group
from moolakata.store.tables import metadata

ID = re.compile(r"\b([A-Z][A-Za-z]{0,4})_[0-9a-z]{26}\b")
USERS = ("admin", "jane", "john", "dave", "erin")

# A path parameter, and the table whose records fill it: one the caller reads.
PARAMS = {
    "account_id": "Account",
    "import_id": "Import",
    "budget_id": "Budget",
    "book_id": "TaxBook",
    "link_id": "Link",
    "portfolio_id": "Portfolio",
    "document_id": "Document",
    "person_id": "Person",
    "plan_id": "GiftPlan",
    "gift_id": "Gift",
    "txn_id": "Transaction",
    "transaction_id": "Transaction",
    "item_id": "Item",
    "projection_id": "Projection",
    "email_id": "QueuedEmail",
}
# Routes the sweep can't fill: their parameters name no record a user reads.
UNFILLED = {"name", "file_id", "job_id", "instrument_id", "kind"}
# The live stream answers with events, not records, and stays open (S12.6).
STREAMS = {"/ui/api/events"}


def _tables():
    by_prefix = {t.info["prefix"]: t for t in metadata.sorted_tables if t.info.get("prefix")}
    return by_prefix


def reads(srv, table: str, item_id: str, user_id: str) -> bool:
    """Whether the user reads the record now: entries made during the sweep (a sign-in's
    Activity) count too."""
    with srv.db.read(unscoped="test") as s:
        name = access_views.access_name(table)
        return (
            s.execute(
                text(f'SELECT 1 FROM "{name}" WHERE "targetId" = :i AND "userId" = :u'),
                {"i": item_id, "u": user_id},
            ).first()
            is not None
        )


def readable(srv) -> dict[str, set[str]]:
    """The records each table's view holds for anyone: what a path parameter may name."""
    out = {}
    with srv.db.read(unscoped="test") as s:
        for t in metadata.sorted_tables:
            if access_views.has_view(t):
                name = access_views.access_name(t.name)
                out[t.name] = set(
                    s.execute(text(f'SELECT "targetId", "userId" FROM "{name}"')).all()
                )
    return out


def ids_in(body) -> set[tuple[str, str]]:
    return {(m.group(1), m.group(0)) for m in ID.finditer(body)}


@pytest.mark.parametrize("who", USERS)
def test_no_answer_names_what_its_reader_cant_read(household, who):  # noqa: F811
    srv, named = household
    views = readable(srv)
    tables = _tables()
    with srv.db.read(unscoped="test") as s:
        users = dict(
            s.execute(text('SELECT username, id FROM "User" WHERE "linkId" IS NULL')).all()
        )
        used_most = s.execute(
            text(
                'SELECT "categoryId" FROM "Transaction" WHERE "categoryId" IS NOT NULL'
                ' GROUP BY "categoryId" ORDER BY count(*) DESC LIMIT 1'
            )
        ).scalar_one()
    uid = users[who]
    c = sign_in(srv, who, PASSWORD)
    paths = [p for p, ops in contract.openapi_document()["paths"].items() if "get" in ops]
    leaks: dict[tuple[str, str, str], str] = {}
    called = 0
    for path in paths:
        params = re.findall(r"\{(\w+)\}", path)
        if set(params) & UNFILLED or path in STREAMS:
            continue
        filled = {}
        for p in params:
            if p == "cat_id":  # every user reads every category: the one most used, whose
                filled[p] = used_most  # uses must name only what the reader reads
                continue
            mine = {i for i, u in views[PARAMS[p]] if u == uid}
            # The household's own edge cases first (a document kept on both sides of a share),
            # else the first the user reads.
            picks = [i for i in named.values() if i in mine] or sorted(mine)[:1]
            if not picks:
                break
            filled[p] = picks[0]
        else:
            try:
                r = c.get(path.format(**filled))
            except Exception as e:
                raise AssertionError(f"{who} GET {path}: {e!r}") from e
            called += 1
            if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
                continue
            for prefix, found in ids_in(r.text):
                t = tables.get(prefix)
                if t is None or t.name not in views or (who, t.name, path) in leaks:
                    continue
                if found == SYSTEM:  # no one's record: fixed, and named to all (S10.1.10)
                    continue
                if not reads(srv, t.name, found, uid):
                    leaks[(who, t.name, path)] = found
    assert called > 40
    found = sorted(k for k in leaks if k[1:] not in KNOWN)
    assert not found, "\n" + "\n".join(f"{w} {t} {p} {leaks[(w, t, p)]}" for w, t, p in found)


# Answers that name what their reader can't read, on purpose, with why.
KNOWN: dict[tuple[str, str], str] = {
    ("Account", "/ui/api/tax-books/{book_id}"): (
        "S8.14.2: a tax book counts its filers' accounts and names them to whoever reads it"
    ),
    ("Account", "/ui/api/settings/connector"): (
        "S16.2: the connector's page names the accounts each connection keeps current"
    ),
    # A plan keeps naming a linked reader its server has since dropped (here Candace, gone from
    # the directory the household's link takes): shown to its givers as a former user (R3.14).
    **{
        ("User", f"/ui/api/gift-plans{tail}"): "R3.14, S7.8.5: a plan keeps its former readers"
        for tail in ("", "/{plan_id}")
    },
    ("TaxBook", "/ui/api/tax-books"): (
        "S8.14.1: a filer named on a book sees it, its year and filers, to accept it"
    ),
    # A budget names the accounts it is built from, by name and id, to everyone it is shared
    # with, and none of their transactions (S10.3.4).
    **{
        ("Account", f"/ui/api/budgets{tail}"): "S10.3.4: a budget names the accounts it counts"
        for tail in (
            "",
            "/{budget_id}",
            "/{budget_id}/accounts",
            "/{budget_id}/where",
            "/{budget_id}/month",
            "/{budget_id}/plan",
            "/{budget_id}/recurring",
        )
    },
    # A portfolio names the accounts it is built from, by name, kind and id, with no figures
    # of those not shared (S5.1.1, S10.3.4).
    **{
        ("Account", f"/ui/api/portfolios{tail}"): "S10.3.4: a portfolio names its accounts"
        for tail in ("", "/{portfolio_id}")
    },
}


def test_raw_sql_outside_the_store_reads_no_table_with_a_view():
    """Raw SQL is never scoped (schema.md §7.6): outside store/, no `text()` or `exec_driver_sql()`
    names a table with an access view."""
    import ast
    from pathlib import Path

    import moolakata

    root = Path(moolakata.__file__).parent
    viewed = {t.name for t in metadata.sorted_tables if access_views.has_view(t)}
    found = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if rel.parts[0] in ("store", "dev"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            f = node.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            if name not in ("text", "exec_driver_sql"):
                continue
            sql = "".join(
                n.value
                for n in ast.walk(node.args[0])
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            )
            for table in re.findall(r'"([A-Z][A-Za-z]+)"', sql):
                if table in viewed:
                    found.append(f"{rel}:{node.lineno} {table}")
    assert found == []


# ---- What the views hold, beside the sweep ----


def test_a_share_shows_to_who_may_share_its_item_and_to_its_grantees_alone(household):  # noqa: F811
    """schema.md §7.1 (share), S10.4: jane, who may share her account, reads every share of it;
    john reads only the one that reaches him, through the Household group, never another
    user's."""
    srv, n = household
    shares = SHARE_ENTITIES["account"]

    def grantees(user: str) -> set[tuple[str | None, str | None]]:
        with srv.db.read(user=n[user]) as s:
            q = select(shares).where(shares.targetId == n["shared"])
            return {(r.userId, r.groupId) for r in s.scalars(q)}

    janes = grantees("jane")
    assert {(n[u], None) for u in ("bart", "jeremy", "ann")} < janes
    household_group = {g for _, g in janes if g is not None}
    assert len(household_group) == 1
    assert grantees("john") == {(None, *household_group)}


def test_admin_data_is_read_by_admins_alone(household):  # noqa: F811
    """schema.md §7.1 (admin): every admin holds it all; no one else reads any of it."""
    srv, n = household
    tables = [t for t in metadata.sorted_tables if access_views.seen(t).how == "admin"]

    def counts(**session) -> dict[str, int]:
        with srv.db.read(**session) as s:
            return {t.name: len(s.execute(select(t.c.id)).all()) for t in tables}

    every = counts(unscoped="test: every record")
    assert every["Setting"] > 0
    assert counts(user=n["admin"]) == every
    assert counts(user=n["john"]) == dict.fromkeys(every, 0)


def test_a_per_user_record_is_its_users_to_change_and_delete_alone(household):  # noqa: F811
    """schema.md §7.1 (per-user): one row, its user's, writable and deletable, never shareable
    or configurable, and theirs."""
    srv, _ = household
    seen = 0
    with srv.db.read(unscoped="test") as s:
        for t in metadata.sorted_tables:
            how = access_views.seen(t)
            if how.how != "per-user":
                continue
            records = dict(s.execute(text(f'SELECT id, "{how.key}" FROM "{t.name}"')).all())
            name = access_views.access_name(t.name)
            cols = ", ".join(access_views.COLUMNS)
            got = {
                (r[0], r[1]): tuple(int(x) for x in r[2:])
                for r in s.execute(text(f'SELECT "targetId", "userId", {cols} FROM "{name}"'))
            }
            assert got == {(i, u): (1, 1, 0, 0, 1) for i, u in records.items()}, t.name
            seen += len(got)
    assert seen > 0


def test_a_per_user_view_declared_configurable_gives_its_user_configurable(household):  # noqa: F811
    """schema.md §7.1 (per-user): one declared configurable gives its user `configurable`, one
    not, not. No table declares it so today: Connection's owner part is written by hand
    (`_per_user_body`), so both are read here, on Rule's rows declared each way."""
    srv, _ = household
    rule = metadata.tables["Rule"]
    with srv.db.read(unscoped="test") as s:
        for configurable, want in ((True, 1), (False, 0)):
            how = dataclasses.replace(access_views.seen(rule), configurable=configurable)
            declared = Table(rule.name, MetaData(), info={**rule.info, "seen": how})
            for sql in (
                access_views.select_sql(declared),
                access_views._per_user_body(rule.name, how.key, configurable),
            ):
                got = {int(r[0]) for r in s.execute(text(f"SELECT configurable FROM ({sql})"))}
                assert got == {want}, (configurable, sql)


class _Undone(Exception):
    pass


@contextmanager
def undone(srv):
    """A write the shared household never keeps: what it adds is read through the views inside
    it, then rolled back."""
    with pytest.raises(_Undone), srv.db.tx(unscoped="test: rolled back") as s:
        yield s
        raise _Undone


def view_rows(s, table: str, target: str) -> dict[str, tuple[int, ...]]:
    """One record's row in its view, by user: its four permissions and `mine`."""
    cols = ", ".join(access_views.COLUMNS)
    name = access_views.access_name(table)
    return {
        r[0]: tuple(int(x) for x in r[1:])
        for r in s.execute(
            text(f'SELECT "userId", {cols} FROM "{name}" WHERE "targetId" = :t'), {"t": target}
        )
    }


def test_a_removed_share_shows_to_who_it_reached_directly_or_through_an_active_group(household):  # noqa: F811
    """S10.8: an entry saying a share was removed shows to the user it was given to, and to the
    members of the group it was given to while that group is active; to no one else but its
    actor and owner. Erin had a share of her own; dave is in the active Helpers and the
    inactive Former helpers; no one else reads jane's unshared account."""
    srv, n = household
    with undone(srv) as s:
        helpers = s.scalars(select(Group.id).where(Group.name == "Helpers")).one()
        grantees = {"erin": ("user", n["erin"]), "helpers": helpers, "former": n["former"]}
        entries = {}
        for name, grantee in grantees.items():
            kind, gid = grantee if isinstance(grantee, tuple) else ("group", grantee)
            entry = activity.record(
                s,
                "share.removed",
                actor=n["jane"],
                subject_kind="account",
                subject_id=n["unshared"],
                owner=n["jane"],
                detail={"granteeKind": kind, "granteeId": gid},
            )
            entries[name] = entry.id
        s.flush()
        readers = {name: view_rows(s, "Activity", e) for name, e in entries.items()}
    mine = (0, 0, 0, 0, 1)
    assert readers == {
        "erin": {n["jane"]: mine, n["erin"]: (0, 0, 0, 0, 0)},
        "helpers": {n["jane"]: mine, n["dave"]: (0, 0, 0, 0, 0)},
        "former": {n["jane"]: mine},
    }


def test_a_connection_is_its_owners_to_configure_and_its_state_the_admins_to_read(household):  # noqa: F811
    """schema.md §7.1 (per-user), S18.6: a Connection is its owner's, to change, remove and
    configure (its credentials), and theirs; every other admin reads it, for its state on the
    connector's page, and may do nothing more. The household's: two of jane's (an admin), one
    of john's."""
    srv, n = household
    with srv.db.read(unscoped="test") as s:
        owners = dict(s.execute(text('SELECT id, "ownerId" FROM "ConnectionEffective"')).all())
        admins = set(s.scalars(text('SELECT "userId" FROM "AccessAdmin"')))
        got = {c: view_rows(s, "Connection", c) for c in owners}
    assert admins == {n["admin"], n["jane"]}
    assert sorted(owners.values()) == sorted([n["jane"], n["jane"], n["john"]])
    assert got == {
        c: dict.fromkeys(admins, (0, 0, 0, 0, 0)) | {o: (1, 1, 0, 1, 1)} for c, o in owners.items()
    }


def test_an_access_selectable_is_keyed_by_record_and_user_with_boolean_permissions(household):  # noqa: F811
    """The view as Core and the ORM join it: one row per record and user (schema.md §7.2), its
    keys text and every column a boolean, read back as True or False."""
    srv, n = household
    v = access_views.access_table(metadata.tables["Account"])
    assert [c.name for c in v.primary_key] == ["targetId", "userId"]
    assert all(isinstance(v.c[k].type, Text) for k in ("targetId", "userId"))
    with srv.db.read(unscoped="test") as s:
        row = s.execute(
            select(*(v.c[p] for p in access_views.COLUMNS)).where(
                v.c.targetId == n["unshared"], v.c.userId == n["jane"]
            )
        ).one()
    assert [type(x) for x in row] == [bool] * len(access_views.COLUMNS)
    assert all(row)


def test_a_views_row_takes_a_value_for_each_column_no_more_no_fewer():
    """Every view's SELECT gives its seven columns (schema.md §7.2) in order: a value missing or
    left over is refused while the view is made, never dropped."""
    assert access_views._cols("t.id", "u.id", "1", "1", "1", "1", "0") == (
        't.id AS "targetId", u.id AS "userId", 1 AS "writable", 1 AS "deletable", '
        '1 AS "shareable", 1 AS "configurable", 0 AS "mine"'
    )
    for values in (("t.id",) * 6, ("t.id",) * 8):
        with pytest.raises(ValueError):
            access_views._cols(*values)


def test_the_base_views_name_their_columns_as_every_rule_reads_them(store):
    """AccessUser, AccessMember and AccessAdmin, which every view reads (schema.md §7.3), and
    DocumentTarget, which the document views read (S11.5): their columns as named, read by name
    by whatever reads them raw. On a store of its own, opened for this test, so the views are
    made here and not in a module's shared household."""
    with store.db.read(unscoped="test") as s:
        cols = {
            name: [r[1] for r in s.execute(text(f'PRAGMA table_info("{name}")'))]
            for name in access_views.BASES
        }
    assert cols == {
        "AccessUser": ["userId", "local", "linkId", "personId"],
        "AccessMember": ["userId", "groupId", "builtIn"],
        "AccessAdmin": ["userId"],
        "DocumentTarget": ["linkId", "documentId", "userId", "writable", "carried"],
    }
