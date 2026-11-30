"""A dialog's info bar (requirements S12.15.4), driven on the kit's overlays page: under the title,
above the body, which it never covers; reddish from the theme's error tokens, in both themes;
announced; ✕ closes it; Copy only from two lines, copying the text; past three lines it
scrolls."""

import re

from conftest import open_page
from playwright.sync_api import expect

BAR = ".dialog .info-bar"


def barred(page, kit):
    open_page(page, kit, "overlays")
    page.click("[data-demo='info-bar'] button")
    expect(page.locator(BAR)).to_be_visible()


def say(page, label: str) -> None:
    page.click(f".dialog .body button:text-is('{label}')")


def lines(page) -> float:
    return page.locator(f"{BAR} .info-text").evaluate(
        "el => el.clientHeight / parseFloat(getComputedStyle(el).lineHeight)"
    )


def test_the_bar_sits_under_the_title_and_the_dialog_grows_by_it(page, kit):
    barred(page, kit)
    title = page.locator(".dialog header").bounding_box()
    bar = page.locator(BAR).bounding_box()
    body = page.locator(".dialog .body").bounding_box()
    assert title["y"] + title["height"] <= bar["y"]
    assert bar["y"] + bar["height"] <= body["y"], "nothing in the body is under it"
    expect(page.locator(BAR)).to_have_attribute("role", "alert")
    tall = page.locator(".dialog").bounding_box()["height"]
    page.click(f"{BAR} button[aria-label='Close the message']")
    expect(page.locator(BAR)).to_have_count(0)
    shorter = page.locator(".dialog").bounding_box()["height"]
    assert round(tall - shorter) == round(bar["height"] + 8), "it grew by the bar and its gap"


def test_an_error_is_drawn_from_the_error_tokens_in_both_themes(page, kit):
    barred(page, kit)
    for theme in ("dark", "light"):
        expect(page.locator(f"html[data-theme='{theme}']")).to_have_count(1)
        drawn = page.locator(BAR).evaluate(
            """el => { const s = getComputedStyle(el), probe = document.createElement('i');
              el.append(probe);
              probe.style.color = 'var(--deny)'; const deny = getComputedStyle(probe).color;
              probe.style.color = 'var(--deny-bg)'; const bg = getComputedStyle(probe).color;
              probe.remove();
              return [s.color === deny, s.borderTopColor === deny, s.backgroundColor === bg]; }"""
        )
        assert drawn == [True, True, True]
        expect(page.locator(f"{BAR} > svg.i use")).to_have_attribute(
            "href", re.compile(r"#i-error$")
        )
        page.click(".dialog footer button[data-cancel]")
        expect(page.locator(".dialog")).to_have_count(0)
        page.click(".kit-theme")
        page.click("[data-demo='info-bar'] button")


def test_copy_shows_from_two_lines_and_copies_the_text(page, kit):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    barred(page, kit)
    assert round(lines(page)) == 1
    expect(page.locator(f"{BAR} .info-copy")).to_have_count(0)
    say(page, "Two lines")
    copy = page.locator(f"{BAR} button[aria-label='Copy the message']")
    expect(copy).to_be_visible()
    assert round(lines(page)) == 2
    expect(copy).to_have_attribute("data-tip", "Copy the message")
    x = page.locator(f"{BAR} .info-x").bounding_box()
    c = copy.bounding_box()
    assert c["y"] > x["y"] and abs(c["x"] - x["x"]) < 1, "Copy is under the ✕"
    copy.click()
    expect(page.locator(".toast", has_text="Copied")).to_be_visible()
    copied = page.evaluate("navigator.clipboard.readText()")
    assert copied.startswith("This item changed since you opened this")
    say(page, "One line")
    expect(page.locator(f"{BAR} .info-copy")).to_have_count(0)


def test_past_three_lines_the_text_scrolls(page, kit):
    barred(page, kit)
    say(page, "Past three lines")
    text = page.locator(f"{BAR} .info-text")
    expect(page.locator(f"{BAR} .info-copy")).to_be_visible()
    assert round(lines(page)) == 3
    assert text.evaluate("el => el.scrollHeight > el.clientHeight + 10")
    assert text.evaluate("el => getComputedStyle(el).overflowY") == "auto"
