"""Settings › General in headless Chromium (requirements S16.1): the household's avatar is an
image or initials on a colour. **Change Avatar** picks an image, made a 128-pixel WebP square in
the browser, shown in the sidebar once saved; **Remove** goes back to initials, whose colour is
picked from the household palette (S16.1.1). A refusal shows at its field."""

import struct
import zlib

import pytest
from browser import SAVED_TOAST, pass_on, signed_in, wait
from edits import save_settings
from playwright.sync_api import expect

pytestmark = pytest.mark.browser


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


# A 2 by 1 red PNG: not square, so the browser cuts it.
PNG = (
    b"\x89PNG\r\n\x1a\n"
    + _chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0))
    + _chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff\x00\x00"))
    + _chunk(b"IEND", b"")
)
INITIALS = {"kind": "initials", "initials": "JJ", "color": "#5fbf86"}


def avatar(h) -> dict:
    return h.c.get("/ui/api/settings").json()["values"]["householdAvatar"]


@pytest.fixture
def general(browser, household):
    was = avatar(household)
    assert save_settings(household.c, {"householdAvatar": INITIALS}).status_code == 200
    page, problems = signed_in(browser, household, "/ui/settings/general", "#f-household-name")
    yield page, problems
    page.close()
    assert save_settings(household.c, {"householdAvatar": was}).status_code == 200


def pick(page, problems) -> None:
    page.set_input_files(
        "#f-household-avatar", files=[{"name": "a.png", "mimeType": "image/png", "buffer": PNG}]
    )
    wait(page, ".hh-row .brand-av img", problems)


def save(page, problems) -> None:
    page.get_by_role("button", name="Save", exact=True).click()
    wait(page, f'{SAVED_TOAST}:has-text("Saved")', problems)


def test_an_image_is_the_households_avatar_and_remove_takes_it_back_to_initials(general, household):
    page, problems = general
    h = household
    assert page.locator(".hh-row button", has_text="Remove").count() == 0, "initials: none"
    pick(page, problems)
    assert page.locator("#f-household-initials").count() == 0, "an image has no initials"
    page.locator(".hh-row button", has_text="Remove").click()
    wait(page, "#f-household-initials", problems)
    assert page.input_value("#f-household-initials") == "JJ", "unsaved: the initials it had"
    pick(page, problems)
    save(page, problems)
    got = avatar(h)
    assert got["kind"] == "image" and got["image"].startswith("data:image/webp;base64,")
    size = page.evaluate(
        """src => new Promise((ok) => {
          const i = new Image(); i.onload = () => ok([i.width, i.height]); i.src = src; })""",
        got["image"],
    )
    assert size == [128, 128]
    wait(page, ".side .brand .brand-av img", problems)
    page.locator(".hh-row button", has_text="Remove").click()
    wait(page, "#f-household-initials", problems)
    name = h.c.get("/ui/api/settings").json()["values"]["householdName"]
    want = "".join(w[0] for w in name.split()[:2]).upper()
    assert page.input_value("#f-household-initials") == want, "saved: the household name's"
    save(page, problems)
    assert avatar(h) == {"kind": "initials", "initials": want, "color": "#5fbf86"}
    wait(page, ".side .brand .brand-av:not(:has(img))", problems)
    assert problems == []


def test_a_file_that_isnt_an_image_changes_nothing(general, household):
    page, problems = general
    page.set_input_files(
        "#f-household-avatar",
        files=[{"name": "a.png", "mimeType": "image/png", "buffer": b"not an image"}],
    )
    wait(page, '.hh-row + .err:has-text("Choose a PNG, JPEG or WebP image.")', problems)
    assert page.locator("#f-household-initials").count() == 1
    assert avatar(household) == INITIALS
    assert problems == []


def test_a_colour_picked_from_the_palette_is_saved_and_shown_in_the_sidebar(general, household):
    """S16.1.1, S17.3.10.9: the colour picker button shows the avatar's colour and opens the
    household palette's six, the held one marked; one picked is saved and drawn at the top of
    the sidebar. A choice put back saves nothing new."""
    page, problems = general
    h = household
    url = h.c.get("/ui/api/settings").json()["values"]["publicUrl"]
    page.fill("#f-public-url", "https://elsewhere.lan")
    page.fill("#f-public-url", url)
    page.set_input_files("#f-household-avatar", files=[])  # the picker closed: nothing
    button = page.locator("#f-household-colour")
    expect(button).to_have_attribute("aria-label", "Household colour: green")
    button.click()
    menu = page.get_by_role("menu", name="Household colour")
    expect(menu.get_by_role("menuitemradio")).to_have_count(6)
    held = menu.get_by_role("menuitemradio", name="green", exact=True)
    expect(held).to_have_attribute("aria-checked", "true")
    menu.get_by_role("menuitemradio", name="rose", exact=True).click()
    expect(menu).to_have_count(0)
    expect(button).to_have_attribute("aria-label", "Household colour: rose")
    rose = "rgb(233, 121, 159)"  # #e9799f
    expect(page.locator(".hh-row .brand-av")).to_have_css("background-color", rose)
    save(page, problems)
    assert avatar(h) == {**INITIALS, "color": "#e9799f"}
    assert h.c.get("/ui/api/settings").json()["values"]["publicUrl"] == url
    expect(page.locator(".side .brand .brand-av")).to_have_css("background-color", rose)
    assert problems == []


def test_a_colour_from_before_the_palette_shows_as_it_is_and_is_refused_at_the_colour(
    general, household
):
    """S16.1.1: a colour kept before the palette is drawn as it is until another is picked; a
    save of the avatar with it is refused at the colour, never at the initials."""
    page, problems = general

    def stale(route):
        r = pass_on(route)
        body = r.json()
        body["values"]["householdAvatar"] = {**INITIALS, "color": "#3b7a57"}
        route.fulfill(response=r, json=body)

    page.route("**/ui/api/settings", stale)
    page.reload()
    wait(page, "#f-household-initials", problems)
    expect(page.locator(".hh-row .brand-av")).to_have_css("background-color", "rgb(59, 122, 87)")
    expect(page.locator("#f-household-colour")).to_have_attribute("aria-label", "Household colour")
    page.fill("#f-household-initials", "AB")
    page.get_by_role("button", name="Save", exact=True).click()
    wait(page, '.field:has(#f-household-colour) .err:has-text("palette\'s colours")', problems)
    expect(page.locator(".field:has(#f-household-initials) .err")).to_have_count(0)
    assert avatar(household) == INITIALS
    assert [x for x in problems if "422" not in x] == []


def test_initials_refused_show_at_their_field(general, household):
    page, problems = general
    page.fill("#f-household-initials", "ABCD")
    page.get_by_role("button", name="Save", exact=True).click()
    wait(page, '.field:has(#f-household-initials) .err:has-text("one to three letters")', problems)
    assert avatar(household) == INITIALS
    assert [x for x in problems if "422" not in x] == []
