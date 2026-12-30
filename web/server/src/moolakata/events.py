"""The live stream (requirements S12.6): one Server-Sent Events stream per open page. It
carries what changed (a kind and a fingerprint or count), never data: the screen reloads
through its usual routes, which apply the caller's shares.

Background tasks run in threads, so `publish` may be called from any thread.
"""

import asyncio
import contextlib
import logging
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import exactjson

log = logging.getLogger("moolakata.events")

STREAM_SECONDS = 4 * 60
KEEPALIVE_SECONDS = 20


@dataclass(frozen=True)
class Event:
    kind: str
    data: dict = field(default_factory=dict)

    def encode(self) -> bytes:
        return (
            f"event: {self.kind}\ndata: {exactjson.dumps(self.data, sort_keys=True)}\n\n".encode()
        )


@dataclass(eq=False)
class Subscriber:
    user_id: str
    session_hash: str
    # The session's token its checks read (S12.6), moved on with `follow`.
    token: str | None = None
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=256))
    closed: bool = False


class Broker:
    def __init__(self) -> None:
        self._subs: set[Subscriber] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.stopping = False

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, user_id: str, session_hash: str, token: str | None = None) -> Subscriber:
        sub = Subscriber(user_id, session_hash, token)
        with self._lock:
            self._subs.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        with self._lock:
            self._subs.discard(sub)

    def _deliver(
        self,
        event: Event,
        users: frozenset[str] | None,
        session_hash: str | None,
        spare: str | None = None,
    ) -> None:
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            if users is not None and sub.user_id not in users:
                continue
            if session_hash is not None and sub.session_hash != session_hash:
                continue
            if spare is not None and sub.session_hash == spare:
                continue
            try:
                sub.queue.put_nowait(event)
            except asyncio.QueueFull:
                # A page that stopped reading: end its stream; the browser reconnects.
                sub.closed = True

    def publish(
        self,
        kind: str,
        data: dict | None = None,
        users: Iterable[str] | None = None,
        session_hash: str | None = None,
        spare: str | None = None,
    ) -> None:
        """Tell every stream (or those of the users named) that something changed; `spare`, a
        session whose streams aren't told."""
        event = Event(kind, data or {})
        audience = None if users is None else frozenset(users)
        loop = self._loop
        if loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(event, audience, session_hash, spare)
        elif not loop.is_closed():
            with contextlib.suppress(RuntimeError):  # the loop closed as the server stopped
                loop.call_soon_threadsafe(self._deliver, event, audience, session_hash, spare)

    def follow(self, old_hash: str, new_hash: str, token: str) -> None:
        """A session replaced by a fresh one (S13.7.1): its streams go on as the fresh one's, so
        their next check reads it, never the old one ended."""
        with self._lock:
            for sub in self._subs:
                if sub.session_hash == old_hash:
                    sub.session_hash, sub.token = new_hash, token

    def end_session(self, session_hash: str, reason: str) -> None:
        """A session ended (signed out, disabled): its streams say so and close."""
        self.publish("session", {"state": reason}, session_hash=session_hash)

    def end_user(self, user_id: str, reason: str, keep: str | None = None) -> None:
        """Every session of the user ended: its streams say so and close, but those of `keep`,
        the session the browser that ended them goes on with (S13.7.1)."""
        self.publish("session", {"state": reason}, users=[user_id], spare=keep)

    async def close_all(self) -> None:
        """On stopping: every stream ends, so requests in flight can finish (S13.6)."""
        self.stopping = True
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            sub.closed = True
            with contextlib.suppress(asyncio.QueueFull):
                sub.queue.put_nowait(Event("closing"))

    def count(self) -> int:
        with self._lock:
            return len(self._subs)

    def users(self) -> set[str]:
        """The users with a stream open."""
        with self._lock:
            return {sub.user_id for sub in self._subs}
