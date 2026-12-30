"""What a test server told: the emails it kept with no SMTP host and the activity it logged, read
back by the tests of the account functions and their routes."""

import email
import email.policy
import json
import re

import courier_words
from sqlalchemy import select

from moolakata.store.entities.core import Activity, QueuedEmail

# When a kept email's link expires, its row's, as the tests read it on the message.
EXPIRES = "X-MoolaKata-Expires"


def mails(server) -> list[email.message.EmailMessage]:
    """The emails kept in the outbox (no SMTP host, S16.2), oldest first: one Courier wrote as it
    is, one it has not as Courier would write it from its kind and values (S19.7.3.4)."""
    with server.db.read(unscoped="test") as s:
        rows = s.scalars(
            select(QueuedEmail)
            .where(QueuedEmail.state == "kept", QueuedEmail.deleted.is_(False))
            .order_by(QueuedEmail.queuedAt, QueuedEmail.id)
        ).all()
        kept = [(r.eml, r.recipient, r.template, r.templateValues, r.expiresAt) for r in rows]
    out = []
    for eml, to, template, values, expires in kept:
        if eml:
            out.append(
                email.message_from_string(
                    eml, _class=email.message.EmailMessage, policy=email.policy.default
                )
            )
            continue
        made = courier_words.templates().render(template, json.loads(values))
        msg = email.message.EmailMessage()
        msg["To"], msg["Subject"] = to, made.subject
        msg[EXPIRES] = expires.isoformat()
        msg.set_content(made.text)
        msg.add_alternative(made.html, subtype="html")
        out.append(msg)
    return out


def text(msg: email.message.EmailMessage) -> str:
    """An email's text part, as Courier's template wrote it (S19.7.3)."""
    return msg.get_body(("plain",)).get_content()


def last_link(server) -> tuple[str, str]:
    body = text(mails(server)[-1])
    url = re.search(r"https://\S+", body).group(0)
    path, _, token = url.partition("#")
    return path, token


def kinds(server) -> list[str]:
    with server.db.read(unscoped="test") as s:
        return [a.kind for a in s.scalars(select(Activity).order_by(Activity.at))]
