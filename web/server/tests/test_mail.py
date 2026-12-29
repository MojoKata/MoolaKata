"""Emails and the outbox (requirements S10.1.9, S16.2, S19.7.3) and sign-up (S10.1.4). Courier,
which sends every email, is stood in for (standin_courier.py); courier/tests/ sends through a real
one."""

import re

import courier_words
import pytest
from conftest import make_user, new_client
from devmode import set_public_url
from edits import make, save_settings
from sqlalchemy import select
from standin_courier import HOST, paired_courier, sealed, set_up_smtp, stand_in
from told import kinds, mails

from moolakata import settings
from moolakata.courier.client import CourierError
from moolakata.ids import SYSTEM
from moolakata.mail import read_written, smtp_settings, written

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
    assert e["message"] == f"Must be sealed for {HOST}, its host now."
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
            "Must be a credential sealed for Courier.",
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
        "dave@x.lan": {"result": "try-again", "reply": "450 4.2.1 busy", "why": "put off: busy"},
        "erin@x.lan": {"result": "refused", "reply": "550 5.1.1 no", "why": "refused it: no"},
    }
    smtp.answer = lambda body: answers[body["message"]["to"]]
    assert server.services.mailer.send_waiting(server) == 0
    out = {e["recipient"]: e for e in admin_client.get("/ui/api/settings/email").json()["outbox"]}
    dave, erin = out["dave@x.lan"], out["erin@x.lan"]
    assert (dave["state"], dave["tries"], dave["error"]) == ("waiting", 1, "put off: busy")
    assert dave["triedAt"] and dave["nextAt"] > dave["triedAt"]
    assert (erin["state"], erin["error"], erin["reply"]) == (
        "failed",
        "refused it: no",
        "550 5.1.1 no",
    )
    assert erin["failedAt"] and erin["nextAt"] is None
    assert [w.recipient for w in server.services.mailer.waiting()] == ["dave@x.lan"]
    # Tried again at the next run, and sent.
    smtp.answer = lambda body: {"result": "sent", "reply": "250 ok"}
    assert server.services.mailer.send_waiting(server) == 1
    assert server.services.mailer.waiting() == []


def test_a_try_that_says_every_email_would_meet_the_same_ends_the_run(admin_client, server, smtp):
    """S19.7.3: an answer that says the rest would meet the same (the SMTP server out of reach,
    the daily cap) ends the run: the first email counts a try, the rest wait untried."""
    set_up_smtp(admin_client)
    set_public_url(server)
    _make_users(admin_client, "dave", "erin")
    smtp.answer = lambda body: {
        "result": "try-again",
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
    smtp.answer = lambda body: CourierError("unreachable", "Courier cannot be reached.")
    assert server.services.mailer.send_waiting(server) == 0
    (w,) = server.services.mailer.waiting()
    assert (w.tries, w.error) == (0, None)
    assert admin_client.get("/ui/api/settings/email").json()["courier"] == (
        "Courier cannot be reached"
    )
    # Courier saying it is locked is taken as so at once, for the next check to unlock it.
    from moolakata.courier import manage

    paired_courier(server, lastError=None)
    smtp.answer = lambda body: CourierError("locked", "Courier is locked: the server unlocks it.")
    assert server.services.mailer.send_waiting(server) == 0
    with server.db.read(unscoped="test") as s:
        row = manage.paired(s)
        assert (row.locked, row.lastError) == (True, "locked")
        assert row.lastErrorText == "Courier is locked: the server unlocks it"
    paired_courier(server, lastError=None, locked=True)
    assert admin_client.get("/ui/api/settings/email").json()["courier"] == "Courier is locked"
    calls = len(smtp.calls)
    assert server.services.mailer.send_waiting(server) == 0 and len(smtp.calls) == calls
    paired_courier(server, confirmedAt=None, confirmedById=None)
    v = admin_client.get("/ui/api/settings/email").json()
    assert v["courier"] == "Courier's pairing is not confirmed" and v["sealable"] is False


@pytest.mark.parametrize(
    ("refusal", "state", "words"),
    [
        (CourierError("needs-credential", "The SMTP password is set for a.lan: enter it again "
                      "for smtp.home.lan."), "waiting",
         "The SMTP password is set for a.lan: enter it again for smtp.home.lan."),
        (CourierError("too-large", "The message is larger than 1 MB."), "failed",
         "Courier refused it: The message is larger than 1 MB."),
        # Values its template does not take, or links elsewhere, fail at once (S19.7.3).
        (CourierError("mail-link-elsewhere", "Must be a link at https://a.lan: link is not."),
         "failed", "Courier refused it: Must be a link at https://a.lan: link is not."),
        # Courier paired with another address waits, untried, for its pairing again
        # (S19.7.3.2).
        (CourierError("mail-address-changed", "Must be the address Courier was paired with, "
                      "https://a.lan: pair Courier again to mail links to https://b.lan."),
         "waiting", None),
        (CourierError("mail-template-unknown", "No such email: 'x' is not a template."),
         "failed", "Courier refused it: No such email: 'x' is not a template."),
        (CourierError("failed", "Courier failed on the call: OSError."), "waiting",
         "Courier failed on the call: OSError."),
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
    assert (e["state"], e["error"]) == (state, words)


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
    smtp.answer = lambda body: {"result": "maybe"}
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
            row.error = "its link expired"
        return {"result": "sent", "reply": "250 2.0.0 queued"}

    smtp.answer = meanwhile
    assert server.services.mailer.send_waiting(server) == 0
    (e,) = admin_client.get("/ui/api/settings/email").json()["outbox"]
    assert (e["state"], e["error"], e["reply"]) == ("failed", "its link expired", None)


def test_in_dev_mode_an_email_for_courier_also_prints_its_links(server, monkeypatch, caplog):
    """S17.7: with SMTP set up, dev mode still prints each email's links as it queues it."""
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
    assert [(w.recipient, w.template) for w in mailer.waiting()] == [
        ("dave@x.lan", "reset-password")
    ]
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
        "result": "try-again",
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
                    (a.causeKey, a.about)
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
    assert key == f"courier:cap:{reached:%Y-%m-%d}" and "2 waiting in the outbox" in about
    assert about.startswith("Courier · 200 emails sent in a day")
    # The cap in force is the most emails a day set, lower than Courier's own (S16.2).
    assert save_settings(admin_client, {"mailDailyMost": 50}).status_code == 200
    [(_, about)] = open_caps()
    assert about.startswith("Courier · 50 emails sent in a day")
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
    smtp.answer = lambda body: {"result": "try-again", "reply": None, "why": "did not answer"}
    server.services.mailer.send_waiting(server)
    _make_users(admin_client, "erin")
    smtp.answer = lambda body: {"result": "sent", "reply": "250 ok"}
    later = clock.now() + dt.timedelta(days=8)  # past even an invitation's week
    clock.fix(later)
    try:
        assert server.services.mailer.waiting() == []
        assert server.services.mailer.expire() == 2
        out = {e.recipient: e for e in server.services.mailer.outbox()}
        assert out["dave@x.lan"].state == "failed"
        assert out["dave@x.lan"].error == "not sent before its time ran out: did not answer"
        assert out["erin@x.lan"].error == "not sent before its time ran out"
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
    smtp.answer = lambda body: {"result": "try-again", "reply": None, "why": "did not answer"}
    r = admin_client.post("/ui/api/settings/email/test")
    assert r.status_code == 502 and r.json()["code"] == "smtp-failed"
    assert r.json()["detail"] == "The test email was not sent: did not answer."
    # Courier past its daily cap: not sent, and the cap is marked reached for the alert.
    from moolakata.courier import manage

    cap = "Courier's daily send cap of 200 messages is reached"
    smtp.answer = lambda body: {"result": "try-again", "reply": None, "why": cap, "every": True,
                                "capped": True}  # fmt: skip
    r = admin_client.post("/ui/api/settings/email/test")
    assert (r.status_code, r.json()["detail"]) == (502, f"The test email was not sent: {cap}.")
    with server.db.read(unscoped="test") as s:
        assert manage.paired(s).capReachedAt is not None
    smtp.answer = lambda body: CourierError("locked", "Courier is locked.")
    r = admin_client.post("/ui/api/settings/email/test")
    assert (r.status_code, r.json()["code"]) == (502, "courier-away")
    assert r.json()["detail"] == "Not sent: Courier is locked."
    paired_courier(server, locked=True)
    r = admin_client.post("/ui/api/settings/email/test")
    assert (r.status_code, r.json()["detail"]) == (409, "Not sent: Courier is locked.")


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
    ("value", "code", "words"),
    [
        (0, "setting-too-small", "At least 1."),
        (201, "setting-too-large", "At most 200."),
        (None, "setting-required", "This field is required."),
        ("", "setting-required", "This field is required."),
        ("50", "invalid-setting", "Must be a whole number."),
        (2.5, "invalid-setting", "Must be a whole number."),
    ],
)
def test_most_emails_a_day_can_only_lower_couriers_cap_and_a_blank_is_refused(
    admin_client, value, code, words
):
    """S16.2: from 1 to 200, Courier's own cap; a blank is refused, never read as 200."""
    r = save_settings(admin_client, {"mailDailyMost": value})
    assert r.status_code == 422, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == ("mailDailyMost", code, words)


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


def test_a_written_invitation_stays_a_week_and_the_rest_a_day(server):
    # S16.2: a written email stays as long as its link works.
    import datetime as dt

    from moolakata.mail import Email, expire_written

    with server.db.tx(unscoped="test") as s:
        server.services.mailer.send(
            s, Email("gus@x.lan", "test", {"server": "a"}, keep=dt.timedelta(days=7))
        )
        server.services.mailer.send(s, Email("gus@x.lan", "account-active", ACTIVE))
    now = dt.datetime.now(dt.UTC)
    assert expire_written(server.config, now + dt.timedelta(days=2)) == 1
    assert [(m.kind, m.subject) for m in written(server.config)] == [("Test email", None)]
    assert expire_written(server.config, now + dt.timedelta(days=8)) == 1


def test_a_reset_email_goes_when_its_link_stops_working(client, server):
    # S16.2: a reset link works an hour, so its written email is kept an hour, not a day.
    import datetime as dt

    from moolakata.mail import expire_written

    set_public_url(server)
    make_user(server, "fay")
    assert client.post("/ui/api/password-reset", json={"login": "fay"}).status_code == 204
    assert [m.kind for m in written(server.config)] == ["Password reset"]
    now = dt.datetime.now(dt.UTC)
    assert expire_written(server.config, now + dt.timedelta(minutes=50)) == 0
    assert expire_written(server.config, now + dt.timedelta(minutes=70)) == 1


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
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "email-domain"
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
    assert r.status_code == 409 and r.json()["code"] == "username-taken"


def test_signup_settings_are_off_by_default(server):
    with server.db.read(unscoped="test") as s:
        assert settings.get(s, "signupEnabled") is False


def test_written_emails_are_listed_for_admins_and_expire(admin_client, server, tmp_path):
    """S16.2: with no SMTP host, each email is written to the mail folder; Settings › Email
    lists them, shows one after the password again, and the mail task removes those older
    than their links' life."""
    import datetime as dt

    from conftest import ORIGIN

    from moolakata import mail, settings

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", ORIGIN, SYSTEM)
    make_user(server, "bart")
    r = make(
        admin_client,
        "User",
        displayName="Dave",
        username="dave",
        email="dave@example.com",
        sex="male",
    )
    assert r.status_code == 200, r.text
    listed = admin_client.get("/ui/api/settings/email/written").json()["items"]
    # No Courier to write it: listed by its kind, and opened as its values (S19.7.3.4).
    assert listed and (listed[0]["to"], listed[0]["kind"], listed[0]["subject"]) == (
        "dave@example.com", "Invitation", None
    )  # fmt: skip
    name = listed[0]["name"]
    r = admin_client.get(f"/ui/api/settings/email/written/{name}")
    text = r.json()["text"]
    assert r.status_code == 200 and text.startswith("To: dave@example.com\nEmail: Invitation\n")
    assert re.search(r"^link: https://\S+#\S+$", text, re.M), text
    # Opening one is recorded for the person it is addressed to (S10.2).
    from moolakata.store.entities.core import Activity
    from moolakata.store.entities.users import User

    with server.db.read(unscoped="test") as s:
        dave = s.query(User).filter_by(username="dave").one()
        opened = s.query(Activity).filter_by(kind="email.opened").one()
        assert opened.ownerId == dave.id and opened.forAdmins
    assert admin_client.get("/ui/api/settings/email/written/../x.eml").status_code in (404, 422)
    # An invitation's link works for a week, and its written email stays as long (S16.2).
    week = dt.datetime.now(dt.UTC) + dt.timedelta(days=7, hours=1)
    assert mail.expire_written(server.config, week) == 1
    assert admin_client.get("/ui/api/settings/email/written").json()["items"] == []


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
        "This field is required to sign in with the username.",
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
    assert error.message == (
        "Cannot send: set the server's public URL in Settings › General first. Links in emails "
        "are built from it."
    )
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


def test_the_mail_folder_passes_over_what_it_cant_read(config):
    """S16.2: an .eml that isn't one written (a name not the clock's) or can't be read is left
    out of the list, not shown nor removed; a name `written` never gave reads as nothing."""
    import datetime as dt

    from moolakata import mail

    assert mail.written(config) == []
    assert mail.expire_written(config) == 0, "no folder: nothing to expire"
    folder = config.mail_dir
    folder.mkdir(parents=True)
    (folder / "notes.eml").write_text("To: a@b.lan\n\nhello")
    (folder / "20261017-120000-000000-0000000a.eml").mkdir()  # can't be read
    assert mail.written(config) == []
    assert mail.read_written(config, "notes.eml") is None
    assert mail.read_written(config, "../20261017-120000-000000-0000000b.eml") is None
    assert mail.read_written(config, "20261017-120000-000000-0000000a.eml") is None
    assert mail.read_written(config, "20261017-120000-000000-0000000c.eml") is None  # gone
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=2)
    assert mail.expire_written(config, later) == 1, "the readable one, a day old by its file"
    assert (folder / "20261017-120000-000000-0000000a.eml").is_dir()


def test_an_email_it_cant_read_holds_up_none_listed_after_it(config):
    """S16.2: an .eml that can't be read is passed over and the expiry goes on: those the
    folder lists after it are still removed. The folder's order is the file system's, so it
    is stood in for: what can't be read comes first."""
    import dataclasses
    import datetime as dt
    import pathlib

    from moolakata import mail

    class Listed(pathlib.Path):
        def glob(self, pattern, **kw):
            return iter(sorted(super().glob(pattern, **kw), key=lambda p: not p.is_dir()))

    folder = Listed(config.mail_dir)
    config = dataclasses.replace(config, mail_folder=folder)
    folder.mkdir(parents=True)
    (folder / "20261017-120000-000000-0000000a.eml").mkdir()  # can't be read
    (folder / "notes.eml").write_text("To: a@b.lan\n\nhello")
    assert next(p.name for p in folder.glob("*.eml")).endswith("0000000a.eml")
    later = dt.datetime.now(dt.UTC) + dt.timedelta(days=2)
    assert mail.expire_written(config, later) == 1
    assert not (folder / "notes.eml").exists()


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


def test_values_courier_would_refuse_are_a_fault_where_the_email_is_made(
    admin_client, server, smtp
):
    """S19.7.3.4: the tests hold every email the server makes to Courier's own check: a
    template it does not have, a missing value or a link at another address is a fault in the
    server's own code, raised where the email is made, never an email that fails later."""
    from moolakata.mail import Email

    set_up_smtp(admin_client)
    set_public_url(server)
    t = courier_words.templates()  # Courier's own check, as the tests hold every email to it
    for email, code in (
        (Email("dave@x.lan", "a-letter-of-its-own", {}), "mail-template-unknown"),
        (Email("dave@x.lan", "account-active", {"name": "Dave"}), "mail-value-missing"),
        (Email("dave@x.lan", "account-active", {**ACTIVE, "more": "x"}), "mail-value-extra"),
        (
            Email(
                "dave@x.lan",
                "reset-password",
                {"name": "D", "username": "d", "link": "https://evil.lan/ui/r#t", "hours": 1},
            ),
            "mail-link-elsewhere",
        ),
    ):
        with pytest.raises(t.Invalid) as e, server.db.tx(unscoped="test") as s:
            server.services.mailer.send(s, email)
        assert e.value.code == code
    assert server.services.mailer.outbox() == []


def test_security_none_refuses_a_sign_in_at_save(admin_client, server):
    """S16.2: a password never goes to the mail server unencrypted, so None is for a relay that
    needs no sign-in: a username or a password with it is refused at the key saved."""
    set_up_smtp(admin_client)
    r = save_settings(admin_client, {"smtpSecurity": "none", "smtpPort": 25})
    assert r.status_code == 422, r.text
    (e,) = r.json()["errors"]
    assert (e["field"], e["code"]) == ("smtpSecurity", "sign-in-needs-tls")
    assert e["message"] == "Must be STARTTLS or TLS to sign in."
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


def _write_eml(folder, name, to=None, subject=None, body="Hello.\n"):
    """An email in the mail folder as the server writes one (default policy, its bytes)."""
    from email.message import EmailMessage

    msg = EmailMessage()
    if to is not None:
        msg["To"] = to
    if subject is not None:
        msg["Subject"] = subject
    msg.set_content(body)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(bytes(msg))


def test_written_emails_are_listed_newest_first_at_their_utc_time_with_headers_decoded(config):
    """S16.2: Settings › Email lists the written emails (who for, subject, when), newest first;
    the time is the UTC instant in the file's name, and a subject or name outside ASCII, which
    the file holds encoded, is listed as it was written."""
    import datetime as dt

    from moolakata import mail

    older, newer = "20261017-120000-000001-0000000a.eml", "20261018-093000-250000-0000000b.eml"
    _write_eml(config.mail_dir, older, "dave@x.lan", "MoolaKata · Reset your password")
    _write_eml(config.mail_dir, newer, "Zoë Shaw <zoe@x.lan>", "Join the Müllers on MoolaKata")
    assert mail.written(config) == [
        mail.Written(
            newer,
            "Zoë Shaw <zoe@x.lan>",
            "Join the Müllers on MoolaKata",
            None,
            dt.datetime(2026, 10, 18, 9, 30, 0, 250000, tzinfo=dt.UTC),
        ),
        mail.Written(
            older,
            "dave@x.lan",
            "MoolaKata · Reset your password",
            None,
            dt.datetime(2026, 10, 17, 12, 0, 0, 1, tzinfo=dt.UTC),
        ),
    ]


def test_an_unreadable_file_is_passed_over_and_the_emails_after_it_still_listed(config):
    """S16.2: a file that isn't a written email, listed before the rest (its name sorts last),
    is left out and the emails after it are still listed."""
    from moolakata import mail

    good = "20261017-120000-000000-0000000a.eml"
    _write_eml(config.mail_dir, good, "dave@x.lan", "Hello")
    (config.mail_dir / "notes.eml").write_text("To: a@b.lan\n\nhello")
    assert [w.name for w in mail.written(config)] == [good]


def test_a_written_email_with_no_recipient_or_subject_lists_them_blank(config):
    """S16.2: the list shows who an email is for and its subject; a file with neither shows
    both blank, never made-up text."""
    from moolakata import mail

    name = "20261017-120000-000000-0000000a.eml"
    _write_eml(config.mail_dir, name)
    (listed,) = mail.written(config)
    assert (listed.to, listed.subject) == ("", "")


def test_an_opened_email_reads_as_its_recipient_subject_and_text(config):
    """S16.2: Open shows a written email, links and all: its recipient, subject and text."""
    from moolakata import mail

    name = "20261017-120000-000000-0000000a.eml"
    body = "Open https://money.home.lan/reset#tok to choose a new password.\n"
    _write_eml(config.mail_dir, name, "dave@x.lan", "MoolaKata · Reset your password", body)
    assert mail.read_written(config, name) == (
        f"To: dave@x.lan\nSubject: MoolaKata · Reset your password\n\n{body}"
    )


def _sent_and_written(config, *emails):
    """What `Mailer.send` writes to the mail folder (no SMTP host), oldest first: each email's
    kind, recipient and values, for Courier to write (S19.7.3.4)."""
    import json

    from moolakata.mail import Mailer

    mailer = Mailer(config)
    for e in emails:
        mailer.send(None, e)
    return [json.loads(p.read_text()) for p in sorted(config.mail_dir.glob("*.json"))]


def _written_by_courier(server, monkeypatch, *emails):
    """Emails sent with no SMTP host and written by a paired Courier, stood in for by its own
    templates (S19.7.3.4), as the mail task leaves them: .eml files, oldest first, parsed."""
    import email
    import email.policy
    from email.message import EmailMessage

    from moolakata.courier import mail as courier_mail

    calls = []

    def render(srv, where, email_id, address, template, values):
        calls.append((email_id, address, template))
        made = courier_words.templates().render(template, values)
        return courier_mail.Rendered(made.subject, made.text, made.html)

    monkeypatch.setattr(courier_mail, "render", render)
    paired_courier(server)
    with server.db.tx(unscoped="test") as s:
        for e in emails:
            server.services.mailer.send(s, e)
    assert server.services.mailer.write_waiting(server) == len(emails)
    assert [c[2] for c in calls] == [e.template for e in emails]
    folder = server.config.mail_dir
    assert list(folder.glob("*.json")) == [], "each written in its place"
    return [
        email.message_from_bytes(p.read_bytes(), _class=EmailMessage, policy=email.policy.default)
        for p in sorted(folder.glob("*.eml"))
    ]


def test_an_email_is_from_the_households_moolakata_dated_now_in_utc_with_an_id_of_its_own(
    server, monkeypatch
):
    """S16.2: an email is a whole message (RFC 5322 §3.6): from the household's MoolaKata, as
    the sender is with no from address set; its Date the instant it was made, in UTC; and a
    Message-ID of its own on MoolaKata's own domain, never naming the server's host."""
    import datetime as dt
    from email.utils import parsedate_to_datetime

    from moolakata.mail import Email

    with server.db.tx(unscoped="test") as s:
        settings.put(s, "householdName", "The Shaws", SYSTEM)
    before = dt.datetime.now(dt.UTC).replace(microsecond=0)
    msgs = _written_by_courier(
        server,
        monkeypatch,
        Email("dave@x.lan", "account-active", ACTIVE),
        Email("erin@x.lan", "account-active", ACTIVE),
    )
    after = dt.datetime.now(dt.UTC)
    assert [str(m["Subject"]) for m in msgs] == ["MoolaKata · Your account is active again"] * 2
    assert [str(m["X-MoolaKata-Kind"]) for m in msgs] == ["account-active"] * 2
    listed = written(server.config)
    assert [(w.subject, w.kind) for w in listed] == [
        ("MoolaKata · Your account is active again", "Account active again")
    ] * 2
    opened = read_written(server.config, listed[0].name)
    assert opened.startswith(f"To: {listed[0].to}\nSubject: MoolaKata · Your account is active")
    # As written: the household rides in a comment, which a parsed address leaves out; a
    # header's name is the same in any case (RFC 5322 §1.2.2).
    raw = [p.read_text() for p in sorted(server.config.mail_dir.glob("*.eml"))]
    sender = re.compile(r"^(?i:from): MoolaKata \(The Shaws\) <moolakata@localhost>$", re.MULTILINE)
    assert all(sender.search(r) for r in raw), raw
    for m in msgs:
        date = parsedate_to_datetime(str(m["Date"]))
        assert date.utcoffset() == dt.timedelta(0), "a zone of its own, UTC"
        assert before <= date <= after
    ids = [str(m["Message-ID"]) for m in msgs]
    assert len(set(ids)) == 2, "each its own"
    # A domain name is the same in any case (RFC 1035 §2.3.3), so it is compared without.
    assert all(re.fullmatch(r"<[^<>@]+@moolakata\.local>", i, re.IGNORECASE) for i in ids), ids


def test_a_value_is_one_line_with_each_control_character_read_as_a_space(stored, config):
    """A header can't hold a line break: a value quoting a name with a control character in
    it (a NUL, a bell, a DEL, a line break) has each read as a space, the spaces run together,
    in the subject and the text alike (S19.7.3)."""
    import dataclasses

    from moolakata.mail import Email

    by = "Ada\x00the\x07Shaw\x7f of\r\nHome\x1b "
    values = {"name": "Dave", "by": by, "household": "Home", "username": "dave",
              "link": f"https://localhost:{config.port}/ui/welcome#t", "days": 7}  # fmt: skip
    dev = dataclasses.replace(config, dev=True)
    (kept,) = _sent_and_written(dev, Email("dave@x.lan", "invitation", values))
    assert kept["values"]["by"] == "Ada the Shaw of Home"
    made = courier_words.templates().render("invitation", kept["values"])
    assert made.subject == "MoolaKata · Ada the Shaw of Home invited you"
    assert [(w.kind, w.to) for w in written(dev)] == [("Invitation", "dave@x.lan")]


def test_written_emails_are_removed_from_the_instant_their_links_expire_and_counted(stored, config):
    """S16.2: a written email is removed once its link has expired, from that instant on;
    each one removed is counted."""
    import datetime as dt

    from moolakata import clock
    from moolakata.mail import Email, expire_written

    hour = dt.timedelta(hours=1)
    t0 = dt.datetime(2026, 10, 17, 12, 0, tzinfo=dt.UTC)
    clock.fix(t0)
    try:
        _sent_and_written(
            config,
            Email("dave@x.lan", "account-active", ACTIVE, keep=hour),
            Email("erin@x.lan", "account-active", ACTIVE, keep=hour),
            Email("fay@x.lan", "account-active", ACTIVE),
        )
    finally:
        clock.fix(None)
    assert expire_written(config, t0 + hour - dt.timedelta(microseconds=1)) == 0
    assert expire_written(config, t0 + hour) == 2
    assert [w.to for w in written(config)] == ["fay@x.lan"]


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


def test_a_written_email_is_the_servers_alone_in_a_folder_made_where_configured(stored, config):
    """The mail folder holds working links in the clear (S15.1.7): made where it is configured,
    with any folder above it, mode 0700, and each email in it 0600, set when written whatever
    the process's umask (as receipts and links are, S14.2)."""
    import dataclasses
    import os
    import stat

    from moolakata.mail import Email

    folder = config.data_dir.parent / "elsewhere" / "mail"
    config = dataclasses.replace(config, mail_folder=folder)
    old = os.umask(0o022)
    try:
        _sent_and_written(config, Email("dave@x.lan", "account-active", ACTIVE))
    finally:
        os.umask(old)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    (path,) = folder.iterdir()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_with_the_clock_fixed_emails_are_named_by_it_in_the_order_written(stored, config):
    """The generated mockup (S12.9) is built on a fixed clock and comes out the same every
    time: emails written in its one instant are told apart by a count, in the order written."""
    import datetime as dt

    from moolakata import clock
    from moolakata.mail import Email

    clock.fix(dt.datetime(2026, 10, 17, 12, 0, 0, 5, tzinfo=dt.UTC))
    try:
        _sent_and_written(
            config,
            *(Email(f"{n}@x.lan", "account-active", ACTIVE) for n in ("dave", "erin", "fay")),
        )
    finally:
        clock.fix(None)
    names = sorted(p.name for p in config.mail_dir.glob("*.json"))
    assert all(n.startswith("20261017-120000-000005-") for n in names), names
    counts = [int(n.removesuffix(".json").rsplit("-", 1)[1], 16) for n in names]
    assert counts == [counts[0], counts[0] + 1, counts[0] + 2], names


def test_emails_two_servers_write_in_one_instant_are_both_kept(stored, config, monkeypatch):
    """A running server's emails are told apart by a random suffix, never a count that starts
    over with each process: two written in the same microsecond by two processes (each with
    its own count) are two files, neither refused for the other's name."""
    import datetime as dt
    import itertools

    from moolakata import clock, mail
    from moolakata.mail import Email

    at = dt.datetime(2026, 10, 17, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "now", lambda: at)  # one instant, the clock running
    for who in ("dave", "erin"):
        monkeypatch.setattr(mail, "_counter", itertools.count(1))  # each process's own
        _sent_and_written(config, Email(f"{who}@x.lan", "account-active", ACTIVE))
    assert sorted(w.to for w in written(config)) == ["dave@x.lan", "erin@x.lan"]


def test_in_dev_mode_a_written_email_also_prints_its_links(stored, config, caplog):
    """S17.7: in dev mode emails are written to the mail folder, for its paired Courier to
    write in its template's words (S19.7.3.4), and their links printed, nothing else of them."""
    import dataclasses
    import logging

    from moolakata.mail import Email

    config = dataclasses.replace(config, dev=True, port=8443)
    url = "https://localhost:8443/ui/reset#tok1"
    values = {"name": "Dave", "username": "dave", "link": url, "hours": 1}
    with caplog.at_level(logging.INFO, logger="moolakata.mail"):
        (kept,) = _sent_and_written(config, Email("dave@x.lan", "reset-password", values))
    assert kept["values"]["link"] == url, "written as well"
    (line,) = [r.getMessage() for r in caplog.records if r.name == "moolakata.mail"]
    assert line == f"dev mail to dave@x.lan: Password reset {url}", line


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
            error="550 no such user",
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
            error="550",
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

        assert s.get(QueuedEmail, a).templateValues is None and s.get(QueuedEmail, d) is None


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
        {"result": "refused", "reply": "550 5.1.1 no such user", "why": "refused it: no such user"}
        if body["message"]["to"] == "b@x.lan"
        else {"result": "sent", "reply": "250 ok"}
    )
    clock.fix(now)
    try:
        assert server.services.mailer.send_waiting(server) == 2
    finally:
        clock.fix(None)
    assert fake.sent == ["a@x.lan", "b@x.lan", "c@x.lan"]
    rows = {r.id: r for r in _queued(server)}
    assert (rows[b].templateValues, rows[b].state, rows[b].failedAt) == (None, "failed", now)
    assert (rows[b].error, rows[b].reply) == ("refused it: no such user", "550 5.1.1 no such user")
    assert [r.state for r in rows.values()].count("sent") == 2


def test_the_mail_folder_waits_for_courier_and_keeps_an_email_it_refuses_as_its_values(
    server, monkeypatch
):
    """S19.7.3.4: with no SMTP host, the mail task has Courier write the mail folder's emails;
    Courier away ends the run, the rest waiting for the next; one it refuses stays its values,
    not asked again; and with a host set, or no Courier, nothing is asked."""
    import json

    from moolakata.courier import mail as courier_mail
    from moolakata.courier.client import CourierError
    from moolakata.mail import Email

    mailer = server.services.mailer
    with server.db.tx(unscoped="test") as s:
        for who in ("dave", "erin", "fay"):
            mailer.send(s, Email(f"{who}@x.lan", "account-active", ACTIVE))
    assert mailer.write_waiting(server) == 0, "no Courier: they wait, as their values"
    paired_courier(server)
    asked = []

    def render(srv, where, email_id, address, template, values):
        asked.append(email_id)
        if email_id == min(p.stem for p in server.config.mail_dir.glob("*.json")):
            raise CourierError("mail-value-invalid", "Must be text: by is not.")
        raise courier_mail.Away("locked", "Courier is locked")

    monkeypatch.setattr(courier_mail, "render", render)
    assert mailer.write_waiting(server) == 0
    assert len(asked) == 2, "the first refused, the second met Courier away: the run ends"
    folder = server.config.mail_dir
    first, *rest = sorted(folder.glob("*.json"))
    assert json.loads(first.read_text())["refused"] == "mail-value-invalid" and len(rest) == 2
    assert "\nEmail: Account active again\n\nname: Gus\n" in read_written(server.config, first.name)
    asked.clear()
    assert mailer.write_waiting(server) == 0 and len(asked) == 1, "the refused one not again"
    assert asked[0] != first.stem
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "smtpHost", HOST, SYSTEM)
    asked.clear()
    assert mailer.write_waiting(server) == 0 and asked == [], "a host set: the outbox's"


def test_couriers_written_email_is_taken_only_whole(server, monkeypatch):
    """S19.7.3.4: Courier's answer with the email it wrote is checked before the server keeps
    it: its id, the result, three parts of text, a subject on one line, at most 1 MB."""
    from moolakata.courier import client
    from moolakata.courier import mail as courier_mail

    sent = []
    good = {"id": "Email_1", "result": "rendered", "subject": "S", "text": "t", "html": "<p>h</p>"}

    def call(srv, where, name, body):
        sent.append((name, body))
        return answer, None

    monkeypatch.setattr(courier_mail, "call", call)
    where = client.Peer("https://courier:37376", bytes(32), "ab" * 32)
    answer = good
    made = courier_mail.render(server, where, "Email_1", "https://a.lan", "test", {"server": "x"})
    assert made == courier_mail.Rendered("S", "t", "<p>h</p>")
    message = {"template": "test", "values": {"server": "x"}}
    assert sent[0] == (
        "mail", {"id": "Email_1", "host": None, "address": "https://a.lan", "message": message}
    )  # fmt: skip
    for bad in ({**good, "id": "Email_2"}, {**good, "result": "sent"}, {**good, "html": None},
                {**good, "subject": "two\nlines"},
                {**good, "text": "x" * (courier_mail.RENDERED_MOST + 1)}):  # fmt: skip
        answer = bad
        with pytest.raises(courier_mail.Away) as e:
            courier_mail.render(server, where, "Email_1", None, "test", {"server": "x"})
        assert e.value.code == "answer-invalid"

    def refused(srv, where, name, body):
        raise CourierError(answer, "said so")

    monkeypatch.setattr(courier_mail, "call", refused)
    answer = "locked"
    with pytest.raises(courier_mail.Away):
        courier_mail.render(server, where, "Email_1", None, "test", {"server": "x"})
    answer = "mail-template-unknown"
    with pytest.raises(CourierError):
        courier_mail.render(server, where, "Email_1", None, "test", {"server": "x"})
