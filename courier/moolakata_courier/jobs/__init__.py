"""Courier's jobs (requirements S19.7): each a module here that registers its call with
`calls.register`, naming the hosts it reaches (docs/courier-protocol.md §4.6 says how a job is
added). Mail is here; prices, bitcoin and a release's files come with their own changes."""

from . import mail  # noqa: F401
