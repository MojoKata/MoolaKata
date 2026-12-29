"""The certificate Courier serves (requirements S19.3.1, S19.5.2): made at its first start in
`tls/`, self-signed, good for 825 days, and made again with the same key within 30 days of its
end, so the server's pin, the SHA-256 of its public key, holds across the renewal (S19.5.3). Its
page is served with it too (S19.5.6), so it is there before any pairing. It names `courier`, the
compose files' name, and each name in `MOOLAKATA_COURIER_NAMES`, the addresses a Courier
installed on its own is reached at; a change to them signs it again with the same key, so the
pin holds then too."""

import datetime as dt
import hashlib
import ipaddress
import os
import re
import ssl
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

DAYS = 825
RENEW_DAYS = 30
NAME = "courier"
NAMES_ENV = "MOOLAKATA_COURIER_NAMES"
LABEL = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)")


def usable(name: str) -> bool:
    """A name the certificate can carry (S19.3.1): an IP address without a zone, or a host name
    of letters, numbers and hyphens (an international one in its xn-- form), at most 253 long."""
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        labels = name.removesuffix(".").split(".")
        return len(name) <= 253 and all(LABEL.fullmatch(x) for x in labels)
    return getattr(ip, "scope_id", None) is None


def names_from(env=os.environ) -> tuple[str, ...]:
    """The names `MOOLAKATA_COURIER_NAMES` gives, comma separated; ValueError for one that is no
    host name or IP address, so Courier refuses to start rather than serve a certificate that
    names it wrongly."""
    names = tuple(n.strip() for n in env.get(NAMES_ENV, "").split(","))
    names = tuple(n for n in names if n)
    for n in names:
        if not usable(n):
            raise ValueError(f"{NAMES_ENV} names {n!r}: not a host name or an IP address")
    return names


def _wanted(names) -> list[str]:
    return sorted({NAME, *names})


def _san(name: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(name))
    except ValueError:
        return x509.DNSName(name)


def named(cert: x509.Certificate) -> list[str]:
    """The names a certificate carries, sorted."""
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return sorted(str(getattr(n, "value", n)) for n in san)


def key_fingerprint(public) -> str:
    """The pin: the SHA-256 of the key's SubjectPublicKeyInfo, in hex, as the server pins a
    certificate of a server's own."""
    spki = public.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return hashlib.sha256(spki).hexdigest()


def _write(path: Path, data: bytes, mode: int) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _sign(key: ec.EllipticCurvePrivateKey, now: dt.datetime, names=()) -> x509.Certificate:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, NAME)])
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=DAYS))
        .add_extension(
            x509.SubjectAlternativeName([_san(n) for n in _wanted(names)]), critical=False
        )
        .sign(key, hashes.SHA256())
    )


def ensure(folder: Path, names=()) -> str:
    """The certificate kept, or a new one when there is none; answers its key's fingerprint. One
    kept that names other names than `names` asks is signed again with its own key."""
    try:
        key = serialization.load_pem_private_key((folder / "key.pem").read_bytes(), None)
        cert = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
    except FileNotFoundError, ValueError:
        return make(folder, names=names)
    if key_fingerprint(key.public_key()) != key_fingerprint(cert.public_key()):
        return make(folder, names=names)  # a stop between the two writes: made again whole
    if named(cert) != _wanted(names):
        assert isinstance(key, ec.EllipticCurvePrivateKey)
        _resign(folder, key, dt.datetime.now(dt.UTC), names)
    return key_fingerprint(cert.public_key())


def make(folder: Path, now: dt.datetime | None = None, names=()) -> str:
    """A new key and its certificate; answers the key's fingerprint."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    cert = _sign(key, now or dt.datetime.now(dt.UTC), names)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _write(folder / "key.pem", pem, 0o600)
    _write(folder / "cert.pem", cert.public_bytes(serialization.Encoding.PEM), 0o600)
    return key_fingerprint(key.public_key())


def renew(folder: Path, now: dt.datetime | None = None, names=()) -> bool:
    """The certificate signed again with its own key once it is within 30 days of its end, or
    when it names other names than `names` asks; True when it was. A folder without one is left
    as it is."""
    now = now or dt.datetime.now(dt.UTC)
    try:
        cert = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
        key = serialization.load_pem_private_key((folder / "key.pem").read_bytes(), None)
    except FileNotFoundError:
        return False
    near = cert.not_valid_after_utc - now <= dt.timedelta(days=RENEW_DAYS)
    if not near and named(cert) == _wanted(names):
        return False
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    _resign(folder, key, now, names)
    return True


def _resign(folder: Path, key: ec.EllipticCurvePrivateKey, now: dt.datetime, names) -> None:
    pem = _sign(key, now, names).public_bytes(serialization.Encoding.PEM)
    _write(folder / "cert.pem", pem, 0o600)


def exists(folder: Path) -> bool:
    return (folder / "cert.pem").exists() and (folder / "key.pem").exists()


def context(folder: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(folder / "cert.pem", folder / "key.pem")
    return ctx


def forget(folder: Path) -> None:
    for name in ("cert.pem", "key.pem"):
        (folder / name).unlink(missing_ok=True)
