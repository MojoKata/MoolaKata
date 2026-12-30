"""The field parser (requirements S9.8.2.4–5): from a receipt's lines of text, in reading order,
the total, the date, the merchant, the tax and the card's last four digits, each with a
confidence, and the lines it lists (S9.8.2.5.6). Rules, not a model, and tested on their own.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal

MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ]
    )
    for m in names
}
# An amount: 1,234.56 or 142.18, with a $ or a minus allowed; whole dollars aren't amounts here.
AMOUNT = re.compile(r"(?<![\d.,])-?\$?\s?(\d{1,3}(?:,\d{3})+|\d+)[.,](\d{2})(?!\d)")
TOTAL = re.compile(
    r"\b(grand\s*total|total\s*due|amount\s*due|balance\s*due|order\s*total|total\s*amount|"
    r"amount\s*paid|total)\b",
    re.I,
)
NOT_TOTAL = re.compile(
    r"\b(sub\s*-?\s*total|tax|change|cash|savings|you\s*saved|tip|gratuity|discount|"
    r"items?\s*sold|points|balance\s*forward|previous)\b",
    re.I,
)
TAX = re.compile(r"\b(sales\s*tax|tax|hst|gst|vat)\b", re.I)
CARD = re.compile(
    r"(?:[x*•]{4}[\s-]?|ending\s+(?:in\s+)?|acct\s*#?\s*[x*]*|card\s*#?\s*[x*]+)(\d{4})\b", re.I
)
DATE_PATTERNS = [
    # 2026-10-09
    (re.compile(r"(?<!\d)(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})"), ("y", "m", "d")),
    # 10/09/2026 or 10-09-26 (US: month first)
    (
        re.compile(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})[/\-.](20\d{2}|\d{2})(?!\d{0,1}[/\-])"),
        ("m", "d", "y"),
    ),
    # 09 OCT 26, 9 October 2026
    (
        re.compile(r"(?<!\d)(\d{1,2})\s*([A-Za-z]{3,9})\.?,?\s*(20\d{2}|\d{2})(?!\d)"),
        ("d", "mon", "y"),
    ),
    # Oct 9, 2026
    (
        re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:,\s*|\s+)(20\d{2}|\d{2})(?!\d)"),
        ("mon", "d", "y"),
    ),
]


@dataclass
class Field:
    value: object
    confidence: int  # 0–100


@dataclass
class Line:
    """One line a document lists (S9.8.9.1): a quantity of 1 and no unit price where none is
    printed; a discount's amount is negative."""

    description: str
    quantity: Decimal
    unitPrice: Decimal | None
    amount: Decimal


@dataclass
class Fields:
    total: Field | None = None
    date: Field | None = None
    merchant: Field | None = None
    tax: Field | None = None
    card: Field | None = None
    lines: list[Line] = field(default_factory=list)

    def as_dict(self) -> dict:
        """The suggested fields with their confidences; the lines are records of their own."""
        return {
            k: {"value": str(v.value), "confidence": v.confidence}
            for k, v in self.__dict__.items()
            if isinstance(v, Field)
        }


def amounts(line: str) -> list[Decimal]:
    # AMOUNT's groups are digits (any script's, which Decimal reads too), so each is a number.
    return [Decimal(m.group(1).replace(",", "") + "." + m.group(2)) for m in AMOUNT.finditer(line)]


def join_split_amounts(line: str) -> str:
    """The recognizer sometimes splits a number at a space: `14 2.18` is 142.18."""
    return re.sub(r"(?<![\d.,])(\d{1,3}) (\d{1,3}[.,]\d{2})(?!\d)", r"\1\2", line)


def find_total(lines: list[str]) -> Field | None:
    """The amount on the last line labeled TOTAL (or AMOUNT DUE …), skipping subtotals,
    tax, change and the like; failing that, the largest amount."""
    best: Field | None = None
    for i, line in enumerate(lines):
        if not TOTAL.search(line) or NOT_TOTAL.search(line):
            continue
        found = amounts(line)
        if not found and i + 1 < len(lines):
            # The label on one line, its amount on the next.
            found = amounts(lines[i + 1])
        if found:
            best = Field(found[-1], 92)
    if best:
        return best
    every = [a for line in lines for a in amounts(line)]
    return Field(max(every), 55) if every else None


def find_tax(lines: list[str]) -> Field | None:
    for line in lines:
        if TAX.search(line) and not re.search(r"\b(total|pre-?tax)\b", line, re.I):
            found = amounts(line)
            if found:
                return Field(found[-1], 85)
    return None


def _year(y: str) -> int:
    n = int(y)
    return 2000 + n if n < 100 else n


def find_date(lines: list[str], today: dt.date, not_before: dt.date | None = None) -> Field | None:
    """Every common format; the most plausible: not in the future, not before the account
    opened, the first such on the document."""
    for line in lines:
        for pattern, order in DATE_PATTERNS:
            for m in pattern.finditer(line):
                parts = dict(zip(order, m.groups(), strict=True))
                try:
                    if "mon" in parts:
                        month = MONTHS.get(parts["mon"].lower())
                        if month is None:
                            continue
                    else:
                        month = int(parts["m"])
                    day = dt.date(_year(parts["y"]), month, int(parts["d"]))
                except ValueError:
                    continue
                if day > today or (not_before and day < not_before):
                    continue
                if (today - day).days > 3 * 366:
                    continue
                return Field(day, 90 if "mon" in parts or len(parts["y"]) == 4 else 75)
    return None


def find_card(lines: list[str]) -> Field | None:
    for line in lines:
        m = CARD.search(line)
        if m:
            return Field(m.group(1), 88)
    return None


def find_merchant(lines: list[str]) -> Field | None:
    """The first line near the top that is a name: letters, not an address, phone, date or
    amount."""
    for line in lines[:6]:
        text = line.strip()
        letters = sum(ch.isalpha() for ch in text)
        if letters < 3 or letters < len(text) * 0.5:
            continue
        if re.search(r"\b(st|street|ave|road|rd|blvd|suite|www|http|tel|phone)\b", text, re.I):
            continue
        # A US phone number, its area code in brackets or not: (510) 555-0142, 510-555-0142.
        if amounts(text) or re.search(r"\d{3}(?:[-. ]|\) ?)\d{3}[-. ]\d{4}", text):
            continue
        name = re.sub(r"\s*(#\s*\d+|store\s*\d+)\s*$", "", text, flags=re.I).strip(" -*")
        return Field(name.title() if name.isupper() else name, 70)
    return None


def _words(name: str) -> frozenset[str]:
    """A name's words as payees are compared: case-folded, so a name printed in capitals is
    the same words (*Straße*, *STRASSE*), leaving out store numbers and words of one or two
    letters (`#042`, `SF`)."""
    return frozenset(
        w for w in re.findall(r"[\w']+", name.casefold()) if len(w) > 2 and not re.search(r"\d", w)
    )


def known_payee(read: str, payees: list[str]) -> str | None:
    """The payee, of those given (most used first), that a merchant read from a document names
    (S9.8.2.5.3): the same words, or all of the shorter name's when it has two or more (*Whole
    Foods* in *Whole Foods Market*), never one word in a longer name (*Kroger*, *Kroger Fuel*).
    The closest wins, the first among equals; None when none does."""
    mine = _words(read)
    best, score = None, 0.0
    for payee in payees:
        theirs = _words(payee)
        common, short = len(mine & theirs), min(len(mine), len(theirs))
        if not common or (mine != theirs and (common < short or short < 2)):
            continue
        alike = common / len(mine | theirs)
        if alike > score:
            best, score = payee, alike
    return best


# The amount that ends a line: a minus before or after it is a discount's (`-1.00`, `1.00-`),
# and a tax flag may follow it (`3.49 F`, `6.98 TX`).
LINE_AMOUNT = re.compile(
    r"(?:^|(?<=\s))(?P<before>-)?\$?\s?(?P<whole>\d{1,3}(?:,\d{3})+|\d+)[.,](?P<cents>\d{2})"
    r"(?P<after>-)?(?:\s+[A-Z*]{1,2})?\s*$"
)
# How many at what price: `2 @ 3.49`, `2 x 3.49`, `1.32 lb @ 2.99 /lb`.
QUANTITY = re.compile(
    r"(?P<q>\d+(?:[.,]\d+)?)\s*(?:lbs?|kg|oz|ea)?\s*(?:@|x|×)\s*\$?(?P<p>\d+[.,]\d{2})"
    r"(?:\s*/\s*[a-z]+)?",
    re.I,
)
# The lines that end the items: a subtotal, a total or the tax.
ITEMS_END = re.compile(
    r"\b(sub\s*-?\s*total|total|amount\s*due|balance\s*due|sales\s*tax|tax|hst|gst|vat)\b", re.I
)
DISCOUNT = re.compile(r"\b(coupon|discount|savings|promo)\b", re.I)


def _number(text: str) -> Decimal:
    return Decimal(text.replace(",", "."))


def _quantity_only(text: str) -> re.Match | None:
    """A line that is only how many at what price (`3 @ 0.99`), its item on the line after:
    its price ends it, and it has no amount of its own."""
    m = QUANTITY.search(text)
    alone = m is not None and m.end() == len(text) and not text[: m.start()].strip()
    return m if alone else None


def find_lines(lines: list[str]) -> list[Line]:
    """The lines a document lists (S9.8.2.5.6): each line above the first subtotal, total or
    tax line that ends in an amount, with its quantity and unit price where printed, on its
    line or the one before; a discount negative. A line with an amount and nothing to call it
    is left out, as it stays in the full text."""
    out: list[Line] = []
    named: str | None = None  # a line of words alone: the item a quantity line under it prices
    priced: re.Match | None = None  # a quantity line alone: the price of the item under it
    for i, line in enumerate(lines):
        text = line.strip()
        m = LINE_AMOUNT.search(text)
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        only = _quantity_only(text)
        if only:
            priced = only
            continue
        if ITEMS_END.search(text) and not DISCOUNT.search(text):
            # A label whose amount is on the next line ends them too; a name that has the word
            # (TOTAL WINE & MORE) doesn't.
            if m or (amounts(nxt) and not re.search(r"[A-Za-z]{2}", nxt)):
                break
            named = priced = None
            continue
        if m is None:
            if re.search(r"[A-Za-z]{2}", text):
                named, priced = text, None
            continue
        amount = Decimal(m["whole"].replace(",", "") + "." + m["cents"])
        head = text[: m.start()].strip()
        q = QUANTITY.search(head)
        if q:
            head = (head[: q.start()] + head[q.end() :]).strip()
        elif priced is not None:
            q = priced
        description = re.sub(r"\s{2,}", " ", head).strip(" -*:")
        if not re.search(r"[A-Za-z]{2}", description):
            if named is None or q is None:
                named = priced = None
                continue  # nothing to call it
            description = named
        named = priced = None
        if m["before"] or m["after"] or DISCOUNT.search(description):
            amount = -amount
        out.append(
            Line(
                description=description[:200],
                quantity=_number(q["q"]) if q else Decimal(1),
                unitPrice=_number(q["p"]) if q else None,
                amount=amount,
            )
        )
    return out


def parse(lines: list[str], today: dt.date, not_before: dt.date | None = None) -> Fields:
    lines = [join_split_amounts(x) for x in lines if x.strip()]
    return Fields(
        total=find_total(lines),
        date=find_date(lines, today, not_before),
        merchant=find_merchant(lines),
        tax=find_tax(lines),
        card=find_card(lines),
        lines=find_lines(lines),
    )
