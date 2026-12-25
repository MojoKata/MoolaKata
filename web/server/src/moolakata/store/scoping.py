"""Reads scoped to a user (docs/schema.md §7.6). A session opened for a user's request carries
the user, and every ORM query in it reads only the records the user's access views give them:
each table with a view gets `EXISTS (SELECT 1 FROM <Table>Access WHERE targetId = id AND
userId = :user)` beside whatever the query asks, for each such table each select in it
reads, joined or aliased, nested to any depth. The server's own work opens a session
unscoped, naming why, so every way around the views can be found by its reason."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Join, Select, Table, event, exists, inspect, or_, select
from sqlalchemy.orm import ORMExecuteState, Session
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import FromGrouping

from .. import ids
from . import access_views
from .tables import metadata
from .tables._base import Seen

KEY = "access"
ACTOR = "actor"


class Unscoped(Exception):
    """A session that names neither a user nor why it reads as the server: refused at its
    opening (`Database`), or, in one made otherwise, at its query of a table with an access
    view."""


def scope_user(s: Session, user_id: str) -> None:
    s.info[KEY] = {"user": user_id}


def scope_server(s: Session, why: str) -> None:
    if not why:
        raise ValueError("an unscoped session says why")
    s.info[KEY] = {"unscoped": why}


def user_of(s: Session) -> str | None:
    """The user a session reads for, or None for the server's own."""
    return (s.info.get(KEY) or {}).get("user")


def act_for(s: Session, user_id: str) -> None:
    """The user an unscoped write is done for: a Connection's posts are its owner's
    (S10.1.10.2)."""
    s.info[ACTOR] = user_id


def actor_of(s: Session) -> str:
    """Who a session's writes are done by: its user, the user it acts for, else System, the
    server's own work (S10.1.10)."""
    return user_of(s) or s.info.get(ACTOR) or ids.SYSTEM


def _base(f) -> Table | None:
    """The table a FROM reads: itself, or what an alias names."""
    while not isinstance(f, Table):
        f = getattr(f, "element", None)
        if f is None:
            return None
    return f


def _froms(f, outer: bool = False):
    """Each table or alias a FROM holds, and whether it may be missing (the optional side of
    an outer join), through every join."""
    if isinstance(f, Join):
        yield from _froms(f.left, outer or f.full)
        yield from _froms(f.right, outer or f.isouter or f.full)
    elif isinstance(f, FromGrouping):  # a join nested in brackets: `A JOIN (B JOIN C)`
        yield from _froms(f.element, outer)
    else:
        yield f, outer


def criteria(statement, user_id: str) -> list:
    """For each table with an access view the statement reads at its top level, directly or
    joined, under its own name or an alias: the user reads the row (or, on the optional side
    of an outer join, there is none)."""
    out = []
    for top in statement.get_final_froms():
        for f, outer in _froms(top):
            base = _base(f)
            if base is None or base.name not in metadata.tables:
                continue
            if not access_views.has_view(metadata.tables[base.name]):
                continue
            # Its own alias, so it correlates only to the record, even when the query joins
            # the same view for the permissions. The user is a bound value, so a cached
            # statement can't carry one user's id into another's query.
            view = access_views.access_table(metadata.tables[base.name]).alias()
            readable = (
                exists()
                .where(view.c.targetId == f.c.id, view.c.userId == user_id)
                .correlate_except(view)
            )
            out.append(or_(f.c.id.is_(None), readable) if outer else readable)
    return out


@contextmanager
def as_server(s: Session, why: str, expire: bool = True) -> Iterator[Session]:
    """The server's own work inside a user's request (a wash sale worked out across spouses, an
    item's figures, S7.1.1, S8.14.2): a second session on the same connection, so it is part
    of the same transaction, reading as the server, its records never mixed with the user's
    (§7.6)."""
    s.flush()
    # In a savepoint of the request's transaction: committing it keeps what it did for the
    # request's own commit, and an error undoes only its part before the request's rollback.
    with Session(
        bind=s.connection(),
        expire_on_commit=False,
        autoflush=True,
        join_transaction_mode="create_savepoint",
    ) as server:
        scope_server(server, why)
        # On a read's connection, under query_only: a read too, keeping what it reads.
        server.info["read_only"] = bool(s.info.get("read_only"))
        yield server
        server.commit()
    # What it changed is read afresh by the user's session; work that changes nothing the
    # user's session holds (a check before the commit, `expire=False`) leaves its records be,
    # so what the request made is still read after its commit.
    if expire:
        s.expire_all()


def unscoped(statement, why: str):
    """One statement read as the server inside a user's session: what it reads is used by the
    server (a Setting's value, whether a file is kept already), never handed to the user. It
    selects columns, never records, so nothing it reads joins the session's records (§7.6)."""
    return statement.execution_options(unscoped=why)


def _nested(statement) -> bool:
    """Whether a statement holds a select inside it: a compound's parts, a subquery in FROM,
    WHERE or the column list. One walk, which stops at the first."""
    return any(isinstance(e, Select) and e is not statement for e in visitors.iterate(statement))


def _woven(statement, user_id: str):
    """The statement with the user's access woven into each select in it, to any depth
    (§7.6): each nested select takes its own criteria, then the outer as before."""

    def replace(e):
        if isinstance(e, Select) and e is not statement:
            return _woven(e, user_id)
        return None

    out = visitors.replacement_traverse(statement, {}, replace) if _nested(statement) else statement
    if isinstance(out, Select):
        found = criteria(out, user_id)
        if found:
            out = out.where(*found)
    return out


def _guarded_anywhere(statement) -> bool:
    return any(isinstance(e, Select) and criteria(e, "?") for e in visitors.iterate(statement))


@event.listens_for(Session, "do_orm_execute")
def _scope(state: ORMExecuteState) -> None:
    if not state.is_select or state.is_column_load:
        # A refresh reloads a record already in the session, which a scoped query brought.
        return
    if state.execution_options.get("unscoped"):
        for d in state.statement.column_descriptions:
            if d.get("entity") is not None and d.get("expr") is d.get("entity"):
                raise Unscoped("an unscoped statement selects columns, never records")
        return
    access = state.session.info.get(KEY)
    if access is None:
        if _guarded_anywhere(state.statement):
            raise Unscoped(
                "a session reads for a user (db.read(user=…)) or names why it reads as the "
                "server (db.read(unscoped=…))"
            )
        return
    user_id = access.get("user")
    if user_id is None:
        return
    state.statement = _woven(state.statement, user_id)


# ---- What a user's session writes (§7.6) ----

# Written on everyone's behalf by whatever request touches them: Activity's entries (S10.8),
# alerts (S12.11) and emails waiting to go out (S16.2), whoever's change set them off.
KEPT_BY_SERVER = {"Activity", "Alert", "QueuedEmail"}


def _checked(obj) -> tuple[Table, Seen] | None:
    table = inspect(obj).mapper.local_table
    how = table.info.get("seen")
    if how is None or table.name in KEPT_BY_SERVER or not access_views.has_view(table):
        return None
    return table, how


def _held(session: Session, table: Table, item_id: str, user_id: str) -> tuple | None:
    v = access_views.access_table(table)
    return session.execute(
        select(*(v.c[p] for p in access_views.PERMISSIONS)).where(
            v.c.targetId == item_id, v.c.userId == user_id
        )
    ).first()


def _refuse(table: Table, wants: str):
    from ..errors import Problem

    return Problem(
        403, "write-refused", f"This change needs {wants} on a {table.name} the user cannot."
    )


@event.listens_for(Session, "before_flush")
def _check_changes(session: Session, flush_context, instances) -> None:
    """A change of a record needs `writable` on it, `configurable` when a setting changes,
    `deletable` when it is deleted, asked of its view as it stands before the change."""
    user_id = user_of(session)
    if user_id is None:
        return
    session.info.setdefault("new", []).extend(o for o in session.new if _checked(o))
    for obj in list(session.dirty) + list(session.deleted):
        found = _checked(obj)
        if found is None or (not session.is_modified(obj) and obj not in session.deleted):
            continue
        table, how = found
        state = inspect(obj)
        changed = {a.key for a in state.attrs if a.history.has_changes()}
        if obj in session.deleted or (
            "deletedAt" in changed and state.attrs.deletedAt.history.deleted == [None]
        ):
            wants = "deletable"
        elif changed & set(how.settings):
            wants = "configurable"
        else:
            wants = how.writes
        held = _held(session, table, obj.id, user_id)
        if held is None or not held[access_views.PERMISSIONS.index(wants)]:
            raise _refuse(table, wants)


@event.listens_for(Session, "before_commit")
def _check_new(session: Session) -> None:
    """A record made in the transaction needs `writable` on itself once everything made with
    it is in (a gift with its people): a child its parent's, a root its maker as owner, a share
    its item's `shareable`. One deleted again before the commit asks nothing."""
    user_id = user_of(session)
    if user_id is None:
        return
    session.flush()
    for obj in session.info.pop("new", []):
        table, how = _checked(obj)
        if getattr(obj, "deletedAt", None) is not None:
            continue
        held = _held(session, table, obj.id, user_id)
        if held is None or not held[access_views.PERMISSIONS.index(how.writes)]:
            raise _refuse(table, how.writes)
