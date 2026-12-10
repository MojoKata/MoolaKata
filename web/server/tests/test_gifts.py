"""Gifts (requirements S7.8): a gift within a plan or direct, put into a plan or taken out of
one only by whoever may, ideas and their year, gifts received and their receivers, who sees
what (never a receiver), a gift's purchase and receipts, spending, the gift-tax flag, and what
deleting a person leaves (S7.8.6). The holidays' dates (S7.7.2)."""

import datetime as dt

import pytest
from conftest import make_user, sign_in
from edits import change, detach, make, plan529, remove, saved
from test_accounts import add, new_account
from test_gift_plan_save import T0, doe, frozen, gift, gifts_of, person, plan, plans, read, refused

from moolakata import clock
from moolakata.gifts import holidays

__all__ = ["doe", "frozen"]  # the fixtures, used by name


def test_holiday_dates_by_rule_and_table():
    assert holidays.date_of("christmas", 2026) == dt.date(2026, 12, 25)
    assert holidays.date_of("mothers-day", 2026) == dt.date(2026, 5, 10)
    assert holidays.date_of("thanksgiving", 2026) == dt.date(2026, 11, 26)
    assert holidays.date_of("fathers-day", 2027) == dt.date(2027, 6, 20)
    assert holidays.date_of("diwali", 2026) == dt.date(2026, 11, 8)
    assert holidays.date_of("diwali", 2040) is None


def test_the_nth_weekday_of_a_month_counts_from_one_and_minus_one_is_the_last():
    """A rule-based holiday's day (S7.7.2): the first Monday of September 2026 is the 7th
    (the month starts on a Tuesday), and the last Monday of May the 25th."""
    assert holidays._nth(2026, 9, 0, 1) == dt.date(2026, 9, 7)
    assert holidays._nth(2026, 9, 0, 2) == dt.date(2026, 9, 14)
    assert holidays._nth(2026, 5, 0, -1) == dt.date(2026, 5, 25)


# ---- A gift's fields (S7.8.1-3) ----


@pytest.mark.parametrize(
    ("fields", "errors"),
    [
        ({"description": " "}, [("description", "description-missing")]),
        ({"status": "lost"}, [("status", "status-invalid")]),
        ({"people": []}, [("people", "people-missing")]),
        ({"cost": "-1"}, [("cost", "amount-invalid")]),
        ({"occasionYear": 2026}, [("occasionYear", "not-of-kind")]),  # an idea has none
        ({"status": "planned"}, [("occasionYear", "year-missing")]),
        ({"status": "given", "occasionYear": 1899}, [("occasionYear", "year-invalid")]),
        ({"status": "given", "occasionYear": 2127}, [("occasionYear", "year-invalid")]),
        ({"thankYou": True}, [("thankYou", "not-of-kind")]),
        ({"receivers": ["me"]}, [("receivers", "not-of-kind")]),
        ({"occasion": "festivus"}, [("occasion", "occasion-invalid")]),
        ({"occasion": "holiday:festivus"}, [("occasion", "occasion-invalid")]),
        ({"occasion": "custom"}, [("occasion", "occasion-invalid")]),
        ({"occasion": "custom", "occasionName": "x" * 61}, [("occasion", "occasion-invalid")]),
        ({"occasion": "birthday", "occasionName": "Party"}, [("occasionName", "not-of-kind")]),
    ],
)
def test_a_direct_gifts_fields_are_refused_at_each(doe, fields, errors):
    if fields.get("receivers") == ["me"]:
        fields["receivers"] = [doe.jane_id]
    r = make(doe.jane, "Gift", **{"description": "Kite", "people": [doe.lisa], **fields})
    assert refused(r) == errors


def test_a_gifts_year_runs_from_1900_to_a_hundred_years_on(doe):
    for y in (1900, 2126):
        gift(doe.jane, people=[doe.lisa], status="given", occasionYear=y)


@pytest.mark.parametrize(
    ("occasion", "name", "label"),
    [
        (None, None, "No occasion"),
        ("birthday", None, "Birthday"),
        ("wedding", None, "Wedding anniversary"),
        ("holiday:diwali", None, "Diwali"),
        ("custom", " Recital ", "Recital"),
    ],
)
def test_a_direct_gift_has_any_occasion_or_none(doe, occasion, name, label):
    g = gift(doe.jane, people=[doe.lisa], occasion=occasion, occasionName=name)
    assert (g["planId"], g["planTitle"], g["occasionLabel"]) == (None, None, label)
    assert g["occasionName"] == (name.strip() if name else None)


LONG = "https://shop.example.com/" + "a" * (2000 - 25)


@pytest.mark.parametrize(
    ("link", "kept", "error"),
    [
        (None, None, None),
        ("   ", None, None),
        (" https://shop.example.com/item?id=1 ", "https://shop.example.com/item?id=1", None),
        ("http://shop.lan/x", "http://shop.lan/x", None),
        (LONG, LONG, None),
        (LONG + "a", None, "At most 2,000 characters."),
        ("shop.example.com/item", None, "A web address starting with https:// or http://."),
        ("javascript:alert(1)", None, "A web address starting with https:// or http://."),
    ],
)
def test_a_gifts_link_is_a_web_address(doe, link, kept, error):
    """S7.8.1: http or https and a host, up to 2,000 characters; blank is no link."""
    r = make(doe.jane, "Gift", description="Scarf", people=[doe.lisa], link=link)
    if error:
        assert [(e["field"], e["message"]) for e in r.json()["errors"]] == [("link", error)]
    else:
        assert r.status_code == 200, r.text
        assert r.json()["link"] == kept


def test_choosing_a_year_for_an_idea_plans_it(doe):
    """S7.8.2: an idea has no year; given one, it is planned."""
    g = gift(doe.jane, people=[doe.lisa])
    assert (g["status"], g["occasionYear"]) == ("idea", None)
    g = saved(change(doe.jane, "Gift", g, status="planned", occasionYear=2026))
    assert (g["status"], g["occasionYear"]) == ("planned", 2026)
    r = change(doe.jane, "Gift", g, status="idea")
    assert refused(r) == [("occasionYear", "not-of-kind")]


# ---- Within a plan, or direct (S7.8.1) ----


def test_a_gift_within_a_plan_is_for_its_receivers_alone_and_its_occasion_the_plans(doe):
    p = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas")
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], status="planned", occasionYear=2026)
    assert (g["planTitle"], g["occasionLabel"], g["occasion"]) == (
        "Christmas: Lisa Doe",
        "Christmas",
        None,
    )
    r = make(doe.jane, "Gift", description="X", planId=p["id"], people=[doe.lisa, doe.bart])
    assert refused(r) == [("people", "not-a-receiver")]
    assert r.json()["errors"][0]["message"] == "Bart Doe isn't in this plan's receivers."
    r = make(doe.jane, "Gift", description="X", planId=p["id"], people=[doe.lisa],
             occasion="birthday")  # fmt: skip
    assert refused(r) == [("occasion", "not-of-kind")]
    r = make(doe.jane, "Gift", description="X", planId=p["id"], people=[doe.lisa],
             status="received", occasionYear=2025, receivers=[doe.jane_id])  # fmt: skip
    assert refused(r) == [("status", "received-direct")]


def test_a_gift_is_made_within_a_plan_only_by_one_of_its_givers(doe, server):
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    p = plan(doe.jane, [doe.lisa])
    r = make(dave, "Gift", description="X", planId=p["id"], people=[doe.lisa])
    assert r.status_code == 404, r.text
    gift(doe.john, people=[doe.lisa], description="His")
    p = saved(change(doe.jane, "GfPln", p, givers={"add": [doe.john_id], "remove": []}))
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Ours")
    assert sorted(gifts_of(doe.jane)) == ["Ours"]
    assert sorted(gifts_of(doe.john)) == ["His", "Ours"]


def test_a_direct_gift_is_its_makers_alone(doe):
    gift(doe.jane, people=[doe.lisa], description="Mine")
    assert gifts_of(doe.jane) == ["Mine"] and gifts_of(doe.john) == []


def test_the_maker_puts_a_direct_gift_into_a_plan_they_give_in_and_its_givers_see_it(doe):
    """S7.8.1: put into a plan, its givers see it; never into a plan the maker doesn't give
    in. The server moves no gift on its own: a direct gift for a plan's receiver stays
    direct."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, people=[doe.lisa], description="Kite")
    assert gifts_of(doe.john) == []
    g = saved(change(doe.jane, "Gift", g, planId=p["id"]))
    assert g["planTitle"] == "Lisa Doe's birthday"
    assert gifts_of(doe.john) == ["Kite"]
    hers = plan(doe.john, [doe.bart])
    r = change(doe.jane, "Gift", g, planId=hers["id"])
    assert refused(r) == [("planId", "not-found")]


def test_only_its_maker_takes_a_gift_out_of_its_plan(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    other = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas",
                 givers=[doe.jane_id, doe.john_id])  # fmt: skip
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    seen = next(x for x in doe.john.get("/ui/api/gifts").json()["items"] if x["id"] == g["id"])
    assert (seen["madeBy"], seen["madeByName"]) == (doe.jane_id, "Jane")
    for to in (None, other["id"]):
        r = change(doe.john, "Gift", seen, planId=to)
        assert refused(r) == [("planId", "maker-only")]
        assert r.json()["errors"][0]["message"] == (
            "Only Jane, who made it, takes it out of its plan."
        )
    # A giver who isn't its maker changes the rest.
    seen = saved(change(doe.john, "Gift", seen, description="Red kite"))
    g = saved(change(doe.jane, "Gift", seen, planId=other["id"]))
    assert g["planTitle"] == "Christmas: Lisa Doe"
    g = saved(change(doe.jane, "Gift", g, planId=None))
    assert gifts_of(doe.john) == [] and gifts_of(doe.jane) == ["Red kite"]


def test_a_giver_who_leaves_a_plan_loses_its_gifts_their_own_too_once_asked(doe):
    """S7.8.5: access follows the plan: leaving it, John no longer sees its gifts, his own
    among them; leaving asks first, naming his; one he took out of the plan first stays his,
    a direct gift."""
    from edits import asked

    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Kite")
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Book")
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Hers")
    book = next(
        g for g in doe.john.get("/ui/api/gifts").json()["items"] if g["description"] == "Book"
    )
    saved(change(doe.john, "Gift", book, planId=None))
    leave = {"givers": {"add": [], "remove": [doe.john_id]}}
    r = change(doe.john, "GfPln", read(doe.john, p["id"]), **leave)
    assert asked(r) == ["leave-gifts"]
    assert r.json()["asks"][0]["message"] == (
        "This gift of yours stays with the plan, and you no longer see it: “Kite”. Take it "
        "out of the plan first to keep it."
    )
    assert (
        change(doe.john, "GfPln", read(doe.john, p["id"]), confirm=True, **leave).status_code == 200
    )
    assert plans(doe.john) == [] and gifts_of(doe.john) == ["Book"]
    assert sorted(gifts_of(doe.jane)) == ["Hers", "Kite"]


def test_a_giver_without_gifts_in_a_plan_leaves_it_unasked(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Hers")
    r = change(doe.john, "GfPln", read(doe.john, p["id"]), givers=[doe.jane_id])
    assert r.status_code == 200, r.text


def test_a_giver_deletes_a_gift_in_the_plan_and_its_maker_a_direct_one(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    [g] = doe.john.get("/ui/api/gifts").json()["items"]
    assert g["access"]["deletable"]
    assert remove(doe.john, "Gift", g).status_code == 200
    assert gifts_of(doe.jane) == []


# ---- Receivers never see (S7.8.5) ----


def test_a_gift_for_a_user_is_never_shown_to_them_until_received(doe, server):
    p = plan(doe.jane, [doe.john_p], "holiday", holiday="christmas")
    gift(doe.jane, planId=p["id"], people=[doe.john_p], description="Watch strap",
         status="planned", occasionYear=2026)  # fmt: skip
    gift(doe.jane, people=[doe.john_p], description="Socks")
    assert plans(doe.john) == [] and gifts_of(doe.john) == []
    assert doe.john.get(f"/ui/api/gift-plans/{p['id']}").status_code == 404


def test_a_gift_plan_is_never_shown_to_its_receiver_through_a_group(doe, admin_client):
    """S7.8.5: Family gives in Christmas for John and Lisa; John is in Family, so he holds
    nothing of it nor its gifts, however the group is chosen; Jane does."""
    fam = make(admin_client, "Group", name="Family", memberIds=[doe.jane_id, doe.john_id])
    fam = fam.json()["id"]
    p = plan(doe.jane, [doe.john_p, doe.lisa], "holiday", holiday="christmas",
             givers=[doe.jane_id], giverGroups=[fam])  # fmt: skip
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="For Lisa")
    assert gifts_of(doe.jane) == ["For Lisa"]
    assert plans(doe.john) == [] and gifts_of(doe.john) == []
    assert doe.john.get(f"/ui/api/persons/{doe.lisa}").status_code == 200


def test_a_received_gift_is_seen_by_its_receivers_who_tick_its_thank_you(doe, server):
    """S7.8.3: direct, from people, its receivers the recorder and the users who got it with
    them; each sees it and ticks the thank-you; only the recorder changes the rest or deletes
    it."""
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    gran = person(doe.jane, "Candace Doe")
    g = gift(doe.jane, people=[gran], description="Scarf", status="received",
             occasion="holiday:christmas", occasionYear=2025,
             receivers=[doe.jane_id, doe.john_id])  # fmt: skip
    assert g["receivers"] == [doe.jane_id, doe.john_id]
    [his] = doe.john.get("/ui/api/gifts").json()["items"]
    assert not his["access"]["writable"] and not his["access"]["deletable"]
    assert gifts_of(dave) == []
    his = saved(change(doe.john, "Gift", his, thankYou=True))
    assert his["thankYou"]
    r = change(doe.john, "Gift", his, description="Wool scarf")
    assert refused(r) == [("description", "recorder-only")]
    assert remove(doe.john, "Gift", his).status_code == 403
    assert saved(change(doe.jane, "Gift", his, thankYou=False))["thankYou"] is False


def test_a_received_gifts_receivers_are_its_recorder_and_local_users(doe):
    gran = person(doe.jane, "Candace Doe")
    base = {"description": "Scarf", "people": [gran], "status": "received", "occasionYear": 2025}
    r = make(doe.jane, "Gift", **base, receivers=[doe.john_id])
    assert refused(r) == [("receivers", "recorder-receives")]
    r = make(doe.jane, "Gift", **base, receivers=[doe.jane_id, doe.lisa])
    assert r.status_code == 422, r.text


# ---- A purchase and receipts (S7.8.1, S7.8.4) ----


def test_a_linked_purchase_is_categorised_recorded_once_and_read_with_its_account(doe):
    card = new_account(doe.jane, name="Card", type="credit-card")
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    g = gift(doe.jane, people=[doe.lisa], status="bought", occasionYear=2026, cost="35",
             transactionId=t["id"])  # fmt: skip
    assert (g["paid"]["payee"], g["paid"]["accountName"]) == ("Michaels", "Card")
    items = doe.jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    cats = {c["id"]: c["name"] for c in doe.jane.get("/ui/api/categories").json()["items"]}
    assert cats[next(x for x in items if x["id"] == t["id"])["categoryId"]] == "Gifts"
    saved(change(doe.jane, "Gift", g, description="Paints"))
    texts = [
        a["text"]
        for a in doe.jane.get("/ui/api/activity", params={"account": card["id"]}).json()["items"]
    ]
    assert texts.count("Jane linked a purchase in Card to a gift") == 1


def test_a_gift_paid_from_an_account_its_reader_cant_see_names_no_account(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    card = new_account(doe.jane, name="Card", type="credit-card")
    t = add(doe.jane, card["id"], "-35.00", "2026-04-02", payee="Michaels")
    gift(doe.jane, planId=p["id"], people=[doe.lisa], status="bought", occasionYear=2026,
         cost="35", transactionId=t["id"])  # fmt: skip
    [seen] = doe.john.get("/ui/api/gifts").json()["items"]
    assert seen["paid"] == {
        "transactionId": None,
        "date": "2026-04-02",
        "amount": "-35.00",
        "payee": None,
        "accountName": "an account not shared",
    }


def test_a_gifts_receipt_is_kept_with_it_and_its_plans_givers_see_it(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], status="given", occasionYear=2026)
    up = doe.jane.post(
        "/ui/api/receipts", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    saved(change(doe.jane, "Gift", g, receiptIds={"add": [up["id"]], "remove": []}))
    [seen] = doe.john.get("/ui/api/gifts").json()["items"]
    assert [d["id"] for d in seen["documents"]] == [up["id"]]
    assert doe.john.get(f"/ui/api/receipts/{up['id']}").status_code == 200
    assert detach(doe.jane, up["id"], g["id"]).status_code == 200
    assert doe.john.get(f"/ui/api/receipts/{up['id']}").status_code == 404


# ---- Listing, history and spending (S7.8.4) ----


def test_gifts_are_listed_by_status_then_latest_year_and_filtered(doe):
    p = plan(doe.jane, [doe.lisa])
    gift(doe.jane, people=[doe.lisa], description="Kite")
    gift(doe.jane, people=[doe.bart], description="Drum", status="given", occasionYear=2025)
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Book", status="given",
         occasionYear=2026)  # fmt: skip
    assert gifts_of(doe.jane) == ["Kite", "Book", "Drum"]
    assert gifts_of(doe.jane, status="given") == ["Book", "Drum"]
    assert gifts_of(doe.jane, person=doe.lisa) == ["Kite", "Book"]
    assert gifts_of(doe.jane, plan=p["id"]) == ["Book"]


def test_spending_by_plan_person_occasion_and_year_shares_a_gift_out(doe):
    p = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="christmas", budget="400")
    gift(doe.jane, planId=p["id"], people=[doe.lisa, doe.bart], description="Game",
         status="bought", occasionYear=2026, cost="40")  # fmt: skip
    gift(doe.jane, people=[doe.lisa], description="Cake", status="given", occasionYear=2026,
         occasion="birthday", cost="10")  # fmt: skip
    gift(doe.jane, people=[doe.lisa], description="Kite", status="given", occasionYear=2025,
         cost="5")  # fmt: skip
    gift(doe.jane, people=[doe.lisa], description="Idea", cost="99")
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Plan idea", cost="99")
    sp = doe.jane.get("/ui/api/gifts/spending", params={"year": 2026}).json()
    assert sp["byPlan"] == [
        {
            "planId": p["id"],
            "title": "Christmas: Bart Doe and Lisa Doe",
            "spent": "40.00",
            "budget": "400.00",
        }
    ]
    assert [(x["person"]["name"], x["spent"]) for x in sp["byPerson"]] == [
        ("Bart Doe", "20.00"),
        ("Lisa Doe", "30.00"),
    ]
    assert sp["byOccasion"] == [
        {"label": "Christmas", "amount": "40.00"},
        {"label": "Birthday", "amount": "10.00"},
    ]
    assert sp["byYear"] == [{"label": "2025", "amount": "5.00"},
                            {"label": "2026", "amount": "50.00"}]  # fmt: skip


def test_spending_lists_people_by_name_folded_as_every_name_order_is(doe):
    """S7.8.7, #778: the spending summary's people, and those given more than the exclusion,
    are in name order with case folded, as every list of names is: *amy* before *Bart*."""
    amy = person(doe.jane, "amy Doe")
    for whom in (doe.bart, amy):
        gift(doe.jane, people=[whom], description="Cash", status="given", cash=True,
             cost="20000", occasionYear=2026)  # fmt: skip
    sp = doe.jane.get("/ui/api/gifts/spending", params={"year": 2026}).json()
    assert [x["person"]["name"] for x in sp["byPerson"]] == ["amy Doe", "Bart Doe"]
    assert [x["person"]["name"] for x in sp["flagged"]] == ["amy Doe", "Bart Doe"]


def test_money_given_is_the_users_own_cash_across_plans_and_direct_gifts(doe):
    """S7.8.7: per person, across plans and direct gifts: the user's own cash gifts and 529
    contributions; never another giver's cash gift in a plan they share."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="His cash", status="given",
         cash=True, cost="3000", occasionYear=2026)  # fmt: skip
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Cash", status="given",
         cash=True, cost="10000", occasionYear=2026)  # fmt: skip
    gift(doe.jane, people=[doe.lisa], description="Car", status="given", cost="5000",
         occasionYear=2026)  # fmt: skip
    acct = new_account(doe.jane, name="Lisa's 529", type="529")
    saved(plan529(doe.jane, acct["id"], beneficiaryId=doe.lisa))
    assert make(doe.jane, "Cntrb", accountId=acct["id"], date="2026-03-01",
                amount="9500").status_code == 200  # fmt: skip
    sp = doe.jane.get("/ui/api/gifts/spending?year=2026").json()
    assert sp["flagged"] == [
        {
            "person": {"id": doe.lisa, "name": "Lisa Doe", "deleted": False},
            "given": "19500.00",
            "exclusion": "19000.00",
        }
    ]
    assert doe.john.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []


def test_a_529_election_spreads_over_five_years(doe):
    acct = new_account(doe.jane, name="Bart's 529", type="529")
    saved(plan529(doe.jane, acct["id"], beneficiaryId=doe.bart))
    r = make(doe.jane, "Cntrb", accountId=acct["id"], date="2024-03-01", amount="100000",
             fiveYear=True)  # fmt: skip
    assert r.status_code == 200, r.text
    sp = doe.jane.get("/ui/api/gifts/spending?year=2024").json()
    assert [(f["person"]["id"], f["given"]) for f in sp["flagged"]] == [(doe.bart, "28000.00")]
    assert doe.jane.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []


def test_a_529_for_oneself_is_no_gift(doe):
    acct = new_account(doe.jane, name="My 529", type="529")
    saved(plan529(doe.jane, acct["id"], beneficiaryId=doe.jane_p))
    make(doe.jane, "Cntrb", accountId=acct["id"], date="2026-03-01", amount="50000")
    assert doe.jane.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []


# ---- A deleted person (S7.8.6) ----


def _delete(c, person_id: str):
    r = remove(c, "Persn", c.get(f"/ui/api/persons/{person_id}").json())
    assert r.status_code == 200, r.text


def test_a_deleted_person_leaves_every_plans_receivers_and_keeps_what_was_given(doe, server):
    """S7.8.6: Sam leaves Christmas (Lisa stays its receiver) and his birthday plan, John's
    too, which Jane can't see; his ideas alone go, whoever's; a shared one loses only him;
    gifts bought or given stay, as *Sam Lee (deleted)*, and his birthday plan is a past plan
    with its history and no more dates."""
    sam = person(doe.jane, "Sam Lee", "male", birthMonth=11, birthDay=1)
    xmas = plan(doe.jane, [doe.lisa, sam], "holiday", holiday="christmas")
    bday = plan(doe.jane, [sam], budget="100")
    his = plan(doe.john, [sam], "custom", name="Graduation", month=6, day=1)
    gift(doe.jane, planId=bday["id"], people=[sam], description="Book", status="given",
         occasionYear=2025, cost="20")  # fmt: skip
    gift(doe.jane, planId=xmas["id"], people=[sam], description="Kite")
    gift(doe.jane, planId=xmas["id"], people=[doe.lisa, sam], description="Puzzle")
    gift(doe.john, planId=his["id"], people=[sam], description="Drum", status="planned",
         occasionYear=2027)  # fmt: skip
    _delete(doe.jane, sam)
    assert read(doe.jane, xmas["id"])["receivers"] == [doe.lisa]
    past = read(doe.jane, bday["id"])
    assert (past["past"], past["next"], past["title"], past["people"]) == (
        True,
        None,
        "Sam Lee (deleted)'s birthday",
        [{"id": sam, "name": "Sam Lee", "deleted": True}],
    )
    assert [x["id"] for x in plans(doe.jane)][-1] == bday["id"]
    assert sorted(gifts_of(doe.jane)) == ["Book", "Puzzle"]
    [puzzle] = doe.jane.get("/ui/api/gifts", params={"status": "idea"}).json()["items"]
    assert [x["name"] for x in puzzle["people"]] == ["Lisa Doe"]
    [book] = doe.jane.get("/ui/api/gifts", params={"status": "given"}).json()["items"]
    assert book["people"] == [{"id": sam, "name": "Sam Lee", "deleted": True}]
    assert gifts_of(doe.john) == []
    assert read(doe.john, his["id"])["past"] is True
    years = doe.jane.get(f"/ui/api/gift-plans/{bday['id']}/years").json()["items"]
    assert [(y["year"], y["spent"], y["budget"]) for y in years] == [
        (2025, "20.00", None),
        (2026, "0.00", "100.00"),
    ]


def test_a_wedding_plan_that_loses_one_of_the_couple_has_no_date(doe, server, admin_client):
    from test_people import relate

    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    ann = person(dave, "Ann Roe")
    bob = person(dave, "Bob Roe", "male")
    relate(admin_client, *sorted((ann, bob)), "spouse", fromDate="2001-05-05")
    p = plan(dave, [ann, bob], "wedding")
    assert p["next"] is not None
    _delete(dave, bob)
    p = read(dave, p["id"])
    assert (p["receivers"], p["next"], p["past"]) == ([ann], None, False)


def test_deleting_a_person_stamps_what_goes_with_them_at_one_instant(doe, monkeypatch):
    from sqlalchemy import select

    from moolakata.store.entities.education import Gift, GiftPerson, GiftPlanReceiver, Person

    sam = person(doe.jane, "Sam Lee", "male")
    p = plan(doe.jane, [doe.lisa, sam], "holiday", holiday="christmas")
    kite = gift(doe.jane, planId=p["id"], people=[sam], description="Kite")
    gone = gift(doe.jane, people=[sam], description="Drum")
    assert remove(doe.jane, "Gift", gone).status_code == 200
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    _delete(doe.jane, sam)
    monkeypatch.setattr(clock, "now", lambda: T0)
    with doe.server.db.read(unscoped="test: the deleted rows") as s:
        at = s.get(Person, sam).deletedAt
        place = s.scalars(select(GiftPlanReceiver).where(GiftPlanReceiver.personId == sam)).one()
        stamps = {
            "receiver": (place.deletedAt, place.deletedById),
            "kite": (s.get(Gift, kite["id"]).deletedAt, s.get(Gift, kite["id"]).deletedById),
            "drum": (s.get(Gift, gone["id"]).deletedAt,),
            "drum's Sam": s.scalars(
                select(GiftPerson.deletedAt).where(GiftPerson.giftId == gone["id"])
            ).one(),
        }
    assert at > T0
    assert stamps == {
        "receiver": (at, doe.jane_id),
        "kite": (at, doe.jane_id),
        "drum": (T0,),
        "drum's Sam": None,
    }


@pytest.mark.parametrize("reverse", [False, True], ids=["as-stored", "reversed"])
def test_deleting_a_person_goes_on_past_a_gift_that_stays_in_any_row_order(doe, reverse):
    from sqlalchemy import event

    from moolakata.store.entities.education import Gift

    sam = person(doe.jane, "Sam Lee", "male")
    book = gift(doe.jane, people=[sam], description="Book", status="given", occasionYear=2025)
    kite = gift(doe.jane, people=[sam], description="Kite")

    def order(conn):
        conn.exec_driver_sql(f"PRAGMA reverse_unordered_selects = {'ON' if reverse else 'OFF'}")

    event.listen(doe.server.db.engine, "begin", order)
    try:
        _delete(doe.jane, sam)
    finally:
        event.remove(doe.server.db.engine, "begin", order)
    with doe.server.db.read(unscoped="test: the gifts' rows") as s:
        gone = {g["description"]: s.get(Gift, g["id"]).deleted for g in (book, kite)}
    assert gone == {"Book": False, "Kite": True}


def test_a_person_left_out_of_a_gift_goes_and_comes_back(doe):
    g = gift(doe.jane, people=[doe.lisa, doe.bart])
    g = saved(change(doe.jane, "Gift", g, people={"add": [], "remove": [doe.bart]}))
    assert [p["id"] for p in g["people"]] == [doe.lisa]
    g = saved(change(doe.jane, "Gift", g, people={"add": [doe.bart], "remove": []}))
    assert sorted(p["id"] for p in g["people"]) == sorted([doe.lisa, doe.bart])


def test_a_gift_keeps_people_its_maker_no_longer_sees(doe, server):
    """R3.14: a person made private by whoever added them stays on a gift that names them."""
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    pat = person(dave, "Pat Roe")
    g = gift(doe.jane, people=[pat])
    pat_row = dave.get(f"/ui/api/persons/{pat}").json()
    saved(change(dave, "Persn", pat_row, private=True))
    g = saved(change(doe.jane, "Gift", g, description="Chess set"))
    assert [p["name"] for p in g["people"]] == ["Pat Roe"]
    r = make(doe.jane, "Gift", description="New", people=[pat])
    assert r.status_code == 404, r.text


def test_the_maker_of_a_plan_need_not_see_a_person_once_they_are_its_receiver(doe, server):
    """S10.10.2: a plan's receiver is shown to its givers, read only, though private."""
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    pat = person(dave, "Pat Roe", private=True)
    p = plan(dave, [pat], givers=[uid_of(dave), doe.jane_id])
    assert doe.jane.get(f"/ui/api/persons/{pat}").status_code == 200
    assert read(doe.jane, p["id"])["title"] == "Pat Roe's birthday"


def uid_of(c) -> str:
    return c.get("/ui/api/session").json()["user"]["id"]


def test_a_plans_gift_counts_in_its_own_year_for_every_giver(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.jane, planId=p["id"], people=[doe.lisa], status="bought", occasionYear=2026,
         cost="35")  # fmt: skip
    for c in (doe.jane, doe.john):
        sp = c.get("/ui/api/gifts/spending?year=2026").json()
        assert (sp["byYear"], [r["spent"] for r in plans(c)]) == (
            [{"label": "2026", "amount": "35.00"}],
            ["35.00"],
        )


def test_recent_purchases_are_offered_from_the_accounts_one_writes(doe):
    card = new_account(doe.jane, name="Card", type="credit-card")
    add(doe.jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    add(doe.jane, card["id"], "-5.00", "2026-01-02", payee="Too old")
    add(doe.jane, card["id"], "20.00", "2026-10-09", payee="Refund")
    got = doe.jane.get("/ui/api/gifts/purchases").json()["items"]
    assert [(x["payee"], x["amount"], x["accountName"]) for x in got] == [
        ("Michaels", "-35.00", "Card")
    ]
    assert doe.john.get("/ui/api/gifts/purchases").json()["items"] == []


def test_a_purchase_already_categorised_keeps_its_category_and_one_not_there_is_refused(doe):
    card = new_account(doe.jane, name="Card", type="credit-card")
    cats = {c["name"]: c["id"] for c in doe.jane.get("/ui/api/categories").json()["items"]}
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", categoryId=cats["Groceries"])
    gift(doe.jane, people=[doe.lisa], status="bought", occasionYear=2026, transactionId=t["id"])
    items = doe.jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    assert next(x for x in items if x["id"] == t["id"])["categoryId"] == cats["Groceries"]
    from edits import new_id

    r = make(doe.jane, "Gift", description="X", people=[doe.lisa], status="bought",
             occasionYear=2026, transactionId=new_id("Txn"))  # fmt: skip
    assert refused(r) == [("transactionId", "not-found")]


def test_a_received_gift_names_only_active_local_users_as_receivers(doe):
    from moolakata.store.entities.users import User

    with doe.server.db.tx(unscoped="test: John leaves") as s:
        s.get(User, doe.john_id).active = False
    r = make(doe.jane, "Gift", description="Scarf", people=[doe.lisa], status="received",
             occasionYear=2025, receivers=[doe.jane_id, doe.john_id])  # fmt: skip
    assert refused(r) == [("receivers", "receiver-invalid")]


def test_a_receiver_saving_an_unticked_thank_you_unchanged_changes_nothing(doe):
    g = gift(doe.jane, people=[doe.lisa], description="Scarf", status="received",
             occasionYear=2025, receivers=[doe.jane_id, doe.john_id])  # fmt: skip
    [his] = doe.john.get("/ui/api/gifts").json()["items"]
    assert saved(change(doe.john, "Gift", his))["version"] == g["version"]


def test_a_deleted_gift_is_not_found_to_change(doe):
    g = gift(doe.jane, people=[doe.lisa])
    assert remove(doe.jane, "Gift", g).status_code == 200
    assert change(doe.jane, "Gift", g, description="X").status_code == 404


def test_a_relatives_529_contribution_is_no_gift_of_the_owners(doe):
    acct = new_account(doe.jane, name="Lisa's 529", type="529")
    saved(plan529(doe.jane, acct["id"], beneficiaryId=doe.lisa))
    gran = person(doe.jane, "Candace Doe")
    r = make(doe.jane, "Cntrb", accountId=acct["id"], date="2026-03-01", amount="50000",
             contributor=f"person:{gran}")  # fmt: skip
    assert r.status_code == 200, r.text
    assert doe.jane.get("/ui/api/gifts/spending?year=2026").json()["flagged"] == []


def _flagged(c) -> list[tuple[str, str]]:
    sp = c.get("/ui/api/gifts/spending?year=2026").json()
    return [(f["person"]["name"], f["given"]) for f in sp["flagged"]]


def test_a_cash_gift_its_maker_made_in_a_plan_they_left_still_counts_as_theirs(doe):
    """S7.8.7: the gift-tax flag is the money a user gave, seen by them or not: John's cash
    gift in a plan he then left still counts as his, never as Jane's."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Cash", status="given",
         cash=True, cost="20000", occasionYear=2026)  # fmt: skip
    r = change(doe.john, "GfPln", read(doe.john, p["id"]), confirm=True,
               givers={"add": [], "remove": [doe.john_id]})  # fmt: skip
    assert r.status_code == 200, r.text
    assert gifts_of(doe.john) == []
    assert _flagged(doe.john) == [("Lisa Doe", "20000.00")]
    assert _flagged(doe.jane) == []


def test_a_cash_gift_paid_from_ones_account_is_ones_own_money_whoever_made_it(doe):
    """S7.8.7: a cash gift John records, paid from Jane's account, is Jane's money given."""
    from edits import share

    card = new_account(doe.jane, name="Checking", type="checking")
    assert share(doe.jane, "account", card["id"], users={doe.john_id: "write"}).status_code == 200
    t = add(doe.jane, card["id"], "-20000.00", "2026-10-01", payee="Cheque")
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Cheque", status="given",
         cash=True, cost="20000", occasionYear=2026, transactionId=t["id"])  # fmt: skip
    assert _flagged(doe.jane) == [("Lisa Doe", "20000.00")]
    assert _flagged(doe.john) == []
