"""People and relationships (requirements S10.10): the household's people, each added once and
changed only by themselves, whoever added them or an admin; asking to share a private one;
dated relationships, added by those in them or by an admin; and the family tree worked out
from them as of a day."""

import datetime as dt

from fastapi import APIRouter, Depends, Request
from sqlalchemy import false, select

from .. import access, activity, clock, gifts, people
from ..errors import Problem, not_of_kind, refuse, refuse_all
from ..people import tree
from ..store import scoping
from ..store.entities.assets import ResidencePeriod
from ..store.entities.education import Person, Relationship
from ..store.entities.users import User
from ..store.sortings import ordered, sort_key
from . import save
from .conventions import Access, ExactRoute, IdOf, Model
from .deps import Caller, caller, server
from .gifts import RemoteUser, _remote, check_person_fields, refuse_clash

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["people"])


class PersonIn(Model):
    name: str
    sex: str | None = None
    birthMonth: int | None = None
    birthDay: int | None = None
    birthYear: int | None = None
    diedOn: dt.date | None = None
    private: bool = False
    differentPerson: bool = False  # the same name as someone here, told apart by birth year


class PersonRow(Model):
    id: str
    name: str
    sex: str
    birthMonth: int | None
    birthDay: int | None
    birthYear: int | None
    diedOn: dt.date | None
    private: bool
    userId: str | None  # when they are a user
    relation: str | None  # to the caller (S10.10.5)
    wedding: dt.date | None  # the start of their marriage, for its anniversary (S7.7.1)
    canMakePrivate: bool  # whoever added them (S10.10.2)
    # Remote users who may be this person, to join to them (S10.10.1).
    sameAs: list[RemoteUser]
    access: Access
    createdBy: str | None
    version: int


def _rows(s, c: Caller, listed) -> list[PersonRow]:
    """`listed`: the people and what the caller holds of each, as `access.listing` gives
    them."""
    me = s.get(User, c.id)
    words = tree.relation_to(s, me.personId)
    users = people.users_by_person(s)
    out = []
    for p, held in listed:
        u = users.get(p.id)
        creator = s.get(User, p.ownerId) if p.ownerId else None
        rel = words.get(p.id)
        out.append(
            PersonRow(
                id=p.id,
                name=p.name,
                sex=p.sex,
                birthMonth=p.birthMonth,
                birthDay=p.birthDay,
                birthYear=p.birthYear,
                diedOn=p.diedOn,
                private=p.private,
                userId=u.id if u else None,
                relation=rel.word if rel else ("you" if p.id == me.personId else None),
                wedding=gifts.wedding_of(s, p.id),
                canMakePrivate=p.ownerId == c.id and not (u is not None and u.linkId is None),
                sameAs=[_remote(s, r) for r in people.may_join(s, c.id, p)],
                access=Access.of(held),
                createdBy=creator.displayName if creator else None,
                version=p.version,
            )
        )
    return out


def _row(s, c: Caller, person_id: str) -> PersonRow:
    """One person the caller reads, whether or not they are offered for something new: a
    record that names them opens them (R3.14)."""
    [row] = _rows(s, c, access.listing(s, Person, c.id, Person.id == person_id,
                                       sorting="default"))  # fmt: skip
    return row


@router.get("/persons", response_model=list[PersonRow])
def list_persons(request: Request, c: Caller = Depends(caller)):
    """The household's people the caller may choose for something new, with how each is
    related to them: every picker's and the household's people list (R3.14)."""
    with server(request).db.read(user=c.id) as s:
        return _rows(s, c, people.choosable(s, c.id))


class Clash(Model):
    """Someone already here by a name (S10.10.3): who, whether the caller sees them, and who
    added them, to use them or ask them to be shared."""

    id: str
    name: str
    visible: bool
    private: bool
    # Every person has an owner, a user whose name is kept (users are never deleted); only that
    # owner makes one private, so one the caller can't see always names them (S10.10.3).
    createdBy: str


@router.get("/persons/clash", response_model=Clash | None)
def person_clash(
    name: str, request: Request, birthYear: int | None = None, c: Caller = Depends(caller)
):
    """The person a new one by this name would be, when there is one: what a dialog shows when
    its save is refused as `person-exists`."""
    with server(request).db.read(user=c.id) as s:
        other = people.clash(s, name.strip(), birthYear, None)
        if other is None:
            return None
        return Clash(
            id=other.id,
            name=other.name,
            visible=access.perms(s, Person, other.id, c.id) is not None,
            private=other.private,
            createdBy=other.creator,
        )


@router.get("/persons/{person_id}", response_model=PersonRow)
def get_person(person_id: str, request: Request, c: Caller = Depends(caller)):
    """One person the caller can see: where a new one's Location leads (S13.8.4)."""
    with server(request).db.read(user=c.id) as s:
        people.get(s, c.id, person_id)
        return _row(s, c, person_id)


class Asked(Model):
    asked: bool


class JoinIn(Model):
    userId: str  # the remote user who is this person


@router.post("/persons/{person_id}/join", response_model=PersonRow)
def join_person(person_id: str, body: JoinIn, request: Request, c: Caller = Depends(caller)):
    """A remote user is this person (S10.10.1): confirmed by someone who may change it."""
    with server(request).db.tx(user=c.id) as s:
        p = people.get(s, c.id, person_id, change=True)
        remote = s.get(User, body.userId)
        if remote is None or remote.linkId is None:
            raise Problem(404, "not-found", "Not found")
        people.join(s, c.id, p, remote)
        activity.record(s, "person.joined", actor=c.id, owner=c.id)
        s.flush()
        return _row(s, c, p.id)


@router.post("/persons/{person_id}/ask-to-share", response_model=Asked)
def ask_to_share(person_id: str, request: Request, c: Caller = Depends(caller)):
    """Ask whoever added a private person, and the admins, to share them (S10.10.3)."""
    with server(request).db.tx(user=c.id) as s:
        # A private person the caller learned of from a clash (S10.10.3), read as the server.
        p = s.execute(
            scoping.unscoped(
                select(Person.id, Person.ownerId).where(
                    Person.id == person_id, Person.deletedAt.is_(None), Person.private
                ),
                "a private person asked to be shared",
            )
        ).first()
        if p is None:
            raise Problem(404, "not-found", "Not found")
        if access.perms(s, Person, p.id, c.id) is not None:
            return Asked(asked=False)
        activity.record(
            s,
            "person.share-asked",
            actor=c.id,
            subject_kind="person",
            subject_id=p.id,
            owner=p.ownerId,
            for_admins=True,
        )
        return Asked(asked=True)


class RelationOut(Model):
    personId: str
    name: str
    key: str  # parent, sibling, step-parent… or friend, colleague, family
    word: str  # in their sex: mother, brother-in-law
    stored: bool
    label: str | None


@router.get("/persons/{person_id}/relations", response_model=list[RelationOut])
def person_relations(
    person_id: str, request: Request, on: dt.date | None = None, c: Caller = Depends(caller)
):
    """Everyone the person is related to as of a day, stored and worked out (S10.10.5)."""
    with server(request).db.read(user=c.id) as s:
        people.get(s, c.id, person_id)
        g = tree.graph(s, on or clock.today())
        return [
            RelationOut(
                personId=r.personId,
                name=g.people[r.personId].name,
                key=r.key,
                word=r.word,
                stored=r.stored,
                label=r.label,
            )
            for r in g.relations(person_id)
            if people.readable(s, c.id, r.personId)
        ]


# ---- Relationships (S10.10.4) ----


class Named(Model):
    id: str
    name: str
    deleted: bool


class RelationshipIn(Model):
    person1Id: str
    person2Id: str
    relation: str  # spouse, couple, child (person1 the parent), friend, colleague, family
    label: str | None = None
    fromDate: dt.date | None = None
    toDate: dt.date | None = None


class RelationshipOut(Model):
    id: str
    person1: Named
    person2: Named
    relation: str
    label: str | None
    fromDate: dt.date | None
    toDate: dt.date | None
    endsOn: dt.date | None  # its end, or for a marriage the first death
    # A marriage's confirmations (S10.10.4): None for the other relations; until both, it
    # counts for gifts only. canConfirm: this user may confirm a side still waiting.
    confirmed: bool | None
    waitingFor: list[Named]
    canConfirm: bool
    access: Access
    version: int


def _named(s, person_id: str) -> Named:
    p = s.get(Person, person_id)
    return Named(id=p.id, name=p.name, deleted=p.deleted)


def _rel_out(s, c: Caller, r: Relationship) -> RelationshipOut:
    # A marriage waits for either spouse while neither has confirmed it (S10.10.4).
    waiting = (
        [
            _named(s, pid)
            for pid, at in ((r.person1Id, r.confirmed1At), (r.person2Id, r.confirmed2At))
            if at is None
        ]
        if r.relation == "spouse" and not people.confirmed(r)
        else []
    )
    return RelationshipOut(
        id=r.id,
        person1=_named(s, r.person1Id),
        person2=_named(s, r.person2Id),
        relation=r.relation,
        label=r.label,
        fromDate=r.fromDate,
        toDate=r.toDate,
        endsOn=people.ended_on(s, r),
        confirmed=people.confirmed(r) if r.relation == "spouse" else None,
        waitingFor=waiting,
        canConfirm=any(people.may_confirm(s, c.id, w.id) for w in waiting),
        access=Access.of(access.perms(s, Relationship, r.id, c.id) or access.READ),
        version=r.version,
    )


@router.get("/relationships", response_model=list[RelationshipOut])
def list_relationships(request: Request, person: str | None = None, c: Caller = Depends(caller)):
    """The stored relationships of a person (the caller's own by default)."""
    with server(request).db.read(user=c.id) as s:
        me = s.get(User, c.id)
        pid = person or me.personId
        people.get(s, c.id, pid)
        rows = [
            r
            for r in people.live_relationships(s, [pid])
            if all(
                (x := s.get(Person, i)) is not None
                and (x.deleted or people.readable(s, c.id, x.id))
                for i in (r.person1Id, r.person2Id)
            )
        ]
        rows.sort(key=sort_key(Relationship))
        return [_rel_out(s, c, r) for r in rows]


def _apply(s, c: Caller, r: Relationship, body: RelationshipIn, kept=()) -> None:
    """`kept`: the people the relationship names already, who stay though no longer offered
    (R3.14); another is one the caller may choose."""
    for i in (body.person1Id, body.person2Id):
        people.get(s, c.id, i)
    refuse_all([
        *people.unchoosable(s, "person1Id", [body.person1Id], kept),
        *people.unchoosable(s, "person2Id", [body.person2Id], kept),
    ])  # fmt: skip
    if not people.may_relate(s, c.id, body.person1Id, body.person2Id):
        raise Problem(403, "not-in-it", "Only an admin can add a relationship you are not in.")
    if body.relation != "family":
        # Only family has a label (S10.10.4): another relation sent one refuses it (R3.11).
        refuse_all(not_of_kind({"label": body.label}))
    a, b = people.ordered(body.relation, body.person1Id, body.person2Id)
    r.person1Id, r.person2Id, r.relation = a, b, body.relation
    r.label = (body.label or "").strip() or None
    r.fromDate, r.toDate = body.fromDate, body.toDate
    people.check(s, r)
    dup = s.scalars(
        select(Relationship).where(
            Relationship.person1Id == a,
            Relationship.person2Id == b,
            Relationship.relation == r.relation,
            Relationship.fromDate.is_(None)
            if r.fromDate is None
            else Relationship.fromDate == r.fromDate,
            Relationship.deleted == false(),
            Relationship.id != r.id,
        )
    ).first()
    if dup is not None:
        raise refuse("relation", "relationship-exists", "That relationship is already here.", 409)


def _rewash(s, *rels: tuple[str, str, str]) -> None:
    """A marriage that begins, ends or changes its dates changes whose trades are wash sales
    (S3.8): the users in it have theirs worked out again."""
    from .. import washes

    users = set()
    for relation, a, b in rels:
        if relation == "spouse":
            users |= {u.id for u in (people.user_of(s, a), people.user_of(s, b)) if u}
    s.flush()
    for uid in sorted(users):
        washes.recompute(s, uid)


def _relate(s, c: Caller, body, rel_id: str) -> Relationship:
    r = Relationship(
        id=rel_id, person1Id=body.person1Id, person2Id=body.person2Id, relation=body.relation
    )
    _apply(s, c, r, body)
    people.confirm(s, c.id, r)
    s.add(r)
    s.flush()
    _rewash(s, (r.relation, r.person1Id, r.person2Id))
    activity.record(s, "relationship.saved", actor=c.id, owner=c.id)
    return r


def _editable(s, c: Caller, rel_id: str) -> Relationship:
    r = s.get(Relationship, rel_id)
    if r is None or r.deleted:
        raise Problem(404, "not-found", "Not found")
    for i in (r.person1Id, r.person2Id):
        people.get(s, c.id, i)
    if not people.may_relate(s, c.id, r.person1Id, r.person2Id):
        raise Problem(403, "not-in-it", "Only an admin can change a relationship you are not in.")
    return r


@router.post("/relationships/{rel_id}/confirm", response_model=RelationshipOut)
def confirm_relationship(rel_id: str, request: Request, c: Caller = Depends(caller)):
    """A spouse confirms the marriage from their own Profile, or an admin for a person who
    isn't a user (S10.10.4); once either has, it counts for wash sales and tax books."""
    with server(request).db.tx(user=c.id) as s:
        r = s.get(Relationship, rel_id)
        if r is None or r.deleted:
            raise Problem(404, "not-found", "Not found")
        for i in (r.person1Id, r.person2Id):
            people.get(s, c.id, i)
        if r.relation != "spouse":
            raise Problem(409, "not-a-marriage", "Only a marriage is confirmed.")
        if not people.confirm(s, c.id, r):
            raise Problem(403, "not-yours-to-confirm", "Only the other spouse confirms this.")
        s.flush()
        _rewash(s, (r.relation, r.person1Id, r.person2Id))
        activity.record(s, "relationship.confirmed", actor=c.id, owner=c.id)
        return _rel_out(s, c, r)


class RelationshipRecord(RelationshipIn):
    """A relationship as a draft saves it (S10.10.4): a marriage changed in any way is
    confirmed again, by whoever changed it for the sides they may confirm."""

    person1Id: IdOf("Persn")  # type: ignore[valid-type]
    person2Id: IdOf("Persn")  # type: ignore[valid-type]


def _relationship_update(ctx, r: Relationship, body: RelationshipRecord) -> None:
    s, c = ctx.s, ctx.caller
    before = (r.relation, r.person1Id, r.person2Id)
    dates = (r.fromDate, r.toDate)
    _apply(s, c, r, body, before[1:])
    changed = before != (r.relation, r.person1Id, r.person2Id) or dates != (r.fromDate, r.toDate)
    people.confirm(s, c.id, r, fresh=changed)
    s.flush()
    _rewash(s, before, (r.relation, r.person1Id, r.person2Id))


def _relationship_delete(ctx, r: Relationship) -> None:
    r.mark_deleted(ctx.caller.id)
    ctx.s.flush()
    _rewash(ctx.s, (r.relation, r.person1Id, r.person2Id))


save.register(
    save.Kind(
        prefix="Rltn",
        entity=Relationship,
        fields=RelationshipRecord,
        create=lambda ctx, record_id, body: _relate(ctx.s, ctx.caller, body, record_id),
        editable=lambda ctx, record_id: _editable(ctx.s, ctx.caller, record_id),
        current=lambda ctx, r: {f: getattr(r, f) for f in RelationshipIn.model_fields},
        update=_relationship_update,
        delete=_relationship_delete,
        read=lambda ctx, record_id: _rel_out(ctx.s, ctx.caller, ctx.s.get(Relationship, record_id)),
    )
)


# ---------- a person in a dialog's draft (S12.15, S13.8.11) ----------


class PersonRecord(Model):
    """A person as a draft saves them. `differentPerson`, on a new one, says a name already
    here is someone else, told apart by birth year (S10.10.3)."""

    name: str
    sex: str | None = None
    birthMonth: int | None = None
    birthDay: int | None = None
    birthYear: int | None = None
    diedOn: dt.date | None = None
    private: bool = False
    differentPerson: bool = False


def _person_create(ctx, record_id: str, body: PersonRecord) -> None:
    s, c = ctx.s, ctx.caller
    values = check_person_fields(body)
    if not body.differentPerson:
        refuse_clash(s, values["name"], values["birthYear"])
    elif people.clash(s, values["name"], values["birthYear"]) is not None:
        raise refuse(
            "birthYear",
            "not-told-apart",
            "Must tell them apart: give both birth years, different ones.",
        )
    s.add(Person(id=record_id, ownerId=c.id, private=body.private, **values))


def _person_editable(ctx, record_id: str) -> Person:
    """Only the person, whoever added them, or an admin changes them (S10.10.2)."""
    return people.get(ctx.s, ctx.caller.id, record_id, change=True)


def _person_current(ctx, p: Person) -> dict:
    return {
        **{f: getattr(p, f) for f in ("name", "sex", "birthMonth", "birthDay", "birthYear")},
        "diedOn": p.diedOn,
        "private": p.private,
    }


def _local_user(s, person_id: str) -> bool:
    """A person who is a user of this server (a linked server's user stays as private as the
    person they were joined to, S10.10.1)."""
    u = people.user_of(s, person_id)
    return u is not None and u.linkId is None


def _person_update(ctx, p: Person, body: PersonRecord) -> None:
    s, c = ctx.s, ctx.caller
    values = check_person_fields(body)
    if (values["name"], values["birthYear"]) != (p.name, p.birthYear):
        refuse_clash(s, values["name"], values["birthYear"], exclude=p.id)
    if body.private != p.private and _local_user(s, p.id):
        # Every user is a person the household sees (S10.10.1), whoever added them first.
        raise refuse(
            "private",
            "person-is-user",
            "Cannot make a user private: a user is seen by the whole household.",
        )
    if body.private != p.private and p.ownerId != c.id:
        raise refuse("private", "not-creator", "Only whoever added them makes them private.")
    died = p.diedOn != body.diedOn
    values["private"] = body.private
    people.change(s, p, {k: v for k, v in values.items() if getattr(p, k) != v})
    if died:  # a death ends a marriage on that day (S10.10.4.2)
        s.flush()
        _rewash(
            s,
            *[(r.relation, r.person1Id, r.person2Id) for r in people.live_relationships(s, [p.id])],
        )


def _person_delete(ctx, p: Person) -> None:
    """A person who isn't a user. Gifts bought, given or received keep them by name; ideas and
    planned gifts for them alone go with them, and they leave every gift plan's receivers
    (S7.8.6). Their residence periods go with them, on every home of the household, seen by the
    saver or not (S1.10.4, R3.10)."""
    if people.user_of(ctx.s, p.id) is not None:
        raise refuse(
            None, "person-is-user", "Cannot delete a user's person: make the user inactive."
        )
    gifts.delete_person(ctx.s, p, ctx.caller.id)
    with scoping.as_server(ctx.s, "a deleted person's residence periods go with them") as srv:
        for period in srv.scalars(
            ordered(
                select(ResidencePeriod).where(
                    ResidencePeriod.personId == p.id, ResidencePeriod.deleted == false()
                ),
                "default",
            )
        ):
            period.mark_deleted(ctx.caller.id)


save.register(
    save.Kind(
        prefix="Persn",
        entity=Person,
        fields=PersonRecord,
        create=_person_create,
        editable=_person_editable,
        current=_person_current,
        update=_person_update,
        delete=_person_delete,
        read=lambda ctx, record_id: _row(ctx.s, ctx.caller, record_id),
    )
)
