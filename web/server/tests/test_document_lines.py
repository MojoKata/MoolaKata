"""A receipt's lines (requirements S9.8.9): the parser's lines (S9.8.2.5.6), whether they add up
(S9.8.9.3), the lines as records of their own and what a re-reading replaces (S9.8.6), the part
of a split a line goes into (S9.8.9.4) and the lines a gift's cost is made of (S7.8.9)."""

import datetime as dt
import itertools
from decimal import Decimal as D

import pytest
from conftest import make_user, sign_in
from edits import change, create, make, new_id, remove
from test_accounts import new_account
from test_documents import png, upload
from test_gift_plan_save import doe, frozen  # noqa: F401 (fixtures)

from moolakata import words as msg
from moolakata.documents import lines as document_lines
from moolakata.documents import parser, reading
from moolakata.store.entities.documents import Document

TODAY = dt.date(2026, 10, 13)


def read(lines):
    return [
        (x.description, str(x.quantity), x.unitPrice and str(x.unitPrice), str(x.amount))
        for x in parser.parse(lines, TODAY).lines
    ]


# ---------- the parser's lines (S9.8.2.5.6) ----------

GROCERY = [
    "WHOLE FOODS MARKET",
    "300 Webster St",
    "(510) 555-0142",
    "10/03/2026 14:02",
    "ORGANIC BANANAS 1.29 F",
    "MILK",
    "2 @ 3.49 6.98 F",
    "AVOCADO 2 x 1.50 3.00",
    "BANANAS",
    "1.32 lb @ 2.99 /lb 3.95",
    "COUPON 1.00",
    "BONUS SAVINGS 0.50-",
    "SUBTOTAL 13.72",
    "TAX 0.88",
    "TOTAL 14.60",
    "VISA XXXX1123",
    "CHANGE 0.00",
]


def test_a_grocery_documents_lines_with_quantities_weights_and_discounts():
    assert read(GROCERY) == [
        ("ORGANIC BANANAS", "1", None, "1.29"),  # a tax flag after the amount
        ("MILK", "2", "3.49", "6.98"),  # how many at what price, under its name
        ("AVOCADO", "2", "1.50", "3.00"),  # on its own line
        ("BANANAS", "1.32", "2.99", "3.95"),  # a weight
        ("COUPON", "1", None, "-1.00"),  # a coupon is a discount
        ("BONUS SAVINGS", "1", None, "-0.50"),  # a minus after the amount
    ]


def test_a_pharmacys_reward_is_a_negative_line_and_the_lines_stop_at_the_subtotal():
    lines = ["CVS PHARMACY", "ADVIL 200MG 24CT 8.49", "ExtraBucks -2.00", "SUBTOTAL 6.49",
             "TAX 0.54", "TOTAL 7.03", "ADVIL REWARD 1.00"]  # fmt: skip
    assert read(lines) == [
        ("ADVIL 200MG 24CT", "1", None, "8.49"),
        ("ExtraBucks", "1", None, "-2.00"),
    ]


def test_a_quantity_line_before_its_item_prices_it():
    assert read(["3 @ 0.99", "LIMES 2.97", "TOTAL 2.97"]) == [("LIMES", "3", "0.99", "2.97")]


@pytest.mark.parametrize(
    ("lines", "got"),
    [
        # A name with TOTAL in it and no amount doesn't end the lines.
        (
            ["TOTAL WINE & MORE", "CHARDONNAY 12.99", "TOTAL 12.99"],
            [("CHARDONNAY", "1", None, "12.99")],
        ),
        # A total's label with its amount on the next line ends them.
        (["LATTE 5.75", "Order total", "$5.75", "TIP 1.00"], [("LATTE", "1", None, "5.75")]),
        # An amount with nothing to call it is left out, and so is a name with no amount.
        (["12.00", "THANK YOU", "SCONE 3.25", "TAX 0.27"], [("SCONE", "1", None, "3.25")]),
        # A quantity line with no item before it is left out.
        (["2 @ 1.00 2.00", "TOTAL 2.00"], []),
        # No lines before the total: none.
        (["TOTAL 9.99"], []),
    ],
)
def test_where_the_lines_start_and_end(lines, got):
    assert read(lines) == got


def test_a_lines_description_is_cut_at_200_characters():
    assert len(parser.parse(["X" * 300 + " 1.00", "TOTAL 1.00"], TODAY).lines[0].description) == 200


def test_the_suggested_fields_leave_the_lines_out():
    assert set(parser.parse(GROCERY, TODAY).as_dict()) == {
        "total",
        "tax",
        "merchant",
        "card",
        "date",
    }


# ---------- adding up (S9.8.9.3) ----------


@pytest.mark.parametrize(
    ("amounts", "tax", "total", "flag"),
    [
        ([], D("1"), D("1"), None),  # no lines, no flag
        ([D("5.00"), D("-1.00")], D("0.32"), D("4.32"), True),
        ([D("5.00")], None, D("5.00"), True),  # no tax counts as none
        ([D("5.00")], D("0.40"), D("5.00"), False),
        ([D("5.00")], None, None, False),  # no amount to add up to
    ],
)
def test_lines_and_tax_add_up_to_the_amount(amounts, tax, total, flag):
    assert document_lines.adds_up(amounts, tax, total) is flag


# ---------- the lines as records, and reading again (S9.8.6) ----------


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def _read(server, rid, lines):
    with server.db.tx(unscoped="test: a reading") as s:
        reading.save_reading(s, s.get(Document, rid), lines, "ocr", "test")


def _items(c, path):
    """A list route's items, their amounts as text."""
    r = c.get(path)
    assert r.status_code == 200, r.text
    return [
        {k: str(v) if isinstance(v, D | float | int) and not isinstance(v, bool) and k != "position"
         and k != "version" else v for k, v in x.items()}
        for x in r.json()["items"]
    ]  # fmt: skip


def _lines(c, rid):
    return _items(c, f"/ui/api/documents/{rid}/lines")


_files = itertools.count(1)


def _document(server, c, lines=GROCERY):
    """A document of a file of its own (the same file again is the same document), so read."""
    rid = upload(c, png(color=(next(_files), 30, 30))).json()["id"]
    _read(server, rid, lines)
    return rid


def test_a_reading_makes_its_lines_and_fills_the_tax(server, jane):
    rid = _document(server, jane)
    got = jane.get(f"/ui/api/documents/{rid}").json()
    assert (got["amount"], got["tax"], got["linesAddUp"]) == ("14.60", "0.88", True)
    assert "tax" in got["filled"]
    lines = _lines(jane, rid)
    assert [(x["position"], x["description"], x["amount"], x["fromReading"]) for x in lines][
        :2
    ] == [
        (0, "ORGANIC BANANAS", "1.29", True),
        (1, "MILK", "6.98", True),
    ]
    assert lines[1]["quantity"] == "2" and lines[1]["unitPrice"] == "3.49"
    assert all(x["usedBy"] is None and x["given"] == "0" for x in lines)


def test_a_document_with_no_lines_has_no_flag_and_one_that_doesnt_add_up_is_flagged(server, jane):
    rid = _document(server, jane, ["CAFE", "TOTAL 4.00"])
    assert jane.get(f"/ui/api/documents/{rid}").json()["linesAddUp"] is None
    rid = _document(server, jane, ["CAFE", "LATTE 5.00", "TOTAL 4.00"])
    assert jane.get(f"/ui/api/documents/{rid}").json()["linesAddUp"] is False


def test_a_line_changed_is_the_persons_and_a_reading_keeps_it_and_its_place(server, jane):
    """S9.8.6: a read line used by nothing is replaced; a changed one stays, and the reading's
    line at its place is left out."""
    rid = _document(server, jane)
    milk = _lines(jane, rid)[1]
    r = change(jane, "DcLin", milk, description="Oat milk", amount="7.10")
    assert r.status_code == 200, r.text
    again = _lines(jane, rid)[1]
    assert (again["description"], again["fromReading"]) == ("Oat milk", False)
    _read(server, rid, GROCERY)
    after = _lines(jane, rid)
    assert [x["description"] for x in after] == [
        "ORGANIC BANANAS", "Oat milk", "AVOCADO", "BANANAS", "COUPON", "BONUS SAVINGS"
    ]  # fmt: skip
    assert [x["position"] for x in after] == [0, 1, 2, 3, 4, 5]
    assert [x["fromReading"] for x in after] == [True, False, True, True, True, True]
    # Moved without a change of what it says, it is the person's too.
    assert change(jane, "DcLin", after[0], position=9).status_code == 200
    assert _lines(jane, rid)[-1]["fromReading"] is False


def test_a_line_typed_is_the_persons_and_a_line_removed_is_gone(jane, server):
    rid = _document(server, jane, ["CAFE", "LATTE 5.00", "TOTAL 5.40"])
    assert jane.get(f"/ui/api/documents/{rid}").json()["linesAddUp"] is False
    r = create(jane, "DcLin", documentId=rid, position=1, description="Tip", amount="0.40")
    assert r.status_code == 200, r.text
    assert jane.get(f"/ui/api/documents/{rid}").json()["linesAddUp"] is True
    tip = _lines(jane, rid)[1]
    assert (tip["fromReading"], tip["quantity"], tip["unitPrice"]) == (False, "1", None)
    assert remove(jane, "DcLin", tip).status_code == 200
    assert [x["description"] for x in _lines(jane, rid)] == ["LATTE"]


@pytest.mark.parametrize(
    ("fields", "field", "code"),
    [
        ({"description": "  "}, "description", "description-missing"),
        ({"description": "x" * 201}, "description", "description-too-long"),
        ({"quantity": "0"}, "quantity", "quantity-invalid"),
        ({"unitPrice": "-1.00"}, "unitPrice", "amount-invalid"),
        ({"position": -1}, "position", "invalid-greater-than-equal"),
    ],
)
def test_a_line_is_refused_at_its_field(jane, server, fields, field, code):
    rid = _document(server, jane, ["CAFE", "LATTE 5.00", "TOTAL 5.00"])
    r = create(jane, "DcLin", **{"documentId": rid, "position": 1, "description": "Tip",
                                 "amount": "1.00", **fields})  # fmt: skip
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [(field, code)]


def test_a_line_stays_with_its_document_and_only_a_writer_changes_it(server, jane):
    rid = _document(server, jane, ["CAFE", "LATTE 5.00", "TOTAL 5.00"])
    other = _document(server, jane, ["CAFE", "TEA 3.00", "TOTAL 3.00"])
    latte = _lines(jane, rid)[0]
    r = change(jane, "DcLin", latte, documentId=other)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "document-line-fixed"
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    assert bob.get(f"/ui/api/documents/{rid}/lines").status_code == 404
    assert change(bob, "DcLin", latte, description="Mine").status_code == 404
    r = create(bob, "DcLin", documentId=rid, position=1, description="Tip", amount="1.00")
    assert r.status_code == 404


# ---------- the part of a split a line goes into (S9.8.9.4) ----------


def _txn(c, account, amount="-14.60", payee="Whole Foods", **kw):
    r = make(c, "Txn", accountId=account, date="2026-10-03", amount=amount, payee=payee, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def _category(c, name):
    r = make(c, "Cat", name=name, kind="expense")
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_split_by_lines_saves_the_parts_and_marks_each_line_with_its_part(server, jane):
    """A line used by a part stays through a re-reading, says what uses it, and isn't removed;
    its description's category is the next document's default at the same merchant; deleting
    the part frees it."""
    a = new_account(jane)["id"]
    t = _txn(jane, a)
    rid = _document(server, jane)
    lines = _lines(jane, rid)
    food, home = _category(jane, "Lines food"), _category(jane, "Lines home")
    p1, p2 = new_id("Split"), new_id("Split")
    ops = [
        {"op": "create", "entity": "DcLnk", "id": new_id("DcLnk"),
         "fields": {"documentId": rid, "kind": "transaction", "itemId": t["id"]}},
        {"op": "create", "entity": "Split", "id": p1,
         "fields": {"transactionId": t["id"], "amount": "-10.00", "categoryId": food}},
        {"op": "create", "entity": "Split", "id": p2,
         "fields": {"transactionId": t["id"], "amount": "-4.60", "categoryId": home}},
    ]  # fmt: skip
    for x in lines:
        part = p2 if x["description"] == "AVOCADO" else p1
        ops.append({"op": "update", "entity": "DcLin", "id": x["id"], "version": x["version"],
                    "fields": {"splitId": part}})  # fmt: skip
    r = jane.post("/ui/api/save", json={"ops": ops})
    assert r.status_code == 200, r.text
    got = _lines(jane, rid)
    assert all(x["fromReading"] for x in got), "the part it went into is not a change of the line"
    assert {x["splitId"] for x in got} == {p1, p2}
    assert got[0]["usedBy"] == "Part of the split of Whole Foods, Oct 3"
    r = remove(jane, "DcLin", got[0])
    assert r.status_code == 422
    assert [(e["code"], e["message"]) for e in r.json()["errors"]] == [
        ("line-used", msg.text("line-used", {"part": "part of the split of Whole Foods, Oct 3"}))
    ]
    _read(server, rid, ["WHOLE FOODS MARKET", "NEW 1.00", "TOTAL 14.60"])
    assert [x["description"] for x in _lines(jane, rid)][:2] == ["ORGANIC BANANAS", "MILK"]
    # The next document from the same merchant: each description's last category.
    nxt = _document(server, jane, ["WHOLE FOODS MARKET", "avocado 1.50", "KALE 2.00", "TOTAL 3.50"])
    jane.post("/ui/api/save", json={"ops": []})
    usual = {x["description"]: x["usualCategoryId"] for x in _lines(jane, nxt)}
    assert usual == {"avocado": home, "KALE": None}
    # The part deleted, the line is free again.
    tx = jane.get(f"/ui/api/transactions/{t['id']}").json()
    ops = [{"op": "delete", "entity": "Split", "id": sp["id"], "version": sp["version"]}
           for sp in tx["splits"]]  # fmt: skip
    ops.append({"op": "update", "entity": "Txn", "id": tx["id"], "version": tx["version"],
                "fields": {"categoryId": food}})  # fmt: skip
    assert jane.post("/ui/api/save", json={"ops": ops}).status_code == 200
    freed = _lines(jane, rid)
    assert all(x["splitId"] is None and x["usedBy"] is None for x in freed)
    assert {x["usualCategoryId"] for x in _lines(jane, nxt)} == {None}


def test_a_line_goes_only_into_a_part_of_a_transaction_its_document_is_kept_with(server, jane):
    a = new_account(jane)["id"]
    t = _txn(jane, a, amount="-5.00", splits=[{"amount": "-5.00"}])
    part = jane.get(f"/ui/api/transactions/{t['id']}").json()["splits"][0]["id"]
    rid = _document(server, jane, ["CAFE", "LATTE 5.00", "TOTAL 5.00"])
    r = change(jane, "DcLin", _lines(jane, rid)[0], splitId=part)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "split-not-kept-with"
    made = create(jane, "DcLin", documentId=rid, position=1, description="X", amount="0.00",
                  splitId=new_id("Split"))  # fmt: skip
    assert made.status_code == 422


# ---------- the lines a gift's cost is made of (S7.8.9) ----------


_people = itertools.count(1)


def _gift(c, rid=None, description="Watercolor set"):
    person = make(c, "Persn", name=f"Lisa Doe {next(_people)}", sex="female").json()["id"]
    r = make(c, "Gift", description=description, people=[person], status="bought",
             occasionYear=2026, occasion="birthday", documentIds=[rid] if rid else [])  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_a_gift_takes_some_of_a_line_and_another_only_whats_left(server, jane):
    rid = _document(server, jane, ["TOY SHOP", "CRAYONS", "3 @ 2.00 6.00", "TAX 0.48",
                                  "TOTAL 6.48"])  # fmt: skip
    crayons = _lines(jane, rid)[0]
    g1, g2 = _gift(jane, rid), _gift(jane, rid, "Crayons for Bart")
    r = create(jane, "GfLin", giftId=g1, lineId=crayons["id"], quantity="2")
    assert r.status_code == 200, r.text
    assert _items(jane, f"/ui/api/gifts/{g1}/lines")[0]["quantity"] == "2"
    line = _lines(jane, rid)[0]
    assert (line["given"], line["usedBy"]) == ("2", "Part of the gift Watercolor set")
    r = create(jane, "GfLin", giftId=g2, lineId=crayons["id"], quantity="2")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "quantity-over"
    assert create(jane, "GfLin", giftId=g2, lineId=crayons["id"], quantity="1").status_code == 200
    # A gift's line holds through a re-reading, and its gift deleted frees it.
    _read(server, rid, ["TOY SHOP", "PAINT 6.00", "TOTAL 6.48"])
    assert [x["description"] for x in _lines(jane, rid)] == ["CRAYONS"]
    one = next(x for x in jane.get("/ui/api/gifts").json()["items"] if x["id"] == g1)
    assert remove(jane, "Gift", one).status_code == 200
    assert _lines(jane, rid)[0]["given"] == "1"


@pytest.mark.parametrize("quantity", ["0", "-1"])
def test_a_gifts_line_is_a_quantity_above_none(server, jane, quantity):
    rid = _document(server, jane, ["SHOP", "BOOK 9.00", "TOTAL 9.00"])
    g = _gift(jane, rid)
    r = create(jane, "GfLin", giftId=g, lineId=_lines(jane, rid)[0]["id"], quantity=quantity)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "quantity-invalid"


def test_a_gifts_line_is_of_a_document_kept_with_it_and_stays_with_it(server, jane):
    rid = _document(server, jane, ["SHOP", "BOOK 9.00", "PEN 1.00", "TOTAL 10.00"])
    book, pen = _lines(jane, rid)
    g = _gift(jane)  # no document kept with it
    r = create(jane, "GfLin", giftId=g, lineId=book["id"], quantity="1")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "line-not-kept-with"
    g = _gift(jane, rid)
    made = create(jane, "GfLin", giftId=g, lineId=book["id"], quantity="1")
    gl = _items(jane, f"/ui/api/gifts/{g}/lines")[0]
    assert made.status_code == 200
    r = change(jane, "GfLin", gl, lineId=pen["id"])
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "gift-line-fixed"
    assert change(jane, "GfLin", gl, quantity="1.0").status_code == 200
    assert remove(jane, "GfLin", _items(jane, f"/ui/api/gifts/{g}/lines")[0]).status_code == 200
    assert _items(jane, f"/ui/api/gifts/{g}/lines") == []
    make_user(server, "bob")
    bob = sign_in(server, "bob")
    assert bob.get(f"/ui/api/gifts/{g}/lines").status_code == 404
    assert change(bob, "GfLin", gl, quantity="1").status_code == 404


def _gift_row(c, gift_id):
    return next(x for x in c.get("/ui/api/gifts").json()["items"] if x["id"] == gift_id)


@pytest.mark.parametrize("how", ["from the gift", "from the document"])
def test_a_document_detached_from_a_gift_frees_its_lines_and_leaves_the_cost(server, jane, how):
    """S7.8.9.3: detached, by the gift's dialog or the document's, the gift's lines of it go, left
    for another gift and for a re-reading; the cost stays as it was entered."""
    rid = _document(server, jane, ["TOY SHOP", "CRAYONS", "2 @ 3.00 6.00", "TOTAL 6.00"])
    crayons = _lines(jane, rid)[0]
    g = _gift(jane, rid)
    made = create(jane, "GfLin", giftId=g, lineId=crayons["id"], quantity="2")
    assert made.status_code == 200, made.text
    assert change(jane, "Gift", _gift_row(jane, g), cost="6.00").status_code == 200
    other = _gift(jane, rid, "Crayons for Bart")
    refused = create(jane, "GfLin", giftId=other, lineId=crayons["id"], quantity="1")
    assert refused.status_code == 422
    if how == "from the gift":
        r = change(jane, "Gift", _gift_row(jane, g), documentIds=[])
    else:
        link = next(
            x
            for x in jane.get(f"/ui/api/documents/{rid}").json()["links"]
            if x["kind"] == "gift" and x["itemId"] == g
        )
        r = remove(jane, "DcLnk", link)
    assert r.status_code == 200, r.text
    assert _items(jane, f"/ui/api/gifts/{g}/lines") == []
    assert _lines(jane, rid)[0]["given"] == "0"
    assert str(_gift_row(jane, g)["cost"]) == "6.00", "the cost stays as it was entered"
    # Another gift is offered them now, and a re-reading may replace them.
    assert (
        create(jane, "GfLin", giftId=other, lineId=crayons["id"], quantity="2").status_code == 200
    )
    third = _document(server, jane, ["SHOP", "PEN 1.00", "TOTAL 1.00"])
    pen = _lines(jane, third)[0]
    g3 = _gift(jane, third, "Pen")
    assert create(jane, "GfLin", giftId=g3, lineId=pen["id"], quantity="1").status_code == 200
    assert change(jane, "Gift", _gift_row(jane, g3), documentIds=[]).status_code == 200
    _read(server, third, ["SHOP", "INK 2.00", "TOTAL 2.00"])
    assert [x["description"] for x in _lines(jane, third)] == ["INK"]


def test_a_gift_keeps_its_lines_of_a_document_it_still_keeps(server, jane):
    """Detaching one document takes only the gift's lines of that one."""
    one = _document(server, jane, ["SHOP", "BOOK 9.00", "TOTAL 9.00"])
    two = _document(server, jane, ["SHOP", "PEN 1.00", "TOTAL 1.00"])
    g = _gift(jane)
    assert change(jane, "Gift", _gift_row(jane, g), documentIds=[one, two]).status_code == 200
    for rid in (one, two):
        line = _lines(jane, rid)[0]["id"]
        assert create(jane, "GfLin", giftId=g, lineId=line, quantity="1").status_code == 200
    assert change(jane, "Gift", _gift_row(jane, g), documentIds=[one]).status_code == 200
    kept = _items(jane, f"/ui/api/gifts/{g}/lines")
    assert [x["lineId"] for x in kept] == [_lines(jane, one)[0]["id"]]


def test_a_document_seen_through_a_gift_names_no_part_its_reader_cant_read(doe):  # noqa: F811
    """S9.6: John gives in the plan, so he sees the gift and its document and its lines; the
    transaction the document also splits is Jane's, so he is told a part uses the line, never
    which part."""
    from test_gift_plan_save import gift, plan

    jane, john, server = doe.jane, doe.john, doe.server
    a = new_account(jane)["id"]
    t = _txn(jane, a, amount="-5.00", payee="Toy Shop")
    rid = _document(server, jane, ["TOY SHOP", "CRAYONS 5.00", "TOTAL 5.00"])
    line = _lines(jane, rid)[0]
    p = plan(jane, [doe.lisa], givers=[doe.jane_id, doe.john_id])
    g = gift(jane, planId=p["id"], people=[doe.lisa], status="bought", occasionYear=2026,
             documentIds=[rid])  # fmt: skip
    part = new_id("Split")
    ops = [
        {"op": "create", "entity": "DcLnk", "id": new_id("DcLnk"),
         "fields": {"documentId": rid, "kind": "transaction", "itemId": t["id"]}},
        {"op": "create", "entity": "Split", "id": part,
         "fields": {"transactionId": t["id"], "amount": "-5.00"}},
        {"op": "update", "entity": "DcLin", "id": line["id"], "version": line["version"],
         "fields": {"splitId": part}},
    ]  # fmt: skip
    assert jane.post("/ui/api/save", json={"ops": ops}).status_code == 200
    assert _lines(jane, rid)[0]["splitId"] == part
    seen = _lines(john, rid)[0]
    assert (seen["splitId"], seen["usedBy"]) == (None, "Part of a split not shared with you")
    r = john.get(f"/ui/api/documents/{rid}/lines")
    assert part not in r.text and t["id"] not in r.text
    assert _items(john, f"/ui/api/gifts/{g['id']}/lines") == []
