"""Gift plans over time and across: upcoming occasions from the plans one gives in, their lead
time's alert and Dashboard line (S7.7.3), Activity seen by a plan's givers (S7.8.8), and a
plan's linked readers (S7.8.5, S11.5)."""

import pytest
from conftest import make_user, sign_in
from edits import change, make, remove, saved
from kept_words import told
from sqlalchemy import select
from test_gift_plan_save import doe, frozen, gift, person, plan, read, refused

from moolakata import alerts, ids
from moolakata.ids import SYSTEM
from moolakata.store.entities.users import User

__all__ = ["doe", "frozen"]  # the fixtures, used by name


def upcoming(c) -> list[dict]:
    return c.get("/ui/api/gifts/upcoming").json()["items"]


def occasions(server) -> dict[str, list[tuple]]:
    """The open occasion alerts, by user, as their titles' and abouts' codes and values
    (S17.3.11): the words are test_messages' to check."""
    from moolakata.store.entities.alerts import Alert

    out: dict[str, list[str]] = {}
    with server.db.read(unscoped="test: the alerts") as s:
        for a in s.scalars(select(Alert).where(Alert.kind == "occasion")):
            if a.resolvedAt is None:
                out.setdefault(a.userId, []).append(
                    (told(alerts.title_of(a)), told(alerts.about_of(a)))
                )
    return out


# ---- Upcoming occasions and their reminder (S7.7.3) ----


def test_upcoming_lists_each_plan_given_in_with_what_each_receiver_lacks(doe):
    """Christmas for Lisa and Bart is 75 days off, past the 60; Lisa's birthday is in 9 days,
    inside its lead time."""
    bday = plan(doe.jane, [doe.lisa], budget="300", givers=[doe.jane_id, doe.john_id])
    xmas = plan(doe.jane, [doe.lisa, doe.bart], "holiday", holiday="thanksgiving")
    gift(doe.jane, planId=xmas["id"], people=[doe.lisa], description="Pie dish",
         status="bought", occasionYear=2026, cost="20")  # fmt: skip
    gift(doe.jane, planId=xmas["id"], people=[doe.lisa], description="Idea")
    plan(doe.jane, [doe.bart], "holiday", holiday="christmas")
    got = [
        (u["title"], u["days"], u["inLead"], u["budget"], u["planned"], u["missing"])
        for u in upcoming(doe.jane)
    ]
    assert got == [
        ("Lisa Doe's birthday", 9, True, "300.00", "0.00", "no gift yet"),
        (
            "Thanksgiving: Bart Doe and Lisa Doe",
            46,
            False,
            None,
            "20.00",
            "Bart Doe: no gift yet · Lisa Doe: 1 bought",
        ),
    ]
    assert [u["title"] for u in upcoming(doe.john)] == ["Lisa Doe's birthday"]
    assert [u["planId"] for u in upcoming(doe.jane)] == [bday["id"], xmas["id"]]


def test_the_last_day_counted_is_the_sixtieth(doe):
    for day, shown in ((10, True), (11, False)):  # 60 and 61 days from Oct 11
        p = plan(doe.jane, [doe.lisa], "custom", name=f"Day {day}", month=12, day=day)
        assert (p["id"] in [u["planId"] for u in upcoming(doe.jane)]) is shown


def test_a_plans_lead_time_alerts_each_giver_and_shows_on_their_dashboard(doe, server):
    """Inside its lead time with a receiver nothing is bought for: an alert to each giver, a
    line on each one's Dashboard, a badge on Gifts; the receiver gets none. Something bought
    for each receiver ends it."""
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id], leadDays=10)
    alerts.evaluate(server)
    title = ("headline.gift-title", {"name": "Lisa Doe's birthday", "days": 9})
    alert = (title, ("alert.gift-about", {"missing": "no gift yet"}))
    assert occasions(server) == {doe.jane_id: [alert], doe.john_id: [alert]}
    for c in (doe.jane, doe.john):
        dash = [
            a for a in c.get("/ui/api/dashboard").json()["attention"] if a["kind"] == "occasion"
        ]
        assert [(told(a["text"]), a["link"]) for a in dash] == [
            (
                (
                    "headline.gift-due",
                    {"days": 9, "missing": "no gift yet", "name": "Lisa Doe's birthday"},
                ),
                f"/ui/gifts/plans/{p['id']}",
            )
        ]
        assert c.get("/ui/api/badges").json().get("gifts") == 1
    g = gift(doe.john, planId=p["id"], people=[doe.lisa], status="planned", occasionYear=2026)
    alerts.evaluate(server)
    assert occasions(server)[doe.jane_id] == [
        (title, ("alert.gift-about", {"missing": "1 planned, nothing bought"}))
    ]
    saved(change(doe.john, "Gift", g, status="bought", cost="35"))
    alerts.evaluate(server)
    assert occasions(server) == {}
    assert doe.jane.get("/ui/api/badges").json().get("gifts") is None


def test_outside_its_lead_time_a_plan_raises_nothing(doe, server):
    plan(doe.jane, [doe.lisa], leadDays=8)  # 9 days off
    alerts.evaluate(server)
    assert occasions(server) == {}
    assert upcoming(doe.jane)[0]["inLead"] is False


def test_a_direct_gift_a_person_without_a_plan_and_a_past_plan_raise_nothing(doe, server):
    gift(doe.jane, people=[doe.lisa], description="Direct", occasion="birthday")
    sam = person(doe.jane, "Sam Lee", "male", birthMonth=10, birthDay=15)
    plan(doe.jane, [sam])
    r = remove(doe.jane, "Persn", doe.jane.get(f"/ui/api/persons/{sam}").json())
    assert r.status_code == 200, r.text
    alerts.evaluate(server)
    assert upcoming(doe.jane) == [] and occasions(server) == {}


def test_a_receiver_is_never_reminded_of_their_own_occasion(doe, server):
    plan(doe.jane, [doe.john_p], "custom", name="Promotion", month=10, day=12)
    alerts.evaluate(server)
    assert list(occasions(server)) == [doe.jane_id]
    assert upcoming(doe.john) == []


# ---- Activity (S7.8.8) ----


def texts(c, **params) -> list[str]:
    return [a["text"] for a in c.get("/ui/api/activity", params=params).json()["items"]]


def test_a_plans_changes_are_seen_by_its_givers_with_what_they_were_and_became(doe, server):
    make_user(server, "dave", sex="male")
    dave = sign_in(server, "dave")
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id], budget="300")
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    g = saved(change(doe.john, "Gift", g, status="bought", occasionYear=2026, cost="35"))
    saved(change(doe.jane, "GfPln", read(doe.jane, p["id"]), leadDays=7))
    assert remove(doe.jane, "Gift", g).status_code == 200
    want = [
        "Jane deleted the gift “Kite” in Lisa Doe's birthday",
        "Jane changed the lead time from 14 to 7 of the gift plan Lisa Doe's birthday",
        "John changed the status from idea to bought, the year from none to 2026 and the cost "
        "of the gift “Kite” in Lisa Doe's birthday",
        "Jane added the gift “Kite” in Lisa Doe's birthday",
        "Jane set the budget from 2026 of the gift plan Lisa Doe's birthday",
        "Jane made the gift plan Lisa Doe's birthday",
    ]
    for c in (doe.jane, doe.john):
        assert texts(c, plan=p["id"]) == want
    assert texts(dave, plan=p["id"]) == []
    assert not any("35" in t for t in want), "never an amount (R3.8)"


def test_moving_a_gift_is_an_entry_of_each_plan_and_of_its_maker(doe):
    a = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    b = plan(doe.jane, [doe.lisa], "holiday", holiday="christmas")
    g = gift(doe.jane, people=[doe.lisa], description="Kite")
    g = saved(change(doe.jane, "Gift", g, planId=a["id"]))
    g = saved(change(doe.jane, "Gift", g, planId=b["id"]))
    assert texts(doe.john, plan=a["id"])[:2] == [
        "Jane took the gift “Kite” out of Lisa Doe's birthday",
        "Jane put the gift “Kite” into Lisa Doe's birthday",
    ]
    assert texts(doe.jane, plan=b["id"])[0] == "Jane put the gift “Kite” into Christmas: Lisa Doe"
    assert texts(doe.john, plan=b["id"]) == []
    mine = texts(doe.jane)
    assert "Jane added the gift “Kite”" in mine
    assert "Jane put the gift “Kite” into Lisa Doe's birthday" in mine


def test_a_direct_gifts_entries_are_its_makers_and_a_receivers_never_any(doe):
    gift(doe.jane, people=[doe.john_p], description="Socks")
    p = plan(doe.jane, [doe.john_p])
    gift(doe.jane, planId=p["id"], people=[doe.john_p], description="Watch")
    assert not any("Socks" in t or "Watch" in t or "gift plan" in t for t in texts(doe.john))
    assert "Jane added the gift “Socks”" in texts(doe.jane)


def test_a_giver_who_leaves_no_longer_sees_the_plans_later_entries(doe):
    p = plan(doe.jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    saved(change(doe.john, "GfPln", read(doe.john, p["id"]),
                 givers={"add": [], "remove": [doe.john_id]}))  # fmt: skip
    gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    assert texts(doe.john, plan=p["id"]) == [
        "John changed the givers from Jane, John to Jane of the gift plan Lisa Doe's birthday"
    ]


# ---- Linked readers (S7.8.5, S11.5) ----


def _linked(server, *names: str) -> dict[str, str]:
    """A linked server with these users; their ids here, by name."""
    from moolakata.links import manage
    from moolakata.store.entities.links import Link

    with server.db.tx(unscoped="test: a linked server's users") as s:
        link = Link(createdById=SYSTEM, id=ids.new_id("Link"), state="active", role="inviter",
                    address="https://roe.example", peerName="roe")  # fmt: skip
        s.add(link)
        s.flush()
        users = [{"id": f"r-{n}", "username": n, "displayName": n.title(), "sex": "female"}
                 for n in names]  # fmt: skip
        manage.apply_directory(s, link, {"users": users})
        rows = s.scalars(select(User).where(User.linkId == link.id)).all()
        return {"link": link.id, **{u.username: u.id for u in rows}}


def _sent(server, link_id: str):
    from moolakata.links import serve

    return serve.work_out(server, link_id)


def test_a_plan_goes_to_the_linked_readers_it_names_with_its_gifts(doe):
    there = _linked(doe.server, "ann", "bob")
    p = plan(doe.jane, [doe.lisa], readers=[there["ann"]], givers=[doe.jane_id, doe.john_id])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], description="Kite")
    gift(doe.jane, people=[doe.lisa], description="Direct")
    items, docs = _sent(doe.server, there["link"])
    it = items[p["id"]]
    assert (it.kind, it.name, it.ownerName, it.viewers, it.includeReceipts) == (
        "gift-plan",
        "Lisa Doe's birthday",
        "Jane and John",
        {"r-ann"},
        False,
    )
    sent = docs[(p["id"], f"/gifts?plan={p['id']}", "r-ann")]
    assert [x["id"] for x in sent["items"]] == [g["id"]]
    assert (p["id"], "", "r-ann") in docs
    assert (p["id"], f"/gift-plans/{p['id']}/years", "r-ann") in docs


def test_a_plans_gifts_documents_cross_only_with_include_receipts(doe):
    there = _linked(doe.server, "ann")
    p = plan(doe.jane, [doe.lisa], readers=[there["ann"]])
    g = gift(doe.jane, planId=p["id"], people=[doe.lisa], status="given", occasionYear=2026)
    up = doe.jane.post(
        "/ui/api/documents", files={"file": ("r.pdf", b"%PDF-1.4 r", "application/pdf")}
    ).json()
    saved(change(doe.jane, "Gift", g, documentIds={"add": [up["id"]], "remove": []}))
    path = (p["id"], f"/gifts?plan={p['id']}", "r-ann")
    assert _sent(doe.server, there["link"])[1][path]["items"][0]["documents"] == []
    saved(change(doe.jane, "GfPln", read(doe.jane, p["id"]), includeReceipts=True))
    docs = _sent(doe.server, there["link"])[1]
    assert [d["id"] for d in docs[path]["items"][0]["documents"]] == [up["id"]]


def test_a_plan_never_goes_to_a_server_one_of_its_receivers_is_a_user_of(doe):
    """S7.8.5, S11.5.2: Lisa is a user there (her person joined to its user): a plan for her
    is refused a reader on that server, and one for Bart stops going once he is one too."""
    there = _linked(doe.server, "ann", "lisa", "bart")
    with doe.server.db.tx(unscoped="test: Lisa is their user") as s:
        s.get(User, there["lisa"]).personId = doe.lisa
    r = make(doe.jane, "GfPln", occasion="birthday", receivers=[doe.lisa], readers=[there["ann"]])
    assert refused(r) == [("readers", "reader-is-receiver")]
    p = plan(doe.jane, [doe.bart], readers=[there["ann"]])
    assert p["id"] in _sent(doe.server, there["link"])[0]
    r = change(doe.jane, "GfPln", p, receivers={"add": [doe.lisa], "remove": []},
               occasion="holiday", holiday="christmas")  # fmt: skip
    assert refused(r) == [("readers", "reader-is-receiver")]
    with doe.server.db.tx(unscoped="test: Bart joins as their user") as s:
        s.get(User, there["bart"]).personId = doe.bart
    assert p["id"] not in _sent(doe.server, there["link"])[0]


def test_a_linked_reader_is_a_linked_servers_user_and_a_giver_a_local_one(doe):
    there = _linked(doe.server, "ann")
    r = make(doe.jane, "GfPln", occasion="birthday", receivers=[doe.lisa],
             readers=[doe.john_id])  # fmt: skip
    assert refused(r) == [("readers", "reader-invalid")]
    r = make(doe.jane, "GfPln", occasion="birthday", receivers=[doe.lisa],
             givers=[doe.jane_id, there["ann"]])  # fmt: skip
    assert refused(r) == [("givers", "giver-invalid")]


@pytest.mark.parametrize("count", [0, 1, 3])
def test_a_plans_gifts_cross_whatever_their_number(doe, count):
    there = _linked(doe.server, "ann")
    p = plan(doe.jane, [doe.lisa], readers=[there["ann"]])
    for n in range(count):
        gift(doe.jane, planId=p["id"], people=[doe.lisa], description=f"Gift {n}")
    docs = _sent(doe.server, there["link"])[1]
    assert len(docs[(p["id"], f"/gifts?plan={p['id']}", "r-ann")]["items"]) == count


def test_a_deleted_plans_entries_still_name_it_as_it_was(doe):
    """S7.8.8: an entry names its plan as it was named then, though the plan has gone or its
    receivers changed since."""
    p = plan(doe.jane, [doe.lisa])
    p = saved(change(doe.jane, "GfPln", p, receivers=[doe.bart]))
    assert remove(doe.jane, "GfPln", p).status_code == 200
    assert texts(doe.jane)[:3] == [
        "Jane deleted the gift plan Bart Doe's birthday",
        "Jane changed the receivers from Lisa Doe to Bart Doe of the gift plan Bart Doe's birthday",
        "Jane made the gift plan Lisa Doe's birthday",
    ]
