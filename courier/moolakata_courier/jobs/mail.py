"""Mail (requirements S19.7.3, S16.2): one email a call, sent through the SMTP server Settings ›
Email names, with the password bound to that host (S19.6.3), and answered **sent**, **try
again** or **refused**.

Courier writes every email itself, from one of its own templates (`mail_templates.py`): the
server names the template and its values, and Courier checks them against the template's and
fills it in, so a call carries one email of Courier's wording to one recipient and nothing else:
no attachment, no header of the server's choosing, no text of its own but bounded values, and
links only at the server's address Courier holds from the first call that named it, until it is
paired again. Each email sent is kept by its id for a day, so one handed again after an answer
that was lost is answered **sent** and not sent twice; the same rows count the **daily send
cap**, 200 messages in a rolling 24 hours or the fewer the server asks for, past which Courier
answers **try again** and sends nothing (S19.3.5.1). Each message sent is logged with its
recipient, its `Message-ID` and its time, never its subject or body, in `mail-sent.log` beside
the store, for 30 days, out of the server's reach.

In dev mode (S19.10.2) the message is written to the server's mail folder instead, and nothing
reaches the network."""

import datetime as dt
import json
import logging
import os
import re
import secrets
import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import parseaddr

import httpx

from .. import egress
from .. import mail_templates as templates
from ..calls import Call, register
from ..signing import Refused
from ..store import new_id

log = logging.getLogger("moolakata.courier.mail")

SETTING = "smtpPassword"  # the credential this job sends, bound to the SMTP host (S19.6.1)
MAX_MESSAGE = 1024 * 1024  # a message whole, as sent (S19.7.3)
CAP = 200  # messages in a rolling day, the most the server may ask for (S19.3.5.1)
DAY = dt.timedelta(days=1)
LOG_DAYS = 30
SMTP_SECONDS = 20  # SMTP waits 20 seconds (S19.3.4)
SECURITY = ("starttls", "tls", "none")
LOG = "mail-sent.log"
HOST = re.compile(r"[a-z0-9.:\[\]-]{1,253}")
ID = re.compile(r"[A-Za-z0-9_.:-]{1,100}")


@dataclass(frozen=True)
class Mail:
    id: str
    host: str
    port: int
    security: str
    username: str | None
    message: EmailMessage
    sender: str  # the envelope's, from the From address
    to: str
    message_id: str
    address: str | None  # the server's, its public URL (S16.1), when it has one
    most: int  # the most emails a day the server asks for (S16.2), at most CAP


def _text(v, name: str, most: int, need: bool = True) -> str | None:
    if v is None and not need:
        return None
    if not isinstance(v, str) or (need and not v) or len(v) > most:
        raise Refused("mail-invalid", f"A mail call's {name} is text of at most {most} characters.")
    return v


def held(c) -> tuple[str | None, int]:
    """The server's address Courier holds for links, the one its pairing carried (S19.3.5.1),
    and the most emails a day it last asked for (CAP until it asks)."""
    rows = c.store.rows("SELECT most FROM MailServer WHERE NOT deleted")
    return (c.pairing.address if c.pairing else None), (rows[0][0] if rows else CAP)


def _hold(c, m: Mail, most: int) -> None:
    """The most a day follows each call. One row a store."""
    if m.most == most:
        return
    changed = c.store.write("UPDATE MailServer SET most = ? WHERE NOT deleted", (m.most,))
    if not changed:
        c.store.write("INSERT INTO MailServer (id, most) VALUES (?, ?)", (new_id("MlSrv"), m.most))


def _address(call: dict, address: str | None) -> str | None:
    """The server's address a call names, which must be the one Courier's pairing carried:
    `address` (S19.3.5.1)."""
    own = call.get("address")
    if own is not None and not templates.address_ok(own):
        raise Refused(
            "mail-invalid", "A mail call's address must be the server's, such as https://…."
        )
    if own is not None and own != address:
        # The server's address changed since the pairing: the server pairs Courier again, which
        # carries the new one (S19.7.3.2).
        raise Refused(
            "mail-address-changed",
            f"Must be the address Courier was paired with, {address or 'none'}: pair Courier "
            f"again to mail links to {own}.",
            held=address,
        )
    return own


def read(call: dict, address: str | None = None) -> Mail:
    """The call checked whole and its message written from its template, its links checked
    against `address`, the one Courier's pairing carried; its own code for values the template
    does not take, `mail-invalid` for any other shape."""
    mid = call.get("id")
    if not isinstance(mid, str) or not ID.fullmatch(mid):
        raise Refused("mail-invalid", "A mail call must name the email's id.")
    host = call.get("host")
    if not isinstance(host, str) or not HOST.fullmatch(host.lower()):
        raise Refused("mail-invalid", "A mail call must name the SMTP host.")
    port = call.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise Refused("mail-invalid", "A mail call must name the SMTP port, from 1 to 65535.")
    security = call.get("security")
    if security not in SECURITY:
        raise Refused("mail-invalid", "A mail call's security must be starttls, tls or none.")
    username = _text(call.get("username"), "username", 200, need=False) or None
    own = _address(call, address)
    most = call.get("most")
    if isinstance(most, bool) or not isinstance(most, int) or not 1 <= most <= CAP:
        raise Refused("mail-invalid", f"A mail call's most emails a day must be from 1 to {CAP}.")
    m = call.get("message")
    if not isinstance(m, dict):
        raise Refused("mail-invalid", "A mail call must carry its message.")
    try:
        values = templates.check(m.get("template"), m.get("values"), address)
    except templates.Invalid as e:
        raise Refused(e.code, e.message) from None
    made = templates.render(m["template"], values)
    msg = EmailMessage()
    try:
        msg["From"] = _text(m.get("from"), "From address", 400)
        msg["To"] = _text(m.get("to"), "recipient", 400)
        msg["Subject"] = made.subject
        msg["Date"] = _text(m.get("date"), "date", 100)
        msg["Message-ID"] = _text(m.get("messageId"), "Message-ID", 400)
        msg.set_content(made.text)
        msg.add_alternative(made.html, subtype="html")
        whole = bytes(msg)
    except ValueError:
        # A header with a line break in it, or an address that is not one.
        raise Refused("mail-invalid", "A mail call's message does not make an email.") from None
    if len(whole) > MAX_MESSAGE:
        raise Refused("too-large", "Too large: the message is past 1 MB.")
    sender, to = parseaddr(str(msg["From"]))[1], parseaddr(str(msg["To"]))[1]
    if "@" not in to or "@" not in sender:
        raise Refused("mail-invalid", "A mail call must name one recipient and a From address.")
    return Mail(
        mid,
        host.lower(),
        port,
        security,
        username,
        msg,
        sender,
        to,
        str(msg["Message-ID"]),
        own,
        most,
    )


class _Answered(Exception):
    """An SMTP reply that is not the one the step wants: its code and text."""

    def __init__(self, code: int, text: str, every: bool = False) -> None:
        super().__init__(text)
        self.code, self.text, self.every = code, text, every


def _reply(code: int, text) -> str:
    said = text.decode(errors="replace") if isinstance(text, bytes) else str(text)
    return f"{code} {' '.join(said.split())}"[:500]


def _connect(guard: egress.Guard, m: Mail) -> smtplib.SMTP:
    """An SMTP client whose socket goes to the address the guard checked (S19.3.4), TLS naming
    and verifying the host against the system's roots; the host an admin typed may be private."""
    hosts = frozenset({m.host})
    context = ssl.create_default_context()

    def guarded(host, port, timeout):
        return egress.connect(guard, host, port, hosts, hosts)

    if m.security == "tls":

        class Tls(smtplib.SMTP_SSL):
            def _get_socket(self, host, port, timeout):
                return self.context.wrap_socket(guarded(host, port, timeout), server_hostname=host)

        return Tls(m.host, m.port, timeout=SMTP_SECONDS, context=context)

    class Plain(smtplib.SMTP):
        def _get_socket(self, host, port, timeout):
            return guarded(host, port, timeout)

    return Plain(m.host, m.port, timeout=SMTP_SECONDS)


def _send(guard: egress.Guard, m: Mail, password: str | None) -> str:
    """The email handed to the SMTP server; its reply to the message, or _Answered."""
    with _connect(guard, m) as conn:
        conn.ehlo()
        if m.security == "starttls":
            conn.starttls(context=ssl.create_default_context())
            conn.ehlo()
        if m.username:
            try:
                conn.login(m.username, password or "")
            except smtplib.SMTPAuthenticationError as e:
                # Lasting for the account, not for this email: every email waits until the
                # password is set right, and each is tried again meanwhile.
                raise _Answered(450, _reply(e.smtp_code, e.smtp_error), every=True) from None
        code, text = conn.mail(m.sender)
        if code != 250:
            raise _Answered(code, _reply(code, text), every=True)
        code, text = conn.rcpt(m.to)
        if code not in (250, 251):
            raise _Answered(code, _reply(code, text))
        code, text = conn.data(bytes(m.message))
        if code != 250:
            raise _Answered(code, _reply(code, text))
        return _reply(code, text)


def _attempt(guard: egress.Guard, m: Mail, password: str | None) -> dict:
    """What came of one try, in the job's three results."""
    try:
        return {"result": "sent", "reply": _send(guard, m, password)}
    except _Answered as e:
        lasting = 500 <= e.code < 600
        return {
            "result": "refused" if lasting else "try-again",
            "reply": e.text,
            "why": f"the SMTP server {'refused' if lasting else 'put off'} it: {e.text}",
            "every": e.every and not lasting,
        }
    except smtplib.SMTPDataError as e:
        lasting = 500 <= e.smtp_code < 600
        text = _reply(e.smtp_code, e.smtp_error)
        return {
            "result": "refused" if lasting else "try-again",
            "reply": text,
            "why": f"the SMTP server {'refused' if lasting else 'put off'} it: {text}",
            "every": False,
        }
    except smtplib.SMTPNotSupportedError:
        why = "the SMTP server does not offer STARTTLS: try TLS or None"
    except smtplib.SMTPResponseException as e:
        # A reply the client could not go on from (the greeting, STARTTLS): about the server.
        why = f"the SMTP server answered {_reply(e.smtp_code, e.smtp_error)}"
    except ssl.SSLError as e:
        why = f"TLS failed: {e.reason or type(e).__name__}"
    except TimeoutError:
        why = "the SMTP server did not answer"
    except egress.Refused as e:
        why = f"the SMTP host is not one Courier reaches: {e}"
    except (OSError, smtplib.SMTPException, httpx.HTTPError) as e:
        why = f"could not reach the SMTP server: {type(e).__name__}"
    return {"result": "try-again", "reply": None, "why": why, "every": True}


def _now(c) -> dt.datetime:
    return dt.datetime.fromtimestamp(c.clock(), dt.UTC)


def _window(c, now: dt.datetime) -> list[tuple]:
    """The emails sent in the rolling day, oldest first; those before it forgotten."""
    c.store.write("DELETE FROM MailSent WHERE sentAt <= ?", ((now - DAY).isoformat(),))
    return c.store.rows("SELECT emailId, sentAt, reply FROM MailSent ORDER BY sentAt, emailId")


def limits(c) -> dict:
    """Where the daily send cap stands, for `status` (S19.8.3)."""
    now = _now(c)
    sent = _window(c, now)
    cap = min(held(c)[1], CAP)
    capped = len(sent) >= cap
    until = dt.datetime.fromisoformat(sent[len(sent) - cap][1]) + DAY if capped else None
    return {
        "sent": len(sent),
        "cap": cap,
        "capped": capped,
        "until": until.isoformat() if until else None,
    }


def _logged(c, now: dt.datetime, m: Mail) -> None:
    """The recipient, `Message-ID` and time of each email sent, on Courier's host, for 30 days."""
    path = c.data / LOG
    keep = []
    cut = now - dt.timedelta(days=LOG_DAYS)
    try:
        for line in path.read_text().splitlines():
            try:
                if dt.datetime.fromisoformat(json.loads(line)["at"]) > cut:
                    keep.append(line)
            except ValueError, KeyError, TypeError:
                continue
    except FileNotFoundError:
        pass
    keep.append(json.dumps({"at": now.isoformat(), "to": m.to, "messageId": m.message_id}))
    fd = os.open(path.with_suffix(".tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(keep) + "\n")
    os.replace(path.with_suffix(".tmp"), path)
    log.info("sent an email to %s, %s", m.to, m.message_id)


def _written(folder, now: dt.datetime, m: Mail) -> str:
    """Dev mode (S19.10.2): the email written to the server's mail folder, named as the server
    names the ones it writes, so its folder lists them."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"{now:%Y%m%d-%H%M%S-%f}-{secrets.token_hex(4)}.eml"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(bytes(m.message))
    return "250 written to the mail folder (dev mode)"


# Stands in for the SMTP server in tests: the guard, the email and its password.
send: Callable[[egress.Guard, Mail, str | None], dict] = _attempt


def rendered(call: dict, address: str | None) -> dict:
    """A `mail` call with no host (S19.7.3.4): the email written from its template, checked as
    one to send is, and answered whole, its subject, text and HTML, for the server's mail folder
    while no SMTP host is set. Nothing is sent, counted or logged."""
    mid = call.get("id")
    if not isinstance(mid, str) or not ID.fullmatch(mid):
        raise Refused("mail-invalid", "A mail call must name the email's id.")
    _address(call, address)
    m = call.get("message")
    if not isinstance(m, dict):
        raise Refused("mail-invalid", "A mail call must carry its message.")
    try:
        values = templates.check(m.get("template"), m.get("values"), address)
    except templates.Invalid as e:
        raise Refused(e.code, e.message) from None
    made = templates.render(m["template"], values)
    return {"id": mid, "result": "rendered", "subject": made.subject, "text": made.text,
            "html": made.html}  # fmt: skip


def run(c, call: dict) -> dict:
    if call.get("host") is None:
        return rendered(call, held(c)[0])
    address, most = held(c)
    m = read(call, address)
    now = _now(c)
    _hold(c, m, most)
    sent = _window(c, now)
    for mid, _, reply in sent:
        if mid == m.id:
            # Sent already: the server's answer was lost, and it is not sent twice.
            return {"id": m.id, "result": "sent", "reply": reply, "again": True}
    # The lower of Courier's cap and the server's own (S16.2): the server can only lower it.
    cap = min(m.most, CAP)
    if len(sent) >= cap:
        until = dt.datetime.fromisoformat(sent[len(sent) - cap][1]) + DAY
        return {
            "id": m.id,
            "result": "try-again",
            "reply": None,
            "why": f"the daily send cap of {cap} messages is reached: more go from "
            f"{until:%b %-d, %H:%M} UTC",
            "every": True,
            "capped": True,
            "cap": cap,
            "_outcome": "capped",
        }
    if m.security == "none" and m.username:
        # A password goes only over STARTTLS or TLS (S16.2), whatever the server asks.
        raise Refused("sign-in-needs-tls", "Must be STARTTLS or TLS to sign in.")
    password = None
    if m.username:
        kept = c.store.credential(SETTING)
        if kept is None:
            raise Refused(
                "needs-credential",
                f"No SMTP password is set for {m.host}: enter it in Settings › Email.",
                host=m.host,
                bound=None,
            )
        if kept.host != m.host:
            raise Refused(
                "needs-credential",
                f"The SMTP password is set for {kept.host}, not {m.host}: enter it again.",
                host=m.host,
                bound=kept.host,
            )
        password = kept.value
    out = {"result": "sent", "reply": _written(c.mail_dir, now, m)} if c.mail_dir else None
    if out is None:
        out = send(c.guard, m, password)
    if out["result"] == "sent":
        c.store.write(
            "INSERT INTO MailSent (id, emailId, sentAt, reply) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (emailId) DO UPDATE SET sentAt = excluded.sentAt, "
            "reply = excluded.reply",
            (new_id("MlSnt"), m.id, now.isoformat(), out.get("reply")),
        )
        _logged(c, now, m)
    elif out["result"] == "try-again":
        out["_outcome"] = "try-again"
    else:
        out["_outcome"] = "refused"
    return {"id": m.id, **out}


def _hosts(call: dict) -> frozenset[str]:
    host = call.get("host")
    return frozenset({host.lower()}) if isinstance(host, str) else frozenset()


# The SMTP host is the one an admin typed in Settings › Email: it may be a private address.
register(Call("mail", run, job=True, hosts=_hosts, typed=_hosts, limits=limits))
