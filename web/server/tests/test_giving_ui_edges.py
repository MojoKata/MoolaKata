"""Charitable giving's screens at their edges (requirements S7.9, S10.3): a donation read back
counted as its own year's plan says, the refusals of what is added to a plan shown and of a
plan or donation changed by someone who may not, what a writer reads back, the activity a
donation leaves, a donation's documents as its draft changes them, and what else of a recorded
donation changes after the fact."""

from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import _save, change, giving_plan, make, remove, saved, share
from test_accounts import new_account
from test_giving import T0, org

from moolakata import clock
from moolakata import words as msg


@pytest.fixture
def jane(server):
    clock.fix(T0)
    make_user(server, "jane")
    yield sign_in(server, "jane")
    clock.fix(None)


def _john(server):
    make_user(server, "john")
    john = sign_in(server, "john")
    return john, john.get("/ui/api/session").json()["user"]["id"]


def refused(r, field, code, words, status=422):
    assert r.status_code == status, r.text
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (field, code, words)


def made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def test_a_donation_read_back_counts_as_its_owners_plan_for_its_year(jane):
    """S7.9.4: a grant from a fund counts when the plan of its year counts funds as they
    grant; the owner's plan for another year, counting them when funded, says nothing about it."""
    saved(giving_plan(jane, 2027, targetKind="amount", amount="100", dafCounted="funded"))
    saved(giving_plan(jane, 2026, targetKind="amount", amount="100", dafCounted="granted"))
    food = org(jane, "Food Bank")
    fund = new_account(jane, name="Giving fund", type="daf")
    g = made(make(jane, "Dnatn", date="2026-04-01", kind="daf-grant", organizationId=food["id"],
                  dafAccountId=fund["id"], amount="300"))  # fmt: skip
    assert g["counted"] is True
    # Without a plan that year, a grant waits for nothing: the fund counted when funded.
    g = made(make(jane, "Dnatn", date="2025-04-01", kind="daf-grant", organizationId=food["id"],
                  dafAccountId=fund["id"], amount="300"))  # fmt: skip
    assert g["counted"] is False


def test_a_reader_of_a_donation_is_told_he_may_not_change_it(server, jane):
    """S10.3.2: a giving plan shared to read shows its donations; changing one is refused."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "read"})
    food = org(jane, "Food Bank")
    d = made(make(jane, "Dnatn", date="2026-03-02", kind="cash", organizationId=food["id"],
                  amount="20"))  # fmt: skip
    refused(change(john, "Dnatn", d, acknowledged=True), None, "share-read-only",
            msg.text("share-read-only", {"what": "donation"}), 403)  # fmt: skip


def test_a_donation_names_none_of_its_owners_organizations_once_deleted(jane):
    """S7.9.5: an organization deleted is no longer one to give to."""
    food = org(jane, "Food Bank")
    assert remove(jane, "Orgzn", food).status_code == 200
    refused(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                 amount="50"), "organizationId", "organization-unknown",
            msg.text("organization-unknown"))  # fmt: skip


def test_a_donation_names_an_organization_of_its_own_giving_not_one_of_a_plan_it_reads(
    server, jane
):
    """S7.9.1: John reads Jane's plan and its organizations; his own donation is to one of
    his, so hers is refused at its field, recorded or changed."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "read"})
    food = org(jane, "Food Bank")
    shelter = org(john, "Night Shelter")
    cash = {"date": "2026-03-01", "kind": "cash", "amount": "25"}
    refused(make(john, "Dnatn", organizationId=food["id"], **cash), "organizationId",
            "organization-unknown", msg.text("organization-unknown"))  # fmt: skip
    d = made(make(john, "Dnatn", organizationId=shelter["id"], **cash))
    refused(change(john, "Dnatn", d, organizationId=food["id"]), "organizationId",
            "organization-unknown", msg.text("organization-unknown"))  # fmt: skip


def test_a_plan_changed_is_one_the_caller_reads_and_not_deleted_whatever_the_session(server, jane):
    """S10.3: the plan a change reads is refused as not found when the caller holds nothing on
    it or it is deleted, though the session reading it (here the server's) shows it."""
    from moolakata.errors import Problem
    from moolakata.ui.giving import _gplan_editable

    john, _ = _john(server)
    his = saved(giving_plan(john, 2026, percent="5"))
    mine = saved(giving_plan(jane, 2026, percent="10"))
    assert remove(jane, "GvPln", mine).status_code == 200
    jane_id = jane.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(unscoped="test: every plan, as the server reads them") as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=jane_id))
        for plan in (his, mine):
            with pytest.raises(Problem) as e:
                _gplan_editable(ctx, plan["id"])
            assert (e.value.status, e.value.code, e.value.detail) == (
                404,
                "resource-not-found",
                msg.text("resource-not-found"),
            )


def test_nothing_is_added_to_a_plan_shared_to_read(server, jane):
    """S7.9.1, S10.3.1: a reader adds no organization and no donation to the plan he reads."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "read"})
    refused(make(john, "Orgzn", name="Food Bank", planId=hers["id"]), None, "read-only",
            msg.text("read-only"), 403)  # fmt: skip
    shelter = org(john, "Night Shelter")
    refused(make(john, "Dnatn", date="2026-03-02", kind="cash", organizationId=shelter["id"],
                 amount="10", planId=hers["id"]), None, "read-only",
            msg.text("read-only"), 403)  # fmt: skip


def test_a_donation_added_to_a_plan_shown_is_in_the_plans_year(server, jane):
    """S7.9.1: what a writer adds to a plan is dated in its year, the refusal naming it."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    food = org(jane, "Food Bank")
    refused(make(john, "Dnatn", date="2025-12-31", kind="cash", organizationId=food["id"],
                 amount="5", planId=hers["id"]), "date", "date-outside-plan",
            msg.text("date-outside-plan", {"year": 2026}))  # fmt: skip


def test_a_plan_neither_shared_nor_there_is_not_found_to_change(server, jane):
    """S10.3: a plan the caller doesn't read, or one deleted, is not found, never saying
    whether it exists."""
    john, _ = _john(server)
    his = saved(giving_plan(john, 2026, percent="5"))
    refused(
        change(jane, "GvPln", his, percent="1"),
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
        404,
    )
    mine = saved(giving_plan(jane, 2026, percent="10"))
    assert remove(jane, "GvPln", mine).status_code == 200
    refused(
        change(jane, "GvPln", mine, percent="1"),
        None,
        "resource-not-found",
        msg.text("resource-not-found"),
        404,
    )


def test_a_plan_a_writer_changes_reads_back_with_what_he_holds(server, jane):
    """S10.3.2: a writer changes the plan shared with him and reads it back as his share
    allows, not as its owner."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    assert hers["access"]["mine"] and hers["access"]["shareable"]
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    p = saved(change(john, "GvPln", hers, percent="12"))
    assert p["percent"] == "12.00"
    assert p["access"]["writable"] and not p["access"]["mine"]
    assert not p["access"]["shareable"]


def test_a_donation_recorded_into_a_plan_is_its_owners_activity_and_its_recorders(server, jane):
    """S10.8: recording a donation is an entry naming who recorded it, seen by them and by
    whose giving it is."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    food = org(jane, "Food Bank")
    made(make(john, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
              amount="30", planId=hers["id"]))  # fmt: skip
    for c in (jane, john):
        seen = [
            (a["kind"], a["actorId"], a["text"])
            for a in c.get("/ui/api/activity").json()["items"]
            if a["kind"].startswith("donation")
        ]
        assert seen == [("donation.recorded", john_id, "John recorded a donation")]


def test_a_document_taken_off_a_donation_is_no_longer_kept_with_it(jane):
    """S9.6, S7.9.2: the draft's set of documents is the donation's: one taken away is
    detached, the one left stays."""
    food = org(jane, "Food Bank")
    rids = [
        jane.post(
            "/ui/api/documents", files={"file": (f"{n}.pdf", b"%PDF-1.4 " + n, "application/pdf")}
        ).json()["id"]
        for n in (b"one", b"two")
    ]
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="300", documentIds=rids))  # fmt: skip
    saved(change(jane, "Dnatn", d, documentIds={"add": [], "remove": [rids[0]]}))

    def kept(rid):
        links = jane.get(f"/ui/api/documents/{rid}").json()["links"]
        return [(x["kind"], x["itemId"]) for x in links]

    assert kept(rids[0]) == []
    assert kept(rids[1]) == [("donation", d["id"])]


def test_a_donation_sent_back_with_its_amount_unchanged_is_not_refused(jane):
    """S7.9.2: a recorded donation's amount is fixed; a draft that sends it as it is changes
    nothing fixed."""
    food = org(jane, "Food Bank")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="300"))  # fmt: skip
    op = {"op": "update", "entity": "Dnatn", "id": d["id"], "version": d["version"],
          "fields": {"amount": "300.00", "notes": "Spring drive"}}  # fmt: skip
    d = saved(_save(jane, op, False))
    assert d["notes"] == "Spring drive"
    refused(change(jane, "Dnatn", d, amount="301"), "amount", "donation-fixed",
            msg.text("donation-fixed"))  # fmt: skip


def test_a_change_naming_the_plan_shown_moves_nothing_and_is_not_refused(server, jane):
    """S7.9.1, S7.9.2: the plan shown says where a donation is added; on a change it names
    nothing to change, so a writer's change sent with it saves its after-the-fact fields."""
    john, john_id = _john(server)
    hers = saved(giving_plan(jane, 2026, percent="10"))
    share(jane, "giving-plan", hers["id"], users={john_id: "write"})
    food = org(jane, "Food Bank")
    d = made(make(john, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="30", planId=hers["id"]))  # fmt: skip
    d = saved(change(john, "Dnatn", d, planId=hers["id"], notes="Spring drive"))
    assert d["notes"] == "Spring drive"


def test_a_donations_notes_change_after_the_fact_and_blank_ones_are_none(jane):
    """S7.9.2: notes are among what changes once a donation is recorded; cleared, it has none."""
    food = org(jane, "Food Bank")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="30"))  # fmt: skip
    d = saved(change(jane, "Dnatn", d, notes="Spring drive"))
    assert d["notes"] == "Spring drive"
    d = saved(change(jane, "Dnatn", d, notes=""))
    assert d["notes"] is None


def test_only_a_grant_from_a_fund_is_paid_or_not(jane):
    """S7.9.2: a grant's paid tick changes after the fact; a cash gift has none, refused at it
    when a change sends one (R3.11, GH #755), and a grant's change that leaves the tick unsaid
    keeps it."""
    food = org(jane, "Food Bank")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="30"))  # fmt: skip
    refused(change(jane, "Dnatn", d, granted=True), "granted", "field-not-of-kind",
            msg.text("field-not-of-kind"))  # fmt: skip
    fund = new_account(jane, name="Giving fund", type="daf")
    g = made(make(jane, "Dnatn", date="2026-04-01", kind="daf-grant", organizationId=food["id"],
                  dafAccountId=fund["id"], amount="300", granted=True))  # fmt: skip
    assert saved(change(jane, "Dnatn", g, granted=None, notes="Paid"))["granted"] is True


def test_a_donation_to_an_organization_since_deleted_still_changes_after_the_fact(jane):
    """S7.9.2, S7.9.5: the organization a donation was given to is checked only when changed;
    deleted since, it still takes its acknowledgment and notes."""
    food = org(jane, "Food Bank")
    d = made(make(jane, "Dnatn", date="2026-04-01", kind="cash", organizationId=food["id"],
                  amount="30"))  # fmt: skip
    assert remove(jane, "Orgzn", food).status_code == 200
    d = saved(change(jane, "Dnatn", d, acknowledged=True, notes="Thanked"))
    assert (d["acknowledged"], d["notes"]) == (True, "Thanked")


def test_a_contribution_into_a_fund_is_given_to_no_organization(jane):
    """S7.9.3: money put into one's donor-advised fund goes to no organization yet: one named
    is refused at it, when recorded and when changed (the walk of Dec 3, R3.11)."""
    food = org(jane, "Food Bank")
    fund = new_account(jane, name="Giving fund", type="daf")
    bank = new_account(jane, name="Checking")
    into = {"kind": "daf-contribution", "dafAccountId": fund["id"], "amount": "400"}
    words = msg.text("field-not-of-kind")
    r = make(jane, "Dnatn", date="2026-04-01", fromAccountId=bank["id"],
             organizationId=food["id"], **into)  # fmt: skip
    refused(r, "organizationId", "field-not-of-kind", words)
    d = made(make(jane, "Dnatn", date="2026-04-01", fromAccountId=bank["id"], **into))
    refused(change(jane, "Dnatn", d, organizationId=food["id"]), "organizationId",
            "field-not-of-kind", words)  # fmt: skip
    assert saved(change(jane, "Dnatn", d, notes="Thanked"))["organizationId"] is None
