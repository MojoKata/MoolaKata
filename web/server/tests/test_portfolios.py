"""Portfolios as records (requirements S5.1): their accounts changed, kept and taken back,
the owner's choice alone; a portfolio deleted; and Holdings with what has no price or no
cost basis (S5.2.3)."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest
from conftest import make_user, sign_in
from edits import change, make, remove, saved
from edits import share as shared
from sqlalchemy import select
from test_accounts import add, new_account

from moolakata import clock, valuation
from moolakata.errors import Problem
from moolakata.ledger.types import LABELS
from moolakata.store.entities.accounts import Account
from moolakata.store.entities.core import Activity
from moolakata.store.entities.sharing import Portfolio, PortfolioAccount
from moolakata.store.entities.users import User
from moolakata.ui import portfolios

AVATAR = "data:image/png;base64,iVBORw0KGgo="


def with_avatar(server, user_id: str) -> None:
    with server.db.tx(unscoped="test: an avatar") as s:
        s.get(User, user_id).avatar = AVATAR


def errors(r) -> list[tuple[str, str, str]]:
    assert r.status_code == 422, r.text
    return [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]]


def brokerage(c, name="Brokerage", symbol="XQZ"):
    """Cash of 1,000.00 from Jan 2, 2026; two shares bought at 100 on Feb 2 and one at 150 on
    Mar 2: worth 1,000.00 on Feb 15 and 1,100.00 from Mar 2 on, priced by its own trades."""
    a = new_account(c, name=name, type="brokerage")
    add(c, a["id"], "1000.00", "2026-01-02", kind="deposit")
    add(c, a["id"], "-200.00", "2026-02-02", kind="buy", symbol=symbol, quantity="2", price="100")
    add(c, a["id"], "-150.00", "2026-03-02", kind="buy", symbol=symbol, quantity="1", price="150")
    return a


def made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def kinds(c) -> list[str]:
    return [x["kind"] for x in c.get("/ui/api/activity").json()["items"]]


def test_a_portfolios_accounts_are_taken_out_and_put_back_by_its_owner_alone(server):
    make_user(server, "jane")
    john = make_user(server, "john")
    jane, johns = sign_in(server, "jane"), sign_in(server, "john")
    one = new_account(jane, name="One", openingBalance="100.00", openingDate="2026-01-01")
    two = new_account(jane, name="Two", mask="1111", openingBalance="50.00",
                      openingDate="2026-01-01")  # fmt: skip
    p = made(make(jane, "Portf", name="Both", accountIds=[one["id"], two["id"]]))

    # Two taken out, then put back: its membership is kept and restored, not made again.
    p = saved(change(jane, "Portf", p, accountIds=[one["id"]]))
    assert p["accountIds"] == [one["id"]] and p["value"] == "100.00"
    p = saved(change(jane, "Portf", p, accountIds=[one["id"], two["id"]]))
    assert sorted(p["accountIds"]) == sorted([one["id"], two["id"]]) and p["value"] == "150.00"
    assert kinds(jane).count("portfolio.updated") == 2

    # Saved as it is: nothing changes, and nothing is recorded.
    version = p["version"]
    p = saved(change(jane, "Portf", p, name="Both", benchmark="VT"))
    assert p["version"] == version and kinds(jane).count("portfolio.updated") == 2

    # John, sharing it at write, renames it, but the accounts are the owner's choice.
    for a in (one, two):
        shared(jane, "account", a["id"], users={john.id: "read"})
    shared(jane, "portfolio", p["id"], users={john.id: "write"})
    his = johns.get(f"/ui/api/portfolios/{p['id']}").json()
    r = change(johns, "Portf", his, accountIds=[one["id"]])
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("accountIds", "owner-only", "Only the owner chooses the accounts.")
    ]
    his = saved(change(johns, "Portf", his, name="Ours"))
    assert his["name"] == "Ours"


def test_a_portfolio_holds_only_its_own_accounts(server):
    # S5.1: two portfolios of different accounts, each read with its own alone.
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    one = new_account(jane, name="One", openingBalance="100.00", openingDate="2026-01-01")
    two = new_account(jane, name="Two", mask="1111", openingBalance="50.00",
                      openingDate="2026-01-01")  # fmt: skip
    a = made(make(jane, "Portf", name="A", accountIds=[one["id"]]))
    b = made(make(jane, "Portf", name="B", accountIds=[two["id"]]))
    for p, account, value in ((a, one, "100.00"), (b, two, "50.00")):
        row = jane.get(f"/ui/api/portfolios/{p['id']}").json()
        assert (row["accountIds"], row["value"]) == ([account["id"]], value)


def test_a_portfolios_figures_read_its_own_accounts_against_its_own_benchmark(server):
    # S5.1, S5.2: a portfolio's series, returns and holdings are of its own accounts alone,
    # measured against the benchmark it was given; All my accounts' against VT.
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    one = new_account(jane, name="One", openingBalance="100.00", openingDate="2026-01-01")
    two = new_account(jane, name="Two", mask="1111", openingBalance="50.00",
                      openingDate="2026-01-01")  # fmt: skip
    p = made(make(jane, "Portf", name="Spy", benchmark="SPY", accountIds=[one["id"]]))
    url = f"/ui/api/portfolios/{p['id']}"
    series = jane.get(f"{url}/series").json()
    assert (series["benchmark"], series["end"]) == ("SPY", "100.00")
    assert [r["id"] for r in jane.get(f"{url}/returns").json()["items"]] == [one["id"], p["id"]]
    assert jane.get(f"{url}/holdings").json()["total"] == "100.00"
    everything = jane.get("/ui/api/portfolios/all/series").json()
    assert (everything["benchmark"], everything["end"]) == ("VT", "150.00")
    assert two["id"] in [
        r["id"] for r in jane.get("/ui/api/portfolios/all/returns").json()["items"]
    ]


def test_a_portfolio_deleted_is_gone_and_recorded(server):
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    p = made(make(jane, "Portf", name="Old", accountIds=[]))
    assert remove(jane, "Portf", p).status_code == 200
    assert jane.get(f"/ui/api/portfolios/{p['id']}").status_code == 404
    assert "portfolio.deleted" in kinds(jane)


def test_holdings_name_a_holding_without_a_price_or_a_basis_with_neither(server):
    """Shares moved in with no lots typed and nothing to price them: Holdings lists them with
    no value, cost basis, gain or weight, never a value of 0."""
    make_user(server, "jane")
    jane = sign_in(server, "jane")
    a = new_account(jane, name="Brokerage", type="brokerage")
    add(jane, a["id"], "0.00", "2026-09-10", kind="transfer-in", symbol="XNOPRICEZ",
        quantity="3")  # fmt: skip
    p = made(make(jane, "Portf", name="Moved", accountIds=[a["id"]]))
    (h,) = jane.get(f"/ui/api/portfolios/{p['id']}/holdings").json()["holdings"]
    assert h["symbol"] == "XNOPRICEZ" and h["quantity"] == 3
    assert h["value"] is h["costBasis"] is h["gain"] is h["weight"] is None


def test_all_my_accounts_is_the_readers_own_implicit_portfolio(server):
    # S5.1: everyone's implicit first portfolio, of their own accounts, against VT, never
    # changed, shared or deleted.
    jane = make_user(server, "jane")
    with_avatar(server, jane.id)
    c = sign_in(server, "jane")
    one = new_account(c, name="One", openingBalance="100.00", openingDate="2026-01-01")
    assert c.get("/ui/api/portfolios/all").json() == {
        "id": "all",
        "name": "All my accounts",
        "implicit": True,
        "ownerId": jane.id,
        "ownerName": "Jane",
        "ownerAvatar": AVATAR,
        "access": {
            "mine": True,
            "writable": False,
            "deletable": False,
            "shareable": False,
            "configurable": False,
        },
        "benchmark": "VT",
        "accountIds": [one["id"]],
        # Every account it is built from, by name, kind and id (S10.3.4): all her own, so shared.
        "builtFrom": [
            {
                "id": one["id"],
                "name": "One",
                "type": one["type"],
                "typeLabel": LABELS[one["type"]],
                "shared": True,
            }
        ],
        "value": "100.00",
        "sharedWith": 0,
        "notes": None,
        "version": 1,
    }


def test_a_portfolio_names_its_owner_and_counts_its_people_for_who_may_share_it(server):
    # S5.1, S10.4: a portfolio read by someone it is shared with names its owner, face too;
    # how many others hold it is told to who may share it, its owner, and to no one else.
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    with_avatar(server, jane.id)
    janes, johns = sign_in(server, "jane"), sign_in(server, "john")
    p = made(make(janes, "Portf", name="Ours", accountIds=[]))
    assert (p["implicit"], p["sharedWith"]) == (False, 0)
    shared(janes, "portfolio", p["id"], users={john.id: "read"})
    for c, sharing in ((janes, 1), (johns, 0)):
        row = c.get(f"/ui/api/portfolios/{p['id']}").json()
        assert (row["implicit"], row["ownerId"], row["ownerAvatar"], row["sharedWith"]) == (
            False, jane.id, AVATAR, sharing)  # fmt: skip


def test_a_portfolios_value_counts_an_investing_accounts_holdings(server):
    # S5.1: an investing account is worth its cash and its holdings at their prices,
    # any other account its cash alone.
    make_user(server, "jane")
    c = sign_in(server, "jane")
    a = brokerage(c)
    b = new_account(c, name="Checking", openingBalance="50.00", openingDate="2026-01-01")
    p = made(make(c, "Portf", name="Both", accountIds=[a["id"], b["id"]]))
    assert p["value"] == "1150.00"


def test_a_portfolios_value_on_a_day_asks_that_days_prices_once(server, monkeypatch):
    # What the accounts were worth on a day, at that day's prices; every investing account's
    # prices are asked for at once, per owner, not once per account.
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    ids_ = [brokerage(c)["id"], brokerage(c, "Other", "XRZ")["id"]]
    ids_.append(new_account(c, openingBalance="50.00", openingDate="2026-01-01")["id"])
    asked = []
    tiers = valuation._tiers

    def counted(s, instrument_ids, first, last, owner):
        asked.append((len(instrument_ids), first, last))
        return tiers(s, instrument_ids, first, last, owner)

    monkeypatch.setattr(valuation, "_tiers", counted)
    day = dt.date(2026, 2, 15)
    with server.db.read(user=jane.id) as s:
        accounts = [s.get(Account, i) for i in ids_]
        assert str(portfolios.value_of(s, accounts, day)) == "2050.00"
    assert asked == [(2, day, day)]


def test_a_portfolios_name_benchmark_and_accounts_are_checked_saying_why(server):
    # A name of 1 to 80 characters, a benchmark of the three (S5.2.1), and only accounts the
    # maker can see (S5.1); each refusal at its field, in the words the form shows.
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    his = new_account(john, name="His")
    assert made(make(jane, "Portf", name="x" * 80, accountIds=[]))["name"] == "x" * 80
    r = make(jane, "Portf", name="x" * 81, benchmark="QQQ", accountIds=[his["id"]])
    assert errors(r) == [
        ("name", "name-invalid", "Must be a name of 1 to 80 characters."),
        ("benchmark", "benchmark-invalid", "Must be a benchmark such as VT, SPY or a 60/40 mix."),
        ("accountIds", "account-unknown", "Must be accounts you own or that are shared with you."),
    ]


def test_a_save_takes_accounts_out_and_puts_others_in_at_one_instant_by_its_saver(
    server, monkeypatch
):
    # One save, one instant: an account taken out of a portfolio is gone at the
    # moment another is put in, and names who took it out (schema.md §4.1).
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    one, two, three = (new_account(c, name=n, mask=m) for n, m in
                       (("One", "1111"), ("Two", "2222"), ("Three", "3333")))  # fmt: skip
    p = made(make(c, "Portf", name="P", accountIds=[one["id"], two["id"]]))
    # A clock a microsecond on at each reading: one instant for the save is the code's
    # choice, not a frozen clock's.
    start = clock.now()
    ticks = iter(start + dt.timedelta(microseconds=i) for i in range(10**6))
    monkeypatch.setattr(clock, "now", lambda: next(ticks))
    saved(change(c, "Portf", p, accountIds=[two["id"], three["id"]]))
    monkeypatch.undo()
    with server.db.read(unscoped="test: a portfolio's accounts") as s:
        rows = {m.accountId: m for m in s.scalars(
            select(PortfolioAccount).where(PortfolioAccount.portfolioId == p["id"]))}  # fmt: skip
    put_in = rows[three["id"]].createdAt
    assert put_in > start
    assert (rows[one["id"]].deletedAt, rows[one["id"]].deletedById) == (put_in, jane.id)
    assert rows[two["id"]].deletedAt is None


def test_a_portfolio_is_made_as_its_maker_chose_and_recorded_as_theirs(server):
    # S5.1, S5.2.1: a new portfolio keeps the benchmark and notes it was made with, and its
    # making is recorded as its maker's, about it, theirs to see (S13.4).
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    one = new_account(c, name="One", openingBalance="100.00", openingDate="2026-01-01")
    p = made(make(c, "Portf", name="Long", benchmark="SPY", notes="For later",
                  accountIds=[one["id"]]))  # fmt: skip
    row = c.get(f"/ui/api/portfolios/{p['id']}").json()
    assert (row["benchmark"], row["notes"], row["accountIds"]) == ("SPY", "For later", [one["id"]])
    with server.db.read(unscoped="test: a portfolio's activity") as s:
        about = s.scalars(select(Activity).where(Activity.subjectId == p["id"]))
        entries = [(a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId) for a in about]
    assert entries == [("portfolio.created", jane.id, "portfolio", p["id"], jane.id)]


def test_a_portfolios_reader_is_refused_a_change_or_a_delete_as_a_reader(server):
    # S10.4: a portfolio shared at read is the reader's to read, not change: a change or a
    # delete is refused for that, before its version or its owner's rights are weighed.
    make_user(server, "jane")
    john = make_user(server, "john")
    janes, johns = sign_in(server, "jane"), sign_in(server, "john")
    p = made(make(janes, "Portf", name="Ours", accountIds=[]))
    shared(janes, "portfolio", p["id"], users={john.id: "read"})
    his = johns.get(f"/ui/api/portfolios/{p['id']}").json()
    read_only = [(None, "share-read-only", "You can read this portfolio but not change it.")]
    for r in (remove(johns, "Portf", his), change(johns, "Portf", {**his, "version": 0}, name="X")):
        assert r.status_code == 403, r.text
        assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == read_only
    assert janes.get(f"/ui/api/portfolios/{p['id']}").json()["name"] == "Ours"


def entries(server, portfolio_id: str) -> list[tuple]:
    """The portfolio's own entries after its making, its shares' aside, oldest first."""
    with server.db.read(unscoped="test: a portfolio's activity") as s:
        about = s.scalars(
            select(Activity)
            .where(Activity.subjectId == portfolio_id, Activity.kind.like("portfolio.%"),
                   Activity.kind != "portfolio.created")
            .order_by(Activity.id)
        )  # fmt: skip
        return [(a.kind, a.actorId, a.subjectKind, a.subjectId, a.ownerId, json.loads(a.detail))
                for a in about]  # fmt: skip


def test_a_portfolios_change_keeps_its_notes_as_written_and_is_recorded_naming_what_changed(
    server,
):
    # S5.1, S5.2.1: a change trims the name, as making it does, and keeps the notes as
    # written, cleared too; each save is recorded as its saver's, about the portfolio, its
    # owner's to see (S13.4), naming the fields it changed in the form's order.
    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    one = new_account(c, name="One", openingBalance="100.00", openingDate="2026-01-01")
    p = made(make(c, "Portf", name="Old", accountIds=[]))
    p = saved(change(c, "Portf", p, name="  Long  ", benchmark="SPY", notes="  For later  ",
                     accountIds=[one["id"]]))  # fmt: skip
    assert (p["name"], p["benchmark"], p["notes"], p["accountIds"]) == (
        "Long", "SPY", "  For later  ", [one["id"]])  # fmt: skip
    p = saved(change(c, "Portf", p, notes=None))
    assert p["notes"] is None
    assert entries(server, p["id"]) == [
        ("portfolio.updated", jane.id, "portfolio", p["id"], jane.id,
         {"fields": ["name", "benchmark", "notes", "accounts"]}),
        ("portfolio.updated", jane.id, "portfolio", p["id"], jane.id, {"fields": ["notes"]}),
    ]  # fmt: skip


def test_a_writer_who_cant_see_every_account_changes_the_rest(server):
    # S5.1.1: a portfolio shared at write may hold accounts its writer can't see; left as
    # they are, they are not judged, and the writer's change is saved and recorded as theirs.
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    janes, johns = sign_in(server, "jane"), sign_in(server, "john")
    one = new_account(janes, name="One", openingBalance="100.00", openingDate="2026-01-01")
    two = new_account(janes, name="Two", mask="1111")
    p = made(make(janes, "Portf", name="Ours", accountIds=[one["id"], two["id"]]))
    shared(janes, "account", one["id"], users={john.id: "read"})
    shared(janes, "portfolio", p["id"], users={john.id: "write"})
    his = johns.get(f"/ui/api/portfolios/{p['id']}").json()
    assert saved(change(johns, "Portf", his, name="Renamed"))["name"] == "Renamed"
    assert entries(server, p["id"]) == [
        ("portfolio.updated", john.id, "portfolio", p["id"], jane.id, {"fields": ["name"]})
    ]


def test_a_portfolios_change_is_refused_to_its_reader_by_the_change_itself(server):
    # S10.4: the change asks for write access of its own, not only the save's read of the
    # record before it (a second guard, kept, tested on its own).
    make_user(server, "jane")
    john = make_user(server, "john")
    janes = sign_in(server, "jane")
    p = made(make(janes, "Portf", name="Ours", accountIds=[]))
    shared(janes, "portfolio", p["id"], users={john.id: "read"})
    body = portfolios.PortfolioRecord(name="Theirs", accountIds=[])
    with pytest.raises(Problem) as e, server.db.tx(user=john.id) as s:
        ctx = SimpleNamespace(s=s, caller=SimpleNamespace(id=john.id))
        portfolios._portfolio_update(ctx, s.get(Portfolio, p["id"]), body)
    assert (e.value.status, e.value.code, e.value.detail) == (
        403, "share-read-only", "You can read this portfolio but not change it.")  # fmt: skip
    assert janes.get(f"/ui/api/portfolios/{p['id']}").json()["name"] == "Ours"


def test_a_portfolio_is_deleted_by_its_owner_alone_and_recorded_as_theirs(server):
    # S10.4: a writer it is shared with changes it but may not delete it; its owner's delete
    # names who deleted it (schema.md §4.1) and is recorded as theirs, about it (S13.4).
    jane = make_user(server, "jane")
    john = make_user(server, "john")
    janes, johns = sign_in(server, "jane"), sign_in(server, "john")
    p = made(make(janes, "Portf", name="Ours", accountIds=[]))
    shared(janes, "portfolio", p["id"], users={john.id: "write"})
    r = remove(johns, "Portf", johns.get(f"/ui/api/portfolios/{p['id']}").json())
    assert r.status_code == 403, r.text
    assert [(e["field"], e["code"], e["message"]) for e in r.json()["errors"]] == [
        (None, "owner-only", "Only the portfolio's owner can do this.")
    ]
    assert (
        remove(janes, "Portf", janes.get(f"/ui/api/portfolios/{p['id']}").json()).status_code == 200
    )
    with server.db.read(unscoped="test: a deleted portfolio") as s:
        row = s.get(Portfolio, p["id"])
        assert (row.deletedAt is not None, row.deletedById) == (True, jane.id)
    assert entries(server, p["id"]) == [
        ("portfolio.deleted", jane.id, "portfolio", p["id"], jane.id, {})
    ]


def test_a_portfolios_version_moves_with_its_accounts_under_a_fixed_clock(server, monkeypatch):
    # S13.8.11: a save that changes only which accounts a portfolio holds moves its version,
    # so a copy read before it is stale; the clock fixed (the generated mockup's build) is no
    # exception, though the portfolio's stamp then reads the same instant as before (GH #819).
    make_user(server, "jane")
    c = sign_in(server, "jane")
    one = new_account(c, name="One", mask="1111")
    monkeypatch.setattr(clock, "_fixed", clock.now())
    p = made(make(c, "Portf", name="P", accountIds=[]))
    assert saved(change(c, "Portf", p, accountIds=[one["id"]]))["version"] == p["version"] + 1


def test_a_save_of_a_portfolios_accounts_moves_its_version_by_one(server):
    """S13.8.11: with the clock running, a save changing only a portfolio's accounts moves its
    version by one, the stamp alone moving it (GH #819)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    one = new_account(c, name="One", mask="1111")
    p = made(make(c, "Portf", name="P", accountIds=[]))
    assert saved(change(c, "Portf", p, accountIds=[one["id"]]))["version"] == p["version"] + 1


def test_a_save_of_a_portfolios_name_and_accounts_moves_its_version_by_one_under_a_fixed_clock(
    server, monkeypatch
):
    """S13.8.11: under a fixed clock (S12.9) a save changing a portfolio's name and its
    accounts moves its version by one, not once for each (GH #819)."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    one = new_account(c, name="One", mask="1111")
    monkeypatch.setattr(clock, "_fixed", clock.now())
    p = made(make(c, "Portf", name="P", accountIds=[]))
    p2 = saved(change(c, "Portf", p, name="Q", accountIds=[one["id"]]))
    assert p2["version"] == p["version"] + 1


def test_a_portfolios_returns_say_which_periods_had_nothing_invested(server):
    """S5.2.2: a period the history reaches over with no money in it at any point says so, a
    dash for nothing invested: emptied in February 2025, the account had nothing in the year
    to October 2026 or any shorter period; three and five years back reach past its start."""
    make_user(server, "jane")
    c = sign_in(server, "jane")
    clock.fix(dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    try:
        a = new_account(c, name="Emptied", mask="1111", openingBalance="0.00",
                        openingDate="2024-12-31")  # fmt: skip
        add(c, a["id"], "1000.00", "2025-01-02", kind="deposit")
        add(c, a["id"], "-1000.00", "2025-02-01", kind="withdrawal")
        p = make(c, "Portf", name="Mine", accountIds=[a["id"]]).json()
        rows = c.get(f"/ui/api/portfolios/{p['id']}/returns").json()["items"]
    finally:
        clock.fix(None)
    assert [(r["name"], r["empty"]) for r in rows] == [
        ("Emptied", ["1M", "3M", "YTD", "1Y"]),
        ("Mine", ["1M", "3M", "YTD", "1Y"]),
    ]
