import datetime as dt
from dataclasses import dataclass, field

from ...ids import new_id
from . import Kept, Record


@dataclass(kw_only=True, eq=False)
class Link(Record):
    id: str
    state: str
    role: str
    peerName: str | None = None
    householdName: str | None = None
    householdAvatar: str | None = None
    address: str | None = None
    peerKey: str | None = None
    codeHash: str | None = None
    codeExpiresAt: dt.datetime | None = None
    createdById: str
    approvedById: str | None = None
    approvedAt: dt.datetime | None = None
    lastOkAt: dt.datetime | None = None
    lastErrorCode: str | None = None
    lastErrorValues: str = "{}"
    lastErrorText: str | None = None
    failingSince: dt.datetime | None = None
    peerVersion: str | None = None
    peerBuild: str | None = None
    peerProtocol: int | None = None
    endedAt: dt.datetime | None = None
    pausedUntil: dt.datetime | None = None
    syncThrough: dt.date | None = None
    syncRecords: int | None = None
    syncRecordsTotal: int | None = None
    syncFrom: dt.date | None = None
    syncFileBytes: int | None = None
    syncFileBytesTotal: int | None = None
    copyPublicKey: str | None = None
    copyKeyAt: dt.datetime | None = None
    copyKeyById: str | None = None
    pulledAt: dt.datetime | None = None
    inboxAsOf: dt.datetime | None = None
    needsFull: bool = False
    sentUpTo: int = 0
    gotUpTo: int = 0
    pendingUpTo: int | None = None
    pullCursor: str | None = None
    peerCopyKey: str | None = None
    peerCert: str | None = None
    peerCertNext: str | None = None
    peerCertOffered: str | None = None
    ownCertTold: str | None = None
    brokenAt: dt.datetime | None = None
    refusalCode: str | None = None
    refusalValues: str = "{}"
    refusalText: str | None = None
    peerRefusal: str | None = None
    releasePickId: str | None = None
    releasePickedAt: dt.datetime | None = None
    releasePickedById: str | None = None
    refusedRelease: str | None = None
    refusedStuck: bool = False
    refusedTold: bool = False
    applyDying: str | None = None
    applyDeaths: int = 0


@dataclass(kw_only=True, eq=False)
class LinkedItem(Kept):
    id: str
    linkId: str
    remoteId: str
    kind: str
    ownerName: str
    sharedAt: dt.datetime
    createdAt: dt.datetime
    viewers: str = "[]"
    includeReceipts: bool = False
    includeDocuments: bool = False


@dataclass(kw_only=True, eq=False)
class LinkSent(Kept):
    id: str = field(default_factory=lambda: new_id("LkSnt"))
    linkId: str
    itemId: str
    path: str
    viewer: str
    hash: str = ""
    stamp: int | None = None
    day: dt.date | None = None
    pendingHash: str | None = None
    pendingStamp: int | None = None
    pendingDay: dt.date | None = None
    pendingUpTo: int | None = None


@dataclass(kw_only=True, eq=False)
class LinkFile(Kept):
    id: str = field(default_factory=lambda: new_id("LkFil"))
    linkId: str
    fileId: str
    name: str | None = None
    sealedLength: int | None = None
    sealedSha256: str | None = None
    listedUpTo: int | None = None
    missedAt: dt.datetime | None = None
    tries: int = 0
    errorCode: str | None = None
    errorValues: str = "{}"
    errorText: str | None = None


@dataclass(kw_only=True, eq=False)
class LinkColor(Record):
    id: str = field(default_factory=lambda: new_id("LkCol"))
    userId: str
    linkId: str
    color: str


@dataclass(kw_only=True, eq=False)
class Release(Record):
    id: str = field(default_factory=lambda: new_id("Rels"))
    release: str
    arch: str
    build: str
    attested: bool
    publishedAt: dt.datetime | None = None
    drewAt: dt.datetime | None = None
    source: str
    byId: str | None = None
