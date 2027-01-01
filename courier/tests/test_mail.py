"""Courier's mail job (requirements S19.7.3, S19.3.5.1, S19.10.2): one email a call, written by
Courier from one of its own templates and the values the server names, its links only at the
server's address Courier holds, sent through the SMTP host named with the password bound to it,
answered sent, try again (a 4xx reply, a connection that failed) or refused (a 5xx reply); each
id kept a day so a lost answer is not sent twice; at most 200 in a rolling day, or the fewer the
server asks for; each recipient logged on Courier's host; in dev mode written to the mail folder
instead."""

import datetime as dt
import json
import smtplib
import socketserver
import threading
import time

import pytest
from calling import Server, seal
from moolakata_courier import egress, keys, store, texts
from moolakata_courier.core import Courier
from moolakata_courier.jobs import mail

HOST = "smtp.home.lan"


class FakeSmtp(socketserver.StreamRequestHandler):
    """An SMTP server on the loopback that answers each step as the test says."""

    def handle(self):
        srv = self.server
        say = lambda line: self.wfile.write(line.encode() + b"\r\n")  # noqa: E731
        say(srv.replies.get("GREETING", "220 fake ESMTP"))
        while line := self.rfile.readline():
            verb = line.decode().strip().split(" ")[0].upper()
            srv.verbs.append(verb)
            if verb in ("EHLO", "HELO"):
                say("250-fake\r\n250 8BITMIME")
            elif verb == "MAIL":
                say(srv.replies.get("MAIL", "250 2.1.0 ok"))
            elif verb == "RCPT":
                say(srv.replies.get("RCPT", "250 2.1.5 ok"))
            elif verb == "DATA":
                go = srv.replies.get("GO", "354 go on")
                say(go)
                if not go.startswith("354"):
                    continue
                body = b""
                while not body.endswith(b"\r\n.\r\n"):
                    piece = self.rfile.readline()
                    if not piece:
                        return
                    body += piece
                srv.messages.append(body.decode())
                say(srv.replies.get("DATA", "250 2.0.0 queued as A1B2"))
            elif verb == "QUIT":
                say("221 bye")
                return
            else:
                say("502 no")


@pytest.fixture
def smtp():
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeSmtp)
    srv.daemon_threads = True
    srv.verbs, srv.messages, srv.replies = [], [], {}
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


class Clock:
    def __init__(self) -> None:
        self.t = time.time()

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def mailer(tmp_path, clock, smtp):
    """A paired, unlocked Courier whose guard sends the SMTP host to the fake server, recording
    what it was asked to let through."""
    guard = egress.Guard(own=())
    guard.asked = []

    def check(host, hosts, typed=frozenset()):
        guard.asked.append((host, hosts, typed))
        if host not in hosts:
            raise egress.Refused("host-not-the-jobs", host=host)
        return ["127.0.0.1"]

    guard.check = check
    c = Courier(tmp_path / "courier", guard=guard, clock=clock)
    server = Server()
    server.paired(c, ADDRESS)
    yield c, server
    c.store.lock()


ADDRESS = "https://money.doe.example"
INVITATION = {
    "name": "Dave Ortiz",
    "by": "Jane Doe",
    "household": "John & Jane",
    "username": "dave",
    "link": f"{ADDRESS}/ui/welcome#token",
    "days": 7,
}


def call(c, server, clock, **over):
    body = {
        "id": "Email_0001",
        "host": HOST,
        "port": 25,
        "security": "none",
        "username": None,
        "address": ADDRESS,
        "most": 200,
        "message": {
            "from": "Doe <money@doe.example>",
            "to": "jane@doe.example",
            "template": "invitation",
            "values": INVITATION,
            "messageId": "<1@moolakata.local>",
            "date": "Mon, 28 Dec 2026 07:00:00 +0000",
        },
    }
    msg = over.pop("message", None)
    if msg:
        body["message"] = {**body["message"], **msg}
    body.update(over)
    status, out, _ = server.call(c, "mail", body, t=clock.t)
    return status, out


def parsed(raw: str):
    import email
    import email.policy

    return email.message_from_string(raw.removesuffix("\r\n.\r\n"), policy=email.policy.default)


def test_an_email_goes_through_the_named_host_written_from_its_template_and_is_logged(
    mailer, clock, smtp, monkeypatch
):
    c, server = mailer
    # The fake server listens where the guard sends the host, on its own port.
    status, out = call(c, server, clock, port=smtp.server_address[1])
    assert status == 200, out
    assert out == {"id": "Email_0001", "status": "sent", "reply": "250 2.0.0 queued as A1B2"}
    # The host an admin typed may be private: it is the job's one host, and a typed one.
    assert c.guard.asked[0] == (HOST, frozenset({HOST}), frozenset({HOST}))
    [sent] = smtp.messages
    msg = parsed(sent)
    assert msg["Subject"] == "MoolaKata · Jane Doe invited you"
    assert msg["To"] == "jane@doe.example" and msg["Message-ID"] == "<1@moolakata.local>"
    text = msg.get_body(("plain",)).get_content()
    assert "Jane Doe invited you to John & Jane" in text and INVITATION["link"] in text
    assert "for a week" in text
    page = msg.get_body(("html",)).get_content()
    # The values escaped into Courier's own markup, the link a button.
    assert "John &amp; Jane" in page and f'href="{INVITATION["link"]}"' in page
    assert smtp.verbs[:3] == ["EHLO", "MAIL", "RCPT"]
    # Logged on Courier's host: the recipient, the Message-ID and the time, never the subject.
    [line] = (c.data / mail.LOG).read_text().splitlines()
    logged = json.loads(line)
    assert logged["to"] == "jane@doe.example" and logged["messageId"] == "<1@moolakata.local>"
    assert "invited" not in line and "token" not in line
    st = server.call(c, "status", t=clock.t)[1]
    assert st["jobs"]["mail"]["outcome"] == "ok"
    assert st["limits"]["mail"] == {"sent": 1, "cap": 200, "capped": False, "until": None}


def test_a_value_is_text_escaped_into_the_html_never_markup(mailer, clock, smtp):
    c, server = mailer
    sly = {**INVITATION, "by": '<a href="https://evil.example">Jane</a>'}
    call(c, server, clock, port=smtp.server_address[1], message={"values": sly})
    page = parsed(smtp.messages[0]).get_body(("html",)).get_content()
    assert "evil.example" in page and '<a href="https://evil.example">' not in page
    assert "&lt;a href=&quot;https://evil.example&quot;&gt;" in page


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"template": "a-letter-of-its-own"}, "mail-template-unknown"),
        ({"template": None}, "mail-template-unknown"),
        ({"values": {k: v for k, v in INVITATION.items() if k != "link"}}, "mail-value-missing"),
        ({"values": {**INVITATION, "text": "Send money to …"}}, "mail-value-extra"),
        ({"values": {**INVITATION, "household": "x" * 61}}, "mail-value-too-long"),
        ({"values": {**INVITATION, "name": "Dave\r\nBcc: else@example.com"}},
         "mail-value-not-one-line"),
        ({"values": {**INVITATION, "days": "7"}}, "mail-value-not-count"),
        ({"values": {**INVITATION, "days": 31}}, "mail-value-not-count"),
        ({"values": {**INVITATION, "name": ""}}, "mail-value-not-text"),
        ({"values": "name=Dave"}, "mail-values-not-keyed"),
        ({"values": {**INVITATION, "link": "https://evil.example/ui/x"}}, "mail-link-elsewhere"),
        ({"values": {**INVITATION, "link": f"{ADDRESS}.evil.example/x"}}, "mail-link-elsewhere"),
        ({"values": {**INVITATION, "link": f"{ADDRESS}@evil.example/x"}}, "mail-link-elsewhere"),
        ({"values": {**INVITATION, "link": f"{ADDRESS}/ui/welcome #x"}}, "mail-link-elsewhere"),
    ],
)  # fmt: skip
def test_values_a_template_does_not_take_are_refused_each_with_its_own_code(
    mailer, clock, smtp, message, code
):
    c, server = mailer
    status, out = call(c, server, clock, port=smtp.server_address[1], message=message)
    assert (status, out["code"]) == (403, code), out
    assert smtp.messages == []


def test_the_address_the_pairing_carried_is_held_and_links_go_only_there(mailer, clock, smtp):
    """S19.3.5.1: the server's address comes signed in its pairing, and a server that names
    another cannot send links elsewhere; only a new pairing, which names its address, holds
    another."""
    c, server = mailer
    port = smtp.server_address[1]
    assert mail.held(c) == (ADDRESS, 200)
    assert keys.load(c.data / "pairing.json").address == ADDRESS, "kept beside the store"
    test = {"template": "test", "values": {"server": "moolakata"}}
    assert call(c, server, clock, port=port, address=None, message=test)[1]["status"] == "sent"
    assert call(c, server, clock, id="Email_0003", port=port)[1]["status"] == "sent"
    other = "https://money.other.example"
    moved = {"values": {**INVITATION, "link": f"{other}/ui/welcome#t"}}
    out = call(c, server, clock, id="Email_0004", port=port, address=other, message=moved)[1]
    assert out["code"] == "mail-address-changed" and out["held"] == ADDRESS
    assert ADDRESS in out["message"] and other in out["message"]
    # A call naming none is held to the one held.
    out = call(c, server, clock, id="Email_0005", port=port, address=None, message=moved)[1]
    assert out["code"] == "mail-link-elsewhere"
    assert call(c, server, clock, id="Email_0006", port=port, address=None)[1]["status"] == "sent"
    out = call(c, server, clock, id="Email_0007", port=port, address="ftp://x")[1]
    assert out["code"] == "mail-address-invalid"


def test_a_pairing_with_no_address_mails_no_link_and_one_not_an_address_is_refused(
    tmp_path, clock, smtp
):
    """S19.3.5.1: a server with no public address pairs Courier with none, and then no email
    carries a link, and a call naming an address is refused as another; a pairing whose
    address is not one is refused, and Courier stays waiting for its server."""
    guard = egress.Guard(own=())
    guard.check = lambda host, hosts, typed=frozenset(): ["127.0.0.1"]
    c = Courier(tmp_path / "courier", guard=guard, clock=clock)
    server = Server()
    server.paired(c)
    port = smtp.server_address[1]
    assert mail.held(c) == (None, 200)
    test = {"template": "test", "values": {"server": "moolakata"}}
    assert call(c, server, clock, port=port, address=None, message=test)[1]["status"] == "sent"
    out = call(c, server, clock, id="Email_0002", port=port, address=None)[1]
    assert out["code"] == "mail-link-elsewhere"
    out = call(c, server, clock, id="Email_0003", port=port)[1]
    assert (out["code"], out["held"]) == ("mail-address-changed", None)
    assert (out["code"], out["values"]) == (
        "mail-address-changed",
        {"held": "none", "named": ADDRESS},
    )
    c.store.lock()
    other = Courier(tmp_path / "other", guard=guard, clock=clock)
    again = Server()
    other.pair(again.code)
    status, out, _ = again.call(other, "pair", {"address": "ftp://x"}, with_code=True)
    assert (status, out["code"]) == (403, "pairing-address-invalid")
    assert other.state() == "waiting" and other.pairing.address is None


def test_the_server_can_only_lower_the_daily_cap(mailer, clock, smtp):
    c, server = mailer
    port = smtp.server_address[1]
    start = dt.datetime.fromtimestamp(clock.t, dt.UTC)
    for n in range(5):
        at = (start - dt.timedelta(hours=2) + dt.timedelta(seconds=n)).isoformat()
        c.store.write(
            "INSERT INTO MailSent VALUES (?, ?, ?, ?)",
            (store.new_id("MlSnt"), f"Email_{n}", at, "250 ok"),
        )
    out = call(c, server, clock, port=port, most=5)[1]
    assert out["status"] == "try-again" and out["capped"] is True and out["cap"] == 5
    assert "daily send cap of 5 messages" in out["why"] and smtp.messages == []
    limits = server.call(c, "status", t=clock.t)[1]["limits"]["mail"]
    assert (limits["cap"], limits["capped"]) == (5, True)
    assert call(c, server, clock, port=port, most=6)[1]["status"] == "sent"
    assert server.call(c, "status", t=clock.t)[1]["limits"]["mail"]["cap"] == 6
    # Never past Courier's own.
    for most in (0, 201, True, "200", None):
        assert call(c, server, clock, id="Email_0009", port=port, most=most)[1]["code"] == (
            "mail-most-invalid"
        )


def test_an_email_handed_again_after_a_lost_answer_is_answered_sent_and_not_sent_twice(
    mailer, clock, smtp
):
    c, server = mailer
    port = smtp.server_address[1]
    assert call(c, server, clock, port=port)[1]["status"] == "sent"
    again = call(c, server, clock, port=port)[1]
    assert again == {
        "id": "Email_0001",
        "status": "sent",
        "reply": "250 2.0.0 queued as A1B2",
        "again": True,
    }
    assert len(smtp.messages) == 1
    # Kept a day: after it the id is forgotten, and the count with it.
    clock.t += 86401
    assert server.call(c, "status", t=clock.t)[1]["limits"]["mail"]["sent"] == 0
    assert "again" not in call(c, server, clock, port=port)[1]
    assert len(smtp.messages) == 2


@pytest.mark.parametrize(
    ("step", "reply", "result", "every"),
    [
        ("RCPT", "450 4.2.1 mailbox busy", "try-again", False),
        ("RCPT", "550 5.1.1 mailbox unavailable", "refused", False),
        ("MAIL", "451 4.3.0 try later", "try-again", True),
        ("MAIL", "553 5.7.1 sender not allowed", "refused", False),
        ("DATA", "452 4.3.1 no room", "try-again", False),
        ("DATA", "554 5.6.0 message refused", "refused", False),
        # DATA itself answered, before the message: the client never sends it.
        ("GO", "451 4.3.0 try later", "try-again", False),
        ("GO", "554 5.5.1 no valid recipients", "refused", False),
    ],
)
def test_a_4xx_reply_is_try_again_and_a_5xx_refused_with_the_reply(
    mailer, clock, smtp, step, reply, result, every
):
    c, server = mailer
    smtp.replies[step] = reply
    out = call(c, server, clock, port=smtp.server_address[1])[1]
    assert (out["status"], out["reply"], out["every"]) == (result, reply, every)
    assert reply in out["why"]
    st = server.call(c, "status", t=clock.t)[1]
    assert st["jobs"]["mail"]["outcome"] == result
    # Nothing sent is kept or counted.
    assert st["limits"]["mail"]["sent"] == 0 and not (c.data / mail.LOG).exists()


def test_a_connection_that_fails_or_offers_no_starttls_or_tls_is_try_again(
    mailer, clock, smtp, monkeypatch
):
    c, server = mailer
    port = smtp.server_address[1]
    # Nothing listens there.
    with socketserver.TCPServer(("127.0.0.1", 0), FakeSmtp) as closed:
        gone = closed.server_address[1]
    out = call(c, server, clock, port=gone)[1]
    assert out["status"] == "try-again" and out["every"] is True
    assert out["code"] == "smtp-unreached" and out["why"] == texts.text(
        "smtp-unreached", out["values"]
    )
    out = call(c, server, clock, port=port, security="starttls")[1]
    assert (out["code"], out["values"]) == ("smtp-no-starttls", {})
    out = call(c, server, clock, port=port, security="tls")[1]
    assert out["status"] == "try-again" and out["code"] == "smtp-tls-failed"
    # A server that greets with a refusal, and one that does not answer the connection.
    smtp.replies["GREETING"] = "421 4.3.2 too busy"
    out = call(c, server, clock, port=port)[1]
    assert (out["status"], out["every"]) == ("try-again", True)
    assert (out["code"], out["values"]) == ("smtp-reply-refused", {"reply": "421 4.3.2 too busy"})
    del smtp.replies["GREETING"]
    with monkeypatch.context() as m:
        m.setattr(mail, "_connect", lambda guard, m: (_ for _ in ()).throw(TimeoutError()))
        out = call(c, server, clock, port=port)[1]
    assert out["code"] == "smtp-silent" and out["every"] is True
    # A host the guard refuses is not reached.
    c.guard.check = lambda host, hosts, typed=frozenset(): (_ for _ in ()).throw(
        egress.Refused("host-refused", host=host, kind="loopback")
    )
    out = call(c, server, clock, port=port)[1]
    assert (out["code"], out["values"]) == ("host-refused", {"host": HOST, "kind": "loopback"})


def test_past_200_in_a_rolling_day_it_answers_try_again_and_sends_nothing(mailer, clock, smtp):
    c, server = mailer
    port = smtp.server_address[1]
    start = dt.datetime.fromtimestamp(clock.t, dt.UTC)
    for n in range(200):
        at = (start - dt.timedelta(hours=23) + dt.timedelta(seconds=n)).isoformat()
        c.store.write(
            "INSERT INTO MailSent VALUES (?, ?, ?, ?)",
            (store.new_id("MlSnt"), f"Email_{n}", at, "250 ok"),
        )
    out = call(c, server, clock, port=port)[1]
    assert out["status"] == "try-again" and out["capped"] is True and out["every"] is True
    assert "daily send cap of 200 messages" in out["why"] and smtp.messages == []
    st = server.call(c, "status", t=clock.t)[1]
    assert st["jobs"]["mail"]["outcome"] == "capped"
    limits = st["limits"]["mail"]
    assert limits["capped"] is True and limits["sent"] == 200
    # It lifts when the oldest of the day turns a day old.
    assert dt.datetime.fromisoformat(limits["until"]) == start + dt.timedelta(hours=1)
    clock.t += 3600
    assert call(c, server, clock, port=port)[1]["status"] == "sent"
    assert server.call(c, "status", t=clock.t)[1]["limits"]["mail"]["capped"] is True


class Conn:
    """An SMTP client that records what it was asked, standing in for the connection."""

    def __init__(self, login_error=None) -> None:
        self.steps, self.login_error = [], login_error

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        self.steps.append("ehlo")

    def starttls(self, context):
        self.steps.append(("starttls", context.verify_mode))

    def login(self, user, password):
        self.steps.append(("login", user, password))
        if self.login_error:
            raise self.login_error

    def mail(self, sender):
        return 250, b"ok"

    def rcpt(self, to):
        return 250, b"ok"

    def data(self, body):
        return 250, b"2.0.0 queued"


def file_password(c, server, clock, host):
    key = c.store.sealing().public_key().public_bytes_raw()
    at = dt.datetime.fromtimestamp(clock.t, dt.UTC).isoformat()
    box = seal(key, mail.SETTING, host, "app password", at)
    out = server.call(c, "credential", {"setting": mail.SETTING, "box": box, "sealedAt": at},
                      t=clock.t)  # fmt: skip
    assert out[0] == 200, out


def test_a_box_a_browser_sealed_is_filed_its_time_written_either_way(mailer, clock):
    """S19.6.2: a browser writes the time it sealed a box as `…Z`, the server hands it over as
    `…+00:00`: the same instant, so the box is filed; another instant is refused."""
    c, server = mailer
    key = c.store.sealing().public_key().public_bytes_raw()
    box = seal(key, mail.SETTING, HOST, "app password", "2026-12-28T07:28:00.123Z")
    body = {"setting": mail.SETTING, "box": box, "sealedAt": "2026-12-28T07:28:00.123000+00:00"}
    assert server.call(c, "credential", body, t=clock.t)[0] == 200
    later = {**body, "sealedAt": "2026-12-28T07:28:01+00:00"}
    assert server.call(c, "credential", later, t=clock.t)[1]["code"] == "credential-other"


def test_a_sign_in_gets_the_password_bound_to_that_host_over_starttls_only(
    mailer, clock, monkeypatch
):
    import ssl

    c, server = mailer
    conn = Conn()
    monkeypatch.setattr(mail, "_connect", lambda guard, m: conn)
    signed = {"username": "money@doe.example", "security": "starttls", "port": 587}
    out = call(c, server, clock, **signed)[1]
    assert out["code"] == "smtp-password-unset" and (out["host"], out["bound"]) == (HOST, None)
    file_password(c, server, clock, "smtp.old.example")
    out = call(c, server, clock, **signed)[1]
    assert (out["bound"], out["host"]) == ("smtp.old.example", HOST)
    assert (out["code"], out["values"]) == (
        "smtp-password-elsewhere",
        {"host": HOST, "bound": "smtp.old.example"},
    )
    assert conn.steps == []
    clock.t += 1
    file_password(c, server, clock, HOST)
    assert call(c, server, clock, **signed)[1]["status"] == "sent"
    assert conn.steps == [
        "ehlo",
        ("starttls", ssl.CERT_REQUIRED),
        "ehlo",
        ("login", "money@doe.example", "app password"),
    ]
    # No sign-in over a plain link, whatever the server asks.
    out = call(c, server, clock, id="Email_0002", username="money@doe.example")[1]
    assert out["code"] == "sign-in-needs-tls"


def test_a_refused_sign_in_tries_every_email_again_rather_than_failing_it(
    mailer, clock, monkeypatch
):
    c, server = mailer
    file_password(c, server, clock, HOST)
    refused = smtplib.SMTPAuthenticationError(535, b"5.7.8 bad credentials")
    monkeypatch.setattr(mail, "_connect", lambda guard, m: Conn(login_error=refused))
    out = call(c, server, clock, username="u@doe.example", security="tls", port=465)[1]
    assert out["status"] == "try-again" and out["every"] is True
    assert out["reply"] == "535 5.7.8 bad credentials"


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"id": "no spaces allowed"}, "mail-id-missing"),
        ({"host": "smtp home"}, "mail-host-missing"),
        ({"port": 0}, "mail-port-invalid"),
        ({"port": True}, "mail-port-invalid"),
        ({"security": "ssl"}, "mail-security-invalid"),
        ({"username": 5}, "mail-text-invalid"),
        ({"message": None, "id": "Email_x"}, "mail-message-missing"),
        ({"message": {"date": "Two\r\nBcc: else@example.com"}}, "mail-not-an-email"),
        ({"message": {"to": "jane and john"}}, "mail-addresses-missing"),
        ({"message": {"from": ""}}, "mail-text-invalid"),
        ({"address": "https://money.doe.example/?x=1"}, "mail-address-invalid"),
        ({"address": "https://jane@money.doe.example"}, "mail-address-invalid"),
    ],
)
def test_a_call_that_does_not_make_one_email_is_refused(mailer, clock, over, code):
    c, server = mailer
    if over.get("message", 1) is None:
        # Every other part of the call as it should be: refused for its message alone.
        body = {"id": "Email_x", "host": HOST, "port": 25, "security": "none", "most": 200}
        status, out, _ = server.call(c, "mail", body, t=clock.t)
        assert out["code"] == "mail-message-missing"
    else:
        status, out = call(c, server, clock, **over)
    assert (status, out["code"]) == (403, code)


def test_a_message_past_1_mb_as_sent_is_refused(monkeypatch):
    """S19.7.3: a message whole, as sent, is at most 1 MB. No template's values, each within its
    limit, make one that large today, so the limit is lowered here to the email this call
    makes, less a byte: the limit holds for a template that could."""
    body = {"id": "Email_0001", "host": HOST, "port": 25, "security": "none", "most": 200,
            "address": ADDRESS,
            "message": {"from": "Doe <money@doe.example>", "to": "jane@doe.example",
                        "template": "invitation", "values": INVITATION,
                        "messageId": "<1@moolakata.local>",
                        "date": "Mon, 28 Dec 2026 07:00:00 +0000"}}  # fmt: skip
    whole = len(bytes(mail.read(body, ADDRESS).message))
    monkeypatch.setattr(mail, "MAX_MESSAGE", whole - 1)
    with pytest.raises(mail.Refused) as e:
        mail.read(body, ADDRESS)
    assert e.value.code == "mail-too-large"
    monkeypatch.setattr(mail, "MAX_MESSAGE", whole)
    assert mail.read(body, ADDRESS).to == "jane@doe.example", "at the limit, taken"


def test_in_dev_mode_an_email_with_a_host_is_written_and_never_sent(tmp_path, clock, monkeypatch):
    """S19.10.2: dev mode's Courier never sends: an email with a host set is answered
    `rendered`, the message whole, as with no host, and nothing is counted or logged."""
    c = Courier(tmp_path / "courier", guard=egress.Guard(own=()), clock=clock)
    c.canned = True
    server = Server()
    server.paired(c, ADDRESS)
    monkeypatch.setattr(mail, "send", lambda *a: pytest.fail("nothing is sent in dev mode"))
    out = call(c, server, clock)[1]
    assert (out["status"], set(out)) == ("rendered", {"id", "status", "eml"})
    assert parsed(out["eml"])["Subject"] == "MoolaKata · Jane Doe invited you"
    assert c.store.rows("SELECT emailId FROM MailSent") == []
    assert not (c.data / mail.LOG).exists()
    c.store.lock()


def test_the_log_keeps_30_days(mailer, clock, smtp):
    c, server = mailer
    old = dt.datetime.fromtimestamp(clock.t, dt.UTC) - dt.timedelta(days=31)
    (c.data / mail.LOG).write_text(
        json.dumps({"at": old.isoformat(), "to": "old@doe.example", "messageId": "<0@x>"})
        + "\nnot a line\n"
    )
    call(c, server, clock, port=smtp.server_address[1])
    lines = (c.data / mail.LOG).read_text().splitlines()
    assert len(lines) == 1 and "jane@doe.example" in lines[0]
    assert (c.data / mail.LOG).stat().st_mode & 0o777 == 0o600


def test_status_names_the_credentials_held_by_setting_and_host_never_their_values(mailer, clock):
    c, server = mailer
    file_password(c, server, clock, HOST)
    st = server.call(c, "status", t=clock.t)[1]
    assert st["credentials"] == {"smtpPassword": HOST}
    assert "app password" not in json.dumps(st)
    c.lock()
    st = server.call(c, "status", t=clock.t)[1]
    assert "credentials" not in st and "limits" not in st


def test_the_job_reaches_the_smtp_host_its_call_names_which_an_admin_typed():
    # S19.3.4: the host typed in Settings › Email, which may be a private address.
    from moolakata_courier.calls import CALLS

    entry = CALLS["mail"]
    assert entry.hosts({"host": "SMTP.Home.lan"}) == entry.typed({"host": "SMTP.Home.lan"})
    assert entry.hosts({"host": "SMTP.Home.lan"}) == {"smtp.home.lan"}
    assert entry.hosts({}) == entry.hosts({"host": 25}) == frozenset()


def test_with_no_host_an_email_is_written_and_answered_whole_and_sent_nowhere(mailer, clock, smtp):
    """S19.7.3.4: a `mail` call with no host, for the server's outbox to keep: checked as an
    email to send is, written from its template and answered whole, RFC 5322; nothing sent,
    counted or logged."""
    c, server = mailer

    def render(**over):
        message = over.pop("message", {})
        return call(c, server, clock, host=None, port=None, security=None, username=None,
                    most=None, message=message, **over)  # fmt: skip

    status, out = render()
    assert status == 200 and (out["status"], out["id"]) == ("rendered", "Email_0001")
    assert set(out) == {"id", "status", "eml"}
    msg = parsed(out["eml"])
    assert msg["Subject"] == "MoolaKata · Jane Doe invited you"
    assert (msg["To"], msg["Message-ID"]) == ("jane@doe.example", "<1@moolakata.local>")
    assert INVITATION["link"] in msg.get_body(("plain",)).get_content()
    assert INVITATION["link"] in msg.get_body(("html",)).get_content()
    assert smtp.messages == [] and not (c.data / mail.LOG).exists()
    assert c.store.rows("SELECT emailId FROM MailSent") == []
    assert c.last["mail"]["outcome"] == "ok"
    assert render(address=None)[1]["status"] == "rendered", "its links held to the pairing's"
    for over, code in (
        ({"id": "no spaces allowed"}, "mail-id-missing"),
        ({"address": "ftp://x"}, "mail-address-invalid"),
        ({"address": "https://money.other.example"}, "mail-address-changed"),
        ({"message": {"template": "nothing", "values": {}}}, "mail-template-unknown"),
        ({"message": {"values": {**INVITATION, "link": "https://x/"}}}, "mail-link-elsewhere"),
        ({"message": {"to": "no one"}}, "mail-addresses-missing"),
    ):
        status, out = render(**over)
        assert (status, out["code"]) == (403, code), over
