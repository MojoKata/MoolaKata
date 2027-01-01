"""The questions a change asks first (requirements S12.15.4, S13.8.11.5): each a code of the
message table, `question.<subject>-<change>`, its words *<what will change>? <what it means>*,
and the answers it offers, each a code of the table's small shared set (`answer.change-it`). Every
answer is one the server acts on, each question saying what it does. Cancel is never an answer:
it sends nothing.

The server keeps no state between rounds: a request names each question it answers by its
record and code, and a question it raises again is matched by the same two."""

from typing import Any

from . import words

# Each question's answers.
ANSWERS: dict[str, tuple[str, ...]] = {
    # A filed year's realized gains move (S2.8.2): made, and listed on the tax book; at a
    # statement's review, the statement imported.
    "question.filed-gains-changed": ("answer.change-them", "answer.import-it"),
    # A transaction of a reconciled period changes (S1.11.6): made.
    "question.reconciled-changed": ("answer.change-it",),
    # A reserve stops being kept while it holds money (S7.10.3): made, as the words say.
    "question.reserve-ended": ("answer.change-it",),
    # Reserves turned off while some hold money (S7.10.3): every target off.
    "question.reserves-ended": ("answer.change-them",),
    # A gift plan with gifts in it is deleted (S7.7.5): its gifts go with it.
    "question.plan-gifts-deleted": ("answer.delete-them",),
    # A giver leaves a plan with gifts of their own in it (S7.7.5): they stay with the plan,
    # where the leaver no longer sees them.
    "question.gifts-left": ("answer.leave-them",),
    # A trade whose lots a later sale picks changes (S2.3): the picks go.
    "question.picks-dropped": ("answer.change-it",),
    # An assumption set in use is deleted (S6.3.2.3): its projections follow the default.
    "question.set-deleted": ("answer.delete-it",),
    # Making a projection active turns another off (S6.7.1).
    "question.active-replaced": ("answer.replace-it",),
}


def answers(code: str) -> tuple[str, ...]:
    return ANSWERS[code]


def asked(
    record_id: str,
    code: str,
    values: dict[str, Any] | None = None,
    offered: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """A question as the 409 `confirmation-needed` lists it: its record, its code, its values and
    words in pieces, and its answers, each by code with its words; `offered` those of its
    answers this request may give (a statement's import, `answer.import-it`)."""
    offered = offered or ANSWERS[code]
    assert set(offered) <= set(ANSWERS[code]), (code, offered)
    return {
        "recordId": record_id,
        "code": code,
        "text": words.text(code, values),
        "values": words.wire(code, values),
        "parts": words.wire_parts(code, values),
        "answers": [{"code": a, "text": words.text(a)} for a in offered],
    }


def answer(given: dict[tuple[str, str], str], record_id: str, code: str) -> str | None:
    """The answer a request gave this question about this record, when it is one the question
    offers; else none, and the question is asked again."""
    a = given.get((record_id, code))
    return a if a in ANSWERS[code] else None
