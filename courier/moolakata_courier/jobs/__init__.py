"""Courier's jobs (requirements S19.7): each a module here that registers its call with
`calls.register`, naming the hosts it reaches (docs/courier/protocol.md §4.6 says how a job is
added): prices (S19.7.1), bitcoin (S19.7.2), mail (S19.7.3) and a release's files (S19.7.4). A
job's parts (its encodings, dev mode's stub) are modules that register nothing."""

from . import (
    bitcoin,  # noqa: F401
    mail,  # noqa: F401
    prices,  # noqa: F401
    release,  # noqa: F401
)
