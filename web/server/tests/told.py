"""What a test server told: the emails it wrote to its mail folder and the activity it logged,
read back by the tests of the account functions and their routes."""

import email
import re

from sqlalchemy import select

from moolakata.store.entities.core import Activity


def mails(server) -> list[email.message.EmailMessage]:
    folder = server.config.mail_dir
    if not folder.exists():
        return []
    return [
        email.message_from_bytes(
            p.read_bytes(), _class=email.message.EmailMessage, policy=email.policy.default
        )
        for p in sorted(folder.iterdir())
    ]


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
