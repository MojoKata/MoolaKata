"""Alerts (requirements S12.11): the screen's list and dismissing, and the navigation's
counts, which the live stream asks for again when an alert opens."""

import datetime as dt

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from .. import alerts
from ..errors import Problem
from ..store.entities.users import User
from .conventions import ExactRoute, Model, SaidText
from .deps import Caller, caller, server

router = APIRouter(prefix="/ui/api", route_class=ExactRoute, tags=["alerts"])


class AlertRow(Model):
    id: str
    kind: str
    # Its words, made from their code and values while the table makes them, else as they
    # were made when it was raised (S17.3.11).
    title: SaidText
    about: SaidText | None
    link: str | None
    fix: str | None
    # A fix made from the alert itself, beside its link: its label, and the path it deletes.
    act: str | None
    actPath: str | None
    icon: str
    openedAt: dt.datetime
    resolvedAt: dt.datetime | None
    resolution: SaidText | None
    forAdmins: bool


class AlertList(Model):
    open: list[AlertRow]
    resolved: list[AlertRow]
    emails: str


@router.get("/alerts", response_model=AlertList)
def list_alerts(request: Request, c: Caller = Depends(caller)):
    """Open alerts first, newest first, then those resolved in the last 90 days; an alert
    the caller dismissed is left out."""
    with server(request).db.read(user=c.id) as s:
        rows = [
            AlertRow(
                id=a.id,
                kind=a.kind,
                title=alerts.title_of(a),
                about=alerts.about_of(a),
                link=a.link,
                fix=a.fix,
                act=alerts.act(a)[0],
                actPath=alerts.act(a)[1],
                icon=a.icon,
                openedAt=a.openedAt,
                resolvedAt=a.resolvedAt,
                resolution=alerts.resolution_of(a),
                forAdmins=a.userId is None,
            )
            for a, st in s.execute(alerts.visible(c.id, c.admin)).all()
            if st is None or st.dismissedAt is None or a.resolvedAt is not None
        ]
        emails = s.get(User, c.id).alertEmails
    return AlertList(
        open=[r for r in rows if r.resolvedAt is None],
        resolved=sorted(
            (r for r in rows if r.resolvedAt is not None),
            key=lambda r: r.resolvedAt,
            reverse=True,
        ),
        emails=emails,
    )


@router.post("/alerts/{alert_id}/dismiss", status_code=204)
def dismiss(alert_id: str, request: Request, c: Caller = Depends(caller)):
    """Dismissed for the caller alone; it stays open for anyone else it is for."""
    srv = server(request)
    with srv.db.tx(user=c.id) as s:
        if not alerts.dismiss(s, c.id, c.admin, alert_id):
            raise Problem(404, "alert.not-open")
    return Response(status_code=204)


@router.get("/badges", response_model=dict[str, int])
def badges(request: Request, c: Caller = Depends(caller)):
    return server(request).badges(c)
