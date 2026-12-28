"""The calls the server makes of Courier past pairing (docs/courier-protocol.md §4): each one
signed POST to `/courier/v1/<name>`, kept here by its name. The core registers its own
(`status`, `unlock`, `credential`, `unpair`); a job's PR adds its job the same way, in a module
of `jobs/` that `jobs/__init__.py` imports, naming the hosts it reaches, so the guard lets it
reach those and no other (S19.1.2, S19.3.4).

A job's `run` takes the Courier and the call's JSON object and answers a JSON object, or raises
`Refused` with the job's own code; a job that carries files answers `Streamed` instead, its
files passed on as they arrive and never kept (S19.7.4, courier-protocol.md §4.7.4). Its last
call and outcome are kept in memory and shown in `status` (S19.8): `ok`, the code of its
refusal, or an answer's own `_outcome` (mail's `try-again`), which is not sent. Nothing it
carried is kept or logged but what its job keeps (S19.7)."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field


@dataclass
class Streamed:
    """A job's answer of files (courier-protocol.md §4.7.4): `head`, a JSON object naming each
    file and its length in `files`, then `parts`, every file's bytes in that order as they
    arrive. `close` is called once the answer ends, whole or not, to let go of what it reads."""

    head: dict
    parts: Iterable[bytes]
    close: Callable[[], None] = field(default=lambda: None)


@dataclass(frozen=True)
class Call:
    name: str
    run: Callable[..., dict]
    # Answered while Courier is locked: only what needs no store.
    when_locked: bool = False
    # A job: one that reaches hosts for the server, its last call and outcome in `status`.
    job: bool = False
    # The hosts a job's call may reach, from its body, and those of them an admin typed (which
    # may be private addresses, S19.3.4).
    hosts: Callable[[dict], frozenset[str]] | None = None
    typed: Callable[[dict], frozenset[str]] | None = None
    # What a job's limits stand at, from the store, for `status` while unlocked (S19.8): mail's
    # daily send cap.
    limits: Callable[..., dict] | None = None


CALLS: dict[str, Call] = {}


def register(call: Call) -> Call:
    if call.name in CALLS or call.name in ("hello", "pair"):
        raise ValueError(f"the call {call.name} is already Courier's")
    if call.job and call.hosts is None:
        raise ValueError(f"the job {call.name} names no hosts")
    CALLS[call.name] = call
    return call
