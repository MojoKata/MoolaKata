"""Settings › Linked Servers driven in headless Chromium against the seeded dev server
(requirements S11.1, S11.7, S11.9): doe-parents' copy reset in one step, its new words shown
at once, and the password asked for again when the server wants it."""

import contextlib
import json
import re

import pytest
from browser import GRID_ROWS, pass_on, press_in_dialog
from devapp import toast, visit
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect

from moolakata import words as msg

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_links")]

PASSWORD = "moolakata-dev"
COPIES = '.card:has(h3:text-is("Linked Copies"))'
AGAIN = {"code": "reauth-required", "detail": msg.text("reauth-required")}


def copy_row(page):
    return page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")


def ask_again_once(page, what: str) -> list[str]:
    """The next `what` on a link answered 403 reauth-required, as when the password was given
    over 10 minutes ago (S13.7.2); the ones after go through."""
    sent = []

    def answer(route):
        sent.append(route.request.url)
        if len(sent) == 1:
            route.fulfill(status=403, content_type="application/problem+json",
                          body=json.dumps(AGAIN))  # fmt: skip
        else:
            route.fallback()

    page.route(f"**/ui/api/settings/links/*/{what}", answer)
    return sent


def ok_problems(page, *codes: str) -> None:
    page.problems[:] = [
        p for p in page.problems if not p.startswith(tuple(f"{c} for " for c in codes))
    ]
    assert page.problems == []


def test_reset_copy_asks_the_password_again_and_shows_the_new_words_at_once(page):
    """S11.9.8: Reset Copy, once confirmed (and the password given again), deletes the copy
    and opens the words dialog Create Access Key uses, which makes the new key as it
    opens: closed, the list shows the key made."""
    visit(page, "/ui/settings/links")
    row = copy_row(page)
    expect(row.get_by_role("button", name="Reset Copy")).to_be_visible()
    sent = ask_again_once(page, "reset-copy")
    row.get_by_role("button", name="Reset Copy").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-title")).to_have_text("Reset This Copy?")
    ask.get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.get_by_role("heading")).to_have_text("Your Password Again")
    page.fill("#f-reauth-password", PASSWORD)
    dialog.get_by_role("button", name="Continue").click()
    expect(dialog.get_by_role("heading")).to_have_text("Access Key for doe-parents")
    expect(dialog.locator(".words .word")).to_have_count(12)
    assert len(sent) == 2
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    expect(row.locator(".pill.warn", has_text="not made")).to_have_count(0)
    expect(row.get_by_role("button", name="Reset Copy")).to_be_visible()
    page.unroute("**/ui/api/settings/links/*/reset-copy")
    ok_problems(page, "403")


def test_reset_copy_with_its_words_saved_makes_the_new_key(page):
    """S11.9.8, S11.9.2.1: the words saved, the copy has its new key, made today."""
    visit(page, "/ui/settings/links")
    row = copy_row(page)
    row.get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".words .word")).to_have_count(12)
    done = dialog.get_by_role("button", name="Done", exact=True)
    expect(done).to_be_disabled()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    dialog.get_by_role("button", name="Copy").click()
    expect(page.locator('.toast:has-text("Copied")')).to_be_visible()
    words = dialog.locator(".words .word b").all_inner_texts()
    assert page.evaluate("navigator.clipboard.readText()") == " ".join(words)
    page.check("#f-words-saved")
    done.click()
    expect(dialog).to_have_count(0)
    reset = "Copy deleted; new access key made; pulling everything again from doe-parents"
    expect(page.locator(f'.toast:has-text("{reset}")')).to_be_visible()
    expect(row.locator(".pill.warn", has_text="not made")).to_have_count(0)
    expect(row.get_by_role("button", name="Reset Copy")).to_be_visible()
    ok_problems(page)


LINKS = '.card:has(h3:text-matches("^Linked Servers"))'
NOW = "2026-11-29T18:00:00Z"


def link(**fields) -> dict:
    """A link as the server lists it, with `fields` over a blank active one."""
    return {
        "id": "Link_x", "state": "active", "role": "inviter", "peerName": None,
        "householdName": None, "householdAvatar": None, "address": None, "fingerprint": None,
        "peerVersion": None, "codeExpiresAt": None, "lastOkAt": NOW, "lastError": None,
        "failingSince": None, "refusal": None, "peerRefusal": None, "createdAt": NOW,
        "endedAt": None, "pausedUntil": None, "syncFrom": None, "syncThrough": None,
        "syncRecords": None, "syncRecordsTotal": None, "syncFileBytes": None,
        "syncFileBytesTotal": None, "users": [], "certificate": None, "certificateOffered": None,
        "brokenAt": None, "linkedCopy": None, "incoming": [], "outgoing": [],
    } | fields  # fmt: skip


def listed(page, *extra: dict, copy: dict | None = None) -> None:
    """Settings › Linked Servers drawn with `extra` links after the real ones, and doe-parents'
    copy changed by `copy`."""

    def answer(route):
        # A request the page left (it navigated on) is answered by nobody.
        with contextlib.suppress(PlaywrightError):
            answer = pass_on(route)
            v = answer.json() if answer.ok else None
            # Any other answer (a server error under load) is passed on as it came, for the
            # page and its problems to show, not hidden behind a missing key.
            if not isinstance(v, dict) or "links" not in v:
                route.fulfill(response=answer)
                return
            if copy:
                v["links"][0]["linkedCopy"] |= copy
            v["links"] += list(extra)
            route.fulfill(json=v)

    page.unroute("**/ui/api/settings/links")
    page.route("**/ui/api/settings/links", answer)
    visit(page, "/ui/settings/links")
    expect(page.locator(LINKS)).to_be_visible()


def acted(page, what: str, body, status: int = 200) -> list[str]:
    """POST /settings/links/*/<what> answered with `body` (a list: one answer a request)."""
    sent: list[str] = []
    answers = body if isinstance(body, list) else None

    def answer(route):
        sent.append(route.request.url)
        out = answers.pop(0) if answers is not None else body
        route.fulfill(status=status, json=out)

    page.route(f"**/ui/api/settings/links/*/{what}", answer)
    return sent


def row(page, name: str):
    return page.locator(f"{LINKS} {GRID_ROWS}", has_text=name)


def done_routes(page) -> None:
    page.unroute_all()


JOB = {"id": "Job_x", "kind": "reset-copy", "state": "queued", "progress": 0, "result": None,
       "error": None}  # fmt: skip


def test_a_failed_reset_and_a_refused_access_key_say_why(page):
    """S11.9.8: a reset whose job fails says so on the card; Create Access Key refused says
    so in its dialog."""
    failed = JOB | {"state": "failed", "error": {"message": "The folder is in use."}}
    page.route("**/ui/api/settings/links/*/reset-copy",
               lambda route: route.fulfill(status=202, json=JOB))  # fmt: skip
    page.route("**/ui/api/jobs/Job_x", lambda route: route.fulfill(json=failed))
    visit(page, "/ui/settings/links")
    copy_row(page).get_by_role("button", name="Reset Copy").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    expect(page.locator(f"{COPIES} .notice.bad")).to_have_text("The folder is in use.")
    done_routes(page)
    listed(page, copy={"keyMadeAt": None})
    acted(page, "copy-key", {"code": "key-exists", "detail": "This copy has its access key."}, 409)
    copy_row(page).get_by_role("button", name="Create Access Key").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".notice.bad")).to_contain_text("This copy has its access key.")
    press_in_dialog(page, "Escape")
    expect(dialog).to_have_count(0)
    done_routes(page)
    ok_problems(page, "409")


def test_create_the_access_key_closed_or_saved(page):
    """S11.9.2.1: the words shown once; closed, nothing is said; saved, it says what it made.
    The copy is drawn keyless; the server's answer stands in for the words."""
    words = {"words": ["abandon"] * 11 + ["about"]}
    for saved in (False, True):
        listed(page, copy={"keyMadeAt": None})
        acted(page, "copy-key", words)
        copy_row(page).get_by_role("button", name="Create Access Key").click()
        dialog = page.locator(".dialog")
        expect(dialog.locator(".words .word")).to_have_count(12)
        if saved:
            page.check("#f-words-saved")
            dialog.get_by_role("button", name="Done", exact=True).click()
            toast(page, "Access key made · pulling from doe-parents")
        else:
            press_in_dialog(page, "Escape")
        expect(dialog).to_have_count(0)
        done_routes(page)
    ok_problems(page)


def test_the_link_address_and_how_long_a_copy_stays_unlocked_are_saved(page):
    """S16.9: this server's link address, saved with the section's Save, and blank again;
    Release linked keys after, saved as it is left."""
    visit(page, "/ui/settings/links")
    page.fill("#f-link-address", "https://money.home.lan:8443")
    page.locator(f"{LINKS} form button.primary").click()
    toast(page, "Saved")
    visit(page, "/ui/settings/links")
    expect(page.locator("#f-link-address")).to_have_value("https://money.home.lan:8443")
    page.fill("#f-link-address", "")
    page.locator(f"{LINKS} form button.primary").click()
    expect(page.locator(".toast", has_text="Saved")).to_have_count(1)
    # Gone before the next save, so the next Saved counted is that save's alone: a toast stays
    # 3.2 s, longer than the next save takes on a quick machine.
    expect(page.locator(".toast")).to_have_count(0)
    # Enter, then leaving the field at once: one save, never a second with the old version.
    saves: list[str] = []
    page.on("request", lambda r: r.url.endswith("/ui/api/save") and saves.append(r.url))
    release = page.locator("#f-link-release")
    release.fill("30m")
    with page.expect_response(lambda r: r.url.endswith("/ui/api/save")):
        release.press("Enter")
        release.press("Tab")
    toast(page, "Saved")
    expect(page.locator(".toast", has_text="Saved")).to_have_count(1)
    assert len(saves) == 1
    visit(page, "/ui/settings/links")
    expect(page.locator("#f-link-release")).to_have_value("30m")
    page.locator("#f-link-release").fill("1h")
    page.locator("#f-link-release").press("Enter")
    toast(page, "Saved")
    ok_problems(page)


def test_an_unlocked_copy_is_locked_now(page):
    """S11.9.4: an unlocked copy says who unlocked it and when it locks; Lock Now locks it."""
    unlocked = {"unlocked": True, "unlockedBy": "Jane", "locksInSeconds": 1790}
    listed(page, copy=unlocked | {"sizeBytes": 5_000_000, "documents": 1, "waiting": 0, "items": 1})
    r = copy_row(page)
    # Counted down to whole minutes, then said exactly (S11.7.3).
    expect(r).to_contain_text(msg.text("label.link-locks-in", {"by": "Jane", "locks": 1740}))
    expect(r).to_contain_text("locks in 29 minutes unused")
    expect(r).to_contain_text("4.8 MB · 1 file")
    expect(r).to_contain_text("1 item shared")
    expect(r).to_contain_text("none")
    sent = acted(page, "lock", {})
    r.get_by_role("button", name="Lock Now").click()
    toast(page, "Locked")
    assert len(sent) == 1
    done_routes(page)
    listed(page, copy={"sizeBytes": 50_000_000, "documents": 3, "waiting": 2})
    expect(copy_row(page)).to_contain_text("48 MB · 3 files")
    expect(copy_row(page)).to_contain_text("2 changes")
    done_routes(page)
    ok_problems(page)


def test_each_links_state_reads_as_its_pill_with_its_reason(page):
    """S11.7: broken, unreachable, refusing, refused by the other server, paused until a time,
    waiting, a request to compare, a certificate to accept, an invitation's code, and a large
    change arriving; what is shared each way, and the links that ended."""
    others = [
        link(id="L1", peerName="broken-one", brokenAt=NOW, lastError="It has no link with this."),
        link(id="L2", peerName="far-one", failingSince=NOW, refusal="ignored while unreachable"),
        link(id="L3", peerName="loud-one", refusal="214 users, more than 200"),
        link(id="L4", peerName="strict-one", peerRefusal="change 12 fails its check"),
        link(id="L5", peerName=None, householdName="The Ortiz family",
             peerRefusal="a bad signature"),
        link(id="L6", peerName="resting-one", state="paused", pausedUntil=NOW),
        link(id="L7", peerName="asked-one", state="pending"),
        link(id="L8", peerName="asking-one", householdName="Smiths", state="requested",
             fingerprint="aaaa bbbb", peerVersion="0.2.0"),
        link(id="L9", peerName="moved-one", certificateOffered="ccccddddeeeeffff",
             certificate="1111 2222"),
        link(id="L10", peerName=None, state="invited", codeExpiresAt=NOW, lastOkAt=None),
        link(id="L11", peerName="growing-one", syncFrom="2011-03-02", syncThrough="2024-07-01",
             syncRecords=412_300, syncRecordsTotal=1_904_112, syncFileBytes=47 * 1048576,
             syncFileBytesTotal=1_288_490_189,
             outgoing=[{"kind": "budget", "ownerName": "Jane Doe", "sharedAt": NOW,
                        "names": ["Robert"], "includeReceipts": True,
                        "includeDocuments": True},
                       {"kind": "thing", "ownerName": "Jane Doe", "sharedAt": NOW,
                        "names": ["Robert"], "includeReceipts": False}],
             incoming=[{"kind": "tax-book", "ownerName": "Robert", "sharedAt": NOW,
                        "names": [], "includeReceipts": True}]),
        link(id="L12", peerName="gone-one", state="ended", endedAt=NOW),
        link(id="L13", peerName=None, state="ended", endedAt=NOW),
        link(id="L14", peerName="filling-one", syncFrom="2020-01-01", syncThrough=None,
             syncRecords=0, syncRecordsTotal=10),
    ]  # fmt: skip
    listed(page, *others)

    def pill(name: str, word: str, tip=None):
        p = row(page, name).locator(".pill", has_text=word).first
        expect(p).to_be_visible()
        if tip:
            expect(p).to_have_attribute("data-tip", tip)

    pill("broken-one", "broken")
    expect(row(page, "broken-one")).to_contain_text("It has no link with this.")
    pill("far-one", "unreachable", re.compile("^Unreachable since "))
    pill("loud-one", "refusing",
         "It answered, but what it sent was refused: 214 users, more than 200.")  # fmt: skip
    pill("strict-one", "refused by strict-one",
         "It refused what this server sent: change 12 fails its check.")  # fmt: skip
    pill("The Ortiz family", "refused by the other server")
    # A link with no server name pauses as "the other server"; a duration it can't read says
    # nothing of when it resumes.
    row(page, "The Ortiz family").get_by_role("button", name="Pause…").click()
    paused = page.locator(".dialog")
    expect(paused.get_by_role("heading")).to_have_text("Pause the Link with the Other Server")
    page.fill("#f-pause-for", "soon")
    expect(paused).not_to_contain_text("Resumes on its own")
    paused.get_by_role("button", name="Close").click()
    expect(paused).to_have_count(0)
    pill("resting-one", "paused", re.compile("^Paused until "))
    pill("asked-one", "waiting", "Waiting for the other server to approve the link.")
    pill(
        "asking-one",
        "request",
        "The other server asks to link with this one. "
        "Compare the fingerprint with them before approving.",
    )
    expect(row(page, "asking-one")).to_contain_text("Smiths")
    expect(row(page, "asking-one")).to_contain_text("aaaa bbbb · version 0.2.0")
    expect(row(page, "asking-one")).not_to_contain_text("Compare the fingerprint")  # its tip
    expect(row(page, "moved-one")).to_contain_text("certificate 1111 2222")
    expect(row(page, "moved-one")).to_contain_text("changed to cccc dddd eeee ffff.")
    expect(row(page, "Invitation")).to_contain_text("code valid until")
    expect(row(page, "Invitation").get_by_role("button", name="Withdraw")).to_be_visible()

    # Each action keeps its place on every row, shown off with why its state keeps it
    # (S11.7, S12.20.19).
    def off(name: str, action: str, why: str):
        b = row(page, name).get_by_role("button", name=action, exact=True)
        expect(b).to_have_attribute("aria-disabled", "true")
        expect(b).to_have_attribute("data-tip", why)

    off("Invitation", "Approve", "Waiting for the other server to use the code")
    off("asking-one", "Pull Now", "Approve the request first")
    off("asked-one", "Pause…", "Waiting for the other server to approve the link")
    off("resting-one", "Pull Now", "The link is paused: Resume Now first")
    off("far-one", "Approve", "The link is approved")
    expect(row(page, "resting-one").get_by_role("button", name="Resume Now")).to_be_visible()
    # A pull under way (S11.7.1): a line, and three thin bars, the file bar only while files
    # are due.
    growing = row(page, "growing-one")
    expect(growing).to_contain_text(
        "Up to Jul 1, 2024 · 412,300 of 1,904,112 records · 47 MB of 1.2 GB of files"
    )
    bars = growing.get_by_role("progressbar")
    expect(bars).to_have_count(3)
    expect(bars.nth(1)).to_have_attribute("aria-valuenow", "22")
    expect(bars.nth(2)).to_have_attribute(
        "aria-label", "Sync progress by file bytes: 47 MB of 1.2 GB of files"
    )
    filling = row(page, "filling-one")
    expect(filling).to_contain_text("Up to … · 0 of 10 records")
    expect(filling).not_to_contain_text("of files")
    expect(filling.get_by_role("progressbar")).to_have_count(2)
    expect(filling.get_by_role("progressbar").first).to_have_attribute("aria-valuenow", "0")
    out = page.locator('.card:has(h3:has-text("Shared from Here with growing-one"))')
    expect(out).to_contain_text("A budget of Jane Doe since")
    expect(out).to_contain_text(", with its documents")
    expect(out).to_contain_text("An item of Jane Doe")
    into = page.locator('.card:has(h3:has-text("Shared from growing-one"))')
    expect(into).to_contain_text("A tax book shared by Robert on")
    expect(into).to_contain_text("with no one here")
    expect(page.locator(LINKS)).to_contain_text(
        re.compile(r"Ended: gone-one \(.+\), an invitation \(.+\)\.")
    )
    done_routes(page)
    ok_problems(page)


def test_a_request_is_approved_or_rejected_and_a_new_certificate_accepted(page):
    asking = link(id="L8", peerName="asking-one", state="requested")
    moved = link(id="L9", peerName="moved-one", certificateOffered="cccc dddd")
    listed(page, asking, moved)
    acted(page, "approve", {"state": "active"})
    row(page, "asking-one").get_by_role("button", name="Approve").click()
    toast(page, "Link active")
    acted(page, "end", {"state": "ended"})
    row(page, "asking-one").get_by_role("button", name="Reject").click()
    toast(page, "Link ended")
    acted(page, "accept-certificate", {"state": "active"})
    row(page, "moved-one").get_by_role("button", name="Accept Certificate").click()
    toast(page, "Its new certificate is accepted")
    done_routes(page)
    ok_problems(page)


def test_pull_now_says_what_the_exchange_found(page):
    """S11.7: what it sent refused, what this server sent refused (the server named or not),
    not reached, or exchanged."""
    answers = [
        {"refusal": "214 users", "peerName": "doe-parents"},
        {"refusal": "214 users", "peerName": None},
        {"peerRefusal": "a bad signature", "peerName": "doe-parents"},
        {"peerRefusal": "a bad signature", "peerName": None},
        {"lastError": "no answer"},
        {"refusal": "214 users", "failingSince": NOW, "lastError": "no answer"},
        {},
    ]
    said = [
        "doe-parents answered, but what it sent was refused: 214 users",
        "The linked server answered, but what it sent was refused: 214 users",
        "doe-parents refused what this server sent: a bad signature",
        "The linked server refused what this server sent: a bad signature",
        "Not reached: no answer",
        "Not reached: no answer",
        "Exchanged now",
    ]
    acted(page, "pull", answers)
    visit(page, "/ui/settings/links")
    for words in said:
        row(page, "doe-parents").get_by_role("button", name="Pull Now").click()
        toast(page, words)
    done_routes(page)
    ok_problems(page)


def test_a_pause_refuses_a_blank_then_runs_its_time_and_resumes(page):
    """S11.7.2, R3.11: a blank duration is refused at its field; one typed says when it resumes;
    Resume Now ends it early."""
    visit(page, "/ui/settings/links")
    row(page, "doe-parents").get_by_role("button", name="Pause…").click()
    dialog = page.locator(".dialog")
    expect(dialog.get_by_role("heading")).to_have_text("Pause the Link with doe-parents")
    dialog.get_by_role("button", name="Pause").click()
    expect(page.locator("#f-pause-for-err")).to_have_text(msg.text("duration-required"))
    page.fill("#f-pause-for", "2h")
    expect(dialog).to_contain_text("Resumes on its own")
    dialog.get_by_role("button", name="Pause").click()
    toast(page, "Paused until")
    expect(dialog).to_have_count(0)
    row(page, "doe-parents").get_by_role("button", name="Resume Now").click()
    toast(page, "Link resumed")
    expect(row(page, "doe-parents").get_by_role("button", name="Pause…")).to_be_visible()
    ok_problems(page, "422")


def test_an_invitation_is_made_copied_and_withdrawn(page):
    """S11.1.1: Invite Server makes a code, shown once and copied; the invitation waits in
    the list until it is withdrawn, then is listed as ended."""
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    visit(page, "/ui/settings/links")
    page.get_by_role("button", name="Invite Server").click()
    dialog = page.locator(".dialog")
    code = dialog.locator("code")
    expect(code).to_contain_text("mkl1.")
    dialog.get_by_role("button", name="Copy").click()
    toast(page, "Copied")
    assert page.evaluate("navigator.clipboard.readText()") == code.inner_text()
    dialog.get_by_role("button", name="Done").click()
    expect(dialog).to_have_count(0)
    invited = row(page, "Invitation")
    expect(invited).to_contain_text("code valid until")
    invited.get_by_role("button", name="Withdraw").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-title")).to_have_text("Withdraw this invitation?")
    ask.get_by_role("button", name="No").click()
    expect(invited).to_have_count(1)
    invited.get_by_role("button", name="Withdraw").click()
    ask.get_by_role("button", name="Yes").click()
    toast(page, "Link ended")
    expect(page.locator(LINKS)).to_contain_text(re.compile(r"Ended: an invitation \(.+\)\."))
    ok_problems(page)


def test_a_link_code_is_refused_at_its_field_or_asks_to_link(page):
    """S11.1.2: Connect waits for a code; a damaged one is refused at the field; one taken
    says whom it asked."""
    visit(page, "/ui/settings/links")
    page.get_by_role("button", name="Enter Link Code").click()
    dialog = page.locator(".dialog")
    connect = dialog.get_by_role("button", name="Connect")
    expect(connect).to_be_disabled()
    page.fill("#f-link-code", "mkl1.damaged")
    connect.click()
    expect(page.locator("#f-link-code-err")).to_have_text(msg.text("link-code-damaged"))
    joined = link(state="pending", peerName="ortiz-cpa")
    page.route("**/ui/api/settings/links/join", lambda route: route.fulfill(json=joined))
    connect.click()
    toast(page, "Asked ortiz-cpa to link")
    expect(dialog).to_have_count(0)
    page.unroute("**/ui/api/settings/links/join")
    nameless = link(state="pending")
    page.route("**/ui/api/settings/links/join", lambda route: route.fulfill(json=nameless))
    page.get_by_role("button", name="Enter Link Code").click()
    page.fill("#f-link-code", "mkl1.another")
    dialog.get_by_role("button", name="Connect").click()
    toast(page, "Asked the server to link")
    page.unroute("**/ui/api/settings/links/join")
    ok_problems(page, "422")


def test_an_invitation_that_cant_be_made_says_why(page):
    """S11.1.1: with no certificate to pin, no invitation is made, and the dialog says so."""
    why = "This server cannot read its own certificate at its link address."
    page.route(
        "**/ui/api/settings/links/invitations",
        lambda route: route.fulfill(
            status=409, json={"code": "certificate-not-waiting", "detail": why}
        ),
    )
    visit(page, "/ui/settings/links")
    page.get_by_role("button", name="Invite Server").click()
    dialog = page.locator(".dialog")
    expect(dialog.locator(".notice.bad")).to_contain_text(why)
    expect(dialog.get_by_role("button", name="Copy")).to_be_disabled()
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_have_count(0)
    page.unroute_all()
    ok_problems(page, "409")


def test_ending_a_link_asks_first(page):
    """S11.6: End Link asks; No keeps it. Last, as the module's link ends."""
    visit(page, "/ui/settings/links")
    r = row(page, "doe-parents")
    r.get_by_role("button", name="End Link").click()
    ask = page.get_by_role("alertdialog")
    expect(ask.locator("#confirm-title")).to_have_text("End this link?")
    ask.get_by_role("button", name="No").click()
    expect(ask).to_have_count(0)
    r.get_by_role("button", name="End Link").click()
    ask.get_by_role("button", name="Yes").click()
    toast(page, "Link ended")
    expect(page.locator(LINKS)).to_contain_text(re.compile(r"Ended: .*doe-parents \(.+\)\."))
    expect(page.locator(COPIES)).to_contain_text("No linked copies yet")
    ok_problems(page)
