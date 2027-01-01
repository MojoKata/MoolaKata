"""The loading skeleton (requirements S17.3.4, S12.8), on the kit's state page: drawn at once at
its part's size, transparent and busy, faded in by a CSS animation delayed 300 ms; shaped by its
kind; under reduced motion only the fade."""

from conftest import open_page

PART = "[data-demo='loading'] [data-kind='{}'] .skeleton-part"


def styles(page, kind: str) -> dict:
    return page.locator(PART.format(kind)).evaluate(
        """el => {
          const s = getComputedStyle(el), bar = getComputedStyle(el.querySelector('.skeleton'));
          return { busy: el.getAttribute('aria-busy'), name: s.animationName,
                   delay: s.animationDelay, height: el.getBoundingClientRect().height,
                   bars: [...el.querySelectorAll('.skeleton')].map((b) => b.classList[1]),
                   shimmer: bar.animationName };
        }"""
    )


def test_each_kind_is_busy_at_its_size_and_fades_in_after_300_ms(page, kit):
    open_page(page, kit, "state")
    grid, card, lines = (styles(page, k) for k in ("grid", "card", "lines"))
    for s in (grid, card, lines):
        assert (s["busy"], s["name"], s["delay"]) == ("true", "skeleton-in", "0.3s"), s
        assert s["shimmer"] == "shimmer"
    assert grid["bars"] == ["head", "row", "row", "row", "row", "row"]
    assert card["bars"] == ["title", "line", "line", "line"]
    assert lines["bars"] == ["line", "line", "line"]
    assert grid["height"] >= 220 and card["height"] >= 120, "its part's size from the first"


def test_under_reduced_motion_it_only_fades_in(page, kit):
    page.emulate_media(reduced_motion="reduce")
    open_page(page, kit, "state")
    s = styles(page, "card")
    assert (s["name"], s["shimmer"]) == ("skeleton-in", "none")
