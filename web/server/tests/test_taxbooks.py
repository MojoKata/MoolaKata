"""Tax books (requirements S8.14–S8.17): filers who accept, the accounts counted, filings with
their due dates, results and carried figures, documents against those expected, and next
year's book from this one."""

import datetime as dt
from pathlib import Path

import pytest
from conftest import make_user, sign_in
from edits import asked, change, create, make, new_id, plain, remove, saved, share
from kept_words import told
from test_accounts import add, new_account, upload
from test_save import made_at

from moolakata import clock
from moolakata import words as msg
from moolakata import words as table

FIX = Path(__file__).parent / "fixtures"

T0 = dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


@pytest.fixture
def couple(server, frozen):
    make_user(server, "jane")
    make_user(server, "john", sex="male")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    a_id = jane.get("/ui/api/session").json()["user"]["id"]
    b_id = john.get("/ui/api/session").json()["user"]["id"]
    pa = jane.get("/ui/api/profile").json()["personId"]
    pb = john.get("/ui/api/profile").json()["personId"]
    r = make(jane, "Rltn", person1Id=pa, person2Id=pb, relation="spouse", fromDate="2009-06-14")
    assert r.status_code == 200, r.text
    # John confirms the marriage from his Profile (S10.10.4).
    assert john.post(f"/ui/api/relationships/{r.json()['id']}/confirm").status_code == 200
    return jane, john, a_id, b_id


def book(c, year, filers, **kw):
    r = make(c, "TaxBk", **{"year": year, "filers": filers, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_joint_book_counts_a_filer_once_they_accept(server, couple):
    jane, john, a_id, b_id = couple
    new_account(jane, name="Jane's brokerage", type="brokerage")
    new_account(john, name="John's checking")
    b = book(jane, 2026, [a_id, b_id])
    # Made by Jane, it names John first: by (sex, name), men first (S10.10.7).
    assert b["label"] == "2026 · John & Jane (joint)"
    assert [(f["name"], f["accepted"]) for f in b["filers"]] == [("John", False), ("Jane", True)]
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert [a["name"] for a in d["accounts"]] == ["Jane's brokerage"]
    listed = john.get("/ui/api/tax-books").json()
    assert listed["books"] == [] and listed["waiting"][0]["id"] == b["id"]
    assert "access" not in listed["waiting"][0]  # an invitation, read of nothing
    assert john.get(f"/ui/api/tax-books/{b['id']}").status_code == 404
    held = john.post(f"/ui/api/tax-books/{b['id']}/accept").json()["access"]
    assert held == {
        "mine": True,
        "writable": True,
        "deletable": True,
        "shareable": True,
        "configurable": True,
    }
    d = john.get(f"/ui/api/tax-books/{b['id']}").json()
    assert {a["name"] for a in d["accounts"]} == {"Jane's brokerage", "John's checking"}
    make_user(server, "bart")
    c_id = sign_in(server, "bart").get("/ui/api/session").json()["user"]["id"]
    r = make(jane, "TaxBk", year=2026, filers=[a_id, c_id])
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "filers-not-married"


def test_accounts_left_out_and_added(couple):
    jane, john, a_id, _ = couple
    mine = new_account(jane, name="Mine", type="brokerage")
    kid = new_account(john, name="Lisa's custodial", type="brokerage")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    share(john, "account", kid["id"], users={a_id: "read"})
    b = book(jane, 2026, [a_id])
    saved(create(jane, "TxBkA", bookId=b["id"], accountId=mine["id"], counted=False))
    d = saved(create(jane, "TxBkA", bookId=b["id"], accountId=kid["id"], counted=True))
    assert [a["name"] for a in d["accounts"]] == ["Lisa's custodial"]
    assert [a["name"] for a in d["leftOut"]] == ["Mine"]
    assert john_id


def test_filings_due_dates_overdue_and_results(couple):
    jane, _, a_id, _ = couple
    bank = new_account(jane, name="Checking")
    refund = add(jane, bank["id"], "1240.00", "2026-03-18", payee="IRS TREAS 310")
    last = book(jane, 2025, [a_id])
    r = make(jane, "Filng", bookId=last["id"], form="Form 1040")
    f = r.parent()["filings"][0]
    assert f["dueDate"] == "2026-04-15" and f["overdue"]
    dash = jane.get("/ui/api/dashboard").json()["attention"]
    filed = ("headline.filing-overdue", {"where": "federal", "place": "", "year": 2025})
    assert any(told(a["text"]) == filed for a in dash)
    bad = change(jane, "Filng", f, progress="filed")
    assert bad.json()["errors"][0]["field"] == "filedOn"
    fields = {
        "progress": "accepted",
        "filedOn": "2026-03-02",
        "filingStatus": "Single",
        "sentBy": "e-file",
        "resultKind": "refund",
        "resultAmount": "1240",
        "resultTransactionId": refund["id"],
        "carried": {"agi": "214380", "totalTax": "31920", "capitalLossLong": "2100"},
    }
    pay = {"filingId": f["id"], "quarter": 1, "dueDate": "2025-04-15", "amount": "1500"}
    r = jane.post("/ui/api/save", json={"ops": [
        {"op": "update", "entity": "Filng", "id": f["id"], "version": f["version"],
         "fields": fields},
        {"op": "create", "entity": "EstPy", "id": made_at("EstPy", clock.now()), "fields": pay},
    ]})  # fmt: skip
    assert r.status_code == 200, r.text
    f = jane.get(f"/ui/api/tax-books/{last['id']}").json()["filings"][0]
    assert not f["overdue"] and f["resultPaid"].startswith("Checking · Mar 18")
    assert f["payments"][0]["amount"] == "1500.00"
    state = make(jane, "Filng", bookId=last["id"], jurisdiction="state", form="TC-40")
    assert state.json()["errors"][0]["field"] == "place"
    # This year's book carries last year's figures.
    now = book(jane, 2026, [a_id])
    d = jane.get(f"/ui/api/tax-books/{now['id']}").json()
    assert d["lastYear"][0]["filing"] == "Federal · Form 1040"
    assert d["lastYear"][0]["figures"]["agi"] == "214380.00"
    # With its result, the refund, from the filing itself (S8.15.4, S8.17).
    assert (d["lastYear"][0]["resultKind"], d["lastYear"][0]["resultAmount"]) == (
        "refund",
        "1240.00",
    )
    # A filing that carries no figures still carries its result.
    r = make(jane, "Filng", bookId=last["id"], jurisdiction="state", place="Utah", form="TC-40",
             dueDate="2026-04-15", resultKind="owed", resultAmount="310")  # fmt: skip
    assert r.status_code == 200, r.text
    d = jane.get(f"/ui/api/tax-books/{now['id']}").json()
    utah = [x for x in d["lastYear"] if x["filing"].startswith("Utah")]
    assert [(x["resultKind"], x["resultAmount"], x["figures"]["agi"]) for x in utah] == [
        ("owed", "310.00", None)
    ]
    assert d["federalDue"] == "2027-04-15"


def test_documents_expected_received_and_carried_to_next_year(couple):
    jane, _, a_id, _ = couple
    brk = new_account(jane, name="Brokerage", type="brokerage", institution="Fidelity")
    new_account(jane, name="Mortgage", type="mortgage", institution="Rocket")
    last = book(jane, 2025, [a_id])
    d = jane.get(f"/ui/api/tax-books/{last['id']}").json()
    assert {e["form"] for e in d["expected"]} == {"1099 (composite)", "1098"}
    up = jane.post(
        "/ui/api/documents", files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")}
    )
    make(
        jane,
        "TxDoc",
        bookId=last["id"],
        form="1099 (composite)",
        issuer="Fidelity",
        accountId=brk["id"],
        documentId=up.json()["id"],
    )
    d = make(jane, "TxDoc", bookId=last["id"], form="W-2", issuer="Acme Corp").parent()
    composite = next(e for e in d["expected"] if e["form"] == "1099 (composite)")
    assert composite["document"]["fileName"] == "w2.pdf"
    assert [x["form"] for x in d["received"]] == ["W-2"]
    bad = make(jane, "TxDoc", bookId=last["id"], direction="filed", form="Reply")
    assert bad.json()["errors"][0]["field"] == "filingId"
    # Next year expects last year's W-2 again.
    now = book(jane, 2026, [a_id])
    d = jane.get(f"/ui/api/tax-books/{now['id']}").json()
    w2 = [e for e in d["expected"] if e["form"] == "W-2"]
    assert [(e["issuer"], e["why"], e["document"]) for e in w2] == [
        ("Acme Corp", "Received in 2025", None)
    ]


def test_a_documents_reason_names_its_account_as_typed(server, frozen):
    """S8.8, S12.3: a reason naming no amount is sent as plain words, the account's name in it
    as typed, braces and all; one naming an amount carries it as data beside its words. Each
    expected document names the account it is from."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    me = jane.get("/ui/api/session").json()["user"]["id"]
    brk = new_account(jane, name="Brokerage {main}", type="brokerage", institution="Fidelity")
    bank = new_account(jane, name="Savings {old}", type="savings", institution="Ally")
    add(jane, bank["id"], "12.00", "2025-12-31", kind="interest")
    b = book(jane, 2025, [me])
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert sorted((e["form"], e["accountId"]) for e in d["expected"]) == [
        ("1099 (composite)", brk["id"]),
        ("1099-INT", bank["id"]),
    ]
    # Each reason by its code and values, the account's name as typed (S17.3.11).
    assert sorted((e["form"], e["why"]["text"]) for e in d["expected"]) == [
        ("1099 (composite)", "From Brokerage {main}: a taxable brokerage account"),
        ("1099-INT", "From Savings {old}: $10 or more of interest"),
    ]
    interest = next(e["why"] for e in d["expected"] if e["form"] == "1099-INT")
    assert interest["values"] == {"account": "Savings {old}", "why": "interest", "least": "10.00"}


def test_a_preparer_helps_but_cannot_delete(server, couple):
    jane, _, a_id, _ = couple
    make_user(server, "dave")
    dave = sign_in(server, "dave")
    d_id = dave.get("/ui/api/session").json()["user"]["id"]
    b = book(jane, 2026, [a_id])
    r = share(jane, "tax-book", b["id"], users={d_id: "write"})
    assert r.status_code == 200, r.text
    assert make(dave, "Filng", bookId=b["id"]).status_code == 200
    assert remove(dave, "TaxBk", b).status_code == 403


# ---- Dependents (S8.14.5) ----


def person(c, name, sex="female", **kw):
    r = make(c, "Persn", **{"name": name, "sex": sex, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def child_of(c, parent, kid):
    r = make(c, "Rltn", person1Id=parent, person2Id=kid, relation="child")
    assert r.status_code == 200, r.text


def dependent(c, book_id, person_id, **kw):
    return make(c, "TxDep", **{"bookId": book_id, "personId": person_id, **kw})


def test_a_couple_is_named_by_sex_then_name_whoever_made_the_book(server, frozen):
    # S10.10.7: by (sex, name), men first; with the sex the same, the name decides.
    for a, b, sex in (("zoe", "ann", "female"), ("max", "ben", "male")):
        make_user(server, a, sex=sex)
        make_user(server, b, sex=sex)
        first, second = sign_in(server, a), sign_in(server, b)
        pa = first.get("/ui/api/profile").json()["personId"]
        pb = second.get("/ui/api/profile").json()["personId"]
        r = make(first, "Rltn", person1Id=pa, person2Id=pb, relation="spouse")
        assert r.status_code == 200, r.text
        assert second.post(f"/ui/api/relationships/{r.json()['id']}/confirm").status_code == 200
        b_id = second.get("/ui/api/session").json()["user"]["id"]
        made = book(first, 2026, [first.get("/ui/api/session").json()["user"]["id"], b_id])
        assert made["label"] == f"2026 · {b.title()} & {a.title()} (joint)", made["label"]


def test_dependents_are_suggested_from_the_family_tree_and_aged_on_dec_31(server, couple):
    jane, _, a_id, _ = couple
    pa = jane.get("/ui/api/profile").json()["personId"]
    bart = person(jane, "Bart Doe", "male", birthDate="2012-11-30")
    lisa = person(jane, "Lisa Doe", birthDate="2018-01-01")
    sam = person(jane, "Sam Doe", "male", birthDate="2006-01-01")
    gran = person(jane, "Candace Doe", birthDate="1950-01-01")
    for kid in (bart, lisa, sam):
        child_of(jane, pa, kid)
    b = book(jane, 2026, [a_id])
    items = jane.get(f"/ui/api/tax-books/{b['id']}/dependent-candidates").json()["items"]
    cands = {x["name"]: x for x in items}
    # The children first, oldest first (S10.10.7).
    assert [x["name"] for x in items[:3]] == ["Sam Doe", "Bart Doe", "Lisa Doe"]
    assert "Jane" not in cands  # a filer isn't their own dependent
    assert cands["Bart Doe"]["relation"] == "son"
    assert cands["Bart Doe"]["age"] == 14
    assert cands["Bart Doe"]["suggest"] == "qualifying child"
    # Sam is 20: a qualifying child only as a student.
    assert (cands["Sam Doe"]["suggest"], cands["Sam Doe"]["suggestIfStudent"]) == (
        "qualifying relative",
        "qualifying child",
    )
    assert cands["Candace Doe"]["suggest"] == "qualifying relative"

    # Added youngest first, they are listed oldest first.
    r = dependent(jane, b["id"], lisa)
    assert r.status_code == 200, r.text
    r = dependent(jane, b["id"], bart, student=True)
    d = {x["name"]: x for x in r.parent()["dependents"]}
    assert d["Bart Doe"]["age"] == 14 and d["Bart Doe"]["under17"]
    assert not d["Bart Doe"]["under13"]
    assert d["Lisa Doe"]["under13"] and d["Lisa Doe"]["agesOut"] == []
    assert dependent(jane, b["id"], gran, claimedAs="qualifying relative").status_code == 200
    assert dependent(jane, b["id"], bart).json()["errors"][0]["code"] == "dependent-twice"
    assert dependent(jane, b["id"], pa).json()["errors"][0]["code"] == "dependent-is-filer"
    assert dependent(jane, b["id"], lisa, months=13).json()["errors"][0]["code"] == "months-invalid"

    # Their documents: a student's 1098-T is expected.
    detail = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert any(e["form"] == "1098-T" and "Bart" in e["why"] for e in detail["expected"])
    p = jane.get(f"/ui/api/tax-books/{b['id']}/panels").json()
    # The children oldest first, then anyone else by name (S10.10.7).
    assert [x["name"] for x in p["dependents"]] == ["Bart Doe", "Lisa Doe", "Candace Doe"]
    assert p["students"] == [{"name": "Bart Doe", "received1098T": False, "withdrawals529": 0}]

    # Changing and removing one.
    dep = next(x for x in detail["dependents"] if x["name"] == "Lisa Doe")
    dep = saved(change(jane, "TxDep", dep, months=6))
    assert dep["months"] == 6
    assert remove(jane, "TxDep", dep).status_code == 200
    after = jane.get(f"/ui/api/tax-books/{b['id']}").json()["dependents"]
    assert "Lisa Doe" not in {x["name"] for x in after}


def test_a_person_claimed_on_two_books_is_flagged_on_both(server, couple):
    jane, john, a_id, b_id = couple
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    mine = book(jane, 2026, [a_id])
    theirs = book(john, 2026, [b_id])
    assert dependent(jane, mine["id"], kid).status_code == 200
    r = dependent(john, theirs["id"], kid)
    assert r.parent()["dependents"][0]["claimedElsewhere"]
    d = jane.get(f"/ui/api/tax-books/{mine['id']}").json()
    assert d["dependents"][0]["claimedElsewhere"]
    issues = jane.get(f"/ui/api/tax-books/{mine['id']}/panels").json()["issues"]
    assert "Bart Doe is claimed on another 2026 tax book too" in [i["text"] for i in issues]
    # A dependent's own book notes that they are claimed on another.
    pb = john.get("/ui/api/profile").json()["personId"]
    assert dependent(jane, mine["id"], pb, claimedAs="qualifying relative").status_code == 200
    d = john.get(f"/ui/api/tax-books/{theirs['id']}").json()
    assert d["claimedElsewhere"] == ["John"]


def test_a_dependent_childs_unearned_income_past_the_threshold_is_flagged(server, couple):
    jane, _, a_id, _ = couple
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    utma = new_account(jane, name="Bart's UTMA", type="brokerage")
    add(jane, utma["id"], "1900.00", day="2026-03-02", kind="dividend")
    add(jane, utma["id"], "1010.00", day="2026-06-02", kind="interest")
    b = book(jane, 2026, [a_id])
    r = dependent(jane, b["id"], kid, accountIds=["Acct_00000000000000000000000000"])
    assert r.json()["errors"][0]["code"] == "account-not-counted"
    r = dependent(jane, b["id"], kid, accountIds=[utma["id"]])
    assert r.status_code == 200, r.text
    f = r.parent()["form8615"]
    assert f == [
        {"name": "Bart Doe", "unearned": 2910, "threshold": 2700, "accounts": ["Bart's UTMA"]}
    ]
    issues = jane.get(f"/ui/api/tax-books/{b['id']}/panels").json()["issues"]
    assert any(i["kind"] == "form-8615" for i in issues)


def test_next_years_book_copies_dependents_a_year_older(server, couple):
    jane, _, a_id, _ = couple
    bart = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    sam = person(jane, "Sam Doe", "male", birthDate="2007-01-01")  # 19 in 2026
    ruth = person(jane, "Ruth Doe", birthDate="2003-01-01")
    old = book(jane, 2025, [a_id])
    assert dependent(jane, old["id"], bart).status_code == 200
    assert dependent(jane, old["id"], sam).status_code == 200
    assert dependent(jane, old["id"], ruth, claimedAs="qualifying relative").status_code == 200
    new = book(jane, 2026, [a_id])
    assert new["dependentsLeftOut"] == ["Sam Doe"]
    d = jane.get(f"/ui/api/tax-books/{new['id']}").json()
    ages = {x["name"]: x["age"] for x in d["dependents"]}
    assert ages == {"Bart Doe": 14, "Ruth Doe": 23}


def test_last_years_book_waits_for_every_filer_and_an_added_account_for_its_adder(server, couple):
    """S8.14.1, S8.14.2, S8.14.4: a book naming John shows nothing of his year before, and
    copies nothing from it, until he accepts; an account he added counts while he sees it."""
    jane, john, a_id, b_id = couple
    kid = new_account(jane, name="Lisa's custodial", type="brokerage")
    share(jane, "account", kid["id"], users={b_id: "read"})
    last = book(john, 2025, [b_id])
    r = create(john, "TxBkA", bookId=last["id"], accountId=kid["id"], counted=True)
    assert [a["name"] for a in saved(r)["accounts"]] == ["Lisa's custodial"]
    # Jane names John; until he accepts, the book has nothing of his 2025.
    joint = book(jane, 2026, [a_id, b_id], fromLastYear=True)
    from moolakata.store.entities.taxes import TaxBook, TaxBookAccount

    with server.db.read(unscoped="test") as s:
        assert s.query(TaxBookAccount).filter_by(bookId=joint["id"]).count() == 0
        assert s.get(TaxBook, joint["id"]).copyPending
    assert john.post(f"/ui/api/tax-books/{joint['id']}/accept").status_code == 200
    with server.db.read(unscoped="test") as s:
        copied = s.query(TaxBookAccount).filter_by(bookId=joint["id"]).one()
        assert copied.accountId == kid["id"] and copied.addedById == b_id
        assert not s.get(TaxBook, joint["id"]).copyPending
    # John's added account counts in his own 2025 book only while he can see it.
    share(jane, "account", kid["id"], users={b_id: "none"})
    d = john.get(f"/ui/api/tax-books/{last['id']}").json()
    assert "Lisa's custodial" not in [a["name"] for a in d["accounts"]]


def test_a_helper_edits_but_never_changes_what_the_book_counts(server, couple):
    """S8.14.3: write lets a helper edit filings, not add accounts; any filer shares it."""
    jane, john, a_id, b_id = couple
    make_user(server, "gail")
    gail = sign_in(server, "gail")
    g_id = gail.get("/ui/api/session").json()["user"]["id"]
    acct = new_account(gail, name="Gail's", type="brokerage")
    b = book(jane, 2026, [a_id, b_id])
    john.post(f"/ui/api/tax-books/{b['id']}/accept")
    # John, a filer who didn't make it, changes its sharing.
    r = share(john, "tax-book", b["id"], users={g_id: "write"})
    assert r.status_code == 200, r.text
    r = create(gail, "TxBkA", bookId=b["id"], accountId=acct["id"], counted=True)
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "book-accounts-filers-only"
    r = make(gail, "Filng", bookId=b["id"], form="Form 1040")
    assert r.status_code == 200, r.text


def test_a_due_date_skips_weekends_and_legal_holidays():
    # Emancipation Day (April 16, as observed) moves the return's due date, as in 2017,
    # 2018, 2022 and 2023.
    import datetime as dt

    from moolakata.taxes.dates import next_business_day

    got = [next_business_day(dt.date(y, 4, 15)) for y in (2017, 2018, 2022, 2023, 2026)]
    assert got == [
        dt.date(2017, 4, 18),
        dt.date(2018, 4, 17),
        dt.date(2022, 4, 18),
        dt.date(2023, 4, 18),
        dt.date(2026, 4, 15),
    ]


def test_an_edit_that_moves_a_filed_years_gains_asks_first(server, couple):
    # Once 2025's federal return is filed, an edit that changes 2025's realized gains is
    # refused, naming the year, until confirmed.
    from test_accounts import add, new_account

    jane = couple[0]
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2024-01-02", kind="deposit")
    add(
        jane,
        brk["id"],
        "-1000.00",
        "2024-01-05",
        kind="buy",
        symbol="VTI",
        quantity="10",
        price="100",
    )
    sale = add(
        jane,
        brk["id"],
        "1500.00",
        "2025-03-03",
        kind="sell",
        symbol="VTI",
        quantity="10",
        price="150",
    )
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = make(jane, "TaxBk", year=2025, filers=[me]).json()
    r = make(
        jane,
        "Filng",
        bookId=book["id"],
        jurisdiction="federal",
        form="1040",
        progress="filed",
        filedOn="2026-04-10",
    )
    assert r.status_code == 200, r.text
    r = change(jane, "Txn", sale, amount="1600.00")
    assert asked(r) == ["question.filed-gains-changed"]
    assert "gains of 2025" in r.json()["confirm"][0]["text"]
    sale = saved(change(jane, "Txn", sale, confirm=True, amount="1600.00"))
    # A memo isn't a gain: no question asked.
    saved(change(jane, "Txn", sale, memo="sold to rebalance"))


def test_an_edit_made_anyway_stays_on_the_book_until_amended_or_waved(server, couple):
    # S2.8.3, S8.15: an edit made anyway is listed on the book and in Needs attention; an
    # amended federal return settles it and opens the year while it's prepared; filing it
    # closes the year again; No amendment needed settles what follows.
    from test_accounts import add, new_account

    jane = couple[0]
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2024-01-02", kind="deposit")
    add(jane, brk["id"], "-1000.00", "2024-01-05", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    sale = add(jane, brk["id"], "1500.00", "2025-03-03", kind="sell", symbol="VTI",
               quantity="10", price="150")  # fmt: skip
    me = jane.get("/ui/api/session").json()["user"]["id"]
    b = make(jane, "TaxBk", year=2025, filers=[me]).json()
    federal = {"jurisdiction": "federal", "form": "1040", "progress": "filed"}
    r = make(jane, "Filng", **{"bookId": b["id"], **federal, "filedOn": "2026-04-10"})
    original = next(f for f in r.parent()["filings"] if f["form"] == "1040")

    def issues():
        p = jane.get(f"/ui/api/tax-books/{b['id']}/panels").json()
        return [plain(i["text"]) for i in p["issues"] if i["kind"] == "changed-after-filing"]

    def attention():
        d = jane.get("/ui/api/dashboard").json()
        return [told(a["text"]) for a in d["attention"] if a["kind"] == "changed-after-filing"]

    def edit(amount, confirm):
        nonlocal sale
        r = change(jane, "Txn", sale, confirm=confirm, amount=amount)
        if r.status_code == 200:
            sale = saved(r)
        return r

    assert issues() == [] and attention() == []
    assert edit("1600.00", confirm=True).status_code == 200
    assert edit("1650.00", confirm=True).status_code == 200
    assert issues() == [
        "Realized gains changed by +$150.00 after the federal return was filed: Brokerage, 2 edits"
    ]
    assert attention() == [("headline.changed-after-filing", {"year": 2025})]
    # An amended return, being prepared: the changes are settled and the year is open.
    r = make(
        jane,
        "Filng",
        **{
            "bookId": b["id"],
            **federal,
            "form": "1040-X",
            "progress": "in progress",
            "amendsId": original["id"],
        },
    )
    assert r.status_code == 200, r.text
    amended = next(f for f in r.parent()["filings"] if f["form"] == "1040-X")
    assert issues() == [] and attention() == []
    assert edit("1700.00", confirm=False).status_code == 200
    assert issues() == []
    # Filed: the year is closed again, and an edit made anyway is listed afresh.
    saved(change(jane, "Filng", amended, progress="filed", filedOn="2026-06-20"))
    r = edit("1690.00", confirm=False)
    assert asked(r) == ["question.filed-gains-changed"]
    assert edit("1690.00", confirm=True).status_code == 200
    assert issues() == [
        "Realized gains changed by −$10.00 after the federal return was filed: Brokerage, 1 edit"
    ]
    # The amended return accepted later settles nothing it never had in.
    filings = jane.get(f"/ui/api/tax-books/{b['id']}").json()["filings"]
    amended = next(f for f in filings if f["form"] == "1040-X")
    saved(change(jane, "Filng", amended, progress="accepted", confirmation="X-2026-0611"))
    assert len(issues()) == 1, "the edit made after the 1040-X was filed is still listed"
    # No amendment needed settles it, for those who may write.
    r = couple[1].post(f"/ui/api/tax-books/{b['id']}/no-amendment")
    assert r.status_code in (403, 404), r.text
    r = jane.post(f"/ui/api/tax-books/{b['id']}/no-amendment")
    assert r.status_code == 200, r.text
    assert [i for i in r.json()["issues"] if i["kind"] == "changed-after-filing"] == []
    assert issues() == [] and attention() == []


def test_a_tax_documents_file_opens_for_the_books_filers(server, couple):
    # A co-filer opens the file through the book; it isn't in the uploader's Inbox, and
    # can't be deleted while the document keeps it.
    jane, john, a_id, b_id = couple
    b = book(jane, 2026, [a_id, b_id])
    john.post(f"/ui/api/tax-books/{b['id']}/accept")
    up = jane.post(
        "/ui/api/documents", files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")}
    ).json()
    r = make(jane, "TxDoc", bookId=b["id"], form="W-2", issuer="Acme Corp", documentId=up["id"])
    assert r.status_code == 200, r.text
    assert john.get(f"/ui/api/documents/{up['id']}/file").status_code == 200
    got = jane.get(f"/ui/api/documents/{up['id']}").json()
    assert [(x["kind"], x["label"]) for x in got["links"]] == [
        ("tax-document", "W-2 in the 2026 tax book")
    ]
    assert jane.get("/ui/api/documents", params={"show": "inbox"}).json()["items"] == []
    assert remove(jane, "Docmt", got).status_code == 409


def test_a_document_changed_removed_and_given_its_file_by_a_co_filer(couple):
    """A document's form, notes and file change, and it goes, through the save; a co-filer changes
    one the other filer attached a file to, the file left as it was."""
    jane, john, a_id, b_id = couple
    b = book(jane, 2026, [a_id, b_id])
    assert john.post(f"/ui/api/tax-books/{b['id']}/accept").status_code == 200
    up = jane.post(
        "/ui/api/documents", files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")}
    ).json()
    d = make(
        jane, "TxDoc", bookId=b["id"], form="1099-INT", issuer="Acme Corp", documentId=up["id"]
    ).parent()
    (doc,) = d["received"]
    doc = saved(change(jane, "TxDoc", doc, form="W-2"))
    assert doc["form"] == "W-2" and doc["documentId"] == up["id"]
    doc = saved(change(john, "TxDoc", doc, notes="corrected copy expected"))
    assert doc["notes"] == "corrected copy expected"
    kept = make(jane, "TxDoc", bookId=b["id"], form="1098", issuer="Rocket").parent()
    later = next(x for x in kept["received"] if x["form"] == "1098")
    pdf = jane.post(
        "/ui/api/documents", files={"file": ("1098.pdf", b"%PDF-1.4 1098", "application/pdf")}
    ).json()
    assert saved(change(jane, "TxDoc", later, documentId=pdf["id"]))["fileName"] == "1098.pdf"
    assert remove(jane, "TxDoc", doc).status_code == 200
    left = jane.get(f"/ui/api/tax-books/{b['id']}").json()["received"]
    assert [x["form"] for x in left] == ["1098"]


def test_a_childs_reinvested_dividends_and_gains_count_toward_form_8615(server, couple):
    # A child's reinvested dividend is unearned income, typed or not, and so
    # is a gain sold in their account; a dependent's accounts change as the book's draft says.
    jane, _, a_id, _ = couple
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    utma = new_account(jane, name="Bart's UTMA", type="brokerage")
    other = new_account(jane, name="Bart's savings", type="savings")
    add(jane, utma["id"], "-1500.00", day="2026-03-31", kind="reinvest", symbol="SCHD",
        quantity="10", price="150")  # fmt: skip
    add(jane, utma["id"], "-1000.00", day="2025-01-06", kind="buy", symbol="IBM",
        quantity="10", price="100")  # fmt: skip
    add(jane, utma["id"], "1400.00", day="2026-05-04", kind="sell", symbol="IBM",
        quantity="10", price="140")  # fmt: skip
    b = book(jane, 2026, [a_id])
    r = dependent(jane, b["id"], kid, accountIds=[utma["id"], other["id"]])
    assert r.status_code == 200, r.text
    assert r.parent()["form8615"] == [], "1,500 reinvested and a 400 gain: under 2,700"
    add(jane, utma["id"], "-900.00", day="2026-06-30", kind="reinvest", symbol="SCHD",
        quantity="6", price="150")  # fmt: skip
    (f,) = jane.get(f"/ui/api/tax-books/{b['id']}").json()["form8615"]
    assert f["unearned"] == 2800 and sorted(f["accounts"]) == ["Bart's UTMA", "Bart's savings"]
    # The savings account taken off, then given back: kept as one row.
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()["dependents"][0]
    rec = {"id": d["id"], "version": d["version"]}
    d = saved(change(jane, "TxDep", rec, accountIds=[utma["id"]]))
    d = saved(change(jane, "TxDep", d, accountIds=[utma["id"], other["id"]]))
    got = jane.get(f"/ui/api/tax-books/{b['id']}").json()["dependents"][0]
    assert sorted(got["accountIds"]) == sorted([utma["id"], other["id"]])


def test_a_childs_reinvestment_read_from_a_file_counts_its_income_once_toward_form_8615(
    server, couple
):
    # S2.5, S8.14.5.3: the OFX file's reinvestment is its income row plus a buy; the buy
    # carries none (#787).
    jane, _, a_id, _ = couple
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    utma = new_account(jane, name="Bart's UTMA", type="brokerage")
    data = (FIX / "reinvest.ofx").read_bytes()
    data = data.replace(b"<TOTAL>-100.00", b"<TOTAL>-3000.00").replace(b"<UNITS>0.4", b"<UNITS>12")
    assert upload(jane, utma["id"], "reinvest.ofx", data)["state"] == "done"
    b = book(jane, 2026, [a_id])
    assert dependent(jane, b["id"], kid, accountIds=[utma["id"]]).status_code == 200
    (f,) = jane.get(f"/ui/api/tax-books/{b['id']}").json()["form8615"]
    assert f["unearned"] == 3000 and f["accounts"] == ["Bart's UTMA"]


def test_childcare_paid_in_a_split_expects_the_providers_statement(server, couple):
    # S8.14.5.3: childcare paid for a dependent under 13 expects the provider's statement,
    # paid as a part of a transaction too.
    jane, _, a_id, _ = couple
    kid = person(jane, "Bart Doe", "male", birthDate="2018-01-01")
    checking = new_account(jane, name="Checking")
    cats = {x["path"]: x["id"] for x in jane.get("/ui/api/categories").json()["items"]}
    care = next(v for k, v in cats.items() if k.endswith("Childcare"))
    food = cats["Food › Groceries"]
    add(jane, checking["id"], "-300.00", day="2026-04-01", payee="Little Learners",
        splits=[{"categoryId": care, "amount": "-200.00"},
                {"categoryId": food, "amount": "-100.00"}])  # fmt: skip
    b = book(jane, 2026, [a_id])
    assert dependent(jane, b["id"], kid).status_code == 200
    exp = jane.get(f"/ui/api/tax-books/{b['id']}").json()["expected"]
    assert any(e["form"] == "Childcare provider statement" for e in exp), exp


def test_a_tax_documents_file_goes_with_the_book_to_its_helpers(server, couple):
    """A preparer the book is shared with at write opens the W-2 a filer attached, as a read share
    does; a stranger still can't."""
    from edits import share

    jane, _john, a_id, _b_id = couple
    make_user(server, "dave")
    make_user(server, "erin")
    make_user(server, "mallory")
    dave, erin, mallory = (sign_in(server, u) for u in ("dave", "erin", "mallory"))
    uid = {n: c.get("/ui/api/session").json()["user"]["id"]
           for n, c in (("dave", dave), ("erin", erin))}  # fmt: skip
    b = book(jane, 2026, [a_id])
    up = jane.post(
        "/ui/api/documents", files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")}
    ).json()
    r = make(jane, "TxDoc", bookId=b["id"], form="W-2", issuer="Acme Corp", documentId=up["id"])
    assert r.status_code == 200, r.text
    assert share(jane, "tax-book", b["id"], users={uid["dave"]: "write"}).status_code == 200
    assert share(jane, "tax-book", b["id"], users={uid["erin"]: "read"}).status_code == 200
    assert dave.get(f"/ui/api/documents/{up['id']}/file").status_code == 200
    assert erin.get(f"/ui/api/documents/{up['id']}/file").status_code == 200
    assert mallory.get(f"/ui/api/documents/{up['id']}/file").status_code == 404


def test_an_extension_filed_needs_its_new_due_date(couple):
    """R3.11: with *Extension filed* set, a blank *Extended to* is refused, never read as six
    months on (S8.15.3); a federal filing's field offers Oct 15 as its default, moved past a
    weekend or a legal holiday."""
    jane, _, a_id, _ = couple
    last = book(jane, 2025, [a_id])
    f = make(jane, "Filng", bookId=last["id"], form="Form 1040").parent()["filings"][0]
    bad = change(jane, "Filng", f, extensionFiledOn="2026-04-14")
    assert bad.status_code == 422
    err = bad.json()["errors"][0]
    assert (err["field"], err["code"], err["message"]) == (
        "extendedDue",
        "extended-due-missing",
        msg.text("extended-due-missing"),
    )
    d = jane.get(f"/ui/api/tax-books/{last['id']}").json()
    assert d["federalExtendedDue"] == "2026-10-15"
    saved(change(jane, "Filng", f, extensionFiledOn="2026-04-14", extendedDue="2026-10-15"))
    f = jane.get(f"/ui/api/tax-books/{last['id']}").json()["filings"][0]
    assert not f["overdue"] and f["extendedDue"] == "2026-10-15"
    # A state's new due date is typed too: none is offered.
    state = make(jane, "Filng", bookId=last["id"], jurisdiction="state", place="Utah",
                 form="TC-40", extensionFiledOn="2026-04-14")  # fmt: skip
    assert state.json()["errors"][0]["field"] == "extendedDue"


def test_a_deleted_books_invitation_is_not_found(couple):
    """S8.14.1: a book deleted before its named filer accepts is gone for them too."""
    jane, john, a_id, b_id = couple
    b = book(jane, 2026, [a_id, b_id])
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert remove(jane, "TaxBk", d).status_code == 200
    r = john.post(f"/ui/api/tax-books/{b['id']}/accept")
    assert (r.status_code, r.json()["code"]) == (404, "resource-not-found")


def _inactive_filer(server, couple) -> tuple[dict, str, str]:
    """Jane's and John's joint 2026 book, accepted by both, John then made inactive: the book
    as Jane's list shows it."""
    from moolakata.store.entities.users import User

    jane, john, a_id, b_id = couple
    b = book(jane, 2026, [a_id, b_id])
    assert john.post(f"/ui/api/tax-books/{b['id']}/accept").status_code == 200
    with server.db.tx(unscoped="test: John made inactive") as s:
        s.get(User, b_id).active = False
    r = jane.get("/ui/api/tax-books")
    assert r.status_code == 200, r.text
    (row,) = r.json()["books"]
    return row, a_id, b_id


def test_a_book_lists_both_filers_once_one_is_made_inactive(server, couple):
    # R3.14: a record that names an inactive user keeps the reference: the book still lists
    # with both filers, men first (S10.10.7).
    row, a_id, b_id = _inactive_filer(server, couple)
    assert [f["id"] for f in row["filers"]] == [b_id, a_id]
    assert [f["accepted"] for f in row["filers"]] == [True, True]


def test_a_filer_made_inactive_keeps_their_name_on_the_book(server, couple):
    # R3.14: an inactive user is left out of new choices, never out of a record that names
    # them, and it shows their name.
    row, a_id, b_id = _inactive_filer(server, couple)
    assert [(f["id"], f["name"]) for f in row["filers"]] == [(b_id, "John"), (a_id, "Jane")]
    assert row["label"] == "2026 · John & Jane (joint)"


def test_a_books_label_is_its_year_and_its_filers_first_names_joint_for_two():
    # S8.14.1: a book is called by its year and its filers, in the order given (S10.10.7), each
    # by the first word of their name, and a joint one is marked so.
    from moolakata.store.entities.taxes import TaxBook
    from moolakata.ui.taxes import Filer, _book_label

    b = TaxBook(id="TaxBk_1", ownerId="User_1", year=2026)
    john = Filer(id="User_2", name="John Q Doe", accepted=False)
    jane = Filer(id="User_1", name="Jane Doe", accepted=True)
    assert _book_label(b, [john, jane]) == "2026 · John & Jane (joint)"
    assert _book_label(b, [jane]) == "2026 · Jane"


def test_an_amended_return_filed_before_its_original_is_refused_at_its_filing_day(couple):
    # S2.8, S8.15 (#842): an amendment follows the return it amends; one filed the same day or
    # later saves, as does one not filed yet.
    jane, _, a_id, _ = couple
    b = book(jane, 2025, [a_id])
    federal = {"bookId": b["id"], "jurisdiction": "federal", "progress": "filed"}
    r = make(jane, "Filng", **federal, form="1040", filedOn="2026-04-10")
    original = next(f for f in r.parent()["filings"] if f["form"] == "1040")
    amends = {**federal, "form": "1040-X", "amendsId": original["id"]}
    bad = make(jane, "Filng", **amends, filedOn="2026-04-09")
    assert bad.status_code == 422, bad.text
    e = bad.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (
        "filedOn",
        "filed-before-original",
        msg.text("filed-before-original"),
    )
    assert make(jane, "Filng", **amends, filedOn="2026-04-10").status_code == 200
    preparing = {**amends, "progress": "in progress", "form": "1040-X (2)"}
    assert make(jane, "Filng", **preparing).status_code == 200


def test_an_original_returns_filing_day_moved_after_its_amendments_is_refused_naming_it(couple):
    # S2.8, S8.15 (#842, #874): the other way round, an original return's filing day moved
    # after the day its amendment was filed is refused at it, naming that day; the day itself
    # saves, and an amendment not filed yet, or deleted, holds it to nothing.
    jane, _, a_id, _ = couple
    b = book(jane, 2025, [a_id])
    federal = {"bookId": b["id"], "jurisdiction": "federal", "progress": "filed"}
    r = make(jane, "Filng", **federal, form="1040", filedOn="2026-04-10")
    original = next(f for f in r.parent()["filings"] if f["form"] == "1040")
    amends = {**federal, "amendsId": original["id"]}
    later = make(jane, "Filng", **amends, form="1040-X (2)", filedOn="2026-06-20").json()
    make(jane, "Filng", **amends, form="1040-X", filedOn="2026-04-15")
    make(jane, "Filng", **{**amends, "progress": "in progress"}, form="1040-X (3)")
    bad = change(jane, "Filng", original, filedOn="2026-04-16")
    assert bad.status_code == 422, bad.text
    e = bad.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (
        "filedOn",
        "filed-after-amendment",
        msg.text("filed-after-amendment", {"amended_on": "2026-04-15"}),
    )
    original = saved(change(jane, "Filng", original, filedOn="2026-04-15"))
    first = next(f for f in r.parent()["filings"] if f["form"] == "1040-X")
    assert remove(jane, "Filng", first).status_code == 200
    bad = change(jane, "Filng", original, filedOn="2026-06-21")
    assert bad.json()["errors"][0]["message"] == (
        msg.text("filed-after-amendment", {"amended_on": "2026-06-20"})
    )
    assert later["filedOn"] == "2026-06-20"
    saved(change(jane, "Filng", original, filedOn="2026-06-20"))


def test_a_new_books_refusals_name_their_field_code_and_words(server, couple):
    # S8.14.1: a book is of a recent tax year, ten years back to next year; its maker is one of
    # its filers, a second filer is their spouse, and a filer is on one book a year.
    jane, _, a_id, b_id = couple
    make_user(server, "bart", sex="male")
    c_id = sign_in(server, "bart").get("/ui/api/session").json()["user"]["id"]

    def refused(year, filers):
        r = make(jane, "TaxBk", year=year, filers=filers)
        assert r.status_code == 422, r.text
        e = r.json()["errors"][0]
        return e["field"], e["code"], e["message"]

    recent = ("year", "tax-year-invalid", msg.text("tax-year-invalid"))
    assert refused(2015, [a_id]) == recent  # the clock reads 2026
    assert refused(2028, [a_id]) == recent
    assert [book(jane, y, [a_id])["year"] for y in (2016, 2027)] == [2016, 2027]
    assert refused(2026, [b_id]) == ("filers", "filers-without-you", msg.text("filers-without-you"))
    assert refused(2026, [a_id, c_id]) == (
        "filers",
        "filers-not-married",
        msg.text("filers-not-married"),
    )
    assert refused(2027, [a_id]) == (
        "filers",
        "filer-has-a-book",
        msg.text("filer-has-a-book", {"year": 2027, "whose": ""}),
    )


def test_a_new_book_keeps_its_magi_and_records_its_making_by_its_maker(server, couple):
    # S8.6: the modified AGI typed when the book is made is the book's; S14.6: Activity tells
    # its owner who made it.
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id], magi="85000")
    assert jane.get(f"/ui/api/tax-books/{b['id']}").json()["magi"] == "85000.00"
    with server.db.read(unscoped="test: the book's activity") as s:
        made = s.scalars(select(Activity).where(Activity.subjectId == b["id"])).all()
        assert [(e.kind, e.actorId, e.subjectKind, e.ownerId) for e in made] == [
            ("tax-book.created", a_id, "tax-book", a_id)
        ]


def _ticking(monkeypatch):
    """A clock a microsecond on at each reading: one instant for a save is the code's choice,
    not a frozen clock's."""
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))


def _made_from_last_year(server, couple, monkeypatch):
    """Jane's 2026 book made, under a ticking clock, from her 2025 one, which leaves out her
    brokerage and claims Lisa with her UTMA: the new book and what its save stored."""
    from sqlalchemy import select

    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.taxes import (
        TaxBook,
        TaxBookAccount,
        TaxBookDependent,
        TaxBookFiler,
        TaxDependentAccount,
    )

    jane, _, a_id, _ = couple
    brk = new_account(jane, name="Brokerage", type="brokerage")
    utma = new_account(jane, name="Lisa's UTMA", type="brokerage")
    lisa = person(jane, "Lisa Doe", birthDate="2018-01-01")
    last = book(jane, 2025, [a_id])
    saved(create(jane, "TxBkA", bookId=last["id"], accountId=brk["id"], counted=False))
    assert dependent(jane, last["id"], lisa, accountIds=[utma["id"]]).status_code == 200
    _ticking(monkeypatch)
    b = book(jane, 2026, [a_id], fromLastYear=True)
    monkeypatch.setattr(clock, "now", lambda: T0)
    with server.db.read(unscoped="test: the new book's rows") as s:
        new = s.get(TaxBook, b["id"])
        (filer,) = s.scalars(select(TaxBookFiler).where(TaxBookFiler.bookId == b["id"])).all()
        rows = s.scalars(select(TaxBookAccount).where(TaxBookAccount.bookId == b["id"])).all()
        assert [(r.accountId, r.counted) for r in rows] == [(brk["id"], False)]
        (dep,) = s.scalars(select(TaxBookDependent).where(TaxBookDependent.bookId == b["id"]))
        (held,) = s.scalars(
            select(TaxDependentAccount).where(TaxDependentAccount.dependentId == dep.id)
        ).all()
        assert (dep.personId, held.accountId) == (lisa, utma["id"])
        (told,) = s.scalars(select(Activity).where(Activity.subjectId == b["id"])).all()
        return {
            "book": new.createdAt,
            "filer": filer.createdAt,
            "accepted": filer.acceptedAt,
            "accounts": {r.createdAt for r in rows},
            "dependent": dep.createdAt,
            "its accounts": held.createdAt,
            "activity": told.createdAt,
            "activity at": told.at,
        }


def test_a_new_books_filers_and_what_it_copies_from_last_year_carry_one_moment(
    server, couple, monkeypatch
):
    # One save, one instant: its maker's filer row is made and accepted, last year's accounts
    # left out are copied, and a dependent's accounts in their name, in the save's one moment
    # (S8.14.1, S8.14.4).
    at = _made_from_last_year(server, couple, monkeypatch)
    assert at["filer"] > T0
    assert {at["accepted"], *at["accounts"], at["its accounts"]} == {at["filer"]}


def test_a_new_book_is_made_in_the_moment_its_filers_are(server, couple, monkeypatch):
    # One save, one instant (#841 item 1): every stamp the save writes, its Activity entry
    # among them.
    at = _made_from_last_year(server, couple, monkeypatch)
    kinds = ("book", "dependent", "activity", "activity at")
    assert {k: at[k] for k in kinds} == dict.fromkeys(kinds, at["filer"])


def test_a_new_book_is_made_and_stamped_in_one_moment(server, couple, monkeypatch):
    # One save, one instant (#841 item 1): a book made afresh is made and stamped in the
    # save's one moment, its filer's row with it, though the save writes the book again. The
    # clock ticks beneath the save's moment (`clock.one_moment`), as a real one does.
    from sqlalchemy import select

    from moolakata.store.entities.taxes import TaxBook, TaxBookFiler

    jane, _, a_id, _ = couple
    ticks = iter(T0 + dt.timedelta(hours=1, microseconds=i) for i in range(10**6))
    clock.fix(None)  # the fixture's fixed clock released, so the ticks are read
    monkeypatch.setattr(clock, "_read", lambda: next(ticks))
    b = book(jane, 2026, [a_id])
    with server.db.read(unscoped="test: the new book") as s:
        new = s.get(TaxBook, b["id"])
        filer = s.scalars(select(TaxBookFiler).where(TaxBookFiler.bookId == b["id"])).one()
        assert new.createdAt > T0
        assert (new.updatedAt, filer.createdAt) == (new.createdAt, new.createdAt)


def test_a_book_made_with_its_carryover_shares_keeps_them(couple):
    # S8.18, R3.11 (#846): a joint carryover's share typed when the book is made is the
    # book's, checked as when it is changed; nothing sent is silently dropped.
    jane, _, a_id, _ = couple
    for field in ("carryoverShareShort", "carryoverShareLong"):
        r = make(jane, "TaxBk", year=2026, filers=[a_id], **{field: "-0.01"})
        e = r.json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (
            field,
            "loss-carried-negative",
            msg.text("loss-carried-negative"),
        )
    b = book(jane, 2026, [a_id], carryoverShareShort="40.00", carryoverShareLong="150.00")
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert (d["carryoverShareShort"], d["carryoverShareLong"]) == ("40.00", "150.00")


def test_a_filer_on_a_book_of_the_year_is_refused_naming_its_other_filer_by_first_name(
    server, couple
):
    # S8.14.1: "Already a filer: you're on 2025's tax book with John", whoever the refused one is.
    from moolakata.store.entities.users import User

    jane, john, a_id, b_id = couple
    b = book(jane, 2026, [a_id, b_id])
    assert john.post(f"/ui/api/tax-books/{b['id']}/accept").status_code == 200
    with server.db.tx(unscoped="test: John's full name") as s:
        s.get(User, b_id).displayName = "John Quincy Doe"
    r = make(jane, "TaxBk", year=2026, filers=[a_id])
    e = r.json()["errors"][0]
    assert (e["field"], e["code"], e["message"]) == (
        "filers",
        "filer-has-a-book",
        msg.text("filer-has-a-book", {"year": 2026, "whose": " with John"}),
    )


def test_a_filers_one_book_a_year_leaves_aside_the_book_it_is_asked_for(server, couple):
    # S8.14.1: the book a filer accepts is not "another" book of its year. Its one caller,
    # accepting, asks only before the filer has accepted; a direct test states the rule.
    from moolakata.errors import Problem
    from moolakata.ui.taxes import _one_a_year

    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    with server.db.read(user=a_id) as s:
        assert _one_a_year(s, a_id, 2026, "bookId", but=b["id"]) is None
        with pytest.raises(Problem) as no:
            _one_a_year(s, a_id, 2026, "bookId")
        assert (no.value.errors[0].field, no.value.code, no.value.detail) == (
            "bookId",
            "filer-has-a-book",
            msg.text("filer-has-a-book", {"year": 2026, "whose": ""}),
        )


def _filed_separately(server, couple):
    """Jane and John filed 2025 on books of their own, made in that order, and Jane makes
    their joint 2026 book from last year, for John to accept. Jane's book leaves out her A,
    X and C and claims Lisa (with her UTMA) and Sam, 20 in 2026; John's adds A and C (shared
    with him), leaves out his B, and claims Tom, 19 in 2026. Jane's 2025 book left out Y and
    then counted it again; her 2024 book, made after it, left out D."""
    jane, john, a_id, b_id = couple
    pa = jane.get("/ui/api/profile").json()["personId"]
    acct = {n: new_account(jane, name=n, type="brokerage") for n in ("A", "C", "D", "X", "Y")}
    acct["B"] = new_account(john, name="B", type="brokerage")
    acct["UTMA"] = new_account(jane, name="Lisa's UTMA", type="brokerage")
    for n in ("A", "C"):
        assert share(jane, "account", acct[n]["id"], users={b_id: "read"}).status_code == 200
    lisa = person(jane, "Lisa Doe", birthDate="2018-01-01")
    child_of(jane, pa, lisa)
    sam = person(jane, "Sam Doe", "male", birthDate="2006-01-01")
    tom = person(jane, "Tom Doe", "male", birthDate="2007-01-01")

    def rows(c, b, **counted):
        for n, k in counted.items():
            saved(create(c, "TxBkA", bookId=b["id"], accountId=acct[n]["id"], counted=k))

    hers = book(jane, 2025, [a_id])
    rows(jane, hers, A=False, X=False, C=False, Y=False)
    old = book(jane, 2024, [a_id])  # after 2025's, which copies nothing of it
    rows(jane, old, D=False)
    d = jane.get(f"/ui/api/tax-books/{hers['id']}").json()
    y = next(x for x in d["leftOut"] if x["id"] == acct["Y"]["id"])
    gone = {"id": y["rowId"], "version": y["rowVersion"]}
    assert remove(jane, "TxBkA", gone).status_code == 200
    assert dependent(jane, hers["id"], lisa, accountIds=[acct["UTMA"]["id"]]).status_code == 200
    assert dependent(jane, hers["id"], sam).status_code == 200
    his = book(john, 2025, [b_id])
    rows(john, his, A=True, B=False, C=True)
    assert dependent(john, his["id"], tom).status_code == 200
    joint = book(jane, 2026, [a_id, b_id], fromLastYear=True)
    return joint, {n: a["id"] for n, a in acct.items()}, lisa


def test_a_joint_book_copies_each_filers_last_year_once_their_live_rows_only(server, couple):
    # S8.14.4: from each of last year's books (two after filing separately), each account
    # left out or added once, and none from another year's book or taken off since; each
    # account shown with its own row in this book, or none.
    jane, john, *_ = couple
    joint, acct, _ = _filed_separately(server, couple)
    assert john.post(f"/ui/api/tax-books/{joint['id']}/accept").status_code == 200
    d = jane.get(f"/ui/api/tax-books/{joint['id']}").json()
    left = {a["id"]: a for a in d["leftOut"]}
    added = {a["id"]: a for a in d["accounts"] if a["rowId"]}
    assert sorted(left.keys() | added.keys()) == sorted(acct[n] for n in "ABCX")
    assert {acct["B"], acct["X"]} <= left.keys()
    assert all(a["rowVersion"] == 1 for a in [*left.values(), *added.values()])
    # D (left out in 2024) and Y (counted again) are counted here, with no row of this book.
    plain_rows = {a["id"]: (a["rowId"], a["rowVersion"]) for a in d["accounts"]}
    assert plain_rows[acct["D"]] == plain_rows[acct["Y"]] == (None, 0)
    # Lisa is carried, with her relation; Sam and Tom are past a qualifying child's age.
    assert [(x["name"], x["relation"]) for x in d["dependents"]] == [("Lisa Doe", "daughter")]


def test_an_acceptance_and_what_it_copies_from_last_year_carry_one_moment(
    server, couple, monkeypatch
):
    # One save, one instant (#841 item 1): the second filer's acceptance and the accounts
    # and dependents it copies from last year (S8.14.4) carry the same moment.
    from sqlalchemy import select

    from moolakata.store.entities.taxes import TaxBookAccount, TaxBookDependent, TaxBookFiler

    _, john, _, b_id = couple
    joint, _, _ = _filed_separately(server, couple)
    _ticking(monkeypatch)
    assert john.post(f"/ui/api/tax-books/{joint['id']}/accept").status_code == 200
    monkeypatch.setattr(clock, "now", lambda: T0)
    with server.db.read(unscoped="test: the joint book's rows") as s:
        accepted = s.scalars(
            select(TaxBookFiler.acceptedAt).where(
                TaxBookFiler.bookId == joint["id"], TaxBookFiler.userId == b_id
            )
        ).one()
        made = {
            *s.scalars(
                select(TaxBookAccount.createdAt).where(TaxBookAccount.bookId == joint["id"])
            ),
            *s.scalars(
                select(TaxBookDependent.createdAt).where(TaxBookDependent.bookId == joint["id"])
            ),
        }
    assert accepted > T0 and made == {accepted}


def test_a_copy_from_last_year_names_the_dependents_it_left_out_from_each_book(server, couple):
    # S8.14.4: a copy from two books names everyone it left out. The copy's caller drops the
    # names when the second filer accepts; a direct test states the rule.
    from sqlalchemy import select

    from moolakata.store.entities.taxes import TaxBook, TaxBookFiler
    from moolakata.ui.taxes import _from_last_year

    _, _, _, b_id = couple
    joint, _, _ = _filed_separately(server, couple)
    with server.db.tx(unscoped="test: John accepted, the copy made") as s:
        f = s.scalars(
            select(TaxBookFiler).where(
                TaxBookFiler.bookId == joint["id"], TaxBookFiler.userId == b_id
            )
        ).one()
        f.acceptedAt = T0
        s.flush()
        assert sorted(_from_last_year(s, s.get(TaxBook, joint["id"]), T0)) == [
            "Sam Doe",
            "Tom Doe",
        ]


def test_a_joint_books_dependents_name_last_years_it_left_out_to_every_filer(server, couple):
    # S8.14.5.4 (#842 item 3): a joint book copies last year's when its second filer accepts;
    # its Dependents card names, to every filer, those past a qualifying child's age it left
    # out, worked out from last year's books, oldest first; none while the copy waits, nor one
    # the book claims since.
    from sqlalchemy import select

    from moolakata.store.entities.education import Person

    jane, john, *_ = couple
    joint, *_ = _filed_separately(server, couple)
    d = jane.get(f"/ui/api/tax-books/{joint['id']}").json()
    assert d["dependentsLeftOut"] == []
    assert john.post(f"/ui/api/tax-books/{joint['id']}/accept").status_code == 200
    for c in (jane, john):
        d = c.get(f"/ui/api/tax-books/{joint['id']}").json()
        assert d["dependentsLeftOut"] == ["Sam Doe", "Tom Doe"]
    with server.db.read(unscoped="test: Sam") as s:
        sam = s.scalars(select(Person.id).where(Person.name == "Sam Doe")).one()
    claim = {"claimedAs": "qualifying relative"}
    assert dependent(jane, joint["id"], sam, **claim).status_code == 200
    d = john.get(f"/ui/api/tax-books/{joint['id']}").json()
    assert d["dependentsLeftOut"] == ["Tom Doe"]


def test_a_single_filers_book_names_last_years_dependents_it_left_out_only_if_copied(couple):
    # S8.14.4, S8.14.5.4: a book not started from last year copies nothing and leaves no one
    # out; one started from it names them on its Dependents card, as its Create answer does.
    jane, _, a_id, _ = couple
    pa = jane.get("/ui/api/profile").json()["personId"]
    sam = person(jane, "Sam Doe", "male", birthDate="2006-01-01")
    child_of(jane, pa, sam)
    last = book(jane, 2025, [a_id])
    assert dependent(jane, last["id"], sam).status_code == 200
    b = book(jane, 2026, [a_id], fromLastYear=False)
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert d["dependentsLeftOut"] == []
    assert remove(jane, "TaxBk", d).status_code == 200
    b = book(jane, 2026, [a_id], fromLastYear=True)
    assert b["dependentsLeftOut"] == ["Sam Doe"]
    assert jane.get(f"/ui/api/tax-books/{b['id']}").json()["dependentsLeftOut"] == ["Sam Doe"]


def test_a_filings_label_and_its_results_payment_read_as_written(couple):
    # S8.15: a return is named by where and its form, an amended one marked so; its result's
    # payment by account, day, payee and amount, a payment with no payee without a gap.
    jane, _, a_id, _ = couple
    bank = new_account(jane, name="Checking")
    named = add(jane, bank["id"], "1240.00", "2026-03-18", payee="IRS TREAS 310")
    bare = add(jane, bank["id"], "-310.00", "2026-04-14", payee="")
    b = book(jane, 2025, [a_id])
    filed = {"bookId": b["id"], "progress": "filed", "filedOn": "2026-03-02"}
    r = make(jane, "Filng", **filed, form="1040", resultKind="refund", resultAmount="1240",
             resultTransactionId=named["id"])  # fmt: skip
    original = r.parent()["filings"][0]
    make(jane, "Filng", **filed, form="1040-X", amendsId=original["id"])
    make(jane, "Filng", **filed, jurisdiction="state", place="Utah", form="TC-40",
         dueDate="2026-04-15", resultKind="owed", resultAmount="310",
         resultTransactionId=bare["id"])  # fmt: skip
    fs = jane.get(f"/ui/api/tax-books/{b['id']}").json()["filings"]
    assert sorted((f["label"], f["resultPaid"]) for f in fs) == [
        ("Federal · 1040", "Checking · Mar 18 · IRS TREAS 310 +1,240.00"),
        ("Federal · 1040-X (amended)", None),
        ("Utah · TC-40", "Checking · Apr 14 · -310.00"),
    ]


def test_a_documents_issuer_account_and_filing_read_as_written(couple):
    # S8.16: a document names its issuer, the account it is about by id and name, and the
    # filing it was filed with.
    jane, _, a_id, _ = couple
    brk = new_account(jane, name="Brokerage", type="brokerage")
    b = book(jane, 2025, [a_id])
    f = make(jane, "Filng", bookId=b["id"], form="1040").parent()["filings"][0]
    make(jane, "TxDoc", bookId=b["id"], direction="filed", form="Reply", issuer="IRS",
         accountId=brk["id"], filingId=f["id"])  # fmt: skip
    make(jane, "TxDoc", bookId=b["id"], form="W-2", issuer="Acme Corp")
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()

    def shown(x):
        return x["form"], x["issuer"], x["accountId"], x["accountName"], x["filingId"]

    assert [shown(x) for x in d["filings"][0]["documents"]] == [
        ("Reply", "IRS", brk["id"], "Brokerage", f["id"])
    ]
    assert [shown(x) for x in d["received"]] == [("W-2", "Acme Corp", None, None, None)]


def test_a_federal_return_is_named_federal_whatever_place_it_holds():
    # S8.15: a federal return is "Federal". A save stores no place for one; a direct test
    # states the label's own rule on a hand-made row that holds one.
    from moolakata.store.entities.taxes import Filing
    from moolakata.ui.taxes import _label

    f = Filing(id="Filng_1", bookId="TaxBk_1", jurisdiction="federal", place="Utah", form="1040")
    assert _label(f) == "Federal · 1040"


def test_a_filing_reads_back_as_saved_its_live_payments_by_quarter_and_its_own_documents(couple):
    # S8.15, S8.16, S8.17: a filing shows every field as saved, its figures carried, its own
    # live estimated payments by quarter whatever order they were entered in, and the
    # documents filed with it; another filing's payments and documents are that one's.
    jane, _, a_id, _ = couple
    bank = new_account(jane, name="Checking")
    refund = add(jane, bank["id"], "1240.00", "2026-06-20", payee="IRS TREAS 310")
    q1 = add(jane, bank["id"], "-1500.00", "2025-04-14", payee="IRS USATAXPYMT")
    b = book(jane, 2025, [a_id])

    def pay(quarter, due, **kw):
        return {"quarter": quarter, "dueDate": due, "amount": "1500", **kw}

    fields = {
        "form": "Form 1040",
        "filingStatus": "Single",
        "preparedBy": "Pat Preparer",
        "sentBy": "paper",
        "progress": "accepted",
        "extensionFiledOn": "2026-04-10",
        "extendedDue": "2026-10-15",
        "filedOn": "2026-06-01",
        "confirmation": "IRS-7731",
        "resultKind": "refund",
        "resultAmount": "1240",
        "resultTransactionId": refund["id"],
        "carried": {"agi": "214380", "capitalLossLong": "2100"},
        "payments": [
            pay(3, "2025-09-15"),
            pay(1, "2025-04-15", paidOn="2025-04-14", transactionId=q1["id"]),
            pay(2, "2025-06-16"),
        ],
    }
    original = make(jane, "Filng", bookId=b["id"], **fields)
    assert original.status_code == 200, original.text
    utah = make(jane, "Filng", bookId=b["id"], jurisdiction="state", place="Utah",
                form="TC-40", dueDate="2026-04-15",
                payments=[pay(4, "2026-01-15")])  # fmt: skip
    assert utah.status_code == 200, utah.text
    d = original.parent()
    fs = {f["form"]: f for f in d["filings"]}
    q2 = next(p for p in fs["Form 1040"]["payments"] if p["quarter"] == 2)
    assert remove(jane, "EstPy", q2).status_code == 200
    amended = make(jane, "Filng", bookId=b["id"], form="1040-X", amendsId=fs["Form 1040"]["id"])
    assert amended.status_code == 200, amended.text
    for f in (fs["Form 1040"], fs["TC-40"]):
        make(jane, "TxDoc", bookId=b["id"], direction="filed", form=f"Notice for {f['form']}",
             accountId=bank["id"], filingId=f["id"])  # fmt: skip
    fs = {f["form"]: f for f in jane.get(f"/ui/api/tax-books/{b['id']}").json()["filings"]}
    keys = ("jurisdiction", "place", "amendsId", "filingStatus", "preparedBy", "sentBy",
            "progress", "dueDate", "extensionFiledOn", "extendedDue", "filedOn", "confirmation",
            "resultKind", "resultAmount", "resultTransactionId")  # fmt: skip
    assert {k: fs["Form 1040"][k] for k in keys} == {
        "jurisdiction": "federal",
        "place": None,
        "amendsId": None,
        "filingStatus": "Single",
        "preparedBy": "Pat Preparer",
        "sentBy": "paper",
        "progress": "accepted",
        "dueDate": "2026-04-15",
        "extensionFiledOn": "2026-04-10",
        "extendedDue": "2026-10-15",
        "filedOn": "2026-06-01",
        "confirmation": "IRS-7731",
        "resultKind": "refund",
        "resultAmount": "1240.00",
        "resultTransactionId": refund["id"],
    }
    assert (fs["TC-40"]["place"], fs["1040-X"]["amendsId"]) == ("Utah", fs["Form 1040"]["id"])
    none = dict.fromkeys(("agi", "totalTax", "overpaymentApplied", "capitalLossShort",
                          "capitalLossLong", "basis8606", "charitableCarryover"))  # fmt: skip
    assert fs["Form 1040"]["carried"] == {**none, "agi": "214380.00", "capitalLossLong": "2100.00"}
    assert fs["TC-40"]["carried"] == none

    def paid(f):
        return [
            (p["quarter"], p["dueDate"], p["amount"], p["paidOn"], p["transactionId"])
            for p in f["payments"]
        ]

    assert paid(fs["Form 1040"]) == [
        (1, "2025-04-15", "1500.00", "2025-04-14", q1["id"]),
        (3, "2025-09-15", "1500.00", None, None),
    ]
    assert paid(fs["TC-40"]) == [(4, "2026-01-15", "1500.00", None, None)]
    assert paid(fs["1040-X"]) == []

    def docs(f):
        return [(x["form"], x["accountName"], x["filingId"]) for x in f["documents"]]

    assert docs(fs["Form 1040"]) == [("Notice for Form 1040", "Checking", fs["Form 1040"]["id"])]
    assert docs(fs["TC-40"]) == [("Notice for TC-40", "Checking", fs["TC-40"]["id"])]
    assert docs(fs["1040-X"]) == []


def test_a_reader_may_add_the_accounts_they_see_that_the_book_neither_counts_nor_leaves_out(
    server, couple
):
    # S8.14.2: a book offers its reader every account they see that it neither counts nor
    # leaves out, each, like those it counts, with its own row in this book or none. John
    # added Kid's account, then lost sight of it, so it no longer counts; Jane sees it, and
    # adding it again changes John's row.
    jane, john, a_id, b_id = couple
    make_user(server, "gail")
    gail = sign_in(server, "gail")
    new_account(jane, name="Jane's brokerage", type="brokerage")
    old = new_account(jane, name="Jane's old", type="brokerage")
    new_account(john, name="John's checking")
    kid = new_account(gail, name="Kid's custodial", type="brokerage")
    sam = new_account(gail, name="Sam's custodial", type="brokerage")
    savings = new_account(gail, name="Gail's savings", type="savings")
    for a in (kid, sam):
        share(gail, "account", a["id"], users={a_id: "read", b_id: "read"})
    share(gail, "account", savings["id"], users={a_id: "read"})
    b = book(jane, 2026, [a_id, b_id])
    assert john.post(f"/ui/api/tax-books/{b['id']}/accept").status_code == 200
    saved(create(jane, "TxBkA", bookId=b["id"], accountId=old["id"], counted=False))
    saved(create(jane, "TxBkA", bookId=b["id"], accountId=sam["id"], counted=True))
    saved(create(john, "TxBkA", bookId=b["id"], accountId=kid["id"], counted=True))
    share(gail, "account", kid["id"], users={b_id: "none"})
    with server.db.read(unscoped="test: the book's rows") as s:
        from moolakata.store.entities.taxes import TaxBookAccount

        row = {r.accountId: (r.id, r.version) for r in s.query(TaxBookAccount)}
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()

    def shown(xs):
        return [(a["name"], a["rowId"], a["rowVersion"]) for a in xs]

    assert shown(d["accounts"]) == [
        ("Jane's brokerage", None, 0),
        ("John's checking", None, 0),
        ("Sam's custodial", *row[sam["id"]]),
    ]
    assert shown(d["leftOut"]) == [("Jane's old", *row[old["id"]])]
    assert shown(d["addable"]) == [
        ("Gail's savings", None, 0),
        ("Kid's custodial", *row[kid["id"]]),
    ]
    kid_id, version = row[kid["id"]]
    again = change(jane, "TxBkA", {"id": kid_id, "version": version}, bookId=b["id"],
                   accountId=kid["id"], counted=True)  # fmt: skip
    assert "Kid's custodial" in [a["name"] for a in saved(again)["accounts"]]


def test_a_books_carryover_shares_read_back_as_typed(couple):
    # S8.18: a filer's share of a joint carryover, typed on the book, is the book's.
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    saved(change(jane, "TaxBk", d, carryoverShareShort="40.00", carryoverShareLong="150.00"))
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert (d["carryoverShareShort"], d["carryoverShareLong"]) == ("40.00", "150.00")


def test_last_years_joint_book_is_named_by_both_its_filers(couple):
    # S8.17: last year's figures say whose book they were: a joint one, both its filers.
    jane, john, a_id, b_id = couple
    last = book(jane, 2025, [a_id, b_id])
    assert john.post(f"/ui/api/tax-books/{last['id']}/accept").status_code == 200
    r = make(jane, "Filng", bookId=last["id"], form="Form 1040", carried={"agi": "214380"})
    assert r.status_code == 200, r.text
    b = book(jane, 2026, [a_id, b_id])
    assert john.post(f"/ui/api/tax-books/{b['id']}/accept").status_code == 200
    (ly,) = jane.get(f"/ui/api/tax-books/{b['id']}").json()["lastYear"]
    # Which filer is named first is not this rule's: the two filers' rows are one save's.
    assert sorted(ly["filers"].split(" and ")) == ["Jane", "John"]


def test_an_account_a_book_of_another_year_changes_is_added_to_this_one_too(couple):
    # S8.14.2: what a book counts is its own: an account left out of last year's book is
    # left out of this year's too, as a change of this book's.
    jane, _, a_id, _ = couple
    brk = new_account(jane, name="Brokerage", type="brokerage")
    last = book(jane, 2025, [a_id])
    saved(create(jane, "TxBkA", bookId=last["id"], accountId=brk["id"], counted=False))
    b = book(jane, 2026, [a_id], fromLastYear=False)
    d = saved(create(jane, "TxBkA", bookId=b["id"], accountId=brk["id"], counted=False))
    assert [a["name"] for a in d["leftOut"]] == ["Brokerage"]


def test_a_filings_payments_are_by_quarter_however_the_database_returns_them(server, couple):
    # S8.15: a filing's estimated payments show by quarter. The database promises no order of
    # its own: SQLite's `reverse_unordered_selects` turns it round, so one of the two reads
    # gets them in another order unless the filing sorts them.
    from moolakata.store.entities.taxes import Filing
    from moolakata.ui.taxes import _filing

    jane, _, a_id, _ = couple
    b = book(jane, 2025, [a_id])
    pays = [{"quarter": q, "dueDate": d, "amount": "1500"}
            for q, d in ((3, "2025-09-15"), (1, "2025-04-15"), (4, "2026-01-15"))]  # fmt: skip
    r = make(jane, "Filng", bookId=b["id"], form="Form 1040", payments=pays)
    assert r.status_code == 200, r.text
    f_id = r.parent()["filings"][0]["id"]
    quarters = []
    with server.db.read(unscoped="test: a filing as its book reads it") as s:
        try:
            for reverse in ("OFF", "ON"):
                s.connection().exec_driver_sql(f"PRAGMA reverse_unordered_selects = {reverse}")
                f = _filing(s, s.get(Filing, f_id), [], T0.date())
                quarters.append([p.quarter for p in f.payments])
        finally:
            s.connection().exec_driver_sql("PRAGMA reverse_unordered_selects = OFF")
    assert quarters == [[1, 3, 4], [1, 3, 4]]


def test_a_book_account_change_taken_off_or_never_made_is_not_found(couple):
    # S8.14.2: a change to what a book counts that was taken off, or never made, is refused
    # as not found, with the code and words every missing record has.
    jane, _, a_id, _ = couple
    brk = new_account(jane, name="Brokerage", type="brokerage")
    b = book(jane, 2026, [a_id])
    d = saved(create(jane, "TxBkA", bookId=b["id"], accountId=brk["id"], counted=False))
    (left,) = d["leftOut"]
    row = {"id": left["rowId"], "version": left["rowVersion"]}
    assert remove(jane, "TxBkA", row).status_code == 200
    gone = {"id": row["id"], "version": row["version"] + 1}
    never = {"id": new_id("TxBkA"), "version": 1}
    for record in (gone, never):
        r = change(jane, "TxBkA", record, bookId=b["id"], accountId=brk["id"], counted=True)
        assert r.status_code == 404, r.text
        (e,) = r.json()["errors"]
        assert (e["field"], e["code"], e["message"], e["id"]) == (
            None,
            "resource-not-found",
            msg.text("resource-not-found"),
            record["id"],
        )


def test_a_dependents_refusals_name_their_field_code_and_words(couple):
    # S8.14.5.1: a dependent is claimed as a qualifying child or relative, lived with the filers
    # 0 to 12 months, is one of the household's people who isn't a filer, is on the book once,
    # and has only accounts the book counts. Every refusal is shown at once, each at its field
    # (R3.7).
    jane, _, a_id, _ = couple
    pa = jane.get("/ui/api/profile").json()["personId"]
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    gran = person(jane, "Candace Doe", birthDate="1950-01-01")
    b = book(jane, 2026, [a_id])

    def refused(who, **kw):
        r = dependent(jane, b["id"], who, **kw)
        assert r.status_code == 422, r.text
        return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]

    claimed = ("claimedAs", "claimed-as-invalid", msg.text("claimed-as-invalid"))
    months = ("months", "months-invalid", msg.text("months-invalid"))
    assert refused(kid, claimedAs="dependent") == [claimed]
    assert refused(kid, months=-1) == [months]
    assert refused(kid, months=13) == [months]
    assert refused(kid, claimedAs="dependent", months=13) == [claimed, months]
    assert refused(pa) == [("personId", "dependent-is-filer", msg.text("dependent-is-filer"))]
    assert refused(kid, accountIds=[new_id("Acct")]) == [
        ("accountIds", "account-not-counted", msg.text("account-not-counted"))
    ]

    # On each bound, kept: a relative who never lived with them, a child all year.
    for who, claim, n in ((gran, "qualifying relative", 0), (kid, "qualifying child", 12)):
        r = dependent(jane, b["id"], who, claimedAs=claim, months=n)
        assert r.status_code == 200, r.text
        assert r.json()["months"] == n
    assert refused(kid) == [("personId", "dependent-twice", msg.text("dependent-twice"))]


def test_a_refused_dependents_problem_is_its_first_refusals_code_and_words():
    # The problem a dependent's refusals raise carries the first one's code and words, for a
    # caller that reads them (`errors.refuse_all`'s rule); the checks of the claim and months
    # read nothing stored, so plain values reach them.
    from moolakata.errors import Problem
    from moolakata.ui.taxes import DependentIn, _dependent_values

    def problem(**kw):
        with pytest.raises(Problem) as no:
            _dependent_values(None, None, None, DependentIn(personId="Persn_x", **kw), None)
        p = no.value
        return p.status, p.code, p.detail, [e.field for e in p.errors]

    assert problem(claimedAs="dependent", months=13) == (
        422,
        "claimed-as-invalid",
        msg.text("claimed-as-invalid"),
        ["claimedAs", "months"],
    )
    assert problem(months=13) == (422, "months-invalid", msg.text("months-invalid"), ["months"])


def test_a_dependent_taken_off_or_never_made_is_not_found_and_a_reader_never_changes_one(
    server, couple
):
    # S8.14.5: a dependent changed or taken off that was taken off already, or never made, is
    # refused as not found, with the code and words every missing record has. S10.3: a book
    # shared to read can't be changed, so its reader neither changes nor takes off a dependent.
    jane, _, a_id, _ = couple
    make_user(server, "erin")
    erin = sign_in(server, "erin")
    e_id = erin.get("/ui/api/session").json()["user"]["id"]
    b = book(jane, 2026, [a_id])
    assert share(jane, "tax-book", b["id"], users={e_id: "read"}).status_code == 200
    kid, gran = (
        person(jane, "Bart Doe", "male", birthDate="2012-01-01"),
        person(jane, "Candace Doe"),
    )
    d = dependent(jane, b["id"], kid).json()
    fields = {"bookId": b["id"], "personId": kid, "months": 6}

    def refusal(r, status):
        assert r.status_code == status, r.text
        (e,) = r.json()["errors"]
        return e["field"], e["code"], e["message"], e["id"]

    read_only = (
        None,
        "tax-book-read-only",
        msg.text("tax-book-read-only"),
        d["id"],
    )
    assert refusal(change(erin, "TxDep", d, **fields), 403) == read_only
    assert refusal(remove(erin, "TxDep", d), 403) == read_only
    assert saved(change(jane, "TxDep", d, **fields))["months"] == 6

    g = dependent(jane, b["id"], gran, claimedAs="qualifying relative").json()
    assert remove(jane, "TxDep", g).status_code == 200
    gone = {"id": g["id"], "version": g["version"] + 1}
    never = {"id": new_id("TxDep"), "version": 1}
    for record in (gone, never):
        missing = (None, "resource-not-found", msg.text("resource-not-found"), record["id"])
        assert refusal(change(jane, "TxDep", record, bookId=b["id"], personId=gran), 404) == missing
        assert refusal(remove(jane, "TxDep", record), 404) == missing


def test_a_filings_refusals_name_their_field_code_and_words(couple):
    # S8.15, R3.7: a filing's place (a state's or locality's), form, progress, filing status,
    # how it was sent, result and its filer's 8606 basis are each refused at their field, all
    # at once; a filed or accepted return needs its filing day; it amends a live filing of
    # its own book only, and its result's payment is a live transaction.
    jane, _, a_id, b_id = couple
    bank = new_account(jane, name="Checking")
    b = book(jane, 2026, [a_id])
    other = book(jane, 2025, [a_id])
    due = {"dueDate": "2027-04-15"}

    def refused(**kw):
        r = make(jane, "Filng", bookId=b["id"], **kw)
        assert r.status_code == 422, r.text
        return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]

    assert refused(
        jurisdiction="state",
        place="  ",
        form=" ",
        progress="lost",
        filingStatus="Married",
        sentBy="fax",
        resultKind="maybe",
        carried={"basis8606": {b_id: "10"}},
        **due,
    ) == [
        ("place", "place-missing", table.text("place-missing")),
        ("form", "form-missing", table.text("form-missing")),
        ("progress", "progress-invalid", msg.text("progress-invalid")),
        ("filingStatus", "filing-status-invalid", msg.text("filing-status-invalid")),
        ("sentBy", "sent-invalid", msg.text("sent-invalid")),
        ("resultKind", "result-invalid", msg.text("result-invalid")),
        ("carried.basis8606", "filer-unknown", msg.text("filer-unknown")),
    ]
    for progress in ("filed", "accepted"):
        assert refused(progress=progress) == [
            ("filedOn", "filed-on-missing", msg.text("filed-on-missing"))
        ]

    gone = make(jane, "Filng", bookId=b["id"]).json()
    assert remove(jane, "Filng", gone).status_code == 200
    elsewhere = make(jane, "Filng", bookId=other["id"]).json()
    for amends in (gone["id"], elsewhere["id"], new_id("Filng")):
        assert refused(form="1040-X", amendsId=amends) == [
            ("amendsId", "filing-unknown", msg.text("filing-unknown"))
        ]

    paid = add(jane, bank["id"], "1240.00", "2027-05-20", payee="IRS TREAS 310")
    assert remove(jane, "Txn", paid).status_code == 200
    for txn in (paid["id"], new_id("Txn")):
        assert refused(resultKind="refund", resultTransactionId=txn) == [
            ("resultTransactionId", "transaction-not-found", msg.text("transaction-not-found"))
        ]


def test_a_filings_last_choices_and_blank_words_save_as_given(couple):
    # S8.15: a rejected return, one sent on paper and a result of nothing are kept as chosen;
    # who prepared it and its confirmation are kept trimmed, and blank or left out are none.
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    keys = ("progress", "sentBy", "resultKind", "preparedBy", "confirmation")
    made = make(
        jane,
        "Filng",
        bookId=b["id"],
        progress="rejected",
        sentBy="paper",
        resultKind="none",
        preparedBy="  Pat Preparer ",
        confirmation=" IRS-7731  ",
    )
    assert made.status_code == 200, made.text
    blank = make(jane, "Filng", bookId=b["id"], form="Form 1040-SR", preparedBy="  ",
                 confirmation=" ")  # fmt: skip
    assert blank.status_code == 200, blank.text
    unsaid = make(jane, "Filng", bookId=b["id"], form="Form 1040-NR")
    assert unsaid.status_code == 200, unsaid.text
    fs = {f["form"]: f for f in jane.get(f"/ui/api/tax-books/{b['id']}").json()["filings"]}
    assert [
        tuple(fs[form][k] for k in keys) for form in ("Form 1040", "Form 1040-SR", "Form 1040-NR")
    ] == [
        ("rejected", "paper", "none", "Pat Preparer", "IRS-7731"),
        ("not started", None, None, None, None),
        ("not started", None, None, None, None),
    ]


def test_a_place_sent_with_a_federal_return_is_refused_at_it(couple):
    # R3.11 (GH #755): a save sending a field its kind doesn't have is refused at that field; a
    # federal return has no state or locality (S8.15).
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    r = make(jane, "Filng", bookId=b["id"], place="Utah")
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [("place", "field-not-of-kind")]


@pytest.mark.parametrize("result", [None, "none"])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("resultAmount", "0"),
        ("resultAmount", "120"),
        ("resultTransactionId", "Txn_01m8ma166yeaaaaaaaaaaaaaaa"),
    ],
)
def test_an_amount_sent_with_a_result_that_has_none_is_refused_at_it(couple, result, field, value):
    # R3.11: a save sending a field its kind doesn't have is refused at that field; only a
    # refund or an amount owed has an amount and its transaction (S8.15).
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    r = make(jane, "Filng", bookId=b["id"], dueDate="2027-04-15", resultKind=result,
             **{field: value})  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(field, "field-not-of-kind")]


@pytest.mark.parametrize("result", ["refund", "owed"])
def test_a_refund_or_an_amount_owed_keeps_its_amount(couple, result):
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"], dueDate="2027-04-15", resultKind=result,
             resultAmount="120")  # fmt: skip
    assert f.status_code == 200, f.text
    assert (f.json()["resultKind"], f.json()["resultAmount"]) == (result, 120)


def test_only_an_amended_federal_return_settles_the_edits_made_anyway_by_who_made_it(
    server, couple
):
    # S8.15: an amended federal return settles the edits made anyway before it, by the filer
    # who made it; a second federal original, or a state's amended return, settles nothing.
    from moolakata.store.entities.taxes import TaxBookChange

    jane = couple[0]
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2024-01-02", kind="deposit")
    add(jane, brk["id"], "-1000.00", "2024-01-05", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    sale = add(jane, brk["id"], "1500.00", "2025-03-03", kind="sell", symbol="VTI",
               quantity="10", price="150")  # fmt: skip
    me = jane.get("/ui/api/session").json()["user"]["id"]
    b = book(jane, 2025, [me])
    filed = {"bookId": b["id"], "progress": "filed", "filedOn": "2026-04-10"}
    federal = make(jane, "Filng", form="1040", **filed).json()
    utah = make(jane, "Filng", jurisdiction="state", place="Utah", form="TC-40",
                dueDate="2026-04-15", **filed).json()  # fmt: skip
    saved(change(jane, "Txn", sale, confirm=True, amount="1600.00"))

    def settled():
        with server.db.read(unscoped="test: the book's edits made anyway") as s:
            rows = s.query(TaxBookChange).filter_by(bookId=b["id"]).all()
            return [(c.settled, c.settledAt, c.settledById) for c in rows]

    assert settled() == [(None, None, None)]
    for kw in (
        {"form": "1040-SR", "dueDate": "2026-04-15"},
        {"jurisdiction": "state", "place": "Utah", "form": "TC-40X", "amendsId": utah["id"]},
    ):
        assert make(jane, "Filng", bookId=b["id"], **kw).status_code == 200
        assert settled() == [(None, None, None)]
    r = make(jane, "Filng", bookId=b["id"], form="1040-X", amendsId=federal["id"])
    assert r.status_code == 200, r.text
    assert settled() == [("amended", T0, me)]


def test_a_filing_taken_off_or_never_made_is_not_found_and_a_reader_never_changes_one(
    server, couple
):
    # S8.15: a filing changed or taken off that was taken off already, or never made, is
    # refused as not found, with the code and words every missing record has. S10.3: a book
    # shared to read can't be changed, so its reader neither changes nor takes off a filing.
    jane, _, a_id, _ = couple
    make_user(server, "erin")
    erin = sign_in(server, "erin")
    e_id = erin.get("/ui/api/session").json()["user"]["id"]
    b = book(jane, 2026, [a_id])
    assert share(jane, "tax-book", b["id"], users={e_id: "read"}).status_code == 200
    f = make(jane, "Filng", bookId=b["id"]).json()

    def refusal(r, status):
        assert r.status_code == status, r.text
        (e,) = r.json()["errors"]
        return e["field"], e["code"], e["message"]

    read_only = (
        None,
        "tax-book-read-only",
        msg.text("tax-book-read-only"),
    )
    assert refusal(change(erin, "Filng", f, preparedBy="Erin"), 403) == read_only
    assert refusal(remove(erin, "Filng", f), 403) == read_only
    assert saved(change(jane, "Filng", f, preparedBy="Pat"))["preparedBy"] == "Pat"

    g = make(jane, "Filng", bookId=b["id"], form="Form 1040-SR").json()
    assert remove(jane, "Filng", g).status_code == 200
    gone = {"id": g["id"], "version": g["version"] + 1}
    never = {"id": new_id("Filng"), "version": 1}
    missing = (None, "resource-not-found", msg.text("resource-not-found"))
    for record in (gone, never):
        assert refusal(change(jane, "Filng", record, bookId=b["id"]), 404) == missing
        assert refusal(remove(jane, "Filng", record), 404) == missing


def test_a_documents_filing_and_file_are_checked_and_kept_as_given(server, couple):
    # S8.16: a filed document belongs to a live filing of its own book, refused at its field
    # without one; a received one belongs to none. Its file is one its saver may attach, and
    # taking the file off keeps the document. Its issuer and account read back as given.
    jane, john, a_id, _ = couple
    bank = new_account(jane, name="Checking")
    b = book(jane, 2026, [a_id])
    other = book(jane, 2025, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()
    gone = make(jane, "Filng", bookId=b["id"], form="Form 1040-SR").json()
    assert remove(jane, "Filng", gone).status_code == 200
    elsewhere = make(jane, "Filng", bookId=other["id"]).json()

    def refused(**kw):
        r = make(jane, "TxDoc", bookId=b["id"], **kw)
        assert r.status_code == 422, r.text
        return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]

    assert refused(direction="filed", form="Form 8606") == [
        ("filingId", "filing-missing", msg.text("filing-missing"))
    ]
    for filing in (gone["id"], elsewhere["id"]):
        assert refused(direction="filed", form="Form 8606", filingId=filing) == [
            ("filingId", "filing-unknown", msg.text("filing-unknown"))
        ]

    theirs = john.post(
        "/ui/api/documents", files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")}
    ).json()
    r = make(jane, "TxDoc", bookId=b["id"], form="W-2", documentId=theirs["id"])
    assert r.status_code == 404, r.text

    up = jane.post(
        "/ui/api/documents", files={"file": ("8606.pdf", b"%PDF-1.4 8606", "application/pdf")}
    ).json()
    made = make(jane, "TxDoc", bookId=b["id"], direction="filed", form="Form 8606",
                filingId=f["id"], accountId=bank["id"], documentId=up["id"])  # fmt: skip
    assert made.status_code == 200, made.text
    doc = saved(change(jane, "TxDoc", made.json(), documentId=None))
    keys = ("filingId", "accountId", "issuer", "documentId")
    assert tuple(doc[k] for k in keys) == (f["id"], bank["id"], None, None)


def test_a_filing_sent_with_a_received_document_is_refused_at_it(couple):
    # R3.11 (GH #755): a save sending a field its kind doesn't have is refused at that field; a
    # received document belongs to no filing (S8.16).
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()
    r = make(jane, "TxDoc", bookId=b["id"], form="W-2", filingId=f["id"])
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("filingId", "field-not-of-kind")
    ]


def test_a_document_taken_off_or_never_made_is_not_found_and_a_reader_never_changes_one(
    server, couple
):
    # S8.16: a document changed or taken off that was taken off already, or never made, is
    # refused as not found, with the code and words every missing record has. S10.3: a book
    # shared to read can't be changed, so its reader neither changes nor takes off a document.
    jane, _, a_id, _ = couple
    make_user(server, "erin")
    erin = sign_in(server, "erin")
    e_id = erin.get("/ui/api/session").json()["user"]["id"]
    b = book(jane, 2026, [a_id])
    assert share(jane, "tax-book", b["id"], users={e_id: "read"}).status_code == 200
    d = make(jane, "TxDoc", bookId=b["id"], form="W-2", issuer="Acme Corp").json()

    def refusal(r, status):
        assert r.status_code == status, r.text
        (e,) = r.json()["errors"]
        return e["field"], e["code"], e["message"], e["id"]

    read_only = (
        None,
        "tax-book-read-only",
        msg.text("tax-book-read-only"),
        d["id"],
    )
    assert refusal(change(erin, "TxDoc", d, issuer="Erin"), 403) == read_only
    assert refusal(remove(erin, "TxDoc", d), 403) == read_only
    assert saved(change(jane, "TxDoc", d, issuer="Acme Inc"))["issuer"] == "Acme Inc"

    g = make(jane, "TxDoc", bookId=b["id"], form="1099-INT").json()
    assert remove(jane, "TxDoc", g).status_code == 200
    gone = {"id": g["id"], "version": g["version"] + 1}
    never = {"id": new_id("TxDoc"), "version": 1}
    for record in (gone, never):
        missing = (None, "resource-not-found", msg.text("resource-not-found"), record["id"])
        assert refusal(change(jane, "TxDoc", record, bookId=b["id"], form="W-2"), 404) == missing
        assert refusal(remove(jane, "TxDoc", record), 404) == missing


def test_a_filing_stays_in_its_book_and_never_amends_itself(couple):
    # S8.15: a filing is of the book it was made in, and an amended return amends another.
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    other = book(jane, 2025, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()

    def refused(**kw):
        r = change(jane, "Filng", f, **kw)
        assert r.status_code == 422, r.text
        return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]

    assert refused(bookId=other["id"]) == [("bookId", "filing-fixed", msg.text("filing-fixed"))]
    assert refused(form="1040-X", amendsId=f["id"]) == [
        ("amendsId", "amended-filing-is-itself", msg.text("amended-filing-is-itself"))
    ]


def test_a_filing_changed_keeps_the_carried_figures_its_change_did_not_send(couple):
    # S8.15: a change sends only what it changes; the figures carried to next year stay.
    jane, _, a_id, _ = couple
    b = book(jane, 2025, [a_id])
    carried = {"agi": "214380", "totalTax": "31920", "capitalLossLong": "2100"}
    f = make(jane, "Filng", bookId=b["id"], carried=carried).json()

    def figures(x):
        return {k: v for k, v in x["carried"].items() if v is not None}

    assert figures(f) == figures(saved(change(jane, "Filng", f, preparedBy="Pat")))
    assert figures(f) != {}


def test_a_federal_return_changed_into_an_amendment_settles_the_edits_made_anyway(server, couple):
    # S8.15: a federal return made an amended one by a change, not only when made, settles
    # the edits made anyway before it, by the filer who changed it.
    from moolakata.store.entities.taxes import TaxBookChange

    jane = couple[0]
    brk = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, brk["id"], "10000.00", "2024-01-02", kind="deposit")
    add(jane, brk["id"], "-1000.00", "2024-01-05", kind="buy", symbol="VTI", quantity="10",
        price="100")  # fmt: skip
    sale = add(jane, brk["id"], "1500.00", "2025-03-03", kind="sell", symbol="VTI",
               quantity="10", price="150")  # fmt: skip
    me = jane.get("/ui/api/session").json()["user"]["id"]
    b = book(jane, 2025, [me])
    federal = make(jane, "Filng", bookId=b["id"], form="1040", progress="filed",
                   filedOn="2026-04-10").json()  # fmt: skip
    saved(change(jane, "Txn", sale, confirm=True, amount="1600.00"))
    x = make(jane, "Filng", bookId=b["id"], form="1040-X", dueDate="2026-04-15").json()

    def settled():
        with server.db.read(unscoped="test: the book's edits made anyway") as s:
            rows = s.query(TaxBookChange).filter_by(bookId=b["id"]).all()
            return [(c.settled, c.settledAt, c.settledById) for c in rows]

    assert settled() == [(None, None, None)]
    saved(change(jane, "Filng", x, amendsId=federal["id"]))
    assert settled() == [("amended", T0, me)]


def test_a_filings_change_asks_for_write_access_itself(server, couple):
    # S10.3: a book shared to read changes nothing. The save's read of the filing refuses its
    # reader first; the change asks for write access again itself, so it never changes a
    # filing on a read alone.
    from moolakata.errors import Problem
    from moolakata.store.entities.taxes import Filing
    from moolakata.store.entities.users import User
    from moolakata.ui import save, taxes
    from moolakata.ui.deps import Caller

    jane, _, a_id, _ = couple
    e_id = make_user(server, "erin").id
    b = book(jane, 2026, [a_id])
    assert share(jane, "tax-book", b["id"], users={e_id: "read"}).status_code == 200
    f = make(jane, "Filng", bookId=b["id"]).json()
    with server.db.tx(user=e_id) as s:
        ctx = save.Ctx(s, Caller(s.get(User, e_id), s, False), None, frozenset())
        row = s.get(Filing, f["id"])
        body = taxes.FilingRecord(**{**taxes._filing_current(ctx, row), "preparedBy": "Erin"})
        with pytest.raises(Problem) as e:
            taxes._filing_update(ctx, row, body)
        assert (e.value.status, e.value.code) == (403, "tax-book-read-only")
    assert jane.get(f"/ui/api/tax-books/{b['id']}").json()["filings"][0]["preparedBy"] is None


def test_a_filing_taken_off_records_who_took_it_off(server, couple):
    # schema.md §4: a record taken off keeps who took it off.
    from moolakata.store.entities.taxes import Filing

    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()
    assert remove(jane, "Filng", f).status_code == 200
    with server.db.read(unscoped="test: a filing taken off") as s:
        assert s.get(Filing, f["id"]).deletedById == a_id


def test_a_saved_filing_answers_with_its_own_live_documents(couple):
    # S8.15, S8.16: a filing's save answers with the filing as read, its documents the live
    # ones filed with it.
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()
    kept = make(jane, "TxDoc", bookId=b["id"], direction="filed", form="Form 8606",
                filingId=f["id"]).json()  # fmt: skip
    gone = make(jane, "TxDoc", bookId=b["id"], direction="filed", form="Form 8879",
                filingId=f["id"]).json()  # fmt: skip
    assert remove(jane, "TxDoc", gone).status_code == 200
    answer = saved(change(jane, "Filng", f, preparedBy="Pat"))
    assert [(d["id"], d["form"]) for d in answer["documents"]] == [(kept["id"], "Form 8606")]


def test_an_estimated_payments_refusals_name_their_field_code_and_words(couple):
    # S8.15, R3.7: an estimated payment's quarter is 1 to 4 and its amount zero or more, each
    # refused at its field, both at once; it is matched to a live transaction only. Quarter 4
    # and an amount of 0 are kept, on each bound.
    jane, _, a_id, _ = couple
    bank = new_account(jane, name="Checking")
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()

    def pay(**kw):
        return make(jane, "EstPy", **{"filingId": f["id"], "quarter": 1, "amount": "100", **kw})

    def refused(**kw):
        r = pay(**kw)
        assert r.status_code == 422, r.text
        return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]

    quarter = ("quarter", "quarter-invalid", msg.text("quarter-invalid"))
    amount = ("amount", "amount-invalid", msg.text("amount-invalid"))
    assert refused(quarter=0, amount="-0.01") == [quarter, amount]
    assert refused(quarter=5) == [quarter]
    assert refused(amount="-100") == [amount]

    gone = add(jane, bank["id"], "-300.00", "2026-04-14", payee="IRS USATAXPYMT")
    assert remove(jane, "Txn", gone).status_code == 200
    for txn in (gone["id"], new_id("Txn")):
        assert refused(transactionId=txn) == [
            ("transactionId", "transaction-not-found", msg.text("transaction-not-found"))
        ]

    paid = add(jane, bank["id"], "-1500.00", "2026-04-15", payee="IRS USATAXPYMT")
    r = pay(quarter=4, amount="0", transactionId=paid["id"])
    assert r.status_code == 200, r.text
    kept = r.json()
    assert (kept["quarter"], kept["amount"], kept["transactionId"]) == (4, "0.00", paid["id"])


def test_an_estimated_payment_changed_to_match_its_transaction_answers_as_itself(couple):
    # S8.15: a payment changed to match the transaction that paid it keeps it, checked as
    # the saver's; the save answers with the payment, by its own id.
    jane, _, a_id, _ = couple
    bank = new_account(jane, name="Checking")
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()
    p = make(jane, "EstPy", filingId=f["id"], quarter=2, amount="1500").json()
    paid = add(jane, bank["id"], "-1500.00", "2026-06-15", payee="IRS USATAXPYMT")
    got = saved(change(jane, "EstPy", p, transactionId=paid["id"], paidOn="2026-06-15"))
    assert (got["id"], got["quarter"], got["transactionId"], got["paidOn"]) == (
        p["id"], 2, paid["id"], "2026-06-15"
    )  # fmt: skip


def test_an_estimated_payment_taken_off_or_never_made_is_not_found(couple):
    # S8.15: a payment changed or taken off that was taken off already, or never made, is
    # refused as not found, with the code and words every missing record has.
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    f = make(jane, "Filng", bookId=b["id"]).json()
    p = make(jane, "EstPy", filingId=f["id"], quarter=1, amount="100").json()
    assert remove(jane, "EstPy", p).status_code == 200

    def refusal(r):
        assert r.status_code == 404, r.text
        (e,) = r.json()["errors"]
        return e["field"], e["code"], e["message"], e["id"]

    gone = {"id": p["id"], "version": p["version"] + 1}
    never = {"id": new_id("EstPy"), "version": 1}
    for record in (gone, never):
        missing = (None, "resource-not-found", msg.text("resource-not-found"), record["id"])
        fields = {"filingId": f["id"], "quarter": 1, "amount": "200"}
        assert refusal(change(jane, "EstPy", record, **fields)) == missing
        assert refusal(remove(jane, "EstPy", record)) == missing


def test_a_book_keeps_its_year_filers_and_whether_it_copied_last_year(couple):
    # S8.14: a book's year and filers are chosen when it is made, as is whether it copied last
    # year's: a change of any is refused at its field. A change sending them as they are is
    # kept, whatever other books hold.
    jane, john, a_id, b_id = couple
    book(john, 2026, [b_id])
    b = book(jane, 2026, [a_id])
    fixed = msg.text("book-fixed")
    for k, v in (("year", 2025), ("filers", [a_id, b_id]), ("fromLastYear", False)):
        r = change(jane, "TaxBk", b, **{k: v})
        assert r.status_code == 422, r.text
        assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
            (k, "book-fixed", fixed)
        ]
    same = {"year": 2026, "filers": [a_id], "fromLastYear": True, "bitcoinFees": "not-taxed"}
    assert saved(change(jane, "TaxBk", b, **same))["id"] == b["id"]
    assert jane.get(f"/ui/api/tax-books/{b['id']}").json()["bitcoinFees"] == "not-taxed"


def test_a_books_carryover_share_is_zero_or_more(couple):
    # S8.18: a share of a joint carryover is a loss typed as an amount of zero or more; one
    # below zero is refused at its field (R3.7).
    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    words = msg.text("loss-carried-negative")
    for share_ in ("carryoverShareShort", "carryoverShareLong"):
        r = change(jane, "TaxBk", b, **{share_: "-0.01"})
        assert r.status_code == 422, r.text
        assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
            (share_, "loss-carried-negative", words)
        ]
    saved(change(jane, "TaxBk", b, carryoverShareShort="0", carryoverShareLong="0.50"))
    d = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    assert (d["carryoverShareShort"], d["carryoverShareLong"]) == ("0.00", "0.50")


def test_a_book_shared_to_read_is_never_changed_nor_one_to_write_taken_off(server, couple):
    # S10.3: a book shared to read changes nothing; one shared to write is changed by its
    # helper, who never takes it off (S8.14.3). Its filer does, and it keeps who did
    # (schema.md §4).
    from moolakata.store.entities.taxes import TaxBook

    jane, _, a_id, _ = couple
    e_id, d_id = make_user(server, "erin").id, make_user(server, "dave").id
    erin, dave = sign_in(server, "erin"), sign_in(server, "dave")
    b = book(jane, 2026, [a_id])
    assert share(jane, "tax-book", b["id"], users={e_id: "read", d_id: "write"}).status_code == 200
    b = jane.get(f"/ui/api/tax-books/{b['id']}").json()
    r = change(erin, "TaxBk", b, bitcoinFees="not-taxed")
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        (
            None,
            "tax-book-read-only",
            msg.text("tax-book-read-only"),
            b["id"],
        )
    ]
    b = saved(change(dave, "TaxBk", b, magi="150000.00"))
    r = remove(dave, "TaxBk", b)
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"], e["id"]) for e in r.json()["errors"]] == [
        (None, "filers-only", msg.text("filers-only"), b["id"])
    ]
    assert jane.get(f"/ui/api/tax-books/{b['id']}").status_code == 200
    assert remove(jane, "TaxBk", b).status_code == 200
    with server.db.read(unscoped="test: a book taken off") as s:
        assert s.get(TaxBook, b["id"]).deletedById == a_id


def test_a_dependents_accounts_changed_are_put_on_and_taken_off_in_the_changes_moment(
    server, couple
):
    # S8.14.5.3: the accounts in a dependent's name the book counts, changed with the
    # dependent; each one put on or taken off carries the change's moment (one save, one
    # instant).
    from moolakata.store.entities.taxes import TaxDependentAccount

    jane, _, a_id, _ = couple
    utma = new_account(jane, name="Bart's UTMA", type="brokerage")
    college = new_account(jane, name="Bart's 529", type="brokerage")
    kid = person(jane, "Bart Doe", "male", birthDate="2012-01-01")
    b = book(jane, 2026, [a_id])
    d = dependent(jane, b["id"], kid, accountIds=[utma["id"]]).json()
    later = T0 + dt.timedelta(hours=1)
    clock.fix(later)
    got = saved(change(jane, "TxDep", d, accountIds=[college["id"]]))
    assert got["accountIds"] == [college["id"]]
    with server.db.read(unscoped="test: a dependent's accounts") as s:
        rows = s.query(TaxDependentAccount).filter_by(dependentId=d["id"]).all()
        moments = {r.accountId: (r.createdAt, r.deletedAt) for r in rows}
    assert moments == {utma["id"]: (T0, later), college["id"]: (later, None)}


def test_a_documents_change_keeps_its_file_unchecked(server, couple):
    # S8.16, S9.6: a document's file is checked as one its saver may attach only when it is
    # newly given; a change keeping the file it has doesn't check it again. Whoever may change
    # a document writes its file through it, so the file is taken off here by hand (a save
    # refuses to take off a file a document holds) to make one that would fail the check.
    from moolakata.store.entities.documents import Document

    jane, _, a_id, _ = couple
    b = book(jane, 2026, [a_id])
    up = jane.post(
        "/ui/api/documents", files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")}
    ).json()
    doc = make(jane, "TxDoc", bookId=b["id"], form="W-2", documentId=up["id"]).json()
    with server.db.tx(unscoped="test: a document's file taken off by hand") as s:
        s.get(Document, up["id"]).mark_deleted(a_id)
    got = saved(change(jane, "TxDoc", doc, notes="corrected copy expected"))
    assert (got["notes"], got["documentId"]) == ("corrected copy expected", up["id"])
