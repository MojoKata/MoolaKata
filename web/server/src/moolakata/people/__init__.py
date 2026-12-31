"""People and their relationships (requirements S10.10): every user is a person, people are the
household's unless private, one person is added once, and dated relationships say who is
married to whom on a given day, for wash sales (S3.8) and joint tax books (S8.14.1), once
either spouse has confirmed it."""

import calendar
import datetime as dt
import re
from dataclasses import dataclass

from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from .. import access, clock, ids
from ..errors import TEXT_CODES, FieldError, Problem, text_problems
from ..store import scoping, sortings
from ..store.entities.education import Person, Relationship
from ..store.entities.users import User

SEXES = ("male", "female")
# A name is one line of printable text: a line break would break an email's subject, and any
# control character shows oddly wherever the name does (S10.1.1, S10.10.1). Every control
# character (category Cc: C0, DEL and C1, next line among them) and the line and paragraph
# separators (Zl, Zp), which break a line as a newline does.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
ONE_LINE = "Must be a name on one line, without tabs or control characters."


# The codes `name_problems` gives, each after its subject (S13.8.3): a text's, and one of its
# own for a name not on one line.
NAME_CODES = (*TEXT_CODES, "not-one-line")


def name_problems(field: str, subject: str, name: str | None, most: int = 80) -> list[FieldError]:
    """Every problem a typed name has (R3.11), each with a code of its own after `subject`
    (S13.8.3): a blank is missing, and nothing else is said of it; one given is too long,
    not on one line, or both."""
    e = text_problems(field, subject, name, most)
    if (name or "").strip() and CONTROL.search(name.strip()):
        e.append(FieldError(field, f"{subject}-not-one-line", ONE_LINE))
    return e


def birthday_problems(month: int | None, day: int | None, year: int | None) -> list[FieldError]:
    """Every problem a birthday has (S10.10.1, R3.11), typed as one field and kept as its
    month, day and year, each with a code of its own (S13.8.3): none is no birthday; one
    given has a month, a day, and a day that month has (Feb 29 only in a leap year, or with
    no year known). Its year is checked apart, by its own bounds."""
    if month is None and day is None:
        return []
    e = []
    if month is None:
        e.append(FieldError("birthMonth", "birthday-no-month", "Must have a month."))
    elif not 1 <= month <= 12:
        e.append(FieldError("birthMonth", "birthday-month-invalid", "Must be a month, 1 to 12."))
    if day is None:
        e.append(FieldError("birthDay", "birthday-no-day", "Must have a day."))
    else:
        # 2000 is a leap year: Feb 29 without a year is a day February has.
        known = year if year is not None and 1 <= year <= 9999 else 2000
        last = calendar.monthrange(known, month)[1] if month and 1 <= month <= 12 else 31
        if not 1 <= day <= last:
            e.append(
                FieldError("birthDay", "birthday-not-in-month", "Must be a day that month has.")
            )
    return e


def one_line(text: str) -> str:
    """A name another server sent, on one line as a name typed here must be (S10.1.1): each
    control character a space, and runs of spaces one."""
    return " ".join(CONTROL.sub(" ", text).split())


RELATIONS = ("spouse", "couple", "child", "friend", "colleague", "family")


def make(
    s: Session,
    name: str,
    sex: str,
    owner_id: str,
    birth_year: int | None = None,
) -> Person:
    """A new person, added by `owner_id`; a user's own is made with the user, before it
    (User.personId), by whoever made the user: System for the first admin and a linked
    server's users (S10.1.10)."""
    if sex not in SEXES:
        raise Problem(
            422,
            "sex-invalid",
            "Must be female or male.",
            [FieldError("sex", "sex-invalid", "Must be female or male.")],
        )
    p = Person(
        id=ids.new_id("Persn"), name=name.strip(), sex=sex, ownerId=owner_id, birthYear=birth_year
    )
    s.add(p)
    s.flush()
    return p


def for_new_user(s: Session, name: str, sex: str, by: str) -> Person:
    """The person a new user is: one already here under that name who isn't a user yet (a
    child on someone's gift list who now signs in), else a new one (S10.10.1, S10.10.3)."""
    taken = set(s.scalars(select(User.personId).where(User.deleted == false())))
    free = [p for p in same_name(s, name) if p.id not in taken]
    if len(free) == 1:
        p = s.get(Person, free[0].id)
        p.sex, p.private = sex, False
        return p
    return make(s, name, sex, by)


def _bare(s: Session, person_id: str) -> bool:
    """A person nothing here names yet: no gift plan, gift or relationship. Read as the server
    (S10.10.1): a join removes the person, so whatever names them counts, read by the asker
    or not, and the removed rows are left out here, not by the asker's view (See GH #737)."""
    from ..store.entities.education import GiftPerson, GiftPlanReceiver

    return not any(
        s.scalars(scoping.unscoped(q.limit(1), "whether anything here names a person")).first()
        for q in (
            select(GiftPlanReceiver.planId).where(
                GiftPlanReceiver.personId == person_id, GiftPlanReceiver.deleted == false()
            ),
            select(GiftPerson.giftId).where(
                GiftPerson.personId == person_id, GiftPerson.deleted == false()
            ),
            select(Relationship.id).where(
                or_(Relationship.person1Id == person_id, Relationship.person2Id == person_id),
                Relationship.deleted == false(),
            ),
        )
    )


def may_join(s: Session, user_id: str, p: Person) -> list[User]:
    """The remote users who may be this person (S10.10.1): of the same name, with a person of
    their own that nothing names yet; offered to someone who may change this one, a person
    who isn't a user."""
    if p.deleted or user_of(s, p.id) is not None or not changeable(s, user_id, p.id):
        return []
    out = []
    for u in s.scalars(
        sortings.ordered(
            select(User).where(
                User.linkId.is_not(None),
                User.deleted == false(),
                func.lower(User.displayName) == p.name.lower(),
            ),
            "default",
        )
    ):
        own = s.get(Person, u.personId)
        made = own is not None and own.ownerId == ids.SYSTEM  # with the user, by its link
        if made and own.id != p.id and _bare(s, own.id):
            out.append(u)
    return out


def join(s: Session, user_id: str, p: Person, remote: User) -> None:
    """A remote user joined to a person here, by someone who may change that person; the
    person stays as private as it was, and the remote user's own person goes."""
    if remote not in may_join(s, user_id, p):
        raise Problem(409, "cannot-join", "That user cannot be joined to this person.")
    # The remote user's record and its own person are the link's, not the joiner's to
    # change: the server joins them, for one who may change the person.
    with scoping.as_server(s, "a linked server's user joined to a person") as srv:
        r = srv.get(User, remote.id)
        own = srv.get(Person, r.personId)
        r.personId = p.id
        srv.flush()
        own.mark_deleted(user_id)


def of_user(s: Session, user_id: str) -> Person | None:
    u = s.get(User, user_id)
    return s.get(Person, u.personId) if u is not None else None


def user_of(s: Session, person_id: str) -> User | None:
    return s.scalars(
        select(User).where(User.personId == person_id, User.deleted == false())
    ).first()


def users_by_person(s: Session) -> dict[str, User]:
    return {
        u.personId: u
        for u in s.scalars(sortings.ordered(select(User).where(User.deleted == false()), "default"))
    }


def birth_year(s: Session, user_id: str) -> int | None:
    p = of_user(s, user_id)
    return p.birthYear if p else None


# ---- Who sees and changes a person (S10.10.2) ----


def is_admin(s: Session, user_id: str) -> bool:
    from ..auth.users import admin_ids

    return user_id in admin_ids(s)


def visible(s: Session, user_id: str) -> list[tuple[Person, str]]:
    """The people the user reads (PersonAccess), by name: *owner* for those they may change,
    *read* for the rest."""
    return [
        (p, "owner" if perms.writable else "read")
        for p, perms in access.listing(s, Person, user_id, sorting="default")
    ]


def choosable(s: Session, user_id: str) -> list[tuple[Person, access.Perms]]:
    """The people the user may choose for something new (R3.14), with what they hold of each:
    those they read, which leaves out one private to another, but an inactive user's person.
    Every list that offers people reads it (the household's people, a picker, a suggestion);
    a record that already names one of them keeps them, by its own reference."""
    inactive = sorted(_inactive_people(s))
    return access.listing(s, Person, user_id, Person.id.not_in(inactive), sorting="default")


def _inactive_people(s: Session) -> set[str]:
    """The inactive users' people. Read as the server: a user's session may no longer read an
    inactive user, and only the ids are used, to leave their people out."""
    q = select(User.personId).where(
        User.deleted == false(), User.active == false(), User.personId.is_not(None)
    )
    return set(s.scalars(scoping.unscoped(q, "the inactive users' people (R3.14)")))


def unchoosable(s: Session, field: str, person_ids, kept=()) -> list[FieldError]:
    """Each person a save names anew who is not one to choose for something new (`choosable`,
    R3.14), refused at `field` as `person-inactive`: an inactive user's person. One the record
    already names (`kept`) saves again. One the caller does not read at all, private to
    another, is left to the save's own refusal of someone unknown, which names no one."""
    new = [p for p in dict.fromkeys(person_ids) if p and p not in set(kept)]
    gone = [p for p in new if p in _inactive_people(s)] if new else []
    named = names(s, gone)
    return [
        FieldError(field, "person-inactive", f"{named[p]} must be an active user to be chosen.")
        for p in gone
    ]


def names(s: Session, person_ids: list[str]) -> dict[str, str]:
    """Each person's name, whether or not the reader may see the person: a record the reader
    sees names whoever it names (R3.14), and only the name is read."""
    stmt = select(Person.id, Person.name).where(Person.id.in_(person_ids))
    return dict(
        s.execute(scoping.unscoped(stmt, "the names a record the reader sees names (R3.14)")).all()
    )


def readable(s: Session, user_id: str, person_id: str) -> bool:
    return access.perms(s, Person, person_id, user_id) is not None


def changeable(s: Session, user_id: str, person_id: str) -> bool:
    p = access.perms(s, Person, person_id, user_id)
    return p is not None and p.writable


def get(s: Session, user_id: str, person_id: str, change: bool = False) -> Person:
    """A person the user reads, or with `change` one they may change (S10.10.2)."""
    perms = access.perms(s, Person, person_id, user_id)
    p = s.get(Person, person_id) if perms is not None else None
    if p is None:
        raise Problem(404, "not-found", "Not found")
    if change and not perms.writable:
        raise Problem(
            403,
            "person-read-only",
            "Only the person, whoever added them, or an admin changes them.",
        )
    return p


def change(s: Session, p: Person, values: dict) -> None:
    """A person's own fields; a user's display name is their person's name (S10.10.1)."""
    for k, v in values.items():
        setattr(p, k, v)
    if "name" not in values:
        return
    with s.no_autoflush:  # one save of the user, with whatever else changed on it
        u = user_of(s, p.id)
    if u is not None:
        u.displayName = p.name


# ---- One person, once (S10.10.3) ----


@dataclass(frozen=True)
class Named:
    """A person as the one-person-once check sees them, read as the server: the check names
    one the user may not read (S10.10.3)."""

    id: str
    name: str
    birthYear: int | None
    private: bool
    ownerId: str | None
    creator: str | None  # who added them, by name


def same_name(s: Session, name: str, exclude: str | None = None) -> list[Named]:
    q = (
        select(Person.id, Person.name, Person.birthYear, Person.private, Person.ownerId)
        .add_columns(select(User.displayName).where(User.id == Person.ownerId).scalar_subquery())
        .where(Person.deletedAt.is_(None), func.lower(Person.name) == name.strip().lower())
    )
    if exclude:
        q = q.where(Person.id != exclude)
    return [Named(*r) for r in s.execute(scoping.unscoped(q, "one person, once"))]


def told_apart(a: int | None, b: int | None) -> bool:
    """A different person with the same name: both have birth years, and they differ."""
    return a is not None and b is not None and a != b


def clash(s: Session, name: str, birth_year: int | None, exclude: str | None = None):
    """The person already here under this name that a new one can't be told apart from."""
    for p in same_name(s, name, exclude):
        if not told_apart(p.birthYear, birth_year):
            return p
    return None


# ---- Relationships (S10.10.4) ----


def live_relationships(s: Session, person_ids: list[str] | None = None) -> list[Relationship]:
    q = select(Relationship).where(Relationship.deleted == false())
    if person_ids is not None:
        q = q.where(
            or_(Relationship.person1Id.in_(person_ids), Relationship.person2Id.in_(person_ids))
        )
    return list(s.scalars(q))


def _deaths(s: Session, r: Relationship, deaths: dict[str, dt.date] | None) -> list[dt.date]:
    """The deaths that end a marriage or a couple (S10.10.4.2); the rest end only by date."""
    if r.relation not in ("spouse", "couple"):
        return []
    if deaths is None:
        deaths = {
            p.id: p.diedOn
            for p in (s.get(Person, r.person1Id), s.get(Person, r.person2Id))
            if p is not None and p.diedOn
        }
    return [deaths[i] for i in (r.person1Id, r.person2Id) if i in deaths]


def ended_on(s: Session, r: Relationship):
    """When a relationship ends, as shown: its own end date, or for a marriage or a couple
    the first death."""
    ends = ([r.toDate] if r.toDate else []) + _deaths(s, r, None)
    return min(ends) if ends else None


def held_until(s: Session, r: Relationship, deaths: dict[str, dt.date] | None = None):
    """The first day a relationship no longer holds: its end date, or the day after the first
    death, since a marriage or a couple holds through the day of a death (S10.10.4.2)."""
    after = [d + dt.timedelta(days=1) for d in _deaths(s, r, deaths)]
    ends = ([r.toDate] if r.toDate else []) + after
    return min(ends) if ends else None


def holds_on(s: Session, r: Relationship, day: dt.date, deaths=None) -> bool:
    """Whether a relationship holds on a day: from its start, up to (not on) its end date, and
    through the day of a death that ends it."""
    if r.fromDate and day < r.fromDate:
        return False
    end = held_until(s, r, deaths)
    return end is None or day < end


def other(r: Relationship, person_id: str) -> str:
    return r.person2Id if r.person1Id == person_id else r.person1Id


def confirmed(r: Relationship) -> bool:
    """A marriage either spouse has confirmed (S10.10.4); other relations need no confirming."""
    return r.relation != "spouse" or r.confirmed1At is not None or r.confirmed2At is not None


def may_confirm(s: Session, user_id: str, person_id: str) -> bool:
    """A spouse confirms their own side, from their own Profile; an admin confirms for a person
    who isn't a user."""
    me = of_user(s, user_id)
    if me is not None and me.id == person_id:
        return True
    u = user_of(s, person_id)
    return (u is None or u.linkId is not None) and is_admin(s, user_id)


def confirm(s: Session, user_id: str, r: Relationship, fresh: bool = False) -> bool:
    """The sides of a marriage this user may confirm, confirmed now; `fresh` (the marriage
    changed) clears the others first. Whether either side changed."""
    if r.relation != "spouse":
        r.confirmed1At = r.confirmed2At = None
        return False
    if fresh:
        r.confirmed1At = r.confirmed2At = None
    now = clock.now()
    changed = False
    if r.confirmed1At is None and may_confirm(s, user_id, r.person1Id):
        r.confirmed1At, changed = now, True
    if r.confirmed2At is None and may_confirm(s, user_id, r.person2Id):
        r.confirmed2At, changed = now, True
    return changed


def spouse_on(s: Session, person_id: str, day: dt.date, confirmed_only: bool = False) -> str | None:
    for r in live_relationships(s, [person_id]):
        if r.relation == "spouse" and holds_on(s, r, day) and (confirmed(r) or not confirmed_only):
            return other(r, person_id)
    return None


def spouse_user_on(s: Session, user_id: str, day: dt.date) -> str | None:
    """The local user married to this one on a day, by a confirmed marriage: for wash sales
    and tax books, which an unconfirmed marriage never reaches (S10.10.4)."""
    me = of_user(s, user_id)
    if me is None:
        return None
    sp = spouse_on(s, me.id, day, confirmed_only=True)
    u = user_of(s, sp) if sp else None
    return u.id if u is not None and u.linkId is None else None


def spouse_users_ever(s: Session, user_id: str) -> set[str]:
    """Every local user ever married to this one, by a confirmed marriage."""
    me = of_user(s, user_id)
    if me is None:
        return set()
    out = set()
    for r in live_relationships(s, [me.id]):
        if r.relation == "spouse" and confirmed(r):
            u = user_of(s, other(r, me.id))
            if u is not None and u.linkId is None:
                out.add(u.id)
    return out


def joint_filers(s: Session, user_a: str, user_b: str, year: int) -> bool:
    """Spouses on the last day of the year, or married until one of them died in it, by a
    confirmed marriage (S8.14.1)."""
    a, b = of_user(s, user_a), of_user(s, user_b)
    if a is None or b is None:
        return False
    for r in live_relationships(s, [a.id]):
        if r.relation != "spouse" or other(r, a.id) != b.id or not confirmed(r):
            continue
        if holds_on(s, r, dt.date(year, 12, 31)):
            return True
        death = min((d for d in (a.diedOn, b.diedOn) if d), default=None)
        if (
            death
            and death.year == year
            and (r.toDate is None or r.toDate >= death)
            and (r.fromDate is None or r.fromDate <= death)
        ):
            return True
    return False


def _ancestors(rels: list[Relationship], person_id: str) -> set[str]:
    parents: dict[str, set[str]] = {}
    for r in rels:
        if r.relation == "child":
            parents.setdefault(r.person2Id, set()).add(r.person1Id)
    seen: set[str] = set()
    todo = [person_id]
    while todo:
        for p in parents.get(todo.pop(), ()):
            if p not in seen:
                seen.add(p)
                todo.append(p)
    return seen


def check(s: Session, r: Relationship) -> None:
    """At most one spouse at a time, and no one their own ancestor (S10.10.4.1)."""
    errors: list[FieldError] = []
    if r.relation not in RELATIONS:
        errors.append(FieldError("relation", "relation-invalid", "Must be one of the relations."))
    if r.person1Id == r.person2Id:
        errors.append(FieldError("person2Id", "same-person", "Must be two different people."))
    # One ending the day it begins held on no day: it holds up to, not on, its end (See GH #744).
    if r.fromDate and r.toDate and r.toDate <= r.fromDate:
        errors.append(FieldError("toDate", "dates-invalid", "Must end after it begins."))
    if errors:
        raise Problem(422, errors[0].code, errors[0].message, errors)
    others = [x for x in live_relationships(s) if x.id != r.id]
    if r.relation == "child" and r.person2Id in _ancestors(others, r.person1Id):
        raise Problem(
            422,
            "ancestor-loop",
            "No one is their own ancestor.",
            [FieldError("person2Id", "ancestor-loop", "No one is their own ancestor.")],
        )
    if r.relation == "spouse":
        far = dt.date.max
        start, end = r.fromDate or dt.date.min, held_until(s, r) or far
        for x in others:
            if x.relation != "spouse" or not (
                {x.person1Id, x.person2Id} & {r.person1Id, r.person2Id}
            ):
                continue
            xs, xe = x.fromDate or dt.date.min, held_until(s, x) or far
            if start < xe and xs < end:
                raise Problem(
                    422,
                    "one-spouse",
                    "At most one spouse at a time.",
                    [FieldError("fromDate", "one-spouse", "At most one spouse at a time.")],
                )


def ordered(relation: str, a: str, b: str) -> tuple[str, str]:
    """A child runs parent to child; the rest are kept with the smaller id first."""
    return (a, b) if relation == "child" or a < b else (b, a)


def may_relate(s: Session, user_id: str, a: str, b: str) -> bool:
    """A user adds relationships they are in; an admin adds any."""
    me = of_user(s, user_id)
    return (me is not None and me.id in (a, b)) or is_admin(s, user_id)


def today() -> dt.date:
    return clock.today()
