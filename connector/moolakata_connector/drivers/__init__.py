"""Drivers (requirements S18.1.1, S18.8): one per institution or method. Each declares the
hosts it talks to, the credential fields it needs and how often it runs, and turns what its
institution offers into files MoolaKata already imports, posted for one account. A driver whose
host its owner names (OFX Direct Connect) binds each credential to that host when it is filed
(S18.7.3), so a changed setting can never send a password elsewhere."""

from dataclasses import dataclass, field

from .. import texts


@dataclass
class Account:
    """An account whose sync names this Connection, as MoolaKata reports it."""

    id: str
    sync_account: str | None  # "Individual ••4417": the institution account's name and last 4
    formats: list[str]

    @property
    def last4(self) -> str | None:
        s = (self.sync_account or "").strip()
        return s[-4:] if s[-4:].isdigit() else None


@dataclass
class File:
    account_id: str
    name: str
    data: bytes
    fmt: str  # ofx, csv or statement


@dataclass
class Result:
    state: str = "ok"  # ok, needs-sign-in, failing
    # What the run came to, by its code of the table and its values (S17.3.11): what the
    # Connection reports (protocol §4.2).
    code: str | None = None
    values: dict = field(default_factory=dict)
    found: list[dict] = field(default_factory=list)  # [{name, last4}] the driver found
    files: list[File] = field(default_factory=list)
    sign_in: str | None = None  # an address the owner must open (S18.7.1)
    credentials: dict | None = None  # changed credentials to keep (a refreshed token)


class Failed(texts.Coded):
    """A driver's run that cannot go on, by the code of the one problem it is."""


class SignInRefused(Failed):
    """The institution refused the sign-in, or it must be made again: the owner signs in."""


class Driver:
    name = "driver"
    hosts: tuple[str, ...] = ()  # the only hosts it may reach
    needs: tuple[str, ...] = ()  # credential fields
    interval = 24 * 3600  # seconds between runs

    def hosts_for(self, settings: dict) -> tuple[str, ...]:
        """The hosts this Connection reaches: the declared ones, or one its owner named."""
        return self.hosts

    def binds(self, settings: dict) -> str | None:
        """The host a credential is bound to when filed (S18.7.3): the one the owner named,
        for a driver with no host of its own; None for a driver whose hosts are fixed."""
        return None

    def sign_in(self, settings: dict) -> str | None:
        """An address the owner must sign in at before credentials exist (S18.7.1)."""
        return None

    def run(
        self, settings: dict, credentials: dict | None, accounts: list[Account], http
    ) -> Result:
        raise NotImplementedError


def registry() -> dict[str, Driver]:
    """Every driver: each fetches from an institution; what nothing can fetch is downloaded and
    uploaded by its owner (S18.9)."""
    from .ofx_direct import OfxDirect
    from .schwab import Schwab

    return {d.name: d for d in (OfxDirect(), Schwab())}
