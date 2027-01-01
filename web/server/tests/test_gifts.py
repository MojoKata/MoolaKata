"""Gifts (requirements S7.8): a gift within a plan or direct, put into a plan or taken out of
one only by whoever may, ideas and their year, gifts received and their receivers, who sees
what (never a receiver), a gift's purchase and documents, spending, the gift-tax flag, and what
deleting a person leaves (S7.8.6). The holidays' dates (S7.7.2)."""

import datetime as dt
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import change, detach, make, plan529, remove, saved
from test_accounts import add, new_account
from test_gift_plan_save import T0, doe, frozen, gift, gifts_of, person, plan, plans, read, refused

from moolakata import clock
from moolakata import words as msg
from moolakata import words as table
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
        ({"occasionYear": 2026}, [("occasionYear", "field-not-of-kind")]),  # an idea has none
        ({"status": "planned"}, [("occasionYear", "year-missing")]),
        ({"status": "given", "occasionYear": 1899}, [("occasionYear", "year-invalid")]),
        ({"status": "given", "occasionYear": 2127}, [("occasionYear", "year-invalid")]),
        ({"thankYou": True}, [("thankYou", "field-not-of-kind")]),
        ({"receivers": ["me"]}, [("receivers", "field-not-of-kind")]),
        ({"occasion": "festivus"}, [("occasion", "occasion-invalid")]),
        ({"occasion": "holiday:festivus"}, [("occasion", "occasion-invalid")]),
        ({"occasion": "custom"}, [("occasion", "occasion-name-required")]),
        (
            {"occasion": "custom", "occasionName": "x" * 61},
            [("occasion", "occasion-name-too-long")],
        ),
        (
            {"occasion": "birthday", "occasionName": "Party"},
            [("occasionName", "field-not-of-kind")],
        ),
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
        (LONG + "a", None, msg.text("link-too-long", {"most": 2000})),
        ("shop.example.com/item", None, msg.text("link-invalid")),
        ("javascript:alert(1)", None, msg.text("link-invalid")),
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
    assert refused(r) == [("occasionYear", "field-not-of-kind")]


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
    assert refused(r) == [("people", "receivers-not-of-plan")]
    assert r.json()["errors"][0]["message"] == msg.text(
        "receivers-not-of-plan", {"names": "Bart Doe", "n": 1}
    )
    r = make(doe.jane, "Gift", description="X", planId=p["id"], people=[doe.lisa],
             occasion="birthday")  # fmt: skip
    assert refused(r) == [("occasion", "field-not-of-kind")]
    r = make(doe.jane, "Gift", description="X", planId=p["id"], people=[doe.lisa],
             status="received", occasionYear=2025, receivers=[doe.jane_id])  # fmt: skip
    assert refused(r) == [("status", "received-gift-in-plan")]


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
    assert refused(r) == [("planId", "gift-plan-not-found")]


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
        assert r.json()["errors"][0]["message"] == msg.text("maker-only", {"name": "Jane"})
    # A giver who isn't its maker changes the rest.
    seen = saved(change(doe.john, "Gift", seen, description="Red kite"))
    g = saved(change(doe.jane, "Gift", seen, planId=other["id"]))
    assert g["planTitle"] == "Christmas: Lisa Doe"
    g = saved(change(doe.jane, "Gift", g, planId=None))
    assert gifts_of(doe.john) == [] and gifts_of(doe.jane) == ["Red kite"]


def test_a_gift_names_its_maker_gone_inactive_since(doe):
    """R3.14, S7.8.1: Jane, inactive since, made the gift in the plan; John, a giver, still
    reads her as its maker, and is told she alone takes it out of its plan."""
    from moolakata.store.entities.users import User

    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    with doe.server.db.tx(unscoped="test: Jane goes") as s:
        s.get(User, doe.jane_id).active = False
    seen = next(x for x in doe.john.get("/ui/api/gifts").json()["items"] if x["id"] == g["id"])
    r = change(doe.john, "Gift", seen, planId=None)
    assert (seen["madeByName"], r.json()["errors"][0]["message"]) == (
        "Jane",
        msg.text("maker-only", {"name": "Jane"}),
    )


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
    assert asked(r) == ["question.gifts-left"]
    values = r.json()["confirm"][0]["values"]
    assert values["n"] == 1 and [x["values"] for x in values["gifts"]] == [{"name": "Kite"}]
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
    assert refused(r) == [("receivers", "receivers-without-recorder")]
    r = make(doe.jane, "Gift", **base, receivers=[doe.jane_id, doe.lisa])
    assert r.status_code == 422, r.text


# ---- A purchase and documents (S7.8.1, S7.8.4) ----


def test_a_linked_purchase_is_categorized_recorded_once_and_read_with_its_account(doe):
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


def test_a_gifts_document_is_kept_with_it_and_its_plans_givers_see_it(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], status="given", occasionYear=2026)
    up = doe.jane.post(
        "/ui/api/documents", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    saved(change(doe.jane, "Gift", g, documentIds={"add": [up["id"]], "remove": []}))
    [seen] = doe.john.get("/ui/api/gifts").json()["items"]
    assert [d["id"] for d in seen["documents"]] == [up["id"]]
    assert doe.john.get(f"/ui/api/documents/{up['id']}").status_code == 200
    assert detach(doe.jane, up["id"], g["id"]).status_code == 200
    assert doe.john.get(f"/ui/api/documents/{up['id']}").status_code == 404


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
            "person": {"id": doe.lisa, "name": "Lisa Doe", "deleted": False, "relation": None},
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
    sam = person(doe.jane, "Sam Lee", "male", birthDate="2000-11-01")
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
        [{"id": sam, "name": "Sam Lee", "deleted": True, "relation": None}],
    )
    assert [x["id"] for x in plans(doe.jane)][-1] == bday["id"]
    assert sorted(gifts_of(doe.jane)) == ["Book", "Puzzle"]
    [puzzle] = doe.jane.get("/ui/api/gifts", params={"status": "idea"}).json()["items"]
    assert [x["name"] for x in puzzle["people"]] == ["Lisa Doe"]
    [book] = doe.jane.get("/ui/api/gifts", params={"status": "given"}).json()["items"]
    assert book["people"] == [{"id": sam, "name": "Sam Lee", "deleted": True, "relation": None}]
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


def test_a_purchase_already_categorized_keeps_its_category_and_one_not_there_is_refused(doe):
    card = new_account(doe.jane, name="Card", type="credit-card")
    cats = {c["name"]: c["id"] for c in doe.jane.get("/ui/api/categories").json()["items"]}
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", categoryId=cats["Groceries"])
    gift(doe.jane, people=[doe.lisa], status="bought", occasionYear=2026, transactionId=t["id"])
    items = doe.jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    assert next(x for x in items if x["id"] == t["id"])["categoryId"] == cats["Groceries"]
    from edits import new_id

    r = make(doe.jane, "Gift", description="X", people=[doe.lisa], status="bought",
             occasionYear=2026, transactionId=new_id("Txn"))  # fmt: skip
    assert refused(r) == [("transactionId", "transaction-not-found")]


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
    t = add(doe.jane, card["id"], "-20000.00", "2026-10-01", payee="Check")
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.john, planId=p["id"], people=[doe.lisa], description="Check", status="given",
         cash=True, cost="20000", occasionYear=2026, transactionId=t["id"])  # fmt: skip
    assert _flagged(doe.jane) == [("Lisa Doe", "20000.00")]
    assert _flagged(doe.john) == []


# ---- A plan's people and its date (S7.7.1, S7.8.6) ----


def _named_against_ids(c, first: str, last: str) -> tuple[str, str]:
    """Two people whose ids sort the other way round from their names: `first` by name has
    the larger id, so an order by id alone shows."""
    a, b = sorted((person(c, "One Lee", "male"), person(c, "Two Lee", "male")))
    for pid, name in ((a, last), (b, first)):
        saved(change(c, "Persn", c.get(f"/ui/api/persons/{pid}").json(), name=name))
    return b, a


def test_a_past_plan_names_only_its_receivers_who_were_deleted_by_name(doe):
    """S7.8.6: a plan whose last receivers were deleted names them, by name, as *(deleted)*;
    a receiver taken out of it earlier, still a live person, is no longer one of them."""
    al, sam = _named_against_ids(doe.jane, "Al Lee", "Sam Lee")
    p = plan(doe.jane, [doe.lisa, al, sam], "holiday", holiday="christmas")
    saved(change(doe.jane, "GfPln", p, receivers={"add": [], "remove": [doe.lisa]}))
    _delete(doe.jane, sam)
    _delete(doe.jane, al)
    past = read(doe.jane, p["id"])
    assert (past["past"], past["title"], [x["id"] for x in past["people"]]) == (
        True,
        "Christmas: Al Lee (deleted) and Sam Lee (deleted)",
        [al, sam],
    )


def test_a_plans_receivers_are_named_by_name_and_only_a_couple_men_first(doe):
    """S10.10.7: a holiday plan's people by name, whatever their sex; only a wedding
    anniversary's couple is named man first."""
    amy = person(doe.jane, "Amy Doe")
    p = plan(doe.jane, [doe.bart, amy], "holiday", holiday="christmas")
    assert (p["receivers"], p["title"]) == ([amy, doe.bart], "Christmas: Amy Doe and Bart Doe")


def test_a_persons_wedding_is_their_marriage_only_while_it_holds(doe, admin_client):
    """Gifts' People shows the start of the marriage a person is in: one that ended shows
    none (S7.7.1)."""
    from test_people import relate

    ann, bob = person(doe.jane, "Ann Roe"), person(doe.jane, "Bob Roe", "male")
    relate(admin_client, *sorted((ann, bob)), "spouse", fromDate="2001-05-05", toDate="2010-01-01")
    rows = {x["id"]: x["wedding"] for x in doe.jane.get("/ui/api/persons").json()["items"]}
    assert (rows[ann], rows[bob], rows[doe.jane_p]) == (None, None, "2009-06-14")


def test_a_person_without_a_birth_date_gives_their_birthday_plan_no_date(doe):
    """S7.7.1: a birthday plan has a date only while its person has a birth date."""
    from moolakata.store.entities.education import Person

    p = plan(doe.jane, [doe.lisa])
    with doe.server.db.tx(unscoped="test: a birth date taken away") as s:
        s.get(Person, doe.lisa).birthDate = None
    r = doe.jane.get(f"/ui/api/gift-plans/{p['id']}")
    assert (r.status_code, r.json()["next"]) == (200, None)


def test_a_wedding_anniversary_comes_first_a_year_after_the_wedding(doe, admin_client):
    """S7.7.1: a couple married today has their first anniversary a year from now, never
    one today counting none."""
    from test_people import relate

    ann, bob = person(doe.jane, "Ann Roe"), person(doe.jane, "Bob Roe", "male")
    relate(admin_client, *sorted((ann, bob)), "spouse", fromDate="2026-10-11")
    assert plan(doe.jane, [ann, bob], "wedding")["next"] == {
        "date": "2027-10-11",
        "days": 365,
        "turns": 1,
    }


def test_a_holiday_past_its_shipped_table_gives_its_plan_no_date(doe):
    """S7.7.2: a lunar holiday's dates come from a shipped table; in a year past it the plan
    has no date until the table is updated. (Five years on, Jane signs in again.)"""
    p = plan(doe.jane, [doe.lisa], "holiday", holiday="diwali")
    assert p["next"]["date"] == "2026-11-08"
    clock.fix(dt.datetime(2031, 1, 5, 12, tzinfo=dt.UTC))
    try:
        r = sign_in(doe.server, "jane").get(f"/ui/api/gift-plans/{p['id']}")
    finally:
        clock.fix(T0)
    assert r.status_code == 200, r.text
    assert r.json()["next"] is None


def test_an_occasion_today_is_the_plans_next_date(doe):
    """S7.7.3: an occasion falling today is still the next one, 0 days away."""
    kim = person(doe.jane, "Kim Doe", birthDate="2010-10-11")
    assert plan(doe.jane, [kim])["next"] == {"date": "2026-10-11", "days": 0, "turns": 16}


# ---- A received gift's receivers (S7.8.3) ----


def test_a_received_gifts_receivers_are_read_for_it_alone_and_a_removed_one_has_gone(doe):
    """S7.8.3: each received gift names its own receivers, whichever gifts are read beside it;
    one taken off it no longer receives it nor sees it."""
    gran = person(doe.jane, "Candace Doe")
    base = {"people": [gran], "status": "received", "occasionYear": 2025}
    scarf = gift(doe.jane, description="Scarf", receivers=[doe.jane_id, doe.john_id], **base)
    gift(doe.jane, description="Hat", receivers=[doe.jane_id], **base)
    gift(doe.jane, people=[doe.lisa], description="Kite", status="given", occasionYear=2026)
    assert gifts_of(doe.jane, status="given") == ["Kite"]
    scarf = saved(change(doe.jane, "Gift", scarf, receivers={"add": [], "remove": [doe.john_id]}))
    assert scarf["receivers"] == [doe.jane_id]
    assert gifts_of(doe.john) == []


@pytest.mark.parametrize("stored", ["holiday:festivus", "holiday:x:christmas"])
def test_a_direct_gifts_holiday_no_longer_shipped_reads_as_an_occasion(doe, stored):
    """S7.7.2: a direct gift's holiday is one of the shipped list, refused otherwise at Save;
    a row holding another (a second guard beside the save's) reads as *An occasion*."""
    from moolakata.store.entities.education import Gift

    g = gift(doe.jane, people=[doe.lisa], occasion="holiday:christmas")
    with doe.server.db.tx(unscoped="test: a holiday not shipped") as s:
        s.get(Gift, g["id"]).occasion = stored
    [seen] = doe.jane.get("/ui/api/gifts").json()["items"]
    assert seen["occasionLabel"] == "An occasion"


# ---- Upcoming occasions (S7.7.3) ----


def _upcoming(c) -> list[dict]:
    return c.get("/ui/api/gifts/upcoming").json()["items"]


def test_an_occasions_alert_says_today_tomorrow_or_in_so_many_days(doe, server):
    """S7.7.3: an occasion inside its lead time alerts its givers, *today*, *tomorrow* or
    *in 2 days*; one falling today is still upcoming."""
    from test_gift_edges import occasions

    from moolakata import alerts

    for name, day in (("Recital", 11), ("Play", 12), ("Match", 13)):
        plan(doe.jane, [doe.lisa], "custom", name=name, month=10, day=day)
    assert [u["days"] for u in _upcoming(doe.jane)] == [0, 1, 2]
    alerts.evaluate(server)
    # By code and values (S17.3.11), by the days to go; the words are test_messages' to check.
    missing = ("alert.gift-about", {"missing": "no gift yet"})
    assert sorted(occasions(server)[doe.jane_id], key=lambda a: a[0][1]["days"]) == [
        (("headline.gift-title", {"name": f"{name}: Lisa Doe", "days": days}), missing)
        for name, days in (("Recital", 0), ("Play", 1), ("Match", 2))
    ]


def test_a_linked_reader_has_no_upcoming_occasions_from_a_plan_they_read(doe):
    """S7.7.3: upcoming occasions are the plans the reader gives in; a linked server's user
    who reads a plan gives in none."""
    from test_gift_edges import _linked

    from moolakata import gifts

    there = _linked(doe.server, "ann")
    plan(doe.jane, [doe.lisa], readers=[there["ann"]])
    with doe.server.db.read(user=there["ann"]) as s:
        assert [x.id for x in gifts.visible_plans(s, there["ann"])] != []
        assert gifts.upcoming(s, there["ann"], dt.date(2026, 10, 11)) == []


def test_an_occasion_early_next_year_is_upcoming_late_this_year(doe):
    """S7.7.3: on 15 November the next 60 days run into January: a plan dated 5 January is
    upcoming, the next year's date."""
    plan(doe.jane, [doe.lisa], "custom", name="Twelfth Night", month=1, day=5)
    clock.fix(dt.datetime(2026, 11, 15, 12, tzinfo=dt.UTC))
    try:
        got = _upcoming(sign_in(doe.server, "jane"))
    finally:
        clock.fix(T0)
    assert [(u["title"], u["date"], u["days"]) for u in got] == [
        ("Twelfth Night: Lisa Doe", "2027-01-05", 51)
    ]


def test_an_occasion_with_nothing_planned_has_planned_a_decimal_zero(doe):
    """What an occasion's gifts cost so far is money, a Decimal, even with none."""

    from moolakata import gifts

    plan(doe.jane, [doe.lisa])
    with doe.server.db.read(user=doe.jane_id) as s:
        [u] = gifts.upcoming(s, doe.jane_id, dt.date(2026, 10, 11))
    assert (type(u.planned), u.planned) == (Decimal, Decimal(0))


def test_an_occasion_exactly_its_lead_time_away_is_inside_it(doe):
    """S7.7.3: Lisa's birthday is 9 days off: a lead time of 9 days has reached it."""
    plan(doe.jane, [doe.lisa], leadDays=9)
    assert _upcoming(doe.jane)[0]["inLead"] is True


# ---- Spending and the gift-tax flag (S7.8.4, S7.8.7) ----


def _spending(c, year: int = 2026) -> dict:
    return c.get("/ui/api/gifts/spending", params={"year": year}).json()


def _one_by_one(makers) -> None:
    """Records made a second apart, in this order, so they are read in it (createdAt)."""
    for n, f in enumerate(makers, start=1):
        clock.fix(T0 + dt.timedelta(seconds=n))
        f()
    clock.fix(T0)


def test_spending_counts_every_spent_gift_whatever_comes_before_it(doe):
    """S7.8.4: an idea and another year's gift read first don't end the count: each spent
    gift counts in its own year."""
    _one_by_one([
        lambda: gift(doe.jane, people=[doe.lisa], description="Idea", cost="99"),
        lambda: gift(doe.jane, people=[doe.lisa], description="Kite", status="given",
                     occasionYear=2025, cost="5"),
        lambda: gift(doe.jane, people=[doe.lisa], description="Book", status="given",
                     occasionYear=2026, cost="20"),
    ])  # fmt: skip
    sp = _spending(doe.jane)
    assert sp["byYear"] == [{"label": "2025", "amount": "5.00"},
                            {"label": "2026", "amount": "20.00"}]  # fmt: skip
    assert [(x["person"]["name"], x["spent"]) for x in sp["byPerson"]] == [("Lisa Doe", "20.00")]


def test_spending_by_occasion_sums_each_and_ties_go_by_label(doe):
    """S7.8.4: a direct gift with no occasion counts under *Other*; each occasion's gifts are
    summed; occasions by amount, most first, a tie by label."""
    _one_by_one([
        lambda: gift(doe.jane, people=[doe.lisa], description="Thing", status="bought",
                     occasionYear=2026, cost="10"),
        lambda: gift(doe.jane, people=[doe.lisa], description="Thing", status="bought",
                     occasionYear=2026, cost="5"),
        lambda: gift(doe.jane, people=[doe.bart], description="Drum", status="bought",
                     occasionYear=2026, occasion="birthday", cost="15"),
    ])  # fmt: skip
    assert _spending(doe.jane)["byOccasion"] == [
        {"label": "Birthday", "amount": "15.00"},
        {"label": "Other", "amount": "15.00"},
    ]


def test_a_529_shared_with_the_user_is_no_gift_of_theirs(doe):
    """S7.8.7: only the user's own 529s count as their gifts: John's 529 for Lisa, shared
    with Jane, counts as John's."""
    from edits import share

    acct = new_account(doe.john, name="Lisa's 529", type="529")
    saved(plan529(doe.john, acct["id"], beneficiaryId=doe.lisa))
    assert make(doe.john, "Cntrb", accountId=acct["id"], date="2026-03-01",
                amount="20000").status_code == 200  # fmt: skip
    assert share(doe.john, "account", acct["id"], users={doe.jane_id: "write"}).status_code == 200
    assert _flagged(doe.john) == [("Lisa Doe", "20000.00")]
    assert _flagged(doe.jane) == []


def test_a_deleted_529s_contributions_are_no_gift(doe):
    acct = new_account(doe.jane, name="Lisa's 529", type="529")
    saved(plan529(doe.jane, acct["id"], beneficiaryId=doe.lisa))
    assert make(doe.jane, "Cntrb", accountId=acct["id"], date="2026-03-01",
                amount="20000").status_code == 200  # fmt: skip
    assert _flagged(doe.jane) == [("Lisa Doe", "20000.00")]
    acct = doe.jane.get(f"/ui/api/accounts/{acct['id']}").json()
    assert remove(doe.jane, "Acct", acct).status_code == 200
    assert _flagged(doe.jane) == []


def test_a_529_for_oneself_read_first_leaves_the_others_counted(doe):
    """S7.8.7: the user's own 529 is no gift; their 529 for Lisa after it still is."""
    made = {}
    _one_by_one([
        lambda: made.update(mine=new_account(doe.jane, name="My 529", type="529")),
        lambda: saved(plan529(doe.jane, made["mine"]["id"], beneficiaryId=doe.jane_p)),
        lambda: made.update(hers=new_account(doe.jane, name="Lisa's 529", type="529")),
        lambda: saved(plan529(doe.jane, made["hers"]["id"], beneficiaryId=doe.lisa)),
    ])  # fmt: skip
    mine, hers = made["mine"], made["hers"]
    for a in (mine, hers):
        assert make(doe.jane, "Cntrb", accountId=a["id"], date="2026-03-01",
                    amount="20000").status_code == 200  # fmt: skip
    assert _flagged(doe.jane) == [("Lisa Doe", "20000.00")]


def test_money_given_exactly_the_exclusion_is_not_flagged(doe):
    """S7.8.7: flagged only above the annual exclusion (19,000 in 2026), not at it."""
    gift(doe.jane, people=[doe.bart], description="Cash", status="given", cash=True,
         cost="19000", occasionYear=2026)  # fmt: skip
    gift(doe.jane, people=[doe.lisa], description="Cash", status="given", cash=True,
         cost="19000.01", occasionYear=2026)  # fmt: skip
    assert _flagged(doe.jane) == [("Lisa Doe", "19000.01")]


# ---- Deleting a person, at one instant (S7.8.6) ----


def test_deleting_a_person_stamps_what_goes_at_its_instant_and_leaves_what_went_before(
    doe, monkeypatch
):
    """S7.8.6, one save one instant: Sam's receiver places, budgets and ideas go at the
    deletion's moment, each changed row's version moved on by one and its time with it; what
    was taken off before (Sam out of one plan, one of his budgets, him off a shared idea)
    keeps its own earlier stamp, and Lisa's budget stays."""
    from sqlalchemy import select

    from moolakata.store.entities.education import (
        Gift,
        GiftBudget,
        GiftPerson,
        GiftPlanReceiver,
        Person,
    )

    sam = person(doe.jane, "Sam Lee", "male")
    xmas = plan(doe.jane, [doe.lisa, sam], "holiday", holiday="christmas", budget="300",
                budgets=[{"personId": sam, "amount": "50"}, {"personId": doe.lisa,
                                                             "amount": "70"}])  # fmt: skip
    left = plan(doe.jane, [doe.lisa, sam], "holiday", holiday="diwali")
    saved(change(doe.jane, "GfPln", left, receivers={"add": [], "remove": [sam]}))
    later = make(doe.jane, "GfBdg", planId=xmas["id"], personId=sam, year=2027, amount="60")
    assert remove(doe.jane, "GfBdg", later.json()).status_code == 200
    kite = gift(doe.jane, people=[sam], description="Kite")
    puzzle = gift(doe.jane, people=[doe.lisa, sam], description="Puzzle")
    drum = gift(doe.jane, people=[doe.lisa, sam], description="Drum")
    saved(change(doe.jane, "Gift", drum, people={"add": [], "remove": [sam]}))

    name = {sam: "Sam", doe.lisa: "Lisa", None: "plan", xmas["id"]: "xmas",
            left["id"]: "diwali", kite["id"]: "kite", puzzle["id"]: "puzzle",
            drum["id"]: "drum"}  # fmt: skip

    def rows(s):
        budgets = s.scalars(select(GiftBudget).where(GiftBudget.planId == xmas["id"]))
        places = s.scalars(select(GiftPlanReceiver).where(GiftPlanReceiver.personId == sam))
        links = s.scalars(select(GiftPerson).where(GiftPerson.personId == sam))
        k = s.get(Gift, kite["id"])
        return {
            **{f"budget {name[b.personId]} {b.year}":
               (b.deletedAt, b.deletedById, b.version, b.updatedAt) for b in budgets},
            **{f"place {name[x.planId]}": (x.deletedAt, x.deletedById) for x in places},
            **{f"on {name[x.giftId]}": (x.deletedAt, x.deletedById) for x in links},
            "kite": (k.deletedAt, k.version, k.updatedAt),
        }  # fmt: skip

    with doe.server.db.read(unscoped="test: the rows before") as s:
        before = rows(s)
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    _delete(doe.jane, sam)
    monkeypatch.setattr(clock, "now", lambda: T0)
    with doe.server.db.read(unscoped="test: the rows after") as s:
        at = s.get(Person, sam).deletedAt
        after = rows(s)
    j = doe.jane_id
    assert at > T0
    assert after == {
        "budget plan 2026": before["budget plan 2026"],
        "budget Lisa 2026": before["budget Lisa 2026"],
        "budget Sam 2026": (at, j, before["budget Sam 2026"][2] + 1, at),
        "budget Sam 2027": before["budget Sam 2027"],
        "place xmas": (at, j),
        "place diwali": before["place diwali"],
        "on puzzle": (at, j),
        "on drum": before["on drum"],
        "on kite": before["on kite"],
        "kite": (at, before["kite"][1] + 1, at),
    }
    assert before["budget Sam 2027"][0] == before["place diwali"][0] == T0
    assert before["on drum"][0] == T0


# ---- A gift as it is read (S7.8.1) ----


def test_a_change_is_said_as_nothing_when_blank_and_a_list_comma_joined():
    """S7.8.8: Activity says what a field was and became; a blank or an empty list is
    nothing, a list its items joined."""
    from moolakata.ui.gifts import _said

    assert [_said(v) for v in (None, "", [], ["a", "b"], 3, "x")] == [
        None, None, None, "a, b", "3", "x"
    ]  # fmt: skip


def test_a_gift_is_read_with_every_field_it_holds(doe):
    p = plan(doe.jane, [doe.lisa])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite", status="bought",
             occasionYear=2026, cost="35", store="Toy Barn", notes="Red one")  # fmt: skip
    d = gift(doe.jane, people=[doe.bart], description="Drum", occasion="birthday")
    assert [(x["planId"], x["occasion"], x["cost"], x["store"], x["notes"]) for x in (g, d)] == [
        (p["id"], None, "35.00", "Toy Barn", "Red one"),
        (None, "birthday", None, None, None),
    ]


def test_a_gifts_purchase_is_its_own_transaction_named_by_its_id(doe):
    """S7.8.1: a gift's cost linked to its transaction shows that one, among others."""
    card = new_account(doe.jane, name="Card", type="credit-card")
    add(doe.jane, card["id"], "-9.00", "2026-10-01", payee="Cafe")
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    g = gift(doe.jane, people=[doe.lisa], status="bought", occasionYear=2026, cost="35",
             transactionId=t["id"])  # fmt: skip
    assert g["paid"] == {
        "transactionId": t["id"],
        "date": "2026-10-09",
        "amount": "-35.00",
        "payee": "Michaels",
        "accountName": "Card",
    }
    items = doe.jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    r = remove(doe.jane, "Txn", next(x for x in items if x["id"] == t["id"]))
    assert r.status_code == 200, r.text
    [seen] = doe.jane.get("/ui/api/gifts").json()["items"]
    assert seen["paid"] is None


def test_a_gifts_document_is_read_with_what_each_reader_holds_of_it_and_its_link(doe):
    """S7.8.1, S9: a gift's document shows what the reader may do with it: its owner all of it,
    another giver of the plan writes it but doesn't delete it; and its link to the gift, as
    each may change it."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], status="given", occasionYear=2026)
    up = doe.jane.post(
        "/ui/api/documents", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    saved(change(doe.jane, "Gift", g, documentIds={"add": [up["id"]], "remove": []}))
    held = {}
    for who, c in (("jane", doe.jane), ("john", doe.john)):
        [d] = c.get("/ui/api/gifts").json()["items"][0]["documents"]
        held[who] = (d["access"], [(x["label"], x["access"]) for x in d["links"]])
    link = {"mine": False, "writable": True, "deletable": True, "shareable": False,
            "configurable": False}  # fmt: skip
    assert held == {
        "jane": (
            {"mine": True, "writable": True, "deletable": True, "shareable": True,
             "configurable": False},
            [("The gift Watercolor set", link)],
        ),
        "john": (
            {"mine": False, "writable": True, "deletable": False, "shareable": False,
             "configurable": False},
            [("The gift Watercolor set", link)],
        ),
    }  # fmt: skip


def test_a_direct_gifts_activity_is_its_makers_alone(doe):
    """S7.8.8: a direct gift's entries are its maker's: Jane reads hers, John none; the
    stored entry is hers."""
    import json

    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    gift(doe.jane, people=[doe.lisa], description="Kite")

    def texts(c):
        return [a["text"] for a in c.get("/ui/api/activity").json()["items"]]

    assert [x for x in texts(doe.jane) if "Kite" in x] == ["Jane added the gift “Kite”"]
    assert [x for x in texts(doe.john) if "Kite" in x] == []
    with doe.server.db.read(unscoped="test: the entry") as s:
        [a] = s.scalars(select(Activity).where(Activity.kind == "gift.made")).all()
        assert (a.actorId, a.ownerId, a.subjectKind, json.loads(a.detail)) == (
            doe.jane_id,
            doe.jane_id,
            None,
            {"gift": "Kite"},
        )


# ---- A plan's couple and its linked readers (S7.7.1, S7.8.5) ----


def test_a_wedding_plans_couple_is_married_to_each_other_not_to_anyone(doe):
    """S7.7.1: John is married, to Jane: John and Bart are no couple."""
    r = make(doe.jane, "GfPln", occasion="wedding", receivers=[doe.john_p, doe.bart])
    assert refused(r) == [("receivers", "receivers-not-couple")]


def test_a_linked_reader_is_refused_only_for_a_receiver_who_is_a_user_on_their_server(doe):
    """S7.8.5, S11.5.2: a plan for John, a user here, may go to Ann on a linked server; one
    for Lisa may too once Lisa's user there has been deleted."""
    from test_gift_edges import _linked

    from moolakata.ids import SYSTEM
    from moolakata.store.entities.users import User

    there = _linked(doe.server, "ann", "lisa")
    with doe.server.db.tx(unscoped="test: Lisa was their user, deleted since") as s:
        u = s.get(User, there["lisa"])
        u.personId = doe.lisa
        u.mark_deleted(SYSTEM, T0)
    plan(doe.jane, [doe.john_p], "holiday", holiday="christmas", readers=[there["ann"]])
    plan(doe.jane, [doe.lisa], readers=[there["ann"]])


# ---- A direct gift's occasion (S7.8.1) ----


@pytest.mark.parametrize(
    ("occasion", "name", "error"),
    [
        ("custom", "x" * 60, None),
        ("custom", "x" * 61, msg.text("occasion-name-too-long")),
        ("custom", " ", msg.text("occasion-name-required")),
        (
            "holiday:x:christmas",
            None,
            msg.text("occasion-invalid"),
        ),
        ("holiday:christmas", None, None),
    ],
)
def test_a_direct_gifts_occasion_is_named_up_to_60_or_a_shipped_holiday(doe, occasion, name, error):
    r = make(doe.jane, "Gift", description="Kite", people=[doe.lisa], occasion=occasion,
             occasionName=name)  # fmt: skip
    if error is None:
        assert r.status_code == 200, r.text
    else:
        assert [(e["field"], e["message"]) for e in r.json()["errors"]] == [("occasion", error)]


# ---- A gift's fields, each refused at itself with its words (S7.8.1-3, R3.11) ----


def _said_at(r) -> list[tuple[str, str, str]]:
    assert r.status_code in (403, 404, 409, 422), r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def test_a_gift_refused_at_several_fields_says_why_at_each(doe):
    """R3.11: every field refused at once, each with its code and words."""
    r = make(doe.jane, "Gift", description=" ", status="lost", people=[], cost="-1",
             link="nope", occasion="festivus")  # fmt: skip
    assert _said_at(r) == [
        ("description", "description-missing", table.text("description-missing")),
        ("status", "status-invalid", msg.text("status-invalid")),
        ("people", "people-missing", table.text("people-missing")),
        ("cost", "amount-invalid", msg.text("amount-invalid")),
        ("link", "link-invalid", msg.text("link-invalid")),
        (
            "occasion",
            "occasion-invalid",
            msg.text("occasion-invalid"),
        ),
    ]
    r = make(doe.jane, "Gift", description="Kite", people=[doe.lisa], status="given")
    assert _said_at(r) == [("occasionYear", "year-missing", msg.text("year-missing"))]
    r = make(doe.jane, "Gift", description="Kite", people=[doe.lisa], status="given",
             occasionYear=1899)  # fmt: skip
    assert _said_at(r) == [
        ("occasionYear", "year-invalid", msg.text("year-invalid", {"last": 2126}))
    ]


def test_a_gift_within_a_plan_is_refused_at_each_field_another_kind_has(doe):
    """S7.8.1, R3.11 (#755): within a plan a gift has no occasion of its own nor its name, is
    never received, and is for the plan's receivers alone; each refused at itself, beside the
    rest."""
    kim = person(doe.jane, "Kim Doe")
    p = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas")
    r = make(doe.jane, "Gift", description=" ", planId=p["id"], people=[doe.bart, kim],
             occasion="birthday", occasionName="Party", status="received",
             occasionYear=2025, receivers=[doe.jane_id])  # fmt: skip
    assert _said_at(r) == [
        ("description", "description-missing", msg.text("description-missing")),
        ("occasion", "field-not-of-kind", msg.text("field-not-of-kind")),
        ("occasionName", "field-not-of-kind", msg.text("field-not-of-kind")),
        ("status", "received-gift-in-plan", msg.text("received-gift-in-plan")),
        (
            "people",
            "receivers-not-of-plan",
            msg.text("receivers-not-of-plan", {"names": "Bart Doe and Kim Doe", "n": 2}),
        ),
    ]


@pytest.mark.parametrize("cost", ["0", "0.50"])
def test_a_gifts_cost_is_zero_or_more(doe, cost):
    """S7.8.1: a gift that cost nothing, or less than a dollar, has that cost."""
    g = gift(doe.jane, people=[doe.lisa], status="given", occasionYear=2026, cost=cost)
    assert g["cost"] == f"{float(cost):.2f}"


def test_a_gift_kept_by_its_maker_out_of_its_plan_is_forbidden_to_another_giver(doe):
    """S7.8.1: only its maker takes a gift out of its plan; another giver is forbidden (403)."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    [seen] = doe.john.get("/ui/api/gifts").json()["items"]
    r = change(doe.john, "Gift", seen, planId=None)
    assert r.status_code == 403, r.text


def test_a_gifts_purchase_needs_write_on_its_account_when_linked_and_not_after(doe):
    """S7.8.1: linking a purchase needs write on its account, read alone is refused; a gift
    keeping the purchase it has is changed by a giver who can't write that account, and
    unlinked by its maker."""
    from edits import share

    card = new_account(doe.jane, name="Card", type="credit-card")
    cats = {c["name"]: c["id"] for c in doe.jane.get("/ui/api/categories").json()["items"]}
    # Already categorized, so linking it writes nothing to it: the check is the save's own.
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", payee="Michaels",
            categoryId=cats["Gifts"])  # fmt: skip
    assert share(doe.jane, "account", card["id"], users={doe.john_id: "read"}).status_code == 200
    r = make(doe.john, "Gift", description="Kite", people=[doe.lisa], status="bought",
             occasionYear=2026, transactionId=t["id"])  # fmt: skip
    assert r.status_code == 403, r.text
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("share-read-only", msg.text("share-read-only", {"what": "account"}))
    ]
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], status="bought", occasionYear=2026,
             cost="35", transactionId=t["id"])  # fmt: skip
    [seen] = doe.john.get("/ui/api/gifts").json()["items"]
    seen = saved(change(doe.john, "Gift", seen, description="Red kite"))
    g = saved(change(doe.jane, "Gift", seen, transactionId=None))
    assert (g["description"], g["paid"]) == ("Red kite", None)


def test_linking_a_purchase_that_isnt_there_says_so(doe):
    from edits import new_id

    r = make(doe.jane, "Gift", description="X", people=[doe.lisa], status="bought",
             occasionYear=2026, transactionId=new_id("Txn"))  # fmt: skip
    assert _said_at(r) == [
        ("transactionId", "transaction-not-found", msg.text("transaction-not-found"))
    ]


def test_a_gift_keeps_a_store_trimmed_blanks_as_none_and_a_thank_you_only_once_received(doe):
    """S7.8.1, S7.8.3: a store is kept trimmed and a blank store or note is none; a thank-you
    is kept on a received gift (restated from lane 8's test for the rewritten check)."""

    def kept(**kw):
        g = gift(doe.jane, people=[doe.lisa], **kw)
        return {k: g[k] for k in ("occasion", "occasionYear", "store", "notes", "thankYou")}

    none = {"occasion": None, "occasionYear": None, "store": None, "notes": None,
            "thankYou": False}  # fmt: skip
    assert kept(store="  Michaels ", notes="") == {**none, "store": "Michaels"}
    assert kept(store="   ", notes="Wrap it") == {**none, "notes": "Wrap it"}
    got = {"occasionYear": 2025, "receivers": [doe.jane_id]}
    assert kept(status="received", **got) == {**none, "occasionYear": 2025}
    assert kept(status="received", thankYou=True, **got) == {
        **none,
        "occasionYear": 2025,
        "thankYou": True,
    }


# ---- Who changes a gift, and a received gift's receivers (S7.8.1, S7.8.3) ----


def test_a_gift_in_a_plan_one_doesnt_give_in_is_no_such_plan(doe):
    p = plan(doe.jane, [doe.lisa])
    r = make(doe.john, "Gift", description="X", planId=p["id"], people=[doe.lisa])
    assert (r.status_code, _said_at(r)) == (
        404,
        [("planId", "gift-plan-not-found", msg.text("gift-plan-not-found"))],
    )


def test_a_gift_one_neither_writes_nor_received_is_not_found_to_change(doe, server):
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    g = gift(doe.jane, people=[doe.lisa])
    r = change(dave, "Gift", g, description="Mine now")
    assert r.status_code == 404, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        (None, "resource-not-found", msg.text("resource-not-found"), g["id"])
    ]


def test_a_received_gifts_receivers_are_its_recorder_and_active_local_users_with_why(doe):
    """S7.8.3: its recorder is one of them; another is an active user of this household, not a
    linked server's; a receiver it names already stays though no longer active (R3.14)."""
    from test_gift_edges import _linked

    from moolakata.store.entities.users import User

    there = _linked(doe.server, "ann")
    gran = person(doe.jane, "Candace Doe")
    base = {"description": "Scarf", "people": [gran], "status": "received", "occasionYear": 2025}
    r = make(doe.jane, "Gift", **base, receivers=[doe.john_id])
    assert _said_at(r) == [
        ("receivers", "receivers-without-recorder", msg.text("receivers-without-recorder"))
    ]
    r = make(doe.jane, "Gift", **base, receivers=[doe.jane_id, there["ann"]])
    assert _said_at(r) == [("receivers", "receiver-invalid", msg.text("receiver-invalid"))]
    g = gift(doe.jane, **base, receivers=[doe.jane_id])
    r = change(doe.jane, "Gift", g, receivers={"add": [there["ann"]], "remove": []})
    assert _said_at(r) == [("receivers", "receiver-invalid", msg.text("receiver-invalid"))]
    g = gift(doe.jane, **base, receivers=[doe.jane_id, doe.john_id])
    with doe.server.db.tx(unscoped="test: John leaves") as s:
        s.get(User, doe.john_id).active = False
    assert saved(change(doe.jane, "Gift", g, description="Wool scarf"))["receivers"] == [
        doe.jane_id,
        doe.john_id,
    ]


def test_a_purchase_linked_by_a_giver_is_recorded_for_its_accounts_owner(doe):
    """S7.8.1: linking a purchase is recorded in Activity, the account's owner's entry."""
    from edits import share
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    card = new_account(doe.jane, name="Card", type="credit-card")
    assert share(doe.jane, "account", card["id"], users={doe.john_id: "write"}).status_code == 200
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    gift(doe.john, people=[doe.lisa], status="bought", occasionYear=2026, cost="35",
         transactionId=t["id"])  # fmt: skip
    with doe.server.db.read(unscoped="test: the entry") as s:
        rows = s.scalars(select(Activity).where(Activity.kind == "gift.purchase-linked")).all()
        got = [(a.actorId, a.subjectKind, a.subjectId, a.ownerId) for a in rows]
    assert got == [(doe.john_id, "account", card["id"], doe.jane_id)]


def test_a_linked_reader_of_a_plan_changes_none_of_its_gifts(doe):
    """S7.8.5, S11.5: a plan's linked reader reads its gifts and changes none: a gift they
    read is not found to change (stated directly: a linked server's user saves nothing here)."""
    from types import SimpleNamespace

    from test_gift_edges import _linked

    from moolakata.errors import Problem
    from moolakata.ui.gifts import _gift_editable

    there = _linked(doe.server, "ann")
    p = plan(doe.jane, [doe.lisa], readers=[there["ann"]])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    with doe.server.db.read(user=there["ann"]) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=there["ann"]))
        with pytest.raises(Problem) as e:
            _gift_editable(ctx, g["id"])
    assert (e.value.status, e.value.code) == (404, "resource-not-found")


# ---- What Activity keeps of a gift's changes (S7.8.8) ----


def _entries(server, *kinds: str) -> list[tuple]:
    """The stored entries of these kinds, oldest first: who did it, whose or what about, and
    the detail kept (S10.8)."""
    import json

    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    with server.db.read(unscoped="test: the entries") as s:
        rows = s.scalars(select(Activity).where(Activity.kind.in_(kinds))).all()
        return [
            (a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId, json.loads(a.detail))
            for a in sorted(rows, key=lambda a: (a.at, a.id))
        ]


def test_a_receiver_ticking_a_thank_you_is_kept_as_the_recorders_entry(doe):
    """S7.8.3, S7.8.8: John, who received the scarf with Jane, ticks its thank-you: the entry
    is the recorder's, John its actor, naming the thank-you alone; he changes nothing else."""
    gran = person(doe.jane, "Candace Doe")
    gift(doe.jane, people=[gran], description="Scarf", status="received", occasionYear=2025,
         receivers=[doe.jane_id, doe.john_id])  # fmt: skip
    [his] = doe.john.get("/ui/api/gifts").json()["items"]
    r = change(doe.john, "Gift", his, notes="Lovely")
    assert _said_at(r) == [("notes", "recorder-only", msg.text("recorder-only"))]
    saved(change(doe.john, "Gift", his, thankYou=True))
    assert _entries(doe.server, "gift.changed") == [
        ("gift.changed", doe.john_id, None, None, doe.jane_id,
         {"gift": "Scarf", "changes": [["the thank-you", None, None]]}),
    ]  # fmt: skip


def test_a_purchase_linked_in_a_later_save_is_put_under_gifts_and_recorded(doe):
    """S7.8.1, S7.8.4: a gift's cost linked to a purchase when changed, as when made: the
    purchase goes under Gifts and the link is recorded for the account's owner."""
    card = new_account(doe.jane, name="Card", type="credit-card")
    t = add(doe.jane, card["id"], "-35.00", "2026-10-09", payee="Michaels")
    g = gift(doe.jane, people=[doe.lisa], status="bought", occasionYear=2026, cost="35")
    saved(change(doe.jane, "Gift", g, transactionId=t["id"]))
    items = doe.jane.get("/ui/api/transactions", params={"account": card["id"]}).json()["items"]
    cats = {c["id"]: c["name"] for c in doe.jane.get("/ui/api/categories").json()["items"]}
    assert cats[next(x for x in items if x["id"] == t["id"])["categoryId"]] == "Gifts"
    assert _entries(doe.server, "gift.purchase-linked") == [
        ("gift.purchase-linked", doe.jane_id, "account", card["id"], doe.jane_id, {})
    ]


def test_a_gifts_people_changed_are_kept_by_name(doe):
    """S7.8.8: who a gift is for, as it was and became, by name."""
    g = gift(doe.jane, people=[doe.lisa], description="Kite")
    clock.fix(T0 + dt.timedelta(seconds=1))  # Bart added after Lisa, so named after her
    try:
        saved(change(doe.jane, "Gift", g, people={"add": [doe.bart], "remove": []}))
    finally:
        clock.fix(T0)
    [(*_, detail)] = _entries(doe.server, "gift.changed")
    assert detail == {
        "gift": "Kite",
        "changes": [["who it is for", "Lisa Doe", "Lisa Doe, Bart Doe"]],
    }


def test_a_gift_put_into_moved_between_and_taken_out_of_plans_is_kept_for_each(doe):
    """S7.8.1, S7.8.8: a direct gift put into a plan is that plan's entry and its maker's own;
    moved to another, taken out of the one and put into the other; taken out to none, the
    plan's entry and its maker's. A move names no change of its own besides."""
    a = plan(doe.jane, [doe.lisa])
    b = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas")
    g = gift(doe.jane, people=[doe.lisa], description="Kite")
    g = saved(change(doe.jane, "Gift", g, planId=a["id"]))
    g = saved(change(doe.jane, "Gift", g, planId=b["id"]))
    saved(change(doe.jane, "Gift", g, planId=None))
    j, bday, xmas = doe.jane_id, "Lisa Doe's birthday", "Christmas: Lisa Doe"
    assert _entries(doe.server, "gift.put-in", "gift.taken-out", "gift.changed") == [
        ("gift.put-in", j, "gift-plan", a["id"], None, {"plan": bday, "gift": "Kite"}),
        ("gift.put-in", j, None, None, j, {"gift": "Kite", "plan": bday}),
        ("gift.taken-out", j, "gift-plan", a["id"], None, {"plan": bday, "gift": "Kite"}),
        ("gift.put-in", j, "gift-plan", b["id"], None, {"plan": xmas, "gift": "Kite"}),
        ("gift.taken-out", j, "gift-plan", b["id"], None, {"plan": xmas, "gift": "Kite"}),
        ("gift.taken-out", j, None, None, j, {"gift": "Kite", "plan": xmas}),
    ]
