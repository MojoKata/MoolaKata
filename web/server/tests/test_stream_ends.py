"""The live stream's own ends (requirements S12.6): it ends at its deadline, from that
instant on, a keepalive in between keeps it going, and once it ends its page is told nothing
more."""

import asyncio
from types import SimpleNamespace

from moolakata.events import Broker
from moolakata.ui import stream as live


async def _ok():
    return None


async def _first(chunks, n: int) -> list[bytes]:
    """At most `n` chunks, so a stream that never ends fails the test instead of hanging."""
    out = []
    async for chunk in chunks:
        out.append(chunk)
        if len(out) == n:
            break
    return out


def test_a_stream_ends_at_its_deadline_and_its_page_is_told_nothing_after(monkeypatch):
    """S12.6: a stream ends once its time is up, at that instant (the browser opens another),
    and an event published after it ended waits for no one."""
    # The stream's clock stands still, so its deadline is reached exactly as it starts.
    monkeypatch.setattr(live, "time", SimpleNamespace(monotonic=lambda: 100.0))

    async def scenario():
        broker = Broker()
        broker.bind(asyncio.get_running_loop())
        sub = broker.subscribe("User_a", "h1")
        out = await _first(live.stream(broker, sub, {}, _ok, seconds=0, keepalive=5), 4)
        broker.publish("prices", {"asOf": "x"}, ["User_a"])
        return out, sub.queue.qsize()

    out, queued = asyncio.run(scenario())
    assert [c.split(b"\n")[0] for c in out] == [b"retry: 3000", b"event: hello"]
    assert queued == 0


def test_a_keepalive_is_a_comment_and_the_stream_goes_on_after_it():
    """S12.6: a quiet stream sends a keepalive the page ignores, and carries on with what
    comes next until its session ends."""

    async def scenario():
        broker = Broker()
        broker.bind(asyncio.get_running_loop())
        sub = broker.subscribe("User_a", "h1")
        asked = []

        async def session_ended():
            # Asked at each keepalive: the first time an event comes in meanwhile, the
            # second time the session has ended.
            asked.append(1)
            if len(asked) == 1:
                broker.publish("prices", {"asOf": "x"}, ["User_a"])
                return None
            return "signed-out"

        chunks = live.stream(broker, sub, {}, session_ended, seconds=30, keepalive=0.01)
        return await _first(chunks, 6)

    out = asyncio.run(scenario())
    assert len(out) == 5, out
    keepalive = out[2]
    # An SSE comment line, which EventSource skips: it starts with a colon, ends the block.
    assert (
        keepalive.startswith(b":") and keepalive.endswith(b"\n\n") and keepalive.count(b"\n") == 2
    )
    assert out[3:] == [
        b'event: prices\ndata: {"asOf": "x"}\n\n',
        b'event: session\ndata: {"state": "signed-out"}\n\n',
    ]
