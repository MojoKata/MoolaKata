"""What Activity's entries name (S10.8, S12.1.3): each thing an entry is about, as it was named,
read as the server since the reader may no longer read it. `_names` is called directly on a page
of entries made by hand, one about each kind, beside records no entry is about."""

from conftest import make_user

from moolakata import activity, clock, ids
from moolakata.store.entities.accounts import Account
from moolakata.store.entities.budgets import Budget
from moolakata.store.entities.core import Activity
from moolakata.store.entities.education import GiftPlan, Person
from moolakata.store.entities.giving import GivingPlan
from moolakata.store.entities.links import Link
from moolakata.store.entities.projections import Projection
from moolakata.store.entities.sharing import Portfolio
from moolakata.store.entities.taxes import TaxBook
from moolakata.store.entities.users import Group
from moolakata.ui.activity import _names


def _household(s, owner: str) -> tuple[dict[str, tuple[str, str]], set[tuple[str, str]]]:
    """One record of each kind an entry names: those the page's entries are about, by a label,
    as (kind, id); and those no entry is about."""
    gone = clock.now()

    def add(kind, row, deleted=False):
        if deleted:
            row.deletedAt = gone
        s.add(row)
        s.flush()  # each row before the next, so a gift plan's person is in when it is
        return kind, row.id

    def person(name, deleted=False):
        return add("person", Person(id=ids.new_id("Persn"), name=name, sex="female"), deleted)

    def link(state="active", **names):
        return add("link", Link(id=ids.new_id("Link"), state=state, role="inviter", **names))

    def account(name, deleted=False):
        return add(
            "account",
            Account(id=ids.new_id("Acct"), ownerId=owner, name=name, type="checking"),
            deleted,
        )

    def portfolio(name):
        return add("portfolio", Portfolio(id=ids.new_id("Portf"), ownerId=owner, name=name))

    def projection(name):
        return add(
            "projection",
            Projection(id=ids.new_id("Prjct"), ownerId=owner, name=name, goal="retirement"),
        )

    def budget(name):
        return add("budget", Budget(id=ids.new_id("Bdgt"), ownerId=owner, name=name))

    def gift_plan(who, deleted=False):
        return add(
            "gift-plan", GiftPlan(id=ids.new_id("GfPln"), ownerId=owner, personId=who[1]), deleted
        )

    def giving_plan(year, deleted=False):
        return add(
            "giving-plan", GivingPlan(id=ids.new_id("GvPln"), ownerId=owner, year=year), deleted
        )

    def tax_book(year, deleted=False):
        return add("tax-book", TaxBook(id=ids.new_id("TaxBk"), ownerId=owner, year=year), deleted)

    # Three people, so a gift plan joined to the wrong one, or to every one, is told apart.
    kim, lee, max_ = person("Kim"), person("Lee"), person("Max")
    about = {
        "group": add("group", Group(id=ids.new_id("Group"), name="Family")),
        "account": account("Checking"),
        "closed account": account("Old Savings", deleted=True),
        "portfolio": portfolio("Growth"),
        "projection": projection("Retire"),
        "budget": budget("Home"),
        "person": kim,
        "deleted person": person("Ned", deleted=True),
        "link": link(peerName="doe-parents", householdName="Jeremy & Candace"),
        "unnamed link": link(householdName="The Smiths"),
        "new link": link(state="pending"),
        "gift plan": gift_plan(kim),
        "second gift plan": gift_plan(lee),
        "deleted gift plan": gift_plan(max_, deleted=True),
        "giving plan": giving_plan(2025),
        "deleted giving plan": giving_plan(2024, deleted=True),
        "tax book": tax_book(2025),
        "deleted tax book": tax_book(2024, deleted=True),
    }
    other = {
        account("Unseen"),
        portfolio("Unseen"),
        projection("Unseen"),
        budget("Unseen"),
        lee,
        link(peerName="unseen"),
        gift_plan(max_),
        giving_plan(2023),
        tax_book(2023),
    }
    s.flush()
    for kind, i in about.values():
        activity.record(s, f"{kind}.renamed", actor=owner, subject_kind=kind, subject_id=i)
    return about, other


def _named(server):
    """The household made, and the names `_names` gives a page of every entry about it."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        about, other = _household(s, jane.id)
    with server.db.read(unscoped="test") as s:
        return about, other, _names(s, list(s.query(Activity)))


def test_each_kind_is_named_as_the_share_dialog_names_it(server):
    """An account, portfolio, projection, budget and person by their names, a group by its
    name, a link as its server (its household before its first directory, "another server"
    before either: S11.8), a gift plan by its person, a giving plan and a tax book by their
    year (S10.3)."""
    about, _, names = _named(server)
    assert {k: names.get(about[k]) for k in about if not k.startswith(("deleted", "closed"))} == {
        "group": "Family",
        "account": "Checking",
        "portfolio": "Growth",
        "projection": "Retire",
        "budget": "Home",
        "person": "Kim",
        "link": "doe-parents",
        "unnamed link": "The Smiths",
        "new link": "another server",
        "gift plan": "Gift plan for Kim",
        "second gift plan": "Gift plan for Lee",
        "giving plan": "the giving plan for 2025",
        "tax book": "the tax book for 2025",
    }


def test_a_deleted_person_or_shared_plan_is_not_named_but_a_deleted_account_is(server):
    """An account an entry is about keeps its name once deleted (as it was named); a person,
    gift plan, giving plan or tax book deleted since is not named, so it reads "something"."""
    about, _, names = _named(server)
    assert names[about["closed account"]] == "Old Savings"
    for k in ("person", "gift plan", "giving plan", "tax book"):
        assert about["deleted " + k] not in names


def test_only_what_the_page_is_about_is_named(server):
    """Read as the server, the names are those of what the page's entries are about, every
    user's and group's aside: no record no entry is about is read."""
    about, other, names = _named(server)
    assert other.isdisjoint(names)
    named = {about[k] for k in about if not k.startswith("deleted") and k != "group"}
    assert {k for k in names if k[0] not in ("user", "group")} == named
