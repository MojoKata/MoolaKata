"""The System user (requirements S10.1.10, docs/schema.md §4.1): every column that names who did
something names someone, the server's own work System. System is seeded; the columns always set
become NOT NULL, those of an event (a deletion, a confirmation, an end) are set exactly when it
happened, and a user's person is optional for System alone.

SQLite can't change a column's NOT NULL or a CHECK in place, so each table is rebuilt as 0002
rebuilt them: the new table made from the old one's SQL, the rows copied, the old table dropped,
the new one renamed, its indexes made again. A row written before System, with no one named,
is named System. Migrations run with foreign keys off and the views dropped (store/migrate.py).

Revision: 0086
Follows: 0085
"""

import datetime as dt

from alembic import op

revision = "0086"
down_revision = "0085"
branch_labels = None
depends_on = None

SYSTEM = "User_" + "0" * 26
OLD_BY = 'CHECK ("deletedAt" IS NOT NULL OR "deletedById" IS NULL)'
NEW_BY = 'CHECK (("deletedAt" IS NULL) = ("deletedById" IS NULL))'
# The columns always set, by table.
ALWAYS = {
    "AccountShare": ("createdById",),
    "Activity": ("actorId",),
    "Anchor": ("createdById",),
    "BudgetMove": ("createdById",),
    "BudgetReview": ("reviewedById",),
    "BudgetShare": ("createdById",),
    "Category": ("createdById",),
    "Connector": ("pairedById",),
    "CorporateAction": ("createdById",),
    "GivingPlanShare": ("createdById",),
    "Improvement": ("createdById",),
    "Item": ("createdById",),
    "ItemValuation": ("createdById",),
    "Link": ("createdById",),
    "PayoffPlan": ("createdById",),
    "Person": ("ownerId",),
    "PersonShare": ("createdById",),
    "PortfolioShare": ("createdById",),
    "PriceSource": ("createdById",),
    "ProjectionShare": ("createdById",),
    "ReceiptLink": ("linkedById",),
    "Reimbursement": ("createdById",),
    "ResidencePeriod": ("createdById",),
    "Secret": ("setById",),
    "Setting": ("updatedById",),
    "TaxBookAccount": ("addedById",),
    "TaxBookChange": ("madeById",),
    "TaxBookShare": ("createdById",),
    "TaxFigure": ("changedById",),
    "Transaction": ("createdById",),
}
# An event's who, set exactly when its when is: (when, who, the CHECK's name), by table.
EVENTS = {
    "Connector": (
        ("confirmedAt", "confirmedById", "confirmed_by"),
        ("endedAt", "endedById", "ended_by"),
    ),
    "Link": (
        ("approvedAt", "approvedById", "approved_by"),
        ("copyKeyAt", "copyKeyById", "copy_key_by"),
    ),
    "Receipt": (("filePrunedAt", "filePrunedById", "file_pruned_by"),),
    "Reconciliation": (("finishedAt", "finishedById", "finished_by"),),
    "SignupRequest": (("decidedAt", "decidedById", "decided_by"),),
    "TaxBookChange": (("settledAt", "settledById", "settled_by"),),
}
USER_CHECK = (
    f"(id = '{SYSTEM}') = (\"personId\" IS NULL) AND (id != '{SYSTEM}' OR "
    '("passwordHash" IS NULL AND "twoStepAt" IS NULL AND email IS NULL AND "linkId" IS NULL))'
)


def _event_check(table: str, at: str, by: str, name: str) -> str:
    return f'CONSTRAINT "ck_{table}_{name}" CHECK (("{at}" IS NULL) = ("{by}" IS NULL))'


def rebuilt_sql(name: str, sql: str) -> str:
    """The table's CREATE statement under a temporary name, with its who-columns' rules."""
    out = sql.replace(OLD_BY, NEW_BY)
    for col in ALWAYS.get(name, ()):
        was = f'\n\t"{col}" TEXT,'
        n, out = out.count(was), out.replace(was, f'\n\t"{col}" TEXT NOT NULL,')
        if n != 1:
            raise RuntimeError(f"{name}.{col}: unexpected declaration")
    added = [_event_check(name, *e) for e in EVENTS.get(name, ())]
    if name == "User":
        was = '\n\t"personId" TEXT NOT NULL'
        n, out = out.count(was), out.replace(was, '\n\t"personId" TEXT')
        if n != 1:
            raise RuntimeError("User.personId: unexpected declaration")
        added.append(f'CONSTRAINT "ck_User_system" CHECK ({USER_CHECK})')
    if added:
        end = out.rindex("\n)")
        out = out[:end] + "".join(f", \n\t{c}" for c in added) + out[end:]
    head = f'CREATE TABLE "{name}" ('
    if not out.startswith(head) or out == sql:
        raise RuntimeError(f"{name}: unexpected declarations")
    return f'CREATE TABLE "_new_{name}" (' + out[len(head) :]


def _value(name: str, column: str) -> str:
    """What a row copies into a column: a who left empty named System."""
    quoted = f'"{column}"'
    if column in ALWAYS.get(name, ()):
        return f"coalesce({quoted}, '{SYSTEM}')"
    pairs = dict((by, at) for at, by, _ in EVENTS.get(name, ()))
    pairs["deletedById"] = "deletedAt"
    if column in pairs:
        named = f"coalesce({quoted}, '{SYSTEM}')"
        return f'CASE WHEN "{pairs[column]}" IS NULL THEN NULL ELSE {named} END'
    return quoted


def upgrade() -> None:
    conn = op.get_bind()
    named = set(ALWAYS) | set(EVENTS) | {"User"}
    tables = conn.exec_driver_sql(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name"
    ).fetchall()
    for name, sql in tables:
        if OLD_BY not in sql and name not in named:
            continue
        indexes = conn.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? "
            "AND sql IS NOT NULL",
            (name,),
        ).fetchall()
        columns = [
            r[1]
            for r in conn.exec_driver_sql(f'PRAGMA table_xinfo("{name}")').fetchall()
            if r[6] == 0  # stored, not generated
        ]
        listed = ", ".join(f'"{c}"' for c in columns)
        values = ", ".join(_value(name, c) for c in columns)
        conn.exec_driver_sql(rebuilt_sql(name, sql))
        # The names come from sqlite_master, not from input.
        copy = f'INSERT INTO "_new_{name}" ({listed}) SELECT {values} FROM "{name}"'  # noqa: S608
        conn.exec_driver_sql(copy)
        conn.exec_driver_sql(f'DROP TABLE "{name}"')
        conn.exec_driver_sql(f'ALTER TABLE "_new_{name}" RENAME TO "{name}"')
        for (index_sql,) in indexes:
            conn.exec_driver_sql(index_sql)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    conn.exec_driver_sql(
        'INSERT INTO "User" (id, username, "displayName", active, version, "createdAt", '
        '"updatedAt") VALUES (?, ?, ?, 1, 1, ?, ?)',
        (SYSTEM, "system", "System", stamp, stamp),
    )


def downgrade() -> None:
    raise NotImplementedError("MoolaKata migrates forward only; restore a backup to go back")
