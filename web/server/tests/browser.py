"""What the browser tests share (requirements S17.5.2): a server from this checkout, headless
Chromium, one household seeded once through the API, signing in, and waiting with a reason.

Test modules import the fixtures they use (`from browser import browser, household  # noqa`).
The server runs on the real clock, so months count back from today."""

import contextlib
import datetime as dt
import os
import re
import socket
import subprocess
import sys
from dataclasses import dataclass, field

import httpx
import pytest
from edits import (
    change,
    edit,
    giving_plan,
    make,
    save_settings,
    saved,
    share,
    tag,
    terms,
    wallet,
)
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import expect

from moolakata.config import load
from moolakata.dev.settled import SETTLED, TRACK_FETCHES
from moolakata.dev.waits import eventually, until
from moolakata.keys import master, phrase

PASSWORD = "a long admin passphrase"


# The ports handed out, each held for the rest of the run.
_HELD: list[socket.socket] = []


def reserved_port() -> int:
    """A port for a server the tests start, kept from everything else for the rest of the run:
    bound here with SO_REUSEADDR and never listening, so no other bind to port 0 (another
    xdist worker's server, any connection's) is given it, while the server, which binds with
    SO_REUSEADDR too, listens on it beside the hold, and again after a restart. A port let go
    of before its server binds it, seconds later, could go to two servers starting side by
    side: the slower is refused it, and its tests run on the faster one's server until that
    one stops (See GH #910)."""
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    _HELD.append(s)
    return s.getsockname()[1]


# The logs of the servers started in this process (a test's own, the shared household's, the
# seeded dev server): a test that sees a 5xx shows them, so a server bug reached only in CI is
# diagnosed from the run that hit it (issue #34).
SERVER_LOG: list = []


_RECORD = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ ")


def _rest_of_record(lines: list[str], n: int) -> list[int]:
    """The lines after line n that belong to its log record: up to the next record's start."""
    out = []
    for m in range(n + 1, len(lines)):
        if _RECORD.match(lines[m]):
            break
        out.append(m)
    return out


def server_log_tail(lines: int = 80, paths=()) -> str:
    """Each server log's tracebacks, the last few of each; each log's lines for the paths
    that failed (a request that broke before its answer started is logged with status 0);
    without either, the end of the log of the server started last."""
    out = []
    for log in dict.fromkeys(SERVER_LOG):
        if not paths or not log.exists():
            continue
        text = log.read_text(errors="replace").splitlines()
        hits = [n for n, x in enumerate(text) if any(f" {q} " in x for q in paths)]
        if hits:
            shown = sorted({m for n in hits[-6:] for m in range(max(0, n - 3), n + 8)})
            # A record shown in part (a traceback under an error) is shown whole.
            for m in list(shown):
                shown.extend(_rest_of_record(text, m))
            shown = sorted(set(shown))
            out.append(
                f"--- {log}: {', '.join(paths)} ---\n"
                + "\n".join(text[m] for m in shown if m < len(text))
            )
    for log in dict.fromkeys(SERVER_LOG):  # in order, each once
        if not log.exists():
            continue
        text = log.read_text(errors="replace")
        rows = text.splitlines()
        starts = [n for n, x in enumerate(rows) if x.startswith("Traceback")]
        # Each traceback alone, without the log's records after it.
        tracebacks = [
            "\n".join(rows[m] for m in [n, *_rest_of_record(rows, n)]) + "\n" for n in starts
        ]
        if tracebacks:
            tail = "\n".join("".join(tracebacks[-3:]).splitlines()[-lines:])
            out.append(f"--- {log} ---\n{tail}")
    if out:
        return "\n".join(out)
    # No traceback: each log's answers of 5xx and its errors, with what follows each.
    for log in dict.fromkeys(SERVER_LOG):
        if not log.exists():
            continue
        lines = log.read_text(errors="replace").splitlines()
        hits = [n for n, x in enumerate(lines) if re.search(r" 5\d\d |ERROR|CRITICAL|Exception", x)]
        if hits:
            shown = sorted({m for n in hits[-10:] for m in range(n, min(n + 15, len(lines)))})
            out.append(f"--- {log} ---\n" + "\n".join(lines[m] for m in shown))
    if out:
        return "\n".join(out)
    if not SERVER_LOG or not SERVER_LOG[-1].exists():
        return "(no server log)"
    return "\n".join(SERVER_LOG[-1].read_text(errors="replace").splitlines()[-lines:])


def start(tmp, keyed: bool, mode: str = "proxy", server: str = "", more: str = ""):
    """A server from this checkout, as the image runs it: with a keyring, locked; without,
    uninitialized (S15.4.4). In `proxy` mode by default; `server` adds lines to [server] and
    `more` sections of its own. Its base address, its process and its key (None without)."""
    port = reserved_port()
    config = tmp / "moolakata.toml"
    config.write_text(f"""
[server]
name = "smoke"
mode = "{mode}"
host = "127.0.0.1"
port = {port}
{server}
[paths]
data = "{tmp / "data"}"
backups = "{tmp / "backups"}"
socket = "{tmp / "run" / "sock"}"
{more}
""")
    key = None
    if keyed:
        key = os.urandom(16)
        master.create_keyring(load(config), key)
    log = open(tmp / "server.log", "wb")  # noqa: SIM115 - a file: an unread pipe fills up
    SERVER_LOG.append(tmp / "server.log")
    proc = subprocess.Popen(
        [sys.executable, "-m", "moolakata.main", "--config", str(config), "serve"],
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"{'https' if mode == 'tls' else 'http'}://127.0.0.1:{port}"

    def up() -> bool:
        try:
            r = httpx.get(base + "/healthz", verify=False)  # a tls server's own certificate
            if r.status_code == 503 and r.json()["status"] in ("locked", "uninitialized"):
                return True
        except httpx.TransportError:
            pass
        if proc.poll() is not None:
            pytest.fail(f"server exited: {(tmp / 'server.log').read_text()}")
        return False

    eventually(up, timeout=60, what=f"the server up at {base}")
    return base, proc, key


def stop(proc) -> None:
    proc.terminate()  # SIGTERM: a clean stop within the 5-second grace (S13.6)
    assert proc.wait(timeout=8) == 0


def unlocked(tmp, **config):
    """A keyed server, opened with its phrase as the unlock page or `keys unlock` open it
    (S15.4.3); `config` as `start` takes it. Its base address and its process."""
    base, proc, key = start(tmp, keyed=True, **config)
    r = httpx.post(
        base + "/ui/api/unlock",
        json={"phrase": " ".join(phrase.to_words(key))},
        headers={"Origin": base},
        timeout=60,
        verify=False,  # a tls server's own certificate
    )
    assert r.status_code == 200, r.text
    assert httpx.get(base + "/healthz", verify=False).status_code == 200
    return base, proc


# Per module: Playwright's sync API runs one at a time, and other modules start their own.
@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_page(browser, url):
    """A page at a desktop window's size, and the list of what went wrong on it: page errors,
    console errors, and answers of 400 or more."""
    # A tls test server's certificate is its own; nothing else is served over https.
    page = browser.new_page(viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
    page.add_init_script(TRACK_FETCHES)
    problems = []
    page.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    # The session check before signing in answers 401 by design; its "Failed to load resource"
    # carries no address, so failed responses are checked by address instead.
    page.on(
        "console",
        lambda m: (
            m.type == "error"
            and "Failed to load resource" not in m.text
            and problems.append(f"console: {m.text}")
        ),
    )
    page.on(
        "response",
        lambda r: (
            r.status >= 400
            and not r.url.endswith("/ui/api/session")
            and problems.append(f"{r.status} for {r.url}")
        ),
    )
    page.goto(url)
    return page, problems


# A toast that answers what the test did. An alert the server's checks open toasts on whatever
# page is open ("New alert: …", or "A new alert"; has-text ignores case, S12.11.4): the checks
# run after the server's tasks, on their timers, and the shared household's data opens some (a
# cash dip, an option expiring), so one may arrive beside it, or in a test that expects none.
SAVED_TOAST = '.toast:not(:has-text("New alert"))'


def upload_asked(page, receipts: bool = True) -> None:
    """The upload dialog's answer (S9.1.1): Receipt(s)? as given, then Upload."""
    box = page.locator(".dialog:has(#f-upload-receipt)")
    box.wait_for()
    switch = box.locator("#f-upload-receipt")
    if (switch.get_attribute("aria-checked") == "true") != receipts:
        switch.click()
    box.locator("footer .btn.primary").click()


def wait(page, selector: str, problems: list, **kw) -> None:
    """Wait for a selector, then for the page to settle (jscoverage.SETTLED), so the test moves
    on from the same state every run (S17.5.8); a timeout names what the page reported on the
    way, and leaves a screenshot where MK_FAIL_SHOT says."""
    from playwright.sync_api import TimeoutError as Late

    try:
        page.wait_for_selector(selector, **kw)
        page.wait_for_function(SETTLED)
    except Late:
        shot = os.environ.get("MK_FAIL_SHOT")
        if shot:
            page.screenshot(path=shot)
        said = f"{selector} {kw}: never; the page said {problems}"
        if any(str(p)[:1] == "5" for p in problems):
            said += f"\n--- the server's log, its end ---\n{server_log_tail()}"
        pytest.fail(said)


# Playwright sends a routed request on over a connection of its own, kept alive with no idle
# limit, while the server closes one idle for 5 s (Hypercorn's keep_alive_timeout): a request
# sent on it as it closes meets a reset ("socket hang up", ECONNRESET) before the server reads
# it. A client sends such a request again on a new connection, as browsers do; Playwright does
# only when asked, and only on a reset. A page's own `request` sends on the same connections:
# each call of it passes max_retries=RESET_RETRIES. (See GH #770)
RESET_RETRIES = 3


def pass_on(route, **kw):
    """The server's answer to a routed request, as `route.fetch` takes `kw`: every test that
    passes a request on to the server and changes the answer fetches it here."""
    return route.fetch(max_retries=RESET_RETRIES, **kw)


# The dialog on top: one beneath another is inert.
TOP_DIALOG = ".dialog-layer:not([inert]) .dialog"


def press_in_dialog(page, key: str) -> None:
    """Press `key` in the dialog on top once it hears keys. A dialog listens for them from an
    effect Preact runs after drawing it (on a timer after the next frame): a key sent before
    then is lost, so its mark that it listens (data-ready) is waited for. (See GH #770)"""
    page.locator(f"{TOP_DIALOG}[data-ready]").wait_for(state="attached")
    page.keyboard.press(key)


def asked_discard(page):
    """Discard in the question a dialog asks before its changes are lost (S12.15.6), apart from
    the dialog's own Discard beside its Save, which asked it (S12.15.8.1)."""
    return page.locator(".dialog-ask").get_by_role("button", name="Discard", exact=True)


def months_back(n: int) -> str:
    """The month `n` months before this one, as 2026-10."""
    today = dt.date.today()
    y, m = divmod(today.year * 12 + today.month - 1 - n, 12)
    return f"{y:04d}-{m + 1:02d}"


# The year the shared household's federal return is filed in (tax_book), which closes it
# (S2.8): the year before last, so no sale a test dates up to a year back moves its gains, in
# January as in December (the tests' own books take older years, test_browser_taxes).
FILED_YEAR = int(months_back(0)[:4]) - 2


def client(base: str) -> httpx.Client:
    """An API client for the server. The session cookie is Secure, which httpx won't send over
    http, so it is carried by hand."""
    # verify=False: a tls test server's certificate is its own. An idle connection is let go
    # after 2 s, well before the server closes one idle for 5 s: at httpx's own 5 s, a request
    # could go out on a connection as the server closed it ("Server disconnected without
    # sending a response"), as Playwright's do above. (See GH #770)
    c = httpx.Client(
        base_url=base,
        headers={"Origin": base},
        timeout=30,
        verify=False,
        limits=httpx.Limits(keepalive_expiry=2),
    )

    def keep(response: httpx.Response) -> None:
        for v in response.headers.get_list("set-cookie"):
            name, _, rest = v.partition("=")
            c.headers["Cookie"] = f"{name}={rest.split(';', 1)[0]}"

    c.event_hooks["response"] = [keep]
    return c


def made(r: httpx.Response) -> dict:
    assert r.status_code in (200, 201), r.text
    return r.json()


def save(c: httpx.Client, ops: list[dict], confirm: list | None = None) -> httpx.Response:
    """A draft's save (S13.8.11), as a dialog sends it."""
    return c.post("/ui/api/save", json={"ops": ops, "confirmation": confirm or []})


@dataclass
class Household:
    """The household every browser test shares, seeded once: an admin, a checking account
    with groceries bought in each of the last three months, and two budgets from this month: a
    tracking one with reserves and moves (a rolling line, a move between two lines, a reserve
    with its target) and an envelope one with a yearly line."""

    base: str
    c: httpx.Client
    cats: dict[str, str]
    checking: dict
    budget: dict
    envelope: dict
    extra: dict = field(default_factory=dict)


def seed(base: str) -> Household:
    from test_budgets import save_plan

    c = client(base)
    r = c.post(
        "/ui/api/welcome/admin",
        json={"password": PASSWORD, "email": "admin@home.lan", "displayName": "Admin",
              "sex": "female"},
    )  # fmt: skip
    if r.status_code == 409:
        r = c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD})
    assert r.status_code == 200, r.text
    acct = made(make(c, "Acct", name="Checking", type="checking"))
    cats = {x["path"]: x["id"] for x in c.get("/ui/api/categories").json()["items"]}
    dining, fun = cats["Food › Dining out"], cats["Entertainment"]
    repair, groceries = cats["Transportation › Car maintenance"], cats["Food › Groceries"]
    for n in (1, 2, 3):
        made(
            make(
                c,
                "Txn",
                accountId=acct["id"],
                date=f"{months_back(n)}-05",
                amount="-120.00",
                payee="Kroger",
                categoryId=groceries,
            )
        )
    b = made(make(c, "Bdgt", name="Household", accountIds=[acct["id"]]))
    made(edit(c, "Bdgt", f"/ui/api/budgets/{b['id']}", reserves=True, moves=True))
    b = c.get(f"/ui/api/budgets/{b['id']}").json()
    lines = [{"categoryId": dining, "amount": "300.00", "rollover": True},
             {"categoryId": fun, "amount": "200.00"},
             {"categoryId": repair, "amount": "100.00", "target": "1000.00"}]  # fmt: skip
    made(save_plan(c, b, f"{months_back(0)}-01", lines))
    made(
        make(
            c,
            "BdgMv",
            budgetId=b["id"],
            month=f"{months_back(0)}-01",
            fromCategoryId=fun,
            toCategoryId=dining,
            amount="40.00",
        )
    )
    env = made(make(c, "Bdgt", name="Envelopes", method="envelope", accountIds=[acct["id"]]))
    yearly = [{"categoryId": fun, "amount": "1200.00", "cadence": "year"}]
    made(save_plan(c, env, f"{months_back(0)}-01", yearly))
    h = Household(base, c, cats, acct, b, env)
    h.extra.update(transactions(h))
    h.extra.update(gift_plans(h))
    h.extra.update(tax_book(h))
    h.extra.update(accounts(h))
    h.extra.update(people(h))
    # The portfolio shared with John at Read, as its Share dialog shares it.
    made(share(h.c, "portfolio", h.extra["portfolio"]["id"], users={h.extra["john"]["id"]: "read"}))
    return h


def people(h: Household) -> dict:
    """John, invited into a Household group, and an access token of the admin's."""
    # Invitations carry links built from the server's public URL (S16.1).
    r = save_settings(h.c, {"publicUrl": h.base})
    made(r)
    john = made(
        make(
            h.c, "User", displayName="John Doe", username="john", email="john@home.lan", sex="male"
        )
    )
    group = made(make(h.c, "Group", name="Household", memberIds=[john["id"]]))
    made(make(h.c, "Token", name="Claude on my laptop", days=30))
    return {"john": john, "group": group}


def accounts(h: Household) -> dict:
    """A savings account limited to six withdrawals a month; a home with a valuation and an
    improvement; a mortgage secured by it, with a rate reset; a wallet watching a key."""

    c = h.c
    savings = made(make(c, "Acct", name="Savings", type="savings"))
    op = {"op": "update", "entity": "Acct", "id": savings["id"], "version": savings["version"],
          "fields": {"withdrawalsAMonth": 6, "statementInterval": "quarterly"}}  # fmt: skip
    made(c.post("/ui/api/save", json={"ops": [op]}))
    homes = made(make(c, "Acct", name="Home", type="real-estate"))
    home = made(
        make(
            c,
            "Item",
            accountId=homes["id"],
            name="1428 Elm St",
            acquiredOn="2023-03-15",
            costBasis="560000",
            closingCosts="8400",
            address="1428 Elm St",
        )
    )
    made(
        make(
            c,
            "Valtn",
            itemId=home["id"],
            date=f"{months_back(1)}-20",
            value="640000",
            source="estimate",
        )
    )
    made(
        make(
            c,
            "Imprv",
            itemId=home["id"],
            date="2025-05-20",
            description="Kitchen remodel",
            amount="38500",
        )
    )
    mortgage = made(make(c, "Acct", name="Mortgage", type="mortgage"))
    saved(
        terms(c, mortgage["id"], principal="448000", startDate="2023-04-01", termMonths=360,
              rate="6.875", escrowTax="300", securedById=home["id"],
              resets=[{"date": "2030-04-01", "rate": "7.125"}])
    )  # fmt: skip
    from test_wallets import ZPUB

    cold = made(make(c, "Acct", name="Cold storage", type="crypto-wallet"))
    saved(wallet(c, cold["id"], ZPUB, 25))
    return {"savings": savings, "homes": homes, "home": home, "mortgage": mortgage, "cold": cold}


def tax_book(h: Household) -> dict:
    """The year before last's tax book (`FILED_YEAR`): the federal return filed, with an
    estimated payment matched to its transaction and figures carried to the next year."""
    me = h.c.get("/ui/api/session").json()["user"]["id"]
    year = FILED_YEAR
    paid = made(
        make(
            h.c,
            "Txn",
            accountId=h.checking["id"],
            date=f"{year}-04-14",
            amount="-1500.00",
            payee="IRS USATAXPYMT",
        )
    )
    # Filed on Mar 2, or yesterday while that day has not come: a return is never filed on a
    # day not come (S8.15.3), and yesterday here is no later than today in any time zone.
    filed_on = min(dt.date(year + 1, 3, 2), dt.date.today() - dt.timedelta(days=1))
    b = made(make(h.c, "TaxBk", year=year, filers=[me]))
    made(
        make(
            h.c,
            "Filng",
            bookId=b["id"],
            form="Form 1040",
            progress="filed",
            filedOn=filed_on.isoformat(),
            filingStatus="Single",
            confirmation="IRS-123",
            payments=[
                {
                    "quarter": 1,
                    "dueDate": f"{year}-04-15",
                    "amount": "1500",
                    "paidOn": f"{year}-04-14",
                    "transactionId": paid["id"],
                }
            ],
            carried={"agi": "98000", "capitalLossLong": "1200"},
        )
    )
    lisa = h.extra["lisa"]["personId"]
    made(make(h.c, "TxDep", bookId=b["id"], personId=lisa, claimedAs="qualifying child", months=12))
    w2 = made(
        h.c.post(
            "/ui/api/documents",
            files={"file": ("w2.pdf", b"%PDF-1.4 w2", "application/pdf")},
        )
    )
    made(
        make(
            h.c,
            "TxDoc",
            bookId=b["id"],
            form="W-2",
            issuer="Acme Corp",
            documentId=w2["id"],
            notes="the corrected copy",
        )
    )
    return {"book": b}


def gift_plans(h: Household) -> dict:
    """Lisa's birthday plan with its budget and notes, a Christmas plan for her, and her
    graduation, a custom occasion with a budget of its own and a watch planned for it. `lisa`
    is her birthday plan, with `personId` hers."""
    plan = made(
        make(
            h.c,
            "GfPln",
            name="Lisa Doe",
            sex="female",
            birthMonth=10,
            birthDay=20,
            birthYear=2018,
            budget="600",
            notes="likes paints",
        )
    )
    lisa = {**plan, "personId": plan["receivers"][0]}
    made(make(h.c, "GfPln", occasion="holiday", holiday="christmas", receivers=[lisa["personId"]]))
    grad = made(
        make(
            h.c,
            "GfPln",
            occasion="custom",
            name="Graduation",
            month=6,
            day=12,
            receivers=[lisa["personId"]],
            budget="200",
        )
    )
    made(
        make(
            h.c,
            "Gift",
            description="Watch",
            people=[lisa["personId"]],
            planId=grad["id"],
            status="planned",
            occasionYear=2027,
            cost="150",
        )
    )
    church = made(
        make(
            h.c,
            "Orgzn",
            name="St. Mark's Parish",
            ein="36-2167053",
            causes=["Faith"],
            pledge="200",
            pledgeEvery="month",
        )
    )
    made(
        make(
            h.c,
            "Dnatn",
            date=f"{months_back(0)}-01",  # this year's, as Giving shows it first (S7.9.3)
            kind="cash",
            organizationId=church["id"],
            amount="300",
            notes="the harvest appeal",
        )
    )

    saved(giving_plan(h.c, int(months_back(0)[:4]), percent="10", incomeBasis="gross",
                      income="185000", dafCounted="granted"))  # fmt: skip
    return {"lisa": lisa, "grad": grad, "church": church}


def transactions(h: Household) -> dict:
    """A hotel bill split in two, the part to be paid back paired with the payback, and shares
    moved in from another broker with their basis."""
    c, travel = h.c, h.cats["Travel"]
    bill = made(
        make(
            c,
            "Txn",
            accountId=h.checking["id"],
            date=f"{months_back(1)}-12",
            amount="-300.00",
            payee="Grand Hotel",
            splits=[
                {"amount": "-200.00", "categoryId": travel},
                {
                    "amount": "-100.00",
                    "categoryId": travel,
                    "reimbursable": "100.00",
                    "owedBy": "Acme",
                },
            ],
        )
    )
    back = made(
        make(
            c,
            "Txn",
            accountId=h.checking["id"],
            date=f"{months_back(1)}-20",
            amount="100.00",
            kind="deposit",
            payee="Acme",
        )
    )
    owed = next(x for x in bill["splits"] if x["reimbursable"])
    made(
        make(
            c,
            "Rmbrs",
            spendingId=bill["id"],
            splitId=owed["id"],
            paybackId=back["id"],
            amount="100.00",
        )
    )
    brokerage = made(make(c, "Acct", name="Brokerage", type="brokerage"))
    moved = made(
        make(
            c,
            "Txn",
            accountId=brokerage["id"],
            date=f"{months_back(2)}-03",
            amount="0",
            kind="transfer-in",
            symbol="VTI",
            quantity="10",
            costBasis="2400.00",
        )
    )
    portfolio = made(
        make(c, "Portf", name="Retirement", accountIds=[brokerage["id"]], benchmark="60-40")
    )
    from test_documents import png

    document = made(c.post("/ui/api/documents", files={"file": ("coffee.png", png(), "image/png")}))
    # Its reading saves the document, and a change made meanwhile is refused as stale (as a
    # user's is, S12.15): the edit waits for the read to finish.
    eventually(
        lambda: (
            c.get(f"/ui/api/documents/{document['id']}").json()["readStatus"]
            not in ("waiting", "reading")
        ),
        timeout=60,
        what="the document read",
    )
    coffee = {"add": [tag(c, "coffee")], "remove": []}
    document = saved(
        edit(c, "Docmt", f"/ui/api/documents/{document['id']}", date=f"{months_back(1)}-12",
             amount="6.40", payee="Blue Bottle", notes="with Lisa", tagIds=coffee, keep=True)
    )  # fmt: skip
    # The admin's own person, born in 1979, retires: their birth year read from them (S10.10).
    me = c.get("/ui/api/profile").json()["personId"]
    saved(change(c, "Persn", c.get(f"/ui/api/persons/{me}").json(), birthYear=1979))
    retire = made(
        make(
            c,
            "Prjct",
            name="Retire at 62",
            goal="retirement",
            builtOn={"kind": "portfolio", "id": portfolio["id"]},
            inputs={
                "people": [{"personId": me, "retireAge": 62}],
                "contribution": {"taxable": 30000, "growth": 3},
                "withdrawal": {"method": "fixed", "amount": 60000},
                "income": [
                    {
                        "label": "Social Security",
                        "person": 0,
                        "fromAge": 67,
                        "monthly": 2900,
                        "inflates": True,
                        "taxed": 85,
                    }
                ],
                "fees": 0.2,
                "horizonAge": 95,
            },
        )
    )
    made(c.post(f"/ui/api/projections/{retire['id']}/activate"))
    return {"bill": bill, "brokerage": brokerage, "moved": moved, "portfolio": portfolio,
            "document": document, "retire": retire}  # fmt: skip


@pytest.fixture(scope="session")
def served(tmp_path_factory):
    """One unlocked server for the browser tests that sign in."""
    base, proc = unlocked(tmp_path_factory.mktemp("browser"))
    yield base
    stop(proc)


@pytest.fixture(scope="session")
def household(served) -> Household:
    h = seed(served)
    yield h
    h.c.close()


def signed_in(browser, h: Household, path: str, ready: str):
    """A page signed in as the household's admin at `path`, once `ready` shows."""
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(
        h.base + "/ui/api/session",
        data={"login": "admin", "password": PASSWORD},
        headers={"Origin": h.base},
        max_retries=RESET_RETRIES,
    )
    assert r.ok, r.text()
    page.goto(h.base + path)
    wait(page, ready, problems)
    return page, problems


# ---------- the picker (S12.18.16): chosen as a person does, read from its field ----------


def _picker(where, selector=None):
    return where.locator(selector) if selector is not None else where


def _opened(field):
    """The picker opened, and its list; the field found again by its id, as its label also
    names its list."""
    page = field.page
    field = page.locator(f'[id="{field.first.get_attribute("id")}"]')
    if field.get_attribute("aria-expanded") != "true":
        field.click()
    expect(field).to_have_attribute("aria-expanded", "true")
    return page.locator("#" + field.get_attribute("aria-controls"))


def _active(field) -> str | None:
    return field.get_attribute("aria-activedescendant")


def _pages(field):
    """The list gone through as a keyboard does: Home, then a page down at a time, each step
    in view before the next; yields after each step, until the highlight stops moving."""
    page = field.page
    field.press("Home")
    last = None
    for _ in range(400):
        at = _active(field)
        if at:
            expect(page.locator(f'[id="{at}"]')).to_be_in_viewport()
        yield
        if at == last:
            return
        last = at
        field.press("PageDown")


def choose(where, selector=None, value=None, *, label=None):
    """Chooses an option in a picker as a person does: opens it, goes down it a page at a
    time until the option is in view, and clicks it; by its value or its words (as Playwright's
    own select_option took either). `where` is the page or a locator; `selector` finds the
    field."""
    field = _picker(where, selector)
    field = field.page.locator(f'[id="{field.first.get_attribute("id")}"]')
    listbox = _opened(field)
    row = (
        listbox.locator(f'[role=option][data-key="{value}"]').or_(
            listbox.get_by_role("option", name=str(value), exact=True)
        )
        if label is None
        else listbox.get_by_role("option", name=label, exact=True)
    )
    # Options still on their way (a list read as the dialog opens): a moment for them.
    with contextlib.suppress(PlaywrightTimeout):
        row.first.wait_for(state="attached", timeout=2_000)
    for _ in _pages(field):
        if row.count():
            break
    expect(row.first).to_be_attached()
    row.first.click()
    # Closed: its list gone (the field itself may be drawn anew by what the choice opens).
    expect(listbox).to_have_count(0)


def picked(where, selector=None) -> str:
    """The value a picker holds."""
    return _picker(where, selector).get_attribute("data-value") or ""


def choices(where, selector=None, *, values=False) -> list[str]:
    """Every option of a picker, in order: their words, or their values. Closed again after."""
    field = _picker(where, selector)
    field = field.page.locator(f'[id="{field.first.get_attribute("id")}"]')
    listbox = _opened(field)
    # Options still on their way: a moment for the first, an empty list being one answer.
    with contextlib.suppress(PlaywrightTimeout):
        listbox.locator("[role=option]").first.wait_for(state="attached", timeout=5_000)
    seen: dict[int, str] = {}
    for _ in _pages(field):
        for r in listbox.locator("[role=option]").all():
            n = int(r.get_attribute("aria-posinset"))
            seen[n] = (
                r.get_attribute("data-key") if values else r.locator(".pick-words").inner_text()
            )
    field.press("Escape")
    return [seen[k] for k in sorted(seen)]


def expect_choice(where, selector, words: str | None = None, *, value=None) -> None:
    """Waits until a picker offers an option with these words, or this value: opened, looked
    at, closed."""
    field = _picker(where, selector)
    field = field.page.locator(f'[id="{field.first.get_attribute("id")}"]')
    listbox = _opened(field)
    row = (
        listbox.locator(f'[role=option][data-key="{value}"]')
        if words is None
        else listbox.locator("[role=option]", has_text=words)
    )
    expect(row.first).to_be_attached()
    field.press("Escape")


def shown(where, selector=None) -> str:
    """The words a picker's field shows: its chosen option's."""
    return _picker(where, selector).locator(".pick-shown").inner_text()


def value_of(where, selector=None) -> str:
    """A field's value: a picker's chosen one, or what an input holds."""
    return _picker(where, selector).evaluate(
        "e => (e.classList.contains('picker') ? e.dataset.value : e.value) ?? ''"
    )


# ---------- a list on the data grid (#932): its rows and cells, as tests read them ----------

# A grid's rows drawn and read: neither a header nor a row whose block is on its way.
GRID_ROWS = ".grid-item > .grid-row:not(.loading)"
# The household's checking account's transactions, which many tests add to (`drawn_row`).
CHECKING_TXNS = '[role=grid][aria-label="Transactions of Checking"]'


def grid_named(where, label: str):
    """The grid with exactly this label (a table's caption became its label): "Contributions"
    is never "Contributions by contributor and year"."""
    return where.get_by_role("grid", name=label, exact=True)


def _header_words(grid) -> list[str]:
    """Each column header's words, without its menu's ⋮; "" for one with none."""
    heads = grid.get_by_role("columnheader").all_inner_texts()
    return [" ".join(h.replace("⋮", "").split()) for h in heads]


def grid_headers(grid) -> list[str]:
    """A grid's column headers' words, those with none left out."""
    return [w for w in _header_words(grid) if w]


def grid_rows(where):
    """The rows drawn in a grid, or in every grid under `where`."""
    return where.locator(GRID_ROWS)


def grid_cell(row, n: int):
    """A row's nth cell, counted from 0."""
    return row.locator("[role=gridcell]").nth(n)


# What scrolls a grid's rows: its own box, for a grid of a set height (a list page's, a
# dialog's); else, for one as tall as its rows (S12.20.16.2), the page's nearest part that does.
_SCROLLER = """
  let page = grid.querySelector(':scope > .grid-scroll') || grid.parentElement;
  while (page && !/auto|scroll/.test(getComputedStyle(page).overflowY)) page = page.parentElement;
  page = page || document.scrollingElement;"""

# Reads a grid whole: its scrolling part scrolled through, each row's cells read as drawn.
_EVERY_ROW = (
    """async (grid) => {"""
    + _SCROLLER
    + """
  const frame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const met = new Map();
  const read = () => {
    for (const row of grid.querySelectorAll('.grid-item > .grid-row:not(.loading)')) {
      met.set(+row.getAttribute('aria-rowindex'),
        [...row.querySelectorAll('[role=gridcell]')].map((c) => c.innerText));
    }
  };
  page.scrollTop = 0;
  await frame();
  read();
  for (let last = -1; page.scrollTop !== last;) {
    last = page.scrollTop;
    page.scrollTop += Math.max(100, page.clientHeight / 2);
    await frame();
    read();
  }
  page.scrollTop = 0;
  await frame();
  return [...met.entries()].sort((a, b) => a[0] - b[0]).map(([, cells]) => cells);
}"""
)


def every_row(page, grid: str) -> list[list[str]]:
    """Each row of the grid, its cells' words, the rows out of view too (a grid draws only
    those in view, S12.20.16)."""
    return page.locator(grid).evaluate(_EVERY_ROW)


# A grid's rows drawn and read, or a gallery's cards (S12.2.11), which it draws as it does.
DRAWN_ROWS = f":is({GRID_ROWS}, .gallery-row > [role=listitem])"

# Scrolls a grid's (or a gallery's) scrolling part until a row holding `text` (or, given `id`,
# the row of that record, S17.3.10.6) is drawn, then that row into view; the page is left where
# it is when none is found.
_SCROLL_TO = (
    """async (grid, [text, pattern, rows, id]) => {"""
    + _SCROLLER
    + """
  const frame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  // A row's words read as has_text reads them: its text content, cells run together, each run
  // of white space one space.
  const words = pattern === null ? null : new RegExp(pattern);
  const holds = (row) => {
    if (id !== null) return row.dataset.id === id;
    const said = row.textContent.replace(/\\s+/g, ' ');
    return words ? words.test(said) : said.includes(text);
  };
  const found = () => [...grid.querySelectorAll(rows)].find(holds);
  page.scrollTop = 0;
  await frame();
  for (let last = -1; !found() && page.scrollTop !== last;) {
    last = page.scrollTop;
    page.scrollTop += Math.max(100, page.clientHeight / 2);
    await frame();
  }
  found()?.scrollIntoView({ block: 'center' });
  await frame();
}"""
)


def scrolled_to(page, grid: str, text: str | re.Pattern):
    """A grid's row holding `text` (or words `text` matches), drawn and in view: a grid draws
    only the rows in view (S12.20.16), so one further down its list isn't there until scrolled
    to. A gallery's card the same way."""
    pattern = text.pattern if isinstance(text, re.Pattern) else None
    page.locator(grid).evaluate(
        _SCROLL_TO, [text if pattern is None else "", pattern, DRAWN_ROWS, None]
    )
    return page.locator(f"{grid} {DRAWN_ROWS}", has_text=text)


def drawn_row(page, grid: str, text: str | re.Pattern):
    """`scrolled_to`, once the grid holds the row (a list read again after a save may come
    later). A list the household's tests all add to (its users, its categories, its accounts'
    transactions) grows with every test a worker runs before, so a row a test looks for may be
    past the window."""
    until(page, lambda: scrolled_to(page, grid, text).count() > 0, what=f"{grid}: {text}")
    return page.locator(f"{grid} {DRAWN_ROWS}", has_text=text)


def row_by_id(page, grid: str, id: str):
    """The grid's row (or a gallery's card) of the record with this id, as the API gave it
    (S17.3.10.6): scrolled to as `drawn_row` scrolls, once the grid holds it. A row found by its
    id holds still while its words change, and two rows with the same words are never mistaken
    for each other."""
    row = page.locator(f'{grid} {DRAWN_ROWS}[data-id="{id}"]')

    def drawn() -> bool:
        page.locator(grid).evaluate(_SCROLL_TO, ["", None, DRAWN_ROWS, id])
        return row.count() > 0

    until(page, drawn, what=f"{grid}: row {id}")
    return row


def column_of(grid, header: str) -> int:
    """A column's place among a grid's cells, by its header's words (the tick box's and a
    tool's columns, which have none, counted); once that header is drawn."""
    # Taken in the read that finds it: a grid read again (Reload) draws its headers anew.
    at: list[int] = []

    def drawn() -> bool:
        words = _header_words(grid)
        at[:] = [words.index(header)] if header in words else []
        return bool(at)

    until(grid.page, drawn, what=f"the {header} column")
    return at[0]


def changed_cell(grid, row, header: str, text: str) -> None:
    """A row's cell changed in place (S12.20.13): double-clicked, its field typed into, kept
    with Enter."""
    grid_cell(row, column_of(grid, header)).dblclick()
    # The field the change began in, which has the focus: a row found by its words may no
    # longer match while they are the field's value.
    field = grid.locator(":is(input, textarea):focus")
    field.fill(text)
    field.press("Enter")


# The document picker's list, in its dialog.
PICKER = '[role=grid][aria-label="Documents to attach"]'


def pick_documents(page, names: list[str], every: bool = False) -> None:
    """The document picker (S12.2.3): the documents named ticked, from All when `every`, and
    attached; the picker gone."""
    picker = page.get_by_role("dialog", name="Attach Document", exact=True)
    picker.wait_for()
    if every:
        picker.get_by_role("radio", name="All", exact=True).click()
    # The household's documents, which its tests add to: each row is scrolled to in the picker.
    for name in names:
        drawn_row(page, PICKER, name).locator(".grid-tick").click()
    picker.get_by_role("button", name="Attach", exact=True).click()
    picker.wait_for(state="detached")
