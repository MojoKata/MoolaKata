"""Emails (requirements S10.1.9, S16.2, S19.7.3): each one is a template of MoolaKata Courier's,
named with its values (`Email`); Courier holds every subject and sentence, and the server none
(S19.7.3.4). The server checks every email where the code makes it against the templates without
their words (`mailcheck`), and keeps it in the **outbox**, a table in the database, which is
encrypted, as its template's name and values; dev mode also prints its links.

With an SMTP host set, an email waits there and the mail task hands each one to Courier at once,
in the background, so a request never waits on the mail server. Courier writes it from its
template, sends it through the SMTP server and answers sent, try again or refused; the server
speaks no SMTP itself (S13.5). An email waits while Courier cannot take it (*waiting for
Courier*) or after a try that failed for a reason that passes, tried again every five minutes
until its link expires (a day for one with no link), and then fails; one refused outright fails at
once. A sent or failed email keeps only its recipient, kind, when and the reply or the error.

With no SMTP host, an email is **kept**: the mail task hands it to a paired Courier with no host,
which writes it whole and sends nothing, and the outbox keeps that message, for an admin to Open
and pass its link on; with no Courier, Open shows its kind, recipient and values. A kept email
goes when its link expires, its message and values cleared; a sent or failed one a week after.

Links are built from Settings › General's public URL, never from the request (S16.1). A
token rides in the link's fragment (#…), which browsers send to no server and no Referer.
"""

import datetime as dt
import email
import email.policy
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import EmailMessage

from sqlalchemy import event, false
from sqlalchemy.orm import Session

from . import clock, ids, mailcheck, said, settings
from .config import Config
from .errors import refuse
from .store.sortings import ordered

log = logging.getLogger("moolakata.mail")

# How long an email is kept, written or queued: as long as its link works (S16.2), which each
# email with a link says (a reset's an hour, an invitation's a week, S10.1); a day otherwise.
LINK_LIFE = dt.timedelta(days=1)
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
    raise refuse("publicUrl", "public-url-needed")


def link(s: Session, config: Config, path: str, token: str | None = None) -> str:
    url = base_url(s, config) + path
    return f"{url}#{token}" if token else url


@dataclass(frozen=True)
class Smtp:
    """The SMTP server as Settings › Email has it, for Courier's `mail` (S19.7.3): its password
    is Courier's, bound to the host, never the server's (S19.6). With no host set, `host` is
    None and the email is written and kept, sent nowhere (S19.7.3.4)."""

    host: str | None
    port: int | None
    security: str | None  # starttls, tls or none
    username: str | None
    sender: str
    address: str | None = None  # the server's, its emails' links at it (S19.3.5.1)
    most: int = 200  # the most emails a day, lowering Courier's own cap (S16.2)


def _sender(s: Session, mailbox: str) -> str:
    household = settings.get(s, "householdName")
    return f"MoolaKata ({household}) <{mailbox}>"


def smtp_settings(s: Session, config: Config) -> Smtp | None:
    """SMTP as Settings › Email has it, with the server's address, or None while no host is set."""
    host = settings.get(s, "smtpHost")
    if not host:
        return None
    username = settings.get(s, "smtpUsername")
    sender = settings.get(s, "smtpFrom")
    if not sender:
        sender = _sender(s, username if username and "@" in username else f"moolakata@{host}")
    return Smtp(
        host=host,
        port=settings.get(s, "smtpPort"),
        security=settings.get(s, "smtpSecurity"),
        username=username,
        sender=sender,
        address=address(s, config),
        most=settings.get(s, "mailDailyMost"),
    )


def kept_settings(s: Session, config: Config) -> Smtp:
    """No SMTP host: the email written for the outbox to keep, from the household's own
    address on this server (S19.7.3.4)."""
    return Smtp(None, None, None, None, _sender(s, "moolakata@localhost"), address(s, config))


@dataclass
class Waiting:
    """An email in the outbox Courier is to take: one waiting to be sent, or one kept that Courier
    has not written yet."""

    id: str
    recipient: str
    kind: str  # its kind's short name (S16.2)
    queuedAt: dt.datetime
    template: str
    values: dict
    tries: int = 0
    triedAt: dt.datetime | None = None
    error: str | None = None  # the last try's, in words


@dataclass
class InOutbox:
    """An email in the outbox in any of its states, as Settings › Email lists it (S16.2)."""

    id: str
    recipient: str
    kind: str  # its kind's short name (S16.2)
    queuedAt: dt.datetime
    state: str  # waiting, kept, sent or failed
    tries: int
    triedAt: dt.datetime | None
    sentAt: dt.datetime | None
    failedAt: dt.datetime | None
    reply: str | None
    error: said.Said | str | None  # by its code and values, else as kept (S17.3.11)
    written: bool = False  # kept and written by Courier: Open shows it as it would go


def _out_of_time(row) -> said.Said:
    """Why a waiting email failed when its time ran out: its link expired, or a day passed for
    one with no link (S16.2), with the last try's error when there was one."""
    last = said.read_text(row, "error")
    if last:
        return said.Said("mail-time-ran-out-after", {"error": last})
    return said.Said("mail-time-ran-out")


def opened(row) -> str:
    """A kept email as Open shows it, links and all (S16.2): as Courier wrote it, or, until it
    has, its kind, its recipient and its values, the link among them."""
    if row.eml:
        msg = email.message_from_string(row.eml, _class=EmailMessage, policy=email.policy.default)
        part = msg.get_body(("plain",))
        text = part.get_content() if part is not None else ""
        return f"To: {msg['To']}\nSubject: {msg['Subject']}\n\n{text}"
    values = json.loads(row.templateValues or "{}")
    lines = [f"{k}: {_shown(v)}" for k, v in values.items()]
    head = f"To: {row.recipient}\nEmail: {mailcheck.kind(row.template)}"
    return head + "\n\n" + "\n".join(lines) + "\n"


def _shown(v) -> str:
    """A value as Open shows it: as it is, a list's entries each on a line of its own."""
    if isinstance(v, list):
        return "".join(
            "\n  " + " · ".join(str(x) for x in (e.values() if isinstance(e, dict) else [e]))
            for e in v
        )
    return str(v)


class Mailer:
    def __init__(self, config: Config, db: Callable[[], object] = lambda: None) -> None:
        self.config = config
        self.db = db  # the server's database once it is open, for the outbox
        # Set once the background tasks exist: starts the mail task for a queued email.
        self.notify: Callable[[], None] = lambda: None

    def send(self, s: Session, email: Email) -> None:
        """The email checked whole against Courier's templates, as Courier checks them (a fault
        here, never an email that fails later: `mailcheck.Invalid`), then put in the outbox:
        waiting for Courier to send it with a host set, else, and always in dev mode, kept for
        Courier to write (S19.7.3.4, S19.10.2)."""
        from .store.entities.core import QueuedEmail

        values = mailcheck.check(email.template, _one_line(email.values), address(s, self.config))
        s.add(
            QueuedEmail(
                id=ids.new_id("Email"),
                recipient=email.to,
                template=email.template,
                templateValues=json.dumps(values),
                # Dev mode keeps every email, whatever host is set, for a developer to read
                # each one; its Courier never sends (S19.10.2).
                state="waiting" if settings.get(s, "smtpHost") and not self.config.dev else "kept",
                queuedAt=clock.now(),
                expiresAt=clock.now() + email.keep,
            )
        )
        if self.config.dev:
            self._links(email.to, email.template, values)
        # Handed to Courier once the request's transaction has committed it.
        event.listen(s, "after_commit", lambda _: self.notify(), once=True)

    def _links(self, to: str, template: str, values: dict) -> None:
        links = [v for v in values.values() if isinstance(v, str) and v.startswith("http")]
        log.info("dev mail to %s: %s %s", to, mailcheck.kind(template), " ".join(links))

    def _to_take(self, state: str) -> list[Waiting]:
        from sqlalchemy import select

        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return []
        q = select(QueuedEmail).where(
            QueuedEmail.deleted == false(),
            QueuedEmail.state == state,
            QueuedEmail.expiresAt > clock.now(),
        )
        if state == "kept":
            # Not written yet, nor refused by Courier, which no try changes.
            q = q.where(QueuedEmail.eml.is_(None), QueuedEmail.errorCode.is_(None))
        with db.read(unscoped="mail: the emails waiting") as s:
            rows = s.scalars(ordered(q, "default")).all()
            return [
                Waiting(
                    r.id,
                    r.recipient,
                    mailcheck.kind(r.template),
                    r.queuedAt,
                    r.template,
                    json.loads(r.templateValues or "{}"),
                    r.tries,
                    r.triedAt,
                    said.read_text(r, "error"),
                )
                for r in rows
            ]

    def waiting(self) -> list[Waiting]:
        """What is still to be sent, its link still working, oldest first."""
        return self._to_take("waiting")

    def unwritten(self) -> list[Waiting]:
        """The kept emails Courier is still to write, oldest first (S19.7.3.4)."""
        return self._to_take("kept")

    def outbox(self) -> list[InOutbox]:
        """Every email in the outbox, newest first: waiting, kept, sent or failed (S16.2)."""
        from sqlalchemy import select

        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return []
        with db.read(unscoped="mail: the outbox") as s:
            rows = s.scalars(
                ordered(select(QueuedEmail).where(QueuedEmail.deleted == false()), "default")
            ).all()
            return [
                InOutbox(
                    r.id,
                    r.recipient,
                    mailcheck.kind(r.template),
                    r.queuedAt,
                    r.state,
                    r.tries,
                    r.triedAt,
                    r.sentAt,
                    r.failedAt,
                    r.reply,
                    said.read(r, "error"),
                    r.eml is not None,
                )
                for r in reversed(rows)
            ]

    def expire(self) -> int:
        """A waiting email whose time ran out fails, its values gone; a kept one whose link
        expired is deleted, its message and values cleared; a sent or failed one is deleted a
        week after (S16.2). The count changed."""
        from sqlalchemy import or_, select

        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return 0
        now = clock.now()
        live = QueuedEmail.deleted == false()
        with db.tx(unscoped="mail: the outbox expired") as s:
            n = 0
            for row in s.scalars(
                ordered(
                    select(QueuedEmail).where(
                        live, QueuedEmail.state == "waiting", QueuedEmail.expiresAt <= now
                    ),
                    "default",
                )
            ):
                said.keep(row, "error", _out_of_time(row))
                row.state, row.failedAt, row.templateValues = "failed", now, None
                n += 1
            gone = or_(
                (QueuedEmail.state == "kept") & (QueuedEmail.expiresAt <= now),
                QueuedEmail.sentAt <= now - LISTED,
                QueuedEmail.failedAt <= now - LISTED,
            )
            for row in s.scalars(ordered(select(QueuedEmail).where(live, gone), "default")):
                row.eml = row.templateValues = None
                row.mark_deleted(ids.SYSTEM, now)
                n += 1
            return n

    def write_kept(self, srv, stop=None) -> int:
        """Each kept email handed to a paired Courier with no host, oldest first, and the message
        it writes kept for Open (S19.7.3.4). Courier away ends the run, and the rest wait for
        the next; one Courier refuses keeps its refusal and is shown as its values. The count
        written."""
        from .courier import mail as courier_mail
        from .courier.client import CourierError
        from .store.entities.core import QueuedEmail

        db = self.db()
        if db is None:
            return 0
        todo = self.unwritten()
        if not todo:
            return 0
        with db.read(unscoped="mail: Courier and the kept emails") as s:
            where = courier_mail.peer(s)
            kept = kept_settings(s, self.config)
        if where is None:
            return 0
        n = 0
        for w in todo:
            if stop is not None and stop.is_set():
                break
            body = courier_mail.body(w.id, kept, w.recipient, w.template, w.values, w.queuedAt)
            try:
                eml = courier_mail.write(srv, where, body)
                why = None
            except courier_mail.Away as e:
                log.info("Courier cannot write the kept emails now: %s", e.code)
                break
            except CourierError as e:
                eml = None
                why = said.Said("mail-unwritten", {"why": courier_mail._why(e).plain()[:500]})
            with db.tx(unscoped="mail: a kept email written") as s:
                row = s.get(QueuedEmail, w.id)
                if row is None or row.deleted or row.state != "kept":
                    continue
                row.eml = eml
                said.keep(row, "error", why)
            n += eml is not None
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
                # Why it failed: Courier's words, else the SMTP server's reply, as they came.
                why = answer.why or (said.given(answer.reply) if answer.reply else None)
                if answer.result == "sent":
                    row.state, row.sentAt, row.templateValues = "sent", now, None
                    row.reply = answer.reply
                    said.keep(row, "error", None)
                    sent += 1
                elif answer.result == "refused":
                    row.state, row.failedAt, row.templateValues = "failed", now, None
                    row.reply = answer.reply
                    said.keep(row, "error", why)
                else:
                    row.tries, row.triedAt = row.tries + 1, now
                    row.reply = answer.reply
                    said.keep(row, "error", why)
            if answer.capped:
                courier_mail.capped(srv)
            if answer.result == "try-again" and answer.every:
                break
        if sent:
            log.info("sent %d email%s", sent, "" if sent == 1 else "s")
        return sent
