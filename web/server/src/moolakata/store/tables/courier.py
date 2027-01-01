"""MoolaKata Courier (requirements S19): the one Courier paired with this server, and the
credentials sealed for it. The server holds Courier's public keys, the store key (a secret of
its own, S14.4) and the boxes waiting to be handed over, never a credential (S19.6)."""

from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Integer, Text, text

from ..types import UtcTimestamp
from ._base import Seen, done_by, record, said, unique_live

# The paired Courier (S19.5). One is paired at a time: pairing another replaces it, as Unpair
# does, and the replaced one ends (endedAt). While a pairing code is out, the row holds the
# code's secret as a hash, which is also the key of the pairing's HMACs, until Courier answers.
Courier = record(
    "Courier",
    "Cour",
    Column("state", Text, nullable=False),  # pairing, paired, ended
    Column("codeHash", Text),  # the SHA-256 of the pairing code's secret, hex (S19.5.1)
    Column("codeExpiresAt", UtcTimestamp),
    # How its code reached Courier (S19.5.2): left in the folder the two share beside each other,
    # never shown, so the server confirms the pairing itself; or typed on Courier's page, which
    # an admin confirms once the fingerprints match.
    Column("via", Text, nullable=False, server_default=text("'page'")),
    Column("courierKey", Text),  # its Ed25519 public key, base64url: signs its answers
    # The SHA-256 of its certificate's public key, hex: pinned from the confirmation (S19.5.3).
    Column("certificate", Text),
    # Its X25519 sealing key, base64url, and the Courier key's signature over it, which a
    # browser checks before sealing (S19.6.2): made with the store at the confirmation.
    Column("sealingKey", Text),
    Column("sealingSignature", Text),
    # The server's address its `pair` carried, signed, which Courier pins its emails' links to
    # (S19.3.5.1): another public address now pairs it again (S19.7.3.2).
    Column("pinnedAddress", Text),
    Column("pairedAt", UtcTimestamp),
    # The admin who made the pairing code, before Courier answers with it.
    Column("pairedById", Text, ForeignKey("User.id"), nullable=False),
    # An admin compared the fingerprints and confirmed the pairing (S19.5.2): until then
    # Courier is handed no key, no box and no job.
    Column("confirmedAt", UtcTimestamp),
    Column("confirmedById", Text, ForeignKey("User.id")),
    Column("endedAt", UtcTimestamp),  # unpaired, or replaced by another pairing
    Column("endedById", Text, ForeignKey("User.id")),
    # What its last status said (S19.8): when it was heard from, locked or not, what it runs,
    # and each job's last call and outcome, as JSON.
    Column("lastHeardAt", UtcTimestamp),
    Column("locked", Boolean, nullable=False, server_default=text("1")),
    Column("courierVersion", Text),
    Column("protocol", Integer),
    Column("jobs", Text, nullable=False, server_default=text("'{}'")),
    # When the store key was last handed over, and whether that store did not open with it
    # (S19.4.3): either raises the alert of S19.8.1.
    Column("keyHandedAt", UtcTimestamp),
    Column("wrongKey", Boolean, nullable=False, server_default=text("0")),
    # How the last call failed, when it did, by the protocol's code: Courier out of reach, an
    # answer that is not its own, or its refusal's code; and why, its words, for a refusal
    # Courier's own, which Settings › Courier's refused pill shows (S19.9, S17.3.11).
    Column("lastFailure", Text),
    *said("lastError"),
    # When its status said mail's daily send cap was reached, until it says it is not: the
    # alert of S19.8.3, once each day it is reached.
    Column("capReachedAt", UtcTimestamp),
    CheckConstraint("state IN ('pairing', 'paired', 'ended')", name="state"),
    CheckConstraint("via IN ('folder', 'page')", name="via"),
    done_by("confirmedAt", "confirmedById", "confirmed_by"),
    done_by("endedAt", "endedById", "ended_by"),
    seen=Seen.admin(),
    sortings={"default": ("-createdAt", "-id")},
    not_figures="Courier's pairing and its state; no figure reads it",
)
unique_live(Courier, "courierKey")

# A credential for Courier (S19.6): one per setting (the SMTP password, the node's password, a
# price source's key), bound to the host it was sealed for. Its box waits here, sealed in an
# admin's browser to Courier's sealing key, which the server cannot open, until Courier takes
# it; then only when, by whom and for which host it was set are kept.
CourierCredential = record(
    "CourierCredential",
    "CrCrd",
    Column("courierId", Text, ForeignKey("Courier.id", ondelete="CASCADE"), nullable=False),
    Column("setting", Text, nullable=False),  # smtpPassword, bitcoinPassword, priceKey:<source>
    Column("host", Text, nullable=False),  # the host it is sealed for, and bound to (S19.6.3)
    Column("sealedBox", Text),  # base64url, waiting for Courier; deleted once taken
    Column("sealedAt", UtcTimestamp, nullable=False),  # when the box was sealed, its name
    Column("sealedById", Text, ForeignKey("User.id"), nullable=False),
    # Courier filed it (S19.6.2): when, and the admin who sealed the box it filed.
    Column("setAt", UtcTimestamp),
    Column("setById", Text, ForeignKey("User.id")),
    # Courier's refusal of the last box, by its code: one sealed for another Courier, one older
    # than the credential it holds; shown until a new box is sealed.
    Column("problem", Text),
    done_by("setAt", "setById", "set_by"),
    seen=Seen.admin(),
    sortings={"default": ("setting", "id")},
    not_figures="credentials for Courier: their hosts and when they were set",
)
unique_live(CourierCredential, "courierId", "setting")
