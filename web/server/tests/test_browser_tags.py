"""Tags in headless Chromium (requirements S2.6.1, S12.2.3.3, S12.18.12.1): Transactions › Tags
with each tag as its chip, its kind, its color and its counts, Make Public, Rename and Delete
asked first, a color chosen from the tag's color picker button, another's public tag shown
off; and a record's tag box, which adds only a tag's whole name, refuses at Save a name no tag
has, and makes one with New Tag, private while Private is on."""

import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from browser import (
    PASSWORD,
    RESET_RETRIES,
    SAVED_TOAST,
    choose,
    client,
    made,
    open_page,
    signed_in,
    wait,
)
from edits import change, make, new_id, share
from playwright.sync_api import expect

from moolakata import words as msg

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("tags")]

TESS_PW = "a long passphrase for tess"
ROWS = ".grid-item > .grid-row:not(.loading)"
# The palette's names, by key (S12.8.1), as a screen reader hears each swatch.
NAMES = ["red", "orange", "yellow", "olive", "green", "teal"]
NAMES += ["cyan", "blue", "periwinkle", "violet", "purple", "magenta"]
HUES = {f"c{n}": name for n, name in enumerate(NAMES, 1)}


def new_tag(c, name: str, public: bool = False) -> dict:
    op = {"op": "create", "entity": "Tag", "id": new_id("Tag"), "fields": {"name": name,
          "public": public}}  # fmt: skip
    r = c.post("/ui/api/save", json={"ops": [op]})
    assert r.status_code == 200, r.text
    return r.json()["saved"][0]["record"]


def tags_of(c) -> dict[str, dict]:
    return {
        f"{t['name']}:{'public' if t['public'] else 'private'}": t
        for t in c.get("/ui/api/tags").json()["items"]
    }


@pytest.fixture(scope="module")
def tagged(household):
    """The admin's private cov-desk and public cov-trip, both on a transaction of theirs."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    desk, trip = new_tag(h.c, "cov-desk"), new_tag(h.c, "cov-trip", public=True)
    t = made(make(h.c, "Txn", accountId=h.checking["id"], date="2026-11-02", amount="-9.00",
                  payee="Cov stationer", tagIds=[desk["id"], trip["id"]]))  # fmt: skip
    return {"desk": desk, "trip": trip, "txn": t}


@pytest.fixture(scope="module")
def tess(household):
    """Tess, invited by the admin, who has joined: no admin."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    user = made(make(h.c, "User", displayName="Tess Ray", username="tesstags",
                     email="tesstags@home.lan", sex="female"))  # fmt: skip
    written = [m for m in h.c.get("/ui/api/settings/email").json()["outbox"]
               if m["state"] == "kept"]  # fmt: skip
    [mail] = [m for m in written if "tesstags@home.lan" in m["recipient"]]
    text = h.c.get(f"/ui/api/settings/email/outbox/{mail['id']}").json()["text"]
    token = re.search(r"https?://\S+#(\S+)", text).group(1)
    with httpx.Client(base_url=h.base, headers={"Origin": h.base}) as anon:
        made(anon.post("/ui/api/invitations/accept", json={"token": token, "password": TESS_PW}))
    return user


def tags_page(browser, h, login: str = "admin", password: str = PASSWORD, path: str = "tags"):
    page, problems = open_page(browser, h.base + "/ui/")
    r = page.request.post(h.base + "/ui/api/session",
                          data={"login": login, "password": password},
                          headers={"Origin": h.base}, max_retries=RESET_RETRIES)  # fmt: skip
    assert r.ok, r.text()
    page.goto(h.base + f"/ui/transactions/{path}".rstrip("/"))
    wait(page, ROWS, problems)
    return page, problems


def row(page, name: str):
    return page.locator(ROWS, has=page.locator(".pill.chip", has_text=re.compile(f"^{name}$")))


def test_each_tag_is_its_chip_with_its_kind_color_and_counts(browser, household, tagged):
    """S12.2.3.3: a private tag's chip shows its padlock, a public one's none; each in its
    color, with how many transactions and documents it is on."""
    page, problems = tags_page(browser, household)
    desk, trip = row(page, "cov-desk"), row(page, "cov-trip")
    expect(desk.locator(".tag-lock")).to_have_attribute("aria-label", "Private: only you see it")
    expect(trip.locator(".tag-lock")).to_have_count(0)
    expect(desk).to_contain_text("private")
    expect(trip).to_contain_text("public")
    color = trip.locator("button.color-btn")
    key = tagged["trip"]["color"]
    expect(color).to_have_attribute("aria-label", f"Color for “cov-trip”: {HUES[key]}")
    expect(trip.locator(".pill.chip")).to_have_attribute(
        "style", re.compile(rf"--tc:\s*var\(--{key}\)")
    )
    expect(trip).to_contain_text("1")
    # Make Public is a private tag's alone: a row action, shown off on a public one (S12.20.19).
    expect(desk.get_by_role("button", name="Make Public…")).not_to_have_attribute(
        "aria-disabled", "true"
    )
    public = trip.get_by_role("button", name="Make Public…")
    expect(public).to_have_attribute("aria-disabled", "true")
    expect(public).to_have_attribute("data-tip", "It is public already")
    assert problems == []
    page.close()


def test_a_color_chosen_from_the_menu_is_the_tags(browser, household, tagged):
    """S2.6.1.5.2, S17.3.10.9, S12.8.1: the swatch opens the palette's twelve, the tag's own
    marked; a click on another sets it, kept as its key, everywhere the tag shows."""
    h = household
    page, problems = tags_page(browser, h)
    trip = row(page, "cov-trip")
    trip.locator("button.color-btn").click()
    menu = page.get_by_role("menu", name="Color for “cov-trip”")
    expect(menu.get_by_role("menuitemradio")).to_have_count(12)
    expect(menu.locator("[aria-checked=true]")).to_have_count(1)
    held = tags_of(h.c)["cov-trip:public"]["color"]
    pick = "cyan" if held != "c7" else "magenta"
    with page.expect_response(lambda r: r.url.endswith("/ui/api/save")) as saved:
        menu.get_by_role("menuitemradio", name=pick, exact=True).click()
    assert saved.value.ok, saved.value.text()
    expect(row(page, "cov-trip").locator("button.color-btn")).to_have_attribute(
        "aria-label", f"Color for “cov-trip”: {pick}"
    )
    assert tags_of(h.c)["cov-trip:public"]["color"] == {"cyan": "c7", "magenta": "c12"}[pick]
    expect(row(page, "cov-trip").locator(".pill.chip")).to_have_attribute(
        "style", re.compile(rf"--tc:\s*var\(--{'c7' if pick == 'cyan' else 'c12'}\)")
    )
    assert problems == []
    page.close()


def test_make_public_asks_first_and_the_tag_is_then_the_households(browser, household, tagged):
    """S2.6.1.1: asked first, saying it can't be made private again; then public, its padlock
    gone."""
    h = household
    new_tag(h.c, "cov-mine")
    page, problems = tags_page(browser, h)
    row(page, "cov-mine").get_by_role("button", name="Make Public…").click()
    ask = page.get_by_role("alertdialog")
    expect(ask).to_contain_text("Make “cov-mine” Public?")
    expect(ask).to_contain_text("It cannot be made private again.")
    ask.get_by_role("button", name="No").click()
    expect(row(page, "cov-mine").locator(".tag-lock")).to_have_count(1)
    row(page, "cov-mine").get_by_role("button", name="Make Public…").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    expect(row(page, "cov-mine").locator(".tag-lock")).to_have_count(0)
    expect(row(page, "cov-mine")).to_contain_text("public")
    assert "cov-mine:public" in tags_of(h.c)
    assert problems == []
    page.close()


def test_make_public_beside_a_public_tag_of_its_name_says_the_private_one_joins_it(
    browser, household
):
    """S2.6.1.1: a private tag made public while a public one has its name is asked first,
    saying what it is on takes that one and its color, and the private one goes."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    new_tag(h.c, "cov-pair")
    new_tag(h.c, "cov-pair", public=True)
    page, problems = tags_page(browser, h)
    pair = row(page, "cov-pair")
    expect(pair).to_have_count(2)
    pair.filter(has=page.locator(".tag-lock")).get_by_role("button", name="Make Public…").click()
    ask = page.get_by_role("alertdialog")
    expect(ask).to_contain_text(
        "A public cov-pair is there already: your 0 transactions and 0 documents take that one,"
        " and its color, and your private tag goes. It cannot be undone."
    )
    ask.get_by_role("button", name="Yes").click()
    expect(pair).to_have_count(1)
    expect(pair.locator(".tag-lock")).to_have_count(0)
    assert "cov-pair:private" not in tags_of(h.c)
    assert problems == []
    page.close()


def test_a_change_refused_says_why_and_the_list_is_read_again(browser, household):
    """S12.2.3.3: Make Public on a tag changed since the list was read is refused, saying so,
    and the list is read again, showing the tag as it is now."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    was = new_tag(h.c, "cov-stale")
    page, problems = tags_page(browser, h)
    expect(row(page, "cov-stale")).to_have_count(1)
    assert change(h.c, "Tag", was, name="cov-fresh", public=False).status_code == 200
    row(page, "cov-stale").get_by_role("button", name="Make Public…").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Yes").click()
    expect(page.locator(SAVED_TOAST, has_text=msg.text("tag-stale"))).to_be_visible()
    expect(row(page, "cov-fresh")).to_have_count(1)
    expect(row(page, "cov-stale")).to_have_count(0)
    assert "cov-fresh:private" in tags_of(h.c)
    assert [p for p in problems if not p.startswith("412 for")] == []
    page.close()


def test_tags_that_dont_load_say_so(browser, household):
    """S12.2.3.3: the Tags tab says why, when its list doesn't come."""
    h = household
    page, problems = signed_in(browser, h, "/ui/", "main")
    page.route(
        re.compile(r"/ui/api/tags(\?|$)"),
        lambda route: route.fulfill(status=500, json={"code": "broken", "detail": "Broken."}),
    )
    page.goto(h.base + "/ui/transactions/tags")
    expect(page.locator("main .notice.bad[role=alert]")).to_contain_text("Broken.")
    assert [p for p in problems if not p.startswith("500 for")] == []
    page.close()


def test_rename_saves_a_new_name_and_delete_asks_naming_what_it_comes_off(
    browser, household, tagged
):
    """S12.2.3.3: Rename's dialog saves the name; Delete asks first, naming how many
    transactions and documents it comes off, everyone's for a public tag."""
    h = household
    gone = new_tag(h.c, "cov-old", public=True)
    made(make(h.c, "Txn", accountId=h.checking["id"], date="2026-11-03", amount="-3.00",
              payee="Cov kiosk", tagIds=[gone["id"]]))  # fmt: skip
    page, problems = tags_page(browser, h)
    row(page, "cov-old").get_by_role("button", name="Rename…").click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-name", problems)
    dialog.locator("#f-name").fill("Cov-Older")
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    expect(row(page, "cov-older")).to_have_count(1)
    row(page, "cov-older").get_by_role("button", name="Delete…").click()
    ask = page.get_by_role("alertdialog")
    expect(ask).to_contain_text("Delete “cov-older”?")
    expect(ask).to_contain_text(
        "It comes off 1 transaction and 0 documents, everyone’s, and cannot be put back."
    )
    ask.get_by_role("button", name="Yes").click()
    expect(row(page, "cov-older")).to_have_count(0)
    assert "cov-older:public" not in tags_of(h.c)
    assert problems == []
    page.close()


def test_anothers_public_tag_shows_what_may_be_done_with_it_off(browser, household, tagged, tess):
    """S2.6.1.3: Tess reads the admin's public tag; its Rename, Delete and color are off, each
    naming who may. The admin's private tag isn't hers to see."""
    page, problems = tags_page(browser, household, "tesstags", TESS_PW)
    trip = row(page, "cov-trip")
    rename = trip.get_by_role("button", name="Rename…")
    expect(rename).to_have_attribute("aria-disabled", "true")
    expect(rename).to_have_attribute("data-tip", "Only Admin or an admin renames it")
    expect(trip.get_by_role("button", name="Delete…")).to_have_attribute(
        "data-tip", "Only Admin or an admin deletes it"
    )
    color = trip.locator("button.color-btn")
    expect(color).to_have_attribute("aria-disabled", "true")
    expect(color).to_have_attribute("data-tip", "Only Admin or an admin changes its color")
    color.click(force=True)
    expect(page.locator(".menu.color-menu")).to_have_count(0)
    expect(row(page, "cov-desk")).to_have_count(0)
    assert problems == []
    page.close()


def test_a_tags_filter_tells_a_private_tag_from_a_public_one_of_its_name(browser, household):
    """S12.20.17.5: each tag a check of its own; the private one, listed first, shows its
    padlock as its chip does; checked, it filters by that tag alone."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    mine = new_tag(h.c, "cov-twin")
    new_tag(h.c, "cov-twin", public=True)
    page, problems = signed_in(browser, h, "/ui/transactions", ROWS)
    page.locator(".grid-hcell", has_text="Tags").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitemcheckbox", name="Filter").hover()
    sub = page.get_by_role("menu", name="Filter")
    twins = sub.locator("[role=menuitemcheckbox]", has_text="cov-twin")
    expect(twins).to_have_count(2)
    expect(twins.first.locator(".tag-lock")).to_have_attribute(
        "aria-label", "Private: only you see it"
    )
    expect(twins.nth(1).locator(".tag-lock")).to_have_count(0)
    with page.expect_response(lambda r: "/transactions?" in r.url and "filter=" in r.url) as got:
        twins.first.click()
    sent = parse_qs(urlparse(got.value.url).query)["filter"]
    assert json.loads(sent[0]) == {"tags": {"$in": [mine["id"]]}}
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    # Reset › Filters, so no later page reads the list filtered (the filters are kept).
    page.locator(".grid-hcell", has_text="Payee").locator(".grid-hmenu").click()
    page.get_by_role("menu").first.get_by_role("menuitem", name="Reset").hover()
    page.get_by_role("menu", name="Reset").get_by_role("menuitem", name="Filters").click()
    assert problems == []
    page.close()


def test_the_transactions_grid_draws_each_tag_as_its_chip(browser, household, tagged):
    """S2.6.1.5: the Tags column's chips, in their colors, a private one's padlock."""
    page, problems = signed_in(browser, household, "/ui/transactions", ROWS)
    page.locator("#f-search").fill("Cov stationer")
    line = page.locator(ROWS, has_text="Cov stationer")
    line.wait_for()
    chips = line.locator(".pill.chip")
    expect(chips).to_have_count(2)
    expect(line.locator(".pill.chip", has_text="cov-desk").locator(".tag-lock")).to_have_count(1)
    expect(line.locator(".pill.chip", has_text="cov-trip").locator(".tag-lock")).to_have_count(0)
    expect(chips.first).to_have_attribute("data-hue", "")
    assert problems == []
    page.close()


def test_the_tag_box_adds_only_a_whole_name_and_new_tag_makes_one(browser, household, tagged):
    """S12.18.12.1: part of a tag's name stays in the box and is refused at Save; New Tag makes
    the tag, private while Private is on and public once it is off, saved with the
    transaction."""
    h = household
    page, problems = signed_in(browser, h, "/ui/transactions", ROWS)
    page.get_by_role("button", name="Add", exact=True).click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-amount", problems)
    choose(dialog.locator("#f-account"), None, h.checking["id"])
    dialog.locator("#f-amount").fill("-5.00")
    dialog.locator("#f-payee").fill("Cov bakery")
    box = dialog.locator(".tag-box input")
    box.click()
    page.keyboard.type("cov-tr")
    expect(page.locator(".tag-list [role=option]", has_text="cov-trip")).to_be_visible()
    # The bar at the list's foot, Private on to start.
    bar = page.locator(".tag-list .tag-slot")
    expect(bar.get_by_role("switch", name="Private")).to_have_attribute("aria-checked", "true")
    expect(bar.get_by_role("button", name="New Tag")).to_be_visible()
    page.keyboard.press("Enter")
    expect(box).to_have_value("cov-tr")
    expect(dialog.locator(".tag-box .tag")).to_have_count(0)
    dialog.locator("footer button.primary").click()
    expect(
        dialog.locator(".field .err", has_text="Not a tag yet: New Tag makes it.")
    ).to_be_visible()
    # A whole name is the tag; a new one made by New Tag, public with Private off.
    box.fill("")
    box.click()
    page.keyboard.type("cov-trip,")
    page.keyboard.type("cov-oven")
    bar.get_by_role("switch", name="Private").click()
    bar.get_by_role("button", name="New Tag").click()
    page.keyboard.type("cov-loaf")
    bar.get_by_role("button", name="New Tag").click()
    chips = dialog.locator(".tag-box .tag")
    expect(chips).to_have_count(3)
    expect(chips.nth(1).locator(".tag-lock")).to_have_count(0)
    expect(chips.nth(2).locator(".tag-lock")).to_have_count(1)
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    have = tags_of(h.c)
    assert "cov-oven:public" in have and "cov-loaf:private" in have
    [t] = [x for x in h.c.get("/ui/api/transactions", params={"payee": "Cov bakery"}).json()[
        "items"]]  # fmt: skip
    assert sorted(t["tags"]) == ["cov-loaf", "cov-oven", "cov-trip"]
    assert problems == []
    page.close()


def test_a_paste_of_names_no_tag_has_is_made_by_new_tag_a_tag_each(browser, household, tagged):
    """S12.18.12.1: a paste of names no tag has stays in the box; New Tag makes a tag of each,
    a tag's name already that tag, the chips in the order pasted and saved as tags of their
    own."""
    h = household
    page, problems = signed_in(browser, h, "/ui/transactions", ROWS)
    page.get_by_role("button", name="Add", exact=True).click()
    dialog = page.locator(".dialog")
    wait(page, ".dialog #f-amount", problems)
    choose(dialog.locator("#f-account"), None, h.checking["id"])
    dialog.locator("#f-amount").fill("-7.00")
    dialog.locator("#f-payee").fill("Cov joinery")
    box = dialog.locator(".tag-box input")
    box.click()
    box.fill("cov-ash, cov-elm, cov-trip")
    expect(box).to_have_value("cov-ash, cov-elm, cov-trip")
    page.locator(".tag-list .tag-slot").get_by_role("button", name="New Tag").click()
    names = dialog.locator(".tag-box .tag .tag-name")
    expect(names).to_have_text(["cov-ash", "cov-elm", "cov-trip"])
    expect(box).to_have_value("")
    dialog.locator("footer button.primary").click()
    wait(page, ".dialog", problems, state="detached")
    have = tags_of(h.c)
    assert "cov-ash:private" in have and "cov-elm:private" in have
    assert "cov-ash, cov-elm, cov-trip:private" not in have
    [t] = h.c.get("/ui/api/transactions", params={"payee": "Cov joinery"}).json()["items"]
    assert sorted(t["tags"]) == ["cov-ash", "cov-elm", "cov-trip"]
    assert problems == []
    page.close()


def test_on_a_record_read_only_the_tag_box_takes_off_only_ones_own_private_tags(
    browser, household, tagged, tess
):
    """S2.6.1: Tess reads the admin's account; on its transaction her own private chip's × is
    live and everything else off (the public chip's ×, the box); taken off, the change saves."""
    h = household
    made(h.c.post("/ui/api/session", json={"login": "admin", "password": PASSWORD}))
    acct = made(make(h.c, "Acct", name="Cov lent", type="checking"))
    made(share(h.c, "account", acct["id"], users={tess["id"]: "write"}))
    trip = tagged["trip"]
    with client(h.base) as c:
        made(c.post("/ui/api/session", json={"login": "tesstags", "password": TESS_PW}))
        hers = new_tag(c, "cov-hers")
        t = made(make(c, "Txn", accountId=acct["id"], date="2026-11-04", amount="-2.00",
                      payee="Cov lent kiosk", tagIds=[hers["id"], trip["id"]]))  # fmt: skip
        made(share(h.c, "account", acct["id"], users={tess["id"]: "read"}))
        page, problems = tags_page(browser, h, "tesstags", TESS_PW, path="")
        page.locator("#f-search").fill("Cov lent kiosk")
        line = page.locator(ROWS, has_text="Cov lent kiosk")
        line.wait_for()
        line.locator(".row-tool").click()
        dialog = page.locator(".dialog")
        chips = dialog.locator(".tag-box .tag")
        expect(chips).to_have_count(2)
        expect(dialog.locator(".tag-box input")).to_be_disabled()
        public_x = dialog.get_by_role("button", name="Remove cov-trip")
        expect(public_x).to_have_attribute("aria-disabled", "true")
        expect(public_x).to_have_attribute("data-tip", "Shared with you to read")
        own_x = dialog.get_by_role("button", name="Remove cov-hers")
        expect(own_x).to_be_enabled()
        expect(own_x).not_to_have_attribute("aria-disabled", "true")
        own_x.click()
        expect(chips).to_have_count(1)
        dialog.locator("footer button.primary").click()
        wait(page, ".dialog", problems, state="detached")
        assert c.get(f"/ui/api/transactions/{t['id']}").json()["tags"] == ["cov-trip"]
    assert problems == []
    page.close()
