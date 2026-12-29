"""What a test server told: the emails it wrote to its mail folder and the activity it logged,
read back by the tests of the account functions and their routes."""

import email
import email.policy
import json
import re

import courier_words
from sqlalchemy import select

from moolakata.store.entities.core import Activity


def mails(server) -> list[email.message.EmailMessage]:
    """The emails in the mail folder, oldest first: one Courier wrote as it is, one waiting for
    Courier as Courier would write it from its kind and values (S19.7.3.4)."""
    folder = server.config.mail_dir
    if not folder.exists():
        return []
    out = []
    for p in sorted(folder.iterdir()):
        if p.suffix == ".json":
            d = json.loads(p.read_text())
            made = courier_words.templates().render(d["template"], d["values"])
            msg = email.message.EmailMessage()
            msg["To"], msg["Subject"] = d["to"], made.subject
            msg["X-MoolaKata-Expires"] = d["expires"]
            msg.set_content(made.text)
            msg.add_alternative(made.html, subtype="html")
            out.append(msg)
            continue
        out.append(
            email.message_from_bytes(
                p.read_bytes(), _class=email.message.EmailMessage, policy=email.policy.default
            )
        )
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
