"""A server on the lab NAS, driven as web/install/smoke.sh drives one: its welcome (the key and the
first admin), a sign-in, Settings › Courier's state, Unpair and Pair (S19.5)."""

import time

import httpx

PASSWORD = "a long lab passphrase"  # noqa: S105 - the lab server's first admin, on loopback only


class Server:
    def __init__(self, port: int):
        self.base = f"https://127.0.0.1:{port}"
        self.http = httpx.Client(
            base_url=self.base,
            verify=False,  # noqa: S501 - the lab server's own self-signed certificate, on loopback
            timeout=60,
            headers={"Origin": self.base, "Content-Type": "application/json"},
        )
        self.phrase = ""

    def health(self) -> str:
        try:
            return self.http.get("/healthz").json().get("status", "")
        except httpx.HTTPError, ValueError:
            return ""

    def until(self, status: str, seconds: float) -> None:
        end = time.monotonic() + seconds
        while self.health() != status:
            if time.monotonic() > end:
                raise AssertionError(f"/healthz never said {status} within {seconds:.0f}s")
            time.sleep(3)

    def welcome(self) -> str:
        """The welcome as smoke.sh goes through it: the phrase, three of its words back, the first
        admin. Returns the phrase, for the unlocks after a restart."""
        self.until("uninitialized", 300)
        offer = self.http.post("/ui/api/welcome/phrase").json()
        back = {
            "token": offer["token"],
            "words": {str(n): offer["words"][n - 1] for n in offer["check"]},
        }
        r = self.http.post("/ui/api/welcome/key", json=back)
        assert r.status_code == 200, f"the key: {r.status_code} {r.text[:300]}"
        self.phrase = " ".join(offer["words"])
        self.until("ok", 120)
        r = self.http.post(
            "/ui/api/welcome/admin",
            json={
                "displayName": "Lab Admin",
                "sex": "female",
                "email": "lab@example.org",
                "password": PASSWORD,
            },
        )
        assert r.status_code == 200, f"the first admin: {r.status_code} {r.text[:300]}"
        return self.phrase

    def signin(self) -> None:
        """Signed in again: Unpair and Pair ask for a password given in the last ten minutes
        (S13.7.2)."""
        r = self.http.post("/ui/api/session", json={"login": "admin", "password": PASSWORD})
        assert r.status_code == 200, f"the sign-in: {r.status_code} {r.text[:300]}"

    def courier(self) -> dict:
        r = self.http.get("/ui/api/settings/courier")
        assert r.status_code == 200, f"Settings › Courier: {r.status_code} {r.text[:300]}"
        return r.json()

    def unpair(self) -> dict:
        self.signin()
        r = self.http.post("/ui/api/settings/courier/unpair")
        assert r.status_code == 200, f"Unpair: {r.status_code} {r.text[:300]}"
        return r.json()

    def pair(self) -> dict:
        self.signin()
        r = self.http.post("/ui/api/settings/courier/pairings")
        assert r.status_code == 201, f"Pair: {r.status_code} {r.text[:300]}"
        return r.json()

    def wait_courier(self, ok, seconds: float, what: str) -> tuple[float, dict]:
        """Settings › Courier's state polled until `ok(state)`: the seconds it took, the state."""
        t0 = time.monotonic()
        while True:
            v = self.courier()
            if ok(v):
                return time.monotonic() - t0, v
            if time.monotonic() - t0 > seconds:
                raise AssertionError(f"{what} not within {seconds:.0f}s: {summary(v)}")
            time.sleep(2)


def paired(via: str):
    return lambda v: v["state"] == "paired" and not v["locked"] and v["via"] == via


def summary(v: dict) -> dict:
    keys = ("state", "via", "address", "locked", "fingerprint", "serverFingerprint", "lastFailure")
    return {k: v.get(k) for k in keys}
