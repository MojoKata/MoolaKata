"""A document's kind guessed from what the reader read of it (requirements S9.9.1), for a file
uploaded as not a receipt: a tax form by its form's number, a statement by its period, a photo
by having no text at all, anything else other. Reading a statement's fields is later work
(F#1044)."""

import re

# A tax form's number as the forms print it (S8): the hyphenated ones alone, the bare numbers
# only after "Form", so an amount of 1098.00 is never one.
_FORM = re.compile(
    r"\b(?:W-2G?|1099-[A-Z]{1,4}|1098-[A-Z]|5498-[A-Z]{2,3}|1095-[ABC]|SSA-1099|RRB-1099|"
    r"1042-S|K-1)\b|\bForm\s+(?:W-2G?|1099|1098|5498|1095)\b",
    re.IGNORECASE,
)
_PERIOD = re.compile(r"\bstatement\s+period\b", re.IGNORECASE)


def guess(lines: list[str], media_type: str) -> str:
    """The kind a file's text says it is: `tax-form`, `statement`, `photo` or `other`."""
    text = "\n".join(lines)
    if _FORM.search(text):
        return "tax-form"
    if _PERIOD.search(text):
        return "statement"
    if media_type.startswith("image/") and not text.strip():
        return "photo"
    return "other"
