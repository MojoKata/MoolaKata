"""Tags (requirements S2.6.1): the user's private ones and the household's public ones, listed
for their forms and for Transactions › Tags (S12.2.3.3), and made, renamed, given another color
or deleted as records of the save (`Tag`), a rename reaching every transaction, document and rule
that carries it. Make Public is its own request: a private tag that takes a public one of its
name goes, and isn't a change a save of it could answer with."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import false, func, select

from .. import access, activity, palette, tags
from ..errors import Problem, refuse
from ..store import scoping, views
from ..store.entities.accounts import Tag
from ..store.entities.users import User
from ..store.tables.accounts import Rule, RuleTags, Transaction, TransactionTags
from ..store.tables.documents import Document, DocumentTags
from . import save
from .conventions import Access, ExactRoute, Model, if_match
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["tags"])


class TagOut(Model):
    id: str
    name: str
    version: int
    # Public, the household's, or private, the reader's own (S2.6.1).
    public: bool
    # Its color's key in the palette (S2.6.1.5.1, S12.8.1).
    color: str
    # A public tag's maker, a private one's user: who, with an admin, may change a public one.
    ownerId: str
    ownerName: str
    access: Access
    # How many of the records the reader sees carry it: transactions, documents and rules
    # together, a tag box listing the most used first (S12.18.12), and the first two each, as
    # the Tags page counts them (S12.2.3.3).
    uses: int = 0
    transactions: int = 0
    documents: int = 0


class TagRecord(Model):
    """A tag as a draft saves it: its name, lower case; whether it is public, chosen as it is
    made; and its color, a key of the palette, the one chosen or else the next in turn when it
    is made (S2.6.1.5.1), changed after."""

    name: str
    public: bool = False
    color: str | None = None


class Counts(Model):
    transactions: int = 0
    documents: int = 0
    rules: int = 0


# What carries a tag: each record table, its pairs with tags, and the key naming the record.
CARRIERS = (
    ("transactions", Transaction, TransactionTags, "transactionId"),
    ("documents", Document, DocumentTags, "documentId"),
    ("rules", Rule, RuleTags, "ruleId"),
)


def uses(s) -> dict[str, Counts]:
    """How many live records of each kind carry each tag, counting only records the session's
    user reads: each record table is joined, so its access view scopes the count (schema.md
    §7.6)."""
    counts: dict[str, Counts] = {}
    for field, table, pair, key in CARRIERS:
        q = (
            select(pair.c.tagId, func.count())
            .join(table, table.c.id == pair.c[key])
            .where(pair.c.deleted == false())
            .group_by(pair.c.tagId)
        )
        if views.parents(table):
            view = views.view_table(table)
            q = q.join(view, view.c.id == table.c.id).where(view.c.effectiveDeleted == false())
        else:
            q = q.where(table.c.deleted == false())
        for tag_id, n in s.execute(q):
            setattr(counts.setdefault(tag_id, Counts()), field, n)
    return counts


def _names(s, user_ids: set[str]) -> dict[str, str]:
    """Each maker's name, whether or not the reader still reads that user: a public tag keeps
    naming a maker since made inactive (R3.14)."""
    return {
        user_id: name
        for user_id, name in s.execute(
            scoping.unscoped(
                select(User.id, User.displayName).where(User.id.in_(user_ids)), "a tag's maker"
            )
        )
    }


def tag_out(t: Tag, held, n: Counts, names: dict[str, str]) -> TagOut:
    return TagOut(
        id=t.id,
        name=t.name,
        version=t.version,
        public=t.public,
        color=t.color,
        ownerId=t.ownerId,
        ownerName=names.get(t.ownerId, ""),
        access=Access.of(held),
        uses=n.transactions + n.documents + n.rules,
        transactions=n.transactions,
        documents=n.documents,
    )


def _shaped(s, user_id: str, rows) -> list[TagOut]:
    n = uses(s)
    names = _names(s, {t.ownerId for t, _ in rows})
    return [tag_out(t, held, n.get(t.id, Counts()), names) for t, held in rows]


@router.get("/tags", response_model=list[TagOut])
def list_tags(request: Request, c: Caller = Depends(caller)):
    """The caller's private tags and the household's public ones, by name, each with how many
    records carry it."""
    with server(request).db.read(user=c.id) as s:
        rows = access.listing(s, Tag, c.id, Tag.deleted == false(), sorting="default")
        return _shaped(s, c.id, rows)


def _one(s, user_id: str, tag_id: str) -> TagOut:
    rows = access.listing(s, Tag, user_id, Tag.id == tag_id, sorting="default")
    if not rows:
        raise Problem(404, "not-found", "Not found")
    return _shaped(s, user_id, rows)[0]


def _on_read_only(held: dict[str, int]) -> str:
    """*on 3 transactions and 1 document you can only read*."""
    parts = [
        f"{n} {kind}{'' if n == 1 else 's'}"
        for kind, n in (("transaction", held["transaction"]), ("document", held["document"]))
        if n
    ]
    return f"on {' and '.join(parts)} you can only read"


@router.post("/tags/{tag_id}/public", response_model=TagOut)
def make_public(
    tag_id: str, request: Request, c: Caller = Depends(caller), version: int = Depends(if_match)
):
    """Make Public (S2.6.1.1): one of the caller's private tags made the household's, or, when
    a public tag has its name, merged into that one. The public tag it is now."""
    with server(request).db.tx(user=c.id) as s:
        t, _ = access.need(s, Tag, tag_id, c.id, None, "tag")
        if t.public:
            raise refuse(None, "tag-public-already", "This tag is public already.", 409)
        if t.version != version:
            raise Problem(
                412, "stale", "This tag changed since you read it: reload it and try again."
            )
        # Made public, it is set publicly on all it is on, merged into a public tag or not: only
        # while its user can change each of them (S2.6.1.1).
        held = tags.read_only(s, t, c.id)
        if any(held.values()):
            raise refuse(
                None,
                "tag-on-read-only",
                f"Cannot make this tag public: it is {_on_read_only(held)}. Take it off them "
                "first.",
                409,
            )
        into = tags.made_public(s, t, c.id)
        activity.record(s, "tag.made-public", actor=c.id, owner=c.id)
        s.flush()
        return _one(s, c.id, into.id)


def _create(ctx, record_id: str, body: TagRecord) -> None:
    """A tag made in the color chosen, a key of the palette as an update's is, or without one
    the next in turn (S2.6.1.5.1)."""
    color = None if body.color is None else palette.check("color", body.color)
    tags.make(ctx.s, ctx.caller.id, body.name, record_id, public=body.public, color=color)


def _editable(ctx, record_id: str) -> Tag:
    """A tag the caller may change: their private one, or a public one they made, or any
    public one for an admin (S2.6.1.3). Another's public tag is read, not changed."""
    t, held = access.need(ctx.s, Tag, record_id, ctx.caller.id, None, "tag")
    if not held.writable:
        raise Problem(403, "tag-not-yours", "Only its maker or an admin changes a public tag.")
    return t


def _update(ctx, t: Tag, body: TagRecord) -> None:
    """Renamed, everything carrying it showing the new name, or given another color. Whether it
    is public changes only by Make Public."""
    if body.public != t.public:
        raise refuse(
            "public",
            "tag-kind-fixed",
            "Cannot make a public tag private."
            if t.public
            else "Cannot make this tag public by saving it: use Make Public.",
        )
    name = tags.clean(body.name)
    if name != t.name:
        public = tags.public_named(ctx.s, name)
        if public is not None and public.id != t.id:
            raise refuse("name", "tag-public", f"Already taken: there is a public tag {name}.", 409)
        if not t.public:
            other = tags.private_named(ctx.s, t.ownerId, name)
            if other is not None and other.id != t.id:
                raise refuse("name", "tag-taken", f"Already taken: you have a tag {name}.", 409)
        t.name = name
        activity.record(ctx.s, "tag.renamed", actor=ctx.caller.id, owner=ctx.caller.id)
    if body.color is not None and body.color != t.color:
        t.color = palette.check("color", body.color)


def _delete(ctx, t: Tag) -> None:
    tags.dropped_with(ctx.s, t, ctx.caller.id)


def _read(ctx, record_id: str) -> TagOut:
    """The tag as saved, with its uses as the tag list counts them: a renamed one keeps what
    carries it (S12.18.12)."""
    return _one(ctx.s, ctx.caller.id, record_id)


save.register(
    save.Kind(
        prefix="Tag",
        entity=Tag,
        fields=TagRecord,
        create=_create,
        editable=_editable,
        current=lambda ctx, t: {"name": t.name, "public": t.public, "color": t.color},
        update=_update,
        delete=_delete,
        read=_read,
    )
)
