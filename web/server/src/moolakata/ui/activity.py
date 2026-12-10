"""Activity (requirements S10.8): the changes worth showing, newest first, each naming who
made it and what it is about, to the people concerned: the owner, those an item is shared
with, and admins for users, groups and Settings. Amounts are never named (R3.8)."""

import datetime as dt
import json
import string

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import and_, exists, or_, select

from .. import ids
from ..store import access_views, scoping
from ..store.entities.accounts import Account
from ..store.entities.core import Activity
from ..store.entities.sharing import Portfolio
from ..store.entities.users import Group, User
from ..store.sortings import ordered
from .conventions import ExactRoute, Model, Page, Paging
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["activity"])

TEXT = {
    "signin": "{actor} signed in",
    "signout": "{actor} signed out",
    "signin.failed": "A sign-in as {subject} failed",
    "signin.locked": "{subject} was locked after too many failed sign-ins",
    "signin.recovery-code": "{actor} signed in with a two-step recovery code",
    "user.created-first-admin": "{actor} set up the first admin account",
    "user.invited": "{actor} invited {subject}",
    "user.invitation-resent": "{actor} sent {subject} a new invitation",
    "user.joined": "{actor} joined",
    "user.updated": "{actor} changed {fields} of {subject}",
    "user.deactivated": "{actor} made {subject} inactive",
    "user.reactivated": "{actor} made {subject} active again",
    "user.reactivation-asked": "{actor} asked to be made active again",
    "user.password-changed": "{actor} changed their password",
    "user.password-reset": "{actor} reset their password",
    "user.email-changed": "{actor} changed their email address",
    "signup.requested": "{name} asked for an account",
    "signup.approved": "{actor} approved {subject}'s request for an account",
    "signup.rejected": "{actor} turned down {name}'s request for an account",
    "user.two-step-on": "{actor} turned on two-step sign-in",
    "user.two-step-off": "{actor} turned off two-step sign-in",
    "user.two-step-reset": "{actor} turned off two-step sign-in for {subject}",
    "user.recovery-codes": "{actor} made new two-step recovery codes",
    "profile.updated": "{actor} changed {fields} in their profile",
    "group.created": "{actor} made the group {subject}",
    "group.updated": "{actor} changed {fields} of the group {subject}",
    "group.members": "{actor} changed the members of {subject}",
    "settings.changed": "{actor} changed {fields} in Settings",
    "prices.source-added": "{actor} added the price source {source}",
    "prices.source-changed": "{actor} changed {fields} of the price source {source}",
    "prices.source-removed": "{actor} removed the price source {source}",
    "key.made": "A master key was made on the host ({fingerprint})",
    "key.made-welcome": "The welcome made the master key ({fingerprint})",
    "key.fingerprint-shown": "The master key's fingerprint was read on the host",
    "key.unlocked": "The server was unlocked with the recovery phrase ({fingerprint})",
    "key.unlock-refused": "An unlock from the host was refused",
    "key.verified": "The master key's recovery phrase was confirmed on the host ({fingerprint})",
    "key.verify-failed": "A recovery phrase typed on the host did not match ({fingerprint})",
    "key.checked": "{actor} confirmed the recovery phrase with Verify key ({fingerprint})",
    "key.check-failed": "{actor} typed a phrase into Verify key that isn't this server's key",
    "key.rotated": "The master key was rotated on the host ({from} → {to})",
    "keys.tested": "{actor} tested key storage",
    "keys.reencrypt-scheduled": "{actor} scheduled a re-encryption for the next restart",
    "keys.reencrypt-cancelled": "{actor} cancelled the re-encryption scheduled",
    "keys.reencrypted": "The data key was replaced: the database and secrets are re-encrypted",
    "keys.copy-removed": "{actor} removed the copy {name}",
    "keys.previous-forgotten": "{actor} forgot the previous key {key}",
    "db.shell": "The database was opened for maintenance on the host",
    "db.backup": "A backup was made on the host ({name})",
    "db.verify-backup": "A backup was checked on the host ({name})",
    "db.restore": "A backup was restored on the host ({name})",
    "db.restore-checked": "After the restore: {receipts} and {secrets} don't open",
    "connector.confirmed": "{actor} confirmed the connector's pairing",
    "connector.address-changed": "The connector reports from a new address ({from} → {to})",
    "connector.address-accepted": "{actor} accepted the connector's new address ({to})",
    "signin.new-address": "{actor} signed in from an address not used in the last 30 days",
    "files.orphans-removed": "{actor} removed {files} files no record names",
    "backups.started": "{actor} started a backup",
    "files.pruned": "{actor} pruned {files} files",
    "account.created": "{actor} made the account {subject}",
    "account.updated": "{actor} changed {fields} of {subject}",
    "account.closed": "{actor} closed {subject}",
    "account.reopened": "{actor} reopened {subject}",
    "account.deleted": "{actor} deleted {subject}",
    "account.imported": "{actor} imported {added_txns} into {subject}",
    "account.balance-typed": "{actor} typed a balance for {subject}",
    "account.balance-adjusted": "{actor} adjusted the balance of {subject}",
    "account.reconciled": "{actor} reconciled {subject} with a statement",
    "transaction.updated": "{actor} changed {fields} of a transaction in {subject}",
    "transaction.deleted": "{actor} deleted a transaction in {subject}",
    "transaction.categorised": "{actor} changed the category of {count_txns} in {subject}",
    "account.corporate-action": "{actor} recorded a {name} in {subject}",
    "rule.created": "{actor} added a categorisation rule",
    "tag.renamed": "{actor} renamed a tag",
    "rule.updated": "{actor} changed a categorisation rule",
    "rule.moved": "{actor} reordered their categorisation rules",
    "rule.deleted": "{actor} deleted a categorisation rule",
    "rules.applied": "{actor}'s rules set {count_txns}",
    "portfolio.created": "{actor} made the portfolio {subject}",
    "portfolio.updated": "{actor} changed {fields} of the portfolio {subject}",
    "portfolio.deleted": "{actor} deleted the portfolio {subject}",
    "receipts.reread": "{actor} asked for every receipt to be read again",
    "receipt.uploaded": "{actor} uploaded a receipt",
    "receipt.attached": "{actor} attached a receipt to a transaction in {subject}",
    "receipt.deleted": "{actor} deleted a receipt",
    "loan.payment": "{actor} recorded a payment on {subject}",
    "loan.plan-saved": "{actor} saved a payoff plan for {subject}",
    "gift-plan.made": "{actor} made the gift plan {subject}",
    "gift-plan.changed": "{actor} changed {changes} of the gift plan {subject}",
    "gift-plan.deleted": "{actor} deleted the gift plan {subject}",
    "gift-plan.budget": "{actor} set {budget} of the gift plan {subject}",
    "gift.made": "{actor} added the gift “{gift}”{within}",
    "gift.changed": "{actor} changed {changes} of the gift “{gift}”{within}",
    "gift.put-in": "{actor} put the gift “{gift}” into {subject}",
    "gift.taken-out": "{actor} took the gift “{gift}” out of {subject}",
    "gift.deleted": "{actor} deleted the gift “{gift}”{within}",
    "gift.purchase-linked": "{actor} linked a purchase in {subject} to a gift",
    "person.share-asked": "{actor} asked for a private person to be shared",
    "person.joined": "{actor} joined a linked server's user to a person here",
    "relationship.saved": "{actor} saved a relationship",
    "relationship.confirmed": "{actor} confirmed a marriage",
    "option.traded": "{actor} recorded a trade in {subject}",
    "strategy.grouped": "{actor} grouped legs as a strategy in {subject}",
    "option.adjusted": "{actor} adjusted options in {subject} after a corporate action",
    "token.created": "{actor} made an access token, {name}",
    "token.revoked": "{actor} revoked the access token {name}",
    "email.opened": "{actor} opened a written email to {to}: {subject_line}",
    "link.invited": "{actor} made an invitation for another server",
    "link.requested": "{actor} asked to link with {subject}",
    "link.request-received": "Another server asked to link with this one",
    "link.approved": "{actor} approved the link with {subject}",
    "link.paused": "{actor} paused the link with {subject}",
    "link.resumed": "{actor} resumed the link with {subject}",
    "link.ended": "{actor} ended the link with {subject}",
    "link.ended-by-peer": "The link with {subject} was ended on its side",
    "link.pulled": "{subject} sent {count} changed items{shares}",
    "link.served": "This server sent {subject} {count} changed items{shares}",
    "link.pull-asked": "{actor} asked {subject} for its changes now",
    "link.copy-key-made": "{actor} created the access key of the linked copy from {subject}",
    "link.copy-unlocked": "{actor} unlocked the linked copy from {subject}",
    "link.viewed": "{actor} viewed what {subject} shares",
    "link.copy-unlock-failed": "{actor} gave wrong words for the linked copy from {subject}",
    "link.copy-locked": "{actor} locked the linked copy from {subject} ({why})",
    "link.copy-reset": "{actor} reset the linked copy from {subject}",
    "link.certificate-accepted": "{actor} accepted the new certificate of {subject}",
    "mcp.called": "{actor}'s access token {name} read {tool}",
    "wallet.changed": "{actor} changed the keys and addresses {subject} watches",
    "option.settled": "{actor} recorded an option's expiry, assignment or exercise in {subject}",
    "donation.recorded": "{actor} recorded a donation",
    "tax-book.created": "{actor} made a tax book",
    "529.contribution": "{actor} recorded a contribution to {subject}",
    "item.added": "{actor} added an item to {subject}",
    "item.changed": "{actor} changed an item in {subject}",
    "item.deleted": "{actor} deleted an item from {subject}",
    "item.sold": "{actor} recorded the sale of an item in {subject}",
    "projection.created": "{actor} made the projection {subject}",
    "projection.updated": "{actor} changed {fields} of the projection {subject}",
    "projection.activated": "{actor} made {subject} the active plan",
    "projection.deleted": "{actor} deleted the projection {subject}",
    "profile.assumptions": "{actor} changed their assumptions for projections",
    "settings.tax-tables": "{actor} corrected {fields} in the tax tables",
    "budget.created": "{actor} made the budget {subject}",
    "budget.updated": "{actor} changed {fields} of the budget {subject}",
    "budget.planned": "{actor} changed the plan of the budget {subject}",
    "budget.deleted": "{actor} deleted the budget {subject}",
    "budget.reviewed": "{actor} marked a month of the budget {subject} reviewed",
    "budget.activated": "{actor} made {subject} the budget they follow",
    "budget.moved": "{actor} moved money between categories in the budget {subject}",
    "budget.move-deleted": "{actor} deleted a move in the budget {subject}",
    "budget.left-out": "{actor} left a transaction out of the budget {subject}",
    "budget.counted-again": "{actor} counted a transaction in the budget {subject} again",
    "budget.landed": "{actor} said where money landed in the budget {subject}'s savings goes",
    "reimbursement.paired": "{actor} paired a payback with reimbursable spending in {subject}",
    "reimbursement.unpaired": "{actor} unpaired a payback in {subject}",
    "share.given": "{actor} shared {subject} with {grantee} ({allow})",
    "share.changed": "{actor} changed {grantee}'s access to {subject} ({allow})",
    "share.removed": "{actor} stopped sharing {subject} with {grantee}",
    "category.added": "{actor} added the category {name}",
    "category.renamed": "{actor} renamed the category {from} to {to}",
    "category.moved": "{actor} moved the category {name} from {from} to {to}",
    "category.kind": "{actor} made {name} a {to} category (it was {from})",
    "category.tax-tag": "{actor} changed {name}'s tax tag from {from} to {to}",
    "category.retention": "{actor} set how long {name}'s receipts are kept to {to} (it was {from})",
    "category.deleted": "{actor} deleted the category {name}",
    "category.merged": "{actor} merged the category {name} into {to}{children}",
}
FIELD_NAMES = {
    "displayName": "the name",
    "reimbursable": "what is to be paid back",
    "owedBy": "who pays it back",
    "categoryId": "the category",
    "category": "the category",
    "amount": "the amount",
    "date": "the date",
    "payee": "the payee",
    "memo": "the memo",
    "timeZone": "the time zone",
    "lotMethod": "the lot method",
    "keptBy": "how it is kept current",
    "apiKey": "the key",
    "enabled": "on or off",
    "preference": "the order",
    "name": "the name",
    "active": "the active switch",
    "closedOn": "the closed date",
}


class ActivityItem(Model):
    id: str
    at: dt.datetime
    kind: str
    # Who did it, as they were named, System for the server's own work (S10.1.10), and what
    # through: a connector or an access token acting as its user, or the host (S10.8).
    actorId: str
    actorName: str
    actorAvatar: str | None
    system: bool
    via: str | None
    subjectKind: str | None
    subjectId: str | None
    text: str


class Newer(Model):
    count: int


def _fields(detail: dict) -> str:
    names = [FIELD_NAMES.get(f, f) for f in detail.get("fields", [])]
    if not names:
        return "details"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _count(n: int, noun: str) -> str:
    """A count and its noun, one of it said singular."""
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _txns(n: int, adjective: str = "") -> str:
    return _count(n, f"{adjective}transaction")


def _children(rows: list[dict]) -> str:
    """A merged category's own categories: each merged into one of the target's, or moved."""
    if not rows:
        return ""
    said = [
        f"{r['name']} into {r['into']}" if r.get("into") else f"{r['name']} moved" for r in rows
    ]
    return " (" + "; ".join(said) + ")"


def render(a: Activity, names: dict[tuple[str, str], str]) -> str:
    """An entry's words: its kind's template, each value it names worked out from the entry.
    Only the values the template names are worked out, each from what every writer of a kind
    that names it records, so none needs a default."""
    detail = json.loads(a.detail)
    values = {
        "actor": lambda: names[("user", a.actorId)],
        # A gift plan's entries name it as it was named then (S7.8.8).
        "subject": lambda: names.get(
            (a.subjectKind or "", a.subjectId or ""), detail.get("plan") or "something"
        ),
        "gift": lambda: detail["gift"],
        "budget": lambda: detail["budget"],
        "within": lambda: f" in {detail['plan']}" if detail.get("plan") else "",
        "changes": lambda: _changes(detail.get("changes") or []),
        "grantee": lambda: names.get(
            (detail.get("granteeKind", ""), detail.get("granteeId", "")), "someone"
        ),
        "fields": lambda: _fields(detail),
        "count": lambda: detail["count"],
        "allow": lambda: detail["allow"],
        "count_txns": lambda: _txns(detail["count"]),
        "added_txns": lambda: _txns(detail["added"], "new "),
        "source": lambda: detail["source"],
        "fingerprint": lambda: detail["fingerprint"],
        "from": lambda: detail["from"],
        "to": lambda: detail["to"],
        "subject_line": lambda: detail["subject"],
        "name": lambda: detail["name"],
        "tool": lambda: detail["tool"].replace("_", " "),
        "why": lambda: detail["why"],
        "files": lambda: f"{detail['files']:,}",
        "key": lambda: detail["key"],
        "receipts": lambda: _count(detail["receipts"], "receipt"),
        "secrets": lambda: _count(detail["secrets"], "secret"),
        "shares": lambda: (": " + "; ".join(detail["shares"])) if detail.get("shares") else "",
        "children": lambda: _children(detail.get("children") or []),
    }
    template = TEXT.get(a.kind, "{actor}: " + a.kind)
    return template.format(**{k: values[k]() for k in _named(template)})


def _changes(said: list) -> str:
    """What a change made of each field (S7.8.8): its label, and what it was and became unless
    it is an amount (R3.8)."""
    parts = [
        label if was is None and now is None else f"{label} from {was or 'none'} to {now or 'none'}"
        for label, was, now in said
    ]
    if not parts:
        return "nothing"
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _named(template: str) -> set[str]:
    """The values a template names."""
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def _visible(s, c: Caller):
    """Entries the caller may see (S10.8), as Activity's access view says: their own, about
    them, about whatever they read, the one that says a share with them was removed, and for
    admins those about users, groups, links, Settings and keys."""
    v = access_views.access_table(Activity.__mapper__.local_table)
    return exists().where(v.c.targetId == Activity.id, v.c.userId == c.id)


def _filtered(q, account: str | None, person: str | None, plan: str | None = None):
    """The list's filters: entries about an account or a gift plan (its page's, S7.8.8), or
    done by a person."""
    if account:
        q = q.where(Activity.subjectKind == "account", Activity.subjectId == account)
    if plan:
        q = q.where(Activity.subjectKind == "gift-plan", Activity.subjectId == plan)
    if person:
        q = q.where(Activity.actorId == person)
    return q


@router.get("/activity", response_model=Page[ActivityItem])
def list_activity(
    request: Request,
    c: Caller = Depends(caller),
    paging: Paging = Depends(),
    account: str | None = None,
    person: str | None = None,
    plan: str | None = None,
):
    with server(request).db.read(user=c.id) as s:
        q = _filtered(select(Activity).where(_visible(s, c)), account, person, plan)
        page, total = paging.query(s, ordered(q, "default"))
        names = _names(s, page)
        avatars = dict(
            s.execute(ordered(select(User.id, User.avatar), "default", model=User)).all()
        )
        return paging.wrap(
            [
                ActivityItem(
                    id=a.id,
                    at=a.at,
                    kind=a.kind,
                    actorId=a.actorId,
                    actorName=names[("user", a.actorId)],
                    actorAvatar=avatars.get(a.actorId),
                    system=a.actorId == ids.SYSTEM,
                    via=a.via,
                    subjectKind=a.subjectKind,
                    subjectId=a.subjectId,
                    text=render(a, names),
                )
                for a in page
            ],
            total,
        )


@router.get("/activity/newer", response_model=Newer)
def newer(
    request: Request,
    c: Caller = Depends(caller),
    since: str = Query(...),
    account: str | None = None,
    person: str | None = None,
    plan: str | None = None,
):
    """How many entries arrived after one the page shows: the +N new pill (S12.1.3), of those
    the list's filters keep."""
    with server(request).db.read(user=c.id) as s:
        first = s.get(Activity, since)
        if first is None:
            return Newer(count=0)
        q = select(Activity.id).where(
            _visible(s, c),
            or_(Activity.at > first.at, and_(Activity.at == first.at, Activity.id > first.id)),
        )
        q = _filtered(q, account, person, plan)
        return Newer(count=len(s.scalars(q).all()))


def _names(s, rows: list[Activity]) -> dict[tuple[str, str], str]:
    """What the entries name, as they were named: read as the server, since an entry the
    reader sees may name what they no longer read (a share removed, S10.8)."""
    from ..store.entities.budgets import Budget
    from ..store.entities.education import Person
    from ..store.entities.giving import GivingPlan
    from ..store.entities.links import Link
    from ..store.entities.projections import Projection
    from ..store.entities.taxes import TaxBook

    def read(*cols, where=None):
        q = select(*cols) if where is None else select(*cols).where(where)
        return s.execute(scoping.unscoped(q, "the names Activity's entries give")).all()

    def ids(kind):
        return {a.subjectId for a in rows if a.subjectKind == kind}

    names: dict[tuple[str, str], str] = {}
    for i, n in read(User.id, User.displayName):
        names[("user", i)] = n
    for i, n in read(Group.id, Group.name):
        names[("group", i)] = n
    for kind, e in (
        ("account", Account),
        ("portfolio", Portfolio),
        ("projection", Projection),
        ("budget", Budget),
        ("person", Person),
    ):
        for i, n, gone in read(e.id, e.name, e.deletedAt, where=e.id.in_(ids(kind))):
            if kind not in ("person",) or gone is None:
                names[(kind, i)] = n
    for i, h, p in read(Link.id, Link.householdName, Link.peerName, where=Link.id.in_(ids("link"))):
        # A link is named as its server, unique among them, as Settings › Linked Servers
        # lists it (S11.8); before its first directory, "another server".
        names[("link", i)] = p or h or "another server"
    # The other kinds that are shared (S10.3), named as the Share dialog names them; one
    # deleted since is "something". A gift plan's entry names it itself (`detail.plan`).
    for kind, e in (("giving-plan", GivingPlan), ("tax-book", TaxBook)):
        for i, year in read(e.id, e.year, where=and_(e.id.in_(ids(kind)), e.deletedAt.is_(None))):
            names[(kind, i)] = f"the {kind.replace('-', ' ')} for {year}"
    return names
