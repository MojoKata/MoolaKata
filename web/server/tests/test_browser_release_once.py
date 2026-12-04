"""Settings › Linked Servers in headless Chromium against the seeded dev server (requirements
S16.9): Release linked keys after, saved as it is left, shows what it saved until the settings
are read again, so leaving it then saves nothing more, the old value least of all."""

import pytest
from browser import RESET_RETRIES
from devapp import visit
from playwright.sync_api import expect

# Its tests share one page and its dev server, one after another.
pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("release_once")]


def test_leaving_the_field_before_the_settings_are_read_again_saves_nothing_more(page):
    visit(page, "/ui/settings/links")
    release = page.locator("#f-link-release")
    expect(release).to_have_value("1h")
    # The settings read after the save are held, as a slow answer is.
    held = []
    page.route("**/ui/api/settings", lambda route: held.append(route))
    saves: list[str | None] = []
    page.on("request", lambda r: r.url.endswith("/ui/api/save") and saves.append(r.post_data))
    release.fill("30m")
    release.press("Enter")
    expect(page.locator(".toast", has_text="Saved")).to_have_count(1)
    expect(release).to_have_value("30m")  # what was saved, not the value read before it
    release.press("Tab")
    page.unroute("**/ui/api/settings")
    for route in held:
        route.fallback()
    expect(release).to_have_value("30m")
    assert len(saves) == 1
    got = page.request.get(page.base + "/ui/api/settings", max_retries=RESET_RETRIES).json()
    got = got["values"]
    assert got["linkReleaseMinutes"] == 30
    assert page.problems == []
