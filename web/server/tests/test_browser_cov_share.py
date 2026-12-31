"""The Share dialog driven in headless Chromium (requirements S10.4, S11.5.1): a grant taken
away and given again is the one it had, changed; a server no one else uses says so; a linked
server's people are offered None or Read, named by the server and its household, and once one
reads, Include receipts sends the account's files too."""

import json

import pytest
from browser import made, pass_on, row_by_id, signed_in, wait
from edits import make

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_share")]
BANKING = '[role=grid][aria-label="Banking accounts"]'


def share(page, a: dict) -> None:
    """An account's Share pressed on its row: the household's accounts grow with every test a
    worker runs, so its row is scrolled to first."""
    row = row_by_id(page, BANKING, a["id"])
    row.get_by_role("button", name=f"Share {a['name']}…", exact=True).click()


def seg(page, who: str, allow: str):
    page.click(f'.dialog [aria-label="Access for {who}"] button:has-text("{allow}")')


def chosen(page, who: str) -> str:
    return page.locator(f'.dialog [aria-label="Access for {who}"] [aria-checked=true]').inner_text()


def test_a_grant_taken_away_and_given_again_is_changed_not_made_anew(browser, household):
    h = household
    b = made(make(h.c, "Bdgt", name="Cov shared budget", accountIds=[]))
    page, problems = signed_in(
        browser, h, f"/ui/budgets/{b['id']}/month", 'button:has-text("Share")'
    )
    page.get_by_role("button", name="Share", exact=True).click()
    wait(page, '[aria-label="Access for John Doe"]', problems)
    seg(page, "John Doe", "Read")
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    page.get_by_role("button", name="Share", exact=True).click()
    wait(page, '[aria-label="Access for John Doe"]', problems)
    assert chosen(page, "John Doe") == "Read"
    seg(page, "John Doe", "None")
    seg(page, "John Doe", "Write")
    assert chosen(page, "John Doe") == "Write"
    page.click(".dialog footer button.primary")
    wait(page, ".dialog", problems, state="detached")
    [john] = [
        u for u in h.c.get(f"/ui/api/shares/budget/{b['id']}").json()["users"]
        if u["displayName"] == "John Doe"
    ]  # fmt: skip
    assert john["allow"] == "write" and john["version"] > 1
    assert problems == []
    page.close()


def test_a_linked_servers_people_read_and_include_receipts(browser, household):
    """S11.5.1, S13.7.2: with no one else on this server, it says so; a linked server's people
    are listed under it, by its household's name where it has one; once one of them reads the
    account, Include receipts is offered, and turned on and off."""
    h = household
    a = made(make(h.c, "Acct", name="Cov shared checking", type="checking"))

    def linked(route):
        got = pass_on(route)
        body = got.json()
        body["users"] = []
        body["links"] = [
            {"linkId": "Link_one", "serverName": "Lake house", "householdName": "The Lakes",
             "users": [{"id": "User_lake1", "displayName": "Lee Lake"},
                       {"id": "User_lake2", "displayName": "Lou Lake"}]},
            {"linkId": "Link_two", "serverName": "Studio", "householdName": None,
             "users": [{"id": "User_studio", "displayName": "Sam Studio"}]},
        ]  # fmt: skip
        route.fulfill(response=got, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/accounts", BANKING)
    page.route(f"**/ui/api/shares/account/{a['id']}", linked)
    share(page, a)
    wait(page, '[aria-label="Access for Lee Lake"]', problems)
    d = page.locator(".dialog")
    assert d.locator(".share-list", has_text="No one else uses this server yet").count() == 1
    heads = [" ".join(t.split()) for t in d.locator(".share-list h4").all_inner_texts()]
    assert heads == ["People", "Groups", "On Lake house The Lakes", "On Studio"]
    assert d.locator('[aria-label="Access for Lee Lake"] button').all_inner_texts() == [
        "None",
        "Read",
    ]
    switch = d.get_by_role("switch", name="Include receipts for Lake house")
    assert switch.count() == 0
    seg(page, "Lee Lake", "Read")
    switch.wait_for()
    assert switch.get_attribute("aria-checked") == "false"
    switch.click()
    assert switch.get_attribute("aria-checked") == "true"
    # One more of theirs reading is given the documents as the others have them.
    seg(page, "Lou Lake", "Read")
    switch.click()
    assert switch.get_attribute("aria-checked") == "false"
    assert d.get_by_role("switch", name="Include receipts for Studio").count() == 0
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()


def test_with_no_groups_to_show_the_share_dialog_has_no_groups_heading(browser, household):
    """S10.4: each list is under a heading, and a list with no one in it has none: with no
    groups to show, no Groups."""
    h = household
    a = made(make(h.c, "Acct", name="Cov groupless checking", type="checking"))

    def groupless(route):
        got = pass_on(route)
        body = got.json()
        body["groups"] = []
        route.fulfill(response=got, body=json.dumps(body))

    page, problems = signed_in(browser, h, "/ui/accounts", BANKING)
    page.route(f"**/ui/api/shares/account/{a['id']}", groupless)
    share(page, a)
    wait(page, '[aria-label="Access for John Doe"]', problems)
    heads = page.locator(".dialog .share-list h4").all_inner_texts()
    assert "Groups" not in heads and heads[0] == "People"
    assert problems == []
    page.unroute_all(behavior="ignoreErrors")
    page.close()
