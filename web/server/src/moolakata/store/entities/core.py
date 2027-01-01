import datetime as dt
from dataclasses import dataclass, field

from . import Kept, Record, _now


@dataclass(kw_only=True, eq=False)
class Setting(Record):
    id: str
    key: str
    value: str
    updatedById: str


@dataclass(kw_only=True, eq=False)
class Secret(Kept):
    id: str
    recordType: str
    recordId: str
    field: str
    ciphertext: bytes
    nonce: bytes
    wrappedKey: bytes
    setAt: dt.datetime = field(default_factory=_now)
    setById: str


@dataclass(kw_only=True, eq=False)
class TaskRun:
    name: str
    startedAt: dt.datetime
    finishedAt: dt.datetime | None = None
    error: str | None = None


@dataclass(kw_only=True, eq=False)
class QueuedEmail(Record):
    id: str
    recipient: str
    queuedAt: dt.datetime
    expiresAt: dt.datetime
    template: str  # Courier's template (S19.7.3)
    templateValues: str | None = None  # its values in JSON, while it waits
    state: str = "waiting"  # waiting, sent or failed (S16.2)
    tries: int = 0
    triedAt: dt.datetime | None = None
    sentAt: dt.datetime | None = None
    failedAt: dt.datetime | None = None
    reply: str | None = None
    errorCode: str | None = None
    errorValues: str = "{}"
    errorText: str | None = None
    eml: str | None = None  # kept: the message whole as Courier wrote it (S19.7.3.4)


@dataclass(kw_only=True, eq=False)
class Activity(Kept):
    id: str
    kind: str
    at: dt.datetime = field(default_factory=_now)
    actorId: str
    via: str | None = None
    subjectKind: str | None = None
    subjectId: str | None = None
    ownerId: str | None = None
    forAdmins: bool = False
    detail: str = "{}"
    text: str


__all__ = ["Activity", "Record", "Secret", "Setting", "TaskRun"]
