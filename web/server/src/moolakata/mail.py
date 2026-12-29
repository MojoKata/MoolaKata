"""Emails (requirements S10.1.9, S19.7.3): each one is a template of MoolaKata Courier's, named
with its values (`Email`); Courier holds every subject and sentence, and the server none. Until
SMTP is set up each one is written to the mail folder as an .eml file, in the words of Courier's
templates, read from Courier's own module (`templates`); dev mode also prints its links.

With an SMTP host set (S16.2), every email waits in the **outbox**, a table in the database, which
is encrypted, as its template's name and values, and the mail task hands each one to Courier at
once, in the background, so a request never waits on the mail server. Courier writes it from its
template, sends it through the SMTP server and answers sent, try again or refused (S19.7.3); the
server speaks no SMTP itself (S13.5). An email waits while Courier cannot take it (*waiting for
Courier*) or after a try that failed for a reason that passes, tried again every five minutes
until its link expires (a day for one with no link), and then fails; one refused outright fails at
once. A sent or failed email keeps only its recipient, subject, when and the reply or the error,
and is listed in Settings › Email for a week. Dev mode's Courier writes each one to the mail
folder instead of sending it (S19.10.2).

Links are built from Settings › General's public URL, never from the request (S16.1). A
token rides in the link's fragment (#…), which browsers send to no server and no Referer.
"""

import datetime as dt
import email
import email.policy
import functools
import importlib.util
import itertools
import json
import logging
import os
import re
import secrets
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
from types import ModuleType

from sqlalchemy import event
from sqlalchemy.orm import Session

from . import clock, ids, paths, settings
from .config import Config
from .errors import refuse
from .store.sortings import ordered

log = logging.getLogger("moolakata.mail")

# Courier's templates (S19.7.3): its own module, in the repository's layout in a checkout and in
# the image alike (Dockerfile), standard library only. The server reads it for the emails it
# writes to its mail folder and for each email's subject; the wording is Courier's alone.
TEMPLATES = paths.ROOT / "courier" / "moolakata_courier" / "mail_templates.py"


@functools.cache
def templates() -> ModuleType:
    name = "moolakata_courier_mail_templates"
    # A .py path always has a spec and its loader; a file missing there fails at exec_module,
    # naming the path.
    spec = importlib.util.spec_from_file_location(name, TEMPLATES)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


# How long an email is kept, written or queued: as long as its link works (S16.2), which each
# email with a link says (a reset's an hour, an invitation's a week, S10.1); a day otherwise.
LINK_LIFE = dt.timedelta(days=1)
EXPIRES = "X-MoolaKata-Expires"
# A sent or failed email stays listed this long (S16.2).
LISTED = dt.timedelta(weeks=1)
# How often a waiting email is tried again: the mail task's own interval (S16.2).
RETRY = dt.timedelta(minutes=5)


@dataclass(frozen=True)
class Email:
    """One email: Courier's template by its name, and the values it takes (S19.7.3)."""

    to: str
    template: str
    values: dict = field(default_factory=dict)
    keep: dt.timedelta = LINK_LIFE  # how long its link works


# Whatever a value quotes (a name, an alert's title) is one line in an email: a header cannot
# hold a line break, and Courier refuses one.
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]")


def _one_line(v):
    if isinstance(v, str):
        return " ".join(_CONTROL.sub(" ", v).split())
    if isinstance(v, list):
        return [_one_line(x) for x in v]
    if isinstance(v, dict):
        return {k: _one_line(x) for k, x in v.items()}
    return v


def address(s: Session, config: Config) -> str | None:
    """The server's address its emails' links are at, which Courier holds (S19.3.5.1): the
    public URL, dev mode's own without one, or None."""
    return settings.get(s, "publicUrl") or (
        f"https://localhost:{config.port}" if config.dev else None
    )


def base_url(s: Session, config: Config) -> str:
    url = address(s, config)
    if url:
        return url
    raise refuse(
        "publicUrl",
        "public-url-needed",
        (
            "Cannot send: set the server's public URL in Settings › General first. Links "
            "in emails are built from it."
        ),
    )


def link(s: Session, config: Config, path: str, token: str | None = None) -> str:
    url = base_url(s, config) + path
    return f"{url}#{token}" if token else url


@dataclass(frozen=True)
class Smtp:
    """The SMTP server as Settings › Email has it, for Courier's `mail` (S19.7.3): its password
    is Courier's, bound to the host, never the server's (S19.6)."""

    host: str
    port: int
    security: str  # starttls, tls or none
    username: str | None
    sender: str
    address: str | None = None  # the server's, its emails' links at it (S19.3.5.1)
    most: int = 200  # the most emails a day, lowering Courier's own cap (S16.2)


def smtp_settings(s: Session, config: Config) -> Smtp | None:
    """SMTP as Settings › Email has it, with the server's address, or None while no host is set."""
    host = settings.get(s, "smtpHost")
    if not host:
        return None
    username = settings.get(s, "smtpUsername")
    sender = settings.get(s, "smtpFrom")
    if not sender:
        household = settings.get(s, "householdName")
        mailbox = username if username and "@" in username else f"moolakata@{host}"
        sender = f"MoolaKata ({household}) <{mailbox}>"
    return Smtp(
        host=host,
        port=settings.get(s, "smtpPort"),
        security=settings.get(s, "smtpSecurity"),
        username=username,
        sender=sender,
        address=address(s, config),
        most=settings.get(s, "mailDailyMost"),
    )


_counter = itertools.count(1)
_NAME = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9]{6}-[0-9a-f]{8}\.eml$")


@dataclass
class Written:
    name: str
    to: str
    subject: str
    at: dt.datetime


def written(config: Config) -> list[Written]:
    """The emails in the mail folder, newest first, by their headers."""
    folder = config.mail_dir
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("*.eml"), reverse=True):
        try:
            msg = email.message_from_bytes(
                path.read_bytes(), _class=EmailMessage, policy=email.policy.default
            )
            at = dt.datetime.strptime(path.name[:22], "%Y%m%d-%H%M%S-%f").replace(tzinfo=dt.UTC)
        except OSError, ValueError:
            continue
        out.append(Written(path.name, str(msg["To"] or ""), str(msg["Subject"] or ""), at))
    return out


def read_written(config: Config, name: str) -> str | None:
    """One written email's text, by the name `written` gave it; nothing for any other name."""
    if not _NAME.match(name):
        return None
    path = config.mail_dir / name
    try:
        msg = email.message_from_bytes(
            path.read_bytes(), _class=EmailMessage, policy=email.policy.default
        )
    except OSError:
        return None
    return f"To: {msg['To']}\nSubject: {msg['Subject']}\n\n{_plain(msg)}"


def _plain(msg: EmailMessage) -> str:
    """An email's text part: the whole of one written with no HTML part."""
    part = msg.get_body(("plain",))
    return part.get_content() if part is not None else ""


def _expires(msg: EmailMessage, written_at: dt.datetime) -> dt.datetime:
    try:
        return dt.datetime.fromisoformat(str(msg[EXPIRES]))
    except TypeError, ValueError:
        return written_at + LINK_LIFE


def expire_written(config: Config, now: dt.datetime | None = None) -> int:
    """Remove written emails whose links have expired (S16.2); the count removed."""
    now = now or clock.now()
    folder = config.mail_dir
    if not folder.is_dir():
        return 0
    n = 0
    for path in folder.glob("*.eml"):
        try:
            msg = email.message_from_bytes(
                path.read_bytes(), _class=EmailMessage, policy=email.policy.default
            )
            at = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC)
            if now >= _expires(msg, at):
                path.unlink()
                n += 1
        except OSError:
            continue
    return n


@dataclass
class Waiting:
    """An email in the outbox not yet sent, as the mail task and Settings › Email see it."""

    id: str
    recipient: str
    subject: str
    queuedAt: dt.datetime
    template: str
    values: dict
    tries: int = 0
    triedAt: dt.datetime | None = None
    error: str | None = None


@dataclass
class InOutbox:
    """An email in the outbox in any of its states, as Settings › Email lists it (S16.2)."""

    id: str
    recipient: str
    subject: str
    queuedAt: dt.datetime
    state: str  # waiting, sent or failed
    tries: int
    triedAt: dt.datetime | None
    sentAt: dt.datetime | None
    failedAt: dt.datetime | None
    reply: str | None
    error: str | None


def _out_of_time(row) -> str:
    """Why a waiting email failed when its time ran out: its link expired, or a day passed for
    one with no link (S16.2), with the last try's error when there was one."""
    why = "not sent before its time ran out"
    return f"{why}: {row.error}" if row.error else why


class Mailer:
    def __init__(self, config: Config, db: Callable[[], object] = lambda: None) -> None:
        self.config = config
        self.db = db  # the server's database once it is open, for the outbox
        # Set once the background tasks exist: starts the mail task for a queued email.
        self.notify: Callable[[], None] = lambda: None

    def send(self, s: Session, email: Email) -> None:
        """The email queued for Courier with a host set, else written to the mail folder; its
        values checked against Courier's template first, as Courier checks them (S19.7.3), so
        one Courier would refuse is a fault here, never an email that fails later."""
        t = templates()
        values = t.check(email.template, _one_line(email.values), address(s, self.config))
        made = t.render(email.template, values)
        expires = clock.now() + email.keep
        if settings.get(s, "smtpHost"):
            from .store.entities.core import QueuedEmail

            s.add(
                QueuedEmail(
                    id=ids.new_id("Email"),
                    recipient=email.to,
                    subject=made.subject,
                    template=email.template,
                    templateValues=json.dumps(values),
                    queuedAt=clock.now(),
                    expiresAt=expires,
                )
            )
            if self.config.dev:
                self._links(email.to, made.subject, values)
            # Handed to Courier once the request's transaction has committed it.
            event.listen(s, "after_commit", lambda _: self.notify(), once=True)
            return
        msg = EmailMessage()
        household = settings.get(s, "householdName")
        msg["From"] = f"MoolaKata ({household}) <moolakata@localhost>"
        msg["To"] = email.to
        msg["Subject"] = made.subject
        msg["Date"] = format_datetime(dt.datetime.now(dt.UTC))
        msg["Message-ID"] = make_msgid(domain="moolakata.local")
        msg[EXPIRES] = expires.isoformat()
        msg.set_content(made.text)
        msg.add_alternative(made.html, subtype="html")
        self._file(self.config.mail_dir, msg)
        if self.config.dev:
            self._links(email.to, made.subject, values)
        else:
            log.info("an email was written to the mail folder (SMTP is not set up)")

    def _file(self, folder: Path, msg: EmailMessage) -> Path:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Named by the clock, so a frozen one (the generated mockup) names them the same
        # way every time; the suffix tells two written in one microsecond apart.
        stamp = clock.now().strftime("%Y%m%d-%H%M%S-%f")
        suffix = f"{next(_counter):08x}" if clock.frozen() else secrets.token_hex(4)
        path = folder / f"{stamp}-{suffix}.eml"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(bytes(msg))
        return path

    def _links(self, to: str, subject: str, values: dict) -> None:
        links = [v for v in values.values() if isinstance(v, str) and v.startswith("http")]
        log.info("dev mail to %s: %s %s", to, subject, " ".join(links))

    def waiting(self) -> list[Waiting]:
        """What is still to be sent, its link still working, oldest first."""
        from sqlalchemy import select

        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return []
        with db.read(unscoped="mail: the emails waiting") as s:
            rows = s.scalars(
                ordered(
                    select(QueuedEmail).where(
                        QueuedEmail.state == "waiting", QueuedEmail.expiresAt > clock.now()
                    ),
                    "default",
                )
            ).all()
            return [
                Waiting(
                    r.id,
                    r.recipient,
                    r.subject,
                    r.queuedAt,
                    r.template,
                    json.loads(r.templateValues or "{}"),
                    r.tries,
                    r.triedAt,
                    r.error,
                )
                for r in rows
            ]

    def outbox(self) -> list[InOutbox]:
        """Every email in the outbox, newest first: waiting, sent or failed (S16.2)."""
        from sqlalchemy import select

        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return []
        with db.read(unscoped="mail: the outbox") as s:
            rows = s.scalars(ordered(select(QueuedEmail), "default")).all()
            return [
                InOutbox(
                    r.id,
                    r.recipient,
                    r.subject,
                    r.queuedAt,
                    r.state,
                    r.tries,
                    r.triedAt,
                    r.sentAt,
                    r.failedAt,
                    r.reply,
                    r.error,
                )
                for r in reversed(rows)
            ]

    def expire(self) -> int:
        """A waiting email whose time ran out fails, its message gone; a sent or failed one is
        removed a week after (S16.2). The count changed."""
        from sqlalchemy import delete, or_, select

        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return 0
        now = clock.now()
        with db.tx(unscoped="mail: the outbox expired") as s:
            n = 0
            for row in s.scalars(
                ordered(
                    select(QueuedEmail).where(
                        QueuedEmail.state == "waiting", QueuedEmail.expiresAt <= now
                    ),
                    "default",
                )
            ):
                row.error = _out_of_time(row)
                row.state, row.failedAt, row.templateValues = "failed", now, None
                n += 1
            n += s.execute(
                delete(QueuedEmail).where(
                    or_(QueuedEmail.sentAt <= now - LISTED, QueuedEmail.failedAt <= now - LISTED)
                )
            ).rowcount
            return n

    def send_waiting(self, srv, stop=None) -> int:
        """The mail task: each email waiting handed to Courier, oldest first (S19.7.3). Courier
        away, or an answer that says the rest would meet the same, ends the run, and the rest
        wait for the next; an email Courier cannot take now is not counted as tried. The count
        sent."""
        from .courier import mail as courier_mail
        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:  # locked: no outbox to read (S15.4.1)
            return 0
        with db.read(unscoped="mail: SMTP and Courier") as s:
            smtp = smtp_settings(s, self.config)
            where = courier_mail.peer(s)
        if smtp is None or where is None:
            return 0
        sent = 0
        for w in self.waiting():
            if stop is not None and stop.is_set():
                break
            body = courier_mail.body(w.id, smtp, w.recipient, w.template, w.values, w.queuedAt)
            try:
                answer = courier_mail.send(srv, where, body)
            except courier_mail.Away as e:
                log.info("Courier cannot take the outbox's emails now: %s", e.code)
                courier_mail.unheard(srv, e.code, e.why)
                break
            now = clock.now()
            with self.db().tx(unscoped="mail: an email handed to Courier") as s:
                row = s.get(QueuedEmail, w.id)
                if row is None or row.state != "waiting":
                    continue
                if answer.result == "sent":
                    row.state, row.sentAt, row.templateValues = "sent", now, None
                    row.reply, row.error = answer.reply, None
                    sent += 1
                elif answer.result == "refused":
                    row.state, row.failedAt, row.templateValues = "failed", now, None
                    row.reply, row.error = answer.reply, answer.why or answer.reply
                else:
                    row.tries, row.triedAt = row.tries + 1, now
                    row.reply, row.error = answer.reply, answer.why or answer.reply
            if answer.capped:
                courier_mail.capped(srv)
            if answer.result == "try-again" and answer.every:
                break
        if sent:
            log.info("sent %d email%s", sent, "" if sent == 1 else "s")
        return sent
