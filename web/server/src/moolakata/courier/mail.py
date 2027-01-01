"""The mail job on the server's side (requirements S19.7.3, S16.2): each email in the outbox handed
to Courier on its own, `mail` with the SMTP host, port, security and username from Settings ›
Email, the server's address and its most emails a day, and the email as one of Courier's
templates and its values; Courier's answer checked field by field before anything in it is used.
The server speaks no SMTP itself (S13.5) and writes no email's words (S19.7.3)."""

import datetime as dt
import email
import email.policy
from dataclasses import dataclass
from email.utils import format_datetime

from .. import clock, said
from ..said import Said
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
    "paired-elsewhere",
    "not-confirmed",
    "certificate-mismatch",
    "answer-unsigned",
    "not-found",
    "call-unknown",
    "protocol-unsupported",
    "clock-skew",
    "bad-signature",
    "replayed",
    "unsigned",
}
# Refusals about the email itself, which no try changes: it fails. A template, a value or a link
# Courier does not take (S19.3.5.1) among them.
LASTING = {
    # A call that does not make one email (courier/protocol.md §4.7.3).
    "mail-id-missing",
    "mail-host-missing",
    "mail-port-invalid",
    "mail-security-invalid",
    "mail-most-invalid",
    "mail-text-invalid",
    "mail-address-invalid",
    "mail-message-missing",
    "mail-not-an-email",
    "mail-addresses-missing",
    "mail-too-large",
    # Its template's values (S19.3.5.1).
    "mail-template-unknown",
    "mail-value-missing",
    "mail-value-extra",
    "mail-value-too-long",
    "mail-list-too-long",
    "mail-value-not-text",
    "mail-value-line-break",
    "mail-value-not-link",
    "mail-value-not-count",
    "mail-value-not-day",
    "mail-value-not-list",
    "mail-values-not-keyed",
    "mail-link-elsewhere",
}


@dataclass(frozen=True)
class Answer:
    """What came of handing one email to Courier."""

    result: str  # sent, try-again or refused
    reply: str | None  # the SMTP server's reply, as Courier passed it on
    why: Said | None  # in words an admin can act on, by their code and values (S17.3.11)
    every: bool = False  # the rest would meet the same now: they wait for the next run
    capped: bool = False  # Courier's daily send cap is reached (S19.8.3)


class Away(Exception):
    """Courier cannot take the email now (S16.2: *waiting for Courier*)."""

    def __init__(self, code: str, why: Said) -> None:
        super().__init__(why.plain())
        self.code = code
        self.why = why


def away(s) -> Said | None:
    """Why emails wait for Courier now, or None when one can take them: not paired, not
    confirmed, locked, or not heard from (S16.2, S19.8)."""
    row = manage.paired(s)
    if row is None:
        return Said("said-courier-unpaired")
    if row.confirmedAt is None:
        return Said("said-courier-unconfirmed")
    if manage.silent_for(row) is not None or row.lastFailure == "unreachable":
        return Said("said-courier-unreached")
    if row.locked:
        return Said("said-courier-locked")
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
    queued. With no host set, the host and the rest of the SMTP server's are null: the email is
    written and answered, sent nowhere (S19.7.3.4)."""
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


def _why(e: CourierError) -> Said:
    """A call's failure in words: the table's by their code and values, or Courier's own, as
    they came, one line; its code when it gave none."""
    why = said.of(e)
    if why.code != said.GIVEN:
        return why
    return said.given(_text(why.values["words"]) or e.code)


def _away(e: CourierError) -> Said:
    """Why Courier cannot take an email now, said inside another message: no final period."""
    why = _why(e)
    if why.code != said.GIVEN:
        return why
    return said.given(why.values["words"].rstrip(".") or e.code)


def send(srv, where: Peer, call_body: dict) -> Answer:
    """One email handed to Courier, and its answer read: sent, try again or refused. Away when
    Courier cannot take it now; a refusal of Courier's that no try changes is refused."""
    try:
        out, _ = call(srv, where, "mail", call_body)
    except CourierError as e:
        if e.code in AWAY:
            raise Away(e.code, _away(e)) from None
        if e.code in LASTING:
            return Answer(
                "refused", None, Said("mail-refused-by-courier", {"why": _why(e).plain()})
            )
        # The password not held, sign-in-needs-tls, a failure of Courier's own: about the settings
        # or Courier, so each email is tried again, and the rest wait for the next run.
        return Answer("try-again", None, _why(e), every=True)
    result = out.get("status")
    if out.get("id") != call_body["id"] or result not in RESULTS:
        raise Away("answer-invalid", Said("courier-answer-other"))
    reply, why = _text(out.get("reply")), _text(out.get("why"))
    return Answer(
        result,
        reply,
        said.given(why) if why and result != "sent" else None,
        every=out.get("every") is True,
        capped=out.get("capped") is True,
    )


EML_MOST = 2 * 1024 * 1024  # a message whole is at most 1 MB as sent (S19.7.3), its text longer


def write(srv, where: Peer, call_body: dict) -> str:
    """With no SMTP host set, one kept email written by Courier and answered whole, RFC 5322,
    for the outbox to keep and Open to show (S16.2, S19.7.3.4): the `mail` call with no host,
    which Courier sends nowhere. Away when Courier cannot take it now; CourierError for its
    refusal of the email, which no try changes."""
    try:
        out, _ = call(srv, where, "mail", call_body)
    except CourierError as e:
        if e.code in AWAY:
            raise Away(e.code, _away(e)) from None
        raise
    eml = out.get("eml")
    if (
        out.get("id") != call_body["id"]
        or out.get("status") != "rendered"
        or not isinstance(eml, str)
        or len(eml) > EML_MOST
    ):
        raise Away("answer-invalid", Said("courier-answer-other"))
    msg = email.message_from_string(eml, policy=email.policy.default)
    if str(msg["To"] or "") != call_body["message"]["to"] or not msg["Subject"]:
        raise Away("answer-invalid", Said("courier-answer-other"))
    return eml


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


def unheard(srv, code: str, why: Said) -> None:
    """Courier could not take an email: the next status check says why, and unlocks it."""
    with srv.db.tx(unscoped="courier.mail: Courier away") as s:
        row = manage.paired(s)
        if row is not None:
            if why.code == said.GIVEN:
                manage.failed(row, CourierError(code, said=why.values["words"]))
            else:
                manage.failed(row, CourierError(code, reason=why.code, **why.values))
            if code == "locked":
                row.locked = True
    srv.tasks.run_now("courier")
