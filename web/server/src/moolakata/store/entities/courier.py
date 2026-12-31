import datetime as dt
from dataclasses import dataclass

from . import Record


@dataclass(kw_only=True, eq=False)
class Courier(Record):
    id: str
    state: str
    codeHash: str | None = None
    codeExpiresAt: dt.datetime | None = None
    via: str = "page"
    courierKey: str | None = None
    certificate: str | None = None
    sealingKey: str | None = None
    sealingSignature: str | None = None
    pinnedAddress: str | None = None
    pairedAt: dt.datetime | None = None
    pairedById: str
    confirmedAt: dt.datetime | None = None
    confirmedById: str | None = None
    endedAt: dt.datetime | None = None
    endedById: str | None = None
    lastHeardAt: dt.datetime | None = None
    locked: bool = True
    courierVersion: str | None = None
    protocol: int | None = None
    jobs: str = "{}"
    keyHandedAt: dt.datetime | None = None
    wrongKey: bool = False
    lastFailure: str | None = None
    lastErrorCode: str | None = None
    lastErrorValues: str = "{}"
    lastErrorText: str | None = None
    capReachedAt: dt.datetime | None = None


@dataclass(kw_only=True, eq=False)
class CourierCredential(Record):
    id: str
    courierId: str
    setting: str
    host: str
    sealedBox: str | None = None
    sealedAt: dt.datetime
    sealedById: str
    setAt: dt.datetime | None = None
    setById: str | None = None
    problem: str | None = None
