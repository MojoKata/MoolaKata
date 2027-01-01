"""A MoolaKata Courier stood in for in the server's tests (requirements S19.7.3): one paired and
confirmed, as Settings › Courier leaves it, and its `mail` job answering as each test says, so
the outbox, Settings › Email and the alerts are tested without a Courier running. Courier's own
tests (courier/tests/) pair a real one with a real server."""

import datetime as dt
import os

import kept_words as kept
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from edits import save_settings

from moolakata import clock, ids
from moolakata.courier import client as courier_client
from moolakata.courier import mail as courier_mail
from moolakata.courier import manage
from moolakata.ids import SYSTEM
from moolakata.links import keys
from moolakata.store.entities.courier import Courier

HOST = "smtp.home.lan"


def paired_courier(server, **kw) -> str:
    """A Courier paired, confirmed and unlocked, its sealing key made; the one there if any."""
    now = clock.now()
    with server.db.tx(unscoped="test: a Courier paired") as s:
        row = manage.paired(s)
        if row is None:
            sealing = X25519PrivateKey.generate().public_key().public_bytes_raw()
            row = Courier(
                id=ids.new_id("Cour"),
                state="paired",
                courierKey=keys.b64(os.urandom(32)),
                certificate="ab" * 32,
                sealingKey=keys.b64(sealing),
                sealingSignature=keys.b64(bytes(64)),
                pairedAt=now,
                pairedById=SYSTEM,
                confirmedAt=now,
                confirmedById=SYSTEM,
                lastHeardAt=now,
                locked=False,
            )
            s.add(row)
        for k, v in kw.items():
            kept.assign(row, k, v)
        return row.id


def sealed(host: str = HOST, at: dt.datetime | None = None) -> dict:
    """A password as the browser seals it for Courier (S19.6.2): a box the server cannot open,
    the host it was sealed for, and when."""
    at = at or dt.datetime.now(dt.UTC)
    return {"box": keys.b64(os.urandom(80)), "host": host, "sealedAt": at.isoformat()}


def set_up_smtp(admin_client, host: str = HOST):
    """Settings › Email saved with a host, a username and its password sealed for Courier."""
    server = admin_client.app.state.server
    paired_courier(server)
    r = save_settings(
        admin_client,
        {
            "smtpHost": host,
            "smtpUsername": "money@home.lan",
            "smtpFrom": "MoolaKata <money@home.lan>",
            "smtpPassword": sealed(host),
        },
    )
    assert r.status_code == 200, r.text
    password = admin_client.get("/ui/api/settings/email").json()["password"]
    assert password["host"] == host and password["waiting"] is True


def written_or_sent(body: dict) -> dict:
    """Courier's answer as it gives it: with no host, the email written whole from its template
    (S19.7.3.4), its words read from the checkout; with one, sent."""
    if body["host"] is not None:
        return {"status": "sent", "reply": "250 2.0.0 queued"}
    from email.message import EmailMessage

    import courier_words

    m = body["message"]
    made = courier_words.templates().render(m["template"], m["values"])
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = m["from"], m["to"], made.subject
    msg["Date"], msg["Message-ID"] = m["date"], m["messageId"]
    msg.set_content(made.text)
    msg.add_alternative(made.html, subtype="html")
    return {"status": "rendered", "eml": msg.as_string()}


class StandIn:
    """Courier's `mail` job as a test tells it to answer: each call's body kept, and the
    answer `answer(body)` gives, a dict of the job's fields or a CourierError to raise."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.answer = written_or_sent

    def __call__(self, srv, where, name, body, code_key=None):
        assert name == "mail", name
        self.calls.append(body)
        out = self.answer(body)
        if isinstance(out, courier_client.CourierError):
            raise out
        return {"id": body["id"], **out}, None

    @property
    def sent(self) -> list[str]:
        return [b["message"]["to"] for b in self.calls]


def stand_in(monkeypatch) -> StandIn:
    fake = StandIn()
    monkeypatch.setattr(courier_mail, "call", fake)
    return fake
