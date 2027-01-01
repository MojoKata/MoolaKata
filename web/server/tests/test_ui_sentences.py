"""A screen builds no sentences of its own (requirements S17.3.11): words around a value come
from the message table, made by its formatter from a code and values, so a screen never joins
letters around an interpolation (`${o.account}: counted with ${o.person}'s RMDs`). Held as
`test_ui_fetch` holds `fetch(`: the screens and components that still build some are listed in
SENTENCES, each with how many it builds at most, so none is added and the list only shrinks."""

import re

from moolakata import paths

UI = paths.ROOT / "web" / "ui"

# Words joined to an interpolation: two words then `${`, or `}` (or `}'s`) then two words.
JOINED = re.compile(r"[A-Za-z]+ [a-z]+ \$\{|\}(?:'s)? [a-z]+ [a-z]+")
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)

# Each file that builds sentences still, and how many at most: built before the message table
# held a screen's words, each to move to the table as its screen's words are next changed.
SENTENCES: dict[str, int] = {
    "components/categories.js": 4,
    "components/connections.js": 3,
    "components/connector.js": 4,
    "components/courier-credential.js": 3,
    "components/courier.js": 6,
    "components/document-files.js": 1,
    "components/document-picker.js": 5,
    "components/document.js": 5,
    "components/documents-card.js": 1,
    "components/documents-list.js": 2,
    "components/draft-form.js": 5,
    "components/edu.js": 5,
    "components/frame.js": 1,
    "components/help.js": 1,
    "components/holding-dialog.js": 3,
    "components/holdings-grid.js": 2,
    "components/items.js": 5,
    "components/links.js": 35,
    "components/loan.js": 8,
    "components/lot-picks.js": 1,
    "components/markdown.js": 4,
    "components/payoff.js": 1,
    "components/price-sources.js": 1,
    "components/rules.js": 5,
    "components/settings-draft.js": 1,
    "components/share.js": 3,
    "components/storage.js": 5,
    "components/strategies.js": 9,
    "components/tags-tab.js": 5,
    "components/taxpanels.js": 16,
    "components/tokens.js": 1,
    "components/tour.js": 6,
    "components/txtable.js": 3,
    "components/wallet.js": 3,
    "screens/account-documents.js": 1,
    "screens/account-holdings.js": 2,
    "screens/account-reconcile.js": 12,
    "screens/account-settings.js": 2,
    "screens/account-sharing.js": 2,
    "screens/account-transactions.js": 1,
    "screens/account.js": 2,
    "screens/accounts.js": 3,
    "screens/activity.js": 1,
    "screens/budgets.js": 38,
    "screens/dashboard.js": 3,
    "screens/gift-dialogs.js": 12,
    "screens/gifts.js": 2,
    "screens/giving.js": 9,
    "screens/import.js": 19,
    "screens/linked.js": 13,
    "screens/portfolio.js": 4,
    "screens/portfolios.js": 2,
    "screens/positions.js": 8,
    "screens/profile.js": 9,
    "screens/projections.js": 21,
    "screens/settings.js": 23,
    "screens/signin.js": 2,
    "screens/signup-confirm.js": 2,
    "screens/taxes.js": 10,
    "screens/transaction-dialog.js": 5,
    "screens/users.js": 8,
    "screens/watchlist.js": 2,
    "screens/welcome.js": 2,
}


def _counts() -> dict[str, int]:
    out = {}
    for d in ("screens", "components"):
        for f in sorted((UI / d).rglob("*.js")):
            n = len(JOINED.findall(COMMENT.sub("", f.read_text())))
            if n:
                out[f.relative_to(UI).as_posix()] = n
    return out


def test_no_screen_builds_more_sentences_than_it_is_listed_with():
    over = {
        rel: (n, SENTENCES.get(rel, 0)) for rel, n in _counts().items() if n > SENTENCES.get(rel, 0)
    }
    assert not over, f"sentences built at a call site (found, listed): {over}"


def test_each_listed_file_still_builds_as_many():
    """A file that builds fewer is listed with fewer, so one moved to the table stays moved."""
    found = _counts()
    under = {rel: (found.get(rel, 0), n) for rel, n in SENTENCES.items() if found.get(rel, 0) < n}
    assert not under, f"fewer than listed: lower SENTENCES (found, listed): {under}"


def test_words_joined_to_a_value_are_told_from_a_label_and_a_value():
    for built in (
        "`${o.account}: counted with ${o.person}'s RMDs`",
        "`${name} is active on ${x}`",
        "`Make ${p.name} active instead`",
    ):
        assert JOINED.search(built), built
    for kept in ("`Fees: ${x}% a`", "html`<b>${x}</b>`", "`${a} · ${b}`", "msg.text('x', { a })"):
        assert not JOINED.search(kept), kept
