"""The Share dialog and a receiver's Count in my totals (requirements S10.4–S10.7)."""

from functools import partial
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import create_model
from sqlalchemy import false, select

from .. import access, activity, ids, sharing
from ..auth import users as auth_users
from ..errors import Problem, not_of_kind, refuse, refuse_all
from ..store import scoping
from ..store.entities.sharing import SHARE_ENTITIES, CountedAccount, ItemShare
from ..store.entities.users import Group, User, UserGroup
from ..store.rows import by_key
from ..store.sortings import ordered
from ..store.tables.shares import SHARES
from . import save
from .conventions import ExactRoute, IdOf, Model
from .deps import Caller, caller, recent_auth, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["sharing"])
Kind = Literal[
    "account", "portfolio", "budget", "projection", "person", "giving-plan", "tax-book", "document"
]


Allow = Literal["read", "write"]
# What the Share dialog shows for a user or a group: no share, or what theirs allows.
Held = Literal["none", "read", "write"]


class Via(Model):
    groupId: str
    groupName: str
    allow: Allow


class UserGrant(Model):
    id: str
    displayName: str
    avatar: str | None
    allow: Held
    via: list[Via]
    # Its grant, a record of the save: none while it has none.
    shareId: str | None = None
    version: int = 0
    includeReceipts: bool = False
    includeDocuments: bool = False


class GroupGrant(Model):
    id: str
    name: str
    allow: Held
    members: int
    shareId: str | None = None
    version: int = 0


class AccountName(Model):
    id: str
    name: str
    yours: bool


class LinkedPeople(Model):
    linkId: str
    serverName: str
    householdName: str | None
    includeReceipts: bool
    includeDocuments: bool
    users: list[UserGrant]


class ShareToo(Model):
    """Who Share these accounts too shares accounts with: a group, or a person (S5.1.2)."""

    groupId: str | None = None
    userId: str | None = None
    accountIds: list[str]


class ShareView(Model):
    kind: str
    itemId: str
    itemName: str
    users: list[UserGrant]
    groups: list[GroupGrant]
    links: list[LinkedPeople]
    hidden: dict[str, list[str]]  # each person's accounts of the portfolio they can't see
    shareToo: list[ShareToo]
    accounts: list[AccountName]


def _offered(s, owner: User):
    """Who the Share dialog offers (S10.4): the active groups, Everyone first, but the built-in
    Admins group (S10.1.8); each group's members; and the active local users but the owner."""
    groups = s.scalars(
        ordered(
            select(Group).where(
                Group.deleted == false(),
                Group.active,
                Group.builtIn.is_(None) | (Group.builtIn == "everyone"),
            ),
            "default",
        )
    ).all()
    groups = sorted(groups, key=lambda g: g.builtIn != "everyone")
    members: dict[str, list[str]] = {}
    for m in s.scalars(ordered(select(UserGroup).where(UserGroup.deleted == false()), "default")):
        members.setdefault(m.groupId, []).append(m.userId)
    users = s.scalars(
        ordered(
            select(User).where(
                User.deleted == false(), User.active, User.id != owner.id, User.linkId.is_(None)
            ),
            "default",
        )
    ).all()
    # Everyone's members are every local user, inactive ones too, by being them (S10.1.8).
    members[ids.EVERYONE] = auth_users.members(s, ids.EVERYONE)
    return groups, members, users


class Grantees(Model):
    users: list[UserGrant]
    groups: list[GroupGrant]
    links: list[LinkedPeople]


def view(s, owner: User, kind: str, item_id: str) -> ShareView:
    obj = sharing.item(s, kind, item_id)
    current = sharing.grants(s, kind, item_id)
    direct = {g.userId: sharing.allow_of(g) for g in current if g.userId}
    by_group = {g.groupId: sharing.allow_of(g) for g in current if g.groupId}
    rows = {g.userId or g.groupId: g for g in current}

    # A local user's or a group's grant: Include receipts is a linked server's person's alone,
    # refused on these at the save (S11.5.1), so a local user's is its default, off.
    def grant(key: str) -> dict:
        g = rows.get(key)
        return {"shareId": g.id, "version": g.version} if g else {}

    groups, members, users = _offered(s, owner)
    out_users = []
    for u in users:
        via = [
            Via(groupId=g.id, groupName=g.name, allow=by_group[g.id])
            for g in groups
            if g.id in by_group and u.id in members.get(g.id, [])
        ]
        out_users.append(
            UserGrant(
                id=u.id,
                displayName=u.displayName,
                avatar=u.avatar,
                allow=direct.get(u.id, "none"),
                via=via,
                **grant(u.id),
            )
        )
    hidden: dict[str, list[str]] = {}
    share_too: list[ShareToo] = []
    accounts: list[AccountName] = []
    if kind == "portfolio":
        people = [u for u in access.holders_of(s, access.entity_of(kind), item_id) if u != owner.id]
        hidden = sharing.hidden_accounts(s, obj, people)
        # Only an active group gives its members anything (S10.5): an inactive one's share
        # can't carry the accounts.
        active = [g.id for g in groups if g.id in by_group]
        share_too = _share_too(hidden, active, list(direct), members)
        accounts = [
            AccountName(id=a.id, name=a.name, yours=a.ownerId == owner.id)
            for a in sharing.portfolio_accounts(s, item_id)
        ]
    return ShareView(
        kind=kind,
        itemId=item_id,
        itemName=obj.fileName if kind == "document" else obj.name,
        links=_linked(s, current),
        users=out_users,
        groups=[
            GroupGrant(
                id=g.id,
                name=g.name,
                allow=by_group.get(g.id, "none"),
                members=len(members.get(g.id, [])),
                **grant(g.id),
            )
            for g in groups
        ],
        hidden=hidden,
        shareToo=share_too,
        accounts=accounts,
    )


def _share_too(
    hidden: dict[str, list[str]],
    groups: list[str],
    users: list[str],
    members: dict[str, list[str]],
) -> list[ShareToo]:
    """Each account hidden from someone the portfolio is shared with goes to the grantee that
    gives them the portfolio (S5.1.2): a group's members through the group, so one who leaves
    it loses both and one who joins gains both (S10.5); a person's own share only for what no
    group of theirs that holds the portfolio gets."""
    out = []
    through: dict[str, set[str]] = {}  # what each person gets through their groups
    for gid in groups:
        got: list[str] = []
        for uid in members.get(gid, []):
            got += [a for a in hidden.get(uid, []) if a not in got]
            through.setdefault(uid, set())
        for uid in members.get(gid, []):
            through[uid] |= set(got)
        if got:
            out.append(ShareToo(groupId=gid, accountIds=got))
    for uid in users:
        own = [a for a in hidden.get(uid, []) if a not in through.get(uid, set())]
        if own:
            out.append(ShareToo(userId=uid, accountIds=own))
    return out


def _linked(s, current) -> list[LinkedPeople]:
    """Each live link's people (S10.4): None or Read, with Include receipts per server."""
    from ..store.entities.links import Link

    direct = {g.userId: g for g in current if g.userId}
    out = []
    for link in s.scalars(
        ordered(
            select(Link).where(Link.deleted == false(), Link.state.in_(("active", "paused"))),
            "default",
        )
    ):
        people = s.scalars(
            ordered(
                select(User).where(User.linkId == link.id, User.deleted == false(), User.active),
                "default",
            )
        ).all()
        if not people:
            continue
        out.append(
            LinkedPeople(
                linkId=link.id,
                serverName=link.peerName or "a linked server",
                householdName=link.householdName,
                includeReceipts=any(direct[u.id].includeReceipts for u in people if u.id in direct),
                includeDocuments=any(
                    direct[u.id].includeDocuments for u in people if u.id in direct
                ),
                users=[
                    UserGrant(
                        id=u.id,
                        displayName=u.displayName,
                        avatar=None,
                        allow=sharing.allow_of(direct[u.id]) if u.id in direct else "none",
                        via=[],
                        **(
                            {
                                "shareId": direct[u.id].id,
                                "version": direct[u.id].version,
                                "includeReceipts": direct[u.id].includeReceipts,
                                "includeDocuments": direct[u.id].includeDocuments,
                            }
                            if u.id in direct
                            else {}
                        ),
                    )
                    for u in people
                ],
            )
        )
    return out


def _owner_only(s, c: Caller, kind: str, item_id: str) -> None:
    """Whoever may share the item changes its sharing: its owner; a tax book's filers; whoever
    may change a person (S10.10.2)."""
    access.need(s, access.entity_of(kind), item_id, c.id, "shareable")


@router.get("/shares/grantees", response_model=Grantees)
def grantees(request: Request, c: Caller = Depends(caller)):
    """Who an upload's *Shared with* offers (S9.1.1): the Share dialog's local users and groups,
    before there is an item, Everyone first; and each linked server's people, at None or Read,
    a document shared with one crossing as an item that link shares (S11.5.1)."""
    with server(request).db.read(user=c.id) as s:
        groups, members, users = _offered(s, c.user)
        return Grantees(
            users=[
                UserGrant(id=u.id, displayName=u.displayName, avatar=u.avatar, allow="none", via=[])
                for u in users
            ],
            groups=[
                GroupGrant(id=g.id, name=g.name, allow="none", members=len(members.get(g.id, [])))
                for g in groups
            ],
            links=_linked(s, []),
        )


@router.get("/shares/{kind}/{item_id}", response_model=ShareView)
def get_shares(kind: Kind, item_id: str, request: Request, c: Caller = Depends(caller)):
    with server(request).db.read(user=c.id) as s:
        _owner_only(s, c, kind, item_id)
        return view(s, c.user, kind, item_id)


class ShareFields(Model):
    """A grant as the share dialog's draft saves it (S10.4): an item shared with one user or
    one group, at Read or Write; with a linked server's person, at Read, with Include receipts
    their images and text cross too (S11.5.1). It stays with its item and its grantee. Each
    shareable kind saves its own (`AccountShareRecord`, …), its item a `targetId` of that kind."""

    targetId: str
    userId: IdOf("User") | None = None  # type: ignore[valid-type]
    groupId: IdOf("Group") | None = None  # type: ignore[valid-type]
    allow: Allow
    includeReceipts: bool = False
    includeDocuments: bool = False


def _grantee(s, c: Caller, body: ShareFields):
    """The user or group the grant is for, checked as the dialog offers them."""
    if (body.userId is None) == (body.groupId is None):
        raise refuse("userId", "grantee-missing", "Must be a user or a group.")
    if body.userId:
        # Checked as the server: an inactive user is in no one's view but an admin's.
        u = s.execute(
            scoping.unscoped(
                select(User.id, User.deletedAt, User.linkId, User.active, User.displayName).where(
                    User.id == body.userId
                ),
                "the user a share is for",
            )
        ).first()
        # System is no one to share with (S10.1.10).
        if u is None or u.deletedAt is not None or u.id in (c.id, ids.SYSTEM):
            raise refuse("userId", "user-unknown", "Must be a user from the list.")
        if u.linkId and body.allow == "write":
            raise refuse(
                "allow",
                "read-only",
                f"{u.displayName} is on a linked server: shares there are read only.",
            )
        if u.linkId and not sharing.link_live(s, u.linkId):
            raise refuse("userId", "link-not-active", "That server's link is not active.")
        if not u.active:
            raise refuse(
                "userId", "user-inactive", f"{u.displayName} is not active and cannot be added."
            )
        return s.get(User, u.id)
    g = s.execute(
        scoping.unscoped(
            select(Group.id, Group.deletedAt, Group.active, Group.name, Group.builtIn).where(
                Group.id == body.groupId
            ),
            "the group a share is for",
        )
    ).first()
    if g is None or g.deletedAt is not None:
        raise refuse("groupId", "group-unknown", "Must be a group from the list.")
    if g.builtIn == "admins":
        # Admins is never a grantee (S10.4): an admin's reach comes from being one.
        raise refuse("groupId", "group-admins", "Not needed: nothing is shared with Admins.")
    if not g.active:
        raise refuse("groupId", "group-inactive", f"{g.name} is not active and cannot be added.")
    return s.get(Group, g.id)


def _documents_for(kind: str, body: ShareFields, grantee) -> None:
    """Include receipts and Include documents are a linked server's person's (S11.5.1): sent
    with a grant to a local user or a group, or with a document's own grant (the document is
    what it sends, S10.4), each is refused at it (R3.11)."""
    if kind == "document" or not (isinstance(grantee, User) and grantee.linkId):
        refuse_all(
            not_of_kind(
                {
                    "includeReceipts": body.includeReceipts or None,
                    "includeDocuments": body.includeDocuments or None,
                }
            )
        )


def _reaches(ctx, grantee) -> None:
    """More sent to a linked server: the password again (S13.7.2)."""
    if isinstance(grantee, User) and grantee.linkId:
        recent_auth(ctx.caller)


def _told(ctx, kind: str, grantee) -> None:
    """Who the change reaches is told once the save has committed (S12.6)."""
    users = ctx.notes.setdefault("share-told", {}).setdefault(kind, set())
    if isinstance(grantee, User):
        users.add(grantee.id)
    elif grantee.id == ids.EVERYONE:
        users |= set(
            ctx.s.scalars(
                ordered(
                    select(User.id).where(
                        User.deleted == false(), User.linkId.is_(None), User.id != ids.SYSTEM
                    ),
                    "default",
                    model=User,
                )
            )
        )
    else:
        users |= {
            m.userId
            for m in ctx.s.scalars(
                ordered(
                    select(UserGroup).where(
                        UserGroup.groupId == grantee.id, UserGroup.deleted == false()
                    ),
                    "default",
                )
            )
        }
    srv = server(ctx.request)
    ctx.after(f"share:{kind}", lambda: srv.events.publish("share", {"kind": kind}, users=users))


def _given(ctx, row: ItemShare, verb: str, allow: str | None) -> None:
    obj = sharing.item(ctx.s, row.kind, row.targetId)
    gk, gid = ("user", row.userId) if row.userId else ("group", row.groupId)
    activity.record(
        ctx.s,
        f"share.{verb}",
        actor=ctx.caller.id,
        subject_kind=row.kind,
        subject_id=row.targetId,
        owner=obj.ownerId,
        detail={"granteeKind": gk, "granteeId": gid} | ({"allow": allow} if allow else {}),
    )


# A shareable kind's grants, saved as records of their own (S13.8.11): each kind's save kind
# (`_share_kind`) gives these its kind and its table.


def _share_create(kind: str, entity: type[ItemShare], ctx, record_id: str, body) -> None:
    s, c = ctx.s, ctx.caller
    _owner_only(s, c, kind, body.targetId)
    grantee = _grantee(s, c, body)
    same = [
        g
        for g in sharing.grants(s, kind, body.targetId)
        if (g.userId or g.groupId) == (body.userId or body.groupId)
    ]
    if same:
        raise refuse(
            "userId" if body.userId else "groupId",
            "shared",
            "Already shared with them: change what it allows.",
            409,
        )
    _documents_for(kind, body, grantee)
    _reaches(ctx, grantee)
    row = entity(
        id=record_id,
        targetId=body.targetId,
        accessClassId=sharing.class_of(body.allow),
        userId=body.userId,
        groupId=body.groupId,
        createdById=c.id,
        includeReceipts=body.includeReceipts,
        includeDocuments=body.includeDocuments,
    )
    s.add(row)
    s.flush()
    _given(ctx, row, "given", body.allow)
    _told(ctx, kind, grantee)


def _share_editable(kind: str, entity: type[ItemShare], ctx, record_id: str) -> ItemShare:
    row = ctx.s.get(entity, record_id)
    if row is None or row.deleted:
        raise Problem(404, "not-found", "Not found")
    _owner_only(ctx.s, ctx.caller, kind, row.targetId)
    return row


def _share_current(ctx, row: ItemShare) -> dict:
    return {
        "targetId": row.targetId,
        "userId": row.userId,
        "groupId": row.groupId,
        "allow": sharing.allow_of(row),
        "includeReceipts": row.includeReceipts,
        "includeDocuments": row.includeDocuments,
    }


def _share_update(kind: str, ctx, row: ItemShare, body) -> None:
    was = _share_current(ctx, row)
    fixed = [f for f in ("targetId", "userId", "groupId") if getattr(body, f) != was[f]]
    if fixed:
        raise refuse(fixed[0], "share-fixed", "Cannot move a grant to another item or grantee.")
    grantee = _grantee(ctx.s, ctx.caller, body)
    _documents_for(kind, body, grantee)
    if (body.includeReceipts and not row.includeReceipts) or (
        body.includeDocuments and not row.includeDocuments
    ):
        _reaches(ctx, grantee)
    row.includeReceipts = body.includeReceipts
    row.includeDocuments = body.includeDocuments
    if body.allow != was["allow"]:
        row.accessClassId = sharing.class_of(body.allow)
        _given(ctx, row, "changed", body.allow)
    _told(ctx, kind, grantee)


def _share_delete(kind: str, ctx, row: ItemShare) -> None:
    """Taken away: a receiver who no longer reaches an account loses their tags on it
    (S10.4)."""
    s = ctx.s
    before = access.holders_of(s, access.entity_of(kind), row.targetId)
    row.mark_deleted(ctx.caller.id)
    s.flush()
    after = access.holders_of(s, access.entity_of(kind), row.targetId)
    if kind == "account":
        for uid in [u for u in before if u not in after]:
            sharing.drop_annotations(s, uid, row.targetId)
    _given(ctx, row, "removed", None)
    grantee = s.get(User, row.userId) if row.userId else s.get(Group, row.groupId)
    _told(ctx, kind, grantee)


def _share_read(entity: type[ItemShare], out: type[Model], ctx, record_id: str) -> Model:
    row = ctx.s.get(entity, record_id)
    return out(id=record_id, version=row.version, **_share_current(ctx, row))


def _share_kind(kind: str, entity: type[ItemShare]) -> save.Kind:
    """The save kind of one shareable kind's shares (S13.8.11): its own record and table, the
    work above given its kind."""
    target = SHARES[kind].c.targetId.foreign_keys
    target_prefix = next(iter(target)).column.table.info["prefix"]
    name = entity.__name__
    fields = create_model(
        f"{name}Record",
        __base__=ShareFields,
        __doc__=ShareFields.__doc__,
        targetId=(IdOf(target_prefix), ...),
    )
    out = create_model(f"{name}Out", __base__=fields, id=(str, ...), version=(int, ...))
    return save.Kind(
        prefix=SHARES[kind].info["prefix"],
        entity=entity,
        fields=fields,
        create=partial(_share_create, kind, entity),
        editable=partial(_share_editable, kind, entity),
        current=_share_current,
        update=partial(_share_update, kind),
        delete=partial(_share_delete, kind),
        read=partial(_share_read, entity, out),
    )


for _kind, _entity in SHARE_ENTITIES.items():
    save.register(_share_kind(_kind, _entity))


class CountedRecord(Model):
    """A receiver's Count in my totals on an account shared with them (S10.7), off until they
    tick it; their own, as its record of the save."""

    accountId: IdOf("Acct")  # type: ignore[valid-type]
    counted: bool


def _counted_create(ctx, record_id: str, body: CountedRecord) -> None:
    s, c = ctx.s, ctx.caller
    a, held = access.account(s, c.id, body.accountId)
    if held.mine:
        raise refuse(
            None,
            "owner-counts",
            "Not needed: your own accounts count by their Count in net worth setting.",
            409,
        )
    have = by_key(s, CountedAccount, userId=c.id, accountId=a.id)
    if have is not None and not have.deleted:
        raise refuse("accountId", "counted-set", "Already set: change it.", 409)
    s.add(CountedAccount(id=record_id, userId=c.id, accountId=a.id, counted=body.counted))


def _counted_editable(ctx, record_id: str) -> CountedAccount:
    row = ctx.s.get(CountedAccount, record_id)
    if row is None or row.deleted or row.userId != ctx.caller.id:
        raise Problem(404, "not-found", "Not found")
    return row


def _counted_update(ctx, row: CountedAccount, body: CountedRecord) -> None:
    if body.accountId != row.accountId:
        raise refuse("accountId", "counted-fixed", "Cannot move this choice to another account.")
    row.counted = body.counted


class CountedOut(CountedRecord):
    id: str
    version: int


save.register(
    save.Kind(
        prefix="CntAc",
        entity=CountedAccount,
        fields=CountedRecord,
        create=_counted_create,
        editable=_counted_editable,
        current=lambda ctx, row: {"accountId": row.accountId, "counted": row.counted},
        update=_counted_update,
        delete=lambda ctx, row: row.mark_deleted(ctx.caller.id),
        read=lambda ctx, record_id: CountedOut(
            id=record_id,
            version=ctx.s.get(CountedAccount, record_id).version,
            accountId=ctx.s.get(CountedAccount, record_id).accountId,
            counted=ctx.s.get(CountedAccount, record_id).counted,
        ),
    )
)


def counted_for(s, user_id: str) -> set[str]:
    return set(
        s.scalars(
            select(CountedAccount.accountId).where(
                CountedAccount.userId == user_id,
                CountedAccount.counted,
                CountedAccount.deleted == false(),
            )
        )
    )
