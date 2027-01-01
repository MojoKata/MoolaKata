"""Categorization and payee rules (requirements S2.7): which rule a transaction matches, first
match wins, and what checking a rule's pattern refuses. No tables here: the rules and the
transactions come in as plain objects."""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import re2

MAX_PATTERN = 200
MAX_TAGS = 10
# RE2 matches in time linear in the payee, whatever the pattern: no pattern a user saves can
# hold the server. It has no back-references or look-arounds, which need backtracking.
_OPTIONS = re2.Options()
_OPTIONS.case_sensitive = False
_OPTIONS.log_errors = False
# What Python's syntax has and RE2's hasn't (S2.7.1), each said by a code of its own rather
# than in RE2's words: matched against RE2's reason, in this order.
_PLAIN = (
    (
        # (?=, (?!, (?<=, (?<!; \1 to \9, \g<1>, \k<name> and (?P=name)
        re.compile(r"invalid perl operator: \((\?<?[=!]|\?P)|invalid escape sequence: \\[1-9gk]"),
        "pattern-no-lookaround",
    ),
    (
        # (?>…), a++ a*+ a?+ a{2}+, (?(1)…)
        re.compile(r"invalid perl operator: \(\?[>(]|bad repetition operator: \S*\+$"),
        "pattern-no-atomic",
    ),
    (
        # (?x), (?a), (?L), (?u) and the like
        re.compile(r"invalid perl operator: \(\?-?[A-Za-z]"),
        "pattern-flags-unsupported",
    ),
)


class Invalid(ValueError):
    """A rule that cannot be kept: the code of its problem and its values, the words made from
    the message table where it becomes its answer (S13.8.3, S17.3.11)."""

    # Every code it is made with, so the OpenAPI document lists them (S13.8.3).
    CODES = (
        "pattern-required", "pattern-too-long", "pattern-re-empty", "pattern-no-lookaround",
        "pattern-no-atomic", "pattern-flags-unsupported", "pattern-invalid",
    )  # fmt: skip

    def __init__(self, code: str, **values: Any):
        super().__init__(code)
        self.code = code
        self.values = values


@dataclass(frozen=True)
class Matcher:
    payeeMatch: str
    amountMin: Decimal | None = None
    amountMax: Decimal | None = None
    direction: str = "any"  # any, in, out
    accountId: str | None = None
    _regex: Any = field(default=None, compare=False)  # an RE2 pattern


def compile_pattern(text: str) -> Any:
    """A rule's payee pattern: None for plain text, else its regular expression in RE2's
    syntax. Refused when it is empty, too long or doesn't compile."""
    t = text.strip()
    if not t:
        raise Invalid("pattern-required")
    if len(t) > MAX_PATTERN:
        raise Invalid("pattern-too-long", most=MAX_PATTERN)
    if not t.lower().startswith("re:"):
        return None
    body = t[3:].strip()
    if not body:
        raise Invalid("pattern-re-empty")
    try:
        return re2.compile(body, _OPTIONS)
    except re2.error as e:
        raise _refusal(e) from None


def _refusal(e: Exception) -> Invalid:
    """RE2's refusal by its code; one it has no plain words for keeps RE2's reason, another
    program's words, as its value."""
    why = e.args[0] if e.args else ""
    why = why.decode(errors="replace") if isinstance(why, bytes) else str(why)
    for seen, code in _PLAIN:
        if seen.search(why):
            return Invalid(code)
    return Invalid("pattern-invalid", why=why)


def matcher(rule) -> Matcher:
    return Matcher(
        rule.payeeMatch,
        rule.amountMin,
        rule.amountMax,
        rule.direction,
        rule.accountId,
        compile_pattern(rule.payeeMatch),
    )


def matches(m: Matcher, payee: str | None, amount: Decimal, account_id: str) -> bool:
    if m.accountId and m.accountId != account_id:
        return False
    if (m.direction == "in" and amount <= 0) or (m.direction == "out" and amount >= 0):
        return False
    size = abs(amount)
    if m.amountMin is not None and size < m.amountMin:
        return False
    if m.amountMax is not None and size > m.amountMax:
        return False
    text = (payee or "")[:500]
    if m._regex is not None:
        return m._regex.search(text) is not None
    return m.payeeMatch.strip().lower() in text.lower()


def first_match(rules: list[tuple[Any, Matcher]], payee, amount, account_id):
    """The first rule, in order, that the transaction matches; None when none does. `rules`
    are each rule with its matcher."""
    for rule, m in rules:
        if matches(m, payee, amount, account_id):
            return rule
    return None
