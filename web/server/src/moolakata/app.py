"""The ASGI application: routes, middleware and the server's run-time state."""

import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import errors, middleware, net, paths, ratelimit, settings, static
from .auth.users import Services
from .config import Config
from .events import STREAM_SECONDS, Broker
from .filestore import FileStores
from .jobs import Jobs
from .keys.breakglass import BreakGlass
from .keys.welcome import Phrases
from .links.copy import Copies
from .links.signing import Nonces
from .mail import Mailer
from .store.maintenance import Store
from .tasks import Tasks
from .ui.conventions import Idempotency

log = logging.getLogger("moolakata")


# The room a request has beyond its file for the form around it, in MB: a tuning value no
# requirement names (S13.7.6 names the file's limit). Read at import, so no change to it runs.
FORM_MB = 1  # pragma: no mutate


@dataclass
class Server:
    """Everything a request may reach, built once at start (main.py) and kept on app.state."""

    config: Config
    # None while the server is locked: the phrase has not been entered since it started.
    store: Store | None = None
    version: str = field(default_factory=paths.version)
    # Its build id beside the version, which a linked server matches a release by
    # (S11.10.2): None outside the release image.
    build: str | None = field(default_factory=paths.build)
    ready: bool = False
    # Taken while the phrase is being tried (runtime.unlock); an asyncio.Lock made at start.
    unlocking: Any = None
    # A re-encryption under way at the unlock, before the server serves (S15.7.2): its
    # progress for the locked screen, and why the last unlock failed, if it did.
    reencrypting: Any = None
    unlock_error: str | None = None
    # The event loop the server runs on, and whether it is stopping to start again, locked,
    # for a re-encryption (runtime.restart, S15.7.2).
    loop: Any = None
    restarting: bool = False
    # A new server's welcome: the phrases on offer until one is confirmed (S15.4.4); and a
    # rotation's, offered the same way in Settings › Key Storage (S15.7.1).
    phrases: Phrases = field(default_factory=Phrases)
    rotations: Phrases = field(default_factory=Phrases)
    # The break-glass code a host command asked for, for a lost phrase (S15.5.2).
    break_glass: BreakGlass = field(default_factory=BreakGlass)
    background: set = field(default_factory=set)
    # Backups and re-encryption never run at the same time (S15.7.2).
    maintenance_lock: threading.Lock = field(default_factory=threading.Lock)
    upload_limit: int = 25 * 1024 * 1024
    # The document reader (S9.8.4), started with the server; tests run without one.
    reader: object | None = None
    stream_seconds: float = STREAM_SECONDS
    events: Broker = field(default_factory=Broker)
    tasks: Tasks = field(default_factory=Tasks)
    jobs: Jobs = field(default_factory=Jobs)
    idempotency: Idempotency = field(default_factory=Idempotency)
    guard: net.Guard = field(default_factory=net.Guard)
    # The paired Courier's addresses, from which nothing is answered (S19.3.3).
    courier_addresses: frozenset = frozenset()
    # Dev mode's Courier, a process of its own the server stops as it stops (S19.10.2).
    courier_process: Any = None
    api_limit: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(600, 60))
    upload_rate: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(60, 3600))
    sign_in: ratelimit.SignInGuard = field(default_factory=ratelimit.SignInGuard)
    # Re-authentication, a reset's confirm, sign-up, invitations, an email change's confirm,
    # reactivations and the welcome's admin: 30 in 15 minutes per address. A reset request
    # counts toward the sign-in lockout instead (S13.7.5.1).
    password_asks: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(30, 15 * 60))
    # Nonces of linked servers' calls, so none is accepted twice (S11.1.3).
    link_nonces: Nonces = field(default_factory=Nonces)
    # The paired connector's calls (S18.4.3): its nonces, and 60 calls a minute (S13.7.5.4).
    conn_nonces: Nonces = field(default_factory=Nonces)
    conn_limit: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(60, 60))
    # Calls to /connector that fail their checks, that a stranger's key signs (a pairing), and
    # the hello, 60 a minute per address: never against the key a call names.
    conn_unknown: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(60, 60))
    # Linked servers' calls (S13.7.5.4): 60 a minute per link, counted once a call's
    # signature checks; those that fail their checks, a stranger's join and the hello, 60 a
    # minute per address, never against the key a call names.
    link_limit: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(60, 60))
    link_unknown: ratelimit.Window = field(default_factory=lambda: ratelimit.Window(60, 60))
    # The unlocked linked copies, in memory only (S11.9.3).
    # The folders of files rows name, and who may sweep them (filestore.py).
    files: FileStores = field(default_factory=FileStores)
    copies: Copies = field(default_factory=Copies)
    # SPY's word on whether the share market is shut each day it was asked (S4.4.1), by its
    # Eastern day: in memory alone, so a restart asks it again (prices/quotes.reference).
    market_days: dict = field(default_factory=dict)
    # This server's link key's public half and fingerprint, once worked out (S11.1).
    link_public: tuple[bytes, str] | None = None
    # The navigation's counts each user was last sent, so a write tells only those whose
    # counts it moved (S12.1.1.1); one count at a time, so the last kept is the newest.
    badges_sent: dict[str, dict[str, int]] = field(default_factory=dict)
    badges_lock: threading.Lock = field(default_factory=threading.Lock)
    # Settings › Network as last read: its store, that store's data version then, the ranges.
    _ranges: tuple[Any, int, dict[str, list[str]]] | None = field(
        default=None, init=False, repr=False
    )

    def __post_init__(self) -> None:
        self.jobs = Jobs(
            announce=lambda job: self.events.publish(
                "job", {"id": job.id, "state": job.state}, users=[job.userId]
            )
        )
        self.services = Services(
            self.config, Mailer(self.config, lambda: self.store.db if self.store else None)
        )
        if self.store is not None:
            self.hear_writes()

    def hear_writes(self) -> None:
        """The store's writes tell their readers once committed (`told`): on making the server
        with its store, and again once an unlock opens one."""
        assert self.store is not None
        self.store.db.on_commit = self.told

    def told(self, touched: dict[str, set[str]]) -> None:
        """A write committed (store/written.py): everyone who can read the accounts whose
        transactions it wrote hears `transactions`, everyone an Activity entry it made shows
        to hears `activity`, and those whose navigation counts it moved hear `badges` (S12.6).
        Bare events: each screen asks its own out-of-date check, through the caller's own
        access, what changed for it (S12.20.1.1)."""
        from sqlalchemy import select

        from .store import access_views
        from .store.entities.accounts import Account, Transaction
        from .store.entities.core import Activity

        if touched["kinds"]:
            self.recount()
        if not (touched["accounts"] or touched["txns"] or touched["activity"]):
            return
        with self.db.read(unscoped="the live stream: who reads what a write touched") as s:
            accounts = set(touched["accounts"])
            if touched["txns"]:
                accounts |= set(
                    s.scalars(
                        select(Transaction.accountId).where(Transaction.id.in_(touched["txns"]))
                    )
                )
            readers = self._readers(
                s, access_views.access_table(Account.__mapper__.local_table), accounts
            )
            seers = self._readers(
                s, access_views.access_table(Activity.__mapper__.local_table), touched["activity"]
            )
        if readers:
            self.events.publish("transactions", users=readers)
        if seers:
            self.events.publish("activity", users=seers)

    @staticmethod
    def _readers(s, view, targets: set[str]) -> set[str]:
        """The users a table's access view lets read any of `targets`."""
        from sqlalchemy import select

        if not targets:
            return set()
        return set(s.scalars(select(view.c.userId).where(view.c.targetId.in_(targets))))

    def badges(self, caller) -> dict[str, int]:
        """The navigation's counts (S12.1.1.1), sent on the live stream. Keys are the entries'
        labels, lowercased."""
        if self.store is None:
            return {}
        from . import badges

        with self.badges_lock:
            counts = badges.counts(self, caller.id, caller.admin)
            self.badges_sent[caller.id] = counts
        return counts

    def recount(self) -> None:
        """A write that may move the navigation's counts: each user with a page open whose
        counts moved since they were last sent hears `badges` (S12.6)."""
        from . import badges
        from .auth.users import is_admin

        users = sorted(self.events.users())
        if not users:
            return
        with self.db.read(unscoped="the live stream: who is an admin, for their counts") as s:
            admins = {u for u in users if is_admin(s, u)}
        moved = []
        with self.badges_lock:
            for u in users:
                counts = badges.counts(self, u, u in admins)
                if self.badges_sent.get(u) != counts:
                    self.badges_sent[u] = counts
                    moved.append(u)
        if moved:
            self.events.publish("badges", {}, users=moved)

    def import_cap(self) -> int:
        """The largest file the connector may post: Settings › Imports' size (S16.8), with the
        form around it."""
        if self.store is None:
            return self.upload_limit
        with self.db.read(unscoped="app: import cap") as s:
            mb = settings.get(s, "importMaxMb")
        return (mb + FORM_MB) * 1024 * 1024

    def session_user(self, token: str) -> str | None:
        """Whose live session a token is, read before an upload's body is."""
        from .auth import sessions

        if self.store is None:
            return None
        with self.db.read(unscoped="uploads: whose session an upload is") as s:
            found = sessions.find(s, token)
            return found.session.userId if found is not None and not found.ended else None

    def upload_cap(self) -> int:
        """The largest upload a request may carry: the larger of the import and document size
        limits in Settings (S13.7.6)."""
        if self.store is None:
            return self.upload_limit
        with self.db.read(unscoped="app: upload cap") as s:
            mb = max(settings.get(s, "importMaxMb"), settings.get(s, "documentMaxMb"))
        # A file of the limit, with the form around it.
        return (mb + FORM_MB) * 1024 * 1024

    def network_ranges(self) -> dict[str, list[str]]:
        """Settings › Network (S16.14), as they are for this request. Asked for every request,
        a page's files included, on the event loop: so read again only once a write has
        committed (`Database.version`), not a transaction each time, which held up every
        request behind it and left a page's files waiting under load (See GH #998)."""
        if self.store is None:
            return {}
        db = self.db
        version = db.version()
        held = self._ranges
        if held is not None and held[0] is db and held[1] == version:
            return held[2]
        with db.read(unscoped="app: network ranges") as s:
            ranges = {
                "app": settings.get(s, "networkAppRanges"),
                "link": settings.get(s, "networkLinkRanges"),
                "connector": settings.get(s, "networkConnectorRanges"),
            }
        # Read after the version: a write committed in between is read already, or moves it.
        self._ranges = (db, version, ranges)
        return ranges

    def session_max_age(self) -> int:
        if self.store is None:
            return settings.DEFINITIONS["sessionAbsoluteMinutes"].default * 60
        with self.db.read(unscoped="app: session max age") as s:
            return int(settings.span(s, "sessionAbsoluteMinutes").total_seconds())

    @property
    def db(self):
        assert self.store is not None, "this server was made without a database"
        return self.store.db

    @property
    def keys(self):
        assert self.store is not None
        return self.store.keys.keys

    def http(self) -> net.Client:
        """A client for outbound calls, behind the egress guard (S13.5)."""
        return net.Client(self.guard)


def create_app(server: Server) -> FastAPI:
    # An upload is held in memory, never spooled to a temporary file (S13.7.6): uploads stop
    # at Settings' size, at most 100 MB, well inside this.
    from starlette.formparsers import MultiPartParser

    # How far above the largest upload is a tuning value no requirement names.
    MultiPartParser.spool_max_size = 128 * 1024 * 1024  # pragma: no mutate
    app = FastAPI(
        title="MoolaKata",
        version=server.version,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
    )
    app.state.server = server
    errors.install(app)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        """`ok` once unlocked and ready; `uninitialized` until the welcome makes the key
        (S15.4.4), `locked` until the phrase is entered (S15.4.3), and `starting` in between:
        all 503, which an uptime monitor reports. It answers any address, so it names no
        release (S13.6)."""
        status = (
            "ok"
            if server.ready
            else "re-encrypting"
            if server.reencrypting is not None
            else "starting"
            if server.store is not None
            else "locked"
            if server.config.keyring_path.exists()
            else "uninitialized"
        )
        return JSONResponse(
            {"status": status},
            status_code=200 if server.ready else 503,
            headers={"Cache-Control": "no-store"},
        )

    from .ui import (
        accounts,
        activity,
        alerts,
        budgets,
        categories,
        connections,
        dashboard,
        documents,
        education,
        gifts,
        giving,
        imports,
        items,
        linked,
        links,
        loans,
        options,
        people,
        portfolios,
        positions,
        prices,
        profile,
        projections,
        reimbursements,
        rules,
        save,
        session,
        sharing,
        strategies,
        tags,
        taxes,
        taxpanels,
        tokens,
        transactions,
        unlock,
        users,
        wallets,
        watchlist,
        welcome,
    )
    from .ui import (
        connector as connector_settings,
    )
    from .ui import (
        courier as courier_settings,
    )
    from .ui import settings as settings_routes

    for module in (
        unlock,
        welcome,
        session,
        users,
        profile,
        tokens,
        settings_routes,
        links,
        connector_settings,
        courier_settings,
        connections,
        linked,
        accounts,
        transactions,
        categories,
        tags,
        rules,
        imports,
        prices,
        watchlist,
        sharing,
        portfolios,
        positions,
        strategies,
        options,
        wallets,
        activity,
        alerts,
        budgets,
        reimbursements,
        documents,
        projections,
        loans,
        items,
        education,
        people,
        gifts,
        giving,
        taxes,
        taxpanels,
        dashboard,
        save,
    ):
        app.include_router(module.router)
    from . import mcp
    from .connector import routes as connector_routes
    from .links import routes as link_routes

    app.include_router(mcp.router)
    app.include_router(link_routes.router)
    app.include_router(connector_routes.router)
    # Last: its catch-alls answer for paths no route above has.
    app.include_router(static.router(static.Static(server.version, server.config.dev)))

    # The last added runs first: the quiet end of a request whose client left (S13.7.9), the
    # client's address, then the log, the headers, the address ranges (inside the log and the
    # headers, so their 404 has both: S13.7.7, S13.7.9), the Origin check, the body limit, and
    # last the gate that answers for a locked server.
    # Until it is ready the server is locked (no store) or starting (the store open, the rest of
    # the unlock still running, S13.6). A test's bare server (no store, ready) is open.
    app.add_middleware(middleware.Confirmations)
    app.add_middleware(middleware.Created)
    app.add_middleware(
        middleware.Locked,
        state=lambda: None if server.ready else "locked" if server.store is None else "starting",
    )
    app.add_middleware(middleware.SessionCookie, max_age=server.session_max_age)
    app.add_middleware(
        middleware.BodyLimit,
        upload_limit=server.upload_cap,
        import_limit=server.import_cap,
        session_user=server.session_user,
    )
    app.add_middleware(middleware.OriginCheck)
    app.add_middleware(
        middleware.AddressRanges,
        ranges=server.network_ranges,
        refused=lambda: server.courier_addresses,
    )
    app.add_middleware(middleware.SecurityHeaders, tls=server.config.mode == "tls")
    app.add_middleware(middleware.AccessLog)
    app.add_middleware(
        middleware.ClientAddress, mode=server.config.mode, trusted=server.config.trusted_proxies
    )
    app.add_middleware(middleware.ClientGone)
    return app
