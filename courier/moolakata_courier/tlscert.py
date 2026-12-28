"""The certificate Courier serves (requirements S19.3.1, S19.5.2): made at its first start in
`tls/`, self-signed, good for 825 days, and made again with the same key within 30 days of its
end, so the server's pin, the SHA-256 of its public key, holds across the renewal (S19.5.3). Its
page is served with it too (S19.5.6), so it is there before any pairing."""

import datetime as dt
import hashlib
import os
import ssl
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

DAYS = 825
RENEW_DAYS = 30
NAME = "courier"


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


def _sign(key: ec.EllipticCurvePrivateKey, now: dt.datetime) -> x509.Certificate:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, NAME)])
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=DAYS))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(NAME)]), critical=False)
        .sign(key, hashes.SHA256())
    )


def ensure(folder: Path) -> str:
    """The certificate kept, or a new one when there is none; answers its key's fingerprint."""
    try:
        key = serialization.load_pem_private_key((folder / "key.pem").read_bytes(), None)
        cert = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
    except FileNotFoundError, ValueError:
        return make(folder)
    if key_fingerprint(key.public_key()) != key_fingerprint(cert.public_key()):
        return make(folder)  # a stop between the two writes: made again whole
    return key_fingerprint(cert.public_key())


def make(folder: Path, now: dt.datetime | None = None) -> str:
    """A new key and its certificate; answers the key's fingerprint."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    cert = _sign(key, now or dt.datetime.now(dt.UTC))
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _write(folder / "key.pem", pem, 0o600)
    _write(folder / "cert.pem", cert.public_bytes(serialization.Encoding.PEM), 0o600)
    return key_fingerprint(key.public_key())


def renew(folder: Path, now: dt.datetime | None = None) -> bool:
    """The certificate signed again with its own key once it is within 30 days of its end;
    True when it was. A folder without one is left as it is."""
    now = now or dt.datetime.now(dt.UTC)
    try:
        cert = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
        key = serialization.load_pem_private_key((folder / "key.pem").read_bytes(), None)
    except FileNotFoundError:
        return False
    if cert.not_valid_after_utc - now > dt.timedelta(days=RENEW_DAYS):
        return False
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    _write(folder / "cert.pem", _sign(key, now).public_bytes(serialization.Encoding.PEM), 0o600)
    return True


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
