"""The order people are named in (requirements S10.10.7), as Person's sortings declare it
(docs/schema.md §9): a couple by (sex, name), men first; a person's children oldest first."""

import datetime as dt
import itertools
from dataclasses import dataclass, field

import pytest

from moolakata.store.entities.education import Person
from moolakata.store.sortings import sort_key

_n = itertools.count(1)


@dataclass
class P:
    name: str
    birthDate: dt.date | None = None
    sex: str | None = None
    id: str = field(default_factory=lambda: f"Prson_{next(_n)}")


def named(couple: list[tuple[str, str]]) -> list[str]:
    people = [P(n, sex=sex) for sex, n in couple]
    return [p.name for p in sorted(people, key=sort_key(Person, "couple"))]


@pytest.mark.parametrize(
    ("couple", "want"),
    [
        ([("female", "Jane"), ("male", "John")], ["John", "Jane"]),  # however they were added
        ([("male", "John"), ("female", "Jane")], ["John", "Jane"]),
        ([("female", "Ann"), ("male", "Zed")], ["Zed", "Ann"]),  # the sex first, then the name
        ([("female", "Zoe"), ("female", "ann")], ["ann", "Zoe"]),  # the name, in any case
        ([("male", "Max"), ("male", "Ben")], ["Ben", "Max"]),
    ],
)
def test_a_couple_is_named_by_sex_then_name(couple, want):
    assert named(couple) == want


def test_children_are_listed_oldest_first():
    kids = [
        P("Lisa", dt.date(2018, 10, 20)),
        P("No date"),
        P("Bart", dt.date(2012, 3, 3)),
        P("May", dt.date(2012, 5, 1)),
        P("Twin b", dt.date(2015, 6, 1)),
        P("Twin A", dt.date(2015, 6, 1)),
        P("March 4th", dt.date(2012, 3, 4)),
    ]
    got = [k.name for k in sorted(kids, key=sort_key(Person, "oldest first"))]
    assert got == [
        "Bart",  # 2012-03-03
        "March 4th",  # a day later
        "May",
        "Twin A",  # twins by name, in any case
        "Twin b",
        "Lisa",
        "No date",  # no birth date: last
    ]
