"""Stored messages as the tests set and read them (requirements S17.3.11, docs/schema.md §11): a
row keeps a message's code, values and words in three columns; a test sets one by its code and
values (`Said`), or words from outside the table as they came (a text), and reads it back by its
code and values (`told`) or, where the words are the point, as one text."""

from moolakata import said


def put(row, name: str, x) -> None:
    """A message on a row: a Said as it is, a text as words from outside the table, None none."""
    said.keep(row, name, said.given(x) if isinstance(x, str) else x)


def columns(name: str, x) -> dict:
    """A message as a row's three columns, for its constructor: as `put` keeps it."""
    code, values, text = said.kept(said.given(x) if isinstance(x, str) else x)
    return {f"{name}Code": code, f"{name}Values": values, f"{name}Text": text}


def assign(row, name: str, value) -> None:
    """A field set on a row: a stored message's by `put`, any other as it is."""
    if hasattr(row, f"{name}Code"):
        put(row, name, value)
    else:
        setattr(row, name, value)


def text_of(row, name: str) -> str | None:
    return said.read_text(row, name)


def told(x):
    """Words by their code and values: a row's (Said) or an answer's (SaidOut); words kept as
    they were stored as they are."""
    if isinstance(x, said.Said):
        return x.code, x.values
    if isinstance(x, dict):
        return x["code"], x["values"]
    return x


def answered(words: str) -> dict:
    """Words from outside the table as an answer sends them (SaidOut)."""
    return {"text": words, "code": said.GIVEN, "values": {"words": words},
            "parts": [{"value": "words", "text": words}]}  # fmt: skip


def shown(x) -> str | None:
    """An answer's words as one text: SaidOut's text, or the words as they came."""
    return x["text"] if isinstance(x, dict) else x
