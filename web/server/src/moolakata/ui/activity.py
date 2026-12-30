"""Activity (requirements S10.8): the changes worth showing, newest first, each naming who
made it and what it is about, to the people concerned: the owner, those an item is shared
with, and admins for users, groups and Settings. Amounts are never named (R3.8)."""

import datetime as dt
import json
import string
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import and_, exists, false, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from .. import ids, user_zones
from ..releases.catalog import named
from ..store import access_views, scoping
from ..store.entities.accounts import Account
from ..store.entities.core import Activity
from ..store.entities.sharing import Portfolio
from ..store.entities.users import Group, User
from ..store.sortings import ordered
from . import listfilter
from .conventions import ExactRoute, Model, OutOfDate, Page, Paging, out_of_date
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
    "key.made-welcome": "The welcome made the master key ({fingerprint})",
    "key.fingerprint-shown": "The master key's fingerprint was read on the host",
    "key.unlocked": "The server was unlocked with the recovery phrase ({fingerprint})",
    "key.unlock-refused": "An unlock from the host was refused",
    "key.verified": "The master key's recovery phrase was confirmed on the host ({fingerprint})",
    "key.verify-failed": "A recovery phrase typed on the host did not match ({fingerprint})",
    "key.checked": "{actor} confirmed the recovery phrase with Verify key ({fingerprint})",
    "key.check-failed": "{actor} typed a phrase into Verify key that is not this server's key",
    "key.rotated": "The master key was rotated on the host ({from} → {to})",
    "keys.tested": "{actor} tested key storage",
    "keys.reencrypt-scheduled": "{actor} scheduled a re-encryption for the next restart",
    "keys.reencrypted": "The data key was replaced: the database and secrets are re-encrypted",
    "keys.copy-removed": "{actor} removed the copy {name}",
    "keys.previous-forgotten": "{actor} forgot the previous key {key}",
    "db.shell": "The database was opened for maintenance on the host",
    "db.backup": "A backup was made on the host ({name})",
    "db.verify-backup": "A backup was checked on the host ({name})",
    "db.restore": "A backup was restored on the host ({name})",
    "db.restore-checked": "After the restore: {documents} and {secrets} do not open",
    "connector.confirmed": "{actor} confirmed the connector's pairing",
    "connector.address-changed": "The connector reports from a new address ({from} → {to})",
    "connector.address-accepted": "{actor} accepted the connector's new address ({to})",
    "courier.pairing": "{actor} made a pairing code for Courier",
    "courier.paired": "Courier answered the pairing code ({fingerprint})",
    "courier.confirmed": "{actor} confirmed Courier's pairing",
    "courier.unpaired": "{actor} unpaired Courier",
    "courier.replaced": "Courier's pairing was replaced by another",
    "courier.credential-sealed": "{actor} sealed a credential for Courier",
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
    "account.balance-adjusted": "{actor} adjusted the balance of {subject}: {note}",
    "account.reconciled": "{actor} reconciled {subject} with a statement",
    "transaction.updated": "{actor} changed {fields} of a transaction in {subject}",
    "transaction.deleted": "{actor} deleted a transaction in {subject}",
    "transaction.categorized": "{actor} changed the category of {count_txns} in {subject}",
    "account.corporate-action": "{actor} recorded a {name} in {subject}",
    "rule.created": "{actor} added a categorization rule",
    "tag.renamed": "{actor} renamed a tag",
    "rule.updated": "{actor} changed a categorization rule",
    "rule.moved": "{actor} reordered their categorization rules",
    "rule.deleted": "{actor} deleted a categorization rule",
    "rules.applied": "{actor}'s rules set {count_txns}",
    "portfolio.created": "{actor} made the portfolio {subject}",
    "portfolio.updated": "{actor} changed {fields} of the portfolio {subject}",
    "portfolio.deleted": "{actor} deleted the portfolio {subject}",
    "documents.reread": "{actor} asked for every document to be read again",
    "document.uploaded": "{actor} uploaded a document",
    "document.attached": "{actor} attached a document to a transaction in {subject}",
    "documents.attached": "{actor} attached {documents} to {count_txns} in {subject}",
    "document.deleted": "{actor} deleted a document",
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
    "email.opened": "{actor} opened a kept email to {to}: {email_kind}",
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
    "release.uploaded": "{actor} uploaded {release} into the releases",
    "link.release-picked": "{actor} chose {release} for the linked copy from {subject}",
    "release.removed": "{actor} removed {release} from the releases",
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
    "settings.bitcoin-models": "{actor} corrected {fields} in the bitcoin models",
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
    "category.retention": (
        "{actor} set how long {name}'s documents are kept to {to} (it was {from})"
    ),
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
    # What it affected, as it is named now (an account, a person, a group), for its column on
    # the Activity screen; none where the entry is about no record, or one the reader can't name.
    subjectName: str | None
    text: str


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
        "grantee": lambda: names.get((detail["granteeKind"], detail["granteeId"]), "someone"),
        "fields": lambda: _fields(detail),
        "count": lambda: detail["count"],
        "allow": lambda: detail["allow"],
        "count_txns": lambda: _txns(detail["count"]),
        "added_txns": lambda: _txns(detail["added"], "new "),
        "source": lambda: detail["source"],
        "fingerprint": lambda: detail["fingerprint"],
        "from": lambda: detail["from"],
        "to": lambda: detail["to"],
        "email_kind": lambda: detail["emailKind"],
        "name": lambda: detail["name"],
        "tool": lambda: detail["tool"].replace("_", " "),
        "why": lambda: detail["why"],
        # Attested or not (S11.8), never by the product's name: *version 1.6.0 (attested)*.
        "release": lambda: named(
            detail["version"], bool(detail.get("attested")), detail.get("build")
        ),
        "note": lambda: detail["note"],
        "files": lambda: f"{detail['files']:,}",
        "key": lambda: detail["key"],
        "documents": lambda: _count(detail["documents"], "document"),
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


FILTER = listfilter.FILTER


@router.get("/activity", response_model=Page[ActivityItem])
def list_activity(
    request: Request,
    c: Caller = Depends(caller),
    paging: Paging = Depends(),
    account: str | None = None,
    person: str | None = None,
    plan: str | None = None,
    filter: str | None = FILTER,
):
    with server(request).db.read(user=c.id) as s:
        q = _filtered(select(Activity).where(_visible(s, c)), account, person, plan)
        q = _columns(s, c, q, filter)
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
                    subjectName=names.get((a.subjectKind or "", a.subjectId or "")),
                    text=render(a, names),
                )
                for a in page
            ],
            total,
        )


@router.get("/activity/newer", response_model=OutOfDate)
def newer(
    request: Request,
    c: Caller = Depends(caller),
    cursorToken: str = Query(..., max_length=64),
    account: str | None = None,
    person: str | None = None,
    plan: str | None = None,
    filter: str | None = FILTER,
):
    """Whether entries the list's filters keep arrived after its result was first read: the
    reload tool over the list (S12.20.1.1)."""
    with server(request).db.read(user=c.id) as s:
        q = _filtered(select(Activity).where(_visible(s, c)), account, person, plan)
        q = _columns(s, c, q, filter)
        return out_of_date(s, q, cursorToken)


def _names(s, rows: list[Activity], every: bool = False) -> dict[tuple[str, str], str]:
    """What the entries name, as they were named: read as the server, since an entry the
    reader sees may name what they no longer read (a share removed, S10.8); `every` names
    all there is, for a filter by name."""
    from ..store.entities.budgets import Budget
    from ..store.entities.education import Person
    from ..store.entities.giving import GivingPlan
    from ..store.entities.links import Link
    from ..store.entities.projections import Projection
    from ..store.entities.taxes import TaxBook

    def read(*cols, where=None):
        q = select(*cols) if where is None else select(*cols).where(where)
        return s.execute(scoping.unscoped(q, "the names Activity's entries give")).all()

    def among(e, kind):
        return None if every else e.id.in_({a.subjectId for a in rows if a.subjectKind == kind})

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
        for i, n, gone in read(e.id, e.name, e.deletedAt, where=among(e, kind)):
            if kind not in ("person",) or gone is None:
                names[(kind, i)] = n
    # A document shared (S9.6) by its file's name, as its Share dialog names it.
    from ..store.entities.documents import Document

    for i, n, gone in read(
        Document.id, Document.fileName, Document.deletedAt, where=among(Document, "document")
    ):
        if gone is None:
            names[("document", i)] = n
    for i, h, p in read(Link.id, Link.householdName, Link.peerName, where=among(Link, "link")):
        # A link is named as its server, unique among them, as Settings › Linked Servers
        # lists it (S11.8); before its first directory, "another server".
        names[("link", i)] = p or h or "another server"
    # The other kinds that are shared (S10.3), named as the Share dialog names them; one
    # deleted since is "something". A gift plan's entry names it itself (`detail.plan`).
    for kind, e in (("giving-plan", GivingPlan), ("tax-book", TaxBook)):
        live = e.deletedAt.is_(None)
        which = among(e, kind)
        for i, year in read(e.id, e.year, where=live if which is None else and_(which, live)):
            names[(kind, i)] = f"the {kind.replace('-', ' ')} for {year}"
    return names


# ---------- the grid's column filters ----------


def _fixed_words(template: str) -> str:
    """A template's own words, without the values it names: `{actor} signed in` is `signed in`."""
    said = "".join(literal for literal, *_ in string.Formatter().parse(template))
    return " ".join(said.split()).strip(" :")


# Each kind of entry's own words, which Action's filter matches (S12.2.13).
WORDS = {kind: _fixed_words(t) for kind, t in TEXT.items()}


def _columns(s, c: Caller, q, text: str | None):
    """The list's column filters (S12.2.13): When by the day in the reader's time zone,
    Affected by what an entry is about (a kind, or one of a kind), and Action by its kind's own
    words or the name of what it is about."""
    if not text:
        return q

    def affected(values: list) -> ColumnElement:
        held = []
        for v in values:
            kind, _, item = v.partition(":")
            held.append(
                and_(Activity.subjectKind == kind, Activity.subjectId == item)
                if item
                else Activity.subjectKind == kind
            )
        return or_(false(), *held)

    def action(op: str, words: str, exact: bool) -> ColumnElement:
        holds = lambda t: listfilter.text_holds(op, words, exact, t)  # noqa: E731
        kinds = sorted(k for k, w in WORDS.items() if holds(w))
        named: dict[str, list[str]] = {}
        for (kind, item), name in _names(s, [], every=True).items():
            if holds(name):
                named.setdefault(kind, []).append(item)
        plan = func.json_extract(Activity.detail, "$.plan")  # a gift plan as named then
        return or_(
            Activity.kind.in_(kinds),
            *(
                and_(Activity.subjectKind == k, Activity.subjectId.in_(v))
                for k, v in sorted(named.items())
            ),
            and_(Activity.subjectKind == "gift-plan", listfilter.text_sql(plan, op, words, exact)),
        )

    fields = {
        "at": listfilter.Field("date", column=Activity.at, zone=user_zones.zone_of(s, c.id)),
        "affected": listfilter.Field(
            "choice", holds=affected, none=lambda: Activity.subjectKind.is_(None)
        ),
        "action": listfilter.Field("text", match=action, none=false),
    }
    cond = listfilter.where(text, fields, user_zones.today_of(s, c.id))
    return q if cond is None else q.where(cond)


class ActivitySubject(Model):
    """What an entry the reader sees is about: its kind and its own, as Affected names it."""

    kind: str
    id: str
    name: str


@router.get("/activity/subjects", response_model=list[ActivitySubject])
def activity_subjects(request: Request, c: Caller = Depends(caller)):
    """What the reader's entries are about, each once: Affected's choices (S12.2.13)."""
    with server(request).db.read(user=c.id) as s:
        found = s.execute(
            select(Activity.subjectKind, Activity.subjectId, func.max(Activity.detail))
            .where(_visible(s, c), Activity.subjectKind.is_not(None))
            .group_by(Activity.subjectKind, Activity.subjectId)
        ).all()
        rows = [SimpleNamespace(subjectKind=k, subjectId=i) for k, i, _ in found]
        names = _names(s, rows)
        out = []
        for kind, item, detail in found:
            name = names.get((kind, item)) or json.loads(detail or "{}").get("plan") or "something"
            out.append(ActivitySubject(kind=kind, id=item, name=name))
        return sorted(out, key=lambda x: (x.kind, x.name.casefold(), x.id))
