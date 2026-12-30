"""A user's categorization and payee rules (requirements S2.7): loaded in order, applied to
transactions on import and on demand, and to the merchant a document names."""

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ... import tags
from ...ledger import rules as match
from ..entities.accounts import Category, Rule, Transaction
from ..sortings import ordered


def of_user(s: Session, user_id: str) -> list[Rule]:
    return list(
        s.scalars(
            ordered(select(Rule).where(Rule.ownerId == user_id, Rule.deleted == false()), "default")
        )
    )


class Rules:
    """A user's rules, compiled once for a batch of transactions."""

    def __init__(self, s: Session, user_id: str):
        self.s, self.user_id = s, user_id
        # Each rule with its matcher; one kept before the checks of today matches nothing.
        self.matched: list[tuple[Rule, match.Matcher]] = []
        for r in of_user(s, user_id):
            try:
                self.matched.append((r, match.matcher(r)))
            except match.Invalid:
                continue
        live = [r for r, _ in self.matched]
        self._cats = {
            c.id
            for c in s.scalars(
                ordered(
                    select(Category).where(
                        Category.id.in_([r.categoryId for r in live if r.categoryId]),
                        Category.deleted == false(),
                    ),
                    "default",
                )
            )
        }

    def __bool__(self) -> bool:
        return bool(self.matched)

    def first(self, payee: str | None, amount, account_id: str) -> Rule | None:
        return match.first_match(self.matched, payee, amount, account_id)

    def apply(self, t: Transaction, only_uncategorized: bool = True) -> bool:
        """The first matching rule's settings on a bank transaction that isn't a transfer:
        its category where there is none, the payee shown, and tags. True when it changed."""
        if t.instrumentId or t.transferId or t.deleted:
            return False
        if only_uncategorized and t.categoryId:
            return False
        rule = self.first(t.payeeRaw or t.payee, t.amount, t.accountId)
        if rule is None:
            return False
        changed = False
        if rule.categoryId in self._cats and t.categoryId is None and not self._split(t):
            t.categoryId, changed = rule.categoryId, True
        if rule.payee and t.payee != rule.payee:
            t.payee, changed = rule.payee, True
        for tag_id in self._rule_tags(rule.id):
            changed = tags.add_on(self.s, "transaction", t.id, tag_id) or changed
        return changed

    def rename(self, payee: str | None) -> str | None:
        """A payee as the rules show it: renamed by the first rule that matches it alone, on
        its text, and that renames (a document's merchant, S9.8.2.5.3)."""
        if not payee:
            return payee
        for rule, m in self.matched:
            if rule.payee and match.matches(
                match.Matcher(m.payeeMatch, _regex=m._regex), payee, 0, ""
            ):
                return rule.payee
        return payee

    def _split(self, t: Transaction) -> bool:
        from ..entities.accounts import Split

        return (
            self.s.scalars(
                select(Split.id).where(Split.transactionId == t.id, Split.deleted == false())
            ).first()
            is not None
        )

    def _rule_tags(self, rule_id: str) -> list[str]:
        """The tags a rule sets, its owner's (S2.7)."""
        from ..entities.accounts import RuleTag

        return list(
            self.s.scalars(
                ordered(
                    select(RuleTag.tagId).where(
                        RuleTag.ruleId == rule_id, RuleTag.deleted == false()
                    ),
                    "default",
                    model=RuleTag,
                )
            )
        )
