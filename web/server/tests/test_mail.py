"""Emails and the outbox (requirements S10.1.9, S16.2, S19.7.3) and sign-up (S10.1.4). Courier,
which sends every email, is stood in for (standin_courier.py); courier/tests/ sends through a real
one."""

import json
import re

import courier_words
import kept_words as kept
import pytest
from conftest import make_user, new_client
from devmode import set_public_url
from edits import make, save_settings
from kept_words import told
from sqlalchemy import select
from standin_courier import HOST, paired_courier, sealed, set_up_smtp, stand_in, written_or_sent
from told import kinds, mails

from moolakata import said, settings
from moolakata import words as msg
from moolakata.courier.client import CourierError
from moolakata.ids import SYSTEM
from moolakata.mail import Email, smtp_settings

PW = "a long user passphrase"
ACTIVE = {"name": "Gus", "by": "Ada Admin"}  # the values of an email with no link
__all__ = ["set_up_smtp"]  # Settings' route tests set SMTP up the same way


@pytest.fixture
def smtp(monkeypatch, server):
    """Courier stood in for: paired and confirmed, its `mail` job answering as the test says."""
    paired_courier(server)
    return stand_in(monkeypatch)


def test_the_password_is_sealed_for_courier_and_never_the_servers(admin_client, server):
    """S16.2, S19.6.2: the password is sealed in the browser for Courier; the server keeps the
    box, which it cannot open, until Courier takes it, and no secret of its own."""
    from moolakata.courier import manage
    from moolakata.store.repos import secrets as secret_repo

    set_up_smtp(admin_client)
    body = admin_client.get("/ui/api/settings/email").text
    with server.db.read(unscoped="test") as s:
        c = manage.credential(s, "smtpPassword")
        assert c.host == HOST and c.sealedBox and c.sealedBox not in body
        assert secret_repo.info(s, "Setting", "smtp", "password") is None
    v = admin_client.get("/ui/api/settings/email").json()
    assert v["sealable"] is True and v["courier"] is None
    assert v["password"]["waiting"] is True and v["password"]["setAt"] is None


def test_a_password_sealed_for_another_host_or_not_sealed_is_refused_at_the_password(
    admin_client, server
):
    """S19.6.2: a box sealed for a host other than the one the save leaves the section naming is
    refused at the password; so is a plain password, and one with no Courier confirmed."""
    r = save_settings(admin_client, {"smtpHost": HOST, "smtpPassword": sealed()})
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("smtpPassword", "not-confirmed")
    ]
    paired_courier(server)
    r = save_settings(admin_client, {"smtpHost": HOST, "smtpPassword": sealed("smtp.old.lan")})
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"]) == ("smtpPassword", "host-changed")
    assert e["message"] == msg.text("courier-host-changed", {"host": HOST})
    for bad in (
        "app password",
        {"box": "x"},
        {**sealed(), "sealedAt": "yesterday"},
        {**sealed(), "sealedAt": "2026-12-28T07:00:00"},  # no offset: no moment
        {**sealed(), "box": 5},
        {**sealed(), "host": ""},
        {**sealed(), "host": "h" * 254},
    ):
        e = save_settings(admin_client, {"smtpPassword": bad}).json()["errors"][0]
        assert (e["field"], e["code"], e["message"]) == (
            "smtpPassword",
            "box-invalid",
            msg.text("box-invalid"),
        )
    r = save_settings(admin_client, {"smtpHost": HOST, "smtpPassword": sealed()})
    assert r.status_code == 200, r.text


def test_with_smtp_emails_go_through_the_outbox_to_courier(admin_client, server, smtp):
    """S16.2, S19.7.3: each email waits in the outbox and is handed to Courier on its own, with
    Settings › Email's host, port, security and username and its message in plain fields; sent,
    it keeps only who, what and when."""
    set_up_smtp(admin_client)
    set_public_url(server)
    before = len(mails(server))
    r = make(
        admin_client, "User", displayName="Dave", username="dave", email="dave@x.lan", sex="male"
    )
    assert r.status_code == 200
    assert len(mails(server)) == before, "not written to the mail folder"
    assert len(server.services.mailer.waiting()) == 1
    assert server.services.mailer.send_waiting(server) == 1
    assert server.services.mailer.waiting() == []
    (body,) = smtp.calls
    assert (body["host"], body["port"], body["security"], body["username"]) == (
        HOST,
        587,
        "starttls",
        "money@home.lan",
    )
    # The email as Courier's template and its values, never words of the server's (S19.7.3).
    assert (body["address"], body["most"]) == ("https://money.home.lan", 200)
    m = body["message"]
    assert m["from"] == "MoolaKata <money@home.lan>" and m["to"] == "dave@x.lan"
    assert m["template"] == "invitation" and set(m) == {
        "from",
        "to",
        "template",
        "values",
        "messageId",
        "date",
    }
    assert m["values"]["link"].startswith("https://money.home.lan/ui/welcome#")
    assert m["values"]["username"] == "dave" and m["values"]["days"] == 7
    assert m["messageId"] == f"<{body['id']}@moolakata.local>" and m["date"]
    assert body["id"].startswith("Email_") and "password" not in body
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["recipient"], e["state"], e["reply"], e["tries"]) == (
        "dave@x.lan",
        "sent",
        "250 2.0.0 queued",
        0,
    )
    assert e["sentAt"] and e["error"] is None
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.core import QueuedEmail

        row = s.get(QueuedEmail, e["id"])
        assert (row.template, row.templateValues) == ("invitation", None)
    # Listed by its kind: the server keeps none of its words (S19.7.3.4).
    assert e["kind"] == "Invitation" and "subject" not in e


def _make_users(admin_client, *names):
    for name in names:
        make(
            admin_client, "User", displayName=name, username=name, email=f"{name}@x.lan", sex="male"
        )


def test_a_try_again_is_counted_and_shown_with_its_next_and_a_refusal_fails_it(
    admin_client, server, smtp
):
    """S16.2: a try that fails for a reason that passes counts a try, its error and its next;
    a refusal outright fails the email, keeping only who, what and why; the rest go on."""
    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave", "erin")
    answers = {
        "dave@x.lan": {"status": "try-again", "reply": "450 4.2.1 busy", "why": "put off: busy"},
        "erin@x.lan": {"status": "refused", "reply": "550 5.1.1 no", "why": "refused it: no"},
    }
    smtp.answer = lambda body: answers[body["message"]["to"]]
    assert server.services.mailer.send_waiting(server) == 0
    out = {e["recipient"]: e for e in admin_client.get("/ui/api/settings/email").json()["outbox"]}
    dave, erin = out["dave@x.lan"], out["erin@x.lan"]
    assert (dave["state"], dave["tries"], told(dave["error"])) == (
        "waiting", 1, ("entry.words", {"words": "put off: busy"})
    )  # fmt: skip
    assert dave["triedAt"] and dave["nextAt"] > dave["triedAt"]
    assert (erin["state"], told(erin["error"]), erin["reply"]) == (
        "failed",
        ("entry.words", {"words": "refused it: no"}),
        "550 5.1.1 no",
    )
    assert erin["failedAt"] and erin["nextAt"] is None
    assert [w.recipient for w in server.services.mailer.waiting()] == ["dave@x.lan"]
    # Tried again at the next run, and sent.
    smtp.answer = lambda body: {"status": "sent", "reply": "250 ok"}
    assert server.services.mailer.send_waiting(server) == 1
    assert server.services.mailer.waiting() == []


def test_a_try_that_says_every_email_would_meet_the_same_ends_the_run(admin_client, server, smtp):
    """S19.7.3: an answer that says the rest would meet the same (the SMTP server out of reach,
    the daily cap) ends the run: the first email counts a try, the rest wait untried."""
    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave", "erin")
    smtp.answer = lambda body: {
        "status": "try-again",
        "reply": None,
        "why": "the SMTP server did not answer",
        "every": True,
    }
    assert server.services.mailer.send_waiting(server) == 0
    assert len(smtp.calls) == 1
    assert [(w.tries, w.error) for w in server.services.mailer.waiting()] == [
        (1, "the SMTP server did not answer"),
        (0, None),
    ]


def test_with_courier_away_emails_wait_for_it_untried(admin_client, server, smtp):
    """S16.2: while Courier is not paired, locked or out of reach, emails wait for Courier and
    no try is counted; Settings › Email says why."""
    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")
    smtp.answer = lambda body: CourierError("unreachable", said="Courier cannot be reached.")
    assert server.services.mailer.send_waiting(server) == 0
    (w,) = server.services.mailer.waiting()
    assert (w.tries, w.error) == (0, None)
    assert told(admin_client.get("/ui/api/settings/email").json()["courier"]) == (
        "state.courier-unreached",
        {},
    )
    # Courier saying it is locked is taken as so at once, for the next check to unlock it.
    from moolakata.courier import manage

    paired_courier(server, lastFailure=None)
    smtp.answer = lambda body: CourierError(
        "locked", said="Courier is locked: the server unlocks it."
    )
    assert server.services.mailer.send_waiting(server) == 0
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        assert (row.locked, row.lastFailure) == (True, "locked")
        assert kept.text_of(row, "lastError") == "Courier is locked: the server unlocks it"
    paired_courier(server, lastFailure=None, locked=True)
    courier = admin_client.get("/ui/api/settings/email").json()["courier"]
    assert told(courier) == ("state.courier-locked", {})
    calls = len(smtp.calls)
    assert server.services.mailer.send_waiting(server) == 0 and len(smtp.calls) == calls
    paired_courier(server, confirmedAt=None, confirmedById=None)
    v = admin_client.get("/ui/api/settings/email").json()
    assert told(v["courier"]) == ("state.courier-unconfirmed", {}) and v["sealable"] is False


@pytest.mark.parametrize(
    "away",
    [
        CourierError("unreachable", reason="courier-answer-cut"),
        CourierError("certificate-mismatch", reason="courier-certificate-mismatch"),
        CourierError("answer-unsigned", reason="courier-answer-unsigned"),
    ],
)
def test_courier_away_as_the_server_finds_it_keeps_why_by_the_tables_code(
    admin_client, server, smtp, away
):
    """S16.2, S17.3.11: Courier out of reach as the server itself finds it (its answer cut
    off, another certificate than the one paired, an answer unsigned) carries no words of
    Courier's: the email waits untried, and the pairing keeps why by the table's code."""
    from moolakata.courier import manage

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")
    smtp.answer = lambda body: away
    assert server.services.mailer.send_waiting(server) == 0
    (w,) = server.services.mailer.waiting()
    assert (w.tries, w.error) == (0, None)
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        assert (row.lastFailure, told(said.read(row, "lastError"))) == (
            away.code,
            (away.reason, {}),
        )


def test_courier_unpaired_while_it_had_an_email_leaves_the_email_waiting(
    admin_client, server, smtp
):
    """S16.2: the pairing ended while Courier had the email, and its answer is that it is not
    paired: the email waits untried, and no pairing is left to keep why."""
    from moolakata.courier import manage

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")

    def unpaired(body):
        with server.db.tx(unscoped="test: the pairing ended meanwhile") as s:
            manage.paired(s).state = "ended"
        return CourierError("not-paired", said="Courier is not paired.")

    smtp.answer = unpaired
    assert server.services.mailer.send_waiting(server) == 0
    (w,) = server.services.mailer.waiting()
    assert (w.tries, w.error) == (0, None)
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s) is None


@pytest.mark.parametrize(
    ("refusal", "state", "words"),
    [
        (CourierError("needs-credential", said="The SMTP password is set for a.lan: enter it again "
                      "for smtp.home.lan."), "waiting",
         ("entry.words",
          {"words": "The SMTP password is set for a.lan: enter it again for smtp.home.lan."})),
        (CourierError("mail-too-large", said="The message is larger than 1 MB."), "failed",
         ("mail-courier-refused", {"why": "The message is larger than 1 MB."})),
        # Values its template does not take, or links elsewhere, fail at once (S19.7.3).
        (CourierError("mail-link-elsewhere", said="Must be a link at https://a.lan: link is not."),
         "failed",
         ("mail-courier-refused", {"why": "Must be a link at https://a.lan: link is not."})),
        # Courier paired with another address waits, untried, for its pairing again
        # (S19.7.3.2).
        (CourierError("mail-address-changed", said="Must be the address Courier was paired with, "
                      "https://a.lan: pair Courier again to mail links to https://b.lan."),
         "waiting", None),
        (CourierError("mail-template-unknown", said="No such email: 'x' is not a template."),
         "failed",
         ("mail-courier-refused", {"why": "No such email: 'x' is not a template."})),
        (CourierError("failed", said="Courier failed on the call: OSError."), "waiting",
         ("entry.words", {"words": "Courier failed on the call: OSError."})),
    ],
)  # fmt: skip
def test_a_refusal_of_couriers_own_is_a_try_or_fails_the_email_by_its_code(
    admin_client, server, smtp, refusal, state, words
):
    """S19.6.3, S19.7.3: a password bound to another host, or Courier failing, is a try that
    failed (the settings or Courier at fault, not the email); an email Courier never takes, too
    large or not one, fails."""
    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")
    smtp.answer = lambda body: refusal
    server.services.mailer.send_waiting(server)
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["state"], told(e["error"])) == (state, words)


def test_an_answer_for_another_email_or_of_no_result_is_not_taken(
    admin_client, server, smtp, monkeypatch
):
    """S19.7: Courier's answer is checked before it is used: one naming another email, or no
    result it gives, changes nothing."""
    from moolakata.courier import mail as courier_mail

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")

    def other(srv, where, name, body, code_key=None):
        out, _ = smtp(srv, where, name, body)
        return {**out, "id": "Email_else"}, None

    monkeypatch.setattr(courier_mail, "call", other)
    assert server.services.mailer.send_waiting(server) == 0
    monkeypatch.setattr(courier_mail, "call", smtp)
    smtp.answer = lambda body: {"status": "maybe"}
    assert server.services.mailer.send_waiting(server) == 0
    (w,) = server.services.mailer.waiting()
    assert (w.tries, w.error) == (0, None)


def test_an_email_that_stopped_waiting_while_courier_had_it_is_left_as_it_is(
    admin_client, server, smtp
):
    """S16.2: an email failed meanwhile (its link expired, say) keeps what it came to, whatever
    Courier answers for it."""
    from moolakata import clock
    from moolakata.store.entities.core import QueuedEmail

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")

    def meanwhile(body):
        with server.db.tx(unscoped="test") as s:
            row = s.get(QueuedEmail, body["id"])
            row.state, row.failedAt, row.templateValues = "failed", clock.now(), None
            kept.put(row, "error", "its link expired")
        return {"status": "sent", "reply": "250 2.0.0 queued"}

    smtp.answer = meanwhile
    assert server.services.mailer.send_waiting(server) == 0
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["state"], told(e["error"]), e["reply"]) == (
        "failed", ("entry.words", {"words": "its link expired"}), None
    )  # fmt: skip


def test_in_dev_mode_an_email_for_courier_also_prints_its_links(server, monkeypatch, caplog):
    """S17.7, S19.10.2: with SMTP set up, dev mode keeps each email in the outbox, never to
    send it, for a developer to open, and prints its links as it makes it."""
    import dataclasses
    import logging

    from moolakata.mail import Email

    mailer = server.services.mailer
    monkeypatch.setattr(mailer, "config", dataclasses.replace(mailer.config, dev=True))
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", HOST, SYSTEM)
    url = f"https://localhost:{mailer.config.port}/ui/r#t"
    email = Email(
        "dave@x.lan",
        "reset-password",
        {"name": "Dave", "username": "dave", "link": url, "hours": 1},
    )
    logged = caplog.at_level(logging.INFO, logger="moolakata.mail")
    with logged, server.db.tx(unscoped="test") as s:
        mailer.send(s, email)
    assert mailer.waiting() == []
    assert [(e.recipient, e.kind, e.state) for e in mailer.outbox()] == [
        ("dave@x.lan", "Password reset", "kept")
    ]
    assert [w.template for w in mailer.unwritten()] == ["reset-password"]
    (line,) = [r.getMessage() for r in caplog.records if r.name == "moolakata.mail"]
    assert line == f"dev mail to dave@x.lan: Password reset {url}"


def test_the_daily_cap_raises_its_alert_once_a_day_with_the_emails_waiting(
    admin_client, server, smtp
):
    """S19.8.3: Courier past its daily send cap answers try again; the server marks the cap
    reached, which alerts admins with the emails waiting, once each day it is reached, and the
    alert resolves when Courier's status says the cap is lifted."""
    import datetime as dt

    from moolakata import alerts
    from moolakata.courier import manage
    from moolakata.store.entities.alerts import Alert

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave", "erin")
    smtp.answer = lambda body: {
        "status": "try-again",
        "reply": None,
        "why": "Courier's daily send cap of 200 messages is reached",
        "every": True,
        "capped": True,
    }
    server.services.mailer.send_waiting(server)

    def open_caps():
        alerts.sweep(server)
        with server.db.read(unscoped="test") as s:
            return sorted(
                {
                    (a.causeKey, json.dumps(told(alerts.about_of(a))))
                    for a in s.scalars(
                        select(Alert).where(Alert.kind == "courier-cap", Alert.resolvedAt.is_(None))
                    )
                }
            )

    with server.db.read(unscoped="test") as s:
        reached = manage.paired(s).capReachedAt
    assert reached is not None
    # Said again by the next run: reached when it was first, the alert the same one.
    server.services.mailer.send_waiting(server)
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s).capReachedAt == reached
    [(key, about)] = open_caps()
    assert key == f"courier:cap:{reached:%Y-%m-%d}"
    assert json.loads(about) == ["alert.courier-cap-about", {"most": 200, "waiting": 2}]
    # The cap in force is the most emails a day set, lower than Courier's own (S16.2).
    assert save_settings(admin_client, {"mailDailyMost": 50}).status_code == 200
    [(_, about)] = open_caps()
    assert json.loads(about)[1]["most"] == 50
    # Courier's status says the cap is lifted: the alert resolves.
    assert manage._cap({"limits": {"mail": {"capped": False}}}, reached) is None
    assert manage._cap({"limits": {"mail": {"capped": True}}}, reached) == reached
    assert manage._cap({}, reached) is None
    paired_courier(server, capReachedAt=None)
    assert open_caps() == []
    # Reached again on a later day: an alert of its own.
    paired_courier(server, capReachedAt=reached + dt.timedelta(days=1))
    [(later, _)] = open_caps()
    assert later != key


def test_emails_wait_in_the_database_until_sent_or_failed_and_go_a_week_after(
    admin_client, server, smtp
):
    """S16.2, S15.1.7: queued in the encrypted database, never in a folder in the clear; one
    whose link expired fails unsent, keeping only who, what and why; a sent or failed one is
    listed a week, then removed."""
    import datetime as dt

    from moolakata import clock

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")
    assert not (server.config.data_dir / "outbox").exists(), "nothing in the clear"
    smtp.answer = lambda body: {"status": "try-again", "reply": None, "why": "did not answer"}
    server.services.mailer.send_waiting(server)
    _make_users(admin_client, "erin")
    smtp.answer = lambda body: {"status": "sent", "reply": "250 ok"}
    later = clock.now() + dt.timedelta(days=8)  # past even an invitation's week
    clock.fix(later)
    try:
        assert server.services.mailer.waiting() == []
        assert server.services.mailer.expire() == 2
        out = {e.recipient: e for e in server.services.mailer.outbox()}
        assert out["dave@x.lan"].state == "failed"
        assert told(out["dave@x.lan"].error) == (
            "mail-time-ran-out-after",
            {"error": "did not answer"},
        )
        assert told(out["erin@x.lan"].error) == ("mail-time-ran-out", {})
        clock.fix(later + dt.timedelta(days=7))
        assert server.services.mailer.expire() == 2
        assert server.services.mailer.outbox() == []
    finally:
        clock.fix(None)
    assert len(smtp.calls) == 1


def test_send_a_test_email_through_courier(admin_client, server, smtp):
    """S16.2: Send Test Email sends to the admin at once through Courier, not the outbox, and
    says what failed."""
    r = admin_client.post("/ui/api/settings/email/test")
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "smtpHost"
    set_up_smtp(admin_client)
    r = admin_client.post("/ui/api/settings/email/test")
    assert r.status_code == 200 and r.json()["to"] == "admin@home.lan"
    m = smtp.calls[0]["message"]
    assert (m["template"], m["values"]) == ("test", {"server": "moolakata"})
    assert smtp.calls[0]["address"] is None, "no public URL, and no link in it"
    assert server.services.mailer.outbox() == []
    smtp.answer = lambda body: {"status": "try-again", "reply": None, "why": "did not answer"}
    r = admin_client.post("/ui/api/settings/email/test")
    assert r.status_code == 502 and r.json()["code"] == "smtp-failed"
    assert r.json()["detail"] == msg.text("smtp-failed", {"why": "did not answer"})
    # Courier past its daily cap: not sent, and the cap is marked reached for the alert.
    from moolakata.courier import manage

    cap = "Courier's daily send cap of 200 messages is reached"
    smtp.answer = lambda body: {"status": "try-again", "reply": None, "why": cap, "every": True,
                                "capped": True}  # fmt: skip
    r = admin_client.post("/ui/api/settings/email/test")
    assert (r.status_code, r.json()["detail"]) == (502, msg.text("smtp-failed", {"why": cap}))
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s).capReachedAt is not None
    smtp.answer = lambda body: CourierError("locked", said="Courier is locked.")
    r = admin_client.post("/ui/api/settings/email/test")
    assert (r.status_code, r.json()["code"]) == (502, "test-email-failed")
    assert r.json()["detail"] == msg.text("test-email-failed", {"why": "Courier is locked"})
    paired_courier(server, locked=True)
    r = admin_client.post("/ui/api/settings/email/test")
    assert (r.status_code, r.json()["detail"]) == (
        409,
        msg.text("test-email-failed", {"why": "Courier is locked"}),
    )


def test_settings_check_the_smtp_fields(admin_client):
    for key, bad in (
        ("smtpHost", "not a host!"),
        ("smtpPort", 0),
        ("smtpSecurity", "ssl3"),
        ("smtpFrom", "nobody"),
    ):
        r = save_settings(admin_client, {key: bad})
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == key, key


@pytest.mark.parametrize(
    ("value", "code", "values"),
    [
        (0, "setting-too-small", {"least": 1}),
        (201, "setting-too-large", {"most": 200}),
        (None, "setting-required", {}),
        ("", "setting-required", {}),
        ("50", "setting-not-whole", {}),
        (2.5, "setting-not-whole", {}),
    ],
)
def test_most_emails_a_day_can_only_lower_couriers_cap_and_a_blank_is_refused(
    admin_client, value, code, values
):
    """S16.2: from 1 to 200, Courier's own cap; a blank is refused, never read as 200."""
    r = save_settings(admin_client, {"mailDailyMost": value})
    assert r.status_code == 422, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["values"]) == ("mailDailyMost", code, values)


def test_most_emails_a_day_is_200_until_set_and_each_call_carries_it(admin_client, server, smtp):
    from moolakata.courier import mail as courier_mail

    with server.db.read(unscoped="test") as s:
        assert settings.get(s, "mailDailyMost") == 200 == courier_mail.COURIER_CAP
    set_up_smtp(admin_client)
    set_public_url(server)
    assert save_settings(admin_client, {"mailDailyMost": 12}).status_code == 200
    _make_users(admin_client, "dave")
    server.services.mailer.send_waiting(server)
    assert [c["most"] for c in smtp.calls] == [12]


# ---------- sign-up (S10.1.4) ----------


def open_signup(admin_client, server, domains=()):
    set_up_smtp(admin_client)
    set_public_url(server)
    r = save_settings(admin_client, {"signupEnabled": True, "signupDomains": list(domains)})
    assert r.status_code == 200, r.text


def sign_up(server, email="erin@shaw.family", username="erin"):
    with new_client(server) as c:
        return c.post(
            "/ui/api/signup",
            json={
                "displayName": "Erin Shaw",
                "username": username,
                "email": email,
                "password": PW,
                "sex": "female",
            },
        )


def outbox_link(server) -> tuple[str, str]:
    url = server.services.mailer.waiting()[-1].values["link"]
    p, _, token = url.partition("#")
    return p, token


def test_sign_up_needs_smtp_and_the_public_url(admin_client, server):
    r = save_settings(admin_client, {"signupEnabled": True})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "signupEnabled"
    with new_client(server) as c:
        assert c.get("/ui/api/signup").json() == {"open": False, "domains": []}
    assert sign_up(server).status_code == 403


def test_sign_up_confirm_and_approve(admin_client, server, smtp):
    open_signup(admin_client, server)
    with new_client(server) as c:
        assert c.get("/ui/api/signup").json()["open"] is True
    assert sign_up(server).status_code == 204
    path, token = outbox_link(server)
    assert path.endswith("/ui/signup/confirm")
    assert admin_client.get("/ui/api/signup-requests").json()["items"] == [], "not until confirmed"
    with new_client(server) as c:
        r = c.post("/ui/api/signup/confirm", json={"token": token})
        assert r.status_code == 200 and r.json()["displayName"] == "Erin Shaw"
        assert c.post("/ui/api/signup/confirm", json={"token": token}).status_code == 404
        # Not a user yet.
        r = c.post("/ui/api/session", json={"login": "erin", "password": PW})
        assert r.status_code == 401
    rows = admin_client.get("/ui/api/signup-requests").json()["items"]
    assert [r["username"] for r in rows] == ["erin"]
    groups = admin_client.get("/ui/api/groups").json()["items"]
    r = admin_client.post(
        f"/ui/api/signup-requests/{rows[0]['id']}/approve", json={"groupIds": [groups[0]["id"]]}
    )
    assert r.status_code == 200 and r.json()["groupIds"] == [groups[0]["id"]]
    assert admin_client.get("/ui/api/signup-requests").json()["items"] == []
    with new_client(server) as c:
        r = c.post("/ui/api/session", json={"login": "erin@shaw.family", "password": PW})
        assert r.status_code == 200
    assert {"signup.requested", "signup.approved"} <= set(kinds(server))
    last = server.services.mailer.waiting()[-1]
    assert (last.kind, courier_words.subject(last)) == (
        "Sign-up approved", "MoolaKata · Your account is ready"
    )  # fmt: skip


def test_sign_up_rejected(admin_client, server, smtp):
    open_signup(admin_client, server)
    sign_up(server)
    _, token = outbox_link(server)
    with new_client(server) as c:
        c.post("/ui/api/signup/confirm", json={"token": token})
    rid = admin_client.get("/ui/api/signup-requests").json()["items"][0]["id"]
    assert admin_client.post(f"/ui/api/signup-requests/{rid}/reject").status_code == 204
    assert admin_client.post(f"/ui/api/signup-requests/{rid}/approve", json={}).status_code == 404
    assert "signup.rejected" in kinds(server)


def test_sign_up_never_says_an_email_has_an_account(admin_client, server, smtp):
    open_signup(admin_client, server)
    make_user(server, "john", email="john@home.lan")
    waiting = len(server.services.mailer.waiting())
    hashed = []
    from moolakata.auth import passwords

    real = passwords.hash_password
    passwords.hash_password = lambda pw: hashed.append(pw) or real(pw)
    try:
        r = sign_up(server, email="John@home.lan", username="johnny")
    finally:
        passwords.hash_password = real
    assert r.status_code == 204
    assert len(server.services.mailer.waiting()) == waiting, "no link for a known address"
    assert len(hashed) == 1, "hashed all the same, so it takes as long (S10.1.4.1)"


def test_sign_up_checks_its_fields_and_domains(admin_client, server, smtp):
    open_signup(admin_client, server, domains=["shaw.family"])
    make_user(server, "john")
    r = sign_up(server, email="erin@elsewhere.lan")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "email-domain-other"
    r = sign_up(server, username="John Doe")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "username-invalid"
    with new_client(server) as c:
        r = c.post(
            "/ui/api/signup",
            json={
                "displayName": "Erin",
                "username": "erin",
                "email": "erin@shaw.family",
                "password": "short",
            },
        )
        assert r.status_code == 422 and r.json()["errors"][0]["field"] == "password"


def test_sign_up_answers_the_same_whether_a_username_is_taken(admin_client, server, smtp):
    """S10.1.4.1: the answer to a request never says whether a username exists."""
    open_signup(admin_client, server)
    make_user(server, "john")
    taken, free = sign_up(server, "not-an-email", "john"), sign_up(server, "not-an-email", "jim")
    assert taken.status_code == free.status_code == 422
    assert taken.json()["errors"] == free.json()["errors"]
    assert [e["field"] for e in taken.json()["errors"]] == ["email"]
    waiting = len(server.services.mailer.waiting())
    assert sign_up(server, "erin@shaw.family", "john").status_code == 204
    assert len(server.services.mailer.waiting()) == waiting + 1, "the link goes out all the same"


def test_confirming_a_taken_username_asks_for_another(admin_client, server, smtp):
    """S10.1.4.1: the username is checked once the email is confirmed; a taken one is asked
    for again before the request reaches the admins."""
    open_signup(admin_client, server)
    make_user(server, "john")
    sign_up(server, "erin@shaw.family", "erin")
    _, first = outbox_link(server)
    sign_up(server, "erin@elsewhere.lan", "john")
    _, token = outbox_link(server)
    with new_client(server) as c:
        assert c.post("/ui/api/signup/confirm", json={"token": first}).status_code == 200
        r = c.post("/ui/api/signup/confirm", json={"token": token})
        assert r.status_code == 422, r.text
        assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
            ("username", "username-taken")
        ]
        assert [
            x["username"] for x in admin_client.get("/ui/api/signup-requests").json()["items"]
        ] == ["erin"], "not to the admins with a taken username"
        for name, code in (("erin", "username-taken"), ("Erin Shaw", "username-invalid")):
            r = c.post("/ui/api/signup/confirm", json={"token": token, "username": name})
            assert r.status_code == 422 and r.json()["errors"][0]["code"] == code, name
        r = c.post("/ui/api/signup/confirm", json={"token": token, "username": " Erin2 "})
        assert r.status_code == 200 and r.json()["displayName"] == "Erin Shaw"
        assert c.post("/ui/api/signup/confirm", json={"token": token}).status_code == 404
    rows = admin_client.get("/ui/api/signup-requests").json()["items"]
    assert sorted(x["username"] for x in rows) == ["erin", "erin2"]


def test_a_username_taken_after_confirming_is_refused_at_approval(admin_client, server, smtp):
    open_signup(admin_client, server)
    sign_up(server)
    _, token = outbox_link(server)
    with new_client(server) as c:
        assert c.post("/ui/api/signup/confirm", json={"token": token}).status_code == 200
    make_user(server, "erin", email="erin@home.lan")
    rid = admin_client.get("/ui/api/signup-requests").json()["items"][0]["id"]
    r = admin_client.post(f"/ui/api/signup-requests/{rid}/approve", json={})
    assert r.status_code == 409 and r.json()["code"] == "request-username-taken"


def test_signup_settings_are_off_by_default(server):
    with server.db.read(unscoped="test") as s:
        assert settings.get(s, "signupEnabled") is False


def test_a_new_smtp_host_needs_the_password_again_for_it(admin_client, server, smtp):
    """S16.2, S13.7.2, S19.6.3: the password is bound to its host, so it never goes to a new
    one: a new host asks for the password again, and Courier forgets the old one."""
    from conftest import stale

    from moolakata.courier import manage

    set_up_smtp(admin_client)
    stale(server)
    r = save_settings(admin_client, {"smtpHost": "smtp.elsewhere.example"})
    assert r.status_code == 403 and r.json()["errors"][0]["code"] == "reauth-required"
    # The same host saved again, and other fields, ask nothing.
    r = save_settings(admin_client, {"smtpHost": HOST, "smtpPort": 465})
    assert r.status_code == 200, r.text
    r = save_settings(admin_client, {"publicUrl": "https://elsewhere.example"})
    assert r.status_code == 403
    r = admin_client.post("/ui/api/session/reauth", json={"password": "a long admin passphrase"})
    assert r.status_code == 204
    # The username needs a password for the new host, in the same save.
    r = save_settings(admin_client, {"smtpHost": "smtp.elsewhere.example"})
    assert r.status_code == 422, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (
        "smtpPassword",
        "password-needed",
        msg.text("password-needed"),
    )
    with server.db.read(unscoped="test") as s:
        assert manage.bound_here(s, "smtpPassword"), "nothing saved"
    # Without the username, the password set for the old host is shown as that host's.
    r = save_settings(admin_client, {"smtpHost": "smtp.elsewhere.example", "smtpUsername": None})
    assert r.status_code == 200, r.text
    assert admin_client.get("/ui/api/settings/email").json()["password"] is None
    r = save_settings(
        admin_client,
        {
            "smtpHost": HOST,
            "smtpUsername": "money@home.lan",
            "smtpPassword": sealed(HOST),
        },
    )
    assert r.status_code == 200, r.text
    r = save_settings(admin_client, {"smtpHost": "smtp.elsewhere.example", "smtpUsername": None})
    assert r.status_code == 200, r.text
    assert admin_client.get("/ui/api/settings/email").json()["password"] is None


def test_courier_forgets_a_credential_no_section_names_at_its_next_check(server, monkeypatch):
    """S19.6.3: Courier holds a setting's credential only while its section names the host it
    is bound to and the server set it: one cleared, or whose host changed, is forgotten; one
    handed over in the same check is not."""
    import datetime as dt

    from moolakata import clock, ids
    from moolakata.courier import client, manage
    from moolakata.store.entities.courier import CourierCredential

    cid = paired_courier(server)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", HOST, SYSTEM)
        s.add(
            CourierCredential(
                id=ids.new_id("CrCrd"),
                courierId=cid,
                setting="smtpPassword",
                host=HOST,
                sealedAt=dt.datetime.now(dt.UTC),
                sealedById=SYSTEM,
                setAt=clock.now(),
                setById=SYSTEM,
            )
        )
    told = []
    monkeypatch.setattr(
        client, "call", lambda srv, where, name, body: told.append(body) or ({}, None)
    )
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
    manage.forget_unnamed(server, row, {"smtpPassword": HOST})
    assert told == []
    manage.forget_unnamed(server, row, {"smtpPassword": "smtp.old.lan", "priceKey:x": "a.lan"})
    assert told == [
        {"setting": "priceKey:x", "forget": True},
        {"setting": "smtpPassword", "forget": True},
    ]
    told.clear()
    manage.forget_unnamed(
        server, row, {"smtpPassword": "smtp.old.lan"}, frozenset({"smtpPassword"})
    )
    assert told == []
    manage.forget_unnamed(server, row, {"smtpPassword": 5, 3: HOST})
    manage.forget_unnamed(server, row, None)
    assert told == []
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.new.lan", SYSTEM)
    manage.forget_unnamed(server, row, {"smtpPassword": HOST})
    assert told == [{"setting": "smtpPassword", "forget": True}]


# ---------- failures and edges, without a server ----------


@pytest.fixture
def stored(monkeypatch):
    """Settings as a session would read them, from a dict; the SMTP password none."""
    from moolakata.store.repos import secrets as secret_repo

    values: dict = {}
    monkeypatch.setattr(
        settings, "get", lambda s, key: values.get(key, settings.DEFINITIONS[key].default)
    )
    monkeypatch.setattr(secret_repo, "use", lambda *a: None)
    return values


def test_links_come_from_the_public_url_or_in_dev_mode_localhost(stored, config):
    """S16.1: a link is built from the public URL; dev mode has its own; else it is refused at
    the public URL, saying why."""
    import dataclasses

    from moolakata import mail
    from moolakata.errors import Problem

    dev = dataclasses.replace(config, dev=True, port=8443)
    assert mail.link(None, dev, "/ui/reset", "tok") == "https://localhost:8443/ui/reset#tok"
    with pytest.raises(Problem) as e:
        mail.link(None, config, "/ui/reset")
    [error] = e.value.errors
    assert (e.value.status, error.field, error.code) == (422, "publicUrl", "public-url-needed")
    assert error.message == msg.text("public-url-needed")
    stored["publicUrl"] = "https://money.example.lan"
    assert mail.link(None, config, "/ui/x") == "https://money.example.lan/ui/x"


@pytest.mark.parametrize(
    ("username", "sender"),
    [
        ("money@home.lan", "MoolaKata (The Shaws) <money@home.lan>"),
        ("money", "MoolaKata (The Shaws) <moolakata@smtp.home.lan>"),
        (None, "MoolaKata (The Shaws) <moolakata@smtp.home.lan>"),
    ],
)
def test_with_no_from_address_the_sender_is_the_household_at_the_username_or_host(
    stored, config, username, sender
):
    stored.update(smtpHost="smtp.home.lan", smtpUsername=username, householdName="The Shaws")
    assert smtp_settings(None, config).sender == sender


def test_no_smtp_host_is_no_smtp(stored, config):
    assert smtp_settings(None, config) is None


def test_before_the_database_is_open_the_queue_is_empty(config):
    from moolakata.mail import Mailer

    mailer = Mailer(config)
    assert mailer.waiting() == []
    assert mailer.outbox() == []
    assert mailer.expire() == 0


def test_the_mail_task_stops_when_told_and_sends_nothing_with_no_host_or_courier(
    admin_client, server, smtp
):
    """The mail task stops between emails when the server does; with no SMTP host, or no
    Courier that can take them, it hands nothing over."""
    import threading

    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave")
    stop = threading.Event()
    stop.set()
    assert server.services.mailer.send_waiting(server, stop) == 0 and smtp.calls == []
    paired_courier(server, locked=True)
    assert server.services.mailer.send_waiting(server) == 0 and smtp.calls == []
    paired_courier(server, locked=False)
    with server.db.tx(unscoped="test") as s:
        settings.row_of(s, "smtpHost").mark_deleted(SYSTEM)
    assert server.services.mailer.send_waiting(server) == 0 and smtp.calls == []
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", HOST, SYSTEM)
    assert server.services.mailer.send_waiting(server, threading.Event()) == 1


def test_security_none_refuses_a_sign_in_at_save(admin_client, server):
    """S16.2: a password never goes to the mail server unencrypted, so None is for a relay that
    needs no sign-in: a username or a password with it is refused at the key saved."""
    set_up_smtp(admin_client)
    r = save_settings(admin_client, {"smtpSecurity": "none", "smtpPort": 25})
    assert r.status_code == 422, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"]) == ("smtpSecurity", "sign-in-needs-tls")
    assert e["message"] == msg.text("sign-in-needs-tls")
    # The username taken away takes the password with it: a relay on the household's own
    # network.
    r = save_settings(admin_client, {"smtpSecurity": "none", "smtpUsername": None})
    assert r.status_code == 200, r.text
    assert admin_client.get("/ui/api/settings/email").json()["password"] is None
    # Then a username, or a password, is refused at its own field; a username alone at the
    # password too.
    r = save_settings(admin_client, {"smtpUsername": "money@home.lan"})
    assert r.status_code == 422
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("smtpUsername", "sign-in-needs-tls"),
        ("smtpPassword", "password-needed"),
    ]
    r = save_settings(admin_client, {"smtpPassword": sealed()})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "smtpPassword"
    # TLS again takes both.
    r = save_settings(
        admin_client,
        {"smtpSecurity": "tls", "smtpUsername": "money@home.lan", "smtpPassword": sealed()},
    )
    assert r.status_code == 200, r.text


def test_smtp_is_as_settings_email_has_it_with_its_from_address_as_given(stored, config):
    """S16.2: the host, port, security, username and From address are Settings › Email's, as
    saved; a From address given is the sender, never the household's made-up one. No password:
    Courier's, bound to the host (S19.6)."""
    from moolakata.mail import Smtp

    stored.update(
        smtpHost="smtp.home.lan",
        smtpPort=465,
        smtpSecurity="tls",
        smtpUsername="money@home.lan",
        smtpFrom="Money <bills@home.lan>",
        householdName="The Shaws",
        publicUrl="https://money.home.lan",
        mailDailyMost=50,
    )
    assert smtp_settings(None, config) == Smtp(
        "smtp.home.lan",
        465,
        "tls",
        "money@home.lan",
        "Money <bills@home.lan>",
        "https://money.home.lan",
        50,
    )


def test_a_queued_email_starts_the_mail_task_once_its_transaction_has_committed(server):
    """S16.2: with an SMTP host, an email is queued and the mail task started to send it at
    once, after the request's transaction has committed it, not before."""
    from moolakata.mail import Email

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", "smtp.home.lan", SYSTEM)
    mailer = server.services.mailer
    started = []
    mailer.notify = lambda: started.append(len(mailer.waiting()))
    with server.db.tx(unscoped="test") as s:
        mailer.send(s, Email("dave@x.lan", "account-active", ACTIVE))
        assert started == [], "not before it is committed"
    assert started == [1], "once, with the email there to send"


def _queue(server, *rows):
    """Puts emails in the queue as `Mailer.send` leaves them, one dict of fields each."""
    import json

    from moolakata import ids
    from moolakata.store.entities.core import QueuedEmail

    made = []
    with server.db.tx(unscoped="test") as s:
        for row in rows:
            fields = {
                "id": ids.new_id("Email"),
                "template": "account-active",
                "templateValues": json.dumps(ACTIVE),
                **row,
            }
            s.add(QueuedEmail(**fields))
            made.append(fields["id"])
    return made


def test_the_queue_lists_what_waits_oldest_first_until_the_instant_its_link_expires(server):
    """S16.2: Settings › Email's queue, and the mail task's order, is what is still to be sent,
    oldest first, each with when it was queued; an email whose link expires this instant, or
    one refused outright, waits no more (an expiry counts from its instant on)."""
    import datetime as dt

    from moolakata import clock

    now = dt.datetime(2026, 10, 17, 12, 0, tzinfo=dt.UTC)
    hour = dt.timedelta(hours=1)
    rows = [
        # Written to the database out of their queued order, and of their expiries'.
        dict(recipient="c@x.lan", queuedAt=now - hour, expiresAt=now + hour),
        dict(recipient="a@x.lan", queuedAt=now - 3 * hour, expiresAt=now + 3 * hour),
        dict(recipient="b@x.lan", queuedAt=now - 2 * hour, expiresAt=now + 2 * hour),
        dict(recipient="d@x.lan", queuedAt=now - 4 * hour, expiresAt=now),
        dict(
            recipient="e@x.lan",
            queuedAt=now - 5 * hour,
            expiresAt=now + hour,
            templateValues=None,
            state="failed",
            failedAt=now - hour,
            errorCode="entry.words",
            errorValues='{"words": "550 no such user"}',
            errorText="550 no such user",
        ),
    ]
    clock.fix(now)
    try:
        c, a, b, _, _ = _queue(server, *rows)
        waiting = server.services.mailer.waiting()
    finally:
        clock.fix(None)
    assert [(w.id, w.recipient, w.kind, w.queuedAt) for w in waiting] == [
        (a, "a@x.lan", "Account active again", now - 3 * hour),
        (b, "b@x.lan", "Account active again", now - 2 * hour),
        (c, "c@x.lan", "Account active again", now - hour),
    ]
    assert [(w.template, w.values) for w in waiting] == [("account-active", ACTIVE)] * 3


def test_a_waiting_email_with_no_values_kept_reads_as_none(server):
    """Only a sent or failed email loses its values, and it waits no more; one kept without
    them all the same (a row made by hand) is listed with none, never values of its own."""
    import datetime as dt

    now = dt.datetime.now(dt.UTC)
    hour = dt.timedelta(hours=1)
    (made,) = _queue(
        server,
        dict(
            recipient="a@x.lan",
            queuedAt=now,
            expiresAt=now + hour,
            templateValues=None,
        ),
    )
    (w,) = server.services.mailer.waiting()
    assert (w.id, w.values) == (made, {})


def test_queued_emails_fail_from_the_instant_their_links_expire_and_are_counted(server):
    """S16.2: a waiting email fails, unsent, once its link has expired, from that instant on,
    its message gone; a sent or failed one is removed a week after; each change is counted."""
    import datetime as dt

    from moolakata import clock
    from moolakata.mail import LISTED

    now = dt.datetime(2026, 10, 17, 12, 0, tzinfo=dt.UTC)
    tick = dt.timedelta(microseconds=1)
    a, b, c, d, e = _queue(
        server,
        dict(recipient="a@x.lan", queuedAt=now - tick, expiresAt=now - tick),
        dict(recipient="b@x.lan", queuedAt=now - tick, expiresAt=now),
        dict(recipient="c@x.lan", queuedAt=now - tick, expiresAt=now + tick),
        dict(
            recipient="d@x.lan",
            queuedAt=now - LISTED,
            expiresAt=now,
            templateValues=None,
            state="failed",
            failedAt=now - LISTED,
            errorCode="entry.words",
            errorValues='{"words": "550"}',
            errorText="550",
        ),
        dict(
            recipient="e@x.lan",
            queuedAt=now - LISTED,
            expiresAt=now,
            templateValues=None,
            state="sent",
            sentAt=now - LISTED + tick,
        ),
    )
    clock.fix(now)
    try:
        assert server.services.mailer.expire() == 3
        assert [w.recipient for w in server.services.mailer.waiting()] == ["c@x.lan"]
        out = {x.id: x for x in server.services.mailer.outbox()}
        assert set(out) == {a, b, c, e}
        assert [(out[x].state, out[x].failedAt) for x in (a, b)] == [("failed", now)] * 2
        assert out[c].state == "waiting" and out[e].state == "sent"
    finally:
        clock.fix(None)
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.core import QueuedEmail

        assert s.get(QueuedEmail, a).templateValues is None
        # A week after it went, a failed email is deleted, kept as the record of it (schema.md
        # §4); a sent one a week after it went too.
        gone = s.get(QueuedEmail, d)
        assert (gone.deleted, gone.deletedById, gone.templateValues) == (True, SYSTEM, None)


def _queued(server):
    from moolakata.store.entities.core import QueuedEmail

    with server.db.read(unscoped="test") as s:
        return s.query(QueuedEmail).order_by(QueuedEmail.queuedAt).all()


def test_the_mail_task_counts_what_it_sent_and_fails_a_refused_one_with_why(server, monkeypatch):
    """S16.2: the mail task hands the outbox to Courier oldest first; one the SMTP server
    refuses outright fails then, without its message and with the refusal's words, and the rest
    still go; what it returns is how many went."""
    import datetime as dt

    from moolakata import clock

    paired_courier(server)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", HOST, SYSTEM)
    fake = stand_in(monkeypatch)
    now = dt.datetime(2026, 10, 17, 12, 0, tzinfo=dt.UTC)
    hour = dt.timedelta(hours=1)
    _, b, _ = _queue(
        server,
        *(
            dict(recipient=r, queuedAt=now - n * hour, expiresAt=now + hour)
            for n, r in ((3, "a@x.lan"), (2, "b@x.lan"), (1, "c@x.lan"))
        ),
    )
    fake.answer = lambda body: (
        {"status": "refused", "reply": "550 5.1.1 no such user", "why": "refused it: no such user"}
        if body["message"]["to"] == "b@x.lan"
        else {"status": "sent", "reply": "250 ok"}
    )
    clock.fix(now)
    try:
        assert server.services.mailer.send_waiting(server) == 2
    finally:
        clock.fix(None)
    assert fake.sent == ["a@x.lan", "b@x.lan", "c@x.lan"]
    rows = {r.id: r for r in _queued(server)}
    assert (rows[b].templateValues, rows[b].state, rows[b].failedAt) == (None, "failed", now)
    assert (kept.text_of(rows[b], "error"), rows[b].reply) == (
        "refused it: no such user", "550 5.1.1 no such user"
    )  # fmt: skip
    assert [r.state for r in rows.values()].count("sent") == 2


def _kept(server, *emails) -> list[str]:
    """Emails sent with no SMTP host set: kept in the outbox (S19.7.3.4); their ids."""
    from moolakata.store.entities.core import QueuedEmail

    with server.db.tx(unscoped="test") as s:
        for e in emails:
            server.services.mailer.send(s, e)
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(select(QueuedEmail).order_by(QueuedEmail.queuedAt)).all()
        assert {r.state for r in rows} == {"kept"}
        return [r.id for r in rows]


def test_with_no_host_an_email_is_kept_and_opened_as_its_values_until_courier_writes_it(
    admin_client, server, monkeypatch
):
    """S16.2, S19.7.3.4: with no SMTP host an email is kept in the outbox: listed by its kind,
    and opened, after the password again, as its kind, recipient and values, the link among
    them; once a paired Courier wrote it, as Courier wrote it. Each opening is recorded for the
    person it is addressed to (S10.2)."""
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.users import User

    set_public_url(server)
    make(admin_client, "User", displayName="Dave", username="dave", email="dave@x.lan",
         sex="male")  # fmt: skip
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["kind"], e["recipient"], e["state"], e["written"]) == (
        "Invitation", "dave@x.lan", "kept", False
    )  # fmt: skip
    r = admin_client.get(f"/ui/api/settings/email/outbox/{e['id']}")
    text = r.json()["text"]
    assert r.status_code == 200 and text.startswith("To: dave@x.lan\nEmail: Invitation\n\n")
    assert re.search(r"^link: https://money\.home\.lan/ui/welcome#\S+$", text, re.M), text
    with server.db.read(unscoped="test") as s:
        dave = s.query(User).filter_by(username="dave").one()
        (opened,) = s.query(Activity).filter_by(kind="email.opened").all()
        assert opened.ownerId == dave.id and opened.forAdmins
    # A paired Courier writes it, and the outbox keeps the message whole (RFC 5322).
    paired_courier(server)
    fake = stand_in(monkeypatch)
    assert server.services.mailer.write_kept(server) == 1
    (body,) = fake.calls
    assert (body["host"], body["port"], body["security"], body["username"]) == (None,) * 4
    assert body["address"] == "https://money.home.lan"
    assert body["message"]["from"].endswith(" <moolakata@localhost>")
    assert body["message"]["messageId"] == f"<{e['id']}@moolakata.local>"
    assert admin_client.get("/ui/api/settings/email").json()["outbox"][0]["written"] is True
    text = admin_client.get(f"/ui/api/settings/email/outbox/{e['id']}").json()["text"]
    assert text.startswith("To: dave@x.lan\nSubject: MoolaKata · Ada Admin invited you\n\n")
    assert "https://money.home.lan/ui/welcome#" in text
    assert server.services.mailer.write_kept(server) == 0 and len(fake.calls) == 1, "once"
    # Only a kept email opens; another, or none, is no such email.
    for bad in ("Email_nothing", "x"):
        assert admin_client.get(f"/ui/api/settings/email/outbox/{bad}").status_code == 404


def test_a_kept_email_courier_refuses_shows_its_values_and_courier_away_ends_the_run(
    server, monkeypatch
):
    """S19.7.3.4: one Courier refuses keeps the refusal and its values, not asked again;
    Courier away ends the run, the rest waiting for the next; no Courier, nothing asked."""
    from moolakata.mail import opened
    from moolakata.store.entities.core import QueuedEmail

    first, second, _ = _kept(
        server, *(Email(f"{n}@x.lan", "account-active", ACTIVE) for n in ("dave", "erin", "fay"))
    )
    fake = stand_in(monkeypatch)
    assert server.services.mailer.write_kept(server) == 0 and fake.calls == [], "no Courier"
    paired_courier(server)
    fake.answer = lambda body: (
        CourierError("mail-value-not-text", said="Must be text: by is not.")
        if body["id"] == first
        else CourierError("locked", said="Courier is locked: the server unlocks it.")
    )
    assert server.services.mailer.write_kept(server) == 0
    assert [b["id"] for b in fake.calls] == [first, second], "the run ends at Courier away"
    with server.db.read(unscoped="test") as s:
        row = s.get(QueuedEmail, first)
        assert (row.eml, told(said.read(row, "error"))) == (
            None, ("mail-unwritten", {"why": "Must be text: by is not."})
        )  # fmt: skip
        assert opened(row).startswith("To: dave@x.lan\nEmail: Account active again\n")
        assert s.get(QueuedEmail, second).errorCode is None
    fake.calls.clear()
    fake.answer = lambda body: {"status": "maybe"}
    assert server.services.mailer.write_kept(server) == 0
    assert [b["id"] for b in fake.calls] == [second], "the refused one is not asked again"
    from moolakata.courier import mail as courier_mail

    monkeypatch.setattr(server.services.mailer, "db", lambda: None)
    assert server.services.mailer.write_kept(server) == 0, "locked: no outbox"
    assert courier_mail.EML_MOST >= 1024 * 1024


def test_a_kept_email_opened_as_its_values_puts_each_entry_of_a_list_on_a_line(server):
    """S16.2: a list among a kept email's values (an alert summary's alerts) is opened with
    each entry on a line of its own, its fields joined by a middot."""
    from moolakata.mail import opened
    from moolakata.store.entities.core import QueuedEmail

    values = {
        "name": "Ada",
        "alerts": [
            {"title": "Backup overdue", "about": "No backup in 8 days."},
            {"title": "Checking not synced", "about": "Its connection failed."},
        ],
        "more": 0,
    }
    (rid,) = _kept(server, Email("ada@x.lan", "alert-digest", values))
    with server.db.read(unscoped="test") as s:
        text = opened(s.get(QueuedEmail, rid))
    assert text == (
        "To: ada@x.lan\nEmail: Alert summary\n\nname: Ada\nalerts: "
        "\n  Backup overdue · No backup in 8 days.\n  Checking not synced · Its connection failed."
        "\nmore: 0\n"
    )


def test_writing_the_kept_emails_ends_when_asked_to_stop_and_skips_one_gone_meanwhile(
    server, monkeypatch
):
    """S19.7.3.4: a run asked to stop (the server shutting down) writes no further email, the
    rest waiting for the next; an email deleted while Courier wrote it keeps nothing of it, and
    is not counted."""
    import threading

    from moolakata import clock
    from moolakata.store.entities.core import QueuedEmail

    first, second, third = _kept(
        server, *(Email(f"{n}@x.lan", "account-active", ACTIVE) for n in ("dave", "erin", "fay"))
    )
    paired_courier(server)
    fake = stand_in(monkeypatch)
    stop = threading.Event()

    def written(body):
        if body["id"] == first:
            with server.db.tx(unscoped="test") as s:
                s.get(QueuedEmail, first).mark_deleted(SYSTEM, clock.now())
        if body["id"] == second:
            stop.set()
        return written_or_sent(body)

    fake.answer = written
    assert server.services.mailer.write_kept(server, stop) == 1, "the second alone"
    assert [b["id"] for b in fake.calls] == [first, second], "none after the stop"
    with server.db.read(unscoped="test") as s:
        rows = {i: s.get(QueuedEmail, i) for i in (first, second, third)}
        assert rows[first].eml is None and rows[second].eml is not None
        assert rows[third].eml is None
    fake.calls.clear()
    assert server.services.mailer.write_kept(server) == 1
    assert [b["id"] for b in fake.calls] == [third], "the next run writes the rest"


def test_couriers_written_email_is_taken_only_whole(server, monkeypatch):
    """S19.7.3.4: Courier's answer with the email it wrote is checked before the outbox keeps
    it: its id, `rendered`, the message whole, to the recipient, with a subject, at most 2 MB."""
    import datetime as dt

    from standin_courier import written_or_sent

    from moolakata.courier import client
    from moolakata.courier import mail as courier_mail
    from moolakata.mail import Smtp

    where = client.Peer("https://courier:37376", bytes(32), "ab" * 32)
    kept = Smtp(None, None, None, None, "Doe <d@localhost>", "https://a.lan")
    now = dt.datetime.now(dt.UTC)
    body = courier_mail.body("Email_1", kept, "dave@x.lan", "test", {"server": "x"}, now)
    good = written_or_sent(body)
    answer = good

    def call(srv, where, name, b):
        return ({"id": b["id"], **answer} if isinstance(answer, dict) else answer), None

    monkeypatch.setattr(courier_mail, "call", call)
    assert courier_mail.write(server, where, body) == good["eml"]
    wrong = good["eml"].replace("To: dave@x.lan", "To: else@x.lan")
    for bad in ({**good, "status": "sent"}, {**good, "eml": None},
                {**good, "eml": "x" * (courier_mail.EML_MOST + 1)}, {**good, "eml": wrong},
                {**good, "eml": "To: dave@x.lan\n\nno subject"}):  # fmt: skip
        answer = bad
        with pytest.raises(courier_mail.Away) as e:
            courier_mail.write(server, where, body)
        assert e.value.code == "answer-invalid"

    def refused(srv, where, name, b):
        raise CourierError(answer, said="said so")

    monkeypatch.setattr(courier_mail, "call", refused)
    answer = "locked"
    with pytest.raises(courier_mail.Away):
        courier_mail.write(server, where, body)
    answer = "mail-template-unknown"
    with pytest.raises(CourierError):
        courier_mail.write(server, where, body)


def test_a_kept_email_goes_when_its_link_expires_its_message_and_values_cleared(server):
    """S16.2: a kept email stays as long as its link works (a reset an hour, an invitation a
    week, the rest a day), then is deleted, its message and values cleared, from that instant
    on, and no longer listed nor opened; each one deleted counted."""
    import datetime as dt

    from moolakata import clock
    from moolakata.store.entities.core import QueuedEmail

    hour = dt.timedelta(hours=1)
    t0 = dt.datetime(2026, 10, 17, 12, 0, tzinfo=dt.UTC)
    clock.fix(t0)
    try:
        soon, _ = _kept(server, Email("dave@x.lan", "account-active", ACTIVE, keep=hour),
                            Email("fay@x.lan", "account-active", ACTIVE))  # fmt: skip
        with server.db.tx(unscoped="test") as s:
            s.get(QueuedEmail, soon).eml = "To: dave@x.lan\nSubject: S\n\nhello\n"
        clock.fix(t0 + hour - dt.timedelta(microseconds=1))
        assert server.services.mailer.expire() == 0
        clock.fix(t0 + hour)
        assert server.services.mailer.expire() == 1
        assert [e.recipient for e in server.services.mailer.outbox()] == ["fay@x.lan"]
    finally:
        clock.fix(None)
    with server.db.read(unscoped="test") as s:
        row = s.get(QueuedEmail, soon)
        assert (row.deleted, row.eml, row.templateValues, row.state) == (True, None, None, "kept")


def test_a_reset_is_kept_an_hour_and_an_invitation_a_week(client, admin_client, server):
    """S16.2: a kept email's link life is its email's: a reset's an hour, an invitation's a
    week."""
    import datetime as dt

    from moolakata.store.entities.core import QueuedEmail

    set_public_url(server)
    make_user(server, "fay")
    assert client.post("/ui/api/password-reset", json={"login": "fay"}).status_code == 204
    make(admin_client, "User", displayName="Gus", username="gus", email="gus@x.lan", sex="male")
    with server.db.read(unscoped="test") as s:
        rows = {r.template: r for r in s.scalars(select(QueuedEmail))}
        for template, life in (("reset-password", dt.timedelta(hours=1)),
                               ("invitation", dt.timedelta(days=7))):  # fmt: skip
            r = rows[template]
            assert r.state == "kept" and r.expiresAt - r.queuedAt == life, template


def test_a_value_is_one_line_with_each_control_character_read_as_a_space(server):
    """A header can't hold a line break: a value quoting a name with a control character in
    it (a NUL, a bell, a DEL, a line break) has each read as a space, the spaces run together
    (S19.7.3)."""
    import json

    from moolakata.store.entities.core import QueuedEmail

    by = "Ada\x00the\x07Shaw\x7f of\r\nHome\x1b "
    set_public_url(server)
    values = {"name": "Dave", "by": by, "household": "Home", "username": "dave",
              "link": "https://money.home.lan/ui/welcome#t", "days": 7}  # fmt: skip
    (rid,) = _kept(server, Email("dave@x.lan", "invitation", values))
    with server.db.read(unscoped="test") as s:
        kept = json.loads(s.get(QueuedEmail, rid).templateValues)
    assert kept["by"] == "Ada the Shaw of Home"


def test_in_dev_mode_an_email_also_prints_its_links(server, monkeypatch, caplog):
    """S17.7: in dev mode each email's links are printed as it is made, by its kind, kept or
    queued, nothing else of it."""
    import dataclasses
    import logging

    mailer = server.services.mailer
    monkeypatch.setattr(mailer, "config", dataclasses.replace(mailer.config, dev=True, port=8443))
    url = "https://localhost:8443/ui/reset#tok1"
    values = {"name": "Dave", "username": "dave", "link": url, "hours": 1}
    with caplog.at_level(logging.INFO, logger="moolakata.mail"):
        _kept(server, Email("dave@x.lan", "reset-password", values))
    (line,) = [r.getMessage() for r in caplog.records if r.name == "moolakata.mail"]
    assert line == f"dev mail to dave@x.lan: Password reset {url}", line
