"""A screen builds no sentences of its own (requirements S17.3.11): words around a value a person
reads come from the message table, made by its formatter from a code and values (`text`,
`shown`), so a screen never joins letters around an interpolation
(`${o.account}: counted with ${o.person}'s RMDs`). Held as `test_ui_fetch` holds `fetch(`."""

import re

from moolakata import paths

UI = paths.UI

# Words joined to an interpolation: two words then `${`, or `}` (or `}'s`) then two words. The
# code around an interpolation is not words: `} else if (`, and an element's attributes after
# one (`<${Amt} v=${x} signed cents=${false} />`).
JOINED = re.compile(
    r"[A-Za-z]+ [a-z]+ \$\{|\}(?:'s)? (?!(?:else|catch|finally|while)\b)[a-z]+ [a-z]+\b(?!=)"
)
COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)

# The files that build sentences still, each with how many, while the sweep moves them.
SENTENCES: dict[str, int] = {
    "screens/account-documents.js": 1,
    "screens/account-holdings.js": 2,
    "screens/account-reconcile.js": 11,
    "screens/account-settings.js": 1,
    "screens/account-sharing.js": 2,
    "screens/account-transactions.js": 1,
    "screens/account.js": 2,
    "screens/budgets.js": 35,
    "screens/dashboard.js": 2,
    "screens/gift-dialogs.js": 10,
    "screens/gifts.js": 2,
    "screens/giving.js": 9,
    "screens/import.js": 15,
    "screens/linked.js": 13,
    "screens/portfolio.js": 2,
    "screens/positions.js": 4,
    "screens/profile.js": 9,
    "screens/projections.js": 21,
    "screens/settings.js": 23,
    "screens/signin.js": 2,
    "screens/signup-confirm.js": 2,
    "screens/taxes.js": 9,
    "screens/transaction-dialog.js": 5,
    "screens/users.js": 6,
    "screens/watchlist.js": 2,
    "screens/welcome.js": 2,
    "components/categories.js": 4,
    "components/connections.js": 3,
    "components/connector.js": 4,
    "components/courier-credential.js": 3,
    "components/courier.js": 6,
    "components/document-picker.js": 5,
    "components/document.js": 3,
    "components/draft-form.js": 3,
    "components/edu.js": 5,
    "components/holding-dialog.js": 3,
    "components/holdings-grid.js": 2,
    "components/items.js": 3,
    "components/links.js": 35,
    "components/loan.js": 6,
    "components/rules.js": 5,
    "components/share.js": 3,
    "components/storage.js": 5,
    "components/strategies.js": 7,
    "components/tags-tab.js": 5,
    "components/taxpanels.js": 13,
    "components/tour.js": 6,
    "components/txtable.js": 3,
    "components/wallet.js": 3,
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
    found = _counts()
    under = {rel: (found.get(rel, 0), n) for rel, n in SENTENCES.items() if found.get(rel, 0) < n}
    assert not under, f"fewer than listed: lower SENTENCES (found, listed): {under}"


def test_words_joined_to_a_value_are_told_from_a_label_and_a_value():
    for built in (
        "`${o.account}: counted with ${o.person}'s RMDs`",
        "`${name} is active on ${x}`",
        "`Make ${p.name} active instead`",
        "`${n} items shared with you`",
    ):
        assert JOINED.search(built), built
    for kept in (
        "`Fees: ${x}% a`",
        "html`<b>${x}</b>`",
        "`${a} · ${b}`",
        "msg.text('x', { a })",
        "} else if (r.removed) {",
        "<${Amt} v=${x} signed cents=${false} />",
        "<${Avatar} sm name=${a.name} />",
    ):
        assert not JOINED.search(kept), kept
