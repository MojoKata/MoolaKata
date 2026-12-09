"""The live stream's events (requirements S12.6): written the same way every time, and told
to exactly the streams they name, whether published on the server's loop or from a
background task's thread."""

import asyncio

from moolakata.events import Broker, Event
from moolakata.ui.stream import stream

# Streams in numbers on each side: a set's order is its own, so a stream skipped is as likely
# before as after one told, and an event that stops at the first one skipped is seen to.
MANY = 20


def _streams(broker: Broker, user: str, session: str, n: int = MANY) -> list:
    return [broker.subscribe(user, session) for _ in range(n)]


def _told(streams: list) -> list[int]:
    return [s.queue.qsize() for s in streams]


def test_an_events_data_is_written_in_key_order():
    """The same change reads the same on the stream, whatever order its data was made in."""
    event = Event("prices", {"b": 1, "a": 2})
    assert event.encode() == b'event: prices\ndata: {"a": 2, "b": 1}\n\n'


def test_on_the_loop_an_event_reaches_every_stream_of_the_users_and_session_it_names():
    """Published on the server's loop, an event for some users reaches each of their streams
    and no other user's; one for a session, each of that session's streams and no other's."""

    async def scenario():
        broker = Broker()
        broker.bind(asyncio.get_running_loop())
        a, b = _streams(broker, "User_a", "h1"), _streams(broker, "User_b", "h2")
        broker.publish("prices", users=["User_a"])
        users = _told(a), _told(b)
        broker.end_session("h2", "signed-out")
        return users, (_told(a), _told(b))

    users, session = asyncio.run(scenario())
    assert users == ([1] * MANY, [0] * MANY)
    assert session == ([1] * MANY, [1] * MANY)


def _from_a_thread(publish) -> tuple[Broker, list, list, list]:
    """`publish` called off the loop, as a background task does: the loop runs what it was
    handed. Streams: User_a's session h1, User_a's h2, User_b's h3."""
    loop = asyncio.new_event_loop()
    try:
        broker = Broker()
        broker.bind(loop)
        h1 = _streams(broker, "User_a", "h1")
        h2 = _streams(broker, "User_a", "h2")
        h3 = _streams(broker, "User_b", "h3")
        publish(broker)
        assert _told(h1 + h2 + h3) == [0] * (3 * MANY), "handed to the loop, not delivered"
        # One turn of the loop runs what was handed to it, and nothing waits for time.
        loop.call_soon(loop.stop)
        loop.run_forever()
    finally:
        loop.close()
    return broker, _told(h1), _told(h2), _told(h3)


def test_off_the_loop_an_event_for_a_session_reaches_only_its_streams():
    _, h1, h2, h3 = _from_a_thread(lambda b: b.end_session("h1", "signed-out"))
    assert (h1, h2, h3) == ([1] * MANY, [0] * MANY, [0] * MANY)


def test_off_the_loop_a_users_end_spares_the_session_kept():
    """S13.7.1: a user's sessions are ended from wherever the change was made, the session
    the browser goes on with spared."""
    _, h1, h2, h3 = _from_a_thread(lambda b: b.end_user("User_a", "signed-out", keep="h1"))
    assert (h1, h2, h3) == ([0] * MANY, [1] * MANY, [0] * MANY)


def test_an_event_published_as_the_loop_closes_goes_nowhere_and_raises_nothing():
    """The loop may close between its check and the hand-over as the server stops (S13.6):
    a background task's publish then simply goes nowhere. The loop is a stand-in, as the
    moment can't be reached otherwise: open when asked, closed when handed the event."""

    class Closing:
        def is_closed(self) -> bool:
            return False

        def call_soon_threadsafe(self, *args) -> None:
            raise RuntimeError("Event loop is closed")

    broker = Broker()
    broker.bind(Closing())
    sub = broker.subscribe("User_a", "h1")
    broker.publish("prices")
    assert sub.queue.empty()


async def _ok() -> None:
    return None


async def _read(broker: Broker, sub) -> list[str]:
    """What a page reads on its stream, bounded so a stream that doesn't end can't hold the
    test: one that should end does so at once."""
    return [c.decode() async for c in stream(broker, sub, {}, _ok, seconds=1)]


def test_a_users_end_tells_each_of_their_streams_why_and_ends_it():
    """S13.7.1: a user disabled or their password changed: each stream of theirs is told its
    session ended and why, and ends; another user's streams are told nothing."""

    async def scenario():
        broker = Broker()
        broker.bind(asyncio.get_running_loop())
        first, *rest = _streams(broker, "User_a", "h1", 3)
        other = _streams(broker, "User_b", "h2", 3)
        broker.end_user("User_a", "disabled")
        read = await _read(broker, first)
        return read, [s.queue.get_nowait() for s in rest], _told(other)

    read, rest, other = asyncio.run(scenario())
    assert read[2:] == ['event: session\ndata: {"state": "disabled"}\n\n']
    assert rest == [Event("session", {"state": "disabled"})] * 2
    assert other == [0] * 3


def test_on_stopping_every_stream_ends_even_one_that_stopped_reading():
    """S13.6: as the server stops, every stream is told it is closing and ends, so requests
    in flight can finish; a page that stopped reading (its queue full) is ended without
    being told, and the rest are still told. A stream begun after says hello only."""

    async def scenario():
        broker = Broker()
        broker.bind(asyncio.get_running_loop())
        reading = _streams(broker, "User_a", "h1", 2)
        full = broker.subscribe("User_a", "h2")
        while not full.queue.full():
            full.queue.put_nowait(Event("prices"))
        await broker.close_all()
        told = [s.queue.get_nowait() for s in reading]
        late = broker.subscribe("User_a", "h3")
        broker.publish("prices", session_hash="h3")
        return broker, [*reading, full], told, await _read(broker, late)

    broker, subs, told, late = asyncio.run(scenario())
    assert broker.stopping is True
    assert [s.closed for s in subs] == [True] * 3
    assert told == [Event("closing")] * 2
    assert subs[2].queue.full()
    assert [c.split("\n")[0] for c in late] == ["retry: 3000", "event: hello"]
