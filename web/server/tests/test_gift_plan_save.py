"""Gift plans (requirements S7.7, S7.8.5): a plan for one occasion and its date, its receivers,
its givers in place of sharing (never a receiver), its budget for the year and each receiver's,
and deleting one. The helpers here are the gift tests' own, shared by `test_gifts.py` and
`test_gift_edges.py`."""

import datetime as dt
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import asked, change, make, remove, saved

from moolakata import clock
from moolakata import words as msg

T0 = dt.datetime(2026, 10, 11, 12, tzinfo=dt.UTC)  # a Sunday


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def uid(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def me(c) -> str:
    return c.get("/ui/api/profile").json()["personId"]


@pytest.fixture
def doe(server, frozen):
    """Jane and John, married, each signed in; Lisa, their daughter, and Bart, their son,
    people who never sign in."""
    from test_people import relate

    make_user(server, "jane")
    make_user(server, "john", sex="male")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    h = SimpleNamespace(server=server, jane=jane, john=john)
    h.jane_id, h.john_id = uid(jane), uid(john)
    h.jane_p, h.john_p = me(jane), me(john)
    relate(jane, *sorted((h.jane_p, h.john_p)), "spouse", fromDate="2009-06-14")
    h.lisa = person(jane, "Lisa Doe", birthMonth=10, birthDay=20, birthYear=2018)
    h.bart = person(jane, "Bart Doe", "male", birthMonth=3, birthDay=2, birthYear=2015)
    return h


def person(c, name: str, sex: str = "female", **kw) -> str:
    r = make(c, "Persn", name=name, sex=sex, **kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def plan(c, receivers: list[str], occasion: str = "birthday", **kw) -> dict:
    """A plan made in one save, as its dialog makes it, read as `/gift-plans` reads it."""
    r = make(c, "GfPln", occasion=occasion, receivers=receivers, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def plans(c) -> list[dict]:
    return c.get("/ui/api/gift-plans").json()["items"]


def read(c, plan_id: str) -> dict:
    return c.get(f"/ui/api/gift-plans/{plan_id}").json()


def gift(c, **kw) -> dict:
    r = make(c, "Gift", **{"description": "Watercolor set", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def gifts_of(c, **params) -> list[str]:
    return [g["description"] for g in c.get("/ui/api/gifts", params=params).json()["items"]]


def refused(r) -> list[tuple[str, str]]:
    assert r.status_code in (403, 404, 409, 422), r.text
    return [(e["field"], e["code"]) for e in r.json()["errors"]]


# ---- One occasion, and its date (S7.7.1) ----


def test_a_birthday_plan_is_one_persons_and_dated_by_their_birthday(doe):
    p = plan(doe.jane, [doe.lisa])
    assert (p["title"], p["occasionLabel"], p["next"]) == (
        "Lisa Doe's birthday",
        "Birthday",
        {"date": "2026-10-20", "days": 9, "turns": 8},
    )
    assert p["givers"] == [doe.jane_id] and p["access"]["writable"] and not p["past"]
    for receivers in ([], [doe.lisa, doe.bart]):
        r = make(doe.jane, "GfPln", occasion="birthday", receivers=receivers)
        assert refused(r) == [("receivers", "receivers-count-invalid")]


def test_a_birthday_already_past_this_year_is_next_years_and_none_without_a_birthday(doe):
    """A date already gone this year is next year's; a person with no birthday, or who has
    died, gives a birthday plan no date (S7.7.1)."""
    assert plan(doe.jane, [doe.bart])["next"] == {"date": "2027-03-02", "days": 142, "turns": 12}
    nobody = person(doe.jane, "Ann Lee")
    assert plan(doe.jane, [nobody])["next"] is None
    gone = person(doe.jane, "Al Lee", "male", birthMonth=5, birthDay=1, diedOn="2020-01-01")
    assert plan(doe.jane, [gone])["next"] is None


def test_a_birthday_on_29_february_comes_on_the_28th_in_other_years(doe):
    leap = person(doe.jane, "Leah Lee", birthMonth=2, birthDay=29, birthYear=2000)
    assert plan(doe.jane, [leap])["next"]["date"] == "2027-02-28"


def test_a_wedding_plan_is_the_married_couples_and_dated_by_their_marriage(doe):
    """S7.7.1: the couple, two people married to each other; its date the day the marriage
    began, counted in years. Two people not married to each other are refused, and one alone."""
    make_user(doe.server, "dave", sex="male")
    dave = sign_in(doe.server, "dave")
    p = plan(dave, [doe.jane_p, doe.john_p], "wedding")
    assert (p["title"], p["next"]) == (
        "John and Jane's wedding anniversary",
        {"date": "2027-06-14", "days": 246, "turns": 18},
    )
    r = make(dave, "GfPln", occasion="wedding", receivers=[doe.lisa, doe.bart])
    assert refused(r) == [("receivers", "receivers-not-couple")]
    r = make(dave, "GfPln", occasion="wedding", receivers=[doe.jane_p])
    assert refused(r) == [("receivers", "receivers-count-invalid")]


def test_a_holiday_plan_has_one_or_more_receivers_and_the_holidays_date(doe):
    p = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="christmas")
    assert (p["title"], p["next"]) == (
        "Christmas: Bart Doe and Lisa Doe",
        {"date": "2026-12-25", "days": 75, "turns": None},
    )
    many = [person(doe.jane, f"Kid {n}") for n in "ABC"]
    assert plan(doe.jane, many, "holiday", holiday="diwali")["title"] == (
        "Diwali: Kid A, Kid B and Kid C"
    )
    r = make(doe.jane, "GfPln", occasion="holiday", holiday="festivus", receivers=[doe.lisa])
    assert refused(r) == [("holiday", "holiday-invalid")]
    r = make(doe.jane, "GfPln", occasion="holiday", holiday="christmas", receivers=[])
    assert refused(r) == [("receivers", "receivers-count-invalid")]


def test_a_custom_plan_has_its_own_date_from_the_year_it_began(doe):
    """S7.7.1: its name, a day its month has (29 February among them) and the year it began
    when known: no date of theirs before that year."""
    grad = plan(doe.jane, [doe.lisa], "custom", name="Graduation", month=6, day=12, year=2030)
    assert (grad["title"], grad["next"]) == (
        "Graduation: Lisa Doe",
        {"date": "2030-06-12", "days": 1340, "turns": 0},
    )
    house = plan(doe.jane, [doe.lisa, doe.bart], "custom", name="Housewarming", month=2, day=29)
    assert house["next"] == {"date": "2027-02-28", "days": 140, "turns": None}
    since = plan(doe.jane, [doe.bart], "custom", name="First day", month=9, day=1, year=2020)
    assert since["next"] == {"date": "2027-09-01", "days": 325, "turns": 7}


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        ({"name": ""}, [("name", "name-required")]),
        ({"name": "x" * 61}, [("name", "name-too-long")]),
        ({"name": "Two\nlines"}, [("name", "name-not-one-line")]),
        ({"month": None}, [("month", "month-required")]),
        ({"month": 13}, [("month", "month-number-invalid")]),
        ({"month": 4, "day": 31}, [("day", "day-not-in-month")]),
        ({"month": 2, "day": 30}, [("day", "day-not-in-month")]),
        ({"year": 1899}, [("year", "year-invalid")]),
        ({"year": 2127}, [("year", "year-invalid")]),
        ({"holiday": "christmas"}, [("holiday", "field-not-of-kind")]),
        ({"leadDays": -1}, [("leadDays", "lead-invalid")]),
        ({"leadDays": 121}, [("leadDays", "lead-invalid")]),
    ],
)
def test_a_custom_plans_fields_are_refused_at_each(doe, fields, errors):
    base = {"name": "Recital", "month": 5, "day": 2}
    r = make(doe.jane, "GfPln", occasion="custom", receivers=[doe.lisa], **{**base, **fields})
    assert refused(r) == errors


@pytest.mark.parametrize("occasion", ["birthday", "wedding", "holiday"])
def test_a_field_its_occasion_doesnt_have_is_refused_at_it(doe, occasion):
    """R3.11: only a custom plan has a name and a date of its own, only a holiday plan a
    holiday."""
    extra = {"name": "X", "month": 1, "day": 2, "year": 2000}
    if occasion != "holiday":
        extra["holiday"] = "christmas"
    r = make(doe.jane, "GfPln", occasion=occasion, receivers=[doe.lisa], **extra)
    assert {f for f, code in refused(r) if code == "field-not-of-kind"} == set(extra)


def test_a_plans_lead_time_runs_0_to_120_days_and_its_notes_blank_are_none(doe):
    for days in (0, 120):
        assert plan(doe.jane, [doe.lisa], leadDays=days, notes="")["notes"] is None
    assert plan(doe.jane, [doe.lisa])["leadDays"] == 14


def test_changing_a_plans_occasion_and_receivers_keeps_its_gifts(doe):
    p = plan(doe.jane, [doe.lisa])
    gift(doe.jane, planId=p["id"], people=[doe.lisa], status="planned", occasionYear=2026)
    p = saved(
        change(
            doe.jane,
            "GfPln",
            p,
            occasion="holiday",
            holiday="christmas",
            receivers={"add": [doe.bart], "remove": []},
        )
    )
    assert p["title"] == "Christmas: Bart Doe and Lisa Doe"
    assert gifts_of(doe.jane, plan=p["id"]) == ["Watercolor set"]


def test_a_receiver_with_gifts_in_the_plan_is_not_taken_away(doe):
    """A receiver taken away who has gifts in the plan is refused until they are for the
    others alone; one with none goes."""
    p = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="christmas")
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa, doe.bart], status="idea")
    r = change(doe.jane, "GfPln", p, receivers={"add": [], "remove": [doe.lisa]})
    assert refused(r) == [("receivers", "receiver-has-gifts")]
    assert r.json()["errors"][0]["message"] == (
        msg.text("receiver-has-gifts", {"names": "Lisa Doe"})
    )
    saved(change(doe.jane, "Gift", g, people={"add": [], "remove": [doe.lisa]}))
    p = read(doe.jane, p["id"])
    assert saved(change(doe.jane, "GfPln", p, receivers={"add": [], "remove": [doe.lisa]}))[
        "receivers"
    ] == [doe.bart]


def test_a_receiver_is_someone_the_maker_sees(doe, server):
    """R3.14: a private person the maker doesn't see is no receiver of theirs."""
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    hidden = person(dave, "Pat Roe", private=True)
    r = make(doe.jane, "GfPln", receivers=[hidden])
    assert refused(r) == [("receivers", "someone-not-here")]


# ---- Givers, never receivers (S7.7.5, S7.8.5) ----


def test_givers_read_and_change_the_plan_and_others_never_see_it(doe, server):
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    assert [x["id"] for x in plans(doe.john)] == [p["id"]]
    assert plans(dave) == []
    assert dave.get(f"/ui/api/gift-plans/{p['id']}").status_code == 404
    p = saved(change(doe.john, "GfPln", read(doe.john, p["id"]), notes="Loves horses"))
    assert read(doe.jane, p["id"])["notes"] == "Loves horses"


def test_whoever_makes_a_plan_is_one_of_its_givers(doe):
    r = make(doe.jane, "GfPln", receivers=[doe.lisa], givers=[doe.john_id])
    assert refused(r) == [("givers", "givers-without-you")]
    r = make(doe.jane, "GfPln", receivers=[doe.lisa], givers=[])
    assert refused(r) == [("givers", "givers-missing")]


def test_any_giver_adds_and_removes_givers_and_the_last_cant_leave(doe):
    p = plan(doe.jane, [doe.lisa])
    p = saved(change(doe.jane, "GfPln", p, givers={"add": [doe.john_id], "remove": []}))
    p = saved(change(doe.john, "GfPln", p, givers={"add": [], "remove": [doe.jane_id]}))
    assert p["givers"] == [doe.john_id]
    assert plans(doe.jane) == []
    r = change(doe.john, "GfPln", p, givers={"add": [], "remove": [doe.john_id]})
    assert refused(r) == [("givers", "givers-missing")]


def test_a_receivers_own_user_is_refused_as_a_giver(doe):
    """S7.8.5: John receives in his birthday plan, so he can't give in it; nor can a plan
    made to John's birthday by Jane add him later, nor make him its receiver while he gives."""
    r = make(doe.jane, "GfPln", receivers=[doe.john_p], givers=[doe.jane_id, doe.john_id])
    assert refused(r) == [("givers", "giver-is-receiver")]
    assert r.json()["errors"][0]["message"] == msg.text(
        "giver-is-receiver", {"displayName": "John"}
    )
    p = plan(doe.jane, [doe.john_p])
    r = change(doe.jane, "GfPln", p, givers={"add": [doe.john_id], "remove": []})
    assert refused(r) == [("givers", "giver-is-receiver")]
    xmas = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas",
                givers=[doe.jane_id, doe.john_id])  # fmt: skip
    r = change(doe.jane, "GfPln", xmas, receivers={"add": [doe.john_p], "remove": []})
    assert refused(r) == [("givers", "giver-is-receiver")]


def test_a_giver_group_holding_a_receiver_counts_only_its_other_members(doe, server, admin_client):
    """S7.8.5: the Family group gives in John's birthday plan, John among its members: he
    holds nothing of it, Jane does, and the plan says whom the group leaves out."""
    fam = make(admin_client, "Group", name="Family", memberIds=[doe.jane_id, doe.john_id])
    assert fam.status_code == 200, fam.text
    fam = fam.json()["id"]
    p = plan(doe.jane, [doe.john_p], givers=[], giverGroups=[fam])
    assert p["groupsLeaveOut"] == [{"groupId": fam, "names": ["John"]}]
    assert [x["id"] for x in plans(doe.jane)] == [p["id"]]
    assert plans(doe.john) == []
    assert doe.john.get(f"/ui/api/gift-plans/{p['id']}").status_code == 404
    # A group of receivers alone leaves no giver.
    solo = make(admin_client, "Group", name="Just John", memberIds=[doe.john_id]).json()["id"]
    r = make(doe.jane, "GfPln", receivers=[doe.john_p], givers=[], giverGroups=[solo])
    assert refused(r) == [("givers", "givers-missing")]


def test_a_group_gives_through_its_members_while_they_are_in_it(doe, server, admin_client):
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    dave_id = uid(dave)
    g = make(admin_client, "Group", name="Cousins", memberIds=[doe.jane_id, dave_id]).json()
    p = plan(doe.jane, [doe.lisa], givers=[], giverGroups=[g["id"]])
    assert [x["id"] for x in plans(dave)] == [p["id"]]
    g = next(x for x in admin_client.get("/ui/api/groups").json()["items"] if x["id"] == g["id"])
    saved(change(admin_client, "Group", g, memberIds={"add": [], "remove": [dave_id]}))
    assert plans(dave) == []


def test_a_gift_plan_has_no_share(doe):
    """S10.3: givers take sharing's place: a gift plan is no shareable kind."""
    p = plan(doe.jane, [doe.lisa])
    r = doe.jane.get(f"/ui/api/shares/gift-plan/{p['id']}")
    assert r.status_code in (404, 422), r.text


# ---- Its budget (S7.7.4) ----


def test_a_budget_holds_from_its_year_until_changed_and_each_receivers_within_it(doe):
    p = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="christmas", budget="400",
             budgets=[{"personId": doe.lisa, "amount": "250"}])  # fmt: skip
    assert (p["budget"], p["receiverBudgets"]) == (
        "400.00",
        [{"personId": doe.bart, "amount": None}, {"personId": doe.lisa, "amount": "250.00"}],
    )
    later = make(doe.jane, "GfBdg", planId=p["id"], year=2028, amount=None)
    assert later.status_code == 200, later.text
    gift(doe.jane, planId=p["id"], people=[doe.lisa], status="given", occasionYear=2027,
         cost="300")  # fmt: skip
    years = doe.jane.get(f"/ui/api/gift-plans/{p['id']}/years").json()["items"]
    got = {y["year"]: (y["spent"], y["budget"], [(r["person"]["name"], r["spent"], r["budget"])
           for r in y["receivers"]]) for y in years}  # fmt: skip
    assert got == {
        2026: ("0.00", "400.00", [("Bart Doe", "0.00", None), ("Lisa Doe", "0.00", "250.00")]),
        2027: ("300.00", "400.00", [("Bart Doe", "0.00", None), ("Lisa Doe", "300.00", "250.00")]),
        2028: ("0.00", None, [("Bart Doe", "0.00", None), ("Lisa Doe", "0.00", "250.00")]),
    }


def test_a_plan_with_no_budget_has_none_not_zero(doe):
    p = plan(doe.jane, [doe.lisa])
    assert (p["budget"], p["receiverBudgets"]) == (None, [{"personId": doe.lisa, "amount": None}])


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        ({"amount": "-1"}, [("amount", "amount-invalid")]),
        ({"year": 1899}, [("year", "year-invalid")]),
        ({"year": 2127}, [("year", "year-invalid")]),
        ({"personId": "me"}, [("personId", "receiver-not-in-plan")]),
    ],
)
def test_a_budgets_fields_are_refused_at_each(doe, fields, errors):
    p = plan(doe.jane, [doe.lisa])
    if fields.get("personId") == "me":
        fields["personId"] = doe.bart
    r = make(doe.jane, "GfBdg", **{"planId": p["id"], "year": 2026, "amount": "10", **fields})
    assert refused(r) == errors


def test_a_years_budget_is_set_once_and_changed_in_place(doe):
    p = plan(doe.jane, [doe.lisa], budget="100")
    r = make(doe.jane, "GfBdg", planId=p["id"], year=2026, amount="200")
    assert refused(r) == [("year", "budget-twice")]
    [b] = p["budgets"]
    saved(change(doe.jane, "GfBdg", b, amount="200"))
    assert read(doe.jane, p["id"])["budget"] == "200.00"
    assert make(doe.jane, "GfBdg", planId=p["id"], year=2026, personId=doe.lisa,
                amount="50").status_code == 200  # fmt: skip


def test_only_a_giver_sets_a_budget(doe):
    p = plan(doe.jane, [doe.lisa])
    r = make(doe.john, "GfBdg", planId=p["id"], year=2026, amount="10")
    assert r.status_code == 404, r.text


def test_the_budgets_of_the_plans_one_gives_in_are_the_gifts_line_of_their_budget(doe):
    """S7.3.6, S7.7.4: Gifts in John's budget is the year's budgets of the plans he gives in,
    and a typed Gifts line is taken out from a month though the plans set it."""
    from test_accounts import new_account

    acct = new_account(doe.john, name="Checking", type="checking")
    b = make(doe.john, "Bdgt", name="Household", accountIds=[acct["id"]])
    assert b.status_code == 200, b.text
    budget = b.json()
    cats = {c["name"]: c["id"] for c in doe.john.get("/ui/api/categories").json()["items"]}
    line = make(doe.john, "BdgLn", budgetId=budget["id"], categoryId=cats["Gifts"],
                fromMonth="2026-01-01", amount="50")  # fmt: skip
    assert line.status_code == 200, line.text
    plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id], budget="300")
    plan(doe.jane, [doe.bart], budget="900")  # Jane's alone
    out = change(doe.john, "BdgLn", line.json(), fromMonth="2026-10-01", out=True)
    assert out.status_code == 200, out.text
    month = doe.john.get(f"/ui/api/budgets/{budget['id']}/month?month=2026-10").json()
    [row] = [r for r in month["rows"] if r["categoryId"] == cats["Gifts"]]
    assert (row["fromPlan"], row["planned"]) == ("gifts", "300.00")


# ---- Deleting a plan (S7.7.5) ----


def test_any_giver_deletes_a_plan_and_its_gifts_go_with_it_once_asked(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.jane, planId=p["id"], people=[doe.lisa])
    gift(doe.jane, people=[doe.lisa], description="Direct")
    p = read(doe.john, p["id"])
    assert asked(remove(doe.john, "GfPln", p)) == ["question.plan-gifts-deleted"]
    assert remove(doe.john, "GfPln", p, confirm=True).status_code == 200
    assert plans(doe.jane) == [] and gifts_of(doe.jane) == ["Direct"]
    empty = plan(doe.jane, [doe.lisa])
    assert remove(doe.jane, "GfPln", empty).status_code == 200


def test_a_budget_deleted_gives_way_to_the_one_before_and_stays_with_its_plan(doe):
    """S7.7.4: a year's budget taken away leaves the one set before it holding; a budget never
    moves to another plan."""
    p = plan(doe.jane, [doe.lisa], budget="100", budgetYear=2025)
    later = make(doe.jane, "GfBdg", planId=p["id"], year=2026, amount="300")
    assert read(doe.jane, p["id"])["budget"] == "300.00"
    other = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas")
    r = change(doe.jane, "GfBdg", later.json(), planId=other["id"])
    assert refused(r) == [("planId", "budget-fixed")]
    assert remove(doe.jane, "GfBdg", later.json()).status_code == 200
    assert read(doe.jane, p["id"])["budget"] == "100.00"


def test_a_plan_names_its_givers_from_the_households_users_and_groups_and_readers_from_links(
    doe, admin_client
):
    """S7.7.5, S7.8.5: whom a plan's dialog offers: the active local users with their people,
    the active groups with their members, and the users of linked servers by their server."""
    from test_gift_edges import _linked

    fam = make(admin_client, "Group", name="Family", memberIds=[doe.jane_id]).json()["id"]
    there = _linked(doe.server, "ann")
    got = doe.john.get("/ui/api/gift-plans/choices").json()
    assert {(u["name"], u["personId"]) for u in got["users"]} >= {
        ("Jane", doe.jane_p),
        ("John", doe.john_p),
    }
    assert {(g["id"], tuple(g["memberIds"])) for g in got["groups"]} >= {(fam, (doe.jane_id,))}
    assert got["linked"] == [{"id": there["ann"], "name": "Ann", "server": "roe"}]


def test_a_giver_group_or_reader_gone_since_stays_named_and_a_new_one_must_be_live(
    doe, admin_client
):
    """R3.14: a plan keeps a giver, group or linked reader it names though they have gone, and
    is saved with them; one named anew is refused unless live and active."""
    from test_gift_edges import _linked

    from moolakata.store.entities.users import Group, User

    there = _linked(doe.server, "ann")
    gone = make(admin_client, "Group", name="Gone", memberIds=[]).json()["id"]
    off = make(admin_client, "Group", name="Off", memberIds=[], active=False).json()["id"]
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id], giverGroups=[gone],
             readers=[there["ann"]])  # fmt: skip
    with doe.server.db.tx(unscoped="test: they go") as s:
        s.get(User, doe.john_id).active = False
        s.get(Group, gone).active = False
        s.get(User, there["ann"]).active = False
    p = saved(change(doe.jane, "GfPln", read(doe.jane, p["id"]), notes="kept"))
    assert (p["givers"], p["giverGroups"], p["readers"]) == (
        [doe.jane_id, doe.john_id],
        [gone],
        [there["ann"]],
    )
    r = change(doe.jane, "GfPln", p, giverGroups=[gone, off])
    assert refused(r) == [("giverGroups", "group-invalid")]


def test_a_giver_taken_off_and_named_again_is_back_and_an_unchanged_save_records_nothing(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    p = saved(change(doe.jane, "GfPln", p, givers=[doe.jane_id]))
    p = saved(change(doe.jane, "GfPln", p, givers=[doe.jane_id, doe.john_id]))
    assert [x["id"] for x in plans(doe.john)] == [p["id"]]
    before = doe.jane.get("/ui/api/activity").json()["total"]
    saved(change(doe.jane, "GfPln", p))
    assert doe.jane.get("/ui/api/activity").json()["total"] == before


def test_a_budget_unchanged_records_nothing_and_one_deleted_is_not_found(doe):
    p = plan(doe.jane, [doe.lisa], budget="100")
    [b] = p["budgets"]
    before = doe.jane.get("/ui/api/activity").json()["total"]
    saved(change(doe.jane, "GfBdg", b, amount="100"))
    assert doe.jane.get("/ui/api/activity").json()["total"] == before
    assert remove(doe.jane, "GfBdg", b).status_code == 200
    assert change(doe.jane, "GfBdg", b, amount="5").status_code == 404


def test_a_wedding_plan_has_no_date_once_the_marriage_has_ended(doe, admin_client):
    from test_people import relate

    make_user(doe.server, "dave", sex="male")
    dave = sign_in(doe.server, "dave")
    ann, bob = person(dave, "Ann Roe"), person(dave, "Bob Roe", "male")
    relate(admin_client, *sorted((ann, bob)), "spouse", fromDate="2001-05-05",
           toDate="2020-01-01")  # fmt: skip
    p = plan(dave, [ann, bob], "wedding")
    assert p["next"] is None


def test_a_plan_with_no_one_to_name_is_named_by_its_occasion():
    from moolakata import gifts
    from moolakata.store.entities.education import GiftPlan

    assert gifts.plan_name(GiftPlan(id="x", occasion="holiday", holiday="diwali"), []) == "Diwali"
    assert gifts.plan_name(GiftPlan(id="x", occasion="custom", name="Recital"), []) == "Recital"


def test_the_holidays_are_listed_with_this_years_dates(doe):
    got = {h["key"]: h for h in doe.jane.get("/ui/api/holidays").json()["items"]}
    assert got["christmas"] == {"key": "christmas", "label": "Christmas", "date": "2026-12-25"}
