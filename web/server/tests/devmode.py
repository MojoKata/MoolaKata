"""A test server's services as in dev mode (requirements S17.7), for tests that call the account
functions directly: links in emails built on localhost while no public URL is set, and emails
written to the server's mail folder."""

import dataclasses

from moolakata import settings
from moolakata.auth import users as accounts
from moolakata.ids import SYSTEM


def dev_services(server) -> accounts.Services:
    """The services of a server in dev mode: sign-up opens without SMTP, its links are built
    on localhost and its emails written to the mail folder, their links checked as at that
    address (S19.7.3)."""
    from moolakata.mail import Mailer

    config = dataclasses.replace(server.config, dev=True)
    mailer = server.services.mailer
    dev = Mailer(config, mailer.db)
    dev.notify = lambda: mailer.notify()
    return accounts.Services(config, dev)


def set_public_url(server):
    """A public URL set in Settings, which links in emails are built on in place of localhost."""
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "publicUrl", "https://money.home.lan", SYSTEM)
