"""The mail job on the server's side (requirements S19.7.3, S16.2): each email in the outbox handed
to Courier on its own, `mail` with the SMTP host, port, security and username from Settings ›
Email, the server's address and its most emails a day, and the email as one of Courier's
templates and its values; Courier's answer checked field by field before anything in it is used.
The server speaks no SMTP itself (S13.5) and writes no email's words (S19.7.3)."""

import datetime as dt
from dataclasses import dataclass
from email.utils import format_datetime

from .. import clock
from . import manage
from .client import CourierError, Peer, call

RESULTS = ("sent", "try-again", "refused")
# Courier's own daily send cap, which Settings › Email's most emails a day can only lower (S16.2,
# S19.3.5.1); a test holds it to Courier's.
COURIER_CAP = 200
# Courier cannot take an email now: it is out of reach, locked, or not the Courier paired, or
# it was paired with another address than the public one, until it is paired again with the new
# one (S19.7.3.2). The email waits for Courier, and no try is counted (S16.2).
AWAY = {
    "mail-address-changed",
    "unreachable",
    "locked",
    "not-paired",
    "not-confirmed",
    "certificate-mismatch",
    "answer-unsigned",
    "not-found",
    "protocol-unsupported",
    "clock-skew",
    "bad-signature",
    "replayed",
    "unsigned",
}
# Refusals about the email itself, which no try changes: it fails. A template, a value or a link
# Courier does not take (S19.3.5.1) among them.
LASTING = {
    "mail-invalid",
    "too-large",
    "mail-template-unknown",
    "mail-value-missing",
    "mail-value-extra",
    "mail-value-too-long",
    "mail-value-invalid",
    "mail-link-elsewhere",
}


@dataclass(frozen=True)
class Answer:
    """What came of handing one email to Courier."""

    result: str  # sent, try-again or refused
    reply: str | None  # the SMTP server's reply, as Courier passed it on
    why: str | None  # in words an admin can act on
    every: bool = False  # the rest would meet the same now: they wait for the next run
    capped: bool = False  # Courier's daily send cap is reached (S19.8.3)


class Away(Exception):
    """Courier cannot take the email now (S16.2: *waiting for Courier*)."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(why)
        self.code = code
        self.why = why


def away(s) -> str | None:
    """Why emails wait for Courier now, in words, or None when one can take them: not paired,
    not confirmed, locked, or not heard from (S16.2, S19.8)."""
    row = manage.paired(s)
    if row is None:
        return "Courier is not paired"
    if row.confirmedAt is None:
        return "Courier's pairing is not confirmed"
    if manage.silent_for(row) is not None or row.lastError == "unreachable":
        return "Courier cannot be reached"
    if row.locked:
        return "Courier is locked"
    return None


def peer(s) -> Peer | None:
    """The Courier an email is handed to: paired, confirmed and unlocked."""
    row = manage.paired(s)
    if row is None or row.confirmedAt is None or row.locked:
        return None
    return manage.peer(s, row)


def body(email_id: str, smtp, to: str, template: str, values: dict, queued_at: dt.datetime) -> dict:
    """The `mail` call (courier/protocol.md §4.7.3): the SMTP server as Settings › Email has it,
    the server's address and its most emails a day, and the email as its template and values,
    its From the section's, its `Message-ID` its outbox row's id and its date when it was
    queued."""
    return {
        "id": email_id,
        "host": smtp.host,
        "port": smtp.port,
        "security": smtp.security,
        "username": smtp.username,
        "address": smtp.address,
        "most": smtp.most,
        "message": {
            "from": smtp.sender,
            "to": to,
            "template": template,
            "values": values,
            "messageId": f"<{email_id}@moolakata.local>",
            "date": format_datetime(queued_at),
        },
    }


def _text(v, most: int = 500) -> str | None:
    return " ".join(v.split())[:most] if isinstance(v, str) and v.strip() else None


def send(srv, where: Peer, call_body: dict) -> Answer:
    """One email handed to Courier, and its answer read: sent, try again or refused. Away when
    Courier cannot take it now; a refusal of Courier's that no try changes is refused."""
    try:
        out, _ = call(srv, where, "mail", call_body)
    except CourierError as e:
        if e.code in AWAY:
            raise Away(e.code, (e.message or e.code).rstrip(".")) from None
        why = _text(e.message) or e.code
        if e.code in LASTING:
            return Answer("refused", None, f"Courier refused it: {why}")
        # needs-credential, sign-in-needs-tls, a failure of Courier's own: about the settings
        # or Courier, so each email is tried again, and the rest wait for the next run.
        return Answer("try-again", None, why, every=True)
    result = out.get("result")
    if out.get("id") != call_body["id"] or result not in RESULTS:
        raise Away("answer-invalid", "Courier's answer to an email is not one it gives")
    reply, why = _text(out.get("reply")), _text(out.get("why"))
    return Answer(
        result,
        reply,
        why if result != "sent" else None,
        every=out.get("every") is True,
        capped=out.get("capped") is True,
    )


@dataclass(frozen=True)
class Rendered:
    """An email as Courier wrote it from its template, sent nowhere (S19.7.3.4)."""

    subject: str
    text: str
    html: str


RENDERED_MOST = 1024 * 1024  # a message whole is at most 1 MB (S19.7.3)


def render(srv, where: Peer, email_id: str, address: str | None, template: str,
           values: dict) -> Rendered:  # fmt: skip
    """With no SMTP host set, one email written by Courier from its template and answered, for
    the server's mail folder (S16.2, S19.7.3.4): `mail` with no host, which Courier sends
    nowhere. Away when Courier cannot take it now; CourierError for its refusal of the email,
    which no try changes."""
    try:
        out, _ = call(
            srv,
            where,
            "mail",
            {"id": email_id, "host": None, "address": address,
             "message": {"template": template, "values": values}},
        )  # fmt: skip
    except CourierError as e:
        if e.code in AWAY:
            raise Away(e.code, (e.message or e.code).rstrip(".")) from None
        raise
    parts = [out.get(k) for k in ("subject", "text", "html")]
    if (
        out.get("id") != email_id
        or out.get("result") != "rendered"
        or not all(isinstance(p, str) for p in parts)
        or "\n" in parts[0]
        or sum(len(p) for p in parts) > RENDERED_MOST
    ):
        raise Away("answer-invalid", "Courier's answer to an email is not one it gives")
    return Rendered(*parts)


def capped(srv) -> None:
    """Courier said its daily send cap is reached: the alert of S19.8.3, at once."""
    with srv.db.tx(unscoped="courier.mail: the daily cap") as s:
        row = manage.paired(s)
        if row is not None and row.capReachedAt is None:
            row.capReachedAt = clock.now()
            moved = True
        else:
            moved = False
    if moved:
        srv.tasks.run_now("alerts")


def unheard(srv, code: str, why: str = "") -> None:
    """Courier could not take an email: the next status check says why, and unlocks it."""
    with srv.db.tx(unscoped="courier.mail: Courier away") as s:
        row = manage.paired(s)
        if row is not None:
            manage.failed(row, CourierError(code, why))
            if code == "locked":
                row.locked = True
    srv.tasks.run_now("courier")
