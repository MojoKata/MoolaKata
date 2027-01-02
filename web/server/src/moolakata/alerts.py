"""Alerts (requirements S12.11): what needs someone's attention. Activity records what
happened; an alert asks for an action.

Each kind of cause has a check that says which causes hold now. The alerts task runs the
checks: a new cause opens an alert (after its delay, when it has one), a cause that holds
keeps its alert open, and one that has cleared resolves its alert by itself. One alert per
cause, never one per attempt. Opening an alert tells its people on the live stream, and by
email those who chose each alert; the daily summary task emails the rest.

An admin's alert about someone else's account names its owner and source, never the
account's name or figures (S10.2).
"""

import datetime as dt
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from . import clock, ids, said, settings, tandem, timezones, words
from .said import Said
from .store.entities.alerts import Alert, AlertState
from .store.entities.users import User
from .store.sortings import ordered

log = logging.getLogger("moolakata.alerts")

KEEP_RESOLVED_DAYS = 90
MISMATCH_DAYS = 7
PHRASE_CHECK_DAYS = 365


@dataclass
class Cause:
    key: str
    kind: str
    # Its words by their code and values, made where it is read (S12.11, S17.3.11).
    title: Said
    about: Said | None = None
    user_id: str | None = None  # None: for every admin
    link: str | None = None
    fix: str | None = None
    icon: str = "alert"
    since: dt.datetime | None = None  # when it began, if known; else when first seen
    delay: dt.timedelta = dt.timedelta(0)


Check = Callable[[Session, object], Iterable[Cause]]
CHECKS: list[Check] = []


def check(fn: Check) -> Check:
    # Run only at import, before any test picks a change to make; CHECKS, what it builds,
    # is tested whole (S12.11).
    CHECKS.append(fn)  # pragma: no mutate
    return fn


def _kept(x: Said | None) -> tuple[str | None, str]:
    """Words as an alert keeps them, but for the words made then: their code and values."""
    return said.kept(x)[:2]


def title_of(a: Alert) -> Said | str:
    """An alert's title, made from its code and values when it is read while the table makes
    them, else as it was made when the alert was raised (S12.11, S17.3.11)."""
    return said.read(a, "title")


def about_of(a: Alert) -> Said | str | None:
    return said.read(a, "about")


def resolution_of(a: Alert) -> Said | str | None:
    return said.read(a, "resolution")


def _text(x: Said | str | None) -> str:
    """Words read back as one text, an email's value: none as none."""
    return said.written(x) or ""


def _shown(a: Alert) -> tuple:
    return (a.titleCode, a.titleValues, a.aboutCode, a.aboutValues, a.link, a.fix)


def _keep(a: Alert, cause: Cause) -> None:
    said.keep(a, "title", cause.title)
    said.keep(a, "about", cause.about)
    a.link, a.fix = cause.link, cause.fix


def _ago(delta: dt.timedelta) -> int:
    """How long something has failed, as a duration's value: its whole seconds counted down to
    the largest unit that counts it at least twice (whole days from 2 days, whole hours from 2
    hours), so a title stays short (*not reached for 2 days*, S12.11.1.1), said exactly by the
    table's `duration` type (S17.3.11): *1 day 23 hours*."""
    s = int(delta.total_seconds())
    for size in (86400, 3600, 60):
        if s >= 2 * size:
            return s - s % size
    return s


def _quoted(row, name: str, instead: str = "") -> list:
    """Another stored message as an alert quotes it (a price source's last failure, a link's,
    a Connection's), a list of one entry: by its code and values, made into words when read,
    while the table makes them, else the words kept with it, or `instead` when it kept none
    (S17.3.11)."""
    x = said.read(row, name)
    if isinstance(x, Said):
        return [words.entry(x.code, **x.values)]
    return [words.entry(said.GIVEN, words=x or instead)]


def _peer(name: str | None) -> list:
    """A linked server as an alert names it: its name, or *A linked server* while it has
    none, both the table's (a list of one entry, S17.3.11)."""
    return [words.entry("entry.name", name=name) if name else words.entry("entry.linked-server")]


# ---------- the causes this release has ----------


@check
def price_sources(s: Session, server) -> Iterable[Cause]:
    """A price source failing for longer than Settings › Alerts allows (admins)."""
    from .prices.refresh import SOURCES, enabled

    limit = settings.span(s, "alertSourceMinutes")
    now = clock.now()
    for src in enabled(s, server.config.dev):
        if not src.lastErrorText:
            continue
        since = src.lastOkAt or src.createdAt
        label = SOURCES[src.name].label if src.name in SOURCES else src.name
        yield Cause(
            key=f"prices:{src.name}",
            kind="source-failing",
            title=Said("alert.price-source-title", {"label": label, "ago": _ago(now - since)}),
            about=Said("alert.price-source-about", {"error": _quoted(src, "lastError")}),
            link="/ui/settings/prices",
            fix="Prices Settings",
            icon="sync",
            since=since,
            delay=limit,
        )


@check
def bitcoin_certificate(s: Session, server) -> Iterable[Cause]:
    """The Electrum server presented a certificate other than the one trusted (S1.6.2.4):
    admins confirm it, or find out why it changed."""
    offered = settings.get(s, "bitcoinNodeCertOffered")
    if offered and offered != settings.get(s, "bitcoinNodeCert"):
        yield Cause(
            key="bitcoin-certificate",
            kind="node-certificate",
            title=Said("alert.bitcoin-certificate-title"),
            about=Said("alert.bitcoin-certificate-about"),
            user_id=None,
            link="/ui/settings/bitcoin",
            fix="Bitcoin Settings",
            icon="lock",
        )


@check
def bitcoin_off_chain(s: Session, server) -> Iterable[Cause]:
    """A recorded bitcoin transaction the explorer or node no longer has (S1.6.2.7): its
    account's owner keeps or deletes it."""
    from .store.entities.accounts import Account, Transaction

    rows = s.execute(
        ordered(
            select(Account.id, Account.name, Account.ownerId)
            .join(Transaction, Transaction.accountId == Account.id)
            .where(Transaction.offChainAt.is_not(None), Transaction.deleted == false())
            .distinct(),
            "default",
            model=Account,
        )
    ).all()
    for account_id, name, owner in rows:
        yield Cause(
            key=f"off-chain:{account_id}",
            kind="off-chain",
            title=Said("alert.off-chain-title", {"name": name}),
            about=Said("alert.off-chain-about"),
            user_id=owner,
            link=f"/ui/accounts/{account_id}/transactions",
            fix="See It",
            icon="alert",
        )


@check
def bitcoin_source(s: Session, server) -> Iterable[Cause]:
    """The bitcoin explorer or node failing for longer than Settings › Alerts allows: admins,
    and each wallet's owner (S1.6.2, S16.16)."""
    from sqlalchemy import func

    from .store.entities.accounts import Account, WalletAddress
    from .store.entities.core import TaskRun

    run = s.get(TaskRun, "bitcoin")
    if run is None or not run.error:
        return
    last_ok = s.scalar(select(func.max(WalletAddress.checkedAt)))
    since = last_ok or run.startedAt
    now = clock.now()
    owners = set(
        s.scalars(
            select(Account.ownerId).where(
                Account.type == "crypto-wallet", Account.deleted == false()
            )
        )
    )
    for who in [None, *sorted(owners)]:
        yield Cause(
            key="bitcoin" + (f":{who}" if who else ""),
            kind="source-failing",
            title=Said("alert.bitcoin-unchecked-title", {"ago": _ago(now - since)}),
            about=Said("alert.bitcoin-unchecked-about", {"error": run.error}),
            user_id=who,
            link="/ui/settings/bitcoin" if who is None else "/ui/accounts",
            fix="Bitcoin Settings" if who is None else "Your Accounts",
            icon="sync",
            since=since,
            delay=settings.span(s, "alertSourceMinutes"),
        )


@check
def linked_servers(s: Session, server) -> Iterable[Cause]:
    """A linked server failing for longer than the source threshold, one that answers but
    whose data is refused, one that refused what this server sent, and a link whose shares
    wait for this side's access key (S12.11.1): admins. A paused link is alerted only for
    refused data, either way (S11.7.2)."""
    from .store.entities.links import Link, LinkedItem

    limit = settings.span(s, "alertSourceMinutes")
    now = clock.now()
    for link in s.scalars(
        ordered(
            select(Link).where(
                Link.deleted == false(), Link.state.in_(("active", "pending", "paused"))
            ),
            "default",
        )
    ):
        name = _peer(link.peerName)
        # At once: the same data is refused again at every exchange until its source changes.
        refusing = Cause(
            key=f"link-refused:{link.id}",
            kind="link-refusing",
            title=Said(
                "alert.link-refusing-title",
                {"name": name, "refusal": _quoted(link, "refusal")},
            ),
            about=Said("alert.linked-server-about"),
            link="/ui/settings/links",
            fix="Linked Servers",
            icon="link",
        )
        # The other way round, at once too: the peer refused what this server sent.
        refused_by = Cause(
            key=f"link-refused-by:{link.id}",
            kind="link-refused",
            title=Said("alert.link-refused-title", {"name": name, "refusal": link.peerRefusal}),
            about=Said("alert.linked-server-about"),
            link="/ui/settings/links",
            fix="Linked Servers",
            icon="link",
        )
        if link.state == "paused":
            if link.refusalCode:
                yield refusing
            if link.peerRefusal:
                yield refused_by
            continue
        # Both at once, not after the failing threshold: an admin decides each (S11.6, §4.5).
        if link.brokenAt:
            yield Cause(
                key=f"link-broken:{link.id}",
                kind="link-broken",
                title=Said("alert.link-broken-title", {"name": name}),
                about=Said("alert.link-broken-about"),
                link="/ui/settings/links",
                fix="Linked Servers",
                icon="link",
                since=link.brokenAt,
            )
            continue
        if link.peerCertOffered:
            yield Cause(
                key=f"link-cert:{link.id}",
                kind="link-certificate",
                title=Said("alert.link-certificate-title", {"name": name}),
                about=Said("alert.link-certificate-about"),
                link="/ui/settings/links",
                fix="Linked Servers",
                icon="link",
            )
            continue
        if link.refusalCode:
            yield refusing
        if link.peerRefusal:
            yield refused_by
        if link.failingSince and link.lastErrorCode:
            yield Cause(
                key=f"link:{link.id}",
                kind="source-failing",
                title=Said(
                    "alert.link-unreached-title",
                    {"name": name, "ago": _ago(now - link.failingSince)},
                ),
                about=Said("alert.link-unreached-about", {"error": _quoted(link, "lastError")}),
                link="/ui/settings/links",
                fix="Linked Servers",
                icon="link",
                since=link.failingSince,
                delay=limit,
            )
        if link.copyPublicKey and server is not None:
            # Its worker's own folder past the size admins are told of (S11.7.3): measured
            # here, never read.
            from .links.copies import worker_bytes
            from .links.copy import worker_folder
            from .links.workers import WORKER_ALERT_BYTES

            took = worker_bytes(worker_folder(server.config.data_dir, link.id))
            if took >= WORKER_ALERT_BYTES:
                yield Cause(
                    key=f"link-worker:{link.id}",
                    kind="link-worker-large",
                    title=Said("alert.link-worker-title", {"name": name, "gb": took / 1024**3}),
                    about=Said("alert.link-worker-about"),
                    link="/ui/settings/links",
                    fix="Linked Servers",
                    icon="link",
                )
        if (
            not link.copyPublicKey
            and s.scalars(select(LinkedItem.id).where(LinkedItem.linkId == link.id)).first()
        ):
            yield Cause(
                key=f"link-key:{link.id}",
                kind="link-key-waiting",
                title=Said("alert.link-key-title", {"name": name}),
                about=Said("alert.link-key-about"),
                link="/ui/settings/links",
                fix="Create Access Key",
                icon="link",
            )


@check
def releases_unused(s: Session, server) -> Iterable[Cause]:
    """An entry of the repository of releases whose count of copies drawn dropped to 0 from 1
    or more (S11.7.5, S12.11.1): admins remove it, or dismiss the alert to keep it. One that
    never drew a copy (an upload waiting to be chosen, one made ahead of a source's upgrade)
    raises nothing: the grid's count shows it unused."""
    from .releases import catalog, short_build

    used = catalog.uses(server, s)
    for e in catalog.entries(s):
        if e.id in used or e.drewAt is None:
            continue
        yield Cause(
            key=f"release-unused:{e.id}",
            kind="release-unused",
            title=Said(
                "alert.release-unused-title", {"release": e.release, "build": short_build(e.build)}
            ),
            about=Said("alert.release-unused-about"),
            link="/ui/settings/links",
            fix="Linked Servers",
            icon="link",
        )


@check
def connector(s: Session, server) -> Iterable[Cause]:
    """The MoolaKata Connector locked, or not heard from for 15 minutes (S18.5): admins. A
    Connection that needs a sign-in or is failing: admins, and the owner of each account it
    keeps current (S18.5.3)."""
    from .connector import manage
    from .store.entities.accounts import Account
    from .store.entities.connector import Connection

    row = manage.paired(s)
    if row is None:
        return
    silent = manage.silent_for(row)
    if silent is not None:
        yield Cause(
            key="connector:silent",
            kind="connector-silent",
            title=Said("alert.connector-silent-title"),
            about=Said("alert.connector-silent-about", {"at": f"{row.lastReportAt:%b %-d, %H:%M}"}),
            link="/ui/settings/connector",
            fix="Connector Settings",
            icon="sync",
            since=row.lastReportAt,
        )
    if row.connectorVersion and not tandem.same(row.connectorVersion):
        # Of another release than this server's, its calls refused: they speak only to their
        # own (S18.4.3).
        other = words.entry(
            "connector-version-other", **tandem.values("connector", row.connectorVersion)
        )
        yield Cause(
            key="connector:version",
            kind="connector-version",
            title=Said("alert.connector-version-title"),
            about=Said("alert.connector-version-about", {"why": [other]}),
            link="/ui/settings/connector",
            fix="Connector Settings",
            icon="alert",
        )
    # Open until an admin accepts the new address or unpairs, whatever the connector reports
    # from next: the genuine one reporting again doesn't clear a thief's (S18.5.4).
    if row.newAddress and row.knownAddress:
        yield Cause(
            key="connector:moved",
            kind="connector-moved",
            title=Said("alert.connector-moved-title"),
            about=Said(
                "alert.connector-moved-about", {"was": row.knownAddress, "now": row.newAddress}
            ),
            link="/ui/settings/connector",
            fix="Connector Settings",
            icon="alert",
            since=row.lastReportAt,
        )
    if silent is None and row.locked:
        yield Cause(
            key="connector:locked",
            kind="connector-locked",
            title=Said("alert.connector-locked-title"),
            about=Said("alert.connector-locked-about"),
            link="/ui/settings/connector",
            fix="Connector Settings",
            icon="lock",
            since=row.lastReportAt,
        )
    for c in s.scalars(
        ordered(
            select(Connection).where(
                Connection.connectorId == row.id,
                Connection.deleted == false(),
                Connection.state.in_(("needs-sign-in", "failing")),
            ),
            "default",
        )
    ):
        needs = c.state == "needs-sign-in"
        title = Said(
            "alert.connection-title", {"label": c.label, "needs": "yes" if needs else "no"}
        )
        about = Said("alert.connection-about", {"why": _quoted(c, "message", c.driver)})
        # Admins, and the owner of each account it keeps current (S18.5.3).
        owners = {c.ownerId} | set(
            s.scalars(
                select(Account.ownerId).where(
                    Account.connectionId == c.id, Account.deleted == false()
                )
            )
        )
        for owner in sorted(owners):
            yield Cause(
                key=f"connection:{c.id}:{c.state}:{owner}",
                kind="connection-failing",
                title=title,
                about=about,
                user_id=owner,
                link="/ui/profile",
                fix="Sign In Again" if needs and owner == c.ownerId else "Your Connections",
                icon="lock" if needs else "sync",
                since=c.lastRunAt,
            )
        # The admins' copy names whose Connection it is (S12.11.1.1).
        owner = s.get(User, c.ownerId)
        yield Cause(
            key=f"connection:{c.id}:{c.state}",
            kind="connection-failing",
            title=title,
            about=Said(
                "alert.connection-admins-about",
                {"owner": owner.displayName, "why": _quoted(c, "message", c.driver)},
            )
            if owner is not None
            else about,
            link="/ui/settings/connector",
            fix="Connector Settings",
            icon="lock" if needs else "sync",
            since=c.lastRunAt,
        )


@check
def courier(s: Session, server) -> Iterable[Cause]:
    """Courier locked, its store not opening with its key or still locked five
    minutes after the key was handed over, or not heard from for 15 minutes (S19.8): admins,
    each opening Settings › Courier."""
    from .courier import manage

    row = manage.paired(s)
    if row is None:
        return
    silent = manage.silent_for(row)
    if silent is not None:
        since = row.lastHeardAt or row.pairedAt
        yield Cause(
            key="courier:silent",
            kind="courier-silent",
            title=Said("alert.courier-silent-title"),
            about=Said("alert.courier-silent-about", {"at": f"{since:%b %-d, %H:%M}"}),
            link="/ui/settings/courier",
            fix="Courier Settings",
            icon="sync",
            since=since,
        )
    elif manage.locked_alert(row):
        yield Cause(
            key="courier:locked",
            kind="courier-locked",
            title=Said("alert.courier-locked-title"),
            about=Said("alert.courier-locked-about", {"wrong": "yes" if row.wrongKey else "no"}),
            link="/ui/settings/courier",
            fix="Courier Settings",
            icon="lock",
            since=row.keyHandedAt or row.lastHeardAt,
        )
    if row.lastFailure == "version-other":
        # Of another release than this server's: they speak only to their own (S19.5.4).
        yield Cause(
            key="courier:version",
            kind="courier-version",
            title=Said("alert.courier-version-title"),
            about=Said("alert.courier-version-about", {"why": _quoted(row, "lastError")}),
            link="/ui/settings/courier",
            fix="Courier Settings",
            icon="alert",
        )
    if row.capReachedAt is not None:
        # Once each day it is reached (S19.8.3): a later day's is an alert of its own. The cap
        # in force is the most emails a day Settings › Email sets, never past Courier's (S16.2).
        waiting = len(server.services.mailer.waiting())
        most = settings.get(s, "mailDailyMost")
        yield Cause(
            key=f"courier:cap:{row.capReachedAt:%Y-%m-%d}",
            kind="courier-cap",
            title=Said("alert.courier-cap-title"),
            about=Said("alert.courier-cap-about", {"most": most, "waiting": waiting}),
            link="/ui/settings/email",
            fix="Email Settings",
            icon="alert",
            since=row.capReachedAt,
        )


@check
def backups(s: Session, server) -> Iterable[Cause]:
    from .store.entities.core import TaskRun

    run = s.get(TaskRun, "backups")
    if run is not None and run.error:
        yield Cause(
            key="backups",
            kind="backup-failed",
            title=Said("alert.backup-title"),
            about=Said("alert.backup-about", {"error": run.error}),
            link="/ui/settings/backups",
            fix="Backups",
            icon="alert",
            since=run.finishedAt or run.startedAt,
        )


@check
def reader_sandbox(s: Session, server) -> Iterable[Cause]:
    """Reading runs without its file sandbox: the host's kernel, or its container, doesn't
    offer Landlock (S9.8.4.2). For admins, while it lasts."""
    from . import parsing

    if parsing.file_sandbox() is False:
        yield Cause(
            key="reader-sandbox",
            kind="reader-sandbox",
            title=Said("alert.sandbox-title"),
            about=Said("alert.sandbox-about"),
            link="/ui/settings/documents",
            fix="Documents Settings",
            icon="lock",
        )


@check
def email(s: Session, server) -> Iterable[Cause]:
    """Email that cannot be sent for longer than the source threshold (admins): its tries failing,
    or Courier, which sends it, out of reach or locked (S12.11.1, S19.8)."""
    from .courier import mail as courier_mail

    waiting = server.services.mailer.waiting()
    if not waiting:
        return
    away = courier_mail.away(s)
    tried = [w for w in waiting if w.error]
    if away is None and not tried:
        return
    oldest = waiting[0].queuedAt
    # The latest try's error, by when it was tried.
    latest = max((w.triedAt or w.queuedAt, w.id, w.error) for w in tried)[2] if tried else None
    yield Cause(
        key="mail",
        kind="source-failing",
        title=Said("alert.email-title", {"waiting": len(waiting)}),
        about=Said("alert.email-courier-about", {"why": away.plain()})
        if away
        else Said("alert.email-smtp-about", {"why": latest}),
        link="/ui/settings/email",
        fix="Email Settings",
        icon="sync",
        since=oldest,
        delay=settings.span(s, "alertSourceMinutes"),
    )


@check
def key_rotation(s: Session, server) -> Iterable[Cause]:
    """The master key's rotation (S15.8.4), due once the key is older than Settings › Key
    storage's reminder period; none when the period is off."""
    months = settings.get(s, "keyReminderMonths")
    if not months:
        return
    made = server.store.keys.ring.master_created
    due = made + dt.timedelta(days=round(months * 30.44))
    if clock.now() >= due:
        yield Cause(
            key="keys:rotation",
            kind="key-rotation",
            title=Said("alert.rotate-title"),
            about=Said("alert.rotate-about", {"months": months}),
            link="/ui/settings/keys",
            fix="Key Storage",
            icon="lock",
            since=due,
        )


BREAK_GLASS_DAYS = 2


@check
def break_glass(s: Session, server) -> Iterable[Cause]:
    """A break-glass code asked for on the host (S15.5.2): every admin is told, for two days,
    so one nobody asked for is noticed."""
    from .store.entities.core import Activity

    at = s.scalar(select(func.max(Activity.at)).where(Activity.kind == "keys.break-glass"))
    if at is not None and clock.now() < at + dt.timedelta(days=BREAK_GLASS_DAYS):
        yield Cause(
            key="keys:break-glass",
            kind="break-glass",
            title=Said("alert.break-glass-title"),
            about=Said("alert.break-glass-about"),
            link="/ui/activity",
            fix="Activity",
            icon="lock",
            since=at,
        )


@check
def recovery_phrase(s: Session, server) -> Iterable[Cause]:
    """The yearly check of the master key's recovery phrase (S15.6.5)."""
    from .store.entities.core import Activity

    last = s.scalar(
        # Verify key, `keys verify` on the host, or any unlock: each opened the keyring
        # (S15.6.5).
        select(func.max(Activity.at)).where(
            Activity.kind.in_(("key.verified", "key.checked", "key.unlocked"))
        )
    )
    since = last or server.store.keys.ring.master_created
    due = since + dt.timedelta(days=PHRASE_CHECK_DAYS)
    if clock.now() >= due:
        yield Cause(
            key="keys:phrase",
            kind="phrase-check",
            title=Said("alert.phrase-check-title"),
            about=Said("alert.phrase-check-about"),
            link="/ui/settings/keys?verify",
            fix="Verify Key",
            icon="lock",
            since=due,
        )


@check
def accounts(s: Session, server) -> Iterable[Cause]:
    """For each account's owner: a statement overdue at its account's interval (S1.11.7), and a
    balance the institution (or a loan's servicer) reported that has disagreed for 7 days
    (S1.11, S1.9.4): the accounts the Dashboard checks, each linked to where it is reconciled."""
    from .ledger import expected, reconcile
    from .store.entities.accounts import Account
    from .store.repos import ledger as repo

    today = clock.today()
    rows = s.scalars(
        ordered(
            select(Account).where(Account.deleted == false(), Account.closedOn.is_(None)), "default"
        )
    ).all()
    for a in rows:
        if not reconcile.checked(a.type):
            continue
        where = reconcile.page(a)
        ledger = repo.load(s, a)
        late = expected.overdue(a, ledger.imports, today)
        if late is not None:
            yield Cause(
                # One alert per missing statement: it clears when one covering it arrives.
                key=f"statement:{a.id}:{late.periodEnd.isoformat()}",
                kind="statement-overdue",
                title=Said(
                    "alert.statement-overdue-title", {"account": a.name, "statement": late.name}
                ),
                about=Said(
                    "alert.statement-overdue-about",
                    {
                        "interval": expected.interval(a),
                        "ended": f"{late.periodStart - dt.timedelta(days=1):%b %-d}",
                        "due": f"{late.due:%b %-d}",
                    },
                ),
                user_id=a.ownerId,
                link=where,
                fix="Import a Statement",
                icon="receipt",
                since=dt.datetime.combine(late.due, dt.time(), dt.UTC),
            )
        since = reconcile.mismatch(s, a, ledger)
        if since is not None:
            yield Cause(
                key=f"mismatch:{a.id}",
                kind="reconcile-mismatch",
                title=Said("alert.balance-mismatch-title", {"account": a.name}),
                about=Said("alert.balance-mismatch-about", {"since": since}),
                user_id=a.ownerId,
                link=where,
                fix="Reconcile" if where.endswith("/reconcile") else "See the Balance",
                icon="alert",
                delay=dt.timedelta(days=MISMATCH_DAYS),
            )


@check
def imports_left_out(s: Session, server) -> Iterable[Cause]:
    """For a loan's owner: the rows an import left out, dated before the loan starts, kept
    until they are added or left out for good (S1.9.3). Moving the start opens the terms; once
    it is on or before them, the loan's Overview adds them."""
    from .store.entities.accounts import Account, Import, ImportLeftOut
    from .store.repos import ledger as repo

    rows = s.execute(
        ordered(
            select(Import, Account)
            .join(Account, Account.id == Import.accountId)
            .where(
                Import.deleted == false(),
                Account.deleted == false(),
                Account.closedOn.is_(None),
                Import.id.in_(
                    select(ImportLeftOut.importId).where(ImportLeftOut.deleted == false())
                ),
            ),
            "default",
        )
    ).all()
    for imp, a in rows:
        # Rows are left out only of a loan with terms, which keeps them and its type for good.
        start = repo.loan_start(s, a)
        kept = repo.left_out_of(s, [imp.id])
        owner = s.get(User, a.ownerId)
        made = imp.createdAt.astimezone(ZoneInfo(timezones.zone_for(owner.timeZone)))
        what = {"account": a.name, "rows": len(kept), "made": f"{made:%b %-d}"}
        if any(x.date < start for x in kept):
            title = Said("alert.left-out-before-title", {**what, "start": start})
            link, fix = f"/ui/accounts/{a.id}/settings", "Move Start"
        else:
            title = Said("alert.left-out-title", what)
            link, fix = f"/ui/accounts/{a.id}", "Add Them"
        yield Cause(
            key=f"left-out:{imp.id}",
            kind="import-left-out",
            title=title,
            about=Said(
                "alert.left-out-about",
                {"file": imp.fileName, "added": imp.added, "matched": imp.matched},
            ),
            user_id=a.ownerId,
            link=link,
            fix=fix,
            icon="alert",
            since=imp.createdAt,
        )


def act(a: Alert) -> tuple[str | None, str | None]:
    """The fix made from the alert itself, beside its link: its label and the API path of the
    records it deletes (S12.11.3). Leave Them Out lets an import's kept rows go (S1.9.3)."""
    if a.kind == "import-left-out" and a.resolvedAt is None:
        return "Leave Them Out", f"/imports/{a.causeKey.split(':', 1)[1]}/left-out"
    return None, None


def resolve(s: Session, key: str, resolution: Said) -> None:
    """The open alert of a cause a person just cleared, resolved at once rather than at the
    next run of the checks (S12.11.2)."""
    for a in s.scalars(
        ordered(select(Alert).where(Alert.causeKey == key, Alert.resolvedAt.is_(None)), "default")
    ):
        a.resolvedAt = clock.now()
        said.keep(a, "resolution", resolution)


@check
def statement_values(s: Session, server) -> Iterable[Cause]:
    """For each account's owner: a holding valued from a statement that is stale (S4.3), the
    statement after it overdue, until a newer statement, a price or a sale replaces it. While
    the account's own next statement is overdue (S1.11.7.3), that alert says it: this one is
    for statements that arrive without valuing the holding."""
    from . import valuation
    from .ledger import expected
    from .ledger import types as atypes
    from .store.entities.accounts import Account, Import
    from .store.repos import ledger as repo

    today = clock.today()
    for a in s.scalars(
        ordered(
            select(Account).where(Account.deleted == false(), Account.closedOn.is_(None)), "default"
        )
    ):
        if not atypes.investing(a.type):
            continue
        old = valuation.old_statement(s, repo.load(s, a), today)
        if old is None:
            continue
        imports = s.scalars(
            ordered(
                select(Import).where(Import.accountId == a.id, Import.deleted == false()), "default"
            )
        ).all()
        if expected.overdue(a, imports, today) is not None:
            continue
        yield Cause(
            key=f"statement-value:{a.id}",
            kind="statement-value-old",
            title=Said("alert.stale-valuation-title", {"account": a.name}),
            about=Said("alert.stale-valuation-about", {"old": old}),
            user_id=a.ownerId,
            link=f"/ui/accounts/{a.id}/holdings",
            fix="See the Holdings",
            icon="receipt",
        )


@check
def cash_short(s: Session, server) -> Iterable[Cause]:
    """For each user's active budget, each checking account with recurring payments out whose
    balance, less those expected before its next money in, would fall below zero (S7.6.1)."""
    from . import budgets
    from .budgets import recurring
    from .store.entities.accounts import Account, Transaction
    from .store.entities.budgets import Budget
    from .store.repos import ledger

    today = clock.today()
    for u in s.scalars(
        ordered(
            select(User).where(User.activeBudgetId.is_not(None), User.deleted == false()), "default"
        )
    ):
        b_id = budgets.active_id(s, u.id)
        b = s.get(Budget, b_id) if b_id else None
        if b is None:
            continue
        # The owner's account not shared with this follower counts, named as the budget
        # names every account it counts (S7.1.1, S10.3.4).
        counted = budgets.account_ids(s, b, u.id, today)
        for aid in counted:
            a = s.get(Account, aid)
            if a is None or a.type != "checking":
                continue
            txns = s.scalars(
                ordered(
                    select(Transaction).where(
                        Transaction.accountId == a.id,
                        Transaction.deleted == false(),
                        Transaction.date >= recurring.since(today),
                    ),
                    "oldest first",
                )
            ).all()
            # Transfers count here: a regular top-up is money in, a card payment money out.
            series = recurring.detect([recurring.WithTransfers(t) for t in txns], today)
            found = _dips(series, ledger.load(s, a).balance(today), today)
            if found is None:
                continue
            dip, horizon, paid = found
            # One cause for each who follows the budget, so each is raised the alert (S7.6).
            yield Cause(
                key=f"cash:{b.id}:{a.id}:{u.id}",
                kind="cash-short",
                title=Said("alert.cash-short-title", {"account": a.name, "day": dip.day}),
                about=Said(
                    "alert.cash-short-about",
                    {"paid": "yes" if paid else "no", "horizon": horizon},
                ),
                user_id=u.id,
                link=f"/ui/budgets/{b.id}/recurring",
                fix="See the Recurring Payments",
                icon="bank",
            )


def _dips(series, balance, today: dt.date) -> tuple[dt.date, dt.date, bool] | None:
    """Cash before payday (S7.6.1): the account's balance carried day by day from today, every
    recurring payment out expected before the next money in taken off on its day (a weekly one
    each week, one due today or a few days late today), payments out before money in on the
    same day. Money in is looked for over the next 62 days; with none, the next 31 count. The
    day it first goes below zero (today for one already below), the day money comes in, and
    whether any does; none when it never dips."""
    window = today + dt.timedelta(days=62)
    ins = sorted(d for x in series if x.usual > 0 for d in x.due(today, window))
    horizon = ins[0] if ins else today + dt.timedelta(days=31)
    if balance < 0:
        return today, horizon, bool(ins)
    outs = sorted((d, x.usual) for x in series if x.usual < 0 for d in x.due(today, horizon))
    for day, amount in outs:
        balance += amount
        if balance < 0:
            return day, horizon, bool(ins)
    return None


@check
def projections_behind(s: Session, server) -> Iterable[Cause]:
    """An active projection whose actual balance fell below its baseline's band, as of the end
    of the last month: checked monthly (S6.7.5)."""
    from . import projections
    from .store.entities.projections import Projection

    month_end = clock.today().replace(day=1) - dt.timedelta(days=1)
    for p in s.scalars(
        ordered(
            select(Projection).where(Projection.active, Projection.deleted == false()), "default"
        )
    ):
        if p.baselineAt.date() >= month_end:
            continue
        track = projections.tracking(s, p, p.ownerId, upto=month_end)
        if track and track["status"] == "behind":
            yield Cause(
                key=f"behind:{p.id}",
                kind="projection-behind",
                title=Said("alert.behind-plan-title", {"name": p.name}),
                about=Said("alert.behind-plan-about", {"at": p.baselineAt}),
                user_id=p.ownerId,
                link="/ui/projections",
                fix="See the Plan",
                icon="trend",
            )


@check
def options_expired(s: Session, server) -> Iterable[Cause]:
    """An option past its expiry still open: in the money, or with no close to tell, it waits
    for its owner to say what happened (S3.6)."""
    from . import options
    from .ledger import types as atypes
    from .store.entities.accounts import Account, Instrument
    from .store.repos import ledger as repo

    today = clock.today()
    for a in s.scalars(ordered(select(Account).where(Account.deleted == false()), "default")):
        if not atypes.investing(a.type):
            continue
        for iid in repo.load(s, a).replay().positions():
            c = options.contract_of(s, iid)
            if c is None or c.expiry >= today:
                continue
            inst = s.get(Instrument, iid)
            yield Cause(
                key=f"option-expired:{a.id}:{iid}",
                kind="option-expired",
                title=Said("alert.option-expired-title", {"symbol": options.shown(inst.symbol)}),
                about=Said("alert.option-expired-about", {"account": a.name}),
                user_id=a.ownerId,
                link="/ui/positions/open",
                fix="Record It",
                icon="candles",
            )


EXPIRING_DAYS = 7


@check
def options_expiring(s: Session, server) -> Iterable[Cause]:
    """An option held that expires within a week (S12.11.1.3): to its account's owner, to
    close, roll or let go; it resolves once it is closed or past its expiry."""
    from . import options
    from .ledger import types as atypes
    from .store.entities.accounts import Account, Instrument
    from .store.repos import ledger as repo

    today = clock.today()
    for a in s.scalars(ordered(select(Account).where(Account.deleted == false()), "default")):
        if not atypes.investing(a.type):
            continue
        for iid, qty in repo.load(s, a).replay().positions().items():
            c = options.contract_of(s, iid)
            if c is None or not today <= c.expiry <= today + dt.timedelta(days=EXPIRING_DAYS):
                continue
            inst = s.get(Instrument, iid)
            days = (c.expiry - today).days
            yield Cause(
                key=f"option-expiring:{a.id}:{iid}",
                kind="option-expiring",
                title=Said(
                    "alert.option-expiring-title",
                    {"symbol": options.shown(inst.symbol), "days": days},
                ),
                about=Said(
                    "alert.option-expiring-about",
                    {
                        "quantity": f"{abs(qty).normalize():f}",
                        "side": "short" if qty < 0 else "long",
                        "account": a.name,
                    },
                ),
                user_id=a.ownerId,
                link="/ui/positions/open",
                fix="See It",
                icon="candles",
            )


@check
def pledges_due(s: Session, server) -> Iterable[Cause]:
    """A pledge not yet met (S7.9.5): each month's from its 25th, a yearly one's from December
    1, counted from the period it was set in against what has been given to the organization
    since, recorded or a charitable transaction to its name. It stays until the shortfall is
    made up, or the pledge is changed or cleared."""
    from . import giving
    from .store.entities.giving import Organization

    today = clock.today()
    gifts: dict[tuple[str, int], list[giving.Gift]] = {}
    for o in s.scalars(
        ordered(
            select(Organization).where(Organization.deleted == false(), Organization.pledge > 0),
            "default",
        )
    ):
        # Every pledge has the period it was set in: the database refuses one without.
        given: list[giving.Gift] = []
        for year in range(o.pledgeFrom.year, today.year + 1):
            if (o.ownerId, year) not in gifts:
                gifts[o.ownerId, year] = giving.donations(s, [o.ownerId], year)
            given += gifts[o.ownerId, year]
        unmet = giving.pledge_unmet(o, given, today)
        if not unmet:
            continue
        yield Cause(
            # One alert while the pledge stands as set: changing it starts the count again.
            key=f"pledge:{o.id}:{o.pledgeFrom.isoformat()}",
            kind="pledge-due",
            title=Said("alert.pledge-title", {"name": o.name}),
            about=Said("alert.pledge-about", _period(o.pledgeEvery, unmet[0], unmet[-1], today)),
            user_id=o.ownerId,
            link="/ui/giving/organizations",
            fix="Add Donation",
            icon="heart",
        )


def _period(every: str, first: dt.date, last: dt.date, today: dt.date) -> dict:
    """The months or years a pledge is due for, as its alert's values: *September*, *December
    2025*, *2025*, and *… to …* when more than one is (S7.9.5), each period an entry of the
    table's (S17.3.11)."""

    def one(d: dt.date) -> list:
        if every == "year":
            return [words.entry("entry.pledge-year", year=d.year)]
        now = "yes" if d.year == today.year else "no"
        return [words.entry("entry.month", month=d.month, year=d.year, now=now)]

    return {"first": one(first), "last": one(last), "range": "yes" if first != last else "no"}


@check
def occasions(s: Session, server) -> Iterable[Cause]:
    """A gift plan's occasion inside its lead time with a receiver nothing is bought for yet, to
    each of its givers (S7.7.3)."""
    from . import gifts

    today = clock.today()
    for u in s.scalars(
        ordered(
            select(User).where(
                User.active, User.deleted == false(), User.linkId.is_(None), User.id != ids.SYSTEM
            ),
            "default",
        )
    ):
        for up in gifts.upcoming(s, u.id, today):
            if not up.due:
                continue
            yield Cause(
                key=f"occasion:{u.id}:{up.plan.id}:{up.date.date.isoformat()}",
                kind="occasion",
                title=gifts.title(up),
                about=Said("alert.gift-about", {"missing": gifts.what_is_missing(up)}),
                user_id=u.id,
                link=f"/ui/gifts/plans/{up.plan.id}",
                fix="Plan a Gift",
                icon="gift",
            )


@check
def share_asked(s: Session, server) -> Iterable[Cause]:
    """Someone asked for a private person to be shared (S10.10.3): to whoever added them and
    to the admins, until the person is shared with the asker or no longer private."""
    from . import people
    from .store.entities.core import Activity
    from .store.entities.education import Person

    since = clock.now() - dt.timedelta(days=KEEP_RESOLVED_DAYS)
    for a in s.scalars(
        ordered(
            select(Activity).where(Activity.kind == "person.share-asked", Activity.at > since),
            "default",
        )
    ):
        p = s.get(Person, a.subjectId)
        asker = s.get(User, a.actorId)
        if p is None or p.deleted or not p.private or asker is None or not asker.active:
            continue
        if people.readable(s, asker.id, p.id):
            continue
        for to in {p.ownerId, None}:
            yield Cause(
                key=f"share-asked:{p.id}:{asker.id}:{to or 'admins'}",
                kind="share-asked",
                title=Said("alert.person-asks-title", {"asker": asker.displayName, "name": p.name}),
                about=Said("alert.person-asks-about"),
                user_id=to,
                link="/ui/gifts/people",
                fix="Share",
                icon="share",
                since=a.at,
            )


# ---------- running the checks ----------


def recipients(s: Session, alert: Alert) -> list[User]:
    from .auth.users import admin_ids

    if alert.userId:
        wanted = [alert.userId]
    else:
        # An admin who owns what failed is told once, as its owner (S12.11.2).
        admins = admin_ids(s)
        owners = set(
            s.scalars(
                select(Alert.userId).where(
                    Alert.userId.in_(admins),
                    Alert.causeKey.in_([f"{alert.causeKey}:{a}" for a in admins]),
                    Alert.openedAt.is_not(None),
                    Alert.resolvedAt.is_(None),
                )
            )
        )
        wanted = [a for a in admins if a not in owners]
    return [
        u
        for u in (s.get(User, i) for i in wanted)
        if u is not None and u.active and not u.deleted and u.linkId is None
    ]


def sweep(server) -> list[Alert]:
    """The alerts task, every 15 minutes: the alerts evaluated, then the navigation's counts
    of each user with a page open worked out again, since some move with the clock alone (a
    filing falling due, an occasion entering its lead time), and sent to those whose counts
    changed (S12.1.1.1)."""
    opened = evaluate(server)
    server.recount()
    return opened


def evaluate(server) -> list[Alert]:
    """Run every check in a read transaction, then open, update and resolve alerts, writing
    only what changed (S12.11.2). A check that fails leaves its alerts as they are. Returns the
    alerts that opened."""
    now = clock.now()
    holding: dict[str, Cause] = {}
    failed: set[str] = set()  # the key stems of the checks that failed
    with server.db.read(unscoped="alerts: evaluate") as s:
        for fn in CHECKS:
            try:
                for cause in fn(s, server):
                    holding[cause.key] = cause
            except Exception:
                # A check that fails says nothing: its alerts stay as they are.
                log.exception("the alert check %s failed", fn.__name__)
                failed |= _KEYS[fn.__name__]
        current = [(a.id, a.causeKey, _shown(a), a.openedAt, a.seenSince) for a in _unresolved(s)]
    resolve: list[str] = []
    change: dict[str, tuple[Cause, bool]] = {}
    for alert_id, key, shown, opened_at, seen in current:
        cause = holding.pop(key, None)
        if cause is None:
            if not _held_back(key, failed):
                resolve.append(alert_id)
            continue
        opens = opened_at is None and seen + cause.delay <= now
        if opens or shown != (*_kept(cause.title), *_kept(cause.about), cause.link, cause.fix):
            change[alert_id] = (cause, opens)
    if not (resolve or change or holding):
        return []
    opened: list[Alert] = []
    with server.db.tx(unscoped="alerts: evaluate") as s:
        for alert_id in resolve:
            a = s.get(Alert, alert_id)
            if a is not None and a.resolvedAt is None:
                a.resolvedAt = now
                said.keep(a, "resolution", Said("alert.resolved-cleared"))
        for alert_id, (cause, opens) in change.items():
            a = s.get(Alert, alert_id)
            if a is None or a.resolvedAt is not None:
                continue
            _keep(a, cause)
            if opens and a.openedAt is None:
                a.openedAt = now
                opened.append(a)
        for cause in holding.values():
            since = min(cause.since or now, now)
            a = Alert(
                id=ids.new_id("Alert"),
                kind=cause.kind,
                causeKey=cause.key,
                userId=cause.user_id,
                titleCode="",
                titleText="",
                icon=cause.icon,
                seenSince=since,
                openedAt=now if since + cause.delay <= now else None,
            )
            _keep(a, cause)
            s.add(a)
            if a.openedAt:
                opened.append(a)
        s.flush()
        for a in opened:
            _announce(s, server, a)
        notify = {a.id: [u.id for u in recipients(s, a)] for a in opened}
    for users in notify.values():
        # Its count only, never its title: the screen reads the alert through the API (S12.6).
        server.events.publish("alert", {"count": 1}, users=users)
    return opened


# The stems of the cause keys each check raises: when a check fails, its alerts stay as they
# are and every other check's still resolve (S12.11.2). Kinds can't say whose an alert is:
# several checks raise *source failing*. A key has a stem when it is the stem or starts with
# the stem and a colon.
_KEYS = {
    "price_sources": {"prices"},
    "email": {"mail"},
    "bitcoin_source": {"bitcoin"},
    "linked_servers": {
        "link-broken",
        "link-cert",
        "link",
        "link-key",
        "link-refused",
        "link-refused-by",
        "link-worker",
    },
    "releases_unused": {"release-unused"},
    "backups": {"backups"},
    "reader_sandbox": {"reader-sandbox"},
    "recovery_phrase": {"keys:phrase"},
    "key_rotation": {"keys:rotation"},
    "break_glass": {"keys:break-glass"},
    "accounts": {"statement", "mismatch"},
    "statement_values": {"statement-value"},
    "imports_left_out": {"left-out"},
    "projections_behind": {"behind"},
    "cash_short": {"cash"},
    "bitcoin_certificate": {"bitcoin-certificate"},
    "bitcoin_off_chain": {"off-chain"},
    "connector": {"connector", "connection"},
    "courier": {"courier"},
    "options_expired": {"option-expired"},
    "options_expiring": {"option-expiring"},
    "pledges_due": {"pledge"},
    "occasions": {"occasion"},
    "share_asked": {"share-asked"},
}


def _held_back(key: str, stems: set[str]) -> bool:
    return any(key == stem or key.startswith(stem + ":") for stem in stems)


def _unresolved(s: Session) -> list[Alert]:
    return list(s.scalars(ordered(select(Alert).where(Alert.resolvedAt.is_(None)), "default")))


def _sends(s: Session, server) -> bool:
    """Without SMTP the choice is kept, but nothing is sent (dev mode writes to its folder)."""
    return server.config.dev or bool(settings.get(s, "smtpHost"))


def _announce(s: Session, server, a: Alert) -> None:
    """Email it to those who chose each alert: once, when it opens."""
    if not _sends(s, server):
        return
    from .mail import Email

    for u in recipients(s, a):
        if u.alertEmails != "each" or not u.email:
            continue
        server.services.mailer.send(
            s,
            Email(
                u.email,
                "alert",
                {
                    "name": u.displayName,
                    "title": _text(title_of(a))[:200],
                    "about": _text(about_of(a))[:500],
                    "fix": a.fix or "See It",
                    "link": _where(s, server, a),
                },
            ),
        )
        state = _state(s, a.id, u.id)
        state.emailedAt = clock.now()


def _where(s: Session, server, a: Alert) -> str | None:
    """The alert's place in the app, at the server's address, or none without one."""
    from .mail import address

    base = address(s, server.config)
    return f"{base}{a.link or '/ui/alerts'}" if base else None


def _state(s: Session, alert_id: str, user_id: str) -> AlertState:
    st = s.scalars(
        select(AlertState).where(AlertState.alertId == alert_id, AlertState.userId == user_id)
    ).first()
    if st is None:
        st = AlertState(alertId=alert_id, userId=user_id)
        s.add(st)
    return st


# ---------- what a user sees ----------


def visible(user_id: str, admin: bool):
    """The alerts for one user: their own, and the admins' when they are one, but for those
    they have as the owner of what failed (S12.11.2)."""
    who = Alert.userId == user_id
    if admin:
        who = or_(who, and_(Alert.userId.is_(None), ~_owned(user_id)))
    cutoff = clock.now() - dt.timedelta(days=KEEP_RESOLVED_DAYS)
    return ordered(
        select(Alert, AlertState)
        .outerjoin(AlertState, and_(AlertState.alertId == Alert.id, AlertState.userId == user_id))
        .where(
            who,
            Alert.openedAt.is_not(None),
            or_(Alert.resolvedAt.is_(None), Alert.resolvedAt > cutoff),
        ),
        "default",
    )


def _owned(user_id: str):
    """An admins' alert the user also has as the owner of what failed: a Connection that keeps
    their accounts current, their wallets' explorer or node. The owner's alert has the admins'
    key and the owner's id, and opens and resolves with it."""
    own = aliased(Alert)
    return (
        select(own.id)
        .where(
            own.userId == user_id,
            own.causeKey == Alert.causeKey + f":{user_id}",
            own.openedAt.is_not(None),
            own.resolvedAt.is_(Alert.resolvedAt),
        )
        .exists()
    )


def waiting(s: Session, user_id: str, admin: bool) -> int:
    """The Alerts entry's badge (S12.11.4): the open alerts the user hasn't dismissed."""
    return sum(
        1
        for a, st in s.execute(visible(user_id, admin))
        if a.resolvedAt is None and (st is None or st.dismissedAt is None)
    )


def dismiss(s: Session, user_id: str, admin: bool, alert_id: str) -> bool:
    for a, st in s.execute(visible(user_id, admin)).all():
        if a.id == alert_id and a.resolvedAt is None and (st is None or st.dismissedAt is None):
            st = _state(s, a.id, user_id)
            st.dismissedAt = clock.now()
            return True
    return False


# ---------- the daily summary (S12.11.5) ----------

DIGEST = 100  # the most alerts a summary lists, the rest counted (Courier's alert-digest)


def daily_summaries(server) -> int:
    """For each user on the daily summary, once their day has passed the summary's time:
    the alerts opened since the last one, or nothing on a day without any."""
    from .auth.users import is_admin
    from .mail import Email

    sent = 0
    now = clock.now()
    with server.db.tx(unscoped="alerts: daily summaries") as s:
        if not _sends(s, server):
            return 0
        at = settings.time_of(s, "alertSummaryTime")
        users = s.scalars(
            ordered(
                select(User).where(
                    User.deleted == false(),
                    User.active,
                    User.linkId.is_(None),
                    User.alertEmails == "daily",
                    User.email.is_not(None),
                ),
                "default",
            )
        ).all()
        for u in users:
            zone = ZoneInfo(timezones.zone_for(u.timeZone))
            local = now.astimezone(zone)
            if local.time() < at:
                continue
            if u.alertSummaryAt and u.alertSummaryAt.astimezone(zone).date() >= local.date():
                continue
            since = u.alertSummaryAt or now - dt.timedelta(days=1)
            fresh = [
                a
                for a, st in s.execute(visible(u.id, is_admin(s, u.id))).all()
                if a.openedAt > since and (st is None or st.dismissedAt is None)
            ]
            u.alertSummaryAt = now
            if not fresh:
                continue
            listed = [
                {"title": _text(title_of(a))[:200], "about": _text(about_of(a))[:500]}
                for a in fresh[:DIGEST]
            ]
            server.services.mailer.send(
                s,
                Email(
                    u.email,
                    "alert-digest",
                    {"name": u.displayName, "alerts": listed, "more": len(fresh) - len(listed)},
                ),
            )
            sent += 1
    return sent
