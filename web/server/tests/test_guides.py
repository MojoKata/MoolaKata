"""The guides' acronyms (requirements S12.7.7): each one a guide uses is explained in
guides/terms.md, in a sentence or two with its official document where there is one. The IRS
forms they name (S12.7.8) are explained the same way in guides/forms.md, each with its page on
irs.gov. The hand-written mockup carries the same terms and forms."""

import re

from moolakata import paths

GUIDES = paths.ROOT / "web" / "ui" / "guides"
MOCKUP = paths.ROOT / "docs" / "mockups" / "MoolaKata-mock.html"

# Capitals in the guides that aren't acronyms to explain.
PLAIN = {
    # words everyone knows
    *("AI", "GB", "ID", "JPEG", "MB", "PDF", "PM", "PNG", "QR", "URL", "US"),
    # tickers and a bank in the examples
    *("ABC", "AMZN", "BND", "MSFT", "SPY", "UMB", "VT", "VTSAX", "XYZ"),
    # a firm's name, which stands for nothing (ARK Invest, a bitcoin model's source)
    "ARK",
}
# Not guides: the lists the guides draw on.
LISTS = ("terms.md", "forms.md")


def entries(name: str, key: str, shape: str) -> dict[str, tuple[str, ...]]:
    """Each entry's title and explanation, and its document's name and address if it has one."""
    out = {}
    for part in re.split(r"^## ", (GUIDES / name).read_text(), flags=re.M)[1:]:
        head, *body = part.strip().split("\n")
        m = re.fullmatch(rf"({key}): (.+)", head)
        assert m, f"{name}: '## {head}' is not '{shape}'"
        link = re.fullmatch(r"\[([^\]]+)\]\((\S+)\)", body[-1])
        if link:
            body.pop()
        out[m[1]] = (m[2], " ".join(" ".join(body).split()), *(link.groups() if link else ()))
    return out


def glossary() -> dict[str, tuple[str, ...]]:
    return entries("terms.md", r"[A-Z][A-Z0-9]*", "ACRONYM: What it stands for")


def forms() -> dict[str, tuple[str, ...]]:
    return entries("forms.md", r"(?:Form|Schedule) [0-9A-Z-]+", "Form 8949: Its title")


def says_what_it_is(name: str, title: str, text: str) -> None:
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text)
    assert text and len(sentences) <= 2, f"{name}: {len(sentences)} sentences"
    assert title[0].isupper() and not title.endswith("."), f"{name}: '{title}' is a name"
    assert "](" not in text, f"{name}: a link goes on its own last line, the document's"


def guides() -> dict[str, str]:
    """Each guide's prose: no code blocks, code, link addresses or heading ids."""
    out = {}
    for path in sorted(GUIDES.glob("*.md")):
        if path.name not in LISTS:
            text = re.sub(r"^```.*?^```", "", path.read_text(), flags=re.M | re.S)
            out[path.stem] = re.sub(r"`[^`]*`|\]\([^)]*\)|\{#[^}]*\}", "", text)
    return out


def test_every_acronym_in_a_guide_is_explained():
    terms = glossary()
    named = "|".join(re.escape(f.removeprefix("Form ")) for f in forms())
    missing = {}
    for stem, text in guides().items():
        text = re.sub(rf"(?<![\w-])({named})(?![\w-])", "", text)
        for word in re.findall(r"\b([A-Z][A-Z0-9]{1,5}?)s?\b", text):
            if word not in terms and word not in PLAIN:
                missing.setdefault(word, stem)
    assert missing == {}, f"acronyms terms.md does not explain (first guide using each): {missing}"


def test_each_term_says_what_it_stands_for_in_a_sentence_or_two():
    terms = glossary()
    assert list(terms) == sorted(terms), "terms.md is kept in alphabetical order"
    for term, (title, text, *source) in terms.items():
        says_what_it_is(term, title, text)
        assert term not in PLAIN, f"{term} is both a term and plain"
        if source:
            assert source[1].startswith("https://"), f"{term}: {source[1]} is not https"


def test_the_hand_written_mockup_carries_the_same_terms():
    page = MOCKUP.read_text()
    block = page[page.index("const TERMS = {\n") : page.index("\n};\nconst TERM_RE")]
    mock = {
        m[1]: tuple(g.replace("’", "'") for g in m.groups()[1:] if g is not None)
        for m in re.finditer(
            r"^  ([A-Z][A-Z0-9]*): \['(.*?)', '(.*?)'(?:, '(.*?)', '(.*?)')?\],$", block, re.M
        )
    }
    assert mock == glossary()


def test_every_form_a_guide_names_is_explained_with_its_page():
    listed = forms()
    assert list(listed) == sorted(listed), "forms.md is kept in alphabetical order"
    for name, (title, text, *source) in listed.items():
        says_what_it_is(name, title, text)
        assert source, f"{name}: its last line is the link to its page on irs.gov"
        assert source[1].startswith("https://www.irs.gov/forms-pubs/about-"), f"{name}: {source}"
    # "Form 8949", "Schedule D", and "1099-DIV" or "W-2" alone
    named = (
        r"\bForm (?:\d{3,4}(?:-[A-Z]+)?|W-\d)\b|\bSchedule [A-Z]\b"
        r"|(?<![\w-])(?:\d{4}-[A-Z]+|W-\d)\b"
    )
    missing = {}
    for stem, text in guides().items():
        for name in re.findall(named, text):
            if not name.startswith(("Form ", "Schedule ")):
                name = "Form " + name
            if name not in listed:
                missing.setdefault(name, stem)
    assert missing == {}, f"forms forms.md does not list (first guide naming each): {missing}"


def test_the_hand_written_mockup_carries_the_same_forms():
    page = MOCKUP.read_text()
    start = page.index("const FORMS = {\n")
    block = page[start : page.index("\n};\n", start)]
    mock = {
        m[1]: tuple(g.replace("’", "'") for g in m.groups()[1:])
        for m in re.finditer(r"^  '([^']+)': \['(.*?)', '(.*?)', '(.*?)', '(.*?)'\],$", block, re.M)
    }
    assert mock == forms()


def test_the_guides_say_what_the_screens_and_sections_do():
    """S6.2: education is one of a projection's three goals; S8.1: from 2025 a digital
    asset's sale goes in G to L, never C or F."""
    prose = guides()
    intro = " ".join(prose["projections"].split("\n\n")[1].split())
    assert all(g in intro for g in ("**retirement**", "**education**", "**savings target**"))
    assert "come with 529" not in prose["projections"]
    gains = " ".join(prose["taxes-gains"].split())
    assert "as for crypto" not in gains and "G–I short term and J–L long term" in gains


LOANS = ("loan", "mortgage", "heloc", "auto-loan", "personal-loan", "student-loan")


def test_the_wallet_and_loan_guides_say_the_rules_the_ledger_applies():
    """S1.6.2.6: a send's network fee is a sale of its own, never part of the transfer out;
    S1.6.2.7: marked off the chain once two reads in a row miss it, and one kept stays kept;
    S1.6.1.2: a gap limit of 1 to 200; S1.9.3: a payment's candidates are bank transactions
    not yet a transfer and not filed under another category."""
    prose = guides()
    wallet = " ".join(prose["account-crypto-wallet"].split())
    assert "its network fee included" not in wallet
    assert "its network fee as a sale of its own" in wallet
    assert "two reads in a row miss it" in wallet and "stays kept" in wallet
    assert "from 1 to 200" in wallet and "1,000" not in wallet
    for name in LOANS:
        text = " ".join(prose[f"account-{name}"].split())
        assert "are not a transfer yet or filed under another category" in text, name
    mock = " ".join(MOCKUP.read_text().split())
    assert "are not a transfer yet or filed under another category" in mock
    assert "once two reads in a row miss it" in mock
    assert "'spin', '1-1000'" not in mock


def sections(name: str) -> dict[str, str]:
    """A guide's headings, each with its text on one line."""
    parts = re.split(r"^## (.+)$", (GUIDES / f"{name}.md").read_text(), flags=re.M)
    return {h.strip(): " ".join(t.split()) for h, t in zip(parts[1::2], parts[2::2], strict=True)}


def test_the_settings_guides_name_the_rows_and_links_the_screens_have():
    """S16.13: Key Storage has no *Unlocked* row; its *Recovery phrase* row says when the
    phrase was last confirmed and how. S16.2: a kept email's link works an hour for a
    reset, a week for an invitation and a day for the rest. The mockup follows."""
    keys = sections("settings-keys")
    assert "Unlocked" not in keys
    assert "last confirmed and how" in keys["Recovery phrase"]
    assert "`moolakata keys unlock`" in keys["Recovery phrase"]
    written = " ".join((GUIDES / "dialog-kept-email.md").read_text().split())
    assert "an hour for a password reset, a week for an invitation, a day for the rest" in written
    mock = MOCKUP.read_text()
    assert 'id="h-unlocked"' not in mock and '"grow dim">Unlocked<' not in mock
    assert "when the phrase was last confirmed and how" in mock


# Each kind of alert the alerts task raises, and the words the Alerts guide says it in.
ALERT_WORDS = {
    "source-failing": (
        "a price source, the bitcoin explorer or node, email, or a linked server failing",
        "their wallets' explorer or node failing",
    ),
    "link-refusing": ("a linked server whose data is refused",),
    "link-refused": ("one that refuses what this server sent",),
    "link-broken": ("one marked broken",),
    "link-certificate": ("one whose certificate changed",),
    "link-key-waiting": ("a first share waiting for its access key",),
    "link-worker-large": ("a linked copy whose worker's folder passes 2 GB",),
    "release-unused": ("a release in Settings › Linked Servers that no linked copy is drawn by",),
    "node-certificate": ("the bitcoin node showing a certificate other than the one trusted",),
    "connector-locked": ("the connector locked",),
    "connector-silent": ("not heard from for 15 minutes",),
    "connector-moved": ("reporting from a new address",),
    "connector-version": ("running another release than this server's",),
    "connection-failing": ("a Connection needing a sign-in or failing",),
    "courier-locked": ("Courier locked, its store not opening with its key",),
    "courier-silent": ("Courier not heard from for 15 minutes",),
    "courier-cap": ("Courier reaching its daily send cap of 200 emails",),
    "courier-version": ("Courier running another release than this server's",),
    "backup-failed": ("a failed backup",),
    "phrase-check": ("the yearly check of the master key's recovery phrase",),
    "key-rotation": ("its rotation once due",),
    "break-glass": ("a break-glass code asked for on the host",),
    "reader-sandbox": ("the document reader running without its file sandbox",),
    "statement-overdue": ("the next statement or import overdue",),
    "reconcile-mismatch": ("a balance that has disagreed with the institution's for a week",),
    "off-chain": ("a wallet transaction the chain has dropped",),
    "option-expired": ("an option past its expiry that was not settled",),
    "statement-value-old": ("a holding still valued from an older statement",),
    "import-left-out": ("a loan's rows an import left out",),
    "share-asked": ("a request to share a private person they made",),
    "occasion": ("an occasion within its lead time",),
    "option-expiring": ("an option expiring within a week",),
    "pledge-due": ("a pledge due",),
    "projection-behind": ("an active projection falling behind",),
    "cash-short": ("the budget's cash running short before payday",),
}


def test_the_alerts_guides_name_every_cause_the_alerts_task_raises():
    """S12.11.1: the Alerts guide says what raises an alert, for admins, an account's owner
    and everyone, every kind the task raises; Settings › Alerts' threshold delays the
    explorer or node and linked servers as well as prices and email; the Dashboard's
    *Investments* sums brokerage, retirement, 529 and crypto accounts. The mockup follows."""
    code = (paths.ROOT / "web/server/src/moolakata/alerts.py").read_text()
    assert set(re.findall(r'kind="([a-z-]+)"', code)) == set(ALERT_WORDS)
    alerts = sections("alerts")["Open"]
    for kind, words in ALERT_WORDS.items():
        assert all(w in alerts for w in words), kind
    threshold = sections("settings-alerts")["Alert when a source has failed for {#alert-source}"]
    assert "the bitcoin explorer or node, email, or a linked server" in threshold
    investments = sections("dashboard")["Investments"]
    assert "Brokerage, retirement, 529 and crypto accounts" in investments
    mock = " ".join(MOCKUP.read_text().split())
    assert "a sync source failing" not in mock
    assert "the budget’s cash running short before payday" in mock
    assert "Brokerage, retirement, 529 and crypto accounts" in mock


def test_the_reconcile_guides_say_the_rules_s1_11_sets():
    """S1.11.3 names the first parting row; S1.11.5: a duplicate is also two rows a file gave
    one id; S1.3.3.8.1: half a percent or $1, whichever is more; S1.11.7.1: the full
    defaults; a card's import flips purchases only when its mapping says so."""
    rec = sections("account-reconcile")
    assert "named by its date, payee and amount" in rec["Mismatch"]
    assert "or two rows the file gave the same id" in rec["Possible duplicate"]
    assert "half a percent or $1, whichever is more" in rec["Statement Values {#value-checks}"]
    expected = sections("account-settings")["Statements expected {#statements-expected}"]
    for words in ("crypto exchanges", "donor-advised funds", "`cash`", "watched wallets",
                  "physical assets"):  # fmt: skip
        assert words in expected, words
    card = " ".join((GUIDES / "account-credit-card.md").read_text().replace("\n> ", " ").split())
    assert "flips them when its mapping says **Spending is positive**" in card
    mock = " ".join(MOCKUP.read_text().split())
    assert "within half a percent counts" not in mock
    assert "quarterly for 401(k)s, 403(b)s, 457(b)s, 529s and donor-advised funds" in mock


def test_the_budget_guides_say_what_takes_from_to_budget_and_what_compare_shows():
    """S7.13.4: money leaving the budget's accounts takes from To Budget, as do a left-out
    purchase and an overspent line taken from next month's; S7.12.3: Compare's totals, To
    Budget, reserves by balance and the lines where the two part."""
    to_budget = sections("budgets-month")["To Budget {#to-budget}"]
    assert "only assigning money takes from it" not in to_budget
    for words in ("money leaving the budget's accounts", "a purchase left out of the budget",
                  "take from next month's To Budget"):  # fmt: skip
        assert words in to_budget, words
    compare = " ".join((GUIDES / "budgets-compare.md").read_text().split("## ")[0].split())
    assert "with the totals and, for an envelope budget, its To Budget" in compare
    assert "A reserve's Left is its balance" in compare and "**differs**" in compare
    mock = " ".join(MOCKUP.read_text().split())
    assert "a reserve’s balance as its Left, the totals" in mock


def test_the_tax_guides_say_what_is_carried_and_how_a_payment_is_matched():
    """S8.14.3: only the filers change what a book counts; S8.17: last year's result and
    the carryover applied to the Summary's net; S8.15.5: a payment's transaction."""
    summary = sections("taxes-summary")
    assert "Only the book's filers change what it counts" in summary["Accounts Counted"]
    last = summary["From Last Year"]
    assert "each filing's result (the refund or the amount owed)" in last
    assert "applied to the Summary's net capital gain or loss" in last
    assert (
        "**Paid in**, the transaction that paid it"
        in sections("dialog-filing")["Estimated Payments"]
    )
    mock = " ".join(MOCKUP.read_text().split())
    assert "<b>Paid in</b>, the transaction that paid it" in mock
    assert "with each filing’s result: the refund or the amount owed" in mock
