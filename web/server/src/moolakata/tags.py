"""Tags (requirements S2.6.1), each a record (`Tag`) its transactions, documents and the tags
their rules set refer to by id, so a rename reaches them all. A tag is lower case. A public tag
is the household's, seen with what carries it by everyone who sees that; a private one is its
user's alone (S9.6.1 for documents). What a user sees of tags is their private ones and the
public ones: `visible`, which the queries here spell out so the server's own sessions read as a
user's do."""

from sqlalchemy import false, func, or_, select, true
from sqlalchemy.orm import Session

from . import clock, ids, palette
from .errors import refuse, refuse_all, text_problems
from .store.entities.accounts import RuleTag, Tag, TransactionTag
from .store.entities.documents import DocumentTag
from .store.sortings import ordered

MAX_LENGTH = 40

# What each kind of record holds its tags in: the link's entity and the field naming it.
LINKS = {
    "transaction": (TransactionTag, "transactionId"),
    "document": (DocumentTag, "documentId"),
    "rule": (RuleTag, "ruleId"),
}


def clean(name: str) -> str:
    """A tag's name as kept: trimmed, lower case, checked."""
    out = (name or "").strip().lower()
    refuse_all(
        text_problems(
            "name",
            "tag",
            out,
            MAX_LENGTH,
            without={",": ("tag-has-comma", "Must not have a comma.")},
        )
    )
    return out


def visible(user_id: str):
    """The tags a user sees: the household's public ones and their own private ones."""
    return or_(Tag.public == true(), Tag.ownerId == user_id)


def private_named(s: Session, owner_id: str, name: str) -> Tag | None:
    """The user's live private tag of this name, if there is one."""
    return s.scalars(
        select(Tag).where(
            Tag.ownerId == owner_id,
            Tag.public == false(),
            Tag.name == name,
            Tag.deleted == false(),
        )
    ).first()


def public_named(s: Session, name: str) -> Tag | None:
    """The household's live public tag of this name, if there is one."""
    return s.scalars(
        select(Tag).where(Tag.public == true(), Tag.name == name, Tag.deleted == false())
    ).first()


def next_color(s: Session, user_id: str) -> str:
    """A new tag's color, in turn: the count of tags its maker sees, modulo the palette's size,
    so tags made one after another differ (S2.6.1.5.1)."""
    n = s.scalar(
        select(func.count()).select_from(Tag).where(visible(user_id), Tag.deleted == false())
    )
    return palette.in_turn(n or 0)


def make(
    s: Session,
    owner_id: str,
    name: str,
    tag_id: str | None = None,
    public: bool = False,
    color: str | None = None,
) -> Tag:
    """A tag made: private, its maker's, unless `public`. A private one isn't made while a
    public one has its name, nor a second of either kind (S2.6.1.2)."""
    name = clean(name)
    if public_named(s, name) is not None:
        raise refuse("name", "tag-public", f"Already taken: there is a public tag {name}.", 409)
    if not public and private_named(s, owner_id, name) is not None:
        raise refuse("name", "tag-taken", f"Already taken: you have a tag {name}.", 409)
    tag = Tag(
        id=tag_id or ids.new_id("Tag"),
        ownerId=owner_id,
        name=name,
        public=public,
        color=next_color(s, owner_id) if color is None else color,
    )
    s.add(tag)
    s.flush()
    return tag


def usable(s: Session, user_id: str, tag_ids: list[str], field: str = "tagIds") -> list[Tag]:
    """The tags named, each live and one the user sees; refused otherwise."""
    found = {
        t.id: t
        for t in s.scalars(
            ordered(
                select(Tag).where(Tag.id.in_(tag_ids), visible(user_id), Tag.deleted == false()),
                "default",
            )
        )
    }
    if any(i not in found for i in tag_ids):
        raise refuse(field, "tag-unknown", "Must be tags of yours or the household's.")
    return [found[i] for i in tag_ids]


def of(s: Session, kind: str, user_id: str, item_ids: list[str]) -> dict[str, list[Tag]]:
    """The tags the user sees on each item of a kind, by name."""
    entity, key = LINKS[kind]
    out: dict[str, list[Tag]] = {}
    if not item_ids:
        return out
    rows = s.execute(
        ordered(
            select(getattr(entity, key), Tag)
            .join(Tag, Tag.id == entity.tagId)
            .where(
                getattr(entity, key).in_(item_ids),
                entity.deleted == false(),
                visible(user_id),
                Tag.deleted == false(),
            ),
            "default",
            model=Tag,
        )
    )
    for item_id, tag in rows:
        out.setdefault(item_id, []).append(tag)
    return out


def ids_of(s: Session, kind: str, user_id: str, item_id: str) -> list[str]:
    return [t.id for t in of(s, kind, user_id, [item_id]).get(item_id, [])]


def set_on(s: Session, kind: str, item_id: str, user_id: str, tag_ids: list[str], by: str):
    """The tags the user sees on the item made `tag_ids`; another's private tags on it stay
    theirs."""
    entity, key = LINKS[kind]
    wanted = set(tag_ids)
    current = {
        row.tagId: row
        for row, _ in s.execute(
            ordered(
                select(entity, Tag)
                .join(Tag, Tag.id == entity.tagId)
                .where(getattr(entity, key) == item_id, visible(user_id)),
                "default",
            )
        )
    }
    now = clock.now()
    for tag_id in wanted:
        row = current.get(tag_id)
        if row is None:
            s.add(entity(**{key: item_id, "tagId": tag_id, "createdAt": now}))
        elif row.deleted:
            row.restore()
    for tag_id, row in current.items():
        if tag_id not in wanted and not row.deleted:
            row.mark_deleted(by, now)


def own_taken_off(s: Session, user_id: str, before: list[str], after: list[str]) -> bool:
    """Whether a change of an item's tags only takes the user's own private tags off it: what
    one who only reads the item may do (S2.6.1). Adding any tag, or taking a public one off,
    is an edit of the item."""
    gone = set(before) - set(after)
    if set(after) - set(before) or not gone:
        return False
    rows = {t.id: t for t in s.scalars(select(Tag).where(Tag.id.in_(gone)))}
    return len(rows) == len(gone) and all(
        not t.public and t.ownerId == user_id for t in rows.values()
    )


def add_on(s: Session, kind: str, item_id: str, tag_id: str) -> bool:
    """One tag put on the item; whether it wasn't there."""
    entity, key = LINKS[kind]
    row = s.scalars(
        select(entity).where(getattr(entity, key) == item_id, entity.tagId == tag_id)
    ).first()
    if row is not None and not row.deleted:
        return False
    if row is not None:
        row.restore()
    else:
        s.add(entity(**{key: item_id, "tagId": tag_id, "createdAt": clock.now()}))
    return True


def _carrying(s: Session, tag: Tag):
    """Each live link of every kind that carries the tag, with its kind and item."""
    for kind, (entity, key) in LINKS.items():
        for row in s.scalars(
            ordered(
                select(entity).where(entity.tagId == tag.id, entity.deleted == false()), "default"
            )
        ):
            yield kind, getattr(row, key), row


def dropped_with(s: Session, tag: Tag, by: str) -> None:
    """A tag deleted takes itself off everything that carried it, everyone's (S2.6.1.3)."""
    now = clock.now()
    for _, _, row in list(_carrying(s, tag)):
        row.mark_deleted(by, now)
    tag.mark_deleted(by, now)


def read_only(s: Session, tag: Tag, user_id: str) -> dict[str, int]:
    """How many transactions and documents carry the tag that the user can no longer change:
    made public, it would be set publicly on them (S2.6.1.1). Read from the records' access
    views, so a record the user no longer reads at all counts too."""
    from sqlalchemy import exists, inspect

    from .store import access_views
    from .store.entities.accounts import Transaction
    from .store.entities.documents import Document

    out: dict[str, int] = {}
    for kind, record in (("transaction", Transaction), ("document", Document)):
        entity, key = LINKS[kind]
        view = access_views.access_table(inspect(record).local_table)
        changeable = exists().where(
            view.c.targetId == getattr(entity, key),
            view.c.userId == user_id,
            view.c.writable == true(),
        )
        out[kind] = s.scalar(
            select(func.count())
            .select_from(entity)
            .where(entity.tagId == tag.id, entity.deleted == false(), ~changeable)
        )
    return out


def made_public(s: Session, tag: Tag, by: str) -> Tag:
    """A private tag made the household's, never the other way (S2.6.1.1): it keeps its color.
    When a public tag has its name already, every transaction, document and rule it is on takes
    that one instead, with its color, and the private one goes. The public tag it is, or
    became."""
    into = public_named(s, tag.name)
    if into is None:
        tag.public = True
        return tag
    now = clock.now()
    for kind, item_id, row in list(_carrying(s, tag)):
        add_on(s, kind, item_id, into.id)
        row.mark_deleted(by, now)
    tag.mark_deleted(by, now)
    return into
