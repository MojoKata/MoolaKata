"""Emails (requirements S10.1.9, S19.7.3): each one is a template of MoolaKata Courier's, named
with its values (`Email`); Courier holds every subject and sentence, and the server none
(S19.7.3.4): it knows each template by its name and a short name of its kind (`KINDS`) alone.

Until SMTP is set up each email is written to the mail folder as its kind, recipient and values
(a .json file), and the mail task has a paired Courier write it from its template (`mail` with no
host), which the server keeps as an .eml file in its place; with no Courier, Open shows the kind,
the recipient and the values, the link among them. Dev mode's paired Courier writes them so too,
and dev mode prints the links.

With an SMTP host set (S16.2), every email waits in the **outbox**, a table in the database, which
is encrypted, as its template's name and values, and the mail task hands each one to Courier at
once, in the background, so a request never waits on the mail server. Courier writes it from its
template, sends it through the SMTP server and answers sent, try again or refused (S19.7.3); the
server speaks no SMTP itself (S13.5). An email waits while Courier cannot take it (*waiting for
Courier*) or after a try that failed for a reason that passes, tried again every five minutes
until its link expires (a day for one with no link), and then fails; one refused outright fails at
once. A sent or failed email keeps only its recipient, kind, when and the reply or the error,
and is listed in Settings › Email for a week. Dev mode's Courier writes each one to the mail
folder instead of sending it (S19.10.2).

Links are built from Settings › General's public URL, never from the request (S16.1). A
token rides in the link's fragment (#…), which browsers send to no server and no Referer.
"""

import datetime as dt
import email
import email.policy
import itertools
import json
import logging
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import Session

from . import clock, ids, settings
from .config import Config
from .errors import refuse
from .store.sortings import ordered

log = logging.getLogger("moolakata.mail")

# Each of Courier's templates by its name, with the short name of its kind that Settings › Email
# lists it by (S16.2, S19.7.3.4): the server keeps no other word of an email. A test holds the
# names equal to Courier's.
KINDS: dict[str, str] = {
    "access-token": "Access token made",
    "account-active": "Account active again",
    "alert": "Alert",
    "alert-digest": "Alert summary",
    "email-change-confirm": "New address to confirm",
    "email-changed": "Email address changed",
    "invitation": "Invitation",
    "new-address-sign-in": "Sign-in from a new address",
    "password-changed": "Password changed",
    "recovery-code-sign-in": "Sign-in with a recovery code",
    "reset-password": "Password reset",
    "signup-approved": "Sign-up approved",
    "signup-confirm": "Sign-up to confirm",
    "signup-declined": "Sign-up declined",
    "test": "Test email",
    "two-step-off": "Two-step sign-in off",
    "two-step-off-by-admin": "Two-step sign-in off by an admin",
    "two-step-on": "Two-step sign-in on",
}


def known(template: str, values, address: str | None) -> dict:
    """What the server can check of an email without Courier's templates (S19.7.3.4): one of
    them by its name, and its values by their keys. Courier checks each value's kind and limit,
    and its links, when it is handed the email; the server's tests hold every email it makes to
    Courier's own check, read from the checkout (tests/courier_words.py). A fault here is the
    server's own."""
    if template not in KINDS:
        raise ValueError(f"no such email: {template!r} is none of Courier's templates")
    if not isinstance(values, dict) or not all(isinstance(k, str) for k in values):
        raise ValueError(f"the {template} email's values are not by their keys")
    return values


# The check `Mailer.send` makes; the tests set Courier's own in its place.
check: Callable[[str, dict, str | None], dict] = known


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
_NAME = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9]{6}-[0-9a-f]{8}\.(eml|json)$")
KIND = "X-MoolaKata-Kind"  # the template an .eml was written from, by the server


@dataclass
class Written:
    name: str
    to: str
    subject: str | None  # as Courier wrote it; None while it waits for Courier
    kind: str | None  # its kind's short name, when the file names its template
    at: dt.datetime


def _when(name: str) -> dt.datetime:
    return dt.datetime.strptime(name[:22], "%Y%m%d-%H%M%S-%f").replace(tzinfo=dt.UTC)


def _waiting(path: Path) -> dict:
    """An email written as its kind, recipient and values, Courier not having written it: its
    recipient, template, values and when its link expires. ValueError for any other file."""
    d = json.loads(path.read_text())
    if not (
        isinstance(d, dict)
        and isinstance(d.get("to"), str)
        and d.get("template") in KINDS
        and isinstance(d.get("values"), dict)
    ):
        raise ValueError(f"{path.name} is not an email written here")
    return d


def written(config: Config) -> list[Written]:
    """The emails in the mail folder, newest first: those Courier wrote by their headers, the
    rest by their kind (S16.2)."""
    folder = config.mail_dir
    if not folder.is_dir():
        return []
    out = []
    paths = [*folder.glob("*.eml"), *folder.glob("*.json")]
    for path in sorted(paths, key=lambda p: p.name, reverse=True):
        try:
            at = _when(path.name)
            if path.suffix == ".json":
                d = _waiting(path)
                out.append(Written(path.name, d["to"], None, KINDS[d["template"]], at))
                continue
            msg = email.message_from_bytes(
                path.read_bytes(), _class=EmailMessage, policy=email.policy.default
            )
        except OSError, ValueError, UnicodeDecodeError:
            continue
        kind = KINDS.get(str(msg[KIND] or ""))
        out.append(Written(path.name, str(msg["To"] or ""), str(msg["Subject"] or ""), kind, at))
    return out


def read_written(config: Config, name: str) -> str | None:
    """One written email's text, by the name `written` gave it, nothing for any other name: as
    Courier wrote it, or, while it waits for Courier, its kind, its recipient and its values,
    the link among them, so an invitation or reset link can be passed on (S16.2)."""
    if not _NAME.match(name):
        return None
    path = config.mail_dir / name
    try:
        if path.suffix == ".json":
            d = _waiting(path)
            lines = [f"{k}: {_shown(v)}" for k, v in d["values"].items()]
            head = f"To: {d['to']}\nEmail: {KINDS[d['template']]}"
            return head + "\n\n" + "\n".join(lines) + "\n"
        msg = email.message_from_bytes(
            path.read_bytes(), _class=EmailMessage, policy=email.policy.default
        )
    except OSError, ValueError, UnicodeDecodeError:
        return None
    return f"To: {msg['To']}\nSubject: {msg['Subject']}\n\n{_plain(msg)}"


def _shown(v) -> str:
    """A value as Open shows it: as it is, a list's entries each on a line of its own."""
    if isinstance(v, list):
        return "".join(
            "\n  " + " · ".join(str(x) for x in (e.values() if isinstance(e, dict) else [e]))
            for e in v
        )
    return str(v)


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
    for path in [*folder.glob("*.eml"), *folder.glob("*.json")]:
        try:
            at = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.UTC)
            if path.suffix == ".json":
                try:
                    ends = dt.datetime.fromisoformat(str(_waiting(path).get("expires")))
                except ValueError, TypeError:
                    ends = at + LINK_LIFE
            else:
                msg = email.message_from_bytes(
                    path.read_bytes(), _class=EmailMessage, policy=email.policy.default
                )
                ends = _expires(msg, at)
            if now >= ends:
                path.unlink()
                n += 1
        except OSError, UnicodeDecodeError:
            continue
    return n


@dataclass
class Waiting:
    """An email in the outbox not yet sent, as the mail task and Settings › Email see it."""

    id: str
    recipient: str
    kind: str  # its kind's short name (S16.2)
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
    kind: str  # its kind's short name (S16.2)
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
        """The email queued for Courier with a host set, else written to the mail folder as its
        kind, recipient and values, for Courier to write from its template (`write_waiting`);
        what the server can check of it first (`check`, S19.7.3.4)."""
        values = check(email.template, _one_line(email.values), address(s, self.config))
        expires = clock.now() + email.keep
        if settings.get(s, "smtpHost"):
            from .store.entities.core import QueuedEmail

            s.add(
                QueuedEmail(
                    id=ids.new_id("Email"),
                    recipient=email.to,
                    template=email.template,
                    templateValues=json.dumps(values),
                    queuedAt=clock.now(),
                    expiresAt=expires,
                )
            )
        else:
            data = {"to": email.to, "template": email.template, "values": values,
                    "expires": expires.isoformat()}  # fmt: skip
            self._file(self.config.mail_dir, json.dumps(data).encode(), ".json")
            if not self.config.dev:
                log.info("an email was written to the mail folder (SMTP is not set up)")
        if self.config.dev:
            self._links(email.to, email.template, values)
        # Handed to Courier once the request's transaction has committed it.
        if s is not None:
            event.listen(s, "after_commit", lambda _: self.notify(), once=True)

    def _file(self, folder: Path, data: bytes, suffix: str, stem: str | None = None) -> Path:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if stem is None:
            # Named by the clock, so a frozen one (the generated mockup) names them the same
            # way every time; the suffix tells two written in one microsecond apart.
            stamp = clock.now().strftime("%Y%m%d-%H%M%S-%f")
            stem = f"{stamp}-{f'{next(_counter):08x}' if clock.frozen() else secrets.token_hex(4)}"
        path = folder / f"{stem}{suffix}"
        tmp = folder / f".{stem}{suffix}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return path

    def _links(self, to: str, template: str, values: dict) -> None:
        links = [v for v in values.values() if isinstance(v, str) and v.startswith("http")]
        log.info("dev mail to %s: %s %s", to, KINDS[template], " ".join(links))

    def write_waiting(self, srv, stop=None) -> int:
        """With no SMTP host set, each email in the mail folder that waits for Courier written
        by it from its template, oldest first, and kept as an .eml file in its place, for Open
        (S16.2, S19.7.3.4). Courier away ends the run, and the rest wait for the next; one
        Courier refuses stays as it is, its values shown. The count written."""
        from .courier import mail as courier_mail
        from .courier.client import CourierError

        folder = self.config.mail_dir
        db = self.db()
        if db is None or not folder.is_dir():
            return 0
        with db.read(unscoped="mail: the mail folder and Courier") as s:
            if settings.get(s, "smtpHost"):
                return 0
            where = courier_mail.peer(s)
            household = settings.get(s, "householdName")
            at = address(s, self.config)
        if where is None:
            return 0
        n = 0
        for path in sorted(folder.glob("*.json")):
            if stop is not None and stop.is_set():
                break
            try:
                d = _waiting(path)
            except OSError, ValueError, UnicodeDecodeError:
                continue
            if d.get("refused"):
                continue
            try:
                made = courier_mail.render(srv, where, path.stem, at, d["template"], d["values"])
            except courier_mail.Away as e:
                log.info("Courier cannot write the mail folder's emails now: %s", e.code)
                break
            except CourierError as e:
                log.info("Courier refused an email of the mail folder: %s", e.code)
                d["refused"] = e.code
                self._file(folder, json.dumps(d).encode(), ".json", path.stem)
                continue
            msg = EmailMessage()
            msg["From"] = f"MoolaKata ({household}) <moolakata@localhost>"
            msg["To"] = d["to"]
            msg["Subject"] = made.subject
            msg["Date"] = format_datetime(_when(path.name))
            msg["Message-ID"] = make_msgid(domain="moolakata.local")
            msg[EXPIRES] = str(d.get("expires") or "")
            msg[KIND] = d["template"]
            msg.set_content(made.text)
            msg.add_alternative(made.html, subtype="html")
            self._file(folder, bytes(msg), ".eml", path.stem)
            path.unlink(missing_ok=True)
            n += 1
        return n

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
                    KINDS.get(r.template, r.template),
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
                    KINDS.get(r.template, r.template),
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
