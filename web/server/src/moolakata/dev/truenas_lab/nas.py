"""The lab NAS's own API: JSON-RPC 2.0 over its WebSocket (`/api/current`), signed in as the VM's
admin; its jobs waited for; a file uploaded or read back; and a shell command run as root.

TrueNAS gives its admin no root shell over the API, and the lab VM has SSH off, so a root command
is a cron job made for it, run once at once and deleted (the way the NAS's own UI runs one): its
output goes to a file on the pool, read back through the API. Only the lab's own fixed commands
are run so, never input from anywhere else."""

import itertools
import json
import shlex
import time
from pathlib import Path

import httpx

from . import ADMIN, ADMIN_PASSWORD, API_PORT
from .ws import WebSocket, WebSocketError

BASE = f"https://127.0.0.1:{API_PORT}"
ROOT_OUT = "/mnt/tank/.mk-lab-root.out"
ROOT_JOB = "mk-lab"  # the cron job's description, so one left by a stopped run is found again


class RpcError(RuntimeError):
    pass


class Rpc:
    """A JSON-RPC 2.0 peer over a WebSocket: each call waits for its own answer, and a
    notification met on the way (a job's progress) is passed to `seen`."""

    def __init__(self, url: str, timeout: float = 120, seen=None):
        self.ws = WebSocket.connect(url, timeout=timeout)
        self.ids = itertools.count(1)
        self.seen = seen or (lambda message: None)

    def call(self, method: str, *params):
        n = next(self.ids)
        self.ws.send_text(
            json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        )
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") == n:
                if msg.get("error"):
                    raise RpcError(f"{method}: {json.dumps(msg['error'])[:4000]}")
                return msg.get("result")
            if "method" in msg:
                self.seen(msg)

    def close(self) -> None:
        self.ws.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def wrapped(command: str, out: str = ROOT_OUT) -> str:
    """The cron job's command: the lab's command in a subshell, its output and exit status in
    `out`, which the admin may read."""
    return f'( {command} ) > {out} 2>&1; echo "exit $?" >> {out}; chmod 644 {out}'


class Nas(Rpc):
    """The lab NAS by default; another TrueNAS by its address and an admin's sign-in, as
    `web/release.sh deploy` reaches the hosts it is given (RELEASE.md §10)."""

    def __init__(
        self, timeout: float = 120, base: str = BASE, user: str = ADMIN,
        password: str = ADMIN_PASSWORD,
    ):  # fmt: skip
        self.timeout, self.base, self.user, self.password = (
            timeout,
            base.rstrip("/"),
            user,
            password,
        )
        self._connect()

    def _connect(self) -> None:
        super().__init__(
            "wss://" + self.base.removeprefix("https://") + "/api/current", timeout=self.timeout
        )
        r = super().call(
            "auth.login_ex",
            {"mechanism": "PASSWORD_PLAIN", "username": self.user, "password": self.password},
        )
        if r.get("response_type") != "SUCCESS":
            raise RpcError(f"the sign-in of {self.user}: {r.get('response_type')}")

    def call(self, method: str, *params):
        """A call, made again on a new connection, signed in again, when the NAS has closed the
        one it was made on: it closes a connection left idle while a check waits on its apps."""
        try:
            return super().call(method, *params)
        except WebSocketError, OSError:
            self.ws.close()
            self._connect()
            return super().call(method, *params)

    @classmethod
    def wait(cls, seconds: float, **at) -> Nas:
        """The API once it answers and signs the admin in, within `seconds`."""
        end = time.monotonic() + seconds
        while True:
            try:
                return cls(**at)
            except (OSError, WebSocketError, RpcError) as e:
                if time.monotonic() > end:
                    raise RpcError(
                        f"the NAS's API did not answer within {seconds:.0f}s: {e}"
                    ) from e
                time.sleep(10)

    def job(self, method: str, *params, seconds: float = 1800):
        """A method that answers with a job: its result once it succeeds."""
        job = self.call(method, *params)
        end = time.monotonic() + seconds
        while True:
            (j,) = self.call("core.get_jobs", [["id", "=", job]])
            if j["state"] == "SUCCESS":
                return j.get("result")
            if j["state"] in ("FAILED", "ABORTED"):
                raise RpcError(f"{method}: {j['state']}: {(j.get('error') or '')[:4000]}")
            if time.monotonic() > end:
                raise RpcError(f"{method}: still running after {seconds:.0f}s")
            time.sleep(2)

    def download(self, remote: str) -> bytes:
        _, url = self.call("core.download", "filesystem.get", [remote], Path(remote).name)
        return httpx.get(self.base + url, verify=False, timeout=300).content  # noqa: S501 - the lab NAS's self-signed certificate, on loopback

    def upload(self, local: Path, remote: str) -> None:
        token = self.call("auth.generate_token", 600)
        data = json.dumps({"method": "filesystem.put", "params": [remote, {"mode": 0o644}]})
        with open(local, "rb") as f:
            r = httpx.post(
                self.base + "/_upload/",
                headers={"Authorization": f"Token {token}"},
                files={"data": (None, data), "file": ("file", f)},
                verify=False,  # noqa: S501 - as download's
                timeout=1800,
            )
        if r.status_code != 200:
            raise RpcError(f"the upload of {local.name}: {r.status_code} {r.text[:300]}")
        self.job_id_wait(r.json()["job_id"])

    def job_id_wait(self, job: int, seconds: float = 1800) -> None:
        end = time.monotonic() + seconds
        while True:
            (j,) = self.call("core.get_jobs", [["id", "=", job]])
            if j["state"] == "SUCCESS":
                return
            if j["state"] in ("FAILED", "ABORTED") or time.monotonic() > end:
                raise RpcError(f"job {job}: {j['state']}: {(j.get('error') or '')[:2000]}")
            time.sleep(1)

    def root(self, command: str, seconds: float = 900) -> tuple[int, str]:
        """`command` run as root on the NAS: its exit status and its output (stdout and stderr)."""
        spec = {
            "user": "root",
            "command": wrapped(command),
            "description": ROOT_JOB,
            "enabled": True,
            "stdout": False,
            "stderr": False,
            "schedule": {"minute": "0", "hour": "0", "dom": "1", "month": "1", "dow": "*"},
        }
        found = self.call("cronjob.query", [["description", "=", ROOT_JOB]])
        if found:
            cid = found[0]["id"]
            self.call("cronjob.update", cid, spec)
        else:
            cid = self.call("cronjob.create", spec)["id"]
        try:
            self.job("cronjob.run", cid, True, seconds=seconds)
        finally:
            self.call("cronjob.delete", cid)
        text = self.download(ROOT_OUT).decode(errors="replace")
        body, _, last = text.rstrip("\n").rpartition("\n")
        status = int(last.split()[1]) if last.startswith("exit ") else 1
        return status, body

    def sh(self, *argv: str, seconds: float = 900) -> tuple[int, str]:
        """One command as root, its arguments quoted."""
        return self.root(shlex.join(argv), seconds=seconds)
