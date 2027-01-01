"""A linked copy's release, as the screens show it, against the seeded dev server (requirements
S11.7.3, S11.10, S12.10.6): Settings › Linked Servers says whether doe-parents' release runs
here, its version marked *(missing)* with its dropdown while nothing draws it, and *inbox
full* (waiting for an unlock) at the inbox's cap; the household's window says what's missing
while no worker can run it. The server's answers are changed in the page, so no release is
fetched."""

import json
import re

import pytest
from browser import GRID_ROWS, pass_on
from devapp import api_items, toast, visit, wait_guide
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("link_worker")]

COPIES = '.card:has(h3:text-is("Linked Copies"))'


def _unroute(page) -> None:
    """This test's changed answers taken off, so the next test's never meet them. One may still
    be running for a list the page no longer waits for (Settings asks for its list again after
    a choice, and the request before it is dropped): its fulfill then finds its request
    handled already, which is no fault of the test's, so it is let fail quietly, as the other
    tests' teardowns do."""
    page.unroute_all(behavior="ignoreErrors")


def _links(page, line=None, **copy) -> list[str]:
    """Settings' list of links answered with doe-parents' copy changed, and its release's line
    (`line`, S11.7.3); returns what was posted to choose its release."""
    posted: list[str] = []

    def listed(route):
        r = pass_on(route)
        body = r.json()
        for link in body["links"]:
            if link.get("linkedCopy") and link["peerName"] == "doe-parents":
                link["linkedCopy"].update(copy)
                if line is not None:
                    link["release"] = {**BLANK_LINE, **line}
        route.fulfill(response=r, body=json.dumps(body))

    def pick(route):
        posted.append(route.request.post_data_json)
        route.fulfill(status=200, content_type="application/json", body=json.dumps({}))

    page.route("**/ui/api/settings/links", listed)
    page.route("**/ui/api/settings/links/*/release-pick", pick)
    return posted


BLANK_LINE = {"version": "1.6.0", "build": None, "mark": None, "uploadedBy": None,
              "uploadedAt": None, "pickedBy": None, "pickedAt": None, "choices": [],
              "noArch": None}  # fmt: skip
STEP = (
    "version 1.6.0 is not here (upload it, or turn on downloads, in Settings › Linked Servers)"
)
NO_BUILD = (
    "Copy not drawn: doe-parents reports no build (upload its build in Releases and choose it "
    "from its version's (missing) menu)"
)
CHOICE = {"id": "Rels_b", "release": "1.6.0-dev", "build": "bbbbbbbb", "attested": False,
          "by": "Jane", "at": "2026-12-27T15:00:00Z"}  # fmt: skip


def test_settings_marks_a_release_missing_and_its_dropdown_chooses_an_upload(page):
    """S11.7.3: nothing here draws it: *(missing)*, its dropdown the uploads that copy may use,
    and Releases…; one chosen is posted for the link."""
    posted = _links(
        page,
        line={"version": "1.6.0-dev", "mark": "missing", "choices": [CHOICE]},
        release="1.6.0-dev",
        releaseState="no-build",
        releaseMissing=NO_BUILD,
    )
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        line = row.locator('[data-help="its-release"]')
        expect(line).to_contain_text("Version 1.6.0-dev (missing)")
        expect(line.locator(".pill")).to_have_text("cannot show yet")
        expect(line.locator(".pill")).to_have_attribute(
            "data-tip",
            f"{NO_BUILD}. The copy keeps taking what doe-parents sends, and shows once its "
            "release runs here.",
        )
        mark = line.get_by_role("button", name="(missing)")
        expect(mark).to_have_attribute(
            "data-tip", "Nothing here draws it: choose an upload, or open Releases"
        )
        mark.click()
        menu = page.get_by_role("menu")
        expect(menu.get_by_role("menuitem", name="Releases…")).to_be_visible()
        menu.get_by_role("menuitem", name="1.6.0-dev · build bbbbbbbb").click()
        toast(page, "Chosen for the copy from doe-parents")
        assert posted == [{"releaseId": "Rels_b"}]
    finally:
        _unroute(page)
    assert page.problems == []


def test_a_missing_release_on_an_architecture_none_is_built_for_says_so(page):
    _links(
        page,
        line={
            "mark": "missing",
            "noArch": "No release is built for riscv64, this server's "
            "architecture: upload a build made for it.",
        },
        release="1.6.0",
        releaseState="no-arch",
        releaseMissing="x",
    )
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        mark = row.get_by_role("button", name="(missing)")
        expect(mark).to_have_attribute(
            "data-tip",
            "No release is built for riscv64, this server's architecture: upload a build made "
            "for it.",
        )
        mark.click()
        page.get_by_role("menu").get_by_role("menuitem", name="Releases…").click()
        expect(page.locator("#releases [data-upload]")).to_be_focused()
    finally:
        _unroute(page)
    assert page.problems == []


def test_downloads_are_one_switch_saved_at_once(page):
    """S11.10.2.1: Download the releases linked servers need, on by default, turned off and on
    again, each saved at once."""
    visit(page, "/ui/settings/links")
    switch = page.locator("#releases").get_by_role("switch", name=re.compile("^Download the"))
    expect(switch).to_have_attribute("aria-checked", "true")
    switch.click()
    toast(page, "Downloads off")
    expect(switch).to_have_attribute("aria-checked", "false")
    switch.click()
    toast(page, "Downloads on")
    expect(switch).to_have_attribute("aria-checked", "true")
    assert page.problems == []


def test_settings_says_a_release_runs_here_and_a_full_inbox_waits_for_an_unlock(page):
    _links(page, inboxFull="inbox full: waiting for an unlock", waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        expect(row.get_by_role("button", name="(missing)")).to_have_count(0)
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_text("inbox full")
        expect(pill).to_have_attribute("data-tip", re.compile(r"^Waiting for an unlock: "))
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_full_inbox_waits_for_what_its_release_is_missing(page):
    # S11.9.5.4, S11.10.4: at the cap with no worker for its release, unlocked or not, the
    # pill says what applying the inbox needs.
    full = f"inbox full: {STEP}"
    _links(page, inboxFull=full, waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_text("inbox full")
        expect(pill).to_have_attribute(
            "data-tip",
            "Version 1.6.0 is not here (upload it, or turn on downloads, in Settings › Linked "
            "Servers). No more data is pulled until its changes are applied. What is shared and "
            "removed still arrives, and the next pull after the changes are applied carries on "
            "from here.",
        )
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_full_inbox_its_worker_couldnt_apply_is_tried_again(page):
    # S11.9.5.3, S11.9.5.5: unlocked with its release ready, a full inbox waits on its worker,
    # which couldn't start or open the copy; each exchange tries again.
    _links(page, inboxFull="inbox full: its worker could not apply it", waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_text("inbox full")
        expect(pill).to_have_attribute(
            "data-tip",
            "No more data is pulled until its changes are applied: its worker could not apply "
            "them, and each exchange tries again. What is shared and removed still arrives, and "
            "the next pull after the changes are applied carries on from here.",
        )
    finally:
        _unroute(page)
    assert page.problems == []


def test_settings_says_a_locked_full_inbox_waits_for_an_unlock_and_its_release(page):
    # S11.9.5.5: locked, and no worker for its release, the pill names both steps, the unlock
    # first.
    both = f"inbox full: waiting for an unlock, and {STEP}"
    _links(page, inboxFull=both, waiting=1000)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        pill = row.locator('[data-help="inbox-full"] .pill')
        expect(pill).to_have_attribute(
            "data-tip",
            "Waiting for an unlock. Version 1.6.0 is not here (upload it, or turn on "
            "downloads, in Settings › Linked Servers). No more data is pulled until its changes "
            "are applied. "
            "What is shared and removed still arrives, and the next pull after the changes are "
            "applied carries on from here.",
        )
    finally:
        _unroute(page)
    assert page.problems == []


UNPUBLISHED = (
    "Copy not drawn: doe-parents runs version 1.6.0-dev, which is not a published release "
    "(upload its build in Settings › Linked Servers)"
)


def test_the_window_says_whats_missing_while_no_worker_can_run_its_release(page):
    (home,) = api_items(page, "/ui/api/linked")
    link = home["linkId"]

    def state(route):
        r = pass_on(route)
        body = r.json()
        missing = UNPUBLISHED
        body.update(release="1.6.0-dev", releaseMissing=missing, releaseMark="missing")
        full = (
            "inbox full: version 1.6.0-dev is not a published release (upload its build in "
            "Settings › Linked Servers)"
        )
        body.update(inboxFull=full, waiting=1000)
        route.fulfill(response=r, body=json.dumps(body))

    page.route(f"**/ui/api/linked/{link}", state)
    try:
        visit(page, f"/ui/linked/{link}/")
        card = page.locator('.content [data-help="cant-show"]')
        expect(card).to_contain_text(UNPUBLISHED)
        # Its sync line at the inbox's cap says what applying it needs (S11.9.5.5, S12.10.6).
        expect(card.locator("p.small")).to_have_text(
            re.compile(
                r"^synced .+ · inbox full: version 1\.6\.0-dev is not a published release "
                r"\(upload its build in Settings › Linked Servers\)$"
            )
        )
        expect(page.locator(".side nav .nav-item")).to_have_count(0)
        expect(page.locator(".topbar h1")).to_contain_text("Cannot Show Yet")
        wait_guide(page, "linked-cant-show")
    finally:
        _unroute(page)
    assert page.problems == []


NOTICE = (
    "Copy drawn by an old release: doe-parents runs version 1.2.0 from March 2025 (ask them to "
    "update)"
)


def test_an_old_release_is_shown_with_its_notice_in_settings_and_its_window(page):
    from moolakata.dev.seed_links import words

    _links(page, release="1.2.0", releaseNotice=NOTICE)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        expect(row.locator('[data-help="its-release"] .pill')).to_have_text("ready")
        expect(row.locator('[data-help="old-release"]')).to_have_text(NOTICE)
    finally:
        _unroute(page)
    (home,) = api_items(page, "/ui/api/linked")
    link = home["linkId"]

    def state(route):
        r = pass_on(route)
        body = r.json()
        body.update(release="1.2.0", releaseNotice=NOTICE)
        route.fulfill(response=r, body=json.dumps(body))

    def drawn_by_it(route):
        # The window's page as 1.2.0's own would be (S11.10.1): this server's files, named
        # as that release's, so the page doesn't ask for its release's own page again.
        r = pass_on(route)
        html = re.sub(r'(name="mk-version" content=")[^"]*', r"\g<1>1.2.0", r.text())
        route.fulfill(response=r, body=html)

    page.route(f"**/ui/api/linked/{link}", state)
    page.route(f"**/ui/linked/{link}/", drawn_by_it)
    try:
        visit(page, f"/ui/linked/{link}/")
        if page.locator(".locked-card").count():
            page.fill("#f-access-key", words())
            page.get_by_role("button", name="Open").click()
        expect(page.locator(".content .peer-strip")).to_be_visible()
        expect(page.locator(".content .notice.attention")).to_contain_text(NOTICE)
    finally:
        _unroute(page)
    assert page.problems == []


# --- Upload Release… (S11.7.4, S11.10.2.2, S11.10.2.3) ------------------------------------------


def _tar(version: str, arch: str) -> bytes:
    """A bundle's start as the release workflow writes it: its manifest first."""
    import io
    import tarfile

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as tar:
        data = json.dumps({"format": 1, "version": version, "arch": arch}).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _uploads(page, bundle_answer=None, version: str = "1.6.0") -> dict:
    """Upload Release's two calls answered here: what each was sent."""
    sent: dict = {}

    def start(route):
        sent["start"] = route.request.post_data_json
        route.fulfill(
            status=201,
            content_type="application/json",
            body=json.dumps({"id": "up1", "expiresAt": "2026-12-28T10:00:00Z"}),
        )

    def bundle(route):
        sent["bundle"] = (route.request.headers.get("content-type"), route.request.post_data_buffer)
        if bundle_answer is not None:
            route.fulfill(**bundle_answer)
            return
        entry = {**ENTRIES[0], "release": version, "links": ["doe-parents"]}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(entry))

    page.route("**/ui/api/settings/releases/uploads", start)
    page.route("**/ui/api/settings/releases/uploads/*/bundle", bundle)
    return sent


def _dialog(page):
    from devapp import check_guide

    visit(page, "/ui/settings/links")
    page.locator("#releases").get_by_role("button", name="Upload Release…").click()
    dialog = page.locator(".dialog-layer:not([inert]) .dialog")
    dialog.wait_for()
    wait_guide(page, "dialog-upload-release")
    check_guide(page, ".dialog-layer:not([inert]) .dialog", "Upload Release")
    return dialog


def test_upload_release_takes_a_published_release_and_its_attestation(page):
    sent = _uploads(page)
    try:
        dialog = _dialog(page)
        expect(dialog.locator("#f-dev-build")).not_to_be_checked()
        upload = dialog.get_by_role("button", name="Upload")
        expect(upload).to_have_attribute("aria-disabled", "true")
        bundle = _tar("1.6.0", "amd64")
        dialog.locator("#f-release-bundle").set_input_files(
            {"name": "b.tar", "mimeType": "application/x-tar", "buffer": bundle}
        )
        proof = b'{"mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json"}'
        dialog.locator("#f-release-attestation").set_input_files(
            {"name": "b.tar.sigstore.json", "mimeType": "application/json", "buffer": proof}
        )
        upload.click()
        toast(
            page,
            "Version 1.6.0 checked against its attestation and installed: it draws the copy from "
            "doe-parents",
        )
        assert sent["start"] == {"unattested": False, "attestation": proof.decode()}
        assert sent["bundle"] == ("application/octet-stream", bundle)
    finally:
        _unroute(page)
    assert page.problems == []


def test_a_dev_build_is_confirmed_before_it_is_uploaded(page):
    from devapp import check_guide

    sent = _uploads(page, version="1.6.0-dev")
    try:
        dialog = _dialog(page)
        dialog.locator("#f-dev-build").check()
        expect(dialog.locator("#f-release-attestation")).to_have_count(0)
        dialog.locator("#f-release-bundle").set_input_files(
            {"name": "b.tar", "mimeType": "application/x-tar", "buffer": _tar("1.6.0-dev", "amd64")}
        )
        dialog.get_by_role("button", name="Upload").click()
        asked = page.locator(".dialog-layer:not([inert]) .dialog")
        expect(asked).to_contain_text("This build is not attested: nothing checks its code.")
        expect(asked).to_contain_text("Its manifest" + "version 1.6.0-dev · amd64")
        wait_guide(page, "dialog-dev-build")
        check_guide(page, ".dialog-layer:not([inert]) .dialog", "Upload without Attestation?")
        asked.get_by_role("button", name="Cancel").click()
        expect(page.locator(".dialog-layer .dialog")).to_have_count(1)
        assert "start" not in sent, "nothing sent until it is confirmed"
        dialog.get_by_role("button", name="Upload").click()
        page.get_by_role("button", name="Upload Build").click()
        toast(
            page,
            "Version 1.6.0-dev uploaded without attestation: it draws the copy from doe-parents",
        )
        assert sent["start"] == {"unattested": True, "attestation": None}
    finally:
        _unroute(page)
    assert page.problems == []


def test_an_upload_refused_says_so_at_the_file(page):
    refused = {
        "status": 422,
        "content_type": "application/problem+json",
        "body": json.dumps(
            {
                "status": 422,
                "code": "bundle-is-own-release",
                "detail": msg.text("bundle-is-own-release"),
                "errors": [
                    {
                        "field": "bundle",
                        "code": "bundle-is-own-release",
                        "message": msg.text("bundle-is-own-release"),
                    },
                    {
                        "field": "bundle",
                        "code": "bundle-arch-other",
                        "message": msg.text("bundle-arch-other", {"arch": "amd64"}),
                    },
                ],
            }
        ),
    }
    _uploads(page, refused)
    try:
        dialog = _dialog(page)
        dialog.locator("#f-dev-build").check()
        dialog.locator("#f-release-bundle").set_input_files(
            {"name": "b.tar", "mimeType": "application/x-tar", "buffer": b"not a tar"}
        )
        dialog.get_by_role("button", name="Upload").click()
        page.get_by_role("button", name="Upload Build").click()
        err = dialog.locator("#f-release-bundle-err")
        expect(err).to_contain_text(msg.text("bundle-is-own-release"))
        expect(err).to_contain_text(msg.text("bundle-arch-other", {"arch": "amd64"}))
        assert [x for x in page.problems if "422" not in x] == []
        page.problems.clear()  # the refusal asked for
    finally:
        _unroute(page)
    assert page.problems == []


DEV = {"by": "Jane", "at": "2026-12-27T15:00:00Z", "published": False}
UPLOADED = "A dev build, not a published release: uploaded by Jane on Dec 27, 2026"


def test_a_dev_build_is_marked_in_settings_and_its_windows_strip(page):
    from moolakata.dev.seed_links import words

    # An unattested upload: its dev pill alone, no (uploaded) beside it (S11.10.2.3).
    _links(page, line={"version": "1.6.0-dev"}, release="1.6.0-dev", devBuild=DEV)
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        pill = row.locator('[data-help="dev-build"] .pill')
        expect(pill).to_have_text("dev")
        expect(pill).to_have_attribute("data-tip", UPLOADED)
        expect(row.locator('[data-help="release-mark"]')).to_have_count(0)
        # An unattested build of a published version number says so (S11.10.2.3).
        _unroute(page)
        _links(page, release="1.6.0", devBuild={**DEV, "published": True})
        visit(page, "/ui/settings/links")
        expect(pill).to_have_attribute(
            "data-tip",
            "Not attested, though 1.6.0 is a published version: uploaded by Jane on Dec 27, 2026",
        )
    finally:
        _unroute(page)
    (home,) = api_items(page, "/ui/api/linked")
    link = home["linkId"]

    def state(route):
        r = pass_on(route)
        body = r.json()
        body.update(devBuild=DEV, release="1.6.0-dev", releaseMark=None)
        route.fulfill(response=r, body=json.dumps(body))

    page.route(f"**/ui/api/linked/{link}", state)
    try:
        visit(page, f"/ui/linked/{link}/")
        if page.locator(".locked-card").count():
            page.fill("#f-access-key", words())
            page.get_by_role("button", name="Open").click()
        strip = page.locator(".content .peer-strip")
        expect(strip.locator(".pill")).to_have_text("dev")
        expect(strip.locator(".pill")).to_have_attribute("data-tip", UPLOADED)
        expect(strip).not_to_contain_text("(uploaded)")
    finally:
        _unroute(page)
    assert page.problems == []


def test_an_attested_upload_is_marked_uploaded(page):
    """S11.7.3: an attested upload draws the copy: *(uploaded)*, who and when in its tooltip."""
    line = {"mark": "uploaded", "uploadedBy": "Jane", "uploadedAt": "2026-12-27T15:00:00Z"}
    _links(page, line=line, release="1.6.0")
    try:
        visit(page, "/ui/settings/links")
        row = page.locator(f"{COPIES} {GRID_ROWS}", has_text="doe-parents")
        mark = row.locator('[data-help="release-mark"]')
        expect(mark).to_have_text("(uploaded)")
        expect(mark).to_have_attribute("data-tip", "Uploaded by Jane on Dec 27, 2026")
        expect(row.locator('[data-help="dev-build"]')).to_have_count(0)
    finally:
        _unroute(page)
    assert page.problems == []


RELEASES = '.card:has(h3:text-is("Releases"))'
ENTRIES = [
    {"id": "Rels_a", "version": 1, "release": "1.6.0", "arch": "amd64", "build": "a" * 64,
     "attested": True, "publishedAt": "2026-06-01T12:00:00Z", "source": "download", "by": None,
     "at": "2026-12-20T15:00:00Z", "links": ["doe-parents", "doe-kids"]},
    {"id": "Rels_b", "version": 3, "release": "1.6.0-dev", "arch": "amd64", "build": "b" * 64,
     "attested": False, "publishedAt": None, "source": "upload", "by": "Jane",
     "at": "2026-12-27T15:00:00Z", "links": []},
]  # fmt: skip


def test_the_releases_grid_shows_each_entry_and_removes_one_no_copy_is_drawn_by(page):
    """S11.7.5: each entry's version and build, whether it is attested, where it came from
    (GitHub, or who uploaded it), when, and the links whose copy it draws; Remove, its row's
    icon-only action, shown off, with why, while a copy is drawn by it, and otherwise asked
    first, sent against the row's version, and said."""
    held, removed = list(ENTRIES), []

    def answer(route):
        if route.request.method == "DELETE":
            removed.append((route.request.url, route.request.headers.get("if-match")))
            held.pop()
            gone = {"id": "Rels_b", "deletedAt": "2026-12-28T15:00:00Z", "version": 3}
            route.fulfill(json={"deleted": gone})
            return
        route.fulfill(json={"items": held, "total": len(held), "offset": 0, "limit": 100})

    page.route(re.compile(r".*/ui/api/settings/releases(/[^/?]+)?(\?.*)?$"), answer)
    try:
        visit(page, "/ui/settings/links")
        card = page.locator(RELEASES)
        attested = card.locator(GRID_ROWS, has_text="1.6.0").filter(has_not_text="dev").first
        dev = card.locator(GRID_ROWS, has_text="1.6.0-dev")
        expect(attested).to_contain_text("build aaaaaaaa")
        expect(attested).not_to_contain_text("amd64")
        expect(attested.locator(".pill", has_text="attested")).to_have_attribute(
            "data-tip", "Its attestation entered the transparency log on Jun 1, 2026."
        )
        expect(attested).to_contain_text("GitHub")
        expect(attested.locator('[data-tip^="Drawing"]')).to_have_attribute(
            "data-tip", "Drawing the copy from doe-parents, doe-kids"
        )
        keep = attested.get_by_role("button", name="Remove version 1.6.0")
        expect(keep).to_have_attribute("aria-disabled", "true")
        expect(keep).to_have_attribute(
            "data-tip", "Cannot be removed while in use by linked servers"
        )
        expect(dev.locator(".pill", has_text="dev")).to_have_attribute(
            "data-tip", "Uploaded without attestation: nothing checks its code."
        )
        expect(dev).to_contain_text("Jane")
        expect(dev).to_contain_text("Dec 27, 2026")
        # Asked first: No keeps it.
        dev.get_by_role("button", name="Remove version 1.6.0-dev").click()
        ask = page.get_by_role("alertdialog")
        expect(ask.locator("#confirm-title")).to_have_text("Remove This Release?")
        ask.get_by_role("button", name="No").click()
        expect(ask).to_have_count(0)
        assert removed == []
        dev.get_by_role("button", name="Remove version 1.6.0-dev").click()
        ask.get_by_role("button", name="Yes").click()
        toast(page, "Removed version 1.6.0-dev")
        expect(dev).to_have_count(0)
        expect(card.locator(GRID_ROWS)).to_have_count(1)
        assert [(url.rsplit("/", 1)[1], match) for url, match in removed] == [("Rels_b", '"3"')]
    finally:
        _unroute(page)
    assert page.problems == []
