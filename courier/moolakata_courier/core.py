"""Courier's core (requirements S19.4, S19.5, S19.6, S19.8): the pairing, the store and its lock,
the signed protocol's checks, and the core's own calls. It answers; it never calls the server
(S19.3.3). docs/courier/protocol.md states every call and refusal."""

import datetime as dt
import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import PROTOCOL, SUPPORTED, VERSION, egress, keys, mail_templates, tlscert
from .calls import CALLS, Call, Streamed, register
from .sealed import open_box
from .signing import (
    Nonces,
    Refused,
    answer_text,
    body_hash,
    call_text,
    code_mac,
    h,
    same,
    sign_answer,
    verify_call,
)
from .store import Missing, Store, WrongKey

log = logging.getLogger("moolakata.courier")

PREFIX = "/courier/v"
# The file in the folder Courier shares with the server beside it where a code waits (S19.5.2).
CODE_FILE = "code"
# What the Courier key signs of the sealing key, so a browser seals only to the key of the
# Courier an admin confirmed (S19.6.2).
SEALING_LABEL = b"moolakata courier sealing key\x00"
MAX_CALL = 2 * 1024 * 1024  # a call's body: a message of 1 MB, encoded (S19.7.3)
HOST = re.compile(r"[a-z0-9.:\[\]-]{1,253}")
SETTING = re.compile(r"[A-Za-z][A-Za-z0-9.:_-]{0,99}")
# A price source's key as the source gives it, the browser's own rule (S4.2.3): 8 to 200
# characters, none of them a space. Checked again here, where the box is opened (S19.6.2).
PRICE_KEY = "priceKey:"
KEY_SHAPE = re.compile(r"\S{8,200}")
KEY_INVALID = "Must be the key as the source gives it: 8 to 200 characters, with no spaces."

# A call's answer: its status, headers and body, whole, or a job's files as they arrive.
Answer = tuple[int, dict[str, str], bytes | Iterator[bytes]]
# A streamed answer's type (courier/protocol.md §4.7.4), and a frame's length before it.
STREAM_TYPE = "application/vnd.moolakata.courier-files"
FRAME = 8


def _json(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True).encode()


def _when(v) -> dt.datetime | None:
    if not isinstance(v, str):
        return None
    try:
        t = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.UTC)


class Courier:
    """One Courier and its data folder (S19.3.1): `pairing.json`, `tls/` and `store.db`."""

    def __init__(self, data: Path, guard: egress.Guard | None = None, clock=time.time,
                 mail_dir: Path | None = None, names: tuple[str, ...] = ()) -> None:  # fmt: skip
        self.data = data
        # Dev mode's mail folder (S19.10.2): set, mail is written there and nothing is sent.
        self.mail_dir = mail_dir
        self.tls = data / "tls"
        # The names its certificate carries beside `courier` (S19.3.1): where one installed on
        # its own is reached.
        self.names = names
        self.store = Store(data / "store.db")
        self.pairing = keys.load(data / "pairing.json")
        self.nonces = Nonces(clock)
        self.guard = guard or egress.Guard(own=egress.own_addresses())
        self.clock = clock
        # Each job's last call and its outcome (S19.8), in memory: a restart starts afresh.
        self.last: dict[str, dict] = {}
        # Set when the last unlock's key opened no store (S19.4.3), until one does.
        self.wrong_key = False
        # Dev mode's Courier answers from canned feeds and calls nothing out (S19.10.2).
        self.canned = False
        self._lock = threading.RLock()
        # The digest of a file in the shared folder that held no code, so it is said once.
        self._passed: str | None = None

    # ---------- on the host: the socket's commands ----------

    def state(self) -> str:
        p = self.pairing
        if p is None:
            return "unpaired"
        return "paired" if p.server else "waiting"

    def status(self) -> dict:
        p = self.pairing
        return {
            "state": self.state(),
            "locked": not self.store.open,
            "storeMade": bool(p and p.store_made),
            "wrongKey": self.wrong_key,
            "fingerprint": keys.short(p.fingerprint) if p else None,
            "server": keys.short(p.server_fp) if p and p.server_fp else None,
            "version": VERSION,
            "protocol": PROTOCOL,
            "jobs": dict(self.last),
        }

    def pair(self, code_text: str) -> str:
        """A pairing code, from its page or from the folder it shares with the server beside it
        (S19.5.2): a new Courier key, the code kept for the server's `pair`; a pairing before it,
        and its store, are replaced, as Unpair would. Answers Courier's fingerprint, for the
        admin to compare. Raises ValueError for text that is no code."""
        code = keys.decode_code(code_text)
        if code is None:
            raise ValueError("Must be a pairing code: copy it whole from Settings › Courier.")
        with self._lock:
            self._forget()
            self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
            cert = tlscert.ensure(self.tls, self.names)
            self.pairing = keys.Pairing(
                Ed25519PrivateKey.generate(), cert, code, taken=keys.code_digest(code_text)
            )
            keys.save(self.data / "pairing.json", self.pairing)
            fp = self.pairing.fingerprint
        log.info("took a pairing code; Courier's fingerprint is %s", keys.short(fp))
        return keys.short(fp)

    def look(self, folder: Path | None) -> bool:
        """The folder it shares with the server beside it (S19.5.2): a code the server left
        there is taken, once, as its page takes one; True when one was. The server alone writes
        there, and confirms a pairing made from it itself, the code never shown to anyone."""
        if folder is None:
            return False
        try:
            text = "".join((folder / CODE_FILE).read_text()[:4096].split())
        except OSError, UnicodeDecodeError:
            return False
        if not text:
            return False
        digest = keys.code_digest(text)
        p = self.pairing
        if (p is not None and p.taken == digest) or self._passed == digest:
            return False
        try:
            self.pair(text)
        except ValueError:
            self._passed = digest  # said once, not at every look
            log.warning("the folder shared with the server holds no pairing code")
            return False
        log.info("took the pairing code the server beside it left")
        return True

    def lock(self) -> None:
        """`moolakata-courier lock` (S19.4.2): the store shut and its key dropped, until the
        server's next status call unlocks it again."""
        self.store.lock()

    def unpair(self) -> bool:
        """Unpair, from the server, its page or its host (S19.5.5): the store, the keys and the
        pairing deleted; the certificate its page is served with stays. False when there was
        none."""
        with self._lock:
            had = self.pairing is not None or self.store.path.exists()
            self._forget()
        return had

    def _forget(self) -> None:
        self.store.delete()
        (self.data / "pairing.json").unlink(missing_ok=True)
        self.pairing = None
        self.wrong_key = False
        self.last.clear()

    # ---------- the protocol ----------

    def hello(self) -> dict:
        """Unsigned (protocol §4): enough for the server to sign its `pair` to this Courier,
        nothing of what it holds."""
        p = self.pairing
        return {
            "protocol": PROTOCOL,
            "protocols": list(SUPPORTED),
            "version": VERSION,
            "state": self.state(),
            "key": keys.b64(p.public) if p else None,
        }

    def handle(self, method: str, path: str, headers: dict, body: bytes, peer: str) -> Answer:
        """One call, answered whole: its status, headers and body. `headers` in lower case."""
        if path == "/courier/v1/hello" and method == "GET":
            return 200, {}, _json(self.hello())
        p = self.pairing
        nonce = headers.get(h("nonce"))
        caller_fp = ""
        try:
            if not path.startswith(PREFIX):
                raise Refused("not-found", "No such call.", 404)
            version, _, name = path[len(PREFIX) :].partition("/")
            spoken = headers.get(h("protocol"), version)
            if version not in {str(v) for v in SUPPORTED} or spoken != version:
                raise Refused(
                    "protocol-unsupported",
                    "Unsupported protocol: Courier speaks protocol "
                    f"{', '.join(map(str, SUPPORTED))}.",
                    426,
                    protocols=list(SUPPORTED),
                )
            if method != "POST":
                raise Refused("not-found", "No such call.", 404)
            if headers.get("content-type", "").split(";")[0].strip() != "application/json":
                raise Refused(
                    "type-unsupported", "Unsupported type: a call must be application/json.", 415
                )
            if p is None:
                raise Refused(
                    "not-paired", "Courier is not paired: pair it from Settings › Courier."
                )
            public, nonce = verify_call(
                headers, method, path, body, p.fingerprint, self.nonces, self.clock()
            )
            caller_fp = keys.fingerprint(public)
            try:
                call = json.loads(body or b"{}")
            except ValueError:
                raise Refused("call-invalid", "A call's body must be a JSON object.") from None
            if not isinstance(call, dict):
                raise Refused("call-invalid", "A call's body must be a JSON object.")
            if name == "pair":
                return self._pair(p, public, nonce, headers, method, path, body)
            if p.server is None or public != p.server:
                raise Refused("not-paired", "Courier is not paired with this server.")
            # The server's own address is never one a job reaches (S19.3.4).
            self.guard.never(peer)
            entry = CALLS.get(name)
            if entry is None:
                raise Refused("not-found", f"Courier has no call {name}: update it.", 404)
            if not entry.when_locked and not self.store.open:
                raise Refused("locked", "Courier is locked: the server unlocks it.", 423)
            answer, after = self._run(entry, call)
        except Refused as e:
            log.info("refused %s: %s", path, e.code)
            out = _json({"code": e.code, "message": e.message, **e.extra})
            return e.status, self._signed(e.status, out, nonce, caller_fp, body), out
        if isinstance(answer, Streamed):
            return self._streamed(entry, answer, nonce, caller_fp, body)
        out = _json(answer)
        signed = self._signed(200, out, nonce, caller_fp, body)
        if after is not None:
            after()
        return 200, signed, out

    def _signed(self, status: int, out: bytes, nonce, caller_fp: str, body: bytes) -> dict:
        """Signed by the Courier key whenever there is one and the call named a nonce, a
        refusal too, so the server acts on no answer it cannot check."""
        p = self.pairing
        if p is None or not nonce:
            return {}
        return sign_answer(p.courier, status, out, nonce, caller_fp, body_hash(body), self.clock())

    def _streamed(self, entry: Call, answer: Streamed, nonce: str, caller_fp: str,
                  body: bytes) -> Answer:  # fmt: skip
        """A job's files as they arrive (courier/protocol.md §4.7.4): its head, then each file's
        bytes, then a frame holding the Courier key's signature over every byte before it, as
        an answer's is (§3.3), its time in the headers. Its outcome is kept once it has ended:
        one cut off part-way is `failed`, and the server, with no signature, takes nothing."""
        t = str(int(self.clock()))
        courier_key = self.pairing.courier

        def frames() -> Iterator[bytes]:
            digest = hashlib.sha256()
            ok = False
            try:
                head = _json(answer.head)
                first = len(head).to_bytes(FRAME, "big") + head
                digest.update(first)
                yield first
                for part in answer.parts:
                    if part:
                        digest.update(part)
                        yield part
                text = answer_text(200, digest.hexdigest(), t, nonce, caller_fp, body_hash(body))
                sig = _json({"signature": keys.b64(courier_key.sign(text))})
                yield len(sig).to_bytes(FRAME, "big") + sig
                ok = True
            finally:
                answer.close()
                at = dt.datetime.fromtimestamp(self.clock(), dt.UTC).isoformat()
                self.last[entry.name] = {"at": at, "outcome": "ok" if ok else "failed"}
                if not ok:
                    log.info("the call %s's files were cut off", entry.name)

        return 200, {"Content-Type": STREAM_TYPE, "MK-Courier-Time": t}, frames()

    def _run(self, entry: Call, call: dict) -> tuple[dict | Streamed, Callable[[], None] | None]:
        """A call through the registry, a job's outcome kept for `status`, a streamed one's
        once its files have gone (`_streamed`)."""
        at = dt.datetime.fromtimestamp(self.clock(), dt.UTC).isoformat()
        try:
            out = entry.run(self, call)
        except Refused as e:
            if entry.job:
                self.last[entry.name] = {"at": at, "outcome": e.code}
            raise
        except Exception as e:
            log.exception("the call %s failed", entry.name)
            if entry.job:
                self.last[entry.name] = {"at": at, "outcome": "failed"}
            why = f"Courier could not answer the call: {type(e).__name__}."
            raise Refused("failed", why, 500) from None
        if isinstance(out, Streamed):
            return out, None
        outcome = out.pop("_outcome", "ok") if isinstance(out, dict) else "ok"
        if entry.job:
            self.last[entry.name] = {"at": at, "outcome": outcome}
        after = out.pop("_after", None) if isinstance(out, dict) else None
        return out, after

    def _pair(self, p: keys.Pairing, public: bytes, nonce: str, headers: dict, method: str,
              path: str, body: bytes) -> Answer:  # fmt: skip
        """The server finishes the pairing (S19.5.2): its key must hash to the code's
        fingerprint and its HMAC check under the code's secret. The answer, signed by the
        Courier key, carries an HMAC too, so the server knows this Courier holds the code. A
        server asking again before the first unlock is answered again: an answer it lost."""
        if p.code is None:
            raise Refused("code-used", "No pairing code waits here: give Courier a new one.")
        if keys.fingerprint(public) != p.code.server_fp or (
            p.server is not None and p.server != public
        ):
            raise Refused("code-mismatch", "This server is not the one the pairing code names.")
        text = call_text(method, path, body_hash(body), headers[h("time")], nonce, p.fingerprint)
        if not same(headers.get(h("code"), ""), code_mac(p.code.hmac_key, text)):
            raise Refused("code-mismatch", "The call is not made with the pairing code's secret.")
        # The server's address, signed with the call and under the code's HMAC: what every
        # link an email carries must be at, until a new pairing names another (S19.3.5.1).
        address = json.loads(body or b"{}").get("address")
        if address is not None and not mail_templates.address_ok(address):
            raise Refused(
                "call-invalid", "A pairing's address must be the server's, such as https://…."
            )
        with self._lock:
            p.server, p.address = public, address
            keys.save(self.data / "pairing.json", p)
        log.info("the server %s finished the pairing", keys.short(keys.fingerprint(public)))
        out = _json(
            {
                "key": keys.b64(p.public),
                "certificate": p.certificate,
                "version": VERSION,
                "protocol": PROTOCOL,
            }
        )
        signed = self._signed(200, out, nonce, keys.fingerprint(public), body)
        mac = code_mac(
            p.code.hmac_key,
            answer_text(
                200,
                body_hash(out),
                signed["MK-Courier-Time"],
                nonce,
                keys.fingerprint(public),
                body_hash(body),
            ),
        )
        return 200, {**signed, "MK-Courier-Code": mac}, out


# ---------- the core's calls ----------


def _status(c: Courier, call: dict) -> dict:
    """Every minute while the server is unlocked (S19.8): locked or not, what it runs, and
    each job's last call and outcome. A locked Courier answers it too. Unlocked, it also says
    where each job's limits stand (mail's daily send cap, S19.7.3) and which credentials it holds,
    by setting and bound host, never their values, so the server has Courier forget one its
    section no longer names (S19.6.3)."""
    p = c.pairing
    out = {
        "locked": not c.store.open,
        "storeMade": bool(p and p.store_made),
        "wrongKey": c.wrong_key,
        "version": VERSION,
        "protocol": PROTOCOL,
        "certificate": p.certificate if p else None,
        "jobs": dict(c.last),
    }
    if c.store.open:
        out["limits"] = {k: v.limits(c) for k, v in sorted(CALLS.items()) if v.limits}
        out["credentials"] = {setting: host for setting, host, _ in c.store.settings()}
    return out


def _unlock(c: Courier, call: dict) -> dict:
    """The store key (S19.4.2): the store opened with it and the key kept in memory only; at
    the confirmation (`make`), the store and its sealing key made (S19.5.3). Answers the
    sealing key's public half, signed by the Courier key."""
    try:
        key = keys.unb64(str(call.get("key") or ""))
    except ValueError:
        key = b""
    make = call.get("make") is True
    p = c.pairing
    try:
        public = c.store.unlock(key, make=make)
    except WrongKey:
        c.wrong_key = True
        why = "The store does not open with this key: pair Courier again."
        raise Refused("wrong-key", why) from None
    except Missing:
        c.wrong_key = True
        raise Refused("store-missing", "Courier has no store: pair it again.") from None
    c.wrong_key = False
    if not p.store_made or p.code is not None:
        p.store_made, p.code = True, None
        keys.save(c.data / "pairing.json", p)
    log.info("unlocked")
    return {
        "locked": False,
        "sealingKey": keys.b64(public),
        "sealingSignature": keys.b64(p.courier.sign(SEALING_LABEL + public)),
    }


def _credential(c: Courier, call: dict) -> dict:
    """A sealed box from the server (S19.6.2), opened with the sealing key and filed in the
    store bound to the host sealed with it; or, with `forget`, the setting's credential
    deleted (its host changed, S19.6.3). Answers which box it took, by its time."""
    setting = call.get("setting")
    if not isinstance(setting, str) or not SETTING.fullmatch(setting):
        raise Refused("credential-invalid", "A credential must name its setting.")
    if call.get("forget") is True:
        return {"setting": setting, "forgotten": c.store.forget(setting)}
    box, sealed_at = call.get("box"), call.get("sealedAt")
    if not isinstance(box, str) or _when(sealed_at) is None:
        raise Refused(
            "credential-invalid", "A credential must be a sealed box and when it was sealed."
        )
    try:
        plain = open_box(box, c.store.sealing(), setting)
    except ValueError:
        raise Refused(
            "box-unopened", "The box does not open: it was sealed for another Courier."
        ) from None
    host = plain["host"].strip().lower()
    # The same moment, however each side wrote it (`Z` or `+00:00`, another offset, its
    # fractions of a second): the browser seals the time and the server sends it back as it
    # keeps it (S19.6.2).
    same_time = _when(plain["sealedAt"]) == _when(sealed_at)
    if plain["setting"] != setting or not same_time or not HOST.fullmatch(host):
        raise Refused("credential-invalid", "The box does not hold the credential it is sent as.")
    if setting.startswith(PRICE_KEY) and not KEY_SHAPE.fullmatch(plain["value"]):
        raise Refused("key-invalid", KEY_INVALID)
    held = c.store.credential(setting)
    if held is not None and (_when(held.sealed_at) or dt.datetime.min.replace(tzinfo=dt.UTC)) > (
        _when(sealed_at) or dt.datetime.min.replace(tzinfo=dt.UTC)
    ):
        raise Refused(
            "credential-older", "Courier already holds a newer credential for this setting."
        )
    by = call.get("by") if isinstance(call.get("by"), str) else None
    c.store.file(setting, host, plain["value"], sealed_at, by)
    log.info("filed the credential %s, bound to %s", setting, host)
    return {"setting": setting, "host": host, "sealedAt": sealed_at, "filed": True}


def _unpair(c: Courier, call: dict) -> dict:
    """The server unpaired (S19.5.5): answered, signed, then the store, keys and pairing go."""
    return {"unpaired": True, "_after": c.unpair}


register(Call("status", _status, when_locked=True))
register(Call("unlock", _unlock, when_locked=True))
register(Call("credential", _credential))
register(Call("unpair", _unpair, when_locked=True))

# The jobs' modules register theirs (calls.py).
from . import jobs  # noqa: E402, F401
