"""The orders the requirements fix, in headless Chromium and in the hand-written mockup: the
navigation as S12.2 lists it, and Settings' sections as S16 numbers them (Storage after
Backups, Connector after Linked servers)."""

import re

import pytest
from browser import signed_in

from moolakata import paths

pytestmark = pytest.mark.browser

REQ = paths.ROOT / "docs" / "requirements"
MOCKUP = (paths.ROOT / "docs" / "mockups" / "MoolaKata-mock.html").read_text()


def s12_2() -> list[str]:
    """The navigation's entries, S12.2's first-level items in order up to the user tile."""
    text = (REQ / "S12-web-ui-02-navigation.md").read_text()
    out: list[str] = []
    for m in re.finditer(r"^   (\d+)\. (.*)$", text, re.M):
        if "user tile" in m.group(2):
            break
        out += re.findall(r"\*\*(.+?)\*\*", re.split(r"[:;]", m.group(2))[0])
    return out


def s16() -> list[str]:
    """Settings' sections in S16's order: as numbered, but Storage (17) follows Backups and
    Connector (18) follows Linked servers."""
    text = (REQ / "S16-settings.md").read_text()
    named = {int(n): x.lower() for n, x in re.findall(r"^(\d+)\. \*\*(.+?)\*\*", text, re.M)}
    order = [named[n] for n in sorted(named) if n < 17]
    order.insert(order.index("backups") + 1, named[17])
    order.insert(order.index("linked servers") + 1, named[18])
    return order


def mock_list(name: str) -> list[str]:
    body = re.search(rf"^const {name} ?= ?\[(.*?)\];$", MOCKUP, re.M | re.S)
    assert body, name
    return re.findall(r"\['[\w-]+', '([^']+)'", body.group(1))


def test_the_requirements_lists_read_as_expected():
    assert s12_2()[:2] == ["Dashboard", "Accounts"]
    assert s12_2()[-3:] == ["Alerts", "Users and Groups", "Settings"]
    assert s16()[:2] == ["general", "email (smtp)"]
    assert s16()[6:10] == ["bitcoin", "imports", "linked servers", "connector"]


def test_the_navigation_is_in_s12_2s_order_in_the_app_and_the_mockup(browser, household):
    page, problems = signed_in(browser, household, "/ui/", ".side nav .nav-item")
    shown = page.locator(".side nav .nav-item .nav-label").all_inner_texts()
    want = s12_2()
    assert set(shown) <= set(want), "every entry is one S12.2 lists"
    assert shown == [x for x in want if x in shown]
    assert shown[-2:] == ["Users and Groups", "Settings"], "an admin's entries at the foot"
    mock = mock_list("NAV") + mock_list("FOOT_NAV") + mock_list("ADMIN_NAV")
    assert mock == want
    assert problems == []
    page.close()


def test_settings_sections_are_in_s16s_order_in_the_app_and_the_mockup(browser, household):
    page, problems = signed_in(browser, household, "/ui/settings", ".settings-nav a")
    shown = [x.lower() for x in page.locator(".settings-nav a").all_inner_texts()]
    assert shown == s16()
    assert [x.lower() for x in mock_list("SETTINGS_SECS")] == s16()
    assert problems == []
    page.close()
