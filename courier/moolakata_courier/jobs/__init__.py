"""Courier's jobs (requirements S19.7): each a module here that registers its call with
`calls.register`, naming the hosts it reaches (docs/courier-protocol.md §4.6 says how a job is
added): prices (S19.7.1)."""

from . import prices  # noqa: F401 - registers its call
