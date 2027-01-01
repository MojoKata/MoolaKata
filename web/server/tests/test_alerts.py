"""Alerts (requirements S12.11)."""

import contextlib
import datetime as dt
import json
import time

import courier_words
import pytest
from conftest import make_user, sign_in
from edits import make
from sqlalchemy import delete as sa_delete

from moolakata import alerts, clock, ids, settings, words
from moolakata import said as kept
from moolakata.ids import SYSTEM
from moolakata.said import Said, said
from moolakata.store.entities.accounts import Account, Import
from moolakata.store.entities.core import Activity, TaskRun
from moolakata.store.entities.prices import PriceSource

T0 = dt.datetime(2026, 10, 13, 12, 0, tzinfo=dt.UTC)


@pytest.fixture
def frozen():
    clock.fix(T0)
    yield
    clock.fix(None)


def at(**kw) -> None:
    clock.fix(T0 + dt.timedelta(**kw))


def told(x) -> tuple | str | None:
    """Words as these tests check them (S17.3.11): their code and values, a row's (Said) or an
    answer's (SaidOut); words kept as stored as they are."""
    if isinstance(x, Said):
        return x.code, x.values
    if isinstance(x, dict):
        return x["code"], x["values"]
    return x


def titles(opened) -> list:
    return [told(alerts.title_of(a)) for a in opened]


def _key(a) -> str:
    """A fixture alert's title by its value: the cause key it was made with (`entry.name`)."""
    return alerts.title_of(a).values["name"]


# An alert resolved by its cause clearing, as a row keeps it.
CLEARED = {"resolutionCode": "alert.resolved-cleared", "resolutionText": "the cause cleared"}


def failing_source(server, ok_hours_ago: float, error="Tiingo refused the key (HTTP 401)"):
    with server.db.tx(unscoped="test") as s:
        s.add(
            PriceSource(
                createdById=SYSTEM,
                id=ids.new_id("Src"),
                name="tiingo",
                enabled=True,
                lastOkAt=clock.now() - dt.timedelta(hours=ok_hours_ago),
                lastErrorText=error,
            )
        )


def set_source_error(server, error):
    from sqlalchemy import select

    with server.db.tx(unscoped="test") as s:
        src = s.scalars(select(PriceSource)).one()
        src.lastErrorCode, src.lastErrorText = None, error
        if error is None:
            src.lastOkAt = clock.now()


def listed(c) -> dict:
    r = c.get("/ui/api/alerts")
    assert r.status_code == 200, r.text
    return r.json()


def test_a_failing_source_alerts_admins_after_the_threshold(server, admin_client, frozen):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "sessionIdleMinutes", 10080, SYSTEM)
    jane = make_user(server, "jane")
    failing_source(server, ok_hours_ago=10)
    assert alerts.evaluate(server) == []
    assert listed(admin_client)["open"] == [], "not before 48 hours"
    at(hours=39)
    opened = alerts.evaluate(server)
    assert titles(opened) == [("alert.price-source-title", {"label": "Tiingo", "ago": 49 * 3600})]
    rows = listed(admin_client)["open"]
    assert rows[0]["forAdmins"] and rows[0]["link"] == "/ui/settings/prices"
    assert admin_client.get("/ui/api/badges").json() == {"alerts": 1}
    assert listed(sign_in(server, "jane"))["open"] == [], f"not for {jane.username}"
    # It stays one alert, however often the source fails again.
    at(hours=60)
    assert alerts.evaluate(server) == []
    assert len(listed(admin_client)["open"]) == 1
    # The source answers again: resolved by itself.
    set_source_error(server, None)
    alerts.evaluate(server)
    body = listed(admin_client)
    assert body["open"] == [] and told(body["resolved"][0]["resolution"]) == (
        "alert.resolved-cleared",
        {},
    )
    assert admin_client.get("/ui/api/badges").json() == {}


def test_the_threshold_is_a_setting(server, admin_client, frozen):
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "alertSourceMinutes", 360, SYSTEM)
    failing_source(server, ok_hours_ago=7)
    assert len(alerts.evaluate(server)) == 1


def test_a_failing_source_names_its_failure_by_the_code_the_refresh_kept(
    server, admin_client, frozen
):
    """S12.11, S17.3.11: a refresh keeps a source's failure by its code and values, and the
    alert names it by them, its words the table's."""
    from sqlalchemy import select

    from moolakata.prices.refresh import keep_error

    failing_source(server, ok_hours_ago=10)
    failure = words.entry("state.price-not-listed", label="Tiingo", symbol="VTI")
    with server.db.tx(unscoped="test") as s:
        keep_error(s.scalars(select(PriceSource)).one(), failure)
    at(hours=39)
    (a,) = alerts.evaluate(server)
    about = kept.read(a, "about")
    assert told(about) == ("alert.price-source-about", {"error": [failure]})
    assert about.plain() == "price source · Tiingo does not list VTI"
    (row,) = listed(admin_client)["open"]
    shown = row["about"]
    assert (shown["code"], shown["text"]) == ("alert.price-source-about", about.plain())


def test_a_failed_backup_alerts_at_once_and_resolves(server, admin_client, frozen):
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    assert titles(alerts.evaluate(server)) == [("alert.backup-title", {})]
    with server.db.tx(unscoped="test") as s:
        s.get(TaskRun, "backups").error = None
    alerts.evaluate(server)
    assert listed(admin_client)["open"] == []


def test_an_overdue_statement_alerts_the_accounts_owner(server, admin_client, frozen):
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        a = Account(
            id=ids.new_id("Acct"),
            ownerId=jane.id,
            name="Joint Household",
            type="checking",
            keptBy='["file"]',
        )
        s.add(a)
        s.flush()
        s.add(
            Import(
                id=ids.new_id("Imprt"),
                accountId=a.id,
                userId=jane.id,
                format="ofx",
                fileName="aug.ofx",
                fileHash="x",
                coveredFrom=dt.date(2026, 7, 26),
                coveredTo=dt.date(2026, 8, 25),
            )
        )
    # Due Sep 25, overdue from Oct 10 after 15 days' grace; today is Oct 13.
    alerts.evaluate(server)
    c = sign_in(server, "jane")
    rows = listed(c)["open"]
    assert [told(r["title"]) for r in rows] == [
        ("alert.statement-overdue-title",
         {"account": "Joint Household", "statement": "the September statement"})
    ]  # fmt: skip
    assert told(rows[0]["about"]) == (
        "alert.statement-overdue-about",
        {"interval": "monthly", "ended": "Aug 25", "due": "Oct 10"},
    )
    assert not rows[0]["forAdmins"]
    assert listed(admin_client)["open"] == [], "an admin never sees someone's account"
    # A statement covering it clears it; one kept without reading counts.
    with server.db.tx(unscoped="test") as s:
        s.add(
            Import(
                id=ids.new_id("Imprt"),
                accountId=a.id,
                userId=jane.id,
                format="kept",
                fileName="sep.pdf",
                fileHash="y",
                coveredFrom=dt.date(2026, 8, 26),
                coveredTo=dt.date(2026, 9, 25),
            )
        )
    alerts.evaluate(server)
    assert listed(c)["open"] == []


def test_dismissed_is_each_persons_own(server, admin_client, frozen):
    """S12.11.4: an alert dismissed leaves that person's badge and list alone; another's
    keeps it."""
    make_user(server, "root2", admin=True)
    other = sign_in(server, "root2")
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    alerts.evaluate(server)
    assert admin_client.get("/ui/api/badges").json() == {"alerts": 1}
    assert other.get("/ui/api/badges").json() == {"alerts": 1}
    aid = listed(other)["open"][0]["id"]
    assert other.post(f"/ui/api/alerts/{aid}/dismiss").status_code == 204
    assert listed(other)["open"] == [] and other.get("/ui/api/badges").json() == {}
    assert len(listed(admin_client)["open"]) == 1
    assert admin_client.get("/ui/api/badges").json() == {"alerts": 1}
    assert other.post(f"/ui/api/alerts/{aid}/dismiss").status_code == 404
    # Nothing marks an alert seen any more (S12.1.1.1).
    assert admin_client.post("/ui/api/alerts/seen").status_code in (404, 405)


def test_the_phrase_check_comes_due_after_a_year(server, admin_client, frozen):
    created = server.store.keys.ring.master_created
    clock.fix(created + dt.timedelta(days=364))
    assert alerts.evaluate(server) == []
    clock.fix(created + dt.timedelta(days=366))
    assert sorted(a.kind for a in alerts.evaluate(server)) == ["key-rotation", "phrase-check"]
    # S15.6.5: every unlock is a check as well, so one resolves it.
    from moolakata import activity

    with server.db.tx(unscoped="test") as s:
        activity.record(s, "key.unlocked", actor=SYSTEM, for_admins=True)
    alerts.evaluate(server)
    from moolakata.store.entities.alerts import Alert

    with server.db.read(unscoped="test") as s:
        still = {a.kind for a in s.query(Alert).filter(Alert.resolvedAt.is_(None))}
    assert still == {"key-rotation"}


def test_the_rotation_reminder_follows_its_setting(server, admin_client, frozen):
    # Due after the period Settings › Key Storage sets (S15.8.4); off, never.
    created = server.store.keys.ring.master_created
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "keyReminderMonths", 6, SYSTEM)
    clock.fix(created + dt.timedelta(days=190))
    assert [a.kind for a in alerts.evaluate(server)] == ["key-rotation"]
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "keyReminderMonths", 0, SYSTEM)
    assert alerts.evaluate(server) == []


def test_an_option_expiring_within_a_week_and_a_pledge_due(server, frozen):
    # To the account's owner, and to the organization's (S12.11.1.3, S7.9.5).
    from test_accounts import new_account
    from test_options import opt

    make_user(server, "jane")
    c = sign_in(server, "jane")
    brk = new_account(c, name="Brokerage", type="brokerage")
    opt(c, brk["id"], "sell-to-open", "2026-10-01", "1.00", expiry="2026-10-16", fees="0")
    org = make(c, "Orgzn", name="Food Bank", deductible=True, pledge="50.00", pledgeEvery="month")
    assert org.status_code == 200, org.text
    assert titles(alerts.evaluate(server)) == [
        ("alert.option-expiring-title", {"symbol": "MSFT 16 Oct 26 480 P", "days": 3})
    ]
    at(days=13)  # Oct 26: the month's pledge is due; the option has expired
    assert "pledge-due" in [a.kind for a in alerts.evaluate(server)]
    from moolakata.store.entities.alerts import Alert

    with server.db.read(unscoped="test") as s:
        open_ = {a.kind for a in s.query(Alert).filter(Alert.resolvedAt.is_(None))}
    assert "option-expiring" not in open_ and "pledge-due" in open_


def _outbox_subjects(server) -> list[str]:
    """Each waiting email's subject, as Courier writes it (S19.7.3.4)."""
    return [courier_words.subject(w) for w in server.services.mailer.waiting()]


def _text(w) -> str:
    """A waiting email's text part, as Courier's template writes it (S19.7.3)."""
    return courier_words.text(w)


def test_each_alert_is_emailed_once_when_smtp_is_set(server, admin_client, frozen):
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    alerts.evaluate(server)
    assert _outbox_subjects(server) == [], "no SMTP: nothing is sent"
    with server.db.tx(unscoped="test") as s:
        s.get(TaskRun, "backups").error = None
    alerts.evaluate(server)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        s.get(TaskRun, "backups").error = "disk full again"
    alerts.evaluate(server)
    alerts.evaluate(server)
    assert _outbox_subjects(server) == ["MoolaKata · Alert: Backup failed"]


def test_the_daily_summary_goes_once_a_day_after_its_time(server, frozen):
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        a = Account(
            id=ids.new_id("Acct"),
            ownerId=jane.id,
            name="Savings",
            type="savings",
            keptBy='["file"]',
        )
        s.add(a)
        s.flush()
        s.add(
            Import(
                id=ids.new_id("Imprt"),
                accountId=a.id,
                userId=jane.id,
                format="csv",
                fileName="a.csv",
                fileHash="y",
                coveredTo=dt.date(2026, 8, 1),
            )
        )
    alerts.evaluate(server)
    # 12:00 UTC is 08:00 in New York, past the 07:00 default.
    with server.db.tx(unscoped="test") as s:
        from moolakata.store.entities.users import User

        s.get(User, jane.id).timeZone = "America/New_York"
    assert alerts.daily_summaries(server) == 1
    assert alerts.daily_summaries(server) == 0, "once a day"
    assert _outbox_subjects(server)[-1] == "MoolaKata · 1 new alert"
    at(days=1)
    assert alerts.daily_summaries(server) == 0, "none on a day without new alerts"


def test_reading_without_its_file_sandbox_alerts_admins(server, admin_client, frozen):
    # S9.8.4.2: a host without Landlock keeps reading on, and admins are told while it lasts.
    from moolakata import parsing

    alerts.evaluate(server)
    assert listed(admin_client)["open"] == []
    parsing.PINNED = False
    alerts.evaluate(server)
    (a,) = listed(admin_client)["open"]
    assert (told(a["title"]), told(a["about"])) == (("alert.sandbox-title", {}),
                                                    ("alert.sandbox-about", {}))  # fmt: skip
    assert a["link"] == "/ui/settings/documents"
    parsing.PINNED = True
    alerts.evaluate(server)
    assert listed(admin_client)["open"] == []


def test_every_check_names_the_keys_it_keeps_when_it_fails():
    assert {fn.__name__ for fn in alerts.CHECKS} == set(alerts._KEYS)


def _key_heads(fn) -> list[str]:
    """The literal start of every cause key the check writes: `f"link:{link.id}"` → "link:"."""
    import ast
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    heads = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "key":
            v = node.value
            while isinstance(v, ast.BinOp):  # "bitcoin" + (…)
                v = v.left
            if isinstance(v, ast.JoinedStr):
                v = v.values[0]
            assert isinstance(v, ast.Constant), ast.dump(node)
            heads.append(v.value)
    return heads


def test_a_failed_check_holds_back_its_own_keys_and_no_other_checks():
    """S12.11.2: each key a check writes has one of its stems, and no other check's."""
    for fn in alerts.CHECKS:
        heads = _key_heads(fn)
        assert heads, fn.__name__
        for head in heads:
            key = head + "x" if head.endswith(":") else head
            owners = [n for n, stems in alerts._KEYS.items() if alerts._held_back(key, stems)]
            assert owners == [fn.__name__], (key, owners)


@contextlib.contextmanager
def broken_check(name: str):
    """The check called `name` raises while the block runs."""

    def broken(s, server):
        raise RuntimeError("a check that cannot run")
        yield

    i = next(i for i, fn in enumerate(alerts.CHECKS) if fn.__name__ == name)
    keep = alerts.CHECKS[i]
    broken.__name__ = name
    alerts.CHECKS[i] = broken
    try:
        yield
    finally:
        alerts.CHECKS[i] = keep


def test_a_check_that_fails_leaves_its_alerts_open_and_unsent(server, admin_client, frozen):
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    alerts.evaluate(server)
    before = [told(a["title"]) for a in listed(admin_client)["open"]]
    assert before == [("alert.backup-title", {})]
    with server.db.tx(unscoped="test") as s:
        s.get(TaskRun, "backups").error = None
    with broken_check("backups"):
        assert alerts.evaluate(server) == []  # nothing reopened, so nothing sent again
    assert [told(a["title"]) for a in listed(admin_client)["open"]] == before
    alerts.evaluate(server)  # the check runs again: the backup is fixed
    assert listed(admin_client)["open"] == []


def test_a_failing_check_holds_back_no_other_checks_source_alert(server, admin_client, frozen):
    """S12.11.2: while the linked servers' check fails, Tiingo's *source failing* alert, which
    the price sources' check raised, still resolves when Tiingo answers again."""
    failing_source(server, ok_hours_ago=50)
    assert titles(alerts.evaluate(server)) == [
        ("alert.price-source-title", {"label": "Tiingo", "ago": 50 * 3600})
    ]
    set_source_error(server, None)
    with broken_check("linked_servers"):
        alerts.evaluate(server)
    body = listed(admin_client)
    assert body["open"] == [] and told(body["resolved"][0]["resolution"]) == (
        "alert.resolved-cleared",
        {},
    )


def test_stale_values_with_no_import_alert_once_naming_the_oldest(server, frozen):
    """Holdings valued from statements an account has no import for (no next statement is
    due, so none is overdue) alert when stale: one alert for the account, naming the oldest."""
    from test_accounts import new_account

    from moolakata.store.entities.accounts import Holding, Instrument

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c, name="Old plan", type="brokerage")
    with server.db.tx(unscoped="test") as s:
        s.get(Account, acct["id"]).statementInterval = "monthly"
        for symbol, ended in (("XJULZ", dt.date(2026, 7, 31)), ("XAUGZ", dt.date(2026, 8, 31))):
            fund = Instrument(id=ids.new_id("Instr"), symbol=symbol, instrumentClass="mutual-fund")
            s.add(fund)
            s.flush()
            s.add(Holding(id=ids.new_id("Hold"), accountId=acct["id"], instrumentId=fund.id,
                          asOf=ended, quantity=10, marketValue=1000))  # fmt: skip
    at(days=2)  # Oct 15: Aug 31's next statement is due, and Jul 31's was a month ago
    alerts.evaluate(server)
    (a,) = [
        a for a in listed(sign_in(server, "jane"))["open"] if a["kind"] == "statement-value-old"
    ]
    assert told(a["about"]) == ("alert.stale-valuation-about", {"old": "2026-07-31"})


def test_a_holding_valued_from_a_stale_statement_alerts_its_owner(server, frozen):
    # S4.3, S12.11.1.2: a statement's value is stale once the statement after it is
    # overdue (S1.11.7.3), and alerts only when that statement's own alert isn't already up: a
    # plan whose next statement is late gets the overdue alert alone, and a newer import that
    # doesn't value the holding leaves it stale and alerting. An account expecting no
    # statements counts as yearly.
    from test_accounts import new_account

    from moolakata.store.entities.accounts import Holding, Instrument

    jane = make_user(server, "jane")
    c = sign_in(server, "jane")
    plan = new_account(c, name="Plan", type="401k")
    kept = new_account(c, name="Kept", type="brokerage")

    def statement(acct, every, name, symbol, ended):
        with server.db.tx(unscoped="test") as s:
            s.get(Account, acct["id"]).statementInterval = every
            fund = Instrument(id=ids.new_id("Instr"), symbol=symbol, instrumentClass="mutual-fund")
            s.add(fund)
            s.flush()
            s.add(Import(id=ids.new_id("Imprt"), accountId=acct["id"], userId=jane.id,
                         format="statement", fileName=name, fileHash=name,
                         coveredFrom=ended.replace(day=1), coveredTo=ended))  # fmt: skip
            s.add(Holding(id=ids.new_id("Hold"), accountId=acct["id"], instrumentId=fund.id,
                          asOf=ended, quantity=10, marketValue=1000))  # fmt: skip

    def stale(acct) -> list[bool]:
        c = sign_in(server, "jane")  # a fresh session on the day the clock is at
        got = c.get(f"/ui/api/accounts/{acct['id']}/holdings").json()["holdings"]
        return [h["stale"] for h in got]

    def raised() -> dict[str, dict]:
        alerts.evaluate(server)
        open_ = listed(sign_in(server, "jane"))["open"]
        return {a["kind"] + " " + a["title"]["values"]["account"]: a for a in open_}

    # Both stale from Oct 30: Jun 30, a quarter and 30 days on; Aug 31, 2025, a year and 60.
    statement(plan, "quarterly", "q2.pdf", "XPLANZ", dt.date(2026, 6, 30))
    statement(kept, "none", "aug.pdf", "XKEPTZ", dt.date(2025, 8, 31))
    at(days=16)
    assert raised() == {}
    assert stale(plan) == stale(kept) == [False]
    at(days=17)
    assert stale(plan) == stale(kept) == [True]
    got = raised()
    assert set(got) == {"statement-overdue Plan", "statement-value-old Kept"}
    a = got["statement-value-old Kept"]
    assert told(a["title"]) == ("alert.stale-valuation-title", {"account": "Kept"})
    assert told(a["about"]) == ("alert.stale-valuation-about", {"old": "2025-08-31"})
    assert a["link"] == f"/ui/accounts/{kept['id']}/holdings"

    # The plan's July–September download arrives without its positions: the holding's value
    # is still June's, stale, and now the value's own alert says so.
    with server.db.tx(unscoped="test") as s:
        s.add(Import(id=ids.new_id("Imprt"), accountId=plan["id"], userId=jane.id,
                     format="ofx", fileName="q3.ofx", fileHash="q3",
                     coveredFrom=dt.date(2026, 7, 1), coveredTo=dt.date(2026, 9, 30)))  # fmt: skip
    assert set(raised()) == {"statement-value-old Plan", "statement-value-old Kept"}
    assert stale(plan) == [True]


def _causes(server, check) -> list:
    with server.db.read(unscoped="test") as s:
        return list(check(s, server))


def test_bitcoin_wallets_not_checked_alert_admins_and_each_wallets_owner(server, frozen):
    """S1.6.2, S16.16: the explorer or node failing since its last good check tells admins
    and the owner of each wallet, after Settings › Alerts' hours; while it works, nothing."""
    jane = make_user(server, "jane")
    assert _causes(server, alerts.bitcoin_source) == []
    began = T0 - dt.timedelta(hours=50)
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="bitcoin", startedAt=began, finishedAt=began, error=None))
    assert _causes(server, alerts.bitcoin_source) == [], "the last run worked"
    with server.db.tx(unscoped="test") as s:
        # No wallet address checked yet: failing since the run that failed began.
        s.get(TaskRun, "bitcoin").error = "the explorer answered 503"
        s.add(Account(id=ids.new_id("Acct"), ownerId=jane.id, name="Cold storage",
                      type="crypto-wallet"))  # fmt: skip
    causes = _causes(server, alerts.bitcoin_source)
    assert [(c.key, c.user_id, c.link) for c in causes] == [
        ("bitcoin", None, "/ui/settings/bitcoin"),
        (f"bitcoin:{jane.id}", jane.id, "/ui/accounts"),
    ]
    assert {c.title.plain() for c in causes} == {"Bitcoin wallets not checked for 2 days"}
    assert {c.about.plain() for c in causes} == {"explorer or node · the explorer answered 503"}
    assert {c.since for c in causes} == {began}
    assert {c.delay for c in causes} == {dt.timedelta(hours=48)}


def test_a_linked_servers_new_certificate_or_its_failing_alerts_admins(server, frozen):
    """S11.6, link-protocol.md §4.5: a peer's changed certificate alerts at once, before its
    failing would; a peer not reached since its last error alerts after the source hours."""
    from moolakata.store.entities.links import Link

    since = T0 - dt.timedelta(hours=30)
    with server.db.tx(unscoped="test") as s:
        changed = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            role="inviter",
            copyPublicKey="k",
            address="https://peer.test",
            peerName="Grandma",
            peerCertOffered="ab" * 32,
            failingSince=since,
        )
        kept.keep(changed, "lastError", Said("link-peer-gone"))
        failing = Link(createdById=SYSTEM,
                       id=ids.new_id("Link"), state="active", role="joiner", copyPublicKey="k",
                       address="https://peer.test", failingSince=since)  # fmt: skip
        kept.keep(failing, "lastError", Said("link-peer-protocol-other", {"spoken": 3, "own": 4}))
        s.add_all([changed, failing])
    causes = {c.key: c for c in _causes(server, alerts.linked_servers)}
    assert set(causes) == {f"link-cert:{changed.id}", f"link:{failing.id}"}
    cert = causes[f"link-cert:{changed.id}"]
    assert (cert.kind, told(cert.title)) == (
        "link-certificate",
        ("alert.link-certificate-title", {"name": [words.entry("entry.name", name="Grandma")]}),
    )
    assert told(cert.about) == ("alert.link-certificate-about", {})
    down = causes[f"link:{failing.id}"]
    assert (down.kind, told(down.title)) == (
        "source-failing",
        (
            "alert.link-unreached-title",
            {"name": [words.entry("entry.linked-server")], "ago": 30 * 3600},
        ),
    )
    assert (told(down.about), down.since, down.delay) == (
        (
            "alert.link-unreached-about",
            {"error": [words.entry("link-peer-protocol-other", spoken=3, own=4)]},
        ),
        since,
        dt.timedelta(hours=48),
    )


def test_email_that_cant_be_sent_alerts_admins_from_the_oldest_waiting(server, frozen, monkeypatch):
    """S16.2, S16.16, S19.8: emails waiting whose tries fail, or which wait for a Courier that
    cannot take them, alert admins since the oldest was queued, after the source hours, naming
    Courier when it is Courier that is away; with none waiting, nothing."""
    from standin_courier import paired_courier

    from moolakata.mail import Waiting

    assert _causes(server, alerts.email) == [], "nothing waiting"
    queued = T0 - dt.timedelta(hours=5)
    tried = T0 - dt.timedelta(hours=1)
    waiting = [
        Waiting("Email_1", "a@b.lan", "s", queued, "test", {}),
        Waiting("Email_2", "c@d.lan", "s", queued, "test", {}, 1, tried, "could not reach it"),
    ]
    monkeypatch.setattr(server.services.mailer, "waiting", lambda: waiting)
    [cause] = _causes(server, alerts.email)
    assert (cause.key, cause.title.plain(), cause.about.plain()) == (
        "mail",
        "Email cannot be sent: 2 waiting",
        "Courier · Courier is not paired",
    )
    assert (cause.since, cause.link, cause.user_id) == (queued, "/ui/settings/email", None)
    paired_courier(server)
    [cause] = _causes(server, alerts.email)
    assert cause.about.plain() == "SMTP · could not reach it"
    monkeypatch.setattr(server.services.mailer, "waiting", lambda: waiting[:1])
    assert _causes(server, alerts.email) == [], "waiting, untried, Courier there to take it"


def test_the_daily_summary_waits_for_its_time_in_the_users_zone(server, frozen):
    """S12.11.5: before the summary's time where the user is, nothing is sent and nothing is
    marked sent."""
    from moolakata.store.entities.users import User

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        u = s.get(User, jane.id)
        u.timeZone, u.alertEmails = "America/Los_Angeles", "daily"  # 05:00 there, before 07:00
    assert alerts.daily_summaries(server) == 0
    with server.db.read(unscoped="test") as s:
        assert s.get(User, jane.id).alertSummaryAt is None


def test_a_share_asked_of_a_person_since_gone_alerts_nobody(server, frozen):
    """S10.10.3: the alert lasts while the person is there to share; one deleted since (gone
    from the table, as a restore leaves them) ends it."""
    from moolakata import activity

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        activity.record(s, "person.share-asked", actor=jane.id, subject_kind="person",
                        subject_id="Prsn_gone", owner=jane.id)  # fmt: skip
    assert _causes(server, alerts.share_asked) == []


def test_a_share_asked_90_days_ago_is_no_longer_raised(server, frozen):
    """S10.10.3, S12.11.2: an ask to share counts for 90 days, and like every span kept and
    then gone, it ends at its instant: asked a minute less than 90 days ago it is raised, to
    whoever added the person and to the admins; asked exactly 90 days ago, not."""
    from moolakata import activity

    jane = make_user(server, "jane")
    john = make_user(server, "john")
    c = sign_in(server, "jane")
    r = make(c, "Persn", name="Ruth Lee", sex="female", private=True)
    assert r.status_code == 200, r.text
    ruth = r.json()["id"]

    def asked(**ago):
        with server.db.tx(unscoped="test") as s:
            entry = activity.record(
                s, "person.share-asked", actor=john.id, subject_kind="person", subject_id=ruth,
                owner=jane.id,
            )  # fmt: skip
            entry.at = T0 - dt.timedelta(**ago)
        return sorted(str(x.user_id) for x in _causes(server, alerts.share_asked))

    assert asked(days=89, hours=23, minutes=59) == sorted([jane.id, "None"])
    with server.db.tx(unscoped="test") as s:
        s.execute(sa_delete(Activity).where(Activity.kind == "person.share-asked"))
    assert asked(days=90) == []


def test_a_failure_is_told_in_hours_below_two_days_and_in_whole_days_from_then():
    """S12.11.1.1: *not reached for 30 hours*, *for 2 days*: hours below 48, whole days from
    48 on, each counted down to the last one begun: a duration's value, its seconds, said
    by the table's type."""
    hours = [47, 47.99, 48, 71.99, 72]
    ago = [alerts._ago(dt.timedelta(hours=h)) for h in hours]
    assert ago == [int(dt.timedelta(hours=h).total_seconds()) for h in hours]
    assert [words.text("alert.price-source-title", {"label": "Tiingo", "ago": a})
            for a in ago] == [
        "Tiingo failing for 47 hours",
        "Tiingo failing for 47 hours",
        "Tiingo failing for 2 days",
        "Tiingo failing for 2 days",
        "Tiingo failing for 3 days",
    ]  # fmt: skip


def test_clearing_a_cause_resolves_its_open_alert_only(server, frozen):
    """S12.11.2: a cause a person clears ends its own open alert at once, with how it ended;
    another cause's alert stays open, and the same cause's earlier alert, resolved before,
    keeps when and how it ended."""
    from sqlalchemy import select

    from moolakata.store.entities.alerts import Alert

    before = T0 - dt.timedelta(days=9)

    def alert(key, resolved=None):
        return Alert(id=ids.new_id("Alert"), kind="import-left-out", causeKey=key,
                     titleCode="entry.name", titleValues=json.dumps({"name": key}), titleText=key,
                     seenSince=before, resolvedAt=resolved,
                     **(CLEARED if resolved else {}))  # fmt: skip

    with server.db.tx(unscoped="test") as s:
        s.add_all([alert("left-out:a"), alert("left-out:b"), alert("left-out:a", resolved=before)])
    at(hours=1)
    with server.db.tx(unscoped="test") as s:
        alerts.resolve(s, "left-out:a", Said("alert.resolved-added"))
    with server.db.read(unscoped="test") as s:
        got = sorted(
            (a.causeKey, a.resolvedAt, told(alerts.resolution_of(a)))
            for a in s.scalars(select(Alert))
        )
    assert got == [
        ("left-out:a", before, ("alert.resolved-cleared", {})),
        ("left-out:a", T0 + dt.timedelta(hours=1), ("alert.resolved-added", {})),
        ("left-out:b", None, None),
    ]


def _series(usual: str, *on: dt.date):
    """A recurring series expected on just these days (S7.5.1): yearly on each, so a 62-day
    look ahead holds each once."""
    from decimal import Decimal

    from moolakata.budgets import recurring

    return [
        recurring.Series(
            payee="p",
            accountId="a",
            every="yearly",
            last=d - dt.timedelta(days=365),
            next=d,
            usual=Decimal(usual),
            lastAmount=Decimal(usual),
            count=3,
            missed=False,
            changed=False,
            schedule=recurring.Schedule(d, months=12, days=(d.day,)),
        )
        for d in on
    ]


DAY = dt.date(2026, 3, 2)


def _in(days: int) -> dt.date:
    return DAY + dt.timedelta(days=days)


def test_cash_dips_on_the_first_day_it_goes_below_zero_and_never_on_reaching_zero():
    """S7.6.1: the balance carried day by day, each payment out taken off on its day; *below
    zero* is below it: a balance left at exactly 0 does not dip."""
    from decimal import Decimal

    series = [
        *_series("-60", _in(5)),
        *_series("-40", _in(10)),
        *_series("-0.01", _in(12)),
        *_series("500", _in(20)),
    ]
    assert alerts._dips(series, Decimal("100"), DAY) == (_in(12), _in(20), True)
    assert alerts._dips(series[:2] + series[3:], Decimal("100"), DAY) is None


def test_any_money_in_a_dollar_among_it_ends_the_payments_counted_and_one_due_that_day_counts():
    """S7.6.1: payments expected before the next money in count, payments out before money in
    on the same day; money in of a dollar is money in."""
    from decimal import Decimal

    out = _series("-60", _in(20))
    assert alerts._dips(out + _series("1.00", _in(10)), Decimal("50"), DAY) is None
    assert alerts._dips(out + _series("1.00", _in(20)), Decimal("50"), DAY) == (
        _in(20),
        _in(20),
        True,
    )


def test_with_no_money_in_expected_the_next_31_days_count():
    """S7.6.1: *with no money in expected, the next 31 days count*: a payment on the 31st day
    is taken off, one on the 32nd is not."""
    from decimal import Decimal

    assert alerts._dips(_series("-60", _in(31)), Decimal("50"), DAY) == (_in(31), _in(31), False)
    assert alerts._dips(_series("-60", _in(32)), Decimal("50"), DAY) is None


def test_an_account_already_below_zero_is_short_today():
    """S7.6.1: an account already below zero raises the alert, naming today as the day it is
    short, whatever comes in or goes out after; one at exactly zero with nothing going out
    doesn't."""
    from decimal import Decimal

    assert alerts._dips([], Decimal("-0.01"), DAY) == (DAY, _in(31), False)
    assert alerts._dips(_series("500", _in(20)), Decimal("-0.01"), DAY) == (DAY, _in(20), True)
    assert alerts._dips([], Decimal("0"), DAY) is None


def test_money_in_is_looked_for_over_62_days_and_then_the_next_31_count():
    """S7.6.1: money in is looked for over the next 62 days; a payment before money in on the
    62nd day is counted, and with money in only on the 63rd none is expected, so only the next
    31 days count."""
    from decimal import Decimal

    out = _series("-60", _in(40))
    assert alerts._dips(out + _series("500", _in(62)), Decimal("50"), DAY) == (
        _in(40),
        _in(62),
        True,
    )
    assert alerts._dips(out + _series("500", _in(63)), Decimal("50"), DAY) is None


def test_a_cash_shortfall_names_its_day_as_an_ordinal():
    """S7.6.1's *dips below zero on the 26th*, the table's words for each day of a month:
    st, nd and rd after 1, 2 and 3, 21 to 23 and 31, th after the rest (S17.3.11)."""
    days = [
        words.text("alert.cash-short-title", {"account": "C", "day": n}).rsplit(" ", 1)[1]
        for n in range(1, 32)
    ]
    assert days == [
        "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "10th",
        "11th", "12th", "13th", "14th", "15th", "16th", "17th", "18th", "19th", "20th",
        "21st", "22nd", "23rd", "24th", "25th", "26th", "27th", "28th", "29th", "30th",
        "31st",
    ]  # fmt: skip
    title = words.text("alert.cash-short-title", {"account": "Checking", "day": 26})
    assert title == "Checking dips below zero on the 26th"
    about = words.text("alert.cash-short-about", {"paid": "yes", "horizon": dt.date(2026, 11, 1)})
    assert about == "before money comes in on Nov 1 · the recurring payments from it"


def test_a_pledges_period_names_its_year_only_when_not_this_one():
    """S7.9.5: a due pledge's alert names its month (*September*), with the year when it is
    not this one (*December 2025*), or a yearly pledge's year (*2025*); the last one too
    when more than one is due, each period an entry of the table's (S17.3.11)."""
    today = dt.date(2026, 10, 13)
    sep, dec, jan = dt.date(2026, 9, 1), dt.date(2025, 12, 1), dt.date(2025, 1, 1)

    def said(every, first, last):
        return words.text("alert.pledge-about", alerts._period(every, first, last, today))

    assert said("month", sep, sep) == "for September"
    assert said("month", dec, dec) == "for December 2025"
    assert said("month", dec, sep) == "for December 2025 to September"
    assert said("year", jan, jan) == "for 2025"
    assert said("year", jan, dt.date(2026, 1, 1)) == "for 2025 to 2026"
    months = [said("month", dt.date(2026, m, 1), dt.date(2026, m, 1)) for m in range(1, 13)]
    assert [m.removeprefix("for ") for m in months] == [
        "January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December",
    ]  # fmt: skip


def _alert(key: str, user_id=None, opened=T0, resolved=None):
    from moolakata.store.entities.alerts import Alert

    return Alert(id=ids.new_id("Alert"), kind="source-failing", causeKey=key,
                 titleCode="entry.name", titleValues=json.dumps({"name": key}), titleText=key,
                 userId=user_id, seenSince=T0, openedAt=opened, resolvedAt=resolved)  # fmt: skip


def test_an_admin_who_owns_what_failed_is_told_once_as_its_owner(server, frozen):
    """S12.11.2: a cause raised for admins and for the owner of what failed reaches an admin
    who is that owner once, as the owner's alert, while it is open. An admin whose own alert
    is of another cause, not yet opened, or resolved is told as an admin."""
    from sqlalchemy import select

    from moolakata.store.entities.alerts import Alert
    from moolakata.store.entities.users import User

    bea, cal, dee = (make_user(server, n, admin=True) for n in ("bea", "cal", "dee"))
    household = _alert("prices")
    with server.db.tx(unscoped="test") as s:
        ada = s.scalars(select(User).where(User.username == "admin")).one()
        s.add_all([
            household,
            _alert(f"prices:{ada.id}", ada.id),
            _alert(f"backups:{bea.id}", bea.id),
            _alert(f"prices:{cal.id}", cal.id, opened=None),
            _alert(f"prices:{dee.id}", dee.id, resolved=T0),
        ])  # fmt: skip
    with server.db.read(unscoped="test") as s:
        told = sorted(u.username for u in alerts.recipients(s, s.get(Alert, household.id)))
    assert told == ["bea", "cal", "dee"]


def test_a_users_alert_reaches_them_only_while_they_are_an_active_local_user(server, frozen):
    """S12.11.1.3: an alert for one user reaches that user; one deactivated, removed or of a
    linked server is told nothing."""
    from moolakata.store.entities.alerts import Alert
    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import User

    names = ("jane", "ivy", "rex", "lin")
    made = {n: make_user(server, n) for n in names}
    with server.db.tx(unscoped="test") as s:
        s.get(User, made["ivy"].id).active = False
        s.get(User, made["rex"].id).mark_deleted(SYSTEM, T0)
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add(link)
        s.flush()
        lin = s.get(User, made["lin"].id)
        # A linked server's user signs in there: no password here (S11).
        lin.linkId, lin.remoteId, lin.passwordHash = link.id, "lin", None
        sent = {n: _alert(f"occasion:{u.id}", u.id) for n, u in made.items()}
        s.add_all(sent.values())
    with server.db.read(unscoped="test") as s:
        told = {
            n: [u.username for u in alerts.recipients(s, s.get(Alert, a.id))]
            for n, a in sent.items()
        }
    assert told == {"jane": ["jane"], "ivy": [], "rex": [], "lin": []}


def _stored(server) -> list:
    from sqlalchemy import select

    from moolakata.store.entities.alerts import Alert

    with server.db.read(unscoped="test") as s:
        return list(s.scalars(select(Alert)))


def test_a_cause_with_a_delay_opens_its_alert_once_it_has_held_that_long(server, frozen):
    """S12.11.2: a source failing opens its alert once it has failed for the threshold
    (Settings › Alerts, 48 hours), from when it last answered; until then the waiting alert
    follows its cause's words without opening."""
    failing_source(server, ok_hours_ago=10)
    assert alerts.evaluate(server) == []
    at(hours=37, minutes=59)
    assert alerts.evaluate(server) == []
    (a,) = _stored(server)
    assert (told(alerts.title_of(a)), a.openedAt) == (
        ("alert.price-source-title", {"label": "Tiingo", "ago": 47 * 3600 + 59 * 60}),
        None,
    )
    at(hours=38)
    assert titles(alerts.evaluate(server)) == [
        ("alert.price-source-title", {"label": "Tiingo", "ago": 48 * 3600})
    ]
    (a,) = _stored(server)
    assert a.openedAt == T0 + dt.timedelta(hours=38)


def test_a_new_alert_shows_its_causes_icon(server, frozen):
    failing_source(server, ok_hours_ago=50)
    assert [a.icon for a in alerts.evaluate(server)] == ["sync"]
    assert [a.icon for a in _stored(server)] == ["sync"]


def test_while_two_checks_fail_each_keeps_its_own_alerts(server, frozen):
    """S12.11.2: a check that fails leaves its alerts as they are, whichever other checks
    fail in the same run."""
    failing_source(server, ok_hours_ago=50)
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    assert len(alerts.evaluate(server)) == 2
    set_source_error(server, None)
    with server.db.tx(unscoped="test") as s:
        s.get(TaskRun, "backups").error = None
    with broken_check("price_sources"), broken_check("backups"):
        alerts.evaluate(server)
    assert sorted((a.causeKey, a.resolvedAt) for a in _stored(server)) == [
        ("backups", None),
        ("prices:tiingo", None),
    ]


def test_an_alert_resolved_while_the_checks_run_keeps_how_it_ended(server, frozen):
    """S12.11.2: a person who clears a cause while the checks run resolves its alert then;
    the run, which read it open, neither resolves it again nor rewrites or opens it, and goes
    on to the alerts after it. The newest opened is read first (the alerts' default order), so
    one resolved meanwhile whose cause still holds, opened last, comes before the rest."""
    from sqlalchemy import select

    from moolakata.store.entities.alerts import Alert

    def alert(key, opened=T0):
        return Alert(id=ids.new_id("Alert"), kind="import-left-out", causeKey=key,
                     titleCode="entry.name", titleValues=json.dumps({"name": f"old {key}"}),
                     titleText=f"old {key}", seenSince=T0, openedAt=opened)  # fmt: skip

    def meanwhile(s, server):
        list(s.scalars(select(Alert)))  # the run's read has begun: what it sees is fixed
        with server.db.tx(unscoped="test") as w:
            for key in ("left-out:a", "left-out:c", "left-out:d"):
                alerts.resolve(w, key, Said("alert.resolved-added"))
        for key in ("left-out:a", "left-out:b", "left-out:d"):
            yield alerts.Cause(
                key=key, kind="import-left-out", title=said("entry.name", name=f"new {key}")
            )
        # left-out:c's cause is cleared.

    with server.db.tx(unscoped="test") as s:
        s.add_all([alert("left-out:a", opened=None), alert("left-out:b"), alert("left-out:c"),
                   alert("left-out:d", opened=T0 + dt.timedelta(minutes=30))])  # fmt: skip
    at(hours=1)
    alerts.CHECKS.append(meanwhile)
    try:
        assert alerts.evaluate(server) == []
    finally:
        alerts.CHECKS.remove(meanwhile)
    resolved = T0 + dt.timedelta(hours=1)
    got = [
        (a.causeKey, _key(a), a.openedAt, a.resolvedAt, told(alerts.resolution_of(a)))
        for a in _stored(server)
    ]
    added = ("alert.resolved-added", {})
    assert sorted(got) == [
        ("left-out:a", "old left-out:a", None, resolved, added),
        ("left-out:b", "new left-out:b", T0, None, None),
        ("left-out:c", "old left-out:c", T0, resolved, added),
        ("left-out:d", "old left-out:d", T0 + dt.timedelta(minutes=30), resolved, added),
    ]


def test_an_opened_alert_tells_its_recipients_streams_a_count_only(server, frozen, monkeypatch):
    """S12.6, S12.11: each alert that opens tells the live streams of those it reaches that
    one more is open, never its title; the screen reads it through the API. The live stream
    is stood in for: what it is told is the rule."""
    bea = make_user(server, "bea", admin=True)
    make_user(server, "jane")
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    with server.db.tx(unscoped="test") as s:
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    alerts.evaluate(server)
    with server.db.read(unscoped="test") as s:
        from moolakata.auth.users import admin_ids

        admins = sorted(admin_ids(s))
    assert bea.id in admins and len(admins) == 2
    assert [(a, sorted(kw), sorted(kw.get("users") or [])) for a, kw in told] == [
        (("alert", {"count": 1}), ["users"], admins)
    ]


def test_an_opened_alert_is_emailed_to_each_who_chose_each_alert_and_has_an_address(server, frozen):
    """S12.11.1: an alert that opens is emailed once to each of those it reaches who chose
    *each alert* and has an email address, with its title, its words and a link to fix it;
    each one's state records when."""
    from sqlalchemy import select

    from moolakata.store.entities.alerts import AlertState
    from moolakata.store.entities.users import User

    made = {n: make_user(server, n, admin=True) for n in ("bea", "cal", "dee")}
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        settings.put(s, "publicUrl", "https://money.home.lan", SYSTEM)
        # bea keeps the daily summary; cal chose each alert but has no address.
        cal = s.get(User, made["cal"].id)
        cal.alertEmails, cal.email = "each", None
        s.get(User, made["dee"].id).alertEmails = "each"
        s.add(TaskRun(name="backups", startedAt=T0, finishedAt=T0, error="disk full"))
    alerts.evaluate(server)
    sent = sorted(
        (w.recipient, courier_words.subject(w), _text(w)) for w in server.services.mailer.waiting()
    )

    def body(name):
        return (
            f"Hello {name},\n\nBackup failed\ndisk full\n\n"
            "Backups:\n\nhttps://money.home.lan/ui/settings/backups\n\n"
            "Alerts resolve by themselves when their cause clears. Choose how they "
            "reach you in Profile.\n"
        )

    assert sent == [
        ("admin@home.lan", "MoolaKata · Alert: Backup failed", body("Ada Admin")),
        ("dee@home.lan", "MoolaKata · Alert: Backup failed", body("Dee")),
    ]
    with server.db.read(unscoped="test") as s:
        names = {u.id: u.username for u in s.scalars(select(User))}
        states = sorted((names[st.userId], st.emailedAt) for st in s.scalars(select(AlertState)))
    assert states == [("admin", T0), ("dee", T0)]


def test_an_alert_email_links_its_fix_or_the_alerts_screen_from_the_public_url(server, monkeypatch):
    """S12.11.1, S12.11.3: an alert's email links to the place to fix it, named by its fix, or
    else to the Alerts screen, its link a value of Courier's template. Links in emails are
    built from the public URL (a dev server's own address without one); with neither, the email
    goes without a link."""
    import dataclasses

    fixable = _alert("backups")
    fixable.fix, fixable.link = "Backups", "/ui/settings/backups"
    plain = _alert("prices")

    def where() -> list[str]:
        with server.db.read(unscoped="test") as s:
            return [alerts._where(s, server, a) for a in (fixable, plain)]

    assert where() == [None, None]
    monkeypatch.setattr(server, "config", dataclasses.replace(server.config, dev=True, port=37999))
    assert where() == [
        "https://localhost:37999/ui/settings/backups",
        "https://localhost:37999/ui/alerts",
    ]
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.home.lan", SYSTEM)
    assert where() == [
        "https://money.home.lan/ui/settings/backups",
        "https://money.home.lan/ui/alerts",
    ]


def test_dismissed_marks_each_persons_own_state_of_that_alert(server, frozen):
    """S12.11.2: Dismiss hides one for the user alone, on that user's own state of that alert.
    Read unscoped, as the alerts task reads: only the code's own filters pick the state."""
    from sqlalchemy import select

    from moolakata.store.entities.alerts import Alert, AlertState
    from moolakata.store.entities.users import User

    bea = make_user(server, "bea", admin=True)
    older, newer = _alert("backups", opened=T0 - dt.timedelta(hours=1)), _alert("prices")
    with server.db.tx(unscoped="test") as s:
        ada = s.scalars(select(User).where(User.username == "admin")).one()
        users = {ada.id: "admin", bea.id: "bea"}
        s.add_all([older, newer])
        s.flush()
        # As an opened alert's email leaves them (S12.11.5).
        s.add_all([
            AlertState(alertId=a.id, userId=u, emailedAt=T0) for a in (older, newer) for u in users
        ])  # fmt: skip
    at(minutes=2)
    with server.db.tx(unscoped="test") as s:
        assert alerts.dismiss(s, ada.id, True, older.id)
    dismissed = T0 + dt.timedelta(minutes=2)
    with server.db.read(unscoped="test") as s:
        keys = {a.id: _key(a) for a in s.scalars(select(Alert))}
        states = sorted(
            (users[st.userId], keys[st.alertId], st.emailedAt, st.dismissedAt)
            for st in s.scalars(select(AlertState))
        )
        shown = {
            name: [
                (_key(a), st.dismissedAt) for a, st in s.execute(alerts.visible(uid, True)).all()
            ]
            for uid, name in users.items()
        }
    assert states == [
        ("admin", "backups", T0, dismissed),
        ("admin", "prices", T0, None),
        ("bea", "backups", T0, None),
        ("bea", "prices", T0, None),
    ]
    assert shown == {
        "admin": [("prices", None), ("backups", dismissed)],
        "bea": [("prices", None), ("backups", None)],
    }


def _shown(server, user_id: str, admin: bool) -> list[str]:
    """The titles of the alerts `user_id` sees, read unscoped as the daily summary reads them
    (S12.11.5): only `visible`'s own filters choose them."""
    with server.db.read(unscoped="test") as s:
        return [_key(a) for a, _ in s.execute(alerts.visible(user_id, admin)).all()]


def test_each_person_sees_their_own_alerts_and_an_admin_the_admins_but_those_they_own(
    server, frozen
):
    """S12.11.1, S12.11.2: a user sees the alerts for them; an admin also the admins' alerts,
    but for one they have as the owner of what failed, which they see once, as their own."""
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    bea, jane = make_user(server, "bea", admin=True), make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        ada = s.scalars(select(User).where(User.username == "admin")).one()
        s.add_all([
            _alert("prices"),
            _alert(f"prices:{ada.id}", ada.id),
            _alert(f"occasion:{jane.id}", jane.id),
        ])  # fmt: skip
    assert _shown(server, ada.id, True) == [f"prices:{ada.id}"]
    assert _shown(server, bea.id, True) == ["prices"]
    assert _shown(server, jane.id, False) == [f"occasion:{jane.id}"]


def test_a_persons_alerts_come_newest_opened_first(server, frozen):
    """S12.11.3: the Alerts screen lists open alerts newest first; the query states it, so
    the rows come in that order however the database returns them."""
    from sqlalchemy import text

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        s.add_all([
            _alert(key, jane.id, opened=T0 - dt.timedelta(days=days))
            for key, days in (("two days", 2), ("today", 0), ("a day", 1))
        ])  # fmt: skip
    with server.db.read(unscoped="test") as s:
        orders = []
        try:
            for reverse in (0, 1):
                s.execute(text(f"PRAGMA reverse_unordered_selects = {reverse}"))
                orders.append([_key(a) for a, _ in s.execute(alerts.visible(jane.id, False))])
        finally:
            s.execute(text("PRAGMA reverse_unordered_selects = 0"))
    assert orders == [["today", "a day", "two days"]] * 2


def _resolved_ago(server, user_id: str, **ago) -> None:
    with server.db.tx(unscoped="test") as s:
        s.add(_alert(f"resolved {ago}", user_id, opened=T0 - dt.timedelta(days=200),
                     resolved=T0 - dt.timedelta(**ago)))  # fmt: skip


def test_a_resolved_alert_stays_listed_for_90_days_and_an_open_one_while_it_lasts(server, frozen):
    """S12.11.2: resolved alerts stay listed for 90 days; an open one, however old, while its
    cause lasts."""
    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        s.add(_alert("open", jane.id, opened=T0 - dt.timedelta(days=400)))
    _resolved_ago(server, jane.id, days=89, hours=23, minutes=59)
    _resolved_ago(server, jane.id, days=90, minutes=1)
    assert sorted(_shown(server, jane.id, False)) == [
        "open",
        "resolved {'days': 89, 'hours': 23, 'minutes': 59}",
    ]


def test_a_resolved_alert_is_gone_from_the_list_at_exactly_90_days(server, frozen):
    """S12.11.2: resolved alerts stay listed for 90 days, and like every span kept and then
    gone, it ends at its instant: at exactly 90 days the alert is no longer listed."""
    jane = make_user(server, "jane")
    _resolved_ago(server, jane.id, days=90)
    assert _shown(server, jane.id, False) == []


def test_an_admins_alert_gives_way_only_to_the_admins_own_alert_of_that_cause_and_episode(
    server, frozen
):
    """S12.11.2: a cause raised for admins and for the owner of what failed reaches an admin
    who is that owner once, as the owner's alert: theirs (the admins' key and their id),
    opened, and of the same episode (open with it, or resolved with it). Any other alert of
    theirs leaves the admins' one listed."""
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    jane = make_user(server, "jane")
    earlier = T0 - dt.timedelta(days=1)
    with server.db.tx(unscoped="test") as s:
        ada = s.scalars(select(User).where(User.username == "admin")).one()
        s.add_all([
            # The same episode, open, and resolved together: told once, as ada's own.
            _alert("prices"), _alert(f"prices:{ada.id}", ada.id),
            _alert("explorer", resolved=earlier),
            _alert(f"explorer:{ada.id}", ada.id, resolved=earlier),
            # Ada's alert of an earlier episode, resolved before the admins' one opened again.
            _alert("node"),
            _alert(f"node:{ada.id}", ada.id, opened=earlier - dt.timedelta(days=1),
                   resolved=earlier),
            # Hand-made: an owner's alert waiting to open (they open together).
            _alert("backups"), _alert(f"backups:{ada.id}", ada.id, opened=None),
            # Hand-made: ada's key on another user's alert (the key carries its user's id).
            _alert("sync"), _alert(f"sync:{ada.id}", jane.id),
        ])  # fmt: skip
    assert sorted(_shown(server, ada.id, True)) == sorted([
        f"prices:{ada.id}", f"explorer:{ada.id}", "node", f"node:{ada.id}", "backups", "sync",
    ])  # fmt: skip


def test_the_badge_counts_the_open_alerts_the_user_has_not_dismissed(server, frozen):
    """S12.11.4, S12.1.1.1: the badge counts the user's open alerts (an emailed one among
    them), never one they dismissed nor one resolved, nor another user's; another's dismissal
    of an alert they both see leaves theirs counted. Read unscoped, as the alerts task reads:
    only the code's own filters pick the alerts."""
    from moolakata.store.entities.alerts import AlertState

    jane, bea = make_user(server, "jane"), make_user(server, "bea", admin=True)
    fresh, emailed, dismissed = (_alert(key, jane.id) for key in ("fresh", "emailed", "gone"))
    shared = _alert("prices")
    with server.db.tx(unscoped="test") as s:
        s.add_all([fresh, emailed, dismissed, shared, _alert("resolved", jane.id, resolved=T0),
                   _alert("bea's", bea.id)])  # fmt: skip
        s.flush()
        s.add(AlertState(alertId=emailed.id, userId=jane.id, emailedAt=T0))
    with server.db.tx(unscoped="test") as s:
        assert alerts.dismiss(s, jane.id, False, dismissed.id)
    with server.db.read(unscoped="test") as s:
        assert alerts.waiting(s, jane.id, False) == 2
        assert alerts.waiting(s, bea.id, True) == 2  # her own and the admins'
    with server.db.tx(unscoped="test") as s:
        assert alerts.dismiss(s, bea.id, True, shared.id)
    with server.db.read(unscoped="test") as s:
        assert alerts.waiting(s, bea.id, True) == 1
        assert alerts.waiting(s, _admin_id(s), True) == 1


def _admin_id(s) -> str:
    from sqlalchemy import select

    from moolakata.store.entities.users import User

    return s.scalars(select(User.id).where(User.username == "admin")).one()


def _opened(title: str, user_id, hours_ago: float, about: str):
    a = _alert(title, user_id, opened=T0 - dt.timedelta(hours=hours_ago))
    kept.keep(a, "about", Said("entry.name", {"name": about}))
    return a


def test_a_daily_summary_lists_each_users_alerts_opened_in_one_email(server, frozen):
    """S12.11.5: at the summary's time in their own time zone (07:00 by default), each user on
    the daily summary gets one email listing, newest first, the alerts they see (an admin's
    the admins' too) opened since the last one, or in the last day before a first one, but
    those they dismissed; its subject counts them."""
    from moolakata.store.entities.alerts import AlertState
    from moolakata.store.entities.users import User

    jane, bea = make_user(server, "jane"), make_user(server, "bea", admin=True)
    pledge = _opened("Pledge due", jane.id, 1, "Food bank")
    dismissed = _opened("Option expiring", jane.id, 1, "SPY call")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        # 12:00 UTC is 07:00 in Chicago (CDT): the summary's time, to the second.
        for u in (jane, bea):
            s.get(User, u.id).timeZone = "America/Chicago"
        s.add_all([
            _opened("Backup failed", None, 2, "disk full"),
            _opened("Statement overdue", jane.id, 23, "Savings"),
            pledge,
            dismissed,
            _opened("Prices stale", jane.id, 25, "VTI"),
        ])  # fmt: skip
        s.flush()
        s.add_all([
            AlertState(alertId=pledge.id, userId=jane.id),
            AlertState(alertId=dismissed.id, userId=jane.id, dismissedAt=T0),
        ])  # fmt: skip
    assert alerts.daily_summaries(server) == 2
    sent = sorted(
        (w.recipient, courier_words.subject(w), _text(w)) for w in server.services.mailer.waiting()
    )

    def body(name: str, *lines: str) -> str:
        listed = "".join(f"- {line}\n" for line in lines)
        return (
            f"Hello {name},\n\nOpened since your last summary:\n\n{listed}\n"
            "See them on the Alerts screen. Choose how alerts reach you in Profile.\n"
        )

    assert sent == [
        ("bea@home.lan", "MoolaKata · 1 new alert", body("Bea", "Backup failed (disk full)")),
        (
            "jane@home.lan",
            "MoolaKata · 2 new alerts",
            body("Jane", "Pledge due (Food bank)", "Statement overdue (Savings)"),
        ),
    ]


def test_a_daily_summary_goes_to_active_local_users_who_chose_it_and_have_an_address(
    server, frozen
):
    """S12.11.5: without SMTP nothing is sent and nothing marked. With it, the summary goes
    to each active local user on the daily summary with an email address, past its time in
    their time zone, once that day, and none on a day without new alerts; each it is made for
    is marked as summarized. Each one passed over sits between two sent in the order the
    users are read (by name), so the rest go on after it."""
    from sqlalchemy import select

    from moolakata.store.entities.links import Link
    from moolakata.store.entities.users import User

    sent = ("ann", "bob", "cat", "dan", "fay", "gus", "hal", "ian", "joe", "kim")
    passed = ("ari", "bud", "cyd", "eve", "flo", "guy", "hem", "ike", "jud")
    order = [n for pair in zip(sent, (*passed, ""), strict=True) for n in pair if n]
    made = {n: make_user(server, n) for n in order}
    earlier = T0 - dt.timedelta(hours=2)
    with server.db.tx(unscoped="test") as s:
        link = Link(
            createdById=SYSTEM,
            id=ids.new_id("Link"),
            state="active",
            address="https://peer.test",
            role="inviter",
        )
        s.add(link)
        s.flush()
        users = {n: s.get(User, u.id) for n, u in made.items()}
        for n, u in users.items():
            u.timeZone = "UTC"
            if n != "jud":
                s.add(_opened(f"For {n}", u.id, 1, n))
        users["ari"].mark_deleted(SYSTEM, T0)
        users["bud"].active = False
        cyd = users["cyd"]
        cyd.linkId, cyd.remoteId, cyd.passwordHash = link.id, "cyd", None
        users["eve"].alertEmails = "each"
        users["flo"].alertEmails = "none"
        users["guy"].email = None
        users["hem"].timeZone = "America/Los_Angeles"  # 05:00 there, before 07:00
        users["ike"].alertSummaryAt = earlier  # today's went before its alert opened
    assert alerts.daily_summaries(server) == 0, "no SMTP: nothing is sent"
    assert _outbox_subjects(server) == []
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
    assert alerts.daily_summaries(server) == len(sent)
    assert sorted(w.recipient for w in server.services.mailer.waiting()) == [
        f"{n}@home.lan" for n in sent
    ]
    with server.db.read(unscoped="test") as s:
        marked = {u.username: u.alertSummaryAt for u in s.scalars(select(User))}
    assert {n: marked[n] for n in order} == {
        **{n: T0 for n in sent},
        **{n: None for n in passed},
        "ike": earlier,
        "jud": T0,
    }


def test_a_daily_summary_goes_once_on_each_of_the_users_own_days(server, frozen):
    """S12.11.5, S14.9.5: the summary goes once a day, the day being the user's own: one sent
    this morning in Tokyo, yesterday in UTC, holds the next back until tomorrow there, which
    lists what opened since. The host's own zone is UTC, so a day read in it shows."""
    from moolakata.store.entities.users import User

    jane = make_user(server, "jane")
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
        u = s.get(User, jane.id)
        # Oct 12, 23:00 UTC is Oct 13, 08:00 in Tokyo; now, 12:00 UTC, is 21:00 there.
        u.timeZone, u.alertSummaryAt = "Asia/Tokyo", T0 - dt.timedelta(hours=13)
        s.add(_opened("Backup failed", jane.id, 2, "disk full"))
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TZ", "UTC")
        time.tzset()
        try:
            assert alerts.daily_summaries(server) == 0, "one went today, Tokyo's day"
            at(days=1)
            assert alerts.daily_summaries(server) == 1
        finally:
            mp.undo()
            time.tzset()
    assert _outbox_subjects(server) == ["MoolaKata · 1 new alert"]


def test_an_alert_quotes_another_stored_message_by_its_code_and_values():
    """S17.3.11, schema.md §11: a message an alert quotes is a list of one entry, its code and
    values while the table makes them; words kept with no code as they were kept; none at all
    as what the alert names instead (a Connection's driver)."""
    from types import SimpleNamespace

    def row(x):
        r = SimpleNamespace()
        kept.keep(r, "lastError", x)
        return r

    quoted = Said("link-peer-protocol-other", {"spoken": 3, "own": 4})
    assert alerts._quoted(row(quoted), "lastError") == [
        words.entry("link-peer-protocol-other", spoken=3, own=4)
    ]
    assert alerts._quoted(row(kept.given("timed out")), "lastError") == [
        words.entry("entry.words", words="timed out")
    ]
    assert alerts._quoted(row(None), "lastError", "schwab") == [
        words.entry("entry.words", words="schwab")
    ]
