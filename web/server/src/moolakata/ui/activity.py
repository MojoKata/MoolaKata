"""Activity (requirements S10.8): the changes worth showing, newest first, each naming who
made it and what it is about, to the people concerned: the owner, those an item is shared
with, and admins for users, groups and Settings. Amounts are never named (R3.8)."""

import datetime as dt
import json
import re
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import and_, exists, false, func, or_, select
from sqlalchemy.sql.elements import ColumnElement

from .. import ids, messages, user_zones, words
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

# Each kind of entry and the code of its words in the message table (S17.3.11): the
# activity- code of its kind, its dots dashes.
KINDS = (
    "signin",
    "signout",
    "signin.failed",
    "signin.locked",
    "signin.recovery-code",
    "user.created-first-admin",
    "user.invited",
    "user.invitation-resent",
    "user.joined",
    "user.updated",
    "user.deactivated",
    "user.reactivated",
    "user.reactivation-asked",
    "user.password-changed",
    "user.password-reset",
    "user.email-changed",
    "signup.requested",
    "signup.approved",
    "signup.rejected",
    "user.two-step-on",
    "user.two-step-off",
    "user.two-step-reset",
    "user.recovery-codes",
    "profile.updated",
    "group.created",
    "group.updated",
    "group.members",
    "settings.changed",
    "prices.source-added",
    "prices.source-changed",
    "prices.source-removed",
    "key.made-welcome",
    "key.fingerprint-shown",
    "key.unlocked",
    "key.unlock-refused",
    "key.verified",
    "key.verify-failed",
    "key.checked",
    "key.check-failed",
    "key.rotated",
    "keys.tested",
    "keys.reencrypt-scheduled",
    "keys.reencrypted",
    "keys.copy-removed",
    "keys.previous-forgotten",
    "db.shell",
    "db.backup",
    "db.verify-backup",
    "db.restore",
    "db.restore-checked",
    "connector.pairing",
    "connector.paired",
    "connector.confirmed",
    "connector.address-changed",
    "connector.address-accepted",
    "connector.unpaired",
    "connector.unpaired-by-connector",
    "connector.replaced",
    "connection.created",
    "connection.updated",
    "connection.credential",
    "connection.removed",
    "import.import",
    "import.kept",
    "keys.break-glass",
    "tag.made-public",
    "tax-book.declined",
    "courier.pairing",
    "courier.paired",
    "courier.confirmed",
    "courier.unpaired",
    "courier.replaced",
    "courier.credential-sealed",
    "signin.new-address",
    "files.orphans-removed",
    "backups.started",
    "files.pruned",
    "account.created",
    "account.updated",
    "account.closed",
    "account.reopened",
    "account.deleted",
    "account.imported",
    "account.balance-typed",
    "account.balance-adjusted",
    "account.reconciled",
    "transaction.updated",
    "transaction.deleted",
    "transaction.categorized",
    "account.corporate-action",
    "rule.created",
    "tag.renamed",
    "rule.updated",
    "rule.moved",
    "rule.deleted",
    "rules.applied",
    "portfolio.created",
    "portfolio.updated",
    "portfolio.deleted",
    "documents.reread",
    "document.uploaded",
    "document.attached",
    "documents.attached",
    "document.deleted",
    "loan.plan-saved",
    "gift-plan.made",
    "gift-plan.changed",
    "gift-plan.deleted",
    "gift-plan.budget",
    "gift.made",
    "gift.changed",
    "gift.put-in",
    "gift.taken-out",
    "gift.deleted",
    "gift.purchase-linked",
    "person.share-asked",
    "person.joined",
    "relationship.saved",
    "relationship.confirmed",
    "option.traded",
    "strategy.grouped",
    "option.adjusted",
    "token.created",
    "token.revoked",
    "email.opened",
    "link.invited",
    "link.requested",
    "link.request-received",
    "link.approved",
    "link.paused",
    "link.resumed",
    "link.ended",
    "link.ended-by-peer",
    "link.pulled",
    "link.served",
    "link.pull-asked",
    "link.copy-key-made",
    "release.uploaded",
    "link.release-picked",
    "release.removed",
    "link.copy-unlocked",
    "link.viewed",
    "link.copy-unlock-failed",
    "link.copy-locked",
    "link.copy-reset",
    "link.certificate-accepted",
    "mcp.called",
    "wallet.changed",
    "option.settled",
    "donation.recorded",
    "tax-book.created",
    "529.contribution",
    "item.added",
    "item.changed",
    "item.deleted",
    "item.sold",
    "projection.created",
    "projection.updated",
    "projection.activated",
    "projection.deleted",
    "profile.assumptions",
    "settings.tax-tables",
    "settings.bitcoin-models",
    "budget.created",
    "budget.updated",
    "budget.planned",
    "budget.deleted",
    "budget.reviewed",
    "budget.activated",
    "budget.moved",
    "budget.move-deleted",
    "budget.left-out",
    "budget.counted-again",
    "budget.landed",
    "reimbursement.paired",
    "reimbursement.unpaired",
    "share.given",
    "share.changed",
    "share.removed",
    "category.added",
    "category.renamed",
    "category.moved",
    "category.kind",
    "category.tax-tag",
    "category.retention",
    "category.deleted",
    "category.merged",
)


def code_of(kind: str) -> str:
    """The code of a kind's words."""
    return "activity." + re.sub(r"[^a-z0-9]+", "-", kind.lower())


# Each kind's template, as the table holds it.
TEXT = {kind: words.TABLE[code_of(kind)] for kind in KINDS}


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


def _fields(detail: dict) -> list[dict]:
    """The fields a change names, each an entry of the table's (`entry.field`)."""
    names = detail.get("fields") or ["details"]
    return [words.entry("entry.field", field=f) for f in names]


def _children(rows: list[dict]) -> list[dict]:
    """A merged category's own categories: each merged into one of the target's, or moved."""
    return [
        words.entry("entry.category-into", name=r["name"], into=r["into"])
        if r.get("into")
        else words.entry("entry.category-moved", name=r["name"])
        for r in rows
    ]


def render(a: Activity, names: dict[tuple[str, str], str]) -> str:
    """An entry's words: made from its kind's template while the table has it and the entry
    gives every value it names, so the words follow the table as it is now; else the words
    made when it was recorded, so a kind retired from the table still reads as it did
    (S10.8, S17.3.11, docs/schema.md §11)."""
    made = _made(a, names)
    return a.text if made is None else made


def sentence(a: Activity, names: dict[tuple[str, str], str]) -> str:
    """An entry's words as it is recorded, in the server's language, kept as its `text`: a kind
    the table has no words for says who and what (`activity.unknown`)."""
    made = _made(a, names)
    if made is not None:
        return made
    return words.text("activity.unknown", {"actor": _actor(a, names), "kind": a.kind})


def recorded(s, a: Activity) -> str:
    """The words an entry keeps as it is recorded: its sentence, naming what it names as it is
    named now."""
    return sentence(a, _names(s, [a]))


def _actor(a: Activity, names: dict[tuple[str, str], str]) -> str:
    return names[("user", a.actorId)]


def _made(a: Activity, names: dict[tuple[str, str], str]) -> str | None:
    """An entry's words from its kind's template, each value it names worked out from the
    entry, or None when the table no longer has the kind or the entry lacks a value it names
    (`words.fits`). Only the values the template names are worked out, each from what every
    writer of a kind that names it records, so none needs a default."""
    if a.kind not in TEXT:
        return None
    code = code_of(a.kind)
    values = _values(a, names)
    worked = {}
    for k in words.MESSAGES.names(code):
        try:
            worked[k] = values[k]()
        except KeyError:  # a value the entry does not record
            continue
    return words.text(code, worked) if words.fits(code, worked) else None


def _values(a: Activity, names: dict[tuple[str, str], str]) -> dict:
    """How each value a kind's template may name is worked out from an entry."""
    detail = json.loads(a.detail)
    return {
        "actor": lambda: _actor(a, names),
        # A gift plan's entries name it as it was named then (S7.8.8).
        "subject": lambda: names.get(
            (a.subjectKind or "", a.subjectId or ""),
            detail.get("plan") or words.text("entry.something"),
        ),
        "gift": lambda: detail["gift"],
        "budget": lambda: detail["budget"],
        "inPlan": lambda: "yes" if detail.get("plan") else "no",
        "plan": lambda: detail.get("plan") or "",
        "changes": lambda: _changes(detail.get("changes") or []),
        "grantee": lambda: names.get(
            (detail["granteeKind"], detail["granteeId"]), words.text("entry.someone")
        ),
        "fields": lambda: _fields(detail),
        "count": lambda: detail["count"],
        "allow": lambda: detail["allow"],
        "count_txns": lambda: detail["count"],
        "added_txns": lambda: detail["added"],
        "source": lambda: detail["source"],
        "label": lambda: detail["label"],
        "fingerprint": lambda: detail["fingerprint"],
        "from": lambda: detail["from"],
        "to": lambda: detail["to"],
        # How long a category keeps its documents, entries of the table's (S17.3.11).
        "keptFrom": lambda: detail["keptFrom"],
        "keptTo": lambda: detail["keptTo"],
        "email_kind": lambda: detail["emailKind"],
        "name": lambda: detail["name"],
        "tool": lambda: detail["tool"].replace("_", " "),
        "why": lambda: detail["why"],
        # Attested or not (S11.8), never by the product's name: *version 1.6.0 (attested)*.
        "release": lambda: named(
            detail["version"], bool(detail.get("attested")), detail.get("build")
        ),
        "note": lambda: detail["note"],
        "files": lambda: detail["files"],
        "key": lambda: detail["key"],
        "documents": lambda: detail["documents"],
        "secrets": lambda: detail["secrets"],
        "shared": lambda: "yes" if detail.get("shares") else "no",
        "shares": lambda: [words.entry("entry.words", words=x) for x in detail.get("shares") or []],
        "merged": lambda: "yes" if detail.get("children") else "no",
        "children": lambda: _children(detail.get("children") or []),
    }


def _changes(said: list) -> list[dict]:
    """What a change made of each field (S7.8.8): its label, and what it was and became unless
    it is an amount (R3.8), each an entry of the table's."""
    out = [
        words.entry("entry.change", label=label)
        if was is None and now is None
        else words.entry(
            "entry.change-from-to",
            label=label,
            wasSet="yes" if was else "no",
            was=was or "",
            nowSet="yes" if now else "no",
            now=now or "",
        )
        for label, was, now in said
    ]
    return out or [words.entry("entry.nothing")]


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
        names[("link", i)] = p or h or words.text("entry.another-server")
    # The other kinds that are shared (S10.3), named as the Share dialog names them; one
    # deleted since is "something". A gift plan's entry names it itself (`detail.plan`).
    for kind, e in (("giving-plan", GivingPlan), ("tax-book", TaxBook)):
        live = e.deletedAt.is_(None)
        which = among(e, kind)
        for i, year in read(e.id, e.year, where=live if which is None else and_(which, live)):
            names[(kind, i)] = words.text(
                "entry.plan-of-year",
                {"kind": "givingPlan" if kind == "giving-plan" else "taxBook", "year": year},
            )
    return names


# ---------- the grid's column filters ----------


def _fixed_words(template: str) -> str:
    """A template's own words, without the values it names: `{actor} signed in` is `signed in`."""
    said = "".join(n if isinstance(n, str) else " " for n in messages.parse(template))
    return " ".join(said.split()).strip(" :")


# Each kind of entry's own words, which Action's filter matches (S12.2.13).
WORDS = {kind: _fixed_words(t) for kind, t in TEXT.items()}


def _columns(s, c: Caller, q, text: str | None):
    """The list's column filters (S12.2.13): When by the day in the reader's time zone,
    Affected by what an entry is about (a kind, or one of a kind), and Action by its kind's own
    words or the name of what it is about, or, for a kind retired from the table, by the words
    it was recorded with."""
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
            # A kind retired from the table has no words of its own left: its entry reads as
            # recorded (`render`), so Action matches those words (S12.2.13, S17.3.11).
            and_(
                Activity.kind.not_in(sorted(WORDS)),
                listfilter.text_sql(Activity.text, op, words, exact),
            ),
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
