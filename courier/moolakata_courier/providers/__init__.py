"""Courier's price providers (requirements S4.2, S19.7.1): one module a source, each registering
itself, so adding a source is adding a module here, and its declaration on the server, which a
test holds to this one. The server's own sources that make no call (manual prices, dev mode's
stub) stay on the server."""

from . import cboe, coinbase, massive, tiingo  # noqa: F401 - each module registers its provider
from .base import PROVIDERS, Provider

__all__ = ["PROVIDERS", "Provider"]
