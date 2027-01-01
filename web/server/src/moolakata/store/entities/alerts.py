import datetime as dt
from dataclasses import dataclass, field

from ...ids import new_id
from . import Kept


@dataclass(kw_only=True, eq=False)
class Alert(Kept):
    id: str
    kind: str
    causeKey: str
    # Its words as their code and values (JSON), made when it is shown, and as they were made
    # when it was raised (S12.11, S17.3.11).
    titleCode: str
    titleText: str
    seenSince: dt.datetime
    titleValues: str = "{}"
    userId: str | None = None
    aboutCode: str | None = None
    aboutValues: str = "{}"
    aboutText: str | None = None
    link: str | None = None
    fix: str | None = None
    icon: str = "alert"
    openedAt: dt.datetime | None = None
    resolvedAt: dt.datetime | None = None
    resolutionCode: str | None = None
    resolutionValues: str = "{}"
    resolutionText: str | None = None


@dataclass(kw_only=True, eq=False)
class AlertState(Kept):
    id: str = field(default_factory=lambda: new_id("AlSt"))
    alertId: str
    userId: str
    dismissedAt: dt.datetime | None = None
    emailedAt: dt.datetime | None = None
