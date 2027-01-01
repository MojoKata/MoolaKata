"""Linked servers (requirements S11.1, S11.7): each link with another MoolaKata server."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)

from ... import palette
from ..sortings import folded
from ..types import Day, UtcTimestamp
from ._base import Seen, done_by, exception, record, said, unique_live

# A link with another server (S11.1). On the inviting side it starts as an invitation (its
# code kept as a hash), becomes a request when the other side answers, and is active once an
# admin approves it; on the joining side it waits for that approval. Paused stops the
# exchanges both ways; ended stays listed, and deletes the copies on both sides.
Link = record(
    "Link",
    "Link",
    Column("state", Text, nullable=False),
    Column("role", Text, nullable=False),  # inviter or joiner
    Column("peerName", Text),  # the peer's server name (S16.1)
    Column("householdName", Text),
    Column("householdAvatar", Text),  # JSON, as the peer sets it
    Column("address", Text),  # the peer's link address
    Column("peerKey", Text),  # its Ed25519 public key, base64url
    Column("codeHash", Text),  # an invitation's code
    Column("codeExpiresAt", UtcTimestamp),
    Column("createdById", Text, ForeignKey("User.id"), nullable=False),
    Column("approvedById", Text, ForeignKey("User.id")),
    Column("approvedAt", UtcTimestamp),
    Column("lastOkAt", UtcTimestamp),  # the last exchange that worked, either way
    *said("lastError"),  # why the last exchange failed (S17.3.11)
    Column("failingSince", UtcTimestamp),
    Column("peerVersion", Text),
    # The build the peer runs, beside its version: its bundle's manifest digest, none for a
    # server built outside the release workflow (S11.10.2, link-protocol.md §3.1).
    Column("peerBuild", Text),
    Column("peerProtocol", Integer),
    Column("endedAt", UtcTimestamp),
    # Paused for a duration: it resumes on its own then (S11.7.2).
    Column("pausedUntil", UtcTimestamp),
    # A large change arriving in parts, oldest first (S11.7.1): its oldest record's date and the
    # newest so far, the records taken of its whole, and, while files are due, their bytes
    # arrived of all it sends.
    Column("syncThrough", Day),
    Column("syncRecords", Integer),
    Column("syncRecordsTotal", Integer),
    # The linked copy's access key (S11.9.2): its public key only, and who made it when. The
    # copy key itself is never stored.
    Column("copyFolder", Text),  # the copy's folder under links/, a random name (schema.md §2)
    Column("copyPublicKey", Text),
    Column("copyKeyAt", UtcTimestamp),
    Column("copyKeyById", Text, ForeignKey("User.id")),
    # Pulls (S11.4, S11.9.5): when the last one arrived, the newest change waiting in the inbox,
    # and whether the next pull asks for everything again (a reset copy, an inbox overflowed).
    Column("pulledAt", UtcTimestamp),
    Column("inboxAsOf", UtcTimestamp),
    Column("needsFull", Boolean, nullable=False, server_default=text("0")),
    # Changes by `upTo` (link-protocol.md §4.4): as the sender, the last one the peer has said
    # it has, and the one sent whole waiting for it to say so (nothing counts as sent until
    # then, §4.4.5); as the receiver, the last one taken whole (its `have`). Zero: none yet.
    Column("sentUpTo", Integer, nullable=False, server_default=text("0")),
    Column("gotUpTo", Integer, nullable=False, server_default=text("0")),
    # A change under way here, as the receiver: the cursor of the next part, JSON, so a restart
    # carries on from it (§4.4.3).
    Column("syncFrom", Day),
    Column("syncFileBytes", Integer),
    Column("syncFileBytesTotal", Integer),
    Column("pendingUpTo", Integer),
    Column("pullCursor", Text),
    # The peer's copy key for this link (S11.9.2.2), which this side seals its changes and
    # documents to; none until the peer's copy has an access key.
    Column("peerCopyKey", Text),
    # The peer's TLS certificate, when it is its own (S11.1.3): its key's fingerprint, pinned
    # from the link code or the join; the next one, announced; and one it presented without
    # announcing, waiting for an admin to accept it. None pinned: a public certificate.
    Column("peerCert", Text),
    Column("peerCertNext", Text),
    Column("peerCertOffered", Text),
    # This server's own certificate key as the peer last confirmed it was told (link-protocol.md
    # §4.5): until it is the key in use, it is told again at every run of the links task.
    Column("ownCertTold", Text),
    # The peer answered that it has no link with this one (S11.6): broken until an admin ends
    # it or links again.
    Column("brokenAt", UtcTimestamp),
    # What the peer sent that was refused here, and why (S11.7): it answered, so the link shows
    # refusing, not unreachable, until an exchange takes all it sends.
    *said("refusal"),
    # The other way round: the peer refused what this server sent, with its reason (S11.7),
    # so the link shows refused by it until the peer takes a change this server sends.
    Column("peerRefusal", Text),
    # A change the copy's worker refused (S11.9.5.3): the source's release when it was, which
    # everything was asked for once under; whether what came of that was refused too, so
    # nothing more is asked until the source runs another release, sends a new change after
    # it was told, or an admin presses Pull now; and whether the source has been told.
    Column("refusedRelease", Text),
    Column("refusedStuck", Boolean, nullable=False, server_default=text("0")),
    Column("refusedTold", Boolean, nullable=False, server_default=text("0")),
    # The change waiting next whose apply the worker stopped on (a crash, its memory, its
    # time), and how many times: at three it is set aside as one it can't apply.
    Column("applyDying", Text),
    Column("applyDeaths", Integer, nullable=False, server_default=text("0")),
    # The entry of the repository of releases an admin picked for a source that reports no
    # build (S11.10.2): nothing else says which build it runs. Who picked it, and when; it
    # draws the copy only while the source runs its version.
    Column("releasePickId", Text, ForeignKey("Release.id")),
    Column("releasePickedAt", UtcTimestamp),
    Column("releasePickedById", Text, ForeignKey("User.id")),
    CheckConstraint(
        "state IN ('invited', 'requested', 'pending', 'active', 'paused', 'ended')", name="state"
    ),
    CheckConstraint("role IN ('inviter', 'joiner')", name="role"),
    # The peer's address arrives with the join (S11.1.1): only an invitation no server
    # answered, waiting or ended, has none.
    CheckConstraint(
        "address IS NOT NULL OR (role = 'inviter' AND state IN ('invited', 'ended'))",
        name="address",
    ),
    # An invitation's code lives only while it waits, and nothing removes a waiting one: the
    # join that answers it, or its end, forgets the code.
    CheckConstraint("\"codeHash\" IS NULL OR state = 'invited'", name="code"),
    CheckConstraint("state != 'invited' OR \"deletedAt\" IS NULL", name="invited_kept"),
    done_by("approvedAt", "approvedById", "approved_by"),
    done_by("copyKeyAt", "copyKeyById", "copy_key_by"),
    done_by("releasePickedAt", "releasePickedById", "release_picked_by"),
    CheckConstraint('("releasePickId" IS NULL) = ("releasePickedAt" IS NULL)', name="release_pick"),
    seen=Seen.rule(),
    sortings={"default": (folded("peerName"), "id"), "newest first": ("-createdAt", "-id")},
)
unique_live(Link, "peerKey")
# Each exchange writes its link: were it an input, every exchange would move the data version,
# and what a link works out would be worked out again at each one (schema.md §8.3).
Link.info["notFigures"] = "a link's own state"

# What a link brings in, as the main database knows it while the copy is locked (S11.9.1): each
# shared item's id there, kind, owner's display name, when it was shared and the people here it
# names, never its name or figures. Replaced at each pull: a cache (schema.md §4.4.5).
LinkedItem = exception(
    "LinkedItem",
    "cache: replaced from each pull of the link (§4.4.5)",
    Column("linkId", Text, ForeignKey("Link.id", ondelete="CASCADE"), nullable=False),
    Column("remoteId", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("ownerName", Text, nullable=False),
    Column("sharedAt", UtcTimestamp, nullable=False),
    Column("viewers", Text, nullable=False, server_default=text("'[]'")),  # local user ids
    Column("includeReceipts", Boolean, nullable=False, server_default=text("0")),
    Column("includeDocuments", Boolean, nullable=False, server_default=text("0")),
    Column("createdAt", UtcTimestamp, nullable=False),
    prefix="LItem",
    seen=Seen.rule(),
    not_figures="what a link brought in, kept apart from this household's figures",
    sortings={"default": ("sharedAt", "id")},
)
Index("ux_LinkedItem_link_remote", LinkedItem.c.linkId, LinkedItem.c.remoteId, unique=True)

# What this server last sent a peer of each shared item (S11.4): a hash for each document, so
# only changes travel. Worked out again in full when the peer asks for everything: a cache
# (schema.md §4.4.5).
LinkSent = exception(
    "LinkSent",
    "cache: what was last sent a peer, worked out again when it asks for everything (§4.4.5)",
    Column("linkId", Text, ForeignKey("Link.id", ondelete="CASCADE"), nullable=False),
    Column("itemId", Text, nullable=False),
    Column("path", Text, nullable=False),  # the item's own row is "", its documents their path
    Column("viewer", Text, nullable=False),  # the peer's user id
    # What the peer has: its hash ("" when nothing has been confirmed yet) and the stamp it was
    # worked out at, the data version and the day (link-protocol.md §4.4.2).
    Column("hash", Text, nullable=False),
    Column("stamp", Integer),
    Column("day", Day),
    # Sent and not yet confirmed (§4.4.5), in the change up to `pendingUpTo`: made the peer's
    # once its `have` reaches that `upTo`, else dropped and worked out again.
    Column("pendingHash", Text),
    Column("pendingStamp", Integer),
    Column("pendingDay", Day),
    Column("pendingUpTo", Integer),
    UniqueConstraint("linkId", "itemId", "path", "viewer"),
    prefix="LkSnt",
    seen=Seen.admin(),
    not_figures="what was last sent a peer",
    sortings={"default": ("linkId", "itemId", "path", "viewer")},
)

# A file of a linked copy (a document, a document), as this server fetches it for the copy's
# worker without opening it (S11.9.5.2): fetch bookkeeping alone, from the registry. Its id at
# the source and name, the sealed length and SHA-256 of the blob that crosses, the change
# that last named it, and while it has not arrived, since when (none once it has arrived and
# checked), how many tries and why the last failed. Its blob, under the hand-off's files/, is
# named by its id (links/sealed.py `staged_name`), so no name is kept for it. Removed when
# the registry removes it, with everything a full change no longer names, and with its copy:
# part of the linked copy (schema.md §4.4.3).
LinkFile = exception(
    "LinkFile",
    "linked copies: a file of the copy, while the copy holds it (§4.4.3)",
    Column("linkId", Text, ForeignKey("Link.id", ondelete="CASCADE"), nullable=False),
    Column("fileId", Text, nullable=False),  # its id at the source
    Column("name", Text),  # its name, as the registry gives it, for the link's reasons
    Column("sealedLength", Integer),
    Column("sealedSha256", Text),
    Column("listedUpTo", Integer),  # the `upTo` of the change that last named it
    Column("tries", Integer, nullable=False, server_default=text("0")),
    Column("missedAt", UtcTimestamp),  # when it was first found not arrived
    *said("error"),  # why the last try failed (S17.3.11)
    UniqueConstraint("linkId", "fileId"),
    prefix="LkFil",
    seen=Seen.admin(),
    not_figures="a linked copy's files: their names, sealed lengths and hashes",
    sortings={"default": ("missedAt", "id")},
)

# The color each user chose for a linked household's window (S12.10.3.2): a key of the palette
# (S12.8.1).
LinkColor = record(
    "LinkColor",
    "LkCol",
    Column("userId", Text, ForeignKey("User.id", ondelete="CASCADE"), nullable=False),
    Column("linkId", Text, ForeignKey("Link.id", ondelete="CASCADE"), nullable=False),
    Column("color", Text, nullable=False),
    CheckConstraint(palette.among("color"), name="color"),
    seen=Seen.per_user("userId"),
    sortings={"default": ("createdAt", "id")},
)
unique_live(LinkColor, "userId", "linkId")

# The repository of releases linked copies' workers run (S11.10.2): one entry per release and
# build id (the SHA-256 of the release's inputs, the same on every architecture, S17.10.2), for
# the architecture it was built for, this server's own; whether its attestation checked, and
# where it came from: an admin's upload (who) or a download through Courier. Its files live
# under releases/<id>/. Kept until an admin removes it (S11.7.5).
Release = record(
    "Release",
    "Rels",
    Column("release", Text, nullable=False),  # its version: 1.6.0, 1.6.0-dev
    Column("arch", Text, nullable=False),
    Column("build", Text, nullable=False),
    Column("attested", Boolean, nullable=False),
    # When its attestation entered the transparency log (S11.10.3): an attested entry's alone.
    Column("publishedAt", UtcTimestamp),
    # When it first drew a linked copy: an entry that drew one and draws none now is alerted
    # (S11.7.5); one that never drew one (an upload waiting to be chosen, one made ahead of a
    # source's upgrade) is not.
    Column("drewAt", UtcTimestamp),
    Column("source", Text, nullable=False),  # upload or download
    Column("byId", Text, ForeignKey("User.id")),  # who uploaded it
    CheckConstraint("source IN ('upload', 'download')", name="source"),
    CheckConstraint("(source = 'upload') = (\"byId\" IS NOT NULL)", name="uploaded_by"),
    CheckConstraint('attested = ("publishedAt" IS NOT NULL)', name="attested_at"),
    CheckConstraint("source = 'upload' OR attested", name="download_attested"),
    CheckConstraint("length(build) = 64", name="build"),
    seen=Seen.admin(),
    not_figures="the releases linked copies are drawn by",
    sortings={"default": ("-createdAt", "-id")},
)
unique_live(Release, "release", "build")
