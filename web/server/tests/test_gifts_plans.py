"""Gift plans read and worked out (requirements S7.7, S7.8): a plan found only by those who may,
its own fields and the sets it names, its spending per year against its budgets, the money a
user gave each person, and what a giver who leaves is answered with."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import change, make, new_id, remove, saved
from test_accounts import add, new_account
from test_gift_edges import _linked
from test_gift_plan_save import T0, doe, frozen, gift, person, plan, plans, read, uid
from test_gifts import _delete

from moolakata import clock, gifts, words
from moolakata import words as msg
from moolakata import words as table
from moolakata.errors import Problem

__all__ = ["doe", "frozen"]  # the fixtures, used by name


# ---- A plan and the sets it names (S7.7.1, S7.7.5, S7.8.5, S7.8.6) ----


def test_a_plans_own_fields_are_read_as_saved(doe):
    """S7.7.1: a holiday plan's holiday, a custom plan's name, its date and the year it began."""
    xmas = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas")
    grad = plan(doe.jane, [doe.lisa], "custom", name="Graduation", month=6, day=1, year=2027)
    own = ("occasion", "holiday", "name", "month", "day", "year")
    assert [tuple(read(doe.jane, p["id"])[f] for f in own) for p in (xmas, grad)] == [
        ("holiday", "christmas", None, None, None, None),
        ("custom", None, "Graduation", 6, 1, 2027),
    ]


def test_a_past_plan_names_its_deleted_receivers_in_order(doe):
    """S7.8.6, S10.10.7: a plan whose receivers were all deleted is a past plan, named by them
    as they were, by name."""
    p = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="christmas")
    _delete(doe.jane, doe.lisa)
    _delete(doe.jane, doe.bart)
    x = read(doe.jane, p["id"])
    assert (x["past"], x["title"], [(r["name"], r["deleted"]) for r in x["people"]]) == (
        True,
        "Christmas: Bart Doe (deleted) and Lisa Doe (deleted)",
        [("Bart Doe", True), ("Lisa Doe", True)],
    )


def test_a_plan_is_found_by_its_readers_and_changed_only_by_its_givers(doe):
    """S7.7.5, S7.8.5: John doesn't give in Jane's plan, so it is not found for him; Ann, a
    linked reader, reads it but may not change it. Read as the server, so that the access
    check alone, not the session's scoping, says so."""
    there = _linked(doe.server, "ann")
    p = plan(doe.jane, [doe.lisa], readers=[there["ann"]])
    with doe.server.db.read(unscoped="test: the access check alone") as s:
        assert gifts.plan_by_id(s, doe.jane_id, p["id"], "write").id == p["id"]
        assert gifts.plan_by_id(s, there["ann"], p["id"]).id == p["id"]
        for who, need in ((doe.john_id, "read"), (there["ann"], "write")):
            with pytest.raises(Problem) as e:
                gifts.plan_by_id(s, who, p["id"], need)
            assert (e.value.status, e.value.code, e.value.detail) == (
                404,
                "resource-not-found",
                msg.text("resource-not-found"),
            )


def test_a_giver_group_leaves_out_only_its_own_members_who_receive(doe, admin_client):
    """S7.8.5: Family holds John, whose birthday it is, so the plan says it leaves him out;
    Cousins doesn't hold him. Once he has left Family it leaves no one out, in the answer to a
    giver who has just left the plan too (read as the server, S7.7.5)."""
    make_user(doe.server, "dave", sex="male")
    dave = sign_in(doe.server, "dave")
    dave_id = uid(dave)
    fam = make(admin_client, "Group", name="Family", memberIds=[doe.jane_id, doe.john_id])
    cousins = make(admin_client, "Group", name="Cousins", memberIds=[doe.jane_id])
    fam, cousins = fam.json()["id"], cousins.json()["id"]
    p = plan(doe.jane, [doe.john_p], givers=[doe.jane_id, dave_id], giverGroups=[fam, cousins])
    assert p["groupsLeaveOut"] == [{"groupId": fam, "names": ["John"]}]
    g = next(x for x in admin_client.get("/ui/api/groups").json()["items"] if x["id"] == fam)
    saved(change(admin_client, "Group", g, memberIds={"add": [], "remove": [doe.john_id]}))
    left = saved(change(dave, "GfPln", read(dave, p["id"]), givers=[doe.jane_id]))
    assert (left["givers"], left["groupsLeaveOut"]) == ([doe.jane_id], [])


def test_a_giver_who_leaves_is_answered_with_the_plans_live_budgets(doe):
    """S7.7.4, S7.7.5: John leaves; the answer, read as the server, holds the budget still set
    (2025's), never the one deleted since (2026's)."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id], budget="100", budgetYear=2025)
    later = make(doe.jane, "GfBdg", planId=p["id"], year=2026, amount="300")
    assert remove(doe.jane, "GfBdg", later.json()).status_code == 200
    left = saved(change(doe.john, "GfPln", read(doe.john, p["id"]), givers=[doe.jane_id]))
    assert ([(b["year"], b["amount"]) for b in left["budgets"]], left["budget"]) == (
        [(2025, "100.00")],
        "100.00",
    )


# ---- Its spending per year (S7.8.4) ----


def test_a_plans_years_count_its_spent_gifts_shared_among_their_people(doe):
    """S7.8.4: per year, every gift bought or given in the plan with a cost, its cost shared
    among its people; a year only for such a gift or a budget, and this one. A gift planned,
    one with no cost, and a direct one for a receiver count nowhere here. Bart, deleted since,
    shows only in the year something was spent on him (S7.8.6)."""
    p = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="christmas")
    inside = {"planId": p["id"], "status": "given"}
    gift(doe.jane, **inside, people=[doe.lisa], occasionYear=2026, cost="40")
    gift(doe.jane, **inside, people=[doe.lisa], occasionYear=2026, cost="60", description="B")
    gift(doe.jane, **inside, people=[doe.lisa, doe.bart], occasionYear=2027, cost="30")
    gift(
        doe.jane,
        **{**inside, "status": "planned"},
        people=[doe.lisa],
        occasionYear=2030,
        cost="999",
    )
    gift(doe.jane, **inside, people=[doe.lisa], occasionYear=2031)
    gift(doe.jane, people=[doe.lisa], status="given", occasionYear=2028, cost="5")
    _delete(doe.jane, doe.bart)
    years = doe.jane.get(f"/ui/api/gift-plans/{p['id']}/years").json()["items"]
    got = [
        (
            y["year"],
            y["spent"],
            y["budget"],
            [(r["person"]["name"], r["spent"]) for r in y["receivers"]],
        )
        for y in years
    ]
    assert got == [
        (2026, "100.00", None, [("Lisa Doe", "100.00")]),
        (2027, "30.00", None, [("Lisa Doe", "15.00"), ("Bart Doe", "15.00")]),
    ]


# ---- The money a user gave (S7.8.7) ----


def test_the_cash_a_user_gave_is_their_own_spent_cash_gifts_of_the_year_shared_out(doe):
    """S7.8.7: Jane's cash gifts bought or given in 2026 with a cost, shared among their people
    and summed per person, in a plan or direct; not one planned, last year's, deleted, or in a
    plan deleted. A cash gift paid from her account is hers whoever made it, until that
    purchase is deleted: then it is its maker's."""
    card = new_account(doe.jane, name="Checking", type="checking")
    from edits import share

    assert share(doe.jane, "account", card["id"], users={doe.john_id: "write"}).status_code == 200
    t = add(doe.jane, card["id"], "-1000.00", "2026-10-01", payee="Check")
    cash = {"cash": True, "status": "given", "occasionYear": 2026}
    xmas = plan(
        doe.jane,
        [doe.lisa, doe.bart],
        "holiday",
        holiday="christmas",
        givers=[doe.jane_id, doe.john_id],
    )
    # Two more live plans: a gift is in its own plan alone.
    plan(doe.jane, [doe.lisa])
    plan(doe.jane, [doe.bart])
    gone = plan(doe.jane, [doe.lisa], "custom", name="Recital", month=5, day=1)
    gift(doe.jane, **cash, people=[doe.lisa], cost="100")
    gift(doe.jane, **cash, people=[doe.lisa], cost="50")
    gift(doe.jane, **cash, people=[doe.lisa, doe.bart], cost="30")
    gift(doe.jane, **cash, planId=xmas["id"], people=[doe.lisa], cost="200")
    gift(doe.jane, **{**cash, "status": "planned"}, people=[doe.bart], cost="1000")
    gift(doe.jane, **{**cash, "status": "bought"}, people=[doe.bart])
    gift(doe.jane, **{**cash, "occasionYear": 2025}, people=[doe.bart], cost="7")
    dropped = gift(doe.jane, **cash, people=[doe.bart], cost="500")
    assert remove(doe.jane, "Gift", dropped).status_code == 200
    gift(doe.jane, **cash, planId=gone["id"], people=[doe.lisa], cost="300")
    gift(doe.john, **cash, planId=xmas["id"], people=[doe.bart], cost="1000", transactionId=t["id"])
    # A plan deleted while a gift in it is not: nothing deletes one so, so it is made by hand.
    from moolakata.store.entities.education import GiftPlan

    with doe.server.db.tx(unscoped="test: a plan deleted alone") as s:
        s.get(GiftPlan, gone["id"]).mark_deleted(doe.jane_id, clock.now())

    def given(user_id):
        with doe.server.db.read(user=user_id) as s:
            out = dict(gifts._cash_given(s, user_id, 2026))
        assert all(type(v) is Decimal for v in out.values())
        return out

    assert given(doe.jane_id) == {doe.lisa: Decimal("365"), doe.bart: Decimal("1015")}
    assert given(doe.john_id) == {}
    items = doe.jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    assert remove(doe.jane, "Txn", next(x for x in items if x["id"] == t["id"])).status_code == 200
    assert given(doe.jane_id) == {doe.lisa: Decimal("365"), doe.bart: Decimal("15")}
    assert given(doe.john_id) == {doe.bart: Decimal("1000")}


def test_a_plans_row_holds_each_budget_and_this_years_spending(doe):
    """S7.7.4, S7.8.4: the plan's budget and each receiver's, as set; this year's spending is
    every gift bought or given in it this year, summed."""
    p = plan(
        doe.jane,
        [doe.lisa, doe.bart],
        "holiday",
        holiday="christmas",
        budget="400",
        budgets=[{"personId": doe.lisa, "amount": "250"}],
    )
    inside = {"planId": p["id"], "people": [doe.lisa], "status": "given"}
    gift(doe.jane, **inside, occasionYear=2026, cost="40")
    gift(doe.jane, **{**inside, "status": "bought"}, occasionYear=2026, cost="60")
    gift(doe.jane, **inside, occasionYear=2025, cost="7")
    x = read(doe.jane, p["id"])
    assert {b["personId"]: (b["year"], b["amount"]) for b in x["budgets"]} == {
        None: (2026, "400.00"),
        doe.lisa: (2026, "250.00"),
    }
    assert x["spent"] == "100.00"


def test_plans_are_listed_by_their_next_date_then_undated_then_past(doe):
    """S7.7: the plans with a date first, soonest first, whatever their names; then those
    with none; then the past ones (S7.8.6)."""
    bart = plan(doe.jane, [doe.bart])  # 2 March
    lisa = plan(doe.jane, [doe.lisa])  # 20 October
    undated = plan(doe.jane, [person(doe.jane, "Al Lee", "male")])
    sam = person(doe.jane, "Sam Lee", "male", birthMonth=10, birthDay=12)
    past = plan(doe.jane, [sam])
    _delete(doe.jane, sam)
    assert [x["id"] for x in plans(doe.jane)] == [lisa["id"], bart["id"], undated["id"], past["id"]]


def _plan_refusals(**fields) -> list[tuple]:
    from moolakata.ui import gifts as ui

    body = ui.PlanRecord(
        **{"occasion": "custom", "name": "Recital", "month": 5, "day": 2, **fields}
    )
    with pytest.raises(Problem) as e:
        ui._plan_values(body)
    return [(x.field, x.code, x.message) for x in e.value.errors]


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        (
            {"occasion": "holiday", "holiday": "lent", "name": None, "month": None, "day": None},
            [("holiday", "holiday-invalid", msg.text("holiday-invalid"))],
        ),
        (
            {"name": "x" * 61},
            [("name", "name-too-long", msg.text("name-too-long", {"most": 60}))],
        ),
        ({"name": "Two\nlines"}, [("name", "name-not-one-line", "ONE_LINE")]),
        ({"month": 0}, [("month", "month-number-invalid", msg.text("month-number-invalid"))]),
        ({"month": None}, [("month", "month-required", table.text("month-required"))]),
        ({"day": None}, [("day", "day-required", table.text("day-required"))]),
        ({"month": 4, "day": 31}, [("day", "day-not-in-month", msg.text("day-not-in-month"))]),
        ({"year": 1899}, [("year", "year-invalid", msg.text("year-invalid", {"last": 2126}))]),
        ({"leadDays": 121}, [("leadDays", "lead-invalid", msg.text("lead-invalid"))]),
    ],
)
def test_a_plans_own_fields_are_refused_at_each_in_words(frozen, fields, errors):
    """R3.7, R3.11, S7.7.1: each refusal at its field, with the words the field shows."""

    want = [
        (f, code, words.text("name-not-one-line") if m == "ONE_LINE" else m)
        for f, code, m in errors
    ]
    assert _plan_refusals(**fields) == want


@pytest.mark.parametrize(
    "fields",
    [
        {"name": "x" * 60},
        {"month": 1, "day": 31},
        {"month": 12, "day": 31},
        {"year": 1900},
        {"year": 2126},
    ],
)
def test_a_custom_plans_fields_take_each_bound(frozen, fields):
    """S7.7.1: a name up to 60, any month's last day, a year from 1900 to a hundred on."""
    from moolakata.ui import gifts as ui

    body = {"occasion": "custom", "name": "Recital", "month": 5, "day": 2, **fields}
    assert ui._plan_values(ui.PlanRecord(**body)) == {
        "occasion": "custom",
        "holiday": None,
        "name": body["name"],
        "month": body["month"],
        "day": body["day"],
        "year": body.get("year"),
        "leadDays": 14,
        "notes": None,
        "includeReceipts": False,
        "includeDocuments": False,
    }


def test_another_occasions_holiday_left_blank_is_kept_as_none(frozen):
    """R3.11: a draft holds another kind's fields blank, which isn't sending them, so a custom
    plan sent with a blank holiday keeps none, as one sent without."""
    from moolakata.ui import gifts as ui

    body = ui.PlanRecord(occasion="custom", name="Recital", month=5, day=2, holiday="")
    assert ui._plan_values(body)["holiday"] is None


# ---- Its receivers, givers and readers, each refused at its field (S7.7.1, S7.7.5, S7.8.5) ----


def said(r) -> list[tuple[str, str, str]]:
    """A save's refusals with the words each field shows (R3.7)."""
    assert r.status_code in (403, 404, 409, 422), r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_a_plans_receivers_are_refused_in_words(doe):
    """S7.7.1: a birthday is one person's, a wedding anniversary a married couple's, any other
    plan one or more people up to 50; someone not here is refused."""
    couple = msg.text("receivers-not-couple")
    cases = [
        (
            "birthday",
            [],
            [
                (
                    "receivers",
                    "receivers-count-invalid",
                    msg.text("receivers-count-invalid", {"occasion": "birthday"}),
                )
            ],
        ),
        ("wedding", [doe.lisa], [("receivers", "receivers-count-invalid", couple)]),
        (
            "wedding",
            [doe.lisa, doe.bart, doe.john_p],
            [("receivers", "receivers-count-invalid", couple)],
        ),
        ("wedding", [doe.lisa, doe.bart], [("receivers", "receivers-not-couple", couple)]),
        (
            "holiday",
            [],
            [
                (
                    "receivers",
                    "receivers-count-invalid",
                    msg.text("receivers-count-invalid", {"occasion": "holiday"}),
                )
            ],
        ),
        (
            "birthday",
            [new_id("Persn")],
            [("receivers", "someone-not-here", msg.text("someone-not-here"))],
        ),
    ]
    for occasion, receivers, errors in cases:
        extra = {"holiday": "christmas"} if occasion == "holiday" else {}
        r = make(doe.jane, "GfPln", occasion=occasion, receivers=receivers, **extra)
        assert said(r) == errors, (occasion, receivers)


@pytest.mark.parametrize(("count", "refused_count"), [(50, False), (51, True)])
def test_a_plan_is_for_up_to_50_people(doe, count, refused_count):
    """S7.7.1: up to 50 receivers; people not here are refused one by one, beside the count."""
    receivers = [new_id("Persn") for _ in range(count)]
    r = make(doe.jane, "GfPln", occasion="holiday", holiday="christmas", receivers=receivers)
    codes = [code for _, code, _ in said(r)]
    assert (codes.count("someone-not-here"), "receivers-count-invalid" in codes) == (
        count,
        refused_count,
    )


def test_receivers_with_gifts_here_are_named_and_only_this_plans_live_gifts_count(doe):
    """S7.7.1: Lisa and Bart have gifts in Christmas, so neither is taken away, and the refusal
    names both; Al's only gift here was deleted, and his gift in another plan is that plan's,
    so he goes."""
    al = person(doe.jane, "Al Doe", "male")
    xmas = plan(doe.jane, [doe.lisa, doe.bart, al], "holiday", holiday="christmas")
    other = plan(doe.jane, [al])
    gift(doe.jane, planId=xmas["id"], people=[doe.lisa])
    gift(doe.jane, planId=xmas["id"], people=[doe.bart])
    assert (
        remove(doe.jane, "Gift", gift(doe.jane, planId=xmas["id"], people=[al])).status_code == 200
    )
    gift(doe.jane, planId=other["id"], people=[al])
    r = change(doe.jane, "GfPln", xmas, receivers=[al])
    names = " and ".join(n for _, n in sorted([(doe.lisa, "Lisa Doe"), (doe.bart, "Bart Doe")]))
    assert said(r) == [
        (
            "receivers",
            "receiver-has-gifts",
            msg.text("receiver-has-gifts", {"names": names}),
        ),
    ]
    p = saved(change(doe.jane, "GfPln", xmas, receivers=[doe.lisa, doe.bart]))
    assert p["receivers"] == sorted([doe.lisa, doe.bart], key={doe.lisa: "L", doe.bart: "B"}.get)


def test_a_plans_givers_and_readers_are_refused_in_words(doe, admin_client):
    """S7.7.5, S7.8.5: a giver is an active user of this household, a giver group an active
    group of it, a linked reader an active user of a linked server; someone not here is
    refused at their field."""
    me = uid(admin_client)
    off = make(admin_client, "Group", name="Off", memberIds=[], active=False).json()["id"]
    cases = [
        (
            {"givers": [doe.jane_id, new_id("User")]},
            [("givers", "giver-invalid", msg.text("giver-invalid"))],
        ),
        (
            {"readers": [new_id("User")]},
            [("readers", "reader-invalid", msg.text("reader-invalid"))],
        ),
        (
            {"readers": [doe.john_id]},
            [("readers", "reader-invalid", msg.text("reader-invalid"))],
        ),
    ]
    for fields, errors in cases:
        r = make(doe.jane, "GfPln", receivers=[doe.lisa], **fields)
        assert said(r) == errors, fields
    # An admin reads the inactive groups too: still no giver group.
    r = make(admin_client, "GfPln", receivers=[doe.lisa], givers=[me], giverGroups=[off])
    assert said(r) == [("giverGroups", "group-invalid", msg.text("group-invalid"))]


def test_a_plan_never_goes_to_a_server_one_of_its_receivers_is_a_user_of_in_words(doe):
    """S7.8.5: Lisa is a user of Ann's server, so a plan for her has no reader there."""
    from moolakata.store.entities.users import User

    there = _linked(doe.server, "ann", "lisa")
    with doe.server.db.tx(unscoped="test: Lisa is their user") as s:
        s.get(User, there["lisa"]).personId = doe.lisa
    r = make(doe.jane, "GfPln", receivers=[doe.lisa], readers=[there["ann"]])
    assert said(r) == [
        (
            "readers",
            "reader-is-receiver",
            msg.text("reader-is-receiver", {"displayName": "Ann"}),
        ),
    ]


def test_a_plan_with_no_giver_but_receivers_is_refused_in_words(doe, admin_client):
    solo = make(admin_client, "Group", name="Just John", memberIds=[doe.john_id]).json()["id"]
    r = make(doe.jane, "GfPln", receivers=[doe.john_p], givers=[], giverGroups=[solo])
    assert said(r) == [("givers", "givers-missing", msg.text("givers-missing"))]


def test_givers_and_readers_gone_since_stay_and_those_after_them_are_still_checked(doe):
    """R3.14: John and Ann, gone since, stay named; a giver or reader named after them who
    isn't one is still refused."""
    from moolakata.store.entities.users import User

    there = _linked(doe.server, "ann")
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id], readers=[there["ann"]])
    with doe.server.db.tx(unscoped="test: they go") as s:
        s.get(User, doe.john_id).active = False
        s.get(User, there["ann"]).active = False
    r = change(
        doe.jane,
        "GfPln",
        p,
        givers=[doe.jane_id, doe.john_id, new_id("User")],
        readers=[there["ann"], new_id("User")],
    )
    assert said(r) == [
        ("givers", "giver-invalid", msg.text("giver-invalid")),
        ("readers", "reader-invalid", msg.text("reader-invalid")),
    ]


def test_receivers_are_people_the_caller_sees_or_the_plan_names_already(doe, server):
    """R3.14: Pat, Dave's private person, is no one Jane may make a receiver; once a plan names
    Pat, saving it keeps Pat whoever saves it. Read as the server, so that the check alone,
    not the session's scoping, says so."""
    from types import SimpleNamespace

    from moolakata.ui import gifts as ui

    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    pat = person(dave, "Pat Roe", private=True)
    body = ui.PlanRecord(occasion="birthday", receivers=[pat], givers=[doe.jane_id])
    with server.db.read(unscoped="test: the check alone") as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=doe.jane_id))
        with pytest.raises(Problem) as e:
            ui._plan_sets(ctx, body, {}, None)
        assert [(x.field, x.code) for x in e.value.errors] == [("receivers", "someone-not-here")]
        assert ui._plan_sets(ctx, body, {"receivers": [pat]}, None) is None


def asks(r) -> list[tuple[str, str]]:
    assert r.status_code == 409 and r.json()["code"] == "confirmation-needed", r.text
    return [(a["code"], a["values"]) for a in r.json()["confirm"]]


# ---- Its givers saved, and one who leaves (S7.7.5, S7.8.1) ----


def test_whoever_makes_a_plan_is_one_of_its_givers_in_words(doe):
    r = make(doe.jane, "GfPln", receivers=[doe.lisa], givers=[doe.john_id])
    assert said(r) == [("givers", "givers-without-you", msg.text("givers-without-you"))]


def test_a_former_member_of_a_giver_group_gives_no_more(doe, admin_client):
    """S7.7.5: a group's members while they are in it: John has left Family. Read as the
    server, so that the check alone, not the session's scoping, says so."""
    from moolakata.ui import gifts as ui

    fam = make(admin_client, "Group", name="Family", memberIds=[doe.jane_id, doe.john_id])
    g = next(
        x for x in admin_client.get("/ui/api/groups").json()["items"] if x["id"] == fam.json()["id"]
    )
    saved(change(admin_client, "Group", g, memberIds={"add": [], "remove": [doe.john_id]}))
    with doe.server.db.read(unscoped="test: the check alone") as s:
        assert ui._givers_left(s, [], [g["id"]], set()) == {doe.jane_id}


def test_a_giver_set_taken_off_keeps_who_took_it_off_and_when(doe, monkeypatch):
    """S7.8.8, schema.md §2: John taken off by Jane stays taken off by her when Dave saves the
    plan later; what one save takes off and puts on carries its one moment."""
    from sqlalchemy import select

    from moolakata.store.entities.education import GiftPlanGiver

    make_user(doe.server, "dave", sex="male")
    dave = sign_in(doe.server, "dave")
    dave_id = uid(dave)
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    saved(change(doe.jane, "GfPln", read(doe.jane, p["id"]), givers=[doe.jane_id, dave_id]))
    monkeypatch.setattr(clock, "now", lambda: T0 + dt.timedelta(hours=2))
    saved(change(dave, "GfPln", read(dave, p["id"]), notes="Loves horses"))

    with doe.server.db.read(unscoped="test: the plan's givers") as s:
        rows = {
            g.userId: g
            for g in s.scalars(select(GiftPlanGiver).where(GiftPlanGiver.planId == p["id"]))
        }
    john, added = rows[doe.john_id], rows[dave_id]
    assert (john.deletedById, john.deletedAt) == (doe.jane_id, added.createdAt)
    assert added.createdAt > T0 and added.deletedAt is None


def test_a_givers_gifts_are_named_when_they_leave_in_words(doe):
    """S7.8.1, S7.8.5: leaving asks first, naming the leaver's gifts in the plan, one or more."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Kite")
    r = change(doe.john, "GfPln", read(doe.john, p["id"]), givers=[doe.jane_id])
    ((code, values),) = asks(r)
    assert code == "question.gifts-left" and values["n"] == 1
    assert [x["values"] for x in values["gifts"]] == [{"name": "Kite"}]
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Drum")
    r = change(doe.john, "GfPln", read(doe.john, p["id"]), givers=[doe.jane_id])
    ((code, values),) = asks(r)
    assert code == "question.gifts-left" and values["n"] == 2
    assert [x["values"] for x in values["gifts"]] == [{"name": "Drum"}, {"name": "Kite"}]
    said = words.text(code, {**values, "gifts": [words.entry("entry.quoted", name=x)
                                                for x in ("Drum", "Kite")]})  # fmt: skip
    assert "2 gifts of yours in it, “Drum” and “Kite”?" in said


def test_a_giver_through_a_group_changes_the_plan_unasked(doe, admin_client):
    """S7.7.5: Dave gives through Cousins alone; changing the plan is no leaving, so it asks
    nothing about his gift in it."""
    make_user(doe.server, "dave", sex="male")
    dave = sign_in(doe.server, "dave")
    cousins = make(admin_client, "Group", name="Cousins", memberIds=[uid(dave)]).json()["id"]
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id], giverGroups=[cousins])
    gift(dave, planId=p["id"], people=[doe.lisa], description="Kite")
    assert saved(change(dave, "GfPln", read(dave, p["id"]), notes="Kites"))["notes"] == "Kites"


def test_a_leaver_is_never_asked_about_a_gift_of_theirs_already_deleted(doe):
    """S7.8.1: only the gifts still in the plan. Read as the server, so that the check alone,
    not the session's scoping, says so."""
    from types import SimpleNamespace

    from moolakata.store.entities.education import GiftPlan
    from moolakata.ui import gifts as ui

    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.john, planId=p["id"], people=[doe.lisa])
    assert remove(doe.john, "Gift", g).status_code == 200
    asked_ = []
    with doe.server.db.read(unscoped="test: the check alone") as s:
        ctx = SimpleNamespace(
            s=s, caller=SimpleNamespace(id=doe.john_id), ask=lambda code, words: asked_.append(code)
        )
        ui._ask_leaving(ctx, s.get(GiftPlan, p["id"]))
    assert asked_ == []


def test_a_plans_giver_groups_and_readers_changed_are_named_in_activity(doe, admin_client):
    """S7.8.8: by name, what they were and became."""
    from test_gift_edges import texts

    there = _linked(doe.server, "ann")
    fam = make(admin_client, "Group", name="Family", memberIds=[doe.jane_id]).json()["id"]
    p = plan(doe.jane, [doe.lisa])
    saved(change(doe.jane, "GfPln", p, giverGroups=[fam], readers=[there["ann"]]))
    assert texts(doe.jane, plan=p["id"])[0] == (
        "Jane changed the giver groups from none to Family and the linked readers from none to "
        "Ann of the gift plan Lisa Doe's birthday"
    )


def test_a_linked_reader_changes_neither_a_plan_nor_its_budgets(doe):
    """S7.8.5: a linked server's user reads a plan they are named for, and changes nothing of
    it."""
    from types import SimpleNamespace

    from moolakata.ui import gifts as ui

    there = _linked(doe.server, "ann")
    p = plan(doe.jane, [doe.lisa], readers=[there["ann"]], budget="100")
    body = ui.GiftBudgetRecord(planId=p["id"], year=2027, amount="50")
    with doe.server.db.read(user=there["ann"]) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=there["ann"]))
        for attempt in (
            lambda: ui._plan_editable(ctx, p["id"]),
            lambda: ui._budget_values(ctx, body),
            lambda: ui._budget_editable(ctx, p["budgets"][0]["id"]),
        ):
            with pytest.raises(Problem) as e:
                attempt()
            assert e.value.status == 404


def test_a_giver_taken_off_after_they_went_inactive_is_named_in_activity(doe):
    """R3.14, S7.8.8: John, inactive since, is taken off the givers; the entry names him."""
    from test_gift_edges import texts

    from moolakata.store.entities.users import User

    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    with doe.server.db.tx(unscoped="test: John goes") as s:
        s.get(User, doe.john_id).active = False
    saved(change(doe.jane, "GfPln", read(doe.jane, p["id"]), givers=[doe.jane_id]))
    assert texts(doe.jane, plan=p["id"])[0] == (
        "Jane changed the givers from Jane, John to Jane of the gift plan Lisa Doe's birthday"
    )


def test_a_giver_group_taken_off_after_it_went_inactive_is_named_in_activity(doe, admin_client):
    """R3.14, S7.8.8: Cousins, inactive since, which Jane's own session no longer reads, is
    taken off the plan's giver groups; the entry names it."""
    from test_gift_edges import texts

    from moolakata.store.entities.users import Group

    cousins = make(admin_client, "Group", name="Cousins", memberIds=[doe.jane_id]).json()["id"]
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id], giverGroups=[cousins])
    with doe.server.db.tx(unscoped="test: Cousins goes") as s:
        s.get(Group, cousins).active = False
    saved(change(doe.jane, "GfPln", read(doe.jane, p["id"]), giverGroups=[]))
    assert texts(doe.jane, plan=p["id"])[0] == (
        "Jane changed the giver groups from Cousins to none of the gift plan Lisa Doe's birthday"
    )


# ---- Deleting a plan, and the answer to a save (S7.7.5) ----


@pytest.mark.parametrize("count", [1, 2])
def test_deleting_a_plan_asks_first_naming_how_many_gifts_go_with_it(doe, count):
    p = plan(doe.jane, [doe.lisa])
    for n in range(count):
        gift(doe.jane, planId=p["id"], people=[doe.lisa], description=f"Gift {n}")
    r = remove(doe.jane, "GfPln", read(doe.jane, p["id"]))
    assert asks(r) == [("question.plan-gifts-deleted", {"n": count})]


def test_a_plan_and_its_gifts_are_deleted_at_one_moment(doe, monkeypatch):
    """schema.md §2: one save, one moment: the plan and the gifts that go with it."""
    from moolakata.store.entities.education import Gift, GiftPlan

    p = plan(doe.jane, [doe.lisa])
    ids_ = [gift(doe.jane, planId=p["id"], people=[doe.lisa], description=d)["id"] for d in "AB"]
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    assert remove(doe.jane, "GfPln", read(doe.jane, p["id"]), confirm=True).status_code == 200
    monkeypatch.setattr(clock, "now", lambda: T0)
    with doe.server.db.read(unscoped="test: the deleted rows") as s:
        at = s.get(GiftPlan, p["id"]).deletedAt
        stamps = [(s.get(Gift, i).deletedAt, s.get(Gift, i).deletedById) for i in ids_]
    assert at > T0 and stamps == [(at, doe.jane_id)] * 2


def test_a_deleted_gift_in_a_plan_is_not_asked_about_nor_deleted_again(doe):
    """S7.7.5: only the gifts still in the plan go with it. Read as the server, so that the
    check alone, not the session's scoping, says so."""
    from types import SimpleNamespace

    from moolakata.store.entities.education import Gift, GiftPlan
    from moolakata.ui import gifts as ui

    p = plan(doe.jane, [doe.lisa])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa])
    assert remove(doe.jane, "Gift", g).status_code == 200
    asked_ = []
    with doe.server.db.tx(unscoped="test: the check alone") as s:
        gone = s.get(Gift, g["id"]).deletedAt
        ctx = SimpleNamespace(
            s=s, caller=SimpleNamespace(id=doe.john_id), ask=lambda code, words: asked_.append(code)
        )
        ui._plan_delete(ctx, s.get(GiftPlan, p["id"]))
        assert (asked_, s.get(Gift, g["id"]).deletedAt, s.get(Gift, g["id"]).deletedById) == (
            [],
            gone,
            doe.jane_id,
        )
        s.rollback()


def test_a_save_is_answered_with_the_plan_saved_as_its_saver_holds_it(doe):
    """S13.8.11: the answer is the plan saved, never another the saver gives in, with what the
    saver may do with it."""
    plan(doe.jane, [doe.lisa])  # sooner, so first in the list
    p = plan(doe.jane, [doe.bart], notes="first")
    got = saved(change(doe.jane, "GfPln", p, notes="Likes kites"))
    assert (got["id"], got["notes"], got["access"]["writable"]) == (p["id"], "Likes kites", True)


# ---- Its budgets (S7.7.4) ----


def test_a_budgets_fields_are_refused_in_words(doe, frozen):
    p = plan(doe.jane, [doe.lisa])
    cases = [
        (
            {"personId": doe.bart},
            [("personId", "receiver-not-in-plan", msg.text("receiver-not-in-plan"))],
        ),
        ({"year": 1899}, [("year", "year-invalid", msg.text("year-invalid", {"last": 2126}))]),
        ({"amount": "-1"}, [("amount", "amount-invalid", msg.text("amount-invalid"))]),
    ]
    for fields, errors in cases:
        r = make(doe.jane, "GfBdg", **{"planId": p["id"], "year": 2026, "amount": "10", **fields})
        assert said(r) == errors, fields


def test_a_budget_takes_any_year_from_1900_to_a_hundred_on(doe):
    p = plan(doe.jane, [doe.lisa])
    for year in (1900, 2126):
        r = make(doe.jane, "GfBdg", planId=p["id"], year=year, amount="10")
        assert r.status_code == 200, (year, r.text)


def test_a_years_budget_is_set_once_for_the_plan_and_once_for_each_receiver(doe):
    """S7.7.4: the year's budget, and each receiver's within it: Lisa's doesn't stop Bart's;
    a second one for the same year and person is refused, in words, as a clash (409)."""
    p = plan(
        doe.jane,
        [doe.lisa, doe.bart],
        "holiday",
        holiday="christmas",
        budget="400",
        budgets=[{"personId": doe.lisa, "amount": "250"}],
    )
    r = make(doe.jane, "GfBdg", planId=p["id"], year=2026, personId=doe.bart, amount="100")
    assert r.status_code == 200, r.text
    for who in (None, doe.lisa):
        r = make(doe.jane, "GfBdg", planId=p["id"], year=2026, personId=who, amount="5")
        assert (r.status_code, said(r)) == (
            409,
            [("year", "budget-twice", msg.text("budget-twice"))],
        )


def test_a_deleted_budget_leaves_its_year_free(doe):
    """S7.7.4: a budget deleted holds no year. Read as the server, so that the check alone, not
    the session's scoping, says so."""
    from types import SimpleNamespace

    from moolakata.ui import gifts as ui

    p = plan(doe.jane, [doe.lisa], budget="100")
    assert remove(doe.jane, "GfBdg", p["budgets"][0]).status_code == 200
    body = ui.GiftBudgetRecord(planId=p["id"], year=2026, amount="50")
    with doe.server.db.read(unscoped="test: the check alone") as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=doe.jane_id))
        assert ui._budget_values(ctx, body) == {
            "personId": None,
            "year": 2026,
            "amount": Decimal("50"),
        }


def test_a_budget_change_is_in_activity_naming_whose_and_from_when(doe):
    """S7.8.8, R3.8: a receiver's budget set and changed: whose and from when, never the
    amount."""
    p = plan(doe.jane, [doe.lisa])
    b = make(doe.jane, "GfBdg", planId=p["id"], personId=doe.lisa, year=2027, amount="50")
    assert b.status_code == 200, b.text
    saved(change(doe.jane, "GfBdg", b.json(), amount="60"))
    from test_gift_edges import texts

    entry = "Jane set Lisa Doe's budget from 2027 of the gift plan Lisa Doe's birthday"
    assert texts(doe.jane, plan=p["id"])[:2] == [entry] * 2


def test_a_budget_stays_with_its_plan_in_words(doe):
    p = plan(doe.jane, [doe.lisa], budget="100")
    other = plan(doe.jane, [doe.bart])
    r = change(doe.jane, "GfBdg", p["budgets"][0], planId=other["id"])
    assert said(r) == [("planId", "budget-fixed", msg.text("budget-fixed"))]


def test_a_budget_deleted_is_not_found(doe):
    """S13.8.11: a budget gone is not found to change. Read as the server, so that the check
    alone, not the session's scoping, says so."""
    from types import SimpleNamespace

    from moolakata.ui import gifts as ui

    p = plan(doe.jane, [doe.lisa], budget="100")
    assert remove(doe.jane, "GfBdg", p["budgets"][0]).status_code == 200
    with doe.server.db.read(unscoped="test: the check alone") as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=doe.jane_id))
        with pytest.raises(Problem) as e:
            ui._budget_editable(ctx, p["budgets"][0]["id"])
    assert (e.value.status, e.value.code, e.value.detail) == (
        404,
        "resource-not-found",
        msg.text("resource-not-found"),
    )


def test_a_gifts_people_taken_off_and_put_on_carry_the_saves_one_moment(doe, monkeypatch):
    """S7.8.8, schema.md §2: Lisa taken off a gift and Bart put on in one save carry its one
    moment; Al, taken off before, stays taken off when and by whom he was."""
    from sqlalchemy import select

    from moolakata.store.entities.education import GiftPerson

    al = person(doe.jane, "Al Doe", "male")
    g = gift(doe.jane, people=[doe.lisa, al])
    g = saved(change(doe.jane, "Gift", g, people=[doe.lisa]))
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    saved(change(doe.jane, "Gift", g, people=[doe.bart]))
    monkeypatch.setattr(clock, "now", lambda: T0)
    with doe.server.db.read(unscoped="test: the gift's people") as s:
        rows = {
            x.personId: x for x in s.scalars(select(GiftPerson).where(GiftPerson.giftId == g["id"]))
        }
    lisa, bart, al_ = rows[doe.lisa], rows[doe.bart], rows[al]
    assert (lisa.deletedAt, lisa.deletedById) == (bart.createdAt, doe.jane_id)
    assert bart.createdAt > T0 and (al_.deletedAt, al_.deletedById) == (T0, doe.jane_id)
