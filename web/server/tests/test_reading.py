"""Reading receipts (requirements S9.8): the field parser on its own, then RapidOCR in its
worker process on drawn documents."""

import datetime as dt
import io
import json
import re
from decimal import Decimal

import pytest
from conftest import make_user, sign_in
from edits import change, remove, save_settings
from PIL import Image
from test_documents import png, upload

from moolakata import words as msg
from moolakata.dev.seed_documents import draw
from moolakata.documents import ocr, parser
from moolakata.documents.reading import Reader, Worker
from moolakata.ids import SYSTEM

TODAY = dt.date(2026, 10, 13)


def fields(lines):
    return parser.parse(lines, TODAY)


@pytest.mark.parametrize(
    ("lines", "total"),
    [
        (["SUBTOTAL 18.40", "TAX 1.52", "TOTAL 19.92", "CASH 20.00", "CHANGE 0.08"], "19.92"),
        (["Order total", "$1,234.50"], "1234.50"),
        (["GRAND TOTAL $63.21", "VISA 63.21"], "63.21"),
        (["AMOUNT DUE 153.58", "TOTAL SAVINGS 4.00"], "153.58"),
        (["LATTE 5.75", "MUFFIN 3.25"], "5.75"),  # no label: the largest
        (["TOTAL 14 2.18"], "142.18"),  # an amount the recognizer split
    ],
)
def test_total(lines, total):
    assert fields(lines).total.value == Decimal(total)


@pytest.mark.parametrize(
    ("line", "day", "confidence"),
    [
        ("10/09/2026", dt.date(2026, 10, 9), 90),
        ("2026-10-09", dt.date(2026, 10, 9), 90),
        ("09 OCT 26", dt.date(2026, 10, 9), 90),  # a month named, its year in two digits
        ("Oct 9, 2026", dt.date(2026, 10, 9), 90),
        ("OCT 9,2026", dt.date(2026, 10, 9), 90),
        ("DATE: 10-09-26 14:02", dt.date(2026, 10, 9), 75),  # all numbers, two for the year
        ("09/25/202614:32", dt.date(2026, 9, 25), 90),  # the time run into the date
    ],
)
def test_date_formats_and_how_sure_each_is(line, day, confidence):
    """A date with its month named or its year in four digits is surer than one all in
    numbers with a two-digit year, which could be read another way."""
    got = fields([line]).date
    assert (got.value, got.confidence) == (day, confidence)


@pytest.mark.parametrize(
    ("lines", "total", "confidence"),
    [
        (["TOTAL", "THANK YOU", "LATTE 5.75"], "5.75", 55),  # a label with no amount near it
        (["TOTAL", "THANK YOU"], None, None),
        (["TOTAL:", "$19.92"], "19.92", 92),  # its amount on the next line
        (["LATTE 5.75", "TOTAL"], "5.75", 55),  # a label on the last line, nothing after it
    ],
)
def test_a_total_label_with_no_amount_falls_back_to_the_largest(lines, total, confidence):
    got = fields(lines).total
    assert (got and (str(got.value), got.confidence)) == (total and (total, confidence))


def test_an_amount_the_recognizer_split_is_joined_and_the_rest_of_the_line_kept():
    """S9.8.2.4: `14 2.18` is 142.18."""
    assert parser.join_split_amounts("TOTAL 14 2.18") == "TOTAL 142.18"
    assert parser.join_split_amounts("LATTE 5.75") == "LATTE 5.75"


def test_a_line_naming_a_total_or_pre_tax_is_never_the_tax_whatever_its_case():
    f = fields(["TOTAL INCL TAX 19.92", "PRE-TAX 18.40", "Sales Tax 1.52"])
    assert (f.tax.value, f.tax.confidence) == (Decimal("1.52"), 85)


def test_a_tax_line_with_no_amount_is_passed_over():
    assert fields(["SALES TAX EXEMPT", "TAX 1.52", "TOTAL 19.92"]).tax.value == Decimal("1.52")
    assert fields(["TAX EXEMPT"]).tax is None


@pytest.mark.parametrize(
    "line",
    [
        "12 FOO 2026",  # no month by that name
        "02/30/2026",  # no such day
        "13/09/2026",  # no such month
        "01/05/2022",  # over three years before today
    ],
)
def test_a_date_that_cant_be_is_passed_over(line):
    assert fields([line]).date is None
    assert fields([line, "10/09/2026"]).date.value == dt.date(2026, 10, 9), "the next one"


@pytest.mark.parametrize(
    "line",
    [
        "12 FOO 26 09 OCT 26",  # no month by that name
        "02/30/2026 10/09/2026",  # no such day
        "12/31/2026 10/09/2026",  # in the future
        "01/05/2022 10/09/2026",  # over three years before today
    ],
)
def test_a_date_passed_over_leaves_the_next_one_on_its_line(line):
    """Each date a line holds is tried in turn, the second in the same format as the first."""
    assert fields([line]).date.value == dt.date(2026, 10, 9)


def test_a_date_of_today_or_of_the_accounts_opening_is_read():
    """S9.8.2.5.2: not in the future and not before the account's opening, so either day
    itself is read."""
    assert fields(["10/13/2026"]).date.value == TODAY
    opened = dt.date(2026, 10, 1)
    assert parser.parse(["10/01/2026"], TODAY, not_before=opened).date.value == opened


def test_a_date_up_to_3_times_366_days_old_is_read_and_a_day_older_is_not():
    assert fields(["10/11/2023"]).date.value == dt.date(2023, 10, 11)  # 1,098 days before
    assert fields(["10/10/2023"]).date is None  # 1,099


def test_an_address_line_is_never_the_merchant():
    assert fields(["Market Street Suite", "CORNER STORE #12"]).merchant.value == "Corner Store"
    assert fields(["www dot example", "1440 N STATE ST"]).merchant is None


def test_the_merchant_is_the_first_of_the_top_six_lines_that_is_a_name():
    """S9.8.2.5.3: lines that aren't a name are passed over; a seventh line is too far down."""
    assert fields(["#1"] * 5 + ["ACME"]).merchant.value == "Acme"
    assert fields(["#1"] * 6 + ["ACME"]).merchant is None


def test_a_name_has_three_letters_or_more_and_at_least_half_its_characters():
    assert fields(["AB", "ABC"]).merchant.value == "Abc"
    assert fields(["ACME 1234", "ACME 123"]).merchant.value == "Acme 123", "4 of 9, then 4 of 8"


def test_a_line_with_an_amount_or_a_phone_number_is_never_the_merchant():
    lines = ["CAFE LATTE 5.75", "Reservations call 510-555-0142", "Acme Market"]
    assert fields(lines).merchant.value == "Acme Market"


@pytest.mark.parametrize("phone", ["(510) 555-0142", "(510)555-0142"])
def test_a_us_phone_number_with_its_area_code_in_brackets_is_never_the_merchant(phone):
    """As the same number written with dashes: US documents print both (See GH #750)."""
    lines = [f"Reservations call {phone}", "Acme Market"]
    assert fields(lines).merchant.value == "Acme Market"


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("* ACME MARKET -", "Acme Market"),  # the marks around it go
        ("TARGET STORE 1234", "Target"),  # a store number goes, whatever its case
        ("XEROX", "Xerox"),  # a name's own letters stay
        ("McDonald's", "McDonald's"),  # a name in mixed case is kept as written
    ],
)
def test_a_merchant_is_the_name_less_its_store_number_in_title_case_if_all_capitals(line, name):
    assert fields([line]).merchant == parser.Field(name, 70)


def test_dates_in_the_future_or_before_the_account_are_passed_over():
    found = parser.parse(["12/31/2026", "10/01/2026"], TODAY)
    assert found.date.value == dt.date(2026, 10, 1)
    found = parser.parse(["01/05/2019", "10/01/2026"], TODAY, not_before=dt.date(2020, 1, 1))
    assert found.date.value == dt.date(2026, 10, 1)
    # A day this year before the account opened, within the three years read otherwise.
    found = parser.parse(["09/30/2026", "10/02/2026"], TODAY, not_before=dt.date(2026, 10, 1))
    assert found.date.value == dt.date(2026, 10, 2)


def test_merchant_card_and_tax():
    f = fields(
        [
            "BLUE BOTTLE COFFEE #12",
            "300 Webster St",
            "(510) 555-0142",
            "LATTE 5.75",
            "SALES TAX 0.52",
            "TOTAL 6.27",
            "VISA XXXX1123",
        ]
    )
    assert f.merchant.value == "Blue Bottle Coffee"
    assert (f.card.value, f.card.confidence) == ("1123", 88)
    assert (f.tax.value, f.tax.confidence) == (Decimal("0.52"), 85)
    assert fields(["Paid with card ending in 4821"]).card.value == "4821"


@pytest.mark.parametrize(
    ("read", "payees", "known"),
    [
        # The same words, whatever the case, store number or state.
        ("Blue Bottle Coffee", ["Blue Apron", "BLUE BOTTLE COFFEE SF"], "BLUE BOTTLE COFFEE SF"),
        ("Kroger", ["KROGER #123"], "KROGER #123"),
        ("Kroger", ["KROGER TX"], "KROGER TX"),  # a word of two letters is left out
        ("trader joe's", ["Trader Joe's"], "Trader Joe's"),
        # All of the shorter name's words, when it has two or more.
        ("Whole Foods Market", ["WHOLE FOODS"], "WHOLE FOODS"),
        ("The Home Depot", ["Home Depot"], "Home Depot"),
        # One word in a longer name, or a word in common, is a near miss.
        ("Kroger", ["Kroger Fuel"], None),
        ("Blue Bottle Coffee", ["Blue Apron"], None),
        ("Shell", ["Shell Oil", "Shellfish Shack"], None),
        ("#042", ["Store 042"], None),
        # The closest wins; among equals, the first given (the most used).
        ("Whole Foods", ["Whole Foods Market Austin", "WHOLE FOODS MARKET"], "WHOLE FOODS MARKET"),
        ("Whole Foods Market", ["WHOLE FOODS", "Whole Foods"], "WHOLE FOODS"),
    ],
)
def test_a_merchant_is_matched_to_a_payee_its_owner_has(read, payees, known):
    """S9.8.2.5.3: the payee the merchant names, else none."""
    assert parser.known_payee(read, payees) == known


def test_a_word_is_the_same_word_in_capitals_whatever_its_letters():
    """S9.8.2.5.3: the same words whatever the case; a document printed in capitals spells
    Straße STRASSE (See GH #747)."""
    assert parser.known_payee("Straße Café", ["STRASSE CAFÉ"]) == "STRASSE CAFÉ"


def test_a_documents_merchant_takes_the_payee_its_owner_already_has(server):
    """S9.8.2.5.3: after the rules, the owner's own payee the merchant names replaces it, from
    their accounts only, and a payee typed by hand stays."""
    from edits import make
    from test_accounts import add, new_account

    from moolakata.documents.reading import save_reading
    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    add(jane, new_account(jane)["id"], "-5.75", "2026-10-02", payee="BLUE BOTTLE COFFEE SF")
    add(john, new_account(john)["id"], "-5.75", "2026-10-02", payee="Blue Bottle Coffee Oakland")
    make(jane, "Rule", payeeMatch="kroger", payee="Kroger Groceries")
    lines = ["BLUE BOTTLE COFFEE #042", "TOTAL 5.75"]
    theirs = upload(john, png((1, 2, 3))).json()["id"]
    mine = upload(jane, png((4, 5, 6))).json()["id"]
    renamed = upload(jane, png((7, 8, 9))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        save_reading(s, s.get(Document, mine), lines, "text", "test")
        save_reading(s, s.get(Document, theirs), lines, "text", "test")
        save_reading(s, s.get(Document, renamed), ["KROGER #12", "TOTAL 9.10"], "text", "test")
    assert jane.get(f"/ui/api/documents/{mine}").json()["payee"] == "BLUE BOTTLE COFFEE SF"
    assert john.get(f"/ui/api/documents/{theirs}").json()["payee"] == "Blue Bottle Coffee Oakland"
    assert jane.get(f"/ui/api/documents/{renamed}").json()["payee"] == "Kroger Groceries"
    r = change(jane, "Docmt", jane.get(f"/ui/api/documents/{mine}").json(), payee="Blue Bottle")
    assert r.status_code == 200, r.text
    with server.db.tx(unscoped="test") as s:
        save_reading(s, s.get(Document, mine), lines, "text", "test")
    assert jane.get(f"/ui/api/documents/{mine}").json()["payee"] == "Blue Bottle", "typed stays"


def test_the_shipped_models_are_the_pinned_ones():
    assert set(ocr.check_models()) == {"det", "cls", "rec"}


def test_a_model_missing_or_not_the_pinned_one_is_refused(monkeypatch, tmp_path):
    """S9.8.2.3: the models are checked against their SHA-256 before they are loaded."""
    monkeypatch.setattr(ocr, "models_dir", lambda: tmp_path)
    with pytest.raises(ocr.ReadError) as e:
        ocr.check_models()
    assert (e.value.code, e.value.values) == (
        "ocr-model-missing",
        {"name": "PP-OCRv6_det_small.onnx"},
    )
    for name, _ in ocr.MODELS.values():
        (tmp_path / name).write_bytes(b"not a model")
    with pytest.raises(ocr.ReadError) as e:
        ocr.check_models()
    assert (e.value.code, e.value.values) == (
        "ocr-model-mismatch",
        {"name": "PP-OCRv6_det_small.onnx"},
    )


def test_what_the_reader_cant_open_is_refused_in_words_safe_to_show():
    """S9.8.4.3: a broken PDF or image, or one past the pixel cap, is a reason, never a trace."""
    from test_reader_worker import huge_png

    for data, media, why in (
        (b"%PDF-1.4 broken", "application/pdf", "file-pdf-unread"),
        (b"\x89PNG\r\n\x1a\nbroken", "image/png", "image-unread"),
    ):
        with pytest.raises(ocr.ReadError) as e:
            ocr.read(data, media)
        assert e.value.code == why
    with pytest.warns(Image.DecompressionBombWarning), pytest.raises(ocr.ReadError) as e:
        ocr.read(huge_png(10_000, 5_000), "image/png")
    assert (e.value.code, e.value.values) == ("image-pixels-above-maximum", {"most": 40})


def test_a_blank_image_reads_no_lines():
    """An image with nothing written on it: the engine finds no box, and no line is read. The
    read names its engine (S9.8.5)."""
    r = ocr.read(_png(Image.new("RGB", (120, 160), (255, 255, 255))), "image/png")
    assert (r.lines, r.method, r.engine) == ([], "ocr", ocr.engine_name())


def test_an_image_of_40_million_pixels_is_opened_and_one_more_is_refused():
    """S9.8.4.3: the cap refuses what is larger than 40 million pixels. Heads with no pixels
    behind them: one at the cap is opened (and then found broken), never refused for its
    size."""
    from test_reader_worker import huge_png

    with pytest.raises(ocr.ReadError) as e:
        ocr.read(huge_png(8_000, 5_000), "image/png")
    assert e.value.code == "image-unread"
    with pytest.warns(Image.DecompressionBombWarning), pytest.raises(ocr.ReadError) as e:
        ocr.read(huge_png(40_000_001, 1), "image/png")
    assert (e.value.code, e.value.values) == ("image-pixels-above-maximum", {"most": 40})


def test_the_engine_switches_onnxruntime_telemetry_off(monkeypatch):
    """The wheel carries a client that uploads to Microsoft; the reader turns it off before its
    first session, since nothing leaves the server but the calls of R3.1."""
    import onnxruntime

    calls = []
    monkeypatch.setattr(onnxruntime, "disable_telemetry_events", lambda: calls.append(True))
    monkeypatch.setattr(ocr, "_engine", None)
    assert ocr.engine() is not None
    assert calls == [True]


def test_the_engine_loads_the_checked_models_from_their_paths_on_2_threads(monkeypatch):
    """S9.8.3, S9.8.4.2: RapidOCR is given the local path of each model checked against its
    SHA-256, so it never looks for one of its own, and ONNX Runtime 2 threads."""
    monkeypatch.setattr(ocr, "_engine", None)
    cfg = ocr.engine().cfg
    paths = ocr.check_models()
    assert {k: cfg[k.capitalize()]["model_path"] for k in paths} == {
        k: str(p) for k, p in paths.items()
    }
    assert cfg.EngineConfig.onnxruntime.intra_op_num_threads == 2


def test_an_image_is_read_gray_its_long_side_drawn_down_to_2000_never_up():
    """S9.8.2: grayscale, and a long side past 2,000 pixels drawn down to it, the other side in
    proportion; a smaller image is read at its own size. One color throughout, so the picture
    drawn down is that color's gray whichever way it is resampled (no rule names a filter)."""
    red = (200, 30, 30)
    gray = Image.new("RGB", (1, 1), red).convert("L").getpixel((0, 0))
    got = ocr._prepare(Image.new("RGB", (4000, 1000), red))
    assert (got.mode, got.size, got.getextrema()) == ("L", (2000, 500), (gray, gray))
    for size in ((2000, 1200), (1000, 1500)):
        assert ocr._prepare(Image.new("RGB", size, red)).size == size


def _word(x: int, top: int, bottom: int) -> list[list[int]]:
    """A word's box as the engine gives it: four corners, from its top left, clockwise."""
    return [[x, top], [x + 60, top], [x + 60, bottom], [x, bottom]]


@pytest.mark.parametrize(
    ("words", "lines"),
    [
        (
            # The engine's own order is not the reading order; a line's words sit a little
            # higher or lower than each other, the left one here the lower.
            [
                ("TOTAL", _word(10, 100, 120)),
                ("KROGER", _word(10, 20, 60)),
                ("12.34", _word(200, 95, 115)),
                ("#0421", _word(150, 22, 56)),
            ],
            ["KROGER #0421", "TOTAL 12.34"],
        ),
        (
            # Middles at 110, 120 and 121, each word 20 high: the second, half that from the
            # line's first, is on its line; the third, a pixel further, starts the next.
            [
                ("ON", _word(10, 100, 120)),
                ("EDGE", _word(100, 110, 130)),
                ("BELOW", _word(200, 111, 131)),
            ],
            ["ON EDGE", "BELOW"],
        ),
    ],
    ids=["two lines", "half a line's height"],
)
def test_words_whose_middles_are_within_half_a_lines_height_make_a_line_read_left_to_right(
    words, lines
):
    """S9.8.2: words into lines, top to bottom: a word whose middle is within half the height
    of the taller of it and its line's first word is on that line; a line's words are read
    left to right and joined by a space."""
    assert ocr.in_order([b for _, b in words], [t for t, _ in words]) == lines


def test_words_whose_middles_tie_are_taken_left_to_right_then_in_the_engines_order():
    """S9.8.2, #778: words are taken top to bottom by their middles; those whose middles tie,
    left to right, then in the order the engine gave them, so the first of them sets its line's
    reach: TALL's 40, not SHORT's 4, takes NEXT, 12 below them, onto their line. Two words
    starting at the same x are joined in the engine's order, not by their text."""
    words = [("SHORT", [[200, 98], [260, 98], [260, 102], [200, 102]]),
             ("TALL", [[10, 80], [70, 80], [70, 120], [10, 120]]),
             ("NEXT", [[300, 110], [360, 110], [360, 114], [300, 114]])]  # fmt: skip
    assert ocr.in_order([b for _, b in words], [t for t, _ in words]) == ["TALL SHORT NEXT"]
    same = [("ZED", _word(10, 100, 120)), ("ALPHA", _word(10, 100, 120))]
    assert ocr.in_order([b for _, b in same], [t for t, _ in same]) == ["ZED ALPHA"]


def test_images_are_read_in_turn_one_with_nothing_on_it_passed_over():
    """Each image's lines follow the one before's; a blank one adds none and ends nothing."""
    blank = Image.new("RGB", (200, 100), "white")
    assert ocr._ocr([blank, draw(["TOTAL 12.34"]), draw(["VISA 1123"])]) == [
        "TOTAL 12.34",
        "VISA 1123",
    ]


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def test_ocr_in_the_worker_reads_a_tilted_document():
    img = draw(
        [
            "KROGER #0421",
            "1200 MAIN ST",
            "09/25/2026  14:32",
            "SUBTOTAL           134.62",
            "TAX                0.00",
            "TOTAL              134.62",
            "VISA ****1123",
        ]
    ).rotate(3, expand=True, fillcolor="white")
    w = Worker()
    try:
        status, lines, method, engine, _ = w.read(_png(img), "image/png", user="User_a")
    finally:
        w.stop()
    assert status == "ok" and method == "ocr" and "PP-OCRv6" in engine
    f = parser.parse(lines, TODAY)
    assert f.total.value == Decimal("134.62")
    assert f.date.value == dt.date(2026, 9, 25)
    assert f.merchant.value.startswith("Kroger")
    assert f.card.value == "1123"


def text_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with a text layer, as an emailed invoice has."""
    content = "BT /F1 12 Tf 40 360 Td 14 TL " + " ".join(f"({x}) '" for x in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1 4 0 R"
        " >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode()


def test_a_pdf_with_a_text_layer_is_read_without_ocr():
    r = ocr.read(
        text_pdf(["City Power & Water", "Invoice 2026-117", "AMOUNT DUE 153.58"]), "application/pdf"
    )
    assert r.method == "text" and "AMOUNT DUE 153.58" in r.lines
    assert parser.parse(r.lines, TODAY).total.value == Decimal("153.58")


def pdf(*pages: dict) -> bytes:
    """A PDF of these pages, each a dict: `text`, lines in its text layer (`hidden`: drawn
    invisible, as a scanner's own OCR layer is); `scan`, lines drawn as an image, as a scanned
    page is."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None]
    font = len(objs) + 1
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for p in pages:
        content, xobjects = "", ""
        if p.get("scan"):
            img = draw(p["scan"]).convert("L")
            w, h = img.size
            raw = img.tobytes()
            objs.append(
                f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace"
                f" /DeviceGray /BitsPerComponent 8 /Length {len(raw)} >>\nstream\n"
                + raw.decode("latin-1")
                + "\nendstream"
            )
            xobjects = f"/XObject << /Im1 {len(objs)} 0 R >>"
            height = 300 * h / w
            content += f"q 300 0 0 {height:.2f} 0 {400 - height:.2f} cm /Im1 Do Q "
        if p.get("text"):
            mode = "3 Tr " if p.get("hidden") else ""
            content += f"BT {mode}/F1 12 Tf 40 360 Td 14 TL "
            content += " ".join(f"({x}) '" for x in p["text"]) + " ET"
        objs.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
        contents = len(objs)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] /Resources << /Font << /F1"
            f" {font} 0 R >> {xobjects} >> /Contents {contents} 0 R >>"
        )
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out = "%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


LETTER = {"text": ["Dear Jane,", "Please find your document for the repair attached."]}
INVOICE = {"text": ["City Power & Water", "Invoice 2026-117", "AMOUNT DUE 153.58"]}
SCAN = {"scan": ["CORNER STORE", "OCT 9, 2026", "TOTAL 12.34"]}


@pytest.fixture
def ocr_calls(monkeypatch):
    """The pages read by OCR, counted."""
    calls = []
    real = ocr._ocr
    monkeypatch.setattr(ocr, "_ocr", lambda images: calls.append(1) or real(images))
    return calls


@pytest.mark.parametrize(
    ("pages", "method", "read", "ocred"),
    [
        ([LETTER, INVOICE], "text", ["Dear Jane,", "AMOUNT DUE 153.58"], 0),
        ([SCAN, {"scan": ["PAGE TWO"]}], "ocr", ["TOTAL 12.34", "PAGE TWO"], 2),
        ([LETTER, SCAN], "both", ["Dear Jane,", "TOTAL 12.34"], 1),
        ([SCAN, LETTER], "both", ["TOTAL 12.34", "Dear Jane,"], 1),
    ],
    ids=["all text", "all scanned", "a letter, then a scan", "a scan, then a letter"],
)
def test_a_pdf_is_read_page_by_page(pages, method, read, ocred, ocr_calls):
    """S9.8.2.1: a page with a text layer is read from it, any other by OCR, in page order;
    the method says which, or both."""
    r = ocr.read(pdf(*pages), "application/pdf")
    assert r.method == method
    assert [x for x in r.lines if x in read] == read, r.lines
    assert len(ocr_calls) == ocred
    if method == "both":
        assert r.engine.startswith("pypdfium2 text layer, rapidocr")
        assert parser.parse(r.lines, TODAY).total.value == Decimal("12.34")


def test_the_page_cap_counts_only_the_pages_read_by_ocr(ocr_calls):
    """S9.8.2.2: the cap is on scanned pages; a text page past it is still read."""
    r = ocr.read(pdf(SCAN, LETTER, {"scan": ["PAGE THREE"]}, INVOICE), "application/pdf", 1)
    assert r.method == "both" and len(ocr_calls) == 1
    assert "TOTAL 12.34" in r.lines and "PAGE THREE" not in r.lines
    assert "AMOUNT DUE 153.58" in r.lines, "the text page after the cap"


def test_the_total_is_checked_against_the_scan_of_its_page(ocr_calls):
    """S9.8.2.1.1: the page whose text layer gives the total is read by OCR too, alone."""
    agrees = pdf(LETTER, {**INVOICE, "scan": INVOICE["text"], "hidden": True})
    r = ocr.read(agrees, "application/pdf", check=True)
    assert r.method == "text" and len(ocr_calls) == 1, "that one page, not the letter"
    assert r.check == {"text": "153.58", "scan": "153.58", "agrees": True}
    # A scanner's text layer that misread the total: the scan says otherwise.
    misread = {"text": ["CORNER STORE", "TOTAL 72.34"], "hidden": True, "scan": SCAN["scan"]}
    r = ocr.read(pdf(misread), "application/pdf", check=True)
    assert r.check == {"text": "72.34", "scan": "12.34", "agrees": False}
    # Not asked (a statement), or a total read by OCR already: nothing read twice.
    ocr_calls.clear()
    assert ocr.read(pdf(misread), "application/pdf").check is None
    assert ocr.read(pdf(LETTER, SCAN), "application/pdf", check=True).check is None
    assert len(ocr_calls) == 1, "the scanned page, once"
    # A text layer with no total at all: nothing to check, nothing read by OCR.
    ocr_calls.clear()
    assert ocr.read(pdf(LETTER), "application/pdf", check=True).check is None
    assert ocr_calls == []


# Exactly 20 characters, and 19: a text layer's least (S9.8.2.1).
TWENTY, NINETEEN = "AMOUNT DUE $1,153.58", "AMOUNT DUE 1,153.58"


def test_a_text_layer_of_20_characters_is_read_and_one_of_19_is_not(ocr_calls):
    """S9.8.2.1, S1.3.3.6: a page with at least 20 characters in its text layer is read from
    it, with no OCR; fewer, it is read by OCR, and a PDF with no such page has no text layer.
    The text is drawn invisible, so OCR finds nothing on the page."""
    assert ocr.text_layer(text_pdf([TWENTY])) == [TWENTY]
    assert ocr.text_layer(text_pdf([NINETEEN])) is None
    r = ocr.read(pdf({"text": [TWENTY], "hidden": True}), "application/pdf")
    assert (r.lines, r.method, ocr_calls) == ([TWENTY], "text", [])
    r = ocr.read(pdf({"text": [NINETEEN], "hidden": True}), "application/pdf")
    assert (r.lines, r.method, ocr_calls) == ([], "ocr", [1])


def test_the_scanned_page_cap_counts_each_page_read_by_ocr_and_names_the_engine(ocr_calls):
    """S9.8.2.2: of three scanned pages and a cap of 2, the first two are read; a PDF read by
    OCR alone names the engine that read it."""
    r = ocr.read(pdf({}, {}, {}), "application/pdf", 2)
    assert (r.lines, r.method, r.engine, len(ocr_calls)) == ([], "ocr", ocr.engine_name(), 2)


def test_the_total_is_checked_on_the_page_whose_own_total_it_is(ocr_calls):
    """S9.8.2.1.1: an earlier page naming the same amount, not as its total, is not the one
    read by OCR again. The earlier page's text is drawn invisible: read by OCR, it gives
    nothing."""
    summary = {"text": ["Previous 153.58", "Payments 900.00"], "hidden": True}
    r = ocr.read(
        pdf(summary, {**INVOICE, "scan": INVOICE["text"], "hidden": True}),
        "application/pdf",
        check=True,
    )
    assert r.check == {"text": "153.58", "scan": "153.58", "agrees": True}


def test_a_total_whose_amount_starts_the_next_page_is_checked_on_that_page(ocr_calls):
    """S9.8.2.1.1: no page's own total is the one read, so the page with its amount is read by
    OCR; drawn invisible, that finds no total there. The total is still checked when another
    page was read by OCR (the method both)."""
    label = {"text": ["THE CORNER STORE", "TOTAL"], "hidden": True}
    amount = {"text": ["153.58", "Points 900.00"], "hidden": True}
    r = ocr.read(pdf(label, amount, {}), "application/pdf", check=True)
    assert r.method == "both" and len(ocr_calls) == 2, "the blank page, then the amount's"
    assert r.check == {"text": "153.58", "scan": None, "agrees": False}


class _Process:
    """A worker process as Worker sees it, without starting one: each has its own pid."""

    started = 0

    def __init__(self):
        _Process.started += 1
        self.pid = _Process.started
        self.stdin = self.stdout = io.BytesIO()

    def poll(self):
        return None

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


@pytest.fixture
def no_process(monkeypatch):
    """Workers that start no process and answer every job with no lines."""
    monkeypatch.setattr(Worker, "_start", lambda self: setattr(self, "proc", _Process()))
    from moolakata import parsing

    monkeypatch.setattr(Worker, "_send", lambda self, data, deadline: None)
    monkeypatch.setattr(
        Worker, "_recv", lambda self, deadline: {"lines": [], "method": "text", "engine": "x"}
    )
    parsing.stop()
    yield
    parsing.stop()  # no later test finds the quick worker without its process


def test_another_users_file_gets_a_fresh_worker_and_the_same_users_run_shares_one(no_process):
    # S9.8.4.2: a file that takes the worker over sees no other user's file after it.
    w = Worker()
    pids = []
    for user in ("User_a", "User_a", "User_b", "User_a"):
        assert w.read(b"%PDF", "application/pdf", user=user)[0] == "ok"
        pids.append(w.proc.pid)
    assert pids[0] == pids[1], "one user's run of files shares it"
    assert len({pids[1], pids[2], pids[3]}) == 3, "another user's file: a fresh worker"
    # A job with no file (the sandbox's self-test) keeps the worker it finds.
    w.call("selftest")
    assert w.proc.pid == pids[3]


def test_the_quick_worker_is_fresh_for_another_users_file(no_process):
    # S9.8.4.2: thumbnails, photos and imports likewise, one user's files at a time.
    from moolakata import parsing

    pids = []
    for user in ("User_a", "User_a", "User_b"):
        parsing.text_layer(b"%PDF", user=user)
        pids.append(parsing._worker.proc.pid)
    assert pids[0] == pids[1] != pids[2]


def test_the_reading_queue_reads_each_document_as_its_owners_file(server, monkeypatch, no_process):
    # S9.8.4.2: the queue names the owner, so another owner's document gets a fresh worker.
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    ids = [
        upload(who, text_pdf(["AMOUNT DUE 1.00"]), name="r.pdf").json()["id"]
        for who in (jane, john)
    ]
    owners = {}
    with server.db.read(unscoped="test") as s:
        from moolakata.store.entities.documents import Document

        for rid in ids:
            owners[rid] = s.get(Document, rid).ownerId
    seen = []
    w = Worker()
    monkeypatch.setattr(
        w,
        "read",
        lambda data, media, *a, user, **k: (
            seen.append(user) or ("error", {"code": "reader-failed", "values": {}})
        ),
    )
    for rid in ids:
        Reader(server, workers=1).read_one(rid, w)
    assert seen == [owners[rid] for rid in ids]


def test_a_broken_file_fails_with_a_reason_and_the_worker_lives_on(caplog):
    w = Worker()
    try:
        with caplog.at_level("WARNING", logger="moolakata.documents"):
            assert w.read(b"\x89PNG\r\n\x1a\nbroken", "image/png", user="User_a")[0] == "error"
        assert caplog.messages == [], "a worker that starts logs nothing of its start"
        assert w._err is None, "its error output let go once it is ready"
        status = w.read(b"%PDF-1.4 nothing", "application/pdf", user="User_a")
        assert status == ("error", {"code": "file-pdf-unread", "values": {}})
    finally:
        w.stop()


def _a_worker_that(monkeypatch, tmp_path, script: str) -> Worker:
    """A worker whose Python is a shell script: what it writes and how it ends, standing in for
    one that can't start."""
    from types import SimpleNamespace

    from moolakata.documents import reading

    path = tmp_path / "python"
    path.write_text("#!/bin/sh\nPATH=/usr/bin:/bin\n" + script)
    path.chmod(0o700)
    monkeypatch.setattr(reading, "sys", SimpleNamespace(executable=str(path)))
    return Worker()


def test_a_worker_that_cant_start_logs_why_and_the_person_is_told_it_couldnt(
    monkeypatch, tmp_path, caplog
):
    """S9.8.4.2: the log has the error, its exit code, the last 4 KB it wrote and how long it
    took; the person, only that it couldn't start (See GH #703)."""
    w = _a_worker_that(
        monkeypatch, tmp_path, "head -c 5000 /dev/zero | tr '\\0' x >&2\necho ' gone' >&2\nexit 3\n"
    )
    with caplog.at_level("WARNING", logger="moolakata.documents"):
        assert w.call("text", b"x", user="User_a") == {
            "error": {"code": "reader-unstarted", "values": {}}
        }
    [said] = caplog.messages
    head, tail = said.split("\n", 1)
    assert head.startswith("the reader could not start: EOFError(), exit code 3, after ")
    assert head.endswith(" s; its error output ends:")
    assert tail == "x" * (4096 - len(" gone\n")) + " gone"
    assert w.proc is None and w._err is None


def test_a_worker_that_never_says_it_is_ready_is_stopped_and_logged(monkeypatch, tmp_path, caplog):
    from moolakata.documents import reading

    monkeypatch.setattr(reading, "START_LIMIT", 0.5)
    w = _a_worker_that(monkeypatch, tmp_path, "echo 'still loading' >&2\nexec sleep 60\n")
    with caplog.at_level("WARNING", logger="moolakata.documents"):
        assert w.call("text", b"x", user="User_a") == {
            "error": {"code": "reader-unstarted", "values": {}}
        }
    [said] = caplog.messages
    found = re.fullmatch(
        r"the reader could not start: TimeoutError\(\), exit code -9, after ([\d.]+) s; "
        r"its error output ends:\nstill loading",
        said,
    )
    assert found and 0.5 <= float(found[1]) < 30, said


def test_the_worker_starts_when_the_server_holds_over_a_thousand_files():
    """Its pipes then have numbers past 1023, which `select` refuses (the full test run reaches
    that, and a busy server can)."""
    import os
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < 1200:
        pytest.skip("this account may not hold 1200 files")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, 1200), hard))
    held = []
    try:
        while not held or held[-1] < 1100:
            held.append(os.open(os.devnull, os.O_RDONLY))
        w = Worker()
        try:
            assert (
                w.read(text_pdf(["AMOUNT DUE 153.58"]), "application/pdf", user="User_a")[0] == "ok"
            )
        finally:
            w.stop()
    finally:
        for fd in held:
            os.close(fd)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_a_worker_past_its_time_is_stopped():
    w = Worker()
    try:
        w.read(_png(draw(["warm up"])), "image/png", user="User_a")
        out = w.read(
            _png(draw(["X" * 30] * 60, width=1600)), "image/png", limit=0.01, user="User_a"
        )
        assert out == ("error", {"code": "reader-time-exceeded", "values": {"seconds": 0}})
        assert w.proc is None
        assert w.read(_png(draw(["TOTAL 1.00"])), "image/png", user="User_a")[0] == "ok", (
            "a new one starts"
        )
    finally:
        w.stop()


def test_a_worker_that_stops_reading_its_job_is_stopped_at_the_jobs_deadline(monkeypatch):
    """S9.8.4.2: the time limit counts from the job's start, its sending included, so a worker
    that stops reading (a hostile file's code, a library wedged) is stopped, not waited on."""
    import os
    import threading

    from moolakata.documents import reading

    # A Deaf is no process of its own: its memory reads as none, not the test run's, which in
    # one long session (a mutation run's) grows past the cap and stops it first.
    monkeypatch.setattr(reading, "resident", lambda pid: 0)
    pipes = []

    class Deaf:
        """A started worker that never reads its stdin and never answers."""

        def __init__(self):
            r_in, w_in = os.pipe()
            r_out, w_out = os.pipe()
            pipes.extend((r_in, w_out))
            self.pid = os.getpid()
            self.stdin = os.fdopen(w_in, "wb")
            self.stdout = os.fdopen(r_out, "rb")

        def poll(self):
            return None

        def kill(self):
            pass

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(Worker, "_start", lambda self: setattr(self, "proc", Deaf()))
    w = Worker()
    out = []
    job = threading.Thread(
        target=lambda: out.append(w.call("thumbnail", b"x" * (4 << 20), 0.2, user="User_a")),
        daemon=True,
    )
    try:
        job.start()
        job.join(30)
        assert not job.is_alive(), "the caller waits on the worker for good"
        assert out == [{"error": {"code": "reader-time-exceeded", "values": {"seconds": 0}}}]
        assert w.proc is None, "the worker is stopped"
    finally:
        for fd in pipes:  # a caller still stuck in its write is let go
            os.close(fd)
        job.join(30)


def test_reading_fills_empty_fields_never_typed_ones(server):
    make_user(server, "jane")
    c = sign_in(server, "jane")
    img = draw(["BLUE BOTTLE COFFEE", "OCT 9, 2026", "LATTE 5.75", "TOTAL 5.75"])
    rid = upload(c, _png(img)).json()["id"]
    v = c.get(f"/ui/api/documents/{rid}").json()
    assert v["readStatus"] == "waiting"
    r = change(c, "Docmt", v, payee="My café")
    reader = Reader(server, workers=1)
    w = Worker()
    try:
        reader.read_one(rid, w)
    finally:
        w.stop()
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert got["readStatus"] == "read" and "TOTAL 5.75" in got["text"]
    assert got["amount"] == "5.75" and got["date"] == "2026-10-09"
    assert got["payee"] == "My café", "a typed value is never overwritten"
    assert set(got["filled"]) == {"amount", "date"}
    assert got["suggested"]["total"]["confidence"] >= 90
    # The text is searchable.
    assert [x["id"] for x in c.get("/ui/api/documents", params={"q": "latte"}).json()["items"]] == [
        rid
    ]
    # Read again: still only empty or suggested fields.
    assert c.post(f"/ui/api/documents/{rid}/read").json()["readStatus"] == "waiting"
    assert json.loads(json.dumps(got["filled"])) == ["amount", "date"]
    assert r.status_code == 200


def test_reading_off_leaves_documents_unread(server, admin_client):
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    make_user(server, "jane")
    c = sign_in(server, "jane")
    rid = upload(c, _png(draw(["TOTAL 1.00"]))).json()["id"]
    assert c.get(f"/ui/api/documents/{rid}").json()["readStatus"] == "off"
    q = admin_client.get("/ui/api/settings/documents").json()
    assert q["waiting"] == 0


def test_text_and_scan_disagreeing_flag_the_total_until_someone_confirms_it(server):
    """S9.8.2.1.1: the scan's reading kept beside the amount and no transaction offered, until
    its amount is picked or typed and saved; then it is the person's, as a typed one is. The
    document's own columns say so (`scanTotal`, `totalChecked`), nothing inside `suggested`."""
    from test_accounts import add, new_account
    from test_budget_refusals import refused

    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    c = sign_in(server, "jane")
    acct = new_account(c)
    add(c, acct["id"], "-72.34", "2026-10-09", payee="Corner Store")
    lines = ["CORNER STORE", "OCT 9, 2026", "TOTAL 72.34"]
    rid = upload(c, text_pdf(lines), name="r.pdf").json()["id"]
    answer = ("ok", lines, "text", "pypdfium2 text layer", None)
    w = Worker()
    once = ("totalChecked", "total-check-fixed", msg.text("total-check-fixed"))

    def read_with(check):
        w.read = lambda data, media, *a, user, check=False: (*answer[:4], found if check else None)
        found = check
        assert c.post(f"/ui/api/documents/{rid}/read").status_code == 200
        Reader(server, workers=1).read_one(rid, w)
        with server.db.read(unscoped="test") as s:
            assert "totalCheck" not in json.loads(s.get(Document, rid).suggested)
        return c.get(f"/ui/api/documents/{rid}").json()

    got = read_with(None)
    assert (got["scanTotal"], got["totalChecked"]) == (None, None), "nothing checked"
    got = read_with({"text": "72.34", "scan": "72.34", "agrees": True})
    assert (got["scanTotal"], got["totalChecked"]) == (None, None), "they agree"
    assert [m["amount"] for m in got["matches"]] == ["-72.34"]
    # A total the server's own reading doesn't give checks nothing.
    got = read_with({"text": "99.99", "scan": "12.34", "agrees": False})
    assert (got["scanTotal"], got["totalChecked"]) == (None, None)
    got = read_with({"text": "72.34", "scan": "12.34", "agrees": False})
    assert (got["scanTotal"], got["totalChecked"]) == ("12.34", False)
    assert got["matches"] == [], "nothing offered meanwhile"
    assert got["suggested"]["total"]["value"] == "72.34" and got["amount"] == "72.34"
    # A save of anything else leaves it waiting.
    assert change(c, "Docmt", got, notes="from the shoebox").status_code == 200
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert got["totalChecked"] is False and "amount" in got["filled"]
    refused(change(c, "Docmt", got, totalChecked=None), *once)
    # Picking the text's reading confirms it, once.
    assert change(c, "Docmt", got, totalChecked=True).status_code == 200
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert (got["scanTotal"], got["totalChecked"], got["amount"]) == ("12.34", True, "72.34")
    assert "amount" not in got["filled"], "the person's now"
    assert [m["amount"] for m in got["matches"]] == ["-72.34"]
    for wrong in (None, False):
        refused(change(c, "Docmt", got, totalChecked=wrong), *once)
    # Read again, it disagrees again over the person's amount: theirs, nothing to confirm.
    got = read_with({"text": "72.34", "scan": "12.34", "agrees": False})
    assert (got["scanTotal"], got["totalChecked"]) == ("12.34", True)
    assert [m["amount"] for m in got["matches"]] == ["-72.34"]
    # A scan with no total at all disagrees too.
    assert change(c, "Docmt", got, amount=None).status_code == 200
    got = read_with({"text": "72.34", "scan": None, "agrees": False})
    assert (got["scanTotal"], got["totalChecked"]) == (None, False)
    # Clearing the amount confirms nothing; a total confirmed blank is refused.
    blank = (
        "amount",
        "total-check-blank",
        msg.text("total-check-blank"),
    )
    refused(change(c, "Docmt", got, amount=None, totalChecked=True), *blank)
    assert change(c, "Docmt", got, amount=None).status_code == 200
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert (got["amount"], got["totalChecked"]) == (None, False)
    # Typing the amount confirms it as well.
    assert change(c, "Docmt", got, amount="12.34").status_code == 200
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert (got["totalChecked"], got["amount"]) == (True, "12.34")
    # Agreeing, there is nothing to confirm.
    assert change(c, "Docmt", got, amount=None).status_code == 200
    got = read_with({"text": "72.34", "scan": "72.34", "agrees": True})
    assert (got["scanTotal"], got["totalChecked"]) == (None, None)
    refused(change(c, "Docmt", got, totalChecked=True), *once)
    refused(change(c, "Docmt", got, totalChecked=False), *once)


def test_a_document_whose_file_was_pruned_is_never_left_reading(server, admin_client):
    """S9.8.6, S14.10.5: Read again is refused on a pruned document, before reading being off is;
    and one queued already (at a start, or before the prune) fails, saying why."""
    from moolakata import clock
    from moolakata.store.entities.documents import Document

    make_user(server, "jane")
    c = sign_in(server, "jane")
    rid = upload(c, _png(draw(["TOTAL 1.00"]))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Document, rid).filePrunedAt, s.get(Document, rid).filePrunedById = (
            dt.datetime(2026, 10, 1, 12, tzinfo=dt.UTC),
            SYSTEM,
        )
    r = c.post(f"/ui/api/documents/{rid}/read")
    assert (r.status_code, r.json()["code"]) == (409, "file-pruned")
    assert r.json()["detail"] == msg.text("file-pruned", {"filePrunedAt": "2026-10-01"})
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    assert c.post(f"/ui/api/documents/{rid}/read").json()["code"] == "file-pruned"
    assert save_settings(admin_client, {"readReceipts": True}).status_code == 200
    assert c.get(f"/ui/api/documents/{rid}").json()["readStatus"] == "waiting"
    clock.fix(dt.datetime(2026, 10, 2, 9, tzinfo=dt.UTC))
    try:
        Reader(server, workers=1).read_one(rid, None)
    finally:
        clock.fix(None)
    got = c.get(f"/ui/api/documents/{rid}").json()
    assert (got["readStatus"], got["readError"]["code"]) == ("failed", "document-file-pruned")


class _Queue:
    """The running reader as a save reaches it: what it was asked, in order."""

    def __init__(self):
        self.asked = []

    def resize(self):
        self.asked.append("resize")

    def queue(self, rid):
        self.asked.append(rid)


def test_turning_reading_on_reads_what_came_in_while_it_was_off(server, admin_client):
    """S9.8.4.1, S9.8.7: every document uploaded while reading was off is queued once it is on
    again, in the order they came; one deleted or whose file was pruned stays as it is."""
    from moolakata import clock
    from moolakata.store.entities.documents import Document

    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    make_user(server, "jane")
    make_user(server, "john")
    jane, john = sign_in(server, "jane"), sign_in(server, "john")
    first = upload(jane, _png(draw(["TOTAL 1.00"]))).json()["id"]
    second = upload(john, _png(draw(["TOTAL 2.00"]))).json()["id"]
    pruned = upload(jane, _png(draw(["TOTAL 3.00"]))).json()["id"]
    deleted = upload(jane, _png(draw(["TOTAL 4.00"]))).json()["id"]
    with server.db.tx(unscoped="test") as s:
        s.get(Document, pruned).filePrunedAt, s.get(Document, pruned).filePrunedById = (
            clock.now(),
            SYSTEM,
        )
        s.get(Document, deleted).mark_deleted(SYSTEM)
    server.reader = _Queue()
    try:
        assert save_settings(admin_client, {"readReceipts": True}).status_code == 200
        assert server.reader.asked == ["resize", first, second]
    finally:
        server.reader = None
    with server.db.read(unscoped="test") as s:
        got = {rid: s.get(Document, rid).readStatus for rid in (first, second, pruned, deleted)}
    assert got == {first: "waiting", second: "waiting", pruned: "off", deleted: "off"}
    # Turned on by going back to its default, likewise.
    assert save_settings(admin_client, {"readReceipts": False}).status_code == 200
    third = upload(jane, _png(draw(["TOTAL 5.00"]))).json()["id"]
    ref = admin_client.get("/ui/api/settings").json()["records"]["readReceipts"]
    server.reader = _Queue()
    try:
        assert remove(admin_client, "Setng", ref).status_code == 200
        assert server.reader.asked == ["resize", third]
    finally:
        server.reader = None


def test_jobs_at_a_time_applies_from_the_save(server, admin_client, no_process):
    """S9.8.7, R3.7: a new number of jobs starts more threads, or lets the extra ones go once
    the document in hand is read; the queue is kept."""
    from moolakata.dev.waits import eventually

    reader = Reader(server)
    server.reader = reader
    try:
        reader.start()
        assert len(reader.threads) == 1
        assert save_settings(admin_client, {"receiptReadJobs": 3}).status_code == 200
        assert len(reader.threads) == 3 and len(reader.workers) == 3
        assert save_settings(admin_client, {"receiptReadJobs": 2}).status_code == 200
        eventually(lambda: len(reader.threads) == 2, what="one thread let go")
        assert len(reader.workers) == 2 and reader.size == 2
        assert all(t.is_alive() for t in reader.threads)
    finally:
        reader.stop()
        server.reader = None
    for t in list(reader.threads):
        t.join(30)
    assert not any(t.is_alive() for t in reader.threads), "every thread stops with the reader"


def _variants(img: Image.Image):
    """The same document as a phone might take it: straight, tilted, faded, soft, small."""
    from PIL import ImageEnhance, ImageFilter

    yield img
    yield img.rotate(-4, expand=True, fillcolor="white")
    yield ImageEnhance.Contrast(img).enhance(0.45)
    yield img.filter(ImageFilter.GaussianBlur(0.8))
    yield img.resize((img.width * 2 // 3, img.height * 2 // 3))
    yield img.rotate(180)


FIXTURES = [
    (
        [
            "TRADER JOE'S #551",
            "1525 ELM AVE",
            "10/02/2026 18:21",
            "BANANAS            1.16",
            "COFFEE BEANS       8.99",
            "SUBTOTAL          10.15",
            "TAX                0.00",
            "TOTAL             10.15",
            "CHANGE             9.85",
        ],
        ("10.15", dt.date(2026, 10, 2), "Trader Joe'S"),
    ),
    (
        [
            "SHELL",
            "2026-09-30",
            "PUMP 4  UNLEADED",
            "GALLONS 11.214",
            "TOTAL $42.37",
            "DEBIT ****4821",
        ],
        ("42.37", dt.date(2026, 9, 30), "Shell"),
    ),
]


def test_fixture_documents_stay_above_the_accuracy_floor():
    """Date, total and merchant across the variants: a change must not drop below 80%."""
    w = Worker()
    right = asked = 0
    try:
        for lines, (total, day, merchant) in FIXTURES:
            for img in _variants(draw(lines)):
                out = w.read(_png(img), "image/png", user="User_a")
                f = parser.parse(out[1] if out[0] == "ok" else [], TODAY)
                asked += 3
                right += bool(f.total and f.total.value == Decimal(total))
                right += bool(f.date and f.date.value == day)
                right += bool(
                    f.merchant and f.merchant.value.lower().startswith(merchant.lower()[:5])
                )
    finally:
        w.stop()
    assert right / asked >= 0.8, f"{right} of {asked}"


def test_the_worker_gives_up_the_network_and_its_environment(tmp_path):
    """S9.8.4.2: no socket of any kind and no signal but to itself (seccomp), no environment,
    and the data directory closed where the kernel has Landlock; it says which it holds."""
    from moolakata import sandbox

    (tmp_path / "secret").write_text("x")
    w = Worker(tmp_path)
    try:
        out = w.call("selftest", b"", path=str(tmp_path))
        assert out["network"] is False, "a network socket is refused"
        # Nor a local one, nor a signal to the server: the server's own socket and process
        # are out of its reach (S9.8.4.2).
        assert out["local"] is False and out["signal"] is False
        # Its own thread count, and the locale Python itself sets: nothing of the server's.
        assert set(out["environment"]) <= {"OMP_NUM_THREADS", "LC_CTYPE"}
        assert w.state["seccomp"] and w.state["core"]
        landlock = sandbox.landlock_abi() >= 1
        assert w.state["landlock"] is landlock
        assert out["path"] is (not landlock), "the data directory is closed with Landlock"
    finally:
        w.stop()


def test_an_answer_out_of_shape_is_refused(monkeypatch):
    """The server checks every field of what the worker answers, never trusting its shape."""
    from moolakata import parsing
    from moolakata.importers import parsed

    w = Worker()
    monkeypatch.setattr(
        w, "call", lambda *a, **k: {"lines": ["ok", 7], "method": "ocr", "engine": "x"}
    )
    assert w.read(b"", "image/png", user="User_a") == (
        "error",
        {"code": "reader-answer-invalid", "values": {}},
    )
    good = {"text": "72.34", "scan": None, "agrees": False}
    for check in (
        "yes",
        {**good, "text": "NaN"},
        {**good, "scan": "1e9"},
        {**good, "agrees": "no"},
        {**good, "more": 1},
    ):
        answer = {"lines": ["ok"], "method": "both", "engine": "x", "check": check}
        monkeypatch.setattr(w, "call", lambda *a, answer=answer, **k: answer)
        assert w.read(b"", "application/pdf", user="User_a", check=True)[0] == "error", check
    monkeypatch.setattr(w, "call", lambda *a, **k: {**answer, "check": good})
    assert w.read(b"", "application/pdf", user="User_a", check=True)[4] == good
    monkeypatch.setattr(parsing, "_call", lambda op, data, **k: {"webp": "not base64!"})
    assert parsing.thumbnail(b"", "image/png", user="User_a") is None
    monkeypatch.setattr(parsing, "_call", lambda op, data, **k: {"jpeg": "aGVsbG8="})
    with pytest.raises(parsed.ReadError):
        parsing.as_jpeg(b"", user="User_a")
    for bad in (
        None,
        {"format": "ofx", "rows": [{"date": "2026-13-01", "kind": "deposit", "amount": "1"}]},
        {"format": "ofx", "rows": [{"date": "2026-01-01", "kind": "deposit", "amount": "NaN"}]},
        {"format": "exe", "rows": []},
    ):
        monkeypatch.setattr(parsing, "_call", lambda op, data, b=bad, **k: {"parsed": b})
        with pytest.raises(parsed.ReadError):
            parsing.read_ofx(b"", user="User_a")


def test_a_csv_proposal_carries_only_a_mappings_keys(monkeypatch):
    """S9.8.4.2.1: the worker's proposed mapping is checked key by key, so a taken-over worker
    can't put a key of its own into what the browser sends back and the server saves."""
    from moolakata import parsing
    from moolakata.importers import csvfile, parsed

    good = csvfile.propose(b"Date,Amount,Description\n2026-01-02,-4.50,Coffee\n", trades=True)
    answer = {"proposal": good}
    monkeypatch.setattr(parsing, "_call", lambda op, data, **k: answer)
    assert parsing.propose_csv(b"", trades=True, user="User_a")["mapping"] == good["mapping"]
    answer["proposal"] = {**good, "mapping": {**good["mapping"], "script": "x"}}
    with pytest.raises(parsed.ReadError):
        parsing.propose_csv(b"", False, user="User_a")


def test_the_server_can_be_made_non_dumpable():
    """S9.8.4.3: no other process of its account reads the server's memory."""
    import subprocess
    import sys

    code = (
        "import ctypes; from moolakata import sandbox; sandbox.not_dumpable();"
        "libc = ctypes.CDLL(None); print(libc.prctl(3, 0, 0, 0, 0))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "0"


@pytest.mark.parametrize("side", [2000.0, 14400.0], ids=["2000 points", "14400, the largest"])
def test_a_pdf_page_past_the_cap_is_drawn_at_40_million_pixels(side):
    """S9.8.4.3: a page of any size is never drawn bigger than an image may be: a square page
    that 300 DPI would draw past 40 million pixels is drawn at 40 million, 6,325 a side. The
    page stands in for pdfium's, keeping the scale it is drawn at: a scale past the cap would
    otherwise ask for gigabytes."""

    class Page:
        def get_size(self):
            return (side, side)  # in points

        def render(self, scale):
            self.scale = scale
            return self

        def to_pil(self):
            return self

    page = ocr._rendered(Page())
    assert round(side * page.scale) == 6325
    assert (side * page.scale) ** 2 <= ocr.MAX_PIXELS * 1.0001


def test_a_letter_page_is_drawn_at_300_dpi():
    """S9.8.2: a page is drawn at 300 DPI (a point is 1/72 inch): a letter page, 612 × 792
    points, is 2,550 × 3,300 pixels. pdfium rounds a part pixel up, so a side may be one
    more."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    try:
        doc.new_page(612, 792)
        drawn = ocr._rendered(doc[0]).size
    finally:
        doc.close()
    assert all(0 <= got - want <= 1 for got, want in zip(drawn, (2550, 3300), strict=True)), drawn


def test_an_upload_is_held_in_memory(bare_client):
    # S13.7.6: never spooled to a temporary file; uploads stop at 100 MB.
    from starlette.formparsers import MultiPartParser

    assert MultiPartParser.spool_max_size >= 100 * 1024 * 1024


def test_a_hostile_worker_reaches_no_socket_and_no_other_process(tmp_path):
    """S17.5: code run under the worker's filter, as a file that took the worker would run it,
    tries to reach a local listener of its own account, to signal its parent and every
    process, and to make a socket of each family; each is refused, and the process itself goes
    on working."""
    import socket
    import subprocess
    import sys

    from moolakata import sandbox

    if not sandbox.ARCHES.get(__import__("platform").machine()):
        pytest.skip("no seccomp filter for this machine")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path = tmp_path / "sock"
    listener.bind(str(path))
    listener.listen()
    code = f"""
import os, socket, threading
from moolakata import sandbox
assert sandbox.no_network()
def refused(fn):
    try:
        fn()
    except OSError:
        return True
    return False
assert refused(lambda: socket.socket(socket.AF_UNIX).connect({str(path)!r})), "local listener"
assert refused(lambda: socket.socket(socket.AF_INET)), "inet"
assert refused(lambda: socket.socket(socket.AF_INET6)), "inet6"
assert refused(lambda: socket.socket(socket.AF_NETLINK, socket.SOCK_RAW)), "netlink"
assert refused(lambda: socket.socketpair()), "a socket pair"
assert refused(lambda: os.kill(os.getppid(), 0)), "the parent"
assert refused(lambda: os.kill(-1, 0)), "every process"
assert refused(lambda: os.kill(0, 0)), "its process group"
os.kill(os.getpid(), 0)
t = threading.Thread(target=lambda: None)
t.start()
t.join()
print("held")
"""
    try:
        r = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=False
        )
    finally:
        listener.close()
    assert r.returncode == 0 and r.stdout.strip() == "held", r.stderr


def _judged(program: bytes, arch: int, nr: int, arg0: int = 0) -> int:
    """What a classic BPF seccomp `program` returns for one call: its loads, equality and
    at-or-above jumps, and returns, the only instructions the filter uses."""
    import struct

    data = struct.pack("<iIQQ", nr, arch, 0, arg0)
    code = [struct.unpack("HBBI", program[i : i + 8]) for i in range(0, len(program), 8)]
    pc, acc = 0, 0
    while True:
        op, jt, jf, k = code[pc]
        if op == 0x20:  # load a word of the call's data
            acc = struct.unpack_from("<I", data, k)[0]
        elif op in (0x15, 0x35):  # jump if equal, jump if at or above
            hit = acc == k if op == 0x15 else acc >= k
            pc += jt if hit else jf
        elif op == 0x06:
            return k
        else:
            raise AssertionError(f"instruction {op:#x}")
        pc += 1


def test_the_filter_judges_only_native_calls_and_refuses_x32_ones():
    """S9.8.4.2: a call of the x32 ABI comes with x86_64's architecture and its number's bit 30
    set; it is refused, so `socket` through that entry is refused as the native one is."""
    import errno

    from moolakata import sandbox

    deny = sandbox.SECCOMP_RET_ERRNO | errno.EPERM
    allow = sandbox.SECCOMP_RET_ALLOW
    x86 = sandbox.ARCHES["x86_64"]
    program = sandbox._filter(x86, 77)
    arch = x86["arch"]
    assert _judged(program, arch, 41) == deny, "socket"
    assert _judged(program, arch, 0x40000000 | 41) == deny, "socket through x32"
    assert _judged(program, arch, 0x40000000) == deny, "x32's first call"
    assert _judged(program, arch, 0x3FFFFFFF) == allow, "a native number below x32's"
    assert _judged(program, arch, 0) == allow, "read"
    assert _judged(program, arch, 62, 77) == allow, "a signal to itself"
    assert _judged(program, arch, 62, 78) == deny, "a signal to another"
    assert _judged(program, 0x40000003, 41) == deny, "another architecture"
    # aarch64 has no such entry: its numbers are judged as they are.
    arm = sandbox.ARCHES["aarch64"]
    program = sandbox._filter(arm, 77)
    assert _judged(program, arm["arch"], 198) == deny, "socket"
    assert _judged(program, arm["arch"], 129, 77) == allow, "a signal to itself"
    assert _judged(program, arm["arch"], 0x40000000) == allow


def test_the_quick_worker_answering_an_error_or_nothing_is_told_as_the_reader_tells_it(
    monkeypatch,
):
    """S9.8.4.2: the worker's error is the reader's words; a thumbnail it can't draw, or one
    not an image, is none; a photo it can't show, or a text layer out of shape, is refused."""
    import base64

    from moolakata import parsing
    from moolakata.importers import parsed

    def answering(answer):
        monkeypatch.setattr(parsing, "_call", lambda op, data, **k: answer)

    answering({"error": {"code": "file-pdf-unread", "values": {}}})
    assert parsing.sandbox() is None
    assert parsing.thumbnail(b"", "image/png", user="User_a") is None
    for read in (
        lambda: parsing.as_jpeg(b"", user="User_a"),
        lambda: parsing.text_layer(b"", user="User_a"),
        lambda: parsing.propose_csv(b"", False, user="User_a"),
        lambda: parsing.read_csv(b"", {}, user="User_a"),
    ):
        with pytest.raises(parsed.ReadError) as e:
            read()
        assert e.value.code == "file-pdf-unread"
    for webp in (7, "A" * (3 * 1024 * 1024)):  # not text, or past the largest a thumbnail is
        answering({"webp": webp})
        assert parsing.thumbnail(b"", "image/png", user="User_a") is None
    jpeg = b"\xff\xd8\xff\xe0 a photo"
    answering({"jpeg": base64.b64encode(jpeg).decode()})
    assert parsing.as_jpeg(b"", user="User_a") == jpeg
    answering({})
    assert parsing.thumbnail(b"", "image/png", user="User_a") is None, "none drawn"
    with pytest.raises(parsed.ReadError) as e:
        parsing.as_jpeg(b"", user="User_a")
    assert e.value.code == "photo-unread"
    assert parsing.text_layer(b"", user="User_a") is None, "no text layer worth reading"
    for lines in ("one line", ["x" * 2001], [None]):
        answering({"lines": lines})
        with pytest.raises(parsed.ReadError) as e:
            parsing.text_layer(b"", user="User_a")
        assert e.value.code == "reader-answer-invalid"


def test_a_new_data_directory_stops_the_quick_worker_kept_out_of_the_old(
    no_process, monkeypatch, tmp_path
):
    """S9.8.4.2: the worker's sandbox keeps it out of the data directory it was started with:
    a new one, and the next file gets a worker kept out of that."""
    from moolakata import parsing

    monkeypatch.setattr(parsing, "_data_dir", parsing._data_dir)
    parsing.text_layer(b"%PDF", user="User_a")
    first = parsing._worker
    parsing.use_data_dir(tmp_path)
    assert parsing._worker is None
    parsing.text_layer(b"%PDF", user="User_a")
    assert parsing._worker is not first and parsing._worker.data_dir == tmp_path
