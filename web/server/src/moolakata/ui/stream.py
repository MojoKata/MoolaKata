"""The body of GET /ui/api/events (requirements S12.6)."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable

from ..events import KEEPALIVE_SECONDS, STREAM_SECONDS, Broker, Event, Subscriber

# Whether the session is still good, without touching its idle time: None when it is, or why
# it ended ("signed-out", "expired", "disabled").
SessionCheck = Callable[[], Awaitable[str | None]]
# The request's ASGI receive, which says `http.disconnect` once the browser has closed it.
Receive = Callable[[], Awaitable[dict]]


async def _gone(sub: Subscriber, receive: Receive) -> None:
    """Ends the stream the moment its browser closes it (S12.6). A server on ASGI 2.4 or later
    (Hypercorn 0.19) leaves noticing a disconnect to the app, and Starlette then only learns of
    it at its next write: up to a keepalive later, a stream cancelled every page load would run
    on for as long, each with its checks. Its queue's `closing` wakes the stream's wait."""
    while (await receive())["type"] != "http.disconnect":
        pass
    sub.closed = True
    with contextlib.suppress(asyncio.QueueFull):  # a full queue wakes the wait as well
        sub.queue.put_nowait(Event("closing"))


async def stream(
    broker: Broker,
    sub: Subscriber,
    hello: dict,
    session_ended: SessionCheck,
    seconds: float = STREAM_SECONDS,
    keepalive: float = KEEPALIVE_SECONDS,
    receive: Receive | None = None,
) -> AsyncIterator[bytes]:
    watch = asyncio.ensure_future(_gone(sub, receive)) if receive is not None else None
    try:
        yield b"retry: 3000\n\n"
        yield Event("hello", hello).encode()
        deadline = time.monotonic() + seconds
        while not sub.closed and not broker.stopping:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                event = await asyncio.wait_for(sub.queue.get(), timeout=min(keepalive, left))
            except TimeoutError:
                ended = await session_ended()
                if ended:
                    yield Event("session", {"state": ended}).encode()
                    break
                yield b": keepalive\n\n"
                continue
            if event.kind == "closing":
                break
            yield event.encode()
            if event.kind == "session":
                break
    finally:
        if watch is not None:
            watch.cancel()
        broker.unsubscribe(sub)
