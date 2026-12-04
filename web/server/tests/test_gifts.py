"""Gifts (requirements S7.7, S7.8): gift plans and occasions, holidays, gifts and their privacy,
upcoming occasions with their reminder, spending and the gift-tax flag, and what deleting a
person leaves (S7.8.6)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, detach, edit, make, plan529, remove, saved, share, tag
from test_accounts import add, new_account

from moolakata import alerts, clock
from moolakata.gifts import holidays

T0 = dt.datetime(2026, 10, 11, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def jane(server, frozen):
    make_user(server, "jane")
    return sign_in(server, "jane")


def person(c, **kw):
    """A new person and a gift plan for them, in one save: the person as `/persons` reads
    them, with their plan as `/gift-plans` does (`plan`)."""
    r = make(c, "GfPln", **{"name": "Lisa Doe", "sex": "female", **kw})
    assert r.status_code == 200, r.text
    return planned(c, r.json())


def planned(c, plan: dict) -> dict:
    """A gift plan's person, with the plan (`plan`)."""
    return {**c.get(f"/ui/api/persons/{plan['personId']}").json(), "plan": plan}


def gift(c, **kw):
    r = make(c, "Gift", **{"description": "Watercolour set", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_holiday_dates_by_rule_and_table():
    assert holidays.date_of("christmas", 2026) == dt.date(2026, 12, 25)
    assert holidays.date_of("mothers-day", 2026) == dt.date(2026, 5, 10)
    assert holidays.date_of("thanksgiving", 2026) == dt.date(2026, 11, 26)
    assert holidays.date_of("fathers-day", 2027) == dt.date(2027, 6, 20)
    assert holidays.date_of("diwali", 2026) == dt.date(2026, 11, 8)
    assert holidays.date_of("diwali", 2040) is None


def test_the_nth_weekday_of_a_month_counts_from_one_and_minus_one_is_the_last():
    """A rule-based holiday's day (S7.7.2): the first Monday of September 2026 is the 7th
    (the month starts on a Tuesday), and the last Monday of May the 25th (it ends on a
    Sunday)."""
    assert holidays._nth(2026, 9, 0, 1) == dt.date(2026, 9, 7)
    assert holidays._nth(2026, 9, 0, 2) == dt.date(2026, 9, 14)
    assert holidays._nth(2026, 5, 0, -1) == dt.date(2026, 5, 25)


def test_a_person_with_occasions_and_their_next_date(jane):
    p = person(
        jane,
        birthMonth=10,
        birthDay=20,
        birthYear=2018,
        giftBudget="600",
        occasions=[
            {"kind": "holiday", "holiday": "christmas", "budget": "150"},
            {"kind": "custom", "name": "First day of school", "month": 9, "day": 1},
        ],
    )
    assert p["plan"]["next"] == {
        "key": "birthday",
        "label": "Birthday",
        "date": "2026-10-20",
        "days": 9,
        "turns": 8,
    }
    labels = {o["label"]: o["next"] for o in p["plan"]["occasions"]}
    assert labels == {"Christmas": "2026-12-25", "First day of school": "2027-09-01"}
    bad = make(
        jane, "GfPln", name="X", sex="male", occasions=[{"kind": "holiday", "holiday": "festivus"}]
    )
    assert bad.json()["errors"][0]["field"] == "holiday"


def test_a_plans_next_date_is_the_nearest_from_today_on_into_next_year(jane):
    """S7.7.1: a plan's next date is the nearest of its person's dates from today (Oct 11,
    2026) on: today's own, one already past this year next year's, and the wedding
    anniversary among them."""
    from test_people import me, relate

    def next_of(p):
        return jane.get(f"/ui/api/gift-plans/{p['plan']['id']}").json()["next"]

    today = person(jane, name="Ann Lee", birthMonth=10, birthDay=11, birthYear=2000)
    assert next_of(today) == {
        "key": "birthday",
        "label": "Birthday",
        "date": "2026-10-11",
        "days": 0,
        "turns": 26,
    }
    past = person(jane, name="Cy Lee", sex="male", birthMonth=1, birthDay=5, birthYear=2000)
    assert next_of(past) == {
        "key": "birthday",
        "label": "Birthday",
        "date": "2027-01-05",
        "days": 86,
        "turns": 27,
    }
    wed = person(jane, name="Bob Lee", sex="male", birthMonth=12, birthDay=1, birthYear=1980)
    relate(jane, me(jane), wed["id"], "spouse", fromDate="2009-11-02")
    assert next_of(wed) == {
        "key": "wedding",
        "label": "Wedding anniversary",
        "date": "2026-11-02",
        "days": 22,
        "turns": 17,
    }


def test_a_birthday_and_a_wedding_anniversary_carry_budgets_of_their_own(jane):
    """S7.7.1, S7.7.3: a plan budgeted per occasion gives the birthday and the wedding
    anniversary, which come from the person, budgets of their own, shown with each date."""
    from test_people import me, relate

    bob = person(
        jane,
        name="Bob Lee",
        sex="male",
        birthMonth=10,
        birthDay=20,
        birthYear=1980,
        birthdayBudget="60",
        weddingBudget="90",
        occasions=[{"kind": "holiday", "holiday": "christmas", "budget": "40"}],
    )
    relate(jane, me(jane), bob["id"], "spouse", fromDate="2009-11-02")
    plan = jane.get(f"/ui/api/gift-plans/{bob['plan']['id']}").json()
    assert (plan["giftBudget"], plan["birthdayBudget"], plan["weddingBudget"]) == (
        None,
        "60.00",
        "90.00",
    )
    up = jane.get("/ui/api/gifts/upcoming").json()["items"]
    assert [(u["label"], u["budget"]) for u in up] == [
        ("Birthday", "60.00"),
        ("Wedding anniversary", "90.00"),
    ]
    bad = make(jane, "GfPln", name="Cy Lee", sex="male", birthdayBudget="-1")
    assert [(e["field"], e["code"]) for e in bad.json()["errors"]] == [
        ("birthdayBudget", "amount-invalid")
    ]


def test_upcoming_with_the_reminder_on_the_dashboard_and_as_an_alert(server, jane):
    lisa = person(jane, birthMonth=10, birthDay=20, birthYear=2018)
    up = jane.get("/ui/api/gifts/upcoming").json()["items"]
    assert [(u["person"]["name"], u["label"], u["days"], u["inLead"]) for u in up] == [
        ("Lisa Doe", "Birthday", 9, True)
    ]
    assert up[0]["missing"] == "no gift yet"
    dash = jane.get("/ui/api/dashboard").json()["attention"]
    assert any(a["text"] == "Lisa Doe's birthday in 9 days, no gift yet" for a in dash)
    opened = alerts.evaluate(server)
    assert [a.kind for a in opened] == ["occasion"]
    # An idea isn't enough; something bought clears the reminder.
    g = gift(jane, people=[lisa["id"]], occasion="birthday", occasionYear=2026)
    assert (
        jane.get("/ui/api/gifts/upcoming").json()["items"][0]["missing"] == "1 idea, nothing bought"
    )
    saved(change(jane, "Gift", g, occasion="birthday", occasionYear=2026, status="bought",
                 cost="35"))  # fmt: skip
    assert jane.get("/ui/api/gifts/upcoming").json()["items"][0]["planned"] == "35.00"
    alerts.evaluate(server)
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.alerts import Alert

        a = s.query(Alert).filter_by(kind="occasion").one()
        assert a.resolvedAt is not None


def test_a_gift_for_a_user_is_never_shown_to_them(server, jane):
    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    john_person = john.get("/ui/api/profile").json()["personId"]
    lisa = person(jane)
    him = make(jane, "GfPln", personId=john_person, giftBudget="800")
    assert him.status_code == 200, him.text
    him = planned(jane, him.json())
    assert him["userId"] == john_id and not him["access"]["writable"]
    gift(jane, people=[lisa["id"]], description="Paints")
    gift(jane, people=[him["id"]], description="A watch", status="planned")
    gift(jane, people=[lisa["id"], him["id"]], description="A board game", status="bought")
    r = share(jane, "gift-plan", lisa["plan"]["id"], users={john_id: "write"})
    assert r.status_code == 200, r.text
    seen = {g["description"] for g in john.get("/ui/api/gifts").json()["items"]}
    assert seen == {"Paints"}, "the surprise stays one"
    assert {g["description"] for g in jane.get("/ui/api/gifts").json()["items"]} == {
        "Paints",
        "A watch",
        "A board game",
    }
    # John plans Lisa's gifts with Jane: what he adds goes in her plan, so she sees it.
    r = make(john, "Gift", people=[lisa["id"]], description="Horse book")
    assert r.status_code == 200, r.text
    assert "Horse book" in {g["description"] for g in jane.get("/ui/api/gifts").json()["items"]}
    plans = john.get("/ui/api/gift-plans").json()["items"]
    assert [p["personId"] for p in plans] == [lisa["id"]]


def test_a_gift_plan_is_never_shown_to_its_own_person(server, jane, admin_client):
    """S7.8.5: a plan for a user is left out of what anyone but its owner sees when that user
    is the viewer, shared to them or to a group they are in; the other plans of the share
    are still seen, and its owner sees it."""
    john_user, bart_user = make_user(server, "john", sex="male"), make_user(server, "bart")
    john, bart = sign_in(server, "john"), sign_in(server, "bart")
    john_person = john.get("/ui/api/profile").json()["personId"]
    lisa = person(jane)
    him = make(jane, "GfPln", personId=john_person, giftBudget="800", notes="wants the Seiko")
    assert him.status_code == 200, him.text
    him = him.json()
    for plan in (lisa["plan"]["id"], him["id"]):
        r = share(jane, "gift-plan", plan, users={john_user.id: "write"})
        assert r.status_code == 200, r.text

    def plans(c):
        return [p["personId"] for p in c.get("/ui/api/gift-plans").json()["items"]]

    assert plans(john) == [lisa["id"]]
    assert john.get(f"/ui/api/gift-plans/{him['id']}").status_code == 404
    r = make(john, "Occsn", giftPlanId=him["id"], kind="holiday", holiday="christmas")
    assert r.status_code == 404, "nor changed through the share"
    # Through a group he is in, the same; another member sees both.
    for plan in (lisa["plan"]["id"], him["id"]):
        share(jane, "gift-plan", plan, users={john_user.id: "none"})
    g = make(admin_client, "Group", name="Household", memberIds=[john_user.id, bart_user.id])
    for plan in (lisa["plan"]["id"], him["id"]):
        r = share(jane, "gift-plan", plan, groups={g.json()["id"]: "read"})
        assert r.status_code == 200, r.text
    assert plans(john) == [lisa["id"]]
    assert sorted(plans(bart)) == sorted([lisa["id"], john_person])
    assert sorted(plans(jane)) == sorted([lisa["id"], john_person])


def test_a_plan_for_someone_its_reader_cant_see_names_them_and_nothing_else(server, jane):
    """R3.14, S7.7: John makes Ann, whom Jane plans for, private: Jane's plan stays hers,
    naming Ann, with its occasions, gifts and spending; Ann's birthday, which is Ann's and
    not the plan's, is left out, as is Ann herself; Jane still plans Ann's gifts."""
    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    ann = person(john, name="Ann Roe", birthMonth=10, birthDay=20, birthYear=1990)
    thanksgiving = {"kind": "holiday", "holiday": "thanksgiving", "budget": "30"}
    mine = make(jane, "GfPln", personId=ann["id"], birthdayBudget="50", occasions=[thanksgiving])
    assert mine.status_code == 200, mine.text
    mine = mine.json()
    gift(jane, people=[ann["id"]], description="Scarf", status="bought", cost="20",
         occasion="holiday:thanksgiving", occasionYear=2026)  # fmt: skip
    hers = john.get(f"/ui/api/persons/{ann['id']}").json()
    assert saved(change(john, "Persn", hers, private=True))["private"]
    # Alerts, read as the server, remind John of her birthday, never Jane.
    opened = [(a.userId, a.title) for a in alerts.evaluate(server) if a.kind == "occasion"]
    assert opened == [(john_id, "Ann Roe's birthday in 9 days")]
    [row] = jane.get("/ui/api/gift-plans").json()["items"]
    assert (row["id"], row["personId"], row["personName"]) == (mine["id"], ann["id"], "Ann Roe")
    assert row["next"]["key"] == "holiday:thanksgiving"
    assert [o["label"] for o in row["occasions"]] == ["Thanksgiving"]
    assert jane.get(f"/ui/api/gift-plans/{mine['id']}").json()["personName"] == "Ann Roe"
    assert jane.get(f"/ui/api/persons/{ann['id']}").status_code == 404
    assert ann["id"] not in {p["id"] for p in jane.get("/ui/api/persons").json()["items"]}
    [g] = jane.get("/ui/api/gifts").json()["items"]
    assert g["people"] == [{"id": ann["id"], "name": "Ann Roe", "deleted": False}]
    up = jane.get("/ui/api/gifts/upcoming").json()["items"]
    assert [(u["person"]["name"], u["label"], u["budget"]) for u in up] == [
        ("Ann Roe", "Thanksgiving", "30.00")
    ]
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert [(x["person"]["name"], x["spent"], x["budget"]) for x in sp["byPerson"]] == [
        ("Ann Roe", "20.00", "30.00")
    ]
    # Her plan is hers to change, and Ann's gifts hers to plan.
    assert saved(change(jane, "GfPln", row, giftBudget="200"))["giftBudget"] == "200.00"
    more = gift(jane, people=[ann["id"]], description="Gloves", occasion="holiday:thanksgiving",
                occasionYear=2026)  # fmt: skip
    assert saved(change(jane, "Gift", more, status="given", cost="15"))["status"] == "given"


def test_a_gift_is_changed_keeping_people_its_owner_no_longer_sees(server, jane):
    """R3.14, S7.8.1: Jane's gift for Lisa and Max, whom John added, made private after; Jane
    plans for Lisa alone. The gift still names Max and is hers to change, keeping him or
    leaving him out; naming him again, once left out, is a new choice, and refused."""
    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    lisa = person(jane)
    r = make(john, "Persn", name="Max Smith", sex="male")
    assert r.status_code == 200, r.text
    max_ = r.json()
    g = gift(jane, people=[lisa["id"], max_["id"]], description="Board game")
    assert saved(change(john, "Persn", max_, private=True))["private"]
    [seen] = jane.get("/ui/api/gifts").json()["items"]
    assert {p["name"] for p in seen["people"]} == {"Lisa Doe", "Max Smith"}
    kept = saved(change(jane, "Gift", g, description="Chess set"))
    assert (kept["description"], {p["name"] for p in kept["people"]}) == (
        "Chess set",
        {"Lisa Doe", "Max Smith"},
    )
    alone = saved(change(jane, "Gift", kept, people=[lisa["id"]]))
    assert [p["id"] for p in alone["people"]] == [lisa["id"]]
    r = change(jane, "Gift", alone, people=[lisa["id"], max_["id"]])
    assert r.status_code == 404, r.text


def test_deleting_a_person_keeps_what_was_given_by_name(jane):
    lisa, sam = person(jane), person(jane, name="Sam Lee", sex="male")
    gift(jane, people=[sam["id"]], description="Kite", status="idea")
    gift(jane, people=[sam["id"]], description="Robot", status="planned")
    gift(jane, people=[lisa["id"], sam["id"]], description="Puzzle", status="idea")
    gift(
        jane,
        people=[sam["id"]],
        description="Book",
        status="given",
        cost="20",
        occasion="birthday",
        occasionYear=2026,
    )
    r = remove(jane, "Persn", jane.get(f"/ui/api/persons/{sam['id']}").json())
    assert r.status_code == 200, r.text
    left = {g["description"]: g for g in jane.get("/ui/api/gifts").json()["items"]}
    assert set(left) == {"Puzzle", "Book"}, "ideas and planned gifts for Sam alone go"
    assert [x["name"] for x in left["Puzzle"]["people"]] == ["Lisa Doe"]
    assert left["Book"]["people"] == [{"id": sam["id"], "name": "Sam Lee", "deleted": True}]
    assert jane.get("/ui/api/gifts/spending?year=2026").json()["byYear"] == [
        {"label": "2026", "amount": "20.00"}
    ]
    plans = jane.get("/ui/api/gift-plans").json()["items"]
    assert [x["personId"] for x in plans] == [lisa["id"]]


def test_spending_by_person_keeps_a_deleted_person_and_a_plan_budgeted_per_occasion(jane):
    """S7.8.4, S7.8.6, S7.7.1: by person adds up with by year: a deleted person keeps a row,
    named as deleted, as does one whose plan is gone; a plan budgeted per occasion is
    compared with its occasions' budgets together. Money given above the exclusion to a
    deleted person is still flagged."""
    christmas = {"kind": "holiday", "holiday": "christmas", "budget": "100"}
    lisa = person(jane, birthMonth=10, birthDay=20, birthdayBudget="50", occasions=[christmas])
    sam = person(jane, name="Sam Lee", sex="male")
    leo = person(jane, name="Leo Doe", sex="male")
    for who, cost in ((lisa, "30"), (sam, "20"), (leo, "15")):
        gift(jane, people=[who["id"]], description="Book", status="given", cost=cost,
             occasion="birthday", occasionYear=2026)  # fmt: skip
    gift(jane, people=[sam["id"]], description="Cash", status="given", cash=True, cost="20000",
         occasion="birthday", occasionYear=2026)  # fmt: skip
    r = remove(jane, "Persn", jane.get(f"/ui/api/persons/{sam['id']}").json())
    assert r.status_code == 200, r.text
    r = remove(jane, "GfPln", jane.get(f"/ui/api/gift-plans/{leo['plan']['id']}").json())
    assert r.status_code == 200, r.text
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert [(x["person"]["name"], x["person"]["deleted"], x["spent"], x["budget"])
            for x in sp["byPerson"]] == [
        ("Leo Doe", False, "15.00", None),
        ("Lisa Doe", False, "30.00", "150.00"),
        ("Sam Lee", True, "20020.00", None),
    ]  # fmt: skip
    assert sp["byYear"] == [{"label": "2026", "amount": "20065.00"}]
    assert [(f["person"]["name"], f["person"]["deleted"]) for f in sp["flagged"]] == [
        ("Sam Lee", True)
    ]


def test_a_linked_purchase_is_categorised_and_spending_is_summed(jane):
    lisa = person(jane, giftBudget="600")
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    g = gift(
        jane,
        people=[lisa["id"]],
        occasion="birthday",
        occasionYear=2026,
        status="bought",
        cost="35",
        transactionId=t["id"],
    )
    assert g["paid"]["payee"] == "Michaels"
    items = jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    txn = next(x for x in items if x["id"] == t["id"])
    cats = {c["id"]: c["name"] for c in jane.get("/ui/api/categories").json()["items"]}
    assert cats[txn["categoryId"]] == "Gifts"
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert sp["byPerson"][0]["spent"] == "35.00" and sp["byPerson"][0]["budget"] == "600.00"
    assert sp["byOccasion"] == [{"label": "Birthdays", "amount": "35.00"}]


def test_money_given_above_the_exclusion_is_flagged(jane):
    lisa = person(jane)
    gift(
        jane,
        people=[lisa["id"]],
        description="Cash",
        status="given",
        cash=True,
        cost="15000",
        occasion="birthday",
        occasionYear=2026,
    )
    acct = new_account(jane, name="Lisa's 529", type="529")
    saved(plan529(jane, acct["id"], beneficiaryId=lisa["id"]))
    make(jane, "Cntrb", accountId=acct["id"], date="2026-03-01", amount="6000")
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert sp["flagged"] == [
        {
            "person": {"id": lisa["id"], "name": "Lisa Doe", "deleted": False},
            "given": "21000.00",
            "exclusion": "19000.00",
        }
    ]


def test_a_529_counts_with_no_gift_plan_and_an_election_over_its_five_years(jane):
    # The beneficiary has no gift plan; the owner's five-year election of 100,000 in 2024
    # spreads five times that year's 18,000 exclusion, 18,000 in each of 2024-2028, and the
    # 10,000 above it is a 2024 gift (S1.8.2): 2024 is flagged, 2026 isn't.
    leo = person(jane, name="Leo Doe", sex="male")
    acct = new_account(jane, name="Leo's 529", type="529")
    saved(plan529(jane, acct["id"], beneficiaryId=leo["id"]))
    r = make(jane, "Cntrb", accountId=acct["id"], date="2024-03-01", amount="100000", fiveYear=True)
    assert r.status_code == 200, r.text
    sp = jane.get("/ui/api/gifts/spending?year=2024").json()
    assert [(f["person"]["id"], f["given"]) for f in sp["flagged"]] == [(leo["id"], "28000.00")]
    assert jane.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []


LONG = "https://shop.example.com/" + "a" * (2000 - 25)


@pytest.mark.parametrize(
    ("link", "kept", "refused"),
    [
        (None, None, None),
        ("", None, None),  # blank: no link
        ("   ", None, None),
        (" https://shop.example.com/item?id=1 ", "https://shop.example.com/item?id=1", None),
        ("http://shop.lan/x", "http://shop.lan/x", None),
        (LONG, LONG, None),  # 2,000 characters
        (LONG + "a", None, "At most 2,000 characters."),
        ("shop.example.com/item", None, "A web address starting with https:// or http://."),
        ("javascript:alert(1)", None, "A web address starting with https:// or http://."),
        ("ftp://shop.example.com", None, "A web address starting with https:// or http://."),
        ("https://", None, "A web address starting with https:// or http://."),
        ("https://shop.example.com/a b", None, "A web address starting with https:// or http://."),
        ("https://[::1", None, "A web address starting with https:// or http://."),
    ],
)
def test_a_gifts_link_is_a_web_address(jane, link, kept, refused):
    """S7.8.1: http or https and a host, up to 2,000 characters; blank is no link."""
    gran = person(jane, name="Candace Doe")
    r = make(jane, "Gift", description="Scarf", people=[gran["id"]], link=link)
    if refused:
        assert r.status_code == 422, r.text
        [e] = r.json()["errors"]
        assert (e["field"], e["code"], e["message"]) == ("link", "link-invalid", refused)
        return
    assert r.status_code == 200, r.text
    assert r.json()["link"] == kept


def test_received_gifts_and_thank_yous(jane):
    gran = person(jane, name="Candace Doe")
    g = gift(jane, people=[gran["id"]], description="Scarf", status="received", thankYou=True)
    assert g["status"] == "received" and g["thankYou"]
    ideas = jane.get("/ui/api/gifts?status=received").json()["items"]
    assert [x["description"] for x in ideas] == ["Scarf"]


def test_a_gifts_receipt_is_kept_with_it_and_can_be_taken_back(jane):
    # Not in the Inbox while kept with the gift; detached, it is again.
    lisa = person(jane)
    g = gift(jane, people=[lisa["id"]], status="given", cost="40.00")
    up = jane.post(
        "/ui/api/receipts", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    saved(change(jane, "Gift", g, receiptIds={"add": [up["id"]], "remove": []}))
    assert jane.get("/ui/api/receipts", params={"show": "inbox"}).json()["items"] == []
    [link] = jane.get(f"/ui/api/receipts/{up['id']}").json()["links"]
    assert link["kind"] == "gift" and link["label"] == "The gift Watercolour set"
    assert link["access"]["deletable"]
    r = detach(jane, up["id"], g["id"])
    assert r.status_code == 200, r.text
    inbox = jane.get("/ui/api/receipts", params={"show": "inbox"}).json()["items"]
    assert [x["id"] for x in inbox] == [up["id"]]


def test_deleting_a_person_deletes_every_gift_plan_for_them(server, jane):
    """S7.8.6: the person's gift plans go with them, whoever's they are: Jane's, and John's,
    which she can't see."""
    from moolakata.store.entities.education import GiftPlan

    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    sam = person(jane, name="Sam Lee", sex="male")
    his = make(john, "GfPln", personId=sam["id"])
    assert his.status_code == 200, his.text
    his = his.json()
    r = remove(jane, "Persn", jane.get(f"/ui/api/persons/{sam['id']}").json())
    assert r.status_code == 200, r.text
    assert jane.get("/ui/api/gift-plans").json()["items"] == []
    assert john.get("/ui/api/gift-plans").json()["items"] == []
    with server.db.read(unscoped="test: the plans' rows") as s:
        for plan_id in (sam["plan"]["id"], his["id"]):
            gp = s.get(GiftPlan, plan_id)
            assert gp.deleted and gp.version == 2, plan_id


def test_deleting_a_person_stamps_what_goes_with_them_once_and_leaves_what_had_gone(
    server, jane, monkeypatch
):
    """S7.8.6, schema.md §4.1: what goes with a deleted person (their gift plans, whoever's;
    ideas and planned gifts for them alone; their place in a shared idea) is marked deleted
    by whoever deleted them, at the one instant the person was, a plan's update with it; a
    plan, gift or place already deleted keeps its own when and who. A gift already given
    comes first, and the ideas after it still go."""
    from sqlalchemy import select

    from moolakata.store.entities.education import Gift, GiftPerson, GiftPlan, Person

    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    lisa, sam = person(jane), person(jane, name="Sam Lee", sex="male")
    his = make(john, "GfPln", personId=sam["id"])
    assert his.status_code == 200, his.text
    his = his.json()
    assert remove(john, "GfPln", his).status_code == 200
    book = gift(jane, people=[sam["id"]], description="Book", status="given", cost="20")
    kite = gift(jane, people=[sam["id"]], description="Kite", status="idea")
    puzzle = gift(jane, people=[lisa["id"], sam["id"]], description="Puzzle", status="idea")
    moved = gift(jane, people=[lisa["id"], sam["id"]], description="Yo-yo", status="idea")
    saved(change(jane, "Gift", moved, people=[lisa["id"]]))
    gone = gift(jane, people=[sam["id"]], description="Drum", status="planned")
    assert remove(jane, "Gift", gone).status_code == 200

    # A clock a microsecond on at each reading: one instant for the whole delete is the
    # code's choice, not a frozen clock's.
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    r = remove(jane, "Persn", jane.get(f"/ui/api/persons/{sam['id']}").json())
    assert r.status_code == 200, r.text
    monkeypatch.setattr(clock, "now", lambda: T0)

    def place(s, g, pid=sam["id"]):
        return s.scalars(
            select(GiftPerson).where(GiftPerson.giftId == g["id"], GiftPerson.personId == pid)
        ).one()

    def stamp(x):
        return (x.deletedAt, x.deletedById)

    with server.db.read(unscoped="test: the deleted rows") as s:
        at = s.get(Person, sam["id"]).deletedAt
        assert at > T0
        assert stamp(s.get(Person, sam["id"])) == (at, jane_id)
        plan = s.get(GiftPlan, sam["plan"]["id"])
        assert (*stamp(plan), plan.updatedAt, plan.version) == (at, jane_id, at, 2)
        johns = s.get(GiftPlan, his["id"])
        assert (*stamp(johns), johns.updatedAt, johns.version) == (T0, john_id, T0, 2)
        assert stamp(s.get(Gift, kite["id"])) == (at, jane_id), "an idea for him alone goes"
        assert stamp(s.get(Gift, book["id"])) == (None, None), "a gift given stays"
        assert stamp(place(s, book)) == (None, None)
        assert stamp(s.get(Gift, puzzle["id"])) == (None, None)
        assert stamp(place(s, puzzle)) == (at, jane_id), "a shared idea loses only him"
        assert stamp(place(s, puzzle, lisa["id"])) == (None, None)
        assert stamp(place(s, moved)) == (T0, jane_id), "his place, already gone"
        assert stamp(s.get(Gift, gone["id"])) == (T0, jane_id), "a gift already deleted"


def test_a_plan_is_found_only_by_whom_it_is_shared_with_as_far_as_it_is_shared(
    server, jane, admin_client
):
    """S7.7, R3.14: a gift plan is found by its owner, with what they hold of it, and its
    person whole, with their wedding, only when they see them; by someone it isn't
    shared with not at all, even read as the server; and by someone it is shared with to
    change, never to delete. The access check is the function's own, so it holds on a
    session that isn't scoped to the user."""
    from test_people import add, relate

    from moolakata import gifts
    from moolakata.errors import Problem

    make_user(server, "john", sex="male")
    make_user(server, "bart")
    john, bart = sign_in(server, "john"), sign_in(server, "bart")
    bart_id = bart.get("/ui/api/session").json()["user"]["id"]
    ann, bob = add(john, "Ann Roe"), add(john, "Bob Roe", sex="male")
    # An admin adds a relationship between others (S10.10.4).
    relate(admin_client, ann["id"], bob["id"], "spouse", fromDate="2015-06-01")
    plan = make(jane, "GfPln", personId=ann["id"])
    assert plan.status_code == 200, plan.text
    plan = plan.json()
    r = share(jane, "gift-plan", plan["id"], users={bart_id: "write"})
    assert r.status_code == 200, r.text
    assert saved(change(john, "Persn", ann, private=True))["private"]
    lisa = person(jane)
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(unscoped="test") as s:
        hers = gifts.plan_by_id(s, jane_id, plan["id"])
        assert (hers.plan.id, hers.person, hers.name) == (plan["id"], None, "Ann Roe")
        assert (hers.perms.mine, hers.perms.writable, hers.perms.deletable) == (True, True, True)
        assert gifts.wedding_of(s, ann["id"]) == dt.date(2015, 6, 1)
        assert hers.wedding(s) is None, "Ann's, whom Jane doesn't see"
        seen = gifts.plan_by_id(s, jane_id, lisa["plan"]["id"])
        assert (seen.person.id, seen.name) == (lisa["id"], "Lisa Doe")
        with pytest.raises(Problem) as missing:
            gifts.plan_by_id(s, john_id, plan["id"])
        assert (missing.value.status, missing.value.code, missing.value.detail) == (
            404,
            "not-found",
            "Not found",
        )
        assert gifts.plan_by_id(s, bart_id, plan["id"], "write").perms.writable
        with pytest.raises(Problem) as kept:
            gifts.plan_by_id(s, bart_id, plan["id"], "delete")
        assert (kept.value.status, kept.value.code, kept.value.detail) == (
            403,
            "owner-only",
            "Only the gift plan's owner can delete it.",
        )


def test_a_gift_plan_for_a_person_made_private_is_shared_under_their_name(server, jane):
    """R3.14, S10.4: a plan whose person its owner no longer sees (made private by whoever
    added them) is still hers to share, the Share dialog naming it by the person's name
    (GH #723)."""
    from test_people import add

    make_user(server, "john", sex="male")
    bart_id = make_user(server, "bart", sex="male").id
    john = sign_in(server, "john")
    ann = add(john, "Ann Roe")
    plan = make(jane, "GfPln", personId=ann["id"])
    assert plan.status_code == 200, plan.text
    plan_id = plan.json()["id"]
    assert saved(change(john, "Persn", ann, private=True))["private"]
    v = jane.get(f"/ui/api/shares/gift-plan/{plan_id}")
    assert (v.status_code, v.json()["itemName"]) == (200, "Gift plan for Ann Roe"), v.text
    r = share(jane, "gift-plan", plan_id, users={bart_id: "read"})
    assert r.status_code == 200, r.text
    bart = sign_in(server, "bart")
    assert [p["personName"] for p in bart.get("/ui/api/gift-plans").json()["items"]] == [
        "Ann Roe"
    ]


def test_a_wedding_is_the_persons_own_marriage_while_it_holds(server, jane, admin_client):
    """S7.7.1: the wedding anniversary is the start of the person's own marriage, and none
    once it has ended, nor from another's marriage or a relation that isn't a marriage."""
    from test_people import add, relate

    from moolakata import gifts

    wed, divorced, sister, alone = (add(jane, n)["id"] for n in ("Wed", "Div", "Sis", "Alone"))
    spouse, ex = add(jane, "Spouse", sex="male")["id"], add(jane, "Ex", sex="male")["id"]
    # An admin adds a relationship between others (S10.10.4).
    relate(admin_client, divorced, ex, "spouse", fromDate="2001-05-05", toDate="2010-01-01")
    relate(admin_client, sister, wed, "family", fromDate="1990-03-03")
    relate(admin_client, wed, spouse, "spouse", fromDate="2015-06-01")
    with server.db.read(unscoped="test") as s:
        assert gifts.wedding_of(s, wed) == dt.date(2015, 6, 1)
        assert [gifts.wedding_of(s, p) for p in (divorced, sister, alone)] == [None, None, None]


def test_a_persons_dates_in_a_year_each_with_its_kind_count_and_budget(server, jane):
    """S7.7.1: a person's dates in a year are their birthday, their wedding anniversary from
    the year after the wedding on, and the plan's own occasions: each with its kind, the
    birthday's age or the anniversary's count where the year it began is known, and its
    budget (the birthday's and the wedding's are the plan's). An anniversary with no name
    is called one; a holiday by its own name."""
    from decimal import Decimal

    from test_people import me, relate

    from moolakata import gifts
    from moolakata.gifts import Date

    bob = person(
        jane,
        name="Bob Lee",
        sex="male",
        birthMonth=10,
        birthDay=20,
        birthYear=1980,
        birthdayBudget="60",
        weddingBudget="90",
        occasions=[
            {"kind": "holiday", "holiday": "christmas", "budget": "40"},
            {"kind": "anniversary", "month": 3, "day": 14, "year": 2012, "budget": "25"},
            {"kind": "custom", "name": "First job", "month": 9, "day": 1},
        ],
    )
    relate(jane, me(jane), bob["id"], "spouse", fromDate="2009-11-02")
    occ = {o["kind"]: o["id"] for o in bob["plan"]["occasions"]}
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(unscoped="test") as s:
        x = gifts.plan_by_id(s, jane_id, bob["plan"]["id"])
        occs = gifts.occasions_of(s, [x.plan.id])[x.plan.id]
        wedding = x.wedding(s)
        assert wedding == dt.date(2009, 11, 2)
        got = {d.key: d for d in gifts.dates_in(x.person, occs, 2026, wedding, x.plan)}
        assert got == {
            "birthday": Date(
                "birthday", "Birthday", dt.date(2026, 10, 20), Decimal(60), "birthday", 46
            ),
            "wedding": Date(
                "wedding",
                "Wedding anniversary",
                dt.date(2026, 11, 2),
                Decimal(90),
                "anniversary",
                17,
            ),
            "holiday:christmas": Date(
                "holiday:christmas", "Christmas", dt.date(2026, 12, 25), Decimal(40), "holiday"
            ),
            f"occasion:{occ['anniversary']}": Date(
                f"occasion:{occ['anniversary']}",
                "Anniversary",
                dt.date(2026, 3, 14),
                Decimal(25),
                "anniversary",
                14,
            ),
            f"occasion:{occ['custom']}": Date(
                f"occasion:{occ['custom']}", "First job", dt.date(2026, 9, 1), None, "custom"
            ),
        }
        # The wedding's own year has the wedding, not an anniversary of it.
        keys = {
            y: {d.key for d in gifts.dates_in(x.person, occs, y, wedding)} for y in (2009, 2010)
        }
        assert ("wedding" in keys[2009], "wedding" in keys[2010]) == (False, True)


def test_a_plans_occasions_read_whole_each_with_its_label_and_next_date(server, jane):
    """S7.7.1, S7.7.2: a plan's occasions read with every field they were saved with, a
    label (a holiday by its own name, an anniversary with no name called one, any other by
    its name) and the next date from today (Oct 11, 2026) on: today's own, one already past
    this year next year's, and none for a holiday once its shipped table runs out."""
    p = person(
        jane,
        name="Ann Lee",
        occasions=[
            {"kind": "holiday", "holiday": "diwali", "budget": "40"},
            {"kind": "anniversary", "month": 10, "day": 11, "year": 2015, "budget": "75"},
            {"kind": "custom", "name": "First job", "month": 3, "day": 2, "year": 2020},
        ],
    )

    def occasions(c=jane):
        got = c.get(f"/ui/api/gift-plans/{p['plan']['id']}").json()["occasions"]
        # Made in one save at one frozen instant: their order is no rule of this test's.
        return {o.pop("label"): o for o in got}

    ids = {o["kind"]: o["id"] for o in p["plan"]["occasions"]}
    blank = {"name": None, "holiday": None, "month": None, "day": None, "year": None}
    assert occasions() == {
        "Diwali": {
            **blank,
            "id": ids["holiday"],
            "kind": "holiday",
            "holiday": "diwali",
            "budget": "40.00",
            "next": "2026-11-08",
            "version": 1,
        },
        "Anniversary": {
            **blank,
            "id": ids["anniversary"],
            "kind": "anniversary",
            "month": 10,
            "day": 11,
            "year": 2015,
            "budget": "75.00",
            "next": "2026-10-11",
            "version": 1,
        },
        "First job": {
            **blank,
            "id": ids["custom"],
            "kind": "custom",
            "name": "First job",
            "month": 3,
            "day": 2,
            "year": 2020,
            "budget": None,
            "next": "2027-03-02",
            "version": 1,
        },
    }
    # Diwali 2030 is past by December, and the table stops at 2030 (signed in afresh: the
    # first session has long run out).
    clock.fix(dt.datetime(2030, 12, 1, 12, tzinfo=dt.UTC))
    assert {k: o["next"] for k, o in occasions(sign_in(server, "jane")).items()} == {
        "Diwali": None,
        "Anniversary": "2031-10-11",
        "First job": "2031-03-02",
    }


def test_a_plan_with_no_budget_has_none_for_the_year_not_zero(jane):
    """S7.7.1, R3.11: a plan with no yearly budget and no budget on any of its dates has no
    budget for the year, which isn't a budget of 0."""
    person(
        jane, name="Sam Lee", sex="male", occasions=[{"kind": "holiday", "holiday": "christmas"}]
    )
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert [(x["person"]["name"], x["spent"], x["budget"]) for x in sp["byPerson"]] == [
        ("Sam Lee", "0.00", None)
    ]


def test_a_gifts_occasion_is_labelled_by_its_key(jane):
    """S7.8.1: a gift's occasion reads as the date it is for: none is an idea, the birthday
    and the wedding anniversary by their names, a holiday by its own, a plan's occasion by
    its name (an unnamed anniversary as one), and a key naming no holiday on the list nor
    occasion of the plan as an occasion."""
    lisa = person(
        jane,
        occasions=[
            {"kind": "anniversary", "month": 3, "day": 14},
            {"kind": "custom", "name": "First job", "month": 9, "day": 1},
        ],
    )
    occ = {o["kind"]: o["id"] for o in lisa["plan"]["occasions"]}
    keys = [
        None,
        "birthday",
        "wedding",
        "holiday:christmas",
        "holiday:festivus",
        f"occasion:{occ['anniversary']}",
        f"occasion:{occ['custom']}",
        "occasion:Occsn_gone",
    ]
    for k in keys:
        gift(jane, people=[lisa["id"]], description=f"For {k}", occasion=k,
             occasionYear=2026 if k else None)  # fmt: skip
    got = {g["description"]: g["occasionLabel"] for g in jane.get("/ui/api/gifts").json()["items"]}
    assert got == {
        "For None": "An idea",
        "For birthday": "Birthday",
        "For wedding": "Wedding anniversary",
        "For holiday:christmas": "Christmas",
        "For holiday:festivus": "An occasion",
        f"For occasion:{occ['anniversary']}": "Anniversary",
        f"For occasion:{occ['custom']}": "First job",
        "For occasion:Occsn_gone": "An occasion",
    }


def test_upcoming_dates_run_from_today_to_the_sixtieth_day_each_with_its_own_gifts(server, jane):
    """S7.7.3: the dates of the next 60 days, today's and the sixtieth day's among them, in
    the plans of others (the user's own plan has none), each with its person (never a
    deleted one: their plans go with them, S7.8.6), whether it is inside its lead time (the
    lead's last day too), and the gifts for that person, occasion and year that aren't
    received, what those cost but ideas counting toward it."""
    from decimal import Decimal

    from test_people import me

    from moolakata import gifts
    from moolakata.gifts import Named

    def custom(name, month, day):
        return {"kind": "custom", "name": name, "month": month, "day": day}

    bob = person(jane, name="Bob Lee", sex="male", birthMonth=10, birthDay=20)
    # Her birthday in March comes first in her dates, and is out of the window.
    lisa = person(
        jane,
        birthMonth=3,
        birthDay=3,
        occasions=[
            custom("Recital", 10, 11),
            custom("Show", 10, 25),
            custom("Fair", 12, 10),
            custom("Late fair", 12, 11),
        ],
    )
    # Jane's own plan, sorted between them: her birthday is for others to plan.
    profile = jane.get("/ui/api/profile").json()
    saved(change(jane, "User", profile, birthMonth=10, birthDay=15))
    assert make(jane, "GfPln", personId=me(jane)).status_code == 200
    show = next(o["id"] for o in lisa["plan"]["occasions"] if o["name"] == "Show")
    for who, desc, status, cost, key, year in (
        (bob, "Book idea", "idea", "5", "birthday", 2026),
        (bob, "Scarf", "planned", "20", "birthday", 2026),
        (bob, "Last year's", "planned", "7", "birthday", 2025),
        (bob, "From Bob", "received", "9", "birthday", 2026),
        (bob, "For his show", "planned", "3", f"occasion:{show}", 2026),
        (lisa, "Her birthday", "planned", "11", "birthday", 2026),
    ):
        gift(jane, people=[who["id"]], description=desc, status=status, cost=cost,
             occasion=key, occasionYear=year)  # fmt: skip
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(user=jane_id) as s:
        up = gifts.upcoming(s, jane_id, dt.date(2026, 10, 11))
        # A date's gifts come in no set order.
        got = [
            (u.person, u.date.label, u.date.date, u.days, u.inLead,
             sorted(g.description for g in u.gifts), u.planned)
            for u in up
        ]  # fmt: skip
    b, li = Named(bob["id"], "Bob Lee", False), Named(lisa["id"], "Lisa Doe", False)
    assert got == [
        (li, "Recital", dt.date(2026, 10, 11), 0, True, [], Decimal(0)),
        (b, "Birthday", dt.date(2026, 10, 20), 9, True, ["Book idea", "Scarf"], Decimal(20)),
        (li, "Show", dt.date(2026, 10, 25), 14, True, [], Decimal(0)),
        (li, "Fair", dt.date(2026, 12, 10), 60, False, [], Decimal(0)),
    ]
    assert {type(u.planned) for u in up} == {Decimal}


def test_what_is_still_missing_for_a_date_counts_its_gifts(jane):
    """S7.7.3: what is still missing for a date: its ideas while it has nothing else, then
    what is planned, then what is bought or given, each counted."""
    lisa = person(jane, birthMonth=10, birthDay=20)

    def missing():
        [u] = jane.get("/ui/api/gifts/upcoming").json()["items"]
        return u["missing"]

    def add(desc, status):
        gift(jane, people=[lisa["id"]], description=desc, status=status, occasion="birthday",
             occasionYear=2026)  # fmt: skip

    add("Paints", "idea")
    add("Kite", "idea")
    assert missing() == "2 ideas, nothing bought"
    add("Puzzle", "planned")
    assert missing() == "1 planned, nothing bought"
    add("Book", "bought")
    add("Card", "given")
    assert missing() == "2 bought"


def test_a_bought_gift_whose_purchase_is_deleted_counts_in_no_year(jane):
    """S7.8.4: a gift's spending counts in its occasion's year, else its purchase's: a bought
    idea whose purchase was deleted has neither, so counts in no year."""
    lisa = person(jane)
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2025-10-09", payee="Michaels")
    gift(jane, people=[lisa["id"]], status="bought", cost="35", transactionId=t["id"])
    sp = jane.get("/ui/api/gifts/spending?year=2025").json()
    assert sp["byYear"] == [{"label": "2025", "amount": "35.00"}]
    txn = next(
        x
        for x in jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
        if x["id"] == t["id"]
    )
    saved(remove(jane, "Txn", txn))
    sp = jane.get("/ui/api/gifts/spending?year=2025").json()
    assert (sp["byYear"], sp["byPerson"][0]["spent"]) == ([], "0.00")


def test_an_occasion_isnt_dated_before_the_year_it_begins(jane):
    """S7.7.1, S7.7.3: an anniversary or other occasion with the year it began is a date from
    then on, as the wedding anniversary is: in a year before it, it isn't one of the person's
    dates, so not upcoming, nor counted with a negative number of years; its next date is
    its first (GH #731)."""
    p = person(
        jane,
        occasions=[
            {"kind": "anniversary", "month": 10, "day": 20, "year": 2027},
            {"kind": "custom", "name": "Graduation", "month": 10, "day": 25, "year": 2027},
        ],
    )
    up = jane.get("/ui/api/gifts/upcoming").json()["items"]
    assert [(u["label"], u["date"], u["turns"]) for u in up] == []
    assert {o["label"]: o["next"] for o in p["plan"]["occasions"]} == {
        "Anniversary": "2027-10-20",
        "Graduation": "2027-10-25",
    }
    assert p["plan"]["next"]["date"] == "2027-10-20"


def test_a_years_spending_by_occasion_counts_what_was_bought_or_given_shared_out(jane):
    """S7.8.4: a year's spending counts the gifts bought or given with a cost, never ideas,
    planned or received ones, nor one with no cost; a gift for two people is split between
    them; by occasion, birthdays together, the wedding anniversary with a plan's occasions
    (anniversaries and other dates), each holiday by its name, and a gift with no occasion
    (counted in its purchase's year) as other."""
    lisa = person(jane, occasions=[{"kind": "custom", "name": "First job", "month": 9, "day": 1}])
    bob = person(jane, name="Bob Lee", sex="male")
    lid, bid = lisa["id"], bob["id"]
    first_job = lisa["plan"]["occasions"][0]["id"]
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-12.00", "2026-04-02", payee="Michaels")
    # Gifts that don't count before and after those that do, whatever order they're read in.
    for who, status, cost, key in (
        ([lid], "planned", "100", "birthday"),
        ([lid], "bought", None, "birthday"),
        ([lid, bid], "given", "10", "birthday"),
        ([lid], "given", "15", "wedding"),
        ([lid], "given", "25", f"occasion:{first_job}"),
        ([lid], "given", "45", "holiday:christmas"),
        ([lid], "given", "5", "holiday:festivus"),
        ([bid], "received", "102", "birthday"),
    ):
        gift(jane, people=who, status=status, cost=cost, occasion=key, occasionYear=2026)
    gift(jane, people=[lid], status="bought", cost="12", transactionId=t["id"])
    gift(jane, people=[bid], status="idea", cost="101")
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert [(x["person"]["name"], x["spent"]) for x in sp["byPerson"]] == [
        ("Bob Lee", "5.00"),
        ("Lisa Doe", "107.00"),
    ]
    assert sp["byOccasion"] == [
        {"label": "Christmas", "amount": "45.00"},
        {"label": "Anniversaries and other dates", "amount": "40.00"},
        {"label": "Other", "amount": "12.00"},
        {"label": "Birthdays", "amount": "10.00"},
        {"label": "An occasion", "amount": "5.00"},
    ]
    assert sp["byYear"] == [{"label": "2026", "amount": "112.00"}]


def test_money_given_is_the_users_own_cash_gifts_to_a_person_together(server, jane):
    """S7.8.7: the money a user gives a person in a year is their own cash gifts to them, added
    together: never a gift that isn't money, nor another user's cash gift in a plan shared
    with them."""
    make_user(server, "bart", sex="male")
    bart = sign_in(server, "bart")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    lisa = person(jane)
    his = make(bart, "GfPln", personId=lisa["id"])
    assert his.status_code == 200, his.text
    assert share(bart, "gift-plan", his.json()["id"], users={jane_id: "read"}).status_code == 200
    gift(bart, people=[lisa["id"]], description="His cash", status="given", cash=True,
         cost="3000", occasion="birthday", occasionYear=2026)  # fmt: skip
    for desc, cash, cost in (("Cash", True, "10000"), ("Car", False, "5000"),
                             ("More cash", True, "9500")):  # fmt: skip
        gift(jane, people=[lisa["id"]], description=desc, status="given", cash=cash, cost=cost,
             occasion="birthday", occasionYear=2026)  # fmt: skip
    sp = jane.get("/ui/api/gifts/spending?year=2026").json()
    assert sp["byPerson"][0]["spent"] == "27500.00", "his gift is spent on her as she reads it"
    assert sp["flagged"] == [
        {
            "person": {"id": lisa["id"], "name": "Lisa Doe", "deleted": False},
            "given": "19500.00",
            "exclusion": "19000.00",
        }
    ]


def test_a_529_counts_for_its_owner_alone_and_not_once_deleted(server, jane):
    """S7.8.7, S8.11: 529 contributions count as money given by the 529's owner: never by a
    user it is shared with, and never once the account is deleted, also read as the server,
    as the tax panels read it."""
    from moolakata import gifts

    def given_in_march(c, account_id):
        r = make(c, "Cntrb", accountId=account_id, date="2026-03-01", amount="20000")
        assert r.status_code == 200, r.text

    make_user(server, "bart", sex="male")
    bart = sign_in(server, "bart")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    lisa = person(jane)
    his = new_account(bart, name="Bart's 529", type="529")
    saved(plan529(bart, his["id"], beneficiaryId=lisa["id"]))
    given_in_march(bart, his["id"])
    assert share(bart, "account", his["id"], users={jane_id: "read"}).status_code == 200
    assert [f["given"] for f in bart.get("/ui/api/gifts/spending?year=2026").json()["flagged"]] == [
        "20000.00"
    ]
    assert jane.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []
    mine = new_account(jane, name="Jane's 529", type="529")
    saved(plan529(jane, mine["id"], beneficiaryId=lisa["id"]))
    given_in_march(jane, mine["id"])
    with server.db.read(unscoped="test: as the tax panels read it") as s:
        assert [amt for _, amt, _ in gifts.spending(s, jane_id, 2026).flagged] == [20000]
    saved(remove(jane, "Acct", jane.get(f"/ui/api/accounts/{mine['id']}").json()))
    assert jane.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []
    with server.db.read(unscoped="test: as the tax panels read it") as s:
        assert gifts.spending(s, jane_id, 2026).flagged == []


# Interim: pins today's plan rule (one plan per person and user; a gift's plan and owner
# inferred from the plans shared), which the gift-plan redesign replaces (See GH #753).
def test_a_gifts_occasion_is_one_of_its_owners_dates_for_its_people(server, jane):
    """S7.8.1: a gift's occasion is a date of its owner's plans for the people it is for: a
    key naming another person's occasion, or another user's plan's for the same person
    (shared with the owner), reads as an occasion, not by that one's name; the owner's own
    is read by its name, for whoever reads the gift."""
    make_user(server, "bart", sex="male")
    bart = sign_in(server, "bart")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    lisa = person(jane, occasions=[{"kind": "custom", "name": "Recital", "month": 5, "day": 2}])
    show = {"kind": "custom", "name": "Show", "month": 6, "day": 3}
    bob = person(jane, name="Bob Lee", sex="male", occasions=[show])
    bday = {"kind": "custom", "name": "Bart's day", "month": 7, "day": 4}
    his = make(bart, "GfPln", personId=lisa["id"], occasions=[bday])
    assert his.status_code == 200, his.text
    his = his.json()
    assert share(bart, "gift-plan", his["id"], users={jane_id: "read"}).status_code == 200
    [recital], [show], [barts] = (
        [o["id"] for o in x["occasions"]] for x in (lisa["plan"], bob["plan"], his)
    )
    gift(bart, people=[lisa["id"]], description="His", occasion=f"occasion:{barts}",
         occasionYear=2026)  # fmt: skip
    for desc, key in (("Hers", recital), ("Bob's", show), ("Bart's", barts)):
        gift(jane, people=[lisa["id"]], description=desc, occasion=f"occasion:{key}",
             occasionYear=2026)  # fmt: skip
    got = {g["description"]: g["occasionLabel"] for g in jane.get("/ui/api/gifts").json()["items"]}
    assert got == {
        "His": "Bart's day",
        "Hers": "Recital",
        "Bob's": "An occasion",
        "Bart's": "An occasion",
    }


def test_a_shared_plans_gift_counts_in_its_purchases_year_for_every_reader(server, jane):
    """S7.8.4, S7.8.5, S11.3.1: a plan is shared with its gifts, and a gift counts in the same
    year for each who reads it: one with no occasion in its purchase's year, which the gift
    shows its reader even when the account it was paid from isn't shared with them (named
    *an account not shared*), in the year's spending and in the plan's this year (GH #733)."""
    make_user(server, "bart", sex="male")
    bart = sign_in(server, "bart")
    bart_id = bart.get("/ui/api/session").json()["user"]["id"]
    lisa = person(jane)
    assert share(jane, "gift-plan", lisa["plan"]["id"], users={bart_id: "read"}).status_code == 200
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2026-04-02", payee="Michaels")
    gift(jane, people=[lisa["id"]], status="bought", cost="35", transactionId=t["id"])
    [seen] = bart.get("/ui/api/gifts").json()["items"]
    assert (seen["paid"]["accountName"], seen["paid"]["date"]) == (
        "an account not shared",
        "2026-04-02",
    )
    got = {}
    for who, c in (("jane", jane), ("bart", bart)):
        sp = c.get("/ui/api/gifts/spending?year=2026").json()
        got[who] = (sp["byYear"], sp["byPerson"][0]["spent"])
    counted = ([{"label": "2026", "amount": "35.00"}], "35.00")
    assert got == {"jane": counted, "bart": counted}
    for c in (jane, bart):
        assert [r["spent"] for r in c.get("/ui/api/gift-plans").json()["items"]] == ["35.00"]


def test_a_remote_user_offered_as_a_person_names_their_server(server, jane):
    """S10.3.3.1, S10.10.1: a linked server's user offered as one who may be a person here
    shows under its server's name, or its link address when the server sent none."""
    from sqlalchemy import select

    from moolakata import ids
    from moolakata.links.manage import apply_directory
    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import User

    sam = person(jane, name="Sam Lee", sex="male")
    servers = {
        "r-named": ("https://doe.example", {"household": {"serverName": "doe-parents"}}),
        "r-bare": ("https://roe.example", {}),
    }
    users = {}
    with server.db.tx(unscoped="test: two linked servers' users") as s:
        for rid, (address, directory) in servers.items():
            link = Link(id=ids.new_id("Link"), state="active", role="inviter", address=address)
            s.add(link)
            s.flush()
            sam_there = {"id": rid, "username": "sam", "displayName": "Sam Lee", "sex": "male"}
            apply_directory(s, link, {**directory, "users": [sam_there]})
            users[rid] = (
                s.scalars(select(User).where(User.linkId == link.id, User.remoteId == rid)).one().id
            )
    row = jane.get(f"/ui/api/persons/{sam['id']}").json()
    assert sorted(row["sameAs"], key=lambda r: r["server"]) == [
        {"id": users["r-named"], "name": "Sam Lee", "server": "doe-parents"},
        {"id": users["r-bare"], "name": "Sam Lee", "server": "https://roe.example"},
    ]


@pytest.mark.parametrize("reverse", [False, True], ids=["as-stored", "reversed"])
def test_deleting_a_person_goes_on_past_a_gift_that_stays_in_any_row_order(server, jane, reverse):
    """S7.8.6: a gift that stays with a deleted person (one given) never stops an idea for
    them alone from going, whichever order the database gives their gifts in: SQLite's
    `reverse_unordered_selects` turns that order round, and the rule holds both ways."""
    from sqlalchemy import event

    from moolakata.store.entities.education import Gift

    sam = person(jane, name="Sam Lee", sex="male")
    book = gift(jane, people=[sam["id"]], description="Book", status="given", cost="20")
    kite = gift(jane, people=[sam["id"]], description="Kite", status="idea")
    sam_now = jane.get(f"/ui/api/persons/{sam['id']}").json()

    def order(conn):
        conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {'ON' if reverse else 'OFF'}")

    # For the delete alone; what follows reads by id, in no order.
    event.listen(server.db.engine, "begin", order)
    try:
        r = remove(jane, "Persn", sam_now)
    finally:
        event.remove(server.db.engine, "begin", order)
    assert r.status_code == 200, r.text
    with server.db.read(unscoped="test: the gifts' rows") as s:
        gone = {g["description"]: s.get(Gift, g["id"]).deleted for g in (book, kite)}
    assert gone == {"Book": False, "Kite": True}


def test_deleting_a_person_deletes_every_users_ideas_for_them_alone(server, jane):
    """S7.8.6: ideas and planned gifts for a deleted person alone go with them, and a shared
    idea loses only them, whoever's they are, as the person's gift plans do (S7.8.6, every
    plan for them): John's, which Jane, who deletes Sam, can't see (GH #738)."""
    from sqlalchemy import select
    from test_people import add as add_person

    from moolakata.store.entities.education import Gift, GiftPerson, Person

    make_user(server, "john", sex="male")
    john = sign_in(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    sam = person(jane, name="Sam Lee", sex="male")
    ann = add_person(john, "Ann Roe")
    kite = gift(john, people=[sam["id"]], description="Kite", status="idea")
    drum = gift(john, people=[sam["id"]], description="Drum", status="planned")
    puzzle = gift(john, people=[sam["id"], ann["id"]], description="Puzzle", status="idea")
    r = remove(jane, "Persn", jane.get(f"/ui/api/persons/{sam['id']}").json())
    assert r.status_code == 200, r.text

    def stamp(x):
        return (x.deletedAt, x.deletedById)

    with server.db.read(unscoped="test: John's rows") as s:
        at = s.get(Person, sam["id"]).deletedAt
        place = s.scalars(
            select(GiftPerson).where(
                GiftPerson.giftId == puzzle["id"], GiftPerson.personId == sam["id"]
            )
        ).one()
        got = {
            "Kite": stamp(s.get(Gift, kite["id"])),
            "Drum": stamp(s.get(Gift, drum["id"])),
            "Puzzle": stamp(s.get(Gift, puzzle["id"])),
            "Puzzle's Sam": stamp(place),
        }
        assert [s.get(Gift, g["id"]).version for g in (kite, drum, puzzle)] == [2, 2, 1]
    assert got == {
        "Kite": (at, jane_id),
        "Drum": (at, jane_id),
        "Puzzle": (None, None),
        "Puzzle's Sam": (at, jane_id),
    }


def test_a_plans_row_counts_this_years_spending_shared_out_and_names_the_last_gift_given(jane):
    """S7.7.1, S7.8.4: each plan's row on the Gifts screen with its own fields, what was bought
    or given for its person this year (Oct 11, 2026), a gift for several shared out equally
    and one paid by a purchase counted in its purchase's year, and the latest gift given to
    them with its year; ideas and planned gifts count for neither, nor do bought ones for the
    last gift given."""
    lisa = person(jane, giftBudget="300", notes="Size M, likes horses")
    ann = person(jane, name="Ann Roe")
    sam = person(jane, name="Sam Lee", sex="male")
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2026-04-02", payee="Toy shop")

    made = iter(range(1, 10))

    def later(**kw):
        # Ids are made from the clock (schema.md §2): a second apart, the gifts' ids, and so
        # the order the database reads them in, follow the order they were made.
        clock.fix(T0 + dt.timedelta(seconds=next(made)))
        gift(jane, **kw)

    def given(description, year, cost):
        later(people=[lisa["id"]], description=description, status="given", cost=cost,
              occasion="birthday", occasionYear=year)  # fmt: skip

    # An idea first and another last, the latest gift given between gifts of other years:
    # whichever way round they are read, each is passed over or weighed by its year.
    later(people=[lisa["id"]], description="Kite", status="idea")
    given("Scarf", 2024, "10")
    given("Book", 2026, "20")
    given("Mug", 2025, "15")
    later(people=[lisa["id"], ann["id"]], description="Puzzle", status="bought", cost="35",
          transactionId=t["id"])  # fmt: skip
    later(people=[lisa["id"]], description="Robot", status="planned", cost="40")
    keys = ("personId", "giftBudget", "notes", "leadDays", "spent", "lastGift", "ownerName")
    rows = {
        r["personName"]: {k: r[k] for k in keys}
        for r in jane.get("/ui/api/gift-plans").json()["items"]
    }
    row = {"giftBudget": None, "notes": None, "leadDays": 14, "ownerName": "Jane"}
    assert rows == {
        "Lisa Doe": {
            **row,
            "personId": lisa["id"],
            "giftBudget": "300.00",
            "notes": "Size M, likes horses",
            "spent": "37.50",
            "lastGift": "Book, 2026",
        },
        "Ann Roe": {**row, "personId": ann["id"], "spent": "17.50", "lastGift": None},
        "Sam Lee": {**row, "personId": sam["id"], "spent": "0.00", "lastGift": None},
    }


def test_a_gift_given_with_no_year_is_named_without_one(jane):
    """S7.8.4: a gift given with no occasion and no purchase has no year: the last gift given
    names it alone, never a year 0 it wasn't given in (GH #743); one given in a year, made
    before it or after, is the later."""
    lisa = person(jane)
    ann = person(jane, name="Ann Roe")
    gift(jane, people=[lisa["id"]], description="Book", status="given")
    gift(jane, people=[ann["id"]], description="Scarf", status="given", occasion="birthday",
         occasionYear=2025)  # fmt: skip
    gift(jane, people=[ann["id"]], description="Book", status="given")
    gift(jane, people=[ann["id"]], description="Mug", status="given", occasion="birthday",
         occasionYear=2024)  # fmt: skip
    rows = {r["personName"]: r["lastGift"] for r in jane.get("/ui/api/gift-plans").json()["items"]}
    assert rows == {"Lisa Doe": "Book", "Ann Roe": "Scarf, 2025"}


@pytest.mark.parametrize("kind", ["anniversary", "custom"])
def test_an_occasions_day_is_one_its_month_has(jane, kind):
    """R3.11, S7.7.1: an anniversary's or custom occasion's day is one its month has, 29
    February among them: a day past the month's last (31 April) is refused at Save, at the
    day, never read as another day (GH #739)."""
    name = {"custom": {"name": "Graduation"}}.get(kind, {})
    for month, day in ((2, 29), (4, 30)):
        r = make(jane, "GfPln", name=f"Ann {month}", sex="female", occasions=[
            {"kind": kind, "month": month, "day": day, **name}])  # fmt: skip
        assert r.status_code == 200, r.text
    r = make(jane, "GfPln", name="Ann Roe", sex="female", occasions=[
        {"kind": kind, "month": 4, "day": 31, **name}])  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("day", "day-invalid", "A day its month has.")
    ]


def test_a_gift_reads_whole_with_the_purchase_it_links_and_none_once_deleted(jane):
    """S7.8.1: a gift as the Gifts screen lists it, every field its own: what paid for it is
    the purchase it links, not another of its account's, and none once that is deleted; its
    receipt with what its owner may do with it and with its link, and its tags (S9.3, S9.6)."""
    lisa = person(jane)
    card = new_account(jane, name="Card", type="credit-card")
    first = add(jane, card["id"], "-12.00", "2026-10-01", payee="Corner shop")
    t = add(jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    # Each gift's purchase is a different one of the card's, so whichever the card's are read
    # in, one of them isn't the first.
    gift(jane, people=[lisa["id"]], description="Card", status="bought", cost="12",
         transactionId=first["id"])  # fmt: skip
    g = gift(jane, people=[lisa["id"]], occasion="birthday", occasionYear=2026,
             description="Paint set", status="bought", cost="35", transactionId=t["id"],
             store="Michaels", link="https://shop.example.com/paints", notes="Wrap it")  # fmt: skip
    up = jane.post(
        "/ui/api/receipts", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    saved(change(jane, "Gift", g, receiptIds={"add": [up["id"]], "remove": []}))
    tid = tag(jane, "birthdays")
    saved(edit(jane, "Rcpt", f"/ui/api/receipts/{up['id']}", tagIds=[tid]))

    def read():
        items = jane.get("/ui/api/gifts").json()["items"]
        return {x["description"]: x for x in items}

    gifts = read()
    [doc] = gifts["Paint set"].pop("documents")
    whole = {"mine": True, "writable": True, "deletable": True, "shareable": False,
             "configurable": False}  # fmt: skip
    assert gifts["Paint set"] == {
        "id": g["id"],
        "people": [{"id": lisa["id"], "name": "Lisa Doe", "deleted": False}],
        "occasion": "birthday",
        "occasionLabel": "Birthday",
        "occasionYear": 2026,
        "description": "Paint set",
        "status": "bought",
        "cost": "35.00",
        "paid": {
            "transactionId": t["id"],
            "date": "2026-10-09",
            "amount": "-35.00",
            "payee": "Michaels",
            "accountName": "Card",
        },
        "store": "Michaels",
        "link": "https://shop.example.com/paints",
        "notes": "Wrap it",
        "cash": False,
        "thankYou": False,
        "access": whole,
        "version": 1,
    }
    # The receipt as its owner holds it, its link to the gift with what she may do with that,
    # and her tag on it.
    [ln] = doc["links"]
    assert (doc["id"], doc["access"], doc["tags"], doc["tagIds"]) == (
        up["id"], whole, ["birthdays"], [tid])  # fmt: skip
    assert (ln["kind"], ln["itemId"], ln["access"]) == ("gift", g["id"], {**whole, "mine": False})
    assert gifts["Card"]["paid"]["transactionId"] == first["id"]

    txn = next(
        x
        for x in jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
        if x["id"] == t["id"]
    )
    saved(remove(jane, "Txn", txn))
    assert read()["Paint set"]["paid"] is None


def test_gifts_are_listed_by_status_then_the_latest_year_first_and_filtered_whole(jane):
    """The Gifts screen's list: by status in its order (S7.8.1), within one the latest year
    first, a gift with no occasion first of all, then by description; a status or a person
    picked lists every gift that has it, wherever it is read."""
    lisa = person(jane)
    sam = person(jane, name="Sam Lee", sex="male")
    made = iter(range(1, 20))

    def later(who, description, status="planned", year=None):
        # Ids are made from the clock (schema.md §2): a second apart, the gifts' ids, and so
        # the order the database reads them in, follow the order they were made.
        clock.fix(T0 + dt.timedelta(seconds=next(made)))
        on = {"occasion": "birthday", "occasionYear": year} if year else {}
        gift(jane, people=[who["id"]], description=description, status=status, **on)

    # A gift not picked is read first and last, so whichever way round they are read, a
    # filter passes over it and goes on.
    later(sam, "Easel", "idea", 2024)
    later(lisa, "Apron", year=2025)
    later(lisa, "Bell", year=2026)
    later(sam, "Drum", year=2026)
    later(lisa, "Cards")
    later(sam, "Flute", "idea")

    def listed(**params):
        items = jane.get("/ui/api/gifts", params=params).json()["items"]
        return [g["description"] for g in items]

    assert listed() == ["Flute", "Easel", "Cards", "Bell", "Drum", "Apron"]
    assert listed(status="planned") == ["Cards", "Bell", "Drum", "Apron"]
    assert listed(person=lisa["id"]) == ["Cards", "Bell", "Apron"]


# Interim: pins today's plan rule (one plan per person and user; a gift's plan and owner
# inferred from the plans shared), which the gift-plan redesign replaces (See GH #753).
def test_a_new_gift_goes_in_the_callers_plan_or_the_one_shared_to_change_for_all_its_people(
    server, jane
):
    """S7.8.5: a gift John adds is his, unless every person it is for he plans only through
    one other user's plan shared with him to change: then it goes in that plan, its owner's.
    His own plan for a person comes first, and a plan shared with him to read, or a person
    with no plan, keeps the gift his."""
    from moolakata.store.entities.education import Gift

    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    lisa, kim = person(jane), person(jane, name="Kim Doe")
    ann = person(jane, name="Ann Roe")
    r = make(jane, "Persn", name="Max Smith", sex="male")
    assert r.status_code == 200, r.text
    max_ = r.json()
    for who, perm in ((lisa, "write"), (kim, "read"), (ann, "write")):
        r = share(jane, "gift-plan", who["plan"]["id"], users={john_id: perm})
        assert r.status_code == 200, r.text
    r = make(john, "GfPln", personId=ann["id"])
    assert r.status_code == 200, r.text

    def owner(*who):
        g = gift(john, people=[w["id"] for w in who])
        with server.db.read(unscoped="test: whose plan a gift went in") as s:
            return s.get(Gift, g["id"]).ownerId

    assert owner(lisa) == jane_id, "though he has a plan of his own for another"
    assert owner(ann) == john_id, "his own plan first"
    assert owner(kim) == john_id, "a plan shared to read"
    assert owner(max_) == john_id, "no plan"
    assert owner(kim, lisa) == john_id, "not one plan to change for all"


def test_a_gifts_cost_is_zero_or_more(jane):
    """S7.8.1: a gift that cost nothing has a cost of 0; below that is refused."""
    lisa = person(jane)
    assert gift(jane, people=[lisa["id"]], status="given", cost="0")["cost"] == "0.00"
    r = make(jane, "Gift", people=[lisa["id"]], description="Mug", cost="-0.01")
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("cost", "amount-invalid", "Zero or more.")
    ]


def test_a_gift_refused_at_several_fields_names_each_and_carries_the_firsts_code_and_words():
    """Each field refused at once, in the form's order; the refusal itself is the first's."""
    from moolakata.errors import Problem
    from moolakata.ui.gifts import GiftIn, _check_gift

    body = GiftIn(people=[], description="  ", status="lost", cost="-1", occasion="birthday",
                  link="nope")  # fmt: skip
    with pytest.raises(Problem) as e:
        _check_gift(None, None, body)
    p = e.value
    assert (p.status, p.code, p.detail) == (422, "description-missing", "What it is.")
    assert [(x.field, x.code, x.message) for x in p.errors] == [
        ("description", "description-missing", "What it is."),
        ("status", "status-invalid", "Idea, planned, bought, given, received."),
        ("people", "people-missing", "Who it is for."),
        ("cost", "amount-invalid", "Zero or more."),
        ("occasionYear", "year-missing", "The year of the occasion."),
        ("link", "link-invalid", "A web address starting with https:// or http://."),
    ]


def test_a_purchase_is_linked_with_write_on_its_account_and_unlinked_freely(server, jane):
    """S7.8.4: linking a purchase may put it under Gifts, so it takes write on its account;
    read is refused. Taking the link away again asks nothing of the account."""
    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    assert share(jane, "account", card["id"], users={john_id: "read"}).status_code == 200
    ann = person(john, name="Ann Roe")
    r = make(john, "Gift", people=[ann["id"]], description="Paints", transactionId=t["id"])
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (None, "share-read-only", "You can read this account but not change it.")
    ]
    assert share(jane, "account", card["id"], users={john_id: "write"}).status_code == 200
    g = gift(john, people=[ann["id"]], description="Paints", transactionId=t["id"])
    assert g["paid"]["transactionId"] == t["id"]
    assert share(jane, "account", card["id"], users={john_id: "read"}).status_code == 200
    g = saved(change(john, "Gift", g, transactionId=None))
    assert g["paid"] is None


def test_a_gift_has_a_year_only_with_an_occasion_and_a_thank_you_only_once_received(jane):
    """S7.8.1, R3.11 (GH #755): a year sent with no occasion, or a thank-you with any status
    but received (S7.8.3), is refused at it, never taken and dropped; a store is kept trimmed
    and a blank store or note is none."""
    lisa = person(jane)

    def kept(**kw):
        g = gift(jane, people=[lisa["id"]], **kw)
        return {k: g[k] for k in ("occasion", "occasionYear", "store", "notes", "thankYou")}

    none = {"occasion": None, "occasionYear": None, "store": None, "notes": None,
            "thankYou": False}  # fmt: skip
    r = make(jane, "Gift", people=[lisa["id"]], description="Kite", occasionYear=2026,
             status="given", thankYou=True)  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("occasionYear", "not-of-kind", "A year comes with an occasion."),
        ("thankYou", "not-of-kind", "Only a gift received has a thank-you."),
    ]
    assert kept(store="  Michaels ", notes="") == {**none, "store": "Michaels"}
    assert kept(store="   ", notes="Wrap it", status="given") == {**none, "notes": "Wrap it"}
    assert kept(status="received") == none
    assert kept(status="received", thankYou=True) == {**none, "thankYou": True}


def test_a_person_left_out_of_a_gift_goes_at_the_saves_instant_and_keeps_it(
    server, jane, monkeypatch
):
    """S7.8.1, schema.md §4.1: a person left out of a gift is marked deleted by whoever saved,
    at the one instant of the save the person added in it is linked at; a later save keeps
    that when and who; named again, they are back."""
    from sqlalchemy import select

    from moolakata.store.entities.education import GiftPerson

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    lisa, sam = person(jane), person(jane, name="Sam Lee", sex="male")
    ann = person(jane, name="Ann Roe")
    g = gift(jane, people=[lisa["id"], sam["id"]])
    # A clock a microsecond on at each reading: one instant for the save's people is the
    # code's choice, not a frozen clock's.
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    g = saved(change(jane, "Gift", g, people=[lisa["id"], ann["id"]]))
    monkeypatch.setattr(clock, "now", lambda: T0 + dt.timedelta(hours=2))
    g = saved(change(jane, "Gift", g, description="Chess set"))

    def places():
        with server.db.read(unscoped="test: a gift's people, gone or not") as s:
            rows = s.scalars(select(GiftPerson).where(GiftPerson.giftId == g["id"]))
            return {x.personId: (x.createdAt, x.deletedAt, x.deletedById) for x in rows}

    at = places()[ann["id"]][0]
    assert at > T0
    assert places() == {
        lisa["id"]: (T0, None, None),
        sam["id"]: (T0, at, jane_id),
        ann["id"]: (at, None, None),
    }
    saved(change(jane, "Gift", g, people=[lisa["id"], ann["id"], sam["id"]]))
    assert places()[sam["id"]] == (T0, None, None)


def test_a_purchase_newly_linked_to_a_gift_is_recorded_once_about_its_account(server, jane):
    """S7.8.4, S10.8: linking a purchase to a gift is an entry about the purchase's account,
    made by whoever linked it and owned by the account's owner, so both see it; saving the gift
    again with the same purchase, or taking the purchase away, records nothing more."""
    from sqlalchemy import func, select

    from moolakata.store.entities.core import Activity

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    assert share(jane, "account", card["id"], users={john_id: "write"}).status_code == 200
    ann = person(john, name="Ann Roe")
    g = gift(john, people=[ann["id"]], description="Paints", transactionId=t["id"])
    g = saved(change(john, "Gift", g, description="Oil paints"))
    saved(change(john, "Gift", g, transactionId=None))
    with server.db.read(unscoped="test: the entries a link made") as s:
        # Read by its words in any case, so an entry under another kind is still found.
        linked = func.lower(Activity.kind).contains("purchase-linked")
        rows = s.scalars(select(Activity).where(linked)).all()
        got = [(a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId) for a in rows]
    assert got == [("gift.purchase-linked", john_id, "account", card["id"], jane_id)]
    for c in (jane, john):
        items = c.get("/ui/api/activity", params={"account": card["id"]}).json()["items"]
        assert [x["text"] for x in items if x["actorId"] == john_id] == [
            "John linked a purchase in Card to a gift"
        ]


def test_a_gift_plans_lead_is_0_to_120_days_its_budgets_zero_or_more_and_a_blank_note_none(jane):
    """S7.7: a plan's reminder runs 0 to 120 days ahead, 0 being the day itself; each budget
    is zero or more, each refused at its own field; a note is kept, a blank one is none."""
    lisa = person(jane, leadDays=0, notes="Likes blue", giftBudget="0")
    plan = lisa["plan"]
    assert (plan["leadDays"], plan["notes"], plan["giftBudget"]) == (0, "Likes blue", "0.00")
    plan = saved(change(jane, "GfPln", plan, notes=""))
    assert plan["notes"] is None
    r = change(jane, "GfPln", plan, giftBudget="-1", birthdayBudget="-0.01",
               weddingBudget="-5", leadDays=121)  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("giftBudget", "amount-invalid", "Zero or more."),
        ("birthdayBudget", "amount-invalid", "Zero or more."),
        ("weddingBudget", "amount-invalid", "Zero or more."),
        ("leadDays", "lead-invalid", "0 to 120 days."),
    ]


def test_a_gift_plan_refused_at_several_fields_carries_the_firsts_code_and_words():
    """Each field refused at once, in the form's order; the refusal itself is the first's."""
    from edits import new_id

    from moolakata.errors import Problem
    from moolakata.ui.gifts import PlanRecord, _plan_values

    body = PlanRecord(personId=new_id("Persn"), weddingBudget="-1", leadDays=-1)
    with pytest.raises(Problem) as e:
        _plan_values(body)
    p = e.value
    assert (p.status, p.code, p.detail) == (422, "amount-invalid", "Zero or more.")
    assert [(x.field, x.code, x.message) for x in p.errors] == [
        ("weddingBudget", "amount-invalid", "Zero or more."),
        ("leadDays", "lead-invalid", "0 to 120 days."),
    ]


def test_a_gift_plan_is_deleted_by_its_owner_alone_and_a_new_one_made_after(server, jane):
    """S7.7, S10.3: a plan shared to change is never deleted by whom it is shared with; its
    owner deletes it, marked as deleted by her, and may then make a new plan for the person."""
    from moolakata.store.entities.education import GiftPlan

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    lisa = person(jane)
    plan = lisa["plan"]
    assert share(jane, "gift-plan", plan["id"], users={john_id: "write"}).status_code == 200
    r = remove(john, "GfPln", john.get(f"/ui/api/gift-plans/{plan['id']}").json(), confirm=True)
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(None, "owner-only")]
    plan = jane.get(f"/ui/api/gift-plans/{plan['id']}").json()
    assert remove(jane, "GfPln", plan, confirm=True).status_code == 200
    with server.db.read(unscoped="test: who deleted a plan") as s:
        gp = s.get(GiftPlan, plan["id"])
        assert (gp.deletedAt, gp.deletedById) == (T0, jane_id)
    again = make(jane, "GfPln", personId=lisa["id"])
    assert again.status_code == 200, again.text
    assert again.json()["id"] != plan["id"]


def test_a_gift_plan_shared_to_change_is_refused_deletion_as_its_owners(server, jane):
    """S7.7, S10.3: whom a plan is shared with to change is refused its deletion in words
    saying it is its owner's to delete, never that it is shared with them to read (GH #724)."""
    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    plan = person(jane)["plan"]
    assert share(jane, "gift-plan", plan["id"], users={john_id: "write"}).status_code == 200
    r = remove(john, "GfPln", john.get(f"/ui/api/gift-plans/{plan['id']}").json(), confirm=True)
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (None, "owner-only", "Only the gift plan's owner can delete it.")
    ]


def test_a_new_gift_is_an_entry_of_whoever_saved_it_and_keeps_its_receipts_linked_by_them(
    server, jane
):
    """S7.8, S9.6, S10.8: a gift made is one Activity entry, made and owned by whoever saved it
    ("Jane saved a gift"); a receipt kept with it in that first save is linked to the gift,
    by them, and read back with it."""
    from sqlalchemy import func, select

    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.receipts import ReceiptLink

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    lisa = person(jane)
    up = jane.post(
        "/ui/api/receipts", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    g = gift(jane, people=[lisa["id"]], status="given", cost="40.00", receiptIds=[up["id"]])
    assert [d["id"] for d in g["documents"]] == [up["id"]]
    [link] = jane.get(f"/ui/api/receipts/{up['id']}").json()["links"]
    assert (link["kind"], link["label"]) == ("gift", "The gift Watercolour set")
    with server.db.read(unscoped="test: the entries and links a new gift made") as s:
        # Read by their words in any case, so one under another kind is still found.
        rows = s.scalars(select(Activity).where(func.lower(Activity.kind).contains("gift.saved")))
        got = [(a.kind, a.actorId, a.ownerId) for a in rows]
        links = [(x.kind, x.itemId, x.linkedById) for x in s.scalars(select(ReceiptLink))]
    assert got == [("gift.saved", jane_id, jane_id)]
    assert links == [("gift", g["id"], jane_id)]
    items = jane.get("/ui/api/activity").json()["items"]
    assert [x["text"] for x in items if "gift" in x["text"]] == ["Jane saved a gift"]


def test_a_purchase_linked_when_a_gift_is_changed_is_categorised_recorded_and_kept_on_read(
    server, jane
):
    """S7.8.4, S10.8: a purchase linked to a gift already made goes under Gifts and is one
    entry about its account, by whoever linked it; a later change keeping that purchase asks
    nothing more of its account (read is enough) and records nothing more."""
    from sqlalchemy import func, select

    from moolakata.store.entities.core import Activity

    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    john_id = make_user(server, "john", sex="male").id
    john = sign_in(server, "john")
    card = new_account(jane, name="Card", type="credit-card")
    t = add(jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    assert share(jane, "account", card["id"], users={john_id: "write"}).status_code == 200
    ann = person(john, name="Ann Roe")
    g = gift(john, people=[ann["id"]], description="Paints")
    g = saved(change(john, "Gift", g, transactionId=t["id"]))
    assert g["paid"]["transactionId"] == t["id"]
    items = jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    cats = {c["id"]: c["name"] for c in jane.get("/ui/api/categories").json()["items"]}
    assert [cats.get(x["categoryId"]) for x in items if x["id"] == t["id"]] == ["Gifts"]
    assert share(jane, "account", card["id"], users={john_id: "read"}).status_code == 200
    g = saved(change(john, "Gift", g, description="Oil paints"))
    assert (g["description"], g["paid"]["transactionId"]) == ("Oil paints", t["id"])
    with server.db.read(unscoped="test: the entries a link made") as s:
        linked = func.lower(Activity.kind).contains("purchase-linked")
        rows = s.scalars(select(Activity).where(linked)).all()
        got = [(a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId) for a in rows]
    assert got == [("gift.purchase-linked", john_id, "account", card["id"], jane_id)]
