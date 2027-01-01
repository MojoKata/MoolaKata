"""The app's words (requirements R3.12, R3.13, S12.7.4): buttons, headers, titles, tabs, the
navigation and menus in Title Case; no fixed words left on the screen to explain, which the
guide holds; and a guide's heading reading as what it names. Read from the browser app's
source by `uitext`; the browser suite checks the same headings against what a screen draws
(devapp's guide check)."""

import re

import pytest
import uitext

from moolakata import paths


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("New account", "New Account"),  # every word capitalized
        ("Record a payment", "Record a Payment"),  # an article lowercase
        ("Keys and addresses", "Keys and Addresses"),  # a conjunction
        ("Returns by period", "Returns by Period"),  # a preposition
        ("Accept as an adjustment…", "Accept as an Adjustment…"),  # as; an ellipsis kept
        ("Attached to", "Attached To"),  # last word capitalized, a preposition too
        ("The plan", "The Plan"),  # first word capitalized, an article too
        ("Sign in", "Sign In"),  # a particle
        ("Tick off against a statement", "Tick Off against a Statement"),  # mid-text particle
        ("Balance: the schedule against your plan", "Balance: The Schedule against Your Plan"),
        ("Projected value · today", "Projected Value · Today"),  # after a dot
        ("Two-step sign-in", "Two-Step Sign-In"),  # each part of a hyphenated word
        ("Re-encrypt now", "Re-encrypt Now"),  # but after a prefix
        ("Year-to-date return", "Year-to-Date Return"),  # minor parts stay lowercase
        ("Expected return %", "Expected Return %"),  # a sign is no word
        ("Email (SMTP)", "Email (SMTP)"),  # acronyms as written
        ("Schwab was updated", "Schwab Was Updated"),  # a name as written
        ("Capital gains (8949)", "Capital Gains (8949)"),  # a number as written
        ("Fine oz", "Fine oz"),  # a unit as written
        ("Save your changes?", "Save Your Changes?"),  # a question's mark kept
        ("Type today's balance", "Type Today's Balance"),  # an apostrophe inside a word
        ("Backup Now", "Backup Now"),  # already right: unchanged
    ],
)
def test_title_case(text, want):
    assert uitext.title_case([text]) == [want]


@pytest.mark.parametrize(
    ("frags", "want"),
    [
        # A value is a word: what stands next to it isn't the text's first or last.
        (["Shared from here with ", None], ["Shared from Here with ", None]),
        ([None, "'s key"], [None, "'s Key"]),
        (["Prune ", None, " files"], ["Prune ", None, " Files"]),
        ([None, ": what happened?"], [None, ": What Happened?"]),
        (["Make “", None, "” active?"], ["Make “", None, "” Active?"]),
    ],
)
def test_title_case_around_values(frags, want):
    assert uitext.title_case(frags) == want


def test_wrong_words_names_each_word_and_its_fix():
    assert uitext.wrong_words(["Record a payment"]) == ["payment→Payment"]
    assert uitext.wrong_words(["Record a Payment"]) == []


def test_the_texts_read_cover_each_place_title_case_goes():
    src = """
        const TABS = [['a', 'Cash flow'], ['b', 'Holdings']];
        const SECTIONS = [['general', 'Key storage']];
        export const NAV = [{ href: '/', label: 'Linked servers' }];
        openMenu(e, [{ label: 'Sign out', onSelect }]);
        useTitle('Not found', [['Users and Groups', '/ui/users']]);
        confirmAction({ title: 'Delete this gift?' });
        html`<h3>Saved plans <span class="dim">a note</span></h3>
          <button class="btn"><${Icon} name="plus" /> New budget</button>
          <button class="link-btn">min</button><button aria-pressed="true">Chart</button>
          <a class="btn sm" href="/ui/rules/new">Add rule</a>
          <a href="/ui/">Back to the dashboard</a>
          <button class="linklike" aria-label="Yes, pair them as one transfer">Yes</button>
          <th>Cost basis</th><div class="label">Net worth</div>
          <${Action} why=${w}>Make active</${Action}>
          <${DraftDialog} title="New rule" label="Add the rule" />
          <${Dialog} title=${`Prune ${n} files`} />`;
    """
    got = {
        (what, "".join(f or "${…}" for f in frags).strip()) for _, what, frags in uitext.texts(src)
    }
    assert got == {
        ("tab", "Cash flow"),
        ("tab", "Holdings"),
        ("settings section", "Key storage"),
        ("nav", "Linked servers"),
        ("menu item", "Sign out"),
        ("page title", "Not found"),
        ("page title", "Users and Groups"),
        ("dialog title", "Delete this gift?"),
        ("h3", "Saved plans"),  # its sub-caption is no part of it
        ("button", "New budget"),  # the icon draws no word
        ("button link", "Add rule"),  # a link drawn as a button reads as a button
        ("link", "Back to the dashboard"),
        ("link", "Yes"),  # a button drawn as a link reads as a link
        ("th", "Cost basis"),
        ("card label", "Net worth"),
        ("Action", "Make active"),
        ("dialog title", "New rule"),
        ("save button", "Add the rule"),
        ("dialog title", "Prune ${…} files"),
    }, got


def test_buttons_headers_titles_and_tabs_are_in_title_case():
    wrong = []
    for name, src in uitext.sources():
        for line, what, frags in uitext.texts(src):
            if what != "link" and (bad := uitext.wrong_words(frags)):
                wrong.append(f"{name}:{line} [{what}] {', '.join(bad)}")
    assert not wrong, "not in Title Case (R3.13):\n" + "\n".join(wrong)


# Names a link's sentence case keeps capitalized, beside the navigation's (a screen's name):
# a screen it doesn't list, and a broker's name.
NAMES = {"Profile", "Schwab"}


def names() -> set[str]:
    """The names sentence case writes as they are: NAMES and each screen the navigation lists."""
    out = set(NAMES)
    for _, src in uitext.sources():
        for _, what, frags in uitext.listed_texts(src):
            if what == "nav":
                out |= set(re.findall(r"[A-Z][a-z]+", "".join(f for f in frags if f)))
    return out


@pytest.mark.parametrize(
    ("frags", "want"),
    [
        (["Back to the Dashboard"], ["Back to the dashboard"]),  # a word past the first
        (["Change It in Projections"], ["Change it in Projections"]),  # a screen's name kept
        (["documents"], ["documents"]),  # inside a sentence: its first word as it is
        (["Open Schwab's Sign-In at ", None], ["Open Schwab's sign-in at ", None]),
        (["Find the OCC's Memo for ", None], ["Find the OCC's memo for ", None]),  # an acronym
        (["Ignored · Stop Ignoring"], ["Ignored · Stop ignoring"]),  # first after a dot
        (["Yes"], ["Yes"]),
    ],
)
def test_sentence_case(frags, want):
    assert uitext.sentence_case(frags, {"Projections", "Schwab"}) == want


def test_links_are_in_sentence_case():
    """What looks like a link (a link, a button drawn as one) is in sentence case (R3.13)."""
    known = names()
    wrong = []
    for name, src in uitext.sources():
        for line, what, frags in uitext.texts(src):
            want = uitext.sentence_case(frags, known)
            if what == "link" and (bad := uitext.wrong_words(frags, want)):
                wrong.append(f"{name}:{line} {', '.join(bad)}")
    assert not wrong, "a link not in sentence case (R3.13):\n" + "\n".join(wrong)


# What looks like a button (R3.13): a button, a link drawn as one, a dialog's Save. A menu's
# items and plain links are freer, and a screen reader's name (aria-label) isn't read.
BUTTONS = {"button", "Action", "SaveButton", "save button", "button link"}
ARTICLE = re.compile(r"(?i)\b(?:a|an|the)\b")


def buttons_with_an_article(src: str):
    """Each button whose words hold an article (Attach a Document…, Copy the Code): (line,
    words), each value in them as `…`."""
    for line, what, frags in uitext.texts(src):
        words = re.sub(r"\s+", " ", "".join("…" if f is None else f for f in frags)).strip()
        if what in BUTTONS and ARTICLE.search(words):
            yield line, words


def test_a_button_with_an_article_is_found():
    src = """html`<button class="btn"><${Icon} name="plus" /> Record a Payment</button>
      <${Action} why=${w}>Add an
        Item</${Action}>
      <${DraftDialog} title="New Rule" label="Add the rule" />
      <a class="btn sm" href="/ui/taxes/filings">Get an Amended Return</a>
      <button class="btn">Show the ${kind}</button>
      <button class="btn">Add Payment</button><button class="btn">Record</button>
      <button class="btn">${n} Attachments</button><button class="btn">Area</button>
      <a href="/ui/">Back to the dashboard</a><button class="linklike">Keep a copy</button>
      <h3>Add a Lot</h3>`;
      openMenu(e, [{ label: 'Add a person…', onSelect }]);"""
    assert [w for _, w in buttons_with_an_article(src)] == [
        "Record a Payment",
        "Add an Item",
        "Add the rule",
        "Get an Amended Return",
        "Show the …",
    ]


def test_a_button_reads_as_a_command_with_no_article():
    """A button presents an action: it reads as a verb, or a verb and its noun, with no
    article (R3.13): Attach…, Add Donation, Send Test Email; never Attach a Document…
    or Record a Payment."""
    found = [
        f"{name}:{line} {words!r}"
        for name, src in uitext.sources()
        for line, words in buttons_with_an_article(src)
    ]
    assert not found, "a button whose words hold an article:\n" + "\n".join(found)


def test_a_call_naming_a_table_code_is_read_as_the_tables_words():
    """A screen's words around a value are the table's (S17.3.11): read where the call is, each
    value `…` and each case of a select read in turn, so the rules here still see them."""
    src = """html`<p class="small dim">${msg.text('note.draft-unsaved-in', { where })}</p>
      <p class="small dim">${msg.text('state.wallet-watched', { watched, state })}</p>`"""
    assert [w for _, w in uitext.secondary_lines(src)] == [
        "What you changed in … is not saved. Save it, or discard it and go on.",
        "… addresses watched, … used: waiting for Courier",
        "… addresses watched, … used: not checked yet",
    ]
    heading = "html`<h3>${msg.text('label.lots-of', { symbol })}</h3>`"
    assert [f for _, _, f in uitext.texts(heading)] == [["Lots of ", None]]


def test_a_fixed_hint_is_found():
    src = """html`<${Field} label="A" hint="Fixed words." />
      <${Field} label="B" hint=${'Fixed too.'} />
      <${Field} label="C" hint=${`Kept until ${date}.`} />
      <${Field} label="D" hint=${big ? 'Needed at $250.' : null} />`"""
    assert [w for _, w in uitext.fixed_hints(src)] == ["Fixed words.", "Fixed too."]


def test_no_field_hint_is_fixed_words():
    """A hint is a live value or a warning while it applies, never fixed words (R3.12): those
    go to the field's heading in the guide; a blank's meaning is the placeholder."""
    found = [
        f"{name}:{line} {words!r}"
        for name, src in uitext.sources()
        for line, words in uitext.fixed_hints(src)
    ]
    assert not found, "fixed hints (to the guide, or the placeholder):\n" + "\n".join(found)


def test_a_fixed_paragraph_is_found():
    src = """html`<p class="small dim">What this dialog is for, in a sentence.</p>
      <p class="small dim">Kept until ${date} by the retention.</p>
      <${Empty}>No saved plans yet, so far</${Empty}>
      <${Attention}>No backup is made first here.</${Attention}>
      <label>I have saved the twelve words</label>
      <div class="label">Net capital gain or loss</div>
      <span class="dim">Short</span>
      <div class="delta"><${Amt} v=${a} /> today · <${Amt} v=${b} /> this month</div>`"""
    assert [w for _, w in uitext.fixed_paragraphs(src)] == [
        "What this dialog is for, in a sentence."
    ]


# What S12.19.7 leaves as it is: the answer to an action just taken, beside what took it, and a
# tour's steps. Each by its file and its words' start, so a new one is a choice made here.
ANSWERS = {
    ("kit/dialog.js", "What you changed in this dialog"),  # Save Your Changes?, on leaving
    ("components/draft-form.js", "This needs your password again"),  # a save refused for it
    ("components/reauth.js", "This needs your password"),  # an action refused for it
    ("components/share.js", "Shared at Read when you save"),  # Share These Accounts Too, pressed
    ("screens/signin.js", "If that is a disabled account here"),  # a request to be made active
    ("components/tour.js", "The category is gone"),  # a tour's step (S12.17)
}


def test_no_paragraph_is_fixed_words():
    """What a dialog, a card or a section is for is in its guide, not on the screen (R3.12);
    the page's state draws with its own components (S12.19)."""
    found = [
        f"{name}:{line} {words[:90]!r}"
        for name, src in uitext.sources()
        for line, words in uitext.fixed_paragraphs(src)
        if not any(n == name and words.startswith(w) for n, w in ANSWERS)
    ]
    assert not found, "fixed paragraphs (to the guide, or a state):\n" + "\n".join(found)


def test_a_paragraph_around_a_value_is_found():
    src = """html`<p class="small">Use it with the endpoint <code>${url}</code>, as a bearer.</p>
      <p class="small dim">MCP: <code>${url}</code></p>
      <span class="small dim">${n} payments</span>
      <div class="list-item"><span class="grow dim">Encrypted under it</span>${a} and more</div>
      <${Attention}>Nothing is backed up first for ${name}, so it is lost.</${Attention}>
      <div class="label">The value of the house today, at ${when}</div>`"""
    assert [w for _, w in uitext.mixed_paragraphs(src)] == [
        "Use it with the endpoint … , as a bearer."
    ]


# Fixed words around a value that stay (S12.19.7, R3.12): the answer to an action just taken, a
# question, a security prompt carrying a value to compare, a warning of a consequence beside its
# action, a result the screen works out, a state line, a tour's step. Each by its file and words
# in it, so a new one is a choice made here.
AROUND_VALUES = {
    ("components/draft-form.js", "is not saved. Save it, or discard"),  # Save Your Changes?
    ("components/edu.js", "five-year election"),  # a year's figure worked out from an election
    ("components/links.js", "Its certificate changed to"),  # a security prompt: its fingerprint
    ("components/loan.js", "already holds this payment"),  # the save's consequence: paired
    ("components/document.js", "Also kept with"),  # a state: what else holds it, unseen
    ("components/share.js", "left out of the portfolio's figures"),  # a share's consequence
    ("components/taxpanels.js", "at the end of last year ÷"),  # an RMD worked out
    ("components/taxpanels.js", "Last year's total tax:"),  # figures worked out, each labeled
    ("components/tour.js", "uses you can see"),  # a tour's step (S12.17)
    ("components/tour.js", "more you cannot see"),  # a tour's step
    ("components/tour.js", "Nothing uses it:"),  # a tour's step
    ("components/tour.js", "Nothing you can see uses"),  # a tour's step
    (
        "screens/account.js",
        "Pair them as one transfer?",
    ),  # a question, its answers Yes and No (S12.19.4)
    ("screens/budgets.js", "paid for a reserve"),  # the money to move, worked out
    ("screens/import.js", "read from its text layer"),  # a statement's state: how it was read
    ("screens/import.js", "do not add up to the summary's"),  # a check worked out, before Save
    ("screens/gift-dialogs.js", "Is this the same person?"),  # a question, Yes and No
    ("screens/linked.js", "as of their last sync"),  # a count's state
    ("screens/linked.js", "by a newer release"),  # a state: items this one cannot show
    ("screens/projections.js", "when school starts in"),  # an education answer worked out
    ("screens/projections.js", "Taxes on withdrawals and RMDs"),  # a result worked out (S6.5.5)
    ("screens/settings.js", "Do you have the recovery phrase?"),  # a question, Yes and No
    ("screens/signin.js", "has an account here"),  # the answer to Send
    ("screens/signin.js", "can ask for an account"),  # the answer to Request Account
    ("screens/taxes.js", "past a qualifying child's age"),  # who a copy left out, and why
    ("screens/users.js", "This turns off two-step sign-in"),  # Turn It Off's consequence
}


def test_no_paragraph_explains_around_a_value():
    """A value keeps a short label on the screen (Label: value); the words that explain it are
    in the guide (R3.12)."""
    found = [
        f"{name}:{line} {words[:90]!r}"
        for name, src in uitext.sources()
        for line, words in uitext.mixed_paragraphs(src)
        if not any(n == name and w in words for n, w in AROUND_VALUES)
    ]
    assert not found, "explanations around a value (to the guide):\n" + "\n".join(found)


def test_a_secondary_line_is_found():
    src = """html`<p class="small dim">What this dialog is for, in a sentence here.</p>
      <p class="small dim">Kept until ${date} by the retention rule of its category.</p>
      <span class="dim">${n} items</span>
      <p class="small dim">${on ? 'Counted when it is funded, its grants not again.' : 'Short'}</p>
      <p class="small dim">${WHY}</p>
      <p class="small dim">${due ? `Due on ${when}, and paid from the joint account.` : ''}</p>
      <${Empty}>No saved plans yet, so far, in this book</${Empty}>
      <div class="notice"><span class="small">Nothing is backed up first for this one.</span></div>
      <${Dialog} title="A" note="It works once, for twenty-four hours." />
      <${Field} label="B" hint=${big ? 'A written acknowledgment is needed for it.' : null} />`;
const WHY = 'Its latest valuation is over a year old now.';"""
    assert [w for _, w in uitext.secondary_lines(src)] == [
        "What this dialog is for, in a sentence here.",
        "Kept until … by the retention rule of its category.",
        "Counted when it is funded, its grants not again.",
        "Its latest valuation is over a year old now.",
        "Due on …, and paid from the joint account.",
        "It works once, for twenty-four hours.",
        "A written acknowledgment is needed for it.",
    ]


# The secondary lines (a form's, a card's, a dialog's or a row's small or dim line, a dialog's
# note, a field's hint) whose fixed words stay (R3.12): each a label, a value, the page's state
# or a warning while it applies, by its file and its words' start, with why. Those ANSWERS and
# AROUND_VALUES keep are kept here too.
KEPT = {
    ("components/categories.js", "No budget you can see"): "the merge's consequence: none",
    ("components/items.js", "… fine oz × spot"): "a value worked out, or why it is not yet",
    ("components/loan.js", "… · on or after the start"): "a row's state: it fits the start now",
    ("components/loan.js", "can be dropped on request"): "PMI's state, with its date",
    ("components/document.js", "Read from the PDF's text layer"): "how this document was read",
    ("components/storage.js", "Under 7 years"): "a warning while the years are under 7",
    ("components/taxpanels.js", "… 's Form 8606 basis"): "values, each labeled",
    ("components/tokens.js", "It is shown once"): "a warning: closing loses the token",
    ("components/txtable.js", "transfer · an account"): "where it is paired: unseen",
    ("components/wallet.js", "… addresses watched"): "counts, and when they were checked",
    (
        "screens/account-reconcile.js",
        "The file's running balance",
    ): "a mismatch's state, where it starts",
    (
        "screens/account-reconcile.js",
        "Up to …; no earlier balance",
    ): "an anchor's state: none before it",
    ("screens/budgets.js", "more is assigned than"): "To Budget's label, a warning below 0",
    ("screens/budgets.js", "of … available"): "Spent's figures against what is available",
    ("screens/budgets.js", "Moved in from the"): "a figure's label",
    ("screens/budgets.js", "Spent or refunded from"): "a figure's label",
    ("screens/budgets.js", "Deposits that may pay"): "a list's label",
    ("screens/budgets.js", "money for its reserves"): "a field's label",
    ("screens/gift-dialogs.js", "A birth date that differs"): "a warning while it differs",
    ("screens/giving.js", "the fund · not in net"): "the fund's state",
    ("screens/import.js", "… line"): "what the mapping read: lines left out",
    ("screens/import.js", "The ending value becomes"): "Import's consequence, with its date",
    ("screens/import.js", "This account is kept by snapshots"): "Import's consequence, dated",
    ("screens/portfolios.js", "Your accounts, and shared"): "what the portfolio holds",
    ("screens/projections.js", "saving … a month"): "a result worked out",
    ("screens/settings.js", "· needed by"): "a previous key's state: what still needs it",
    ("screens/settings.js", "… …: set aside"): "the last re-encryption's state: what it set aside",
    ("screens/transaction-dialog.js", "left out: counts"): "the transaction's state in a budget",
}


def test_no_secondary_line_explains():
    """A secondary line shows (a label, a value, the page's state, a warning while it applies);
    what explains is in the guide, and what explains a value here is its tooltip (R3.12)."""
    found = [
        f"{name}:{line} {words[:90]!r}"
        for name, src in uitext.sources()
        for line, words in uitext.secondary_lines(src)
        if not any(n == name and words.startswith(w) for n, w in KEPT.keys() | ANSWERS)
        and not any(n == name and w in words for n, w in AROUND_VALUES)
    ]
    assert not found, "explaining secondary lines (to the guide or a tooltip):\n" + "\n".join(found)


def test_each_secondary_line_kept_is_still_there():
    for name, words in KEPT:
        src = (paths.UI / name).read_text()
        assert any(w.startswith(words) for _, w in uitext.secondary_lines(src)), (name, words)


def field_labels() -> set[str]:
    out = set()
    for _, src in uitext.sources():
        out |= {m.group(1).lower() for m in re.finditer(r'\blabel="([^"$]+)"', src)}
        # A label chosen by the record (label=${t === 'real-estate' ? 'Purchase price' : …}).
        for m in re.finditer(r"\blabel=\$\{([^}]*)\}", src):
            out |= {w.lower() for w in re.findall(r"'([^']+)'", m.group(1))}
    return out


def test_a_guide_heading_reads_as_the_button_tab_or_header_it_names():
    """A heading naming a button, a tab or a header is written as the screen writes it
    (S12.7.4). Words that are also a field's label are left to the browser suite, which sees
    which one the screen draws."""
    titled: dict[str, str] = {}
    links: dict[str, str] = {}
    for _, src in uitext.sources():
        for _, what, frags in uitext.texts(src):
            if len(frags) == 1 and frags[0] is not None:
                t = frags[0].strip().rstrip("…").strip()
                (links if what == "link" else titled).setdefault(t.lower(), t)
    titled = links | titled  # a link's words where no button or header has the same ones
    labels = field_labels()
    wrong = []
    for g in sorted((paths.UI / "guides").glob("*.md")):
        for n, line in enumerate(g.read_text().splitlines(), 1):
            m = re.match(r"##+ (.*?)(?:\s*\{#[\w-]+\})?$", line)
            if not m:
                continue
            h = m.group(1)
            want = titled.get(h.lower())
            if want and want != h and h.lower() not in labels:
                wrong.append(f"{g.name}:{n} {h!r} → {want!r}")
    assert not wrong, "guide headings in another case than their element:\n" + "\n".join(wrong)


def test_each_answer_kept_is_still_there():
    """Each answer named above is still drawn, so the list can't go stale."""
    for name, words in ANSWERS:
        src = (paths.UI / name).read_text()
        assert any(w.startswith(words) for _, w in uitext.fixed_paragraphs(src)), (name, words)


def test_each_kept_around_a_value_is_still_there():
    """Each paragraph around a value named above is still drawn, so the list can't go stale."""
    for name, words in AROUND_VALUES:
        src = (paths.UI / name).read_text()
        assert any(words in w for _, w in uitext.mixed_paragraphs(src)), (name, words)


# The subtitles of the cards outside the frame that keep their words (R3.12, S12.19.7): each an
# answer, a state or a consequence, by its file and its words' start.
SUBTITLES = {
    ("screens/reset.js", "Every session was signed out"),  # the answer to a password changed
    ("screens/confirm-email.js", "Your new address is in use"),  # the answer to a link opened
    ("screens/confirm-email.js", "Ask for a new one in Profile"),  # an expired link's remedy
    ("screens/signup-confirm.js", "Ask for an account again"),  # an expired link's remedy
    ("screens/signup-confirm.js", "Your email is confirmed; the username"),  # the request's state
    ("screens/welcome.js", "Ask an admin to send a new one"),  # an expired invitation's remedy
    ("screens/new-server.js", "They are shown here once"),  # the consequence of going on
    ("screens/signin.js", "An admin switched it off"),  # the account's state
    ("screens/signin.js", "Your session ended"),  # the answer to a session that expired
    ("screens/signin.js", "Changes you had not saved"),  # what a session that ended cost
    ("screens/locked.js", "Changes you had not saved"),  # what the lock cost
}


def test_a_fixed_subtitle_is_found():
    src = """html`<${AuthCard} title="A" sub="This server is new, and two steps make it yours." />
      <${AuthCard} title="B" sub=${x ? 'Short' : 'An invitation works once, for 7 days.'} />
      <${AuthCard} title="C" sub=${`You are invited to ${who}'s server here.`} />`"""
    assert [w for _, w in uitext.auth_subtitles(src)] == [
        "This server is new, and two steps make it yours.",
        "An invitation works once, for 7 days.",
    ]


def test_no_card_outside_the_frame_explains_in_its_subtitle():
    """A card outside the frame keeps an answer, a state or a consequence as its subtitle; what
    the screen is for is in its guide (R3.12)."""
    found = [
        f"{name}:{line} {words!r}"
        for name, src in uitext.sources()
        for line, words in uitext.auth_subtitles(src)
        if not any(n == name and words.startswith(w) for n, w in SUBTITLES)
    ]
    assert not found, "fixed subtitles (to the guide):\n" + "\n".join(found)


def test_each_subtitle_kept_is_still_there():
    for name, words in SUBTITLES:
        src = (paths.UI / name).read_text()
        assert any(w.startswith(words) for _, w in uitext.auth_subtitles(src)), (name, words)


def test_no_screen_names_a_figure_for_the_password_minimum():
    """The minimum is a setting (S16.5: 12 by default, 8 to 128), so no screen names a figure
    for it; the guides of the screens that set a password say "the minimum length" (S10.1.1)."""
    found = [
        f"{name}: {m.group(0)!r}"
        for name, src in uitext.sources()
        for m in re.finditer(r"(?i)at least \d+ characters", src)
    ]
    assert not found, "a password's minimum as a figure:\n" + "\n".join(found)
    for guide in ("welcome", "signup", "reset", "profile"):
        text = (paths.UI / "guides" / f"{guide}.md").read_text()
        assert "At least the minimum length" in text, guide


def _setting_labels() -> dict[str, str]:
    """The browser's labels of the settings, by key (components/setting-labels.js)."""
    text = (paths.UI / "components" / "setting-labels.js").read_text()
    return {
        k: a or b for k, a, b in re.findall(r"^  (\w+): (?:'([^']*)'|\"([^\"]*)\"),$", text, re.M)
    }


def test_every_setting_the_server_can_refuse_has_its_screen_label():
    """S12.15.4: a setting refused away from its field is followed by its label, the one its
    Settings section shows: every setting a save takes (its secrets too, never one the server
    keeps itself) has one, and each label is one the screens show."""
    from moolakata import settings
    from moolakata.ui.settings import SEALED

    labels = _setting_labels()
    saved = {k for k, d in settings.DEFINITIONS.items() if not d.internal} | set(SEALED)
    assert set(labels) == saved, (saved - set(labels), set(labels) - saved)
    shown = "\n".join(
        p.read_text()
        for p in [paths.UI / "screens" / "settings.js", *(paths.UI / "components").glob("*.js")]
        if p.name != "setting-labels.js"
    )
    forms = ('"{}"', "'{}'", ">{}</label>")
    missing = {k: w for k, w in labels.items() if not any(f.format(w) in shown for f in forms)}
    assert not missing, f"labels no screen shows: {missing}"
