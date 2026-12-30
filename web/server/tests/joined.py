"""A user who joined the browser tests' household through their invitation (requirements
S10.1.3), with a password of their own, and a page or API client signed in as them."""

import re

import httpx
from browser import PASSWORD, RESET_RETRIES, Household, client, made, open_page, wait
from edits import make

JOINED_PW = "a long joined passphrase"


def join(h: Household, username: str, name: str, **fields) -> dict:
    """A user invited by the admin who accepted the invitation from its written email."""
    # Reading a written email asks for the password again (S13.7.2): a fresh sign-in.
    r = h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD})
    assert r.status_code == 200, r.text
    user = made(make(h.c, "User", displayName=name, username=username,
                     email=f"{username}@home.lan", sex="female", **fields))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    # The address whole: rue@home.lan is inside prue@home.lan.
    to = re.compile(rf"(^|[<\s]){re.escape(username)}@home\.lan($|[>\s,])")
    [mail] = [m for m in written if to.search(m["recipient"])]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    with httpx.Client(base_url=h.base, verify=False, headers={"Origin": h.base}) as anon:
        r = anon.post("/ui/api/invitations/accept", json={"token": token, "password": JOINED_PW})
        assert r.status_code == 200, r.text
    return user


def their_client(h: Household, username: str) -> httpx.Client:
    c = client(h.base)
    r = c.post("/ui/api/session", json={"login": username, "password": JOINED_PW})
    assert r.status_code == 200, r.text
    return c


def signed_in_as(browser, h: Household, username: str, path: str, ready: str):
    """A page signed in as the joined user at `path`, once `ready` shows."""
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(h.base + "/ui/api/session",
                          data={"login": username, "password": JOINED_PW},
                          headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    page.goto(h.base + path)
    wait(page, ready, problems)
    return page, problems
