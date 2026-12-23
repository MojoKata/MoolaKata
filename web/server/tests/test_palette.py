"""The palette (requirements S12.8.1): twelve keys, the same in every theme of the kit's
`tokens.css`, the browser's and the server's alike, each with a text colour that reads on it at
4.5:1 or better; a key is an index, one past the palette folded onto it, never refused."""

import re

import pytest

from moolakata import palette, paths
from moolakata.errors import Problem

TOKENS = paths.WEB / "ui" / "kit" / "theme" / "tokens.css"
KIT = paths.WEB / "ui" / "kit" / "palette.js"


def themes() -> dict[str, dict[str, str]]:
    """Each theme's block of tokens.css, by its selector: its custom properties and values."""
    css = TOKENS.read_text(encoding="utf-8")
    out = {}
    for selector, body in re.findall(r"(:root(?:\[data-theme='\w+'\])?) \{(.*?)\n  \}", css, re.S):
        out[selector] = dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))
    return out


def luminance(hex_colour: str) -> float:
    """WCAG 2's relative luminance of `#rrggbb`."""
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def keys_of(tokens: dict[str, str]) -> list[str]:
    return sorted((k[2:] for k in tokens if re.fullmatch(r"--c\d+", k)), key=lambda k: int(k[1:]))


def test_the_kit_has_a_dark_and_a_light_theme():
    assert list(themes()) == [":root", ":root[data-theme='light']"]


def test_every_theme_sets_the_same_keys_the_palettes_own_each_with_its_text():
    """S12.8.1.1: c1 to c12, no more and none missing, in every theme, the server's palette and
    the kit's names alike."""
    names = re.search(r"const NAMES = \[(.*?)\];", KIT.read_text(encoding="utf-8"), re.S)
    assert names, "palette.js names its keys"
    assert len(re.findall(r"'[\w ]+'", names.group(1))) == palette.SIZE == 12
    for selector, tokens in themes().items():
        assert keys_of(tokens) == list(palette.KEYS), selector
        texts = sorted(k for k in tokens if re.fullmatch(r"--c\d+-text", k))
        assert texts == sorted(f"--{k}-text" for k in palette.KEYS), selector


@pytest.mark.parametrize("selector", [":root", ":root[data-theme='light']"])
def test_each_keys_text_reads_on_it_at_four_and_a_half_to_one_or_better(selector):
    """S12.8.1.1, S12.8: WCAG AA for text on each colour, in each theme."""
    tokens = themes()[selector]
    for key in palette.KEYS:
        colour, text = tokens[f"--{key}"], tokens[f"--{key}-text"]
        assert re.fullmatch(r"#[0-9a-f]{6}", colour) and re.fullmatch(r"#[0-9a-f]{6}", text)
        assert contrast(colour, text) >= 4.5, (selector, key, colour, text)


def test_a_contrast_is_measured_as_wcag_measures_it():
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#ffffff", "#ffffff") == 1
    assert contrast("#03aa8e", "#0e1013") == pytest.approx(6.48, abs=0.01)


def test_the_keys_are_c1_to_c12_in_order():
    assert tuple(f"c{n}" for n in range(1, 13)) == palette.KEYS


@pytest.mark.parametrize(
    ("n", "key"), [(0, "c1"), (1, "c2"), (11, "c12"), (12, "c1"), (13, "c2"), (24, "c1")]
)
def test_a_colour_in_turn_is_its_place_modulo_the_palettes_size(n, key):
    """S2.6.1.5.1: the nth, from 0, around again past the twelfth."""
    assert palette.in_turn(n) == key


@pytest.mark.parametrize(
    ("sent", "key"),
    [("c1", "c1"), ("c12", "c12"), ("c13", "c1"), ("c14", "c2"), ("c24", "c12"),
     ("c25", "c1"), ("c100", "c4"), (f"c{12 * 10**40 + 7}", "c7")],
)  # fmt: skip
def test_a_key_past_the_palette_folds_onto_it(sent, key):
    """S12.8.1.3: ((k - 1) mod N) + 1, however large k is."""
    assert palette.folded(sent) == key


@pytest.mark.parametrize(
    "sent", ["c0", "c", "C1", "c01", "c-1", " c1", "c1 ", "#b2403d", "", None, 3]
)
def test_anything_but_a_key_folds_onto_nothing(sent):
    assert palette.folded(sent) is None


def test_a_colour_chosen_here_is_one_of_the_palettes_own_keys():
    """S12.8.1.2: a key past the palette, or anything else, is refused at its field."""
    assert palette.check("colour", "c12") == "c12"
    for bad in ("c13", "c0", "#b2403d", None):
        with pytest.raises(Problem) as e:
            palette.check("colour", bad)
        (err,) = e.value.errors
        assert (e.value.status, err.field, err.code, err.message) == (
            422,
            "colour",
            "colour-invalid",
            "One of the palette's colours.",
        )


def test_a_tables_check_holds_the_palettes_own_keys():
    assert palette.among("colour") == (
        "colour IN ('c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7', 'c8', 'c9', 'c10', 'c11', 'c12')"
    )


def test_the_shades_a_colour_is_matched_against_are_the_themes():
    """S12.8.1.4: the key nearest a colour is found among the keys' colours as tokens.css sets
    them."""
    for selector, tokens in themes().items():
        assert tuple(tokens[f"--{k}"] for k in palette.KEYS) == palette.SHADES, selector


@pytest.mark.parametrize("key", palette.KEYS)
def test_each_keys_own_colour_is_nearest_itself(key):
    assert palette.nearest(palette.SHADES[palette.KEYS.index(key)]) == key


@pytest.mark.parametrize(
    ("colour", "key"),
    [("#ff0000", "c1"), ("#FF8000", "c2"), ("#00ff00", "c5"), ("#0000ff", "c8"),
     ("#4fc6d6", "c7"), ("#7a4b9c", "c10"), ("#ff00ff", "c11")],
)  # fmt: skip
def test_a_colour_sent_as_a_value_is_the_key_nearest_its_hue(colour, key):
    """S12.8.1.4: by its hue, in either case of its digits."""
    assert palette.nearest(colour) == key


@pytest.mark.parametrize(
    "sent", ["#808080", "#000000", "#ffffff", "#fff", "#12345", "#1234567", "808080", "c3", 7, None]
)
def test_a_grey_or_anything_not_a_colour_is_nearest_no_key(sent):
    assert palette.nearest(sent) is None
