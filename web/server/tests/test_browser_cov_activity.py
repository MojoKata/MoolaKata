"""Activity (requirements S10.8), in headless Chromium: the account filter, who an entry names
(a person, MoolaKata itself, the host), the reload tool once an entry arrives, and the screen's
empty and failed states."""

import re

import httpx
import pytest
from browser import Household, client, made, signed_in, wait
from edits import make
from playwright.sync_api import expect

pytestmark = pytest.mark.browser

ROWS = "main .grid-item > .grid-row:not(.loading)"
# The grid's columns (S12.2.13): When, Affected, Action, Who.
AFFECTED, ACTION, WHO = ("[role=gridcell]:nth-child(2)", "[role=gridcell]:nth-child(3)",
                         "[role=gridcell]:nth-child(4)")  # fmt: skip
# The list itself, not its count of newer entries.
LIST = re.compile(r"/ui/api/activity\?")


def host_socket(h: Household, tmp_path_factory) -> str:
    """The shared server's host-commands socket (S13.6), beside the config it was started with."""
    port = h.base.rsplit(":", 1)[1]
    for config in tmp_path_factory.getbasetemp().glob("*/moolakata.toml"):
        if f"port = {port}\n" in config.read_text():
            return str(config.parent / "run" / "sock")
    raise AssertionError(f"no config for {h.base}")


def test_who_an_entry_names_a_person_or_system_and_what_it_was_done_through(
    browser, household, tmp_path_factory
):
    """S10.8, S10.1.10: a sign-in that fails is System's; a backup made on the host is System's,
    through the host; each shown as the System pill, the host after it."""
    h = household
    with client(h.base) as anon:
        r = anon.post("/ui/api/session", json={"login": "nobody-here", "password": "wrong one"})
        assert r.status_code == 401, r.text
    transport = httpx.HTTPTransport(uds=host_socket(h, tmp_path_factory))
    with httpx.Client(transport=transport, base_url="http://host", timeout=60) as host:
        assert host.post("/host/backup").status_code == 200
    page, problems = signed_in(browser, h, "/ui/activity", ROWS)
    host_row = page.locator(ROWS, has_text="A backup was made on the host")
    assert host_row.first.locator(".pill").inner_text() == "System"
    assert host_row.first.locator(WHO).inner_text() == "System\nvia the host"
    failed = page.locator(ROWS, has_text="A sign-in as something failed")
    assert failed.first.locator(".pill").inner_text() == "System"
    assert failed.first.locator(WHO).inner_text() == "System"
    # A person's entry carries their avatar and name, never a pill.
    mine = page.locator(ROWS, has_text="Admin").first
    assert mine.locator(".mark").inner_text().split() == ["A", "Admin"]
    expect(mine.locator(".pill")).to_have_count(0)
    assert problems == []
    page.close()


def test_an_account_chosen_shows_its_entries_alone_and_none_says_nothing_yet(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/activity", ROWS)
    names = page.eval_on_selector_all("#f-account option", "os => os.map((o) => o.textContent)")
    # The household's accounts by their names now: other tests rename them.
    checking = h.c.get(f"/ui/api/accounts/{h.checking['id']}").json()["name"]
    assert names[0] == "Everything" and checking in names
    with page.expect_response(lambda r: "account=" + h.checking["id"] in r.url):
        page.select_option("#f-account", value=h.checking["id"])
    wait(page, ROWS, problems)
    texts = page.locator(f"{ROWS} {ACTION}").all_inner_texts()
    assert texts and all(checking in t for t in texts), texts
    # What each entry affected: the account, as it is named now.
    assert set(page.locator(f"{ROWS} {AFFECTED}").all_inner_texts()) == {checking}
    # Nothing new about it arrived: entries since about other accounts don't make it stale.
    expect(page.locator(".grid-reload")).to_have_count(0)
    # An account with no entry about it: none of its own shows.
    page.route(LIST, lambda route: route.fulfill(json={"items": [], "total": 0}))
    page.select_option("#f-account", value=h.extra["savings"]["id"])
    wait(page, 'main .grid-bodycell:has-text("Nothing yet")', problems)
    expect(page.locator(ROWS)).to_have_count(0)
    assert problems == []
    page.close()


def test_an_entry_made_meanwhile_shows_the_reload_tool_which_brings_it_in(browser, household):
    """S12.20.1.1: an entry that arrives leaves the rows in view as they are; the reload tool
    says the result is out of date and reads it afresh."""
    h = household
    page, problems = signed_in(browser, h, "/ui/activity", ROWS)
    first = page.locator(ROWS).first.inner_text()
    made(make(h.c, "Acct", name="Activity newer", type="checking"))
    reload = page.locator(".toolbar .grid-reload")
    wait(page, ".toolbar .grid-reload", problems)
    expect(reload).to_have_attribute("data-tip", "Your search result is out of date")
    assert page.locator(ROWS).first.inner_text() == first
    reload.click()
    wait(page, f'{ROWS}:has-text("made the account Activity newer")', problems)
    expect(reload).to_have_count(0)
    assert problems == []
    page.close()


def test_activity_that_fails_to_load_says_so(browser, household):
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(LIST, lambda route: route.fulfill(status=500, json={}))
    page.goto(h.base + "/ui/activity")
    wait(page, 'main .grid-bodycell:has-text("These rows didn\'t load")', problems)
    expect(page.get_by_role("button", name="Try Again")).to_have_count(1)
    assert [p for p in problems if "500 for" not in p] == []
    page.close()
