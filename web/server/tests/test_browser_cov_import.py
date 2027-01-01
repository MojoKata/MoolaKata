"""The import dialog driven in headless Chromium (requirements S1.3.2, S1.3.3): a CSV's columns
asked for once, a statement checked line by line (left out, remembered, stopped ignoring, short
and imported anyway), a statement kept without reading, one of several accounts saved part by
part, a brokerage statement's summary and positions, and the file the reader can't open. Each
test imports into accounts of its own, taken away after it with what they hold; the statements
name an institution of their own, so what is learned of one stays theirs."""

import re

import pytest
from browser import (
    SAVED_TOAST,
    asked_discard,
    changed_cell,
    choose,
    grid_headers,
    grid_named,
    grid_rows,
    made,
    signed_in,
    value_of,
    wait,
)
from corpus import HERE, entry
from edits import make
from playwright.sync_api import expect
from test_reading import text_pdf
from test_statements import COMBINED, UMB

from moolakata import words as msg
from moolakata.dev.waits import until

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_import")]

BANK = "Prairie Trust, n.a."
PRAIRIE = UMB.replace("UMB Bank, n.a.", BANK)
PDF = "application/pdf"


def escaped(page, dialog) -> None:
    """Escape closes `dialog`, through Discard when it asks first (S12.15.6): whichever comes
    is waited for, never read at once."""
    page.keyboard.press("Escape")
    discard = asked_discard(page)
    until(page, lambda: discard.is_visible() or dialog.count() == 0, what="closed or asked")
    if discard.is_visible():
        discard.click()
    expect(dialog).to_have_count(0)


@pytest.fixture(autouse=True)
def _lines_ignored_forgotten(household):
    """The lines a test asked to ignore are forgotten after it: Profile lists them (S1.3.3.4),
    and the other tests read the admin's Profile as the household made it."""
    h = household

    def ignored() -> list[dict]:
        return h.c.get("/ui/api/statement-layouts/ignored").json()["items"]

    before = ignored()
    yield
    for x in ignored():
        if x not in before:
            r = h.c.post("/ui/api/statement-layouts/ignored/forget", json=x)
            assert r.status_code == 204, r.text


def account(h, name: str, type_: str = "checking", **fields) -> dict:
    return made(make(h.c, "Acct", name=name, type=type_, **fields))


def opened(browser, h, acct: dict):
    page, problems = signed_in(browser, h, f"/ui/accounts/{acct['id']}/transactions", ".toolbar")
    page.get_by_role("button", name="Import").first.click()
    wait(page, ".dialog input[type=file]", problems)
    return page, problems


def upload(page, name: str, data: bytes, mime: str) -> None:
    page.set_input_files(
        ".dialog input[type=file]", files=[{"name": name, "mimeType": mime, "buffer": data}]
    )


def title(page) -> str:
    return page.locator("#dialog-title").inner_text()


def to_title(page, problems, text: str) -> None:
    wait(page, f'#dialog-title:text-is("{text}")', problems, timeout=60_000)


def test_a_csvs_columns_are_asked_for_and_the_import_counted(browser, household):
    """S1.3.2: a CSV from an institution seen for the first time shows its first rows and asks
    which column is which; the file's own trailer is named; a date format the rows don't read
    in is refused in the import's words; then the import counts what it added."""
    h = household
    card = account(h, "Cov import card", "credit-card", institution="Cov Card Co")
    page, problems = opened(browser, h, card)
    data = entry("chase-card.csv").data() + b'\r\n"Downloaded 10/01/2026"\r\n'
    upload(page, "card.csv", data, "text/csv")
    page.locator(".dialog p.small.dim", has_text="card.csv").wait_for()
    assert re.fullmatch(r".*card\.csv · \d+ KB", page.locator(".dialog p.small.dim").inner_text())
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Which Columns Are Which?")
    dialog = page.locator(".dialog")
    sample = grid_named(dialog, "The file's first rows")
    expect(grid_rows(sample)).to_have_count(5)
    assert grid_headers(sample)[:3] == ["Transaction Date", "Post Date", "Description"]
    assert dialog.locator("#f-map-symbol").count() == 0, "a card's file holds no trades"
    assert "below the rows was left out: notes, not rows." in dialog.inner_text()
    choose(dialog.locator("#f-map-memo"), None, "Memo")
    choose(dialog.locator("#f-map-memo"), None, "")
    choose(dialog.locator("#f-map-negate"), None, "yes")
    choose(dialog.locator("#f-map-negate"), None, "no")
    fmt = dialog.locator("#f-map-date-format")
    fmt.fill("")
    dialog.get_by_role("button", name="Import").click()
    wait(page, "#f-map-date-format-err", problems)
    assert dialog.locator("#f-map-date-format-err").inner_text() == (
        msg.text("mapping-no-date-format")
    )
    fmt.fill("%Y-%m-%d")
    dialog.get_by_role("button", name="Import").click()
    wait(page, ".dialog .notice.bad", problems)
    assert (
        dialog.locator(".notice.bad")
        .inner_text()
        .startswith(msg.text("row-date-unread", {"row": 2, "format": "%Y-%m-%d"}))
    )
    fmt.fill("%m/%d/%Y")
    dialog.get_by_role("button", name="Import").click()
    to_title(page, problems, "Imported")
    values = dict(zip(dialog.locator(".kv .k").all_inner_texts(),
                      dialog.locator(".kv .v").all_inner_texts(), strict=True))  # fmt: skip
    assert values == {"New": "6", "Already here": "0", "Changed since last time": "0",
                      "Transfers matched": "0"}  # fmt: skip
    assert dialog.locator("p.small.dim").inner_text() == "Covers Sep 3, 2026 to Sep 28, 2026."
    dialog.get_by_role("button", name="Done").click()
    page.locator(SAVED_TOAST, has_text="6 new transactions").wait_for()
    wait(page, ".dialog", problems, state="detached")
    assert [p for p in problems if "/imports/" not in p] == []
    page.close()


def test_a_brokerage_csv_asks_for_its_trade_columns_too(browser, household):
    h = household
    brk = account(h, "Cov brokerage CSV", "brokerage", institution="Cov Broker")
    page, problems = opened(browser, h, brk)
    upload(page, "history.csv", entry("fidelity-trailer.csv").data(), "text/csv")
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Which Columns Are Which?")
    dialog = page.locator(".dialog")
    for k in ("action", "symbol", "quantity", "price", "fees"):
        assert dialog.locator(f"#f-map-{k}").count() == 1, k
    assert "2 lines below the rows were left out: notes, not rows." in dialog.inner_text()
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_a_statement_checked_line_by_line_and_imported_short(browser, household):
    """S1.3.3.3, S1.3.3.4: a line left out offers Remember…, whose question opens beneath it
    (Cancel and Escape close it, OK remembers, ✕ forgets); a statement that doesn't add up
    says by how much, and imports only once that is accepted."""
    h = household
    acct = account(h, "Cov statement", institution="Prairie Trust")
    page, problems = opened(browser, h, acct)
    upload(page, "september.pdf", text_pdf(PRAIRIE.splitlines()), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Check the Statement")
    dialog = page.locator(".dialog")
    assert dialog.locator("p.small.dim").first.inner_text() == (
        "september.pdf · read from its text layer · Prairie Trust"
    )
    footer = dialog.locator("footer button.primary")
    assert footer.inner_text() == "Import 6 new"
    lines = grid_named(dialog, "The statement's lines")
    rows = grid_rows(lines)
    kroger = rows.filter(has_text="POS KROGER #412")
    kroger.locator(".grid-tick").uncheck()
    expect(footer).to_have_text("Import 5 new")
    expect(dialog.locator(".kv")).to_contain_text("short")
    expect(footer).to_be_disabled()
    kroger.get_by_text("Remember…").click()
    ask = dialog.locator(".ask-inline input")
    expect(ask).to_have_value("pos kroger #412")
    dialog.locator(".ask-inline").get_by_role("button", name="Cancel").click()
    kroger.get_by_text("Remember…").click()
    ask.press("Escape")
    expect(dialog.locator(".ask-inline")).to_have_count(0)
    expect(page.locator(".dialog")).to_have_count(1)  # the question goes, not the dialog
    kroger.get_by_text("Remember…").click()
    ask.fill("")
    dialog.locator(".ask-inline").get_by_role("button", name="OK").click()
    expect(dialog.locator(".ask-inline")).to_have_count(1)  # a blank start remembers nothing
    ask.fill("pos kroger")
    ask.press("Enter")
    kroger.get_by_text("Ignored next time").wait_for()
    kroger.get_by_role("button", name="Do not ignore it next time").click()
    kroger.get_by_text("Remember…").click()
    dialog.locator(".ask-inline").get_by_role("button", name="OK").click()
    kroger.get_by_text("Ignored next time").wait_for()
    # A line's amount corrected: the sum follows it.
    duke = rows.filter(has_text="DUKE ENERGY")
    changed_cell(lines, duke, "Amount", "-188.41")
    changed_cell(lines, duke, "Description", "DUKE ENERGY CAROLINAS")
    accept = dialog.locator("#f-accept-difference")
    expect(dialog.locator(".list-item", has=page.locator("#f-accept-difference"))).to_contain_text(
        "the Reconcile tab will show the"
    )
    expect(accept).to_have_attribute("role", "switch")
    accept.check()
    expect(footer).to_be_enabled()
    accept.uncheck()
    expect(footer).to_be_disabled()
    accept.check()
    footer.click()
    to_title(page, problems, "Imported")
    dialog.get_by_role("button", name="Done").click()
    page.locator(SAVED_TOAST, has_text="5 new transactions").wait_for()
    assert problems == []
    page.close()

    # The next statement from the same institution: the line remembered is ignored, Stop
    # Ignoring takes it in again; the lines already imported are duplicates.
    page, problems = opened(browser, h, acct)
    upload(page, "september-again.pdf", text_pdf(PRAIRIE.splitlines()), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Check the Statement")
    dialog = page.locator(".dialog")
    assert "Read with what was learned of Prairie Trust's statements." in dialog.inner_text()
    rows = grid_rows(grid_named(dialog, "The statement's lines"))
    kroger = rows.filter(has_text="POS KROGER #412")
    assert "Ignored (starts with “pos kroger #412”)" in kroger.inner_text()
    kroger.get_by_text("Stop ignoring").click()
    expect(kroger.locator(".pill.info", has_text="new")).to_have_count(1)
    payroll = rows.filter(has_text="ACME CORP PAYROLL").first
    assert payroll.locator(".pill", has_text="duplicate").count() == 1
    assert payroll.locator("input[type=checkbox]").is_disabled()
    escaped(page, page.locator(".dialog"))
    assert problems == []
    page.close()


def test_a_statement_kept_without_reading_names_its_period(browser, household):
    """S1.3.3.6: Keep a statement without reading it keeps the file on the account, named by
    the period it covers, read where it could be; a period ending before it starts is refused
    at its field."""
    h = household
    acct = account(h, "Cov kept", institution="Prairie Trust")
    page, problems = opened(browser, h, acct)
    dialog = page.locator(".dialog")
    dialog.get_by_text("Keep a statement without reading it").click()
    to_title(page, problems, "Keep a Statement")
    assert dialog.get_by_text("Keep a statement without reading it").count() == 0
    upload(page, "september.pdf", text_pdf(PRAIRIE.splitlines()), PDF)
    assert dialog.locator("footer button.primary").inner_text() == "Next"
    dialog.locator("footer button.primary").click()
    to_title(page, problems, "Keep the Statement")
    assert dialog.locator(".field:has(#f-period-start) .hint").inner_text() == (
        "Read from the statement."
    )
    dialog.locator("#f-period-start").fill("Sep 2, 2026")
    dialog.locator("#f-period-end").fill("Aug 1, 2026")
    dialog.locator("#f-period-end").press("Tab")
    dialog.get_by_role("button", name="Keep", exact=True).click()
    wait(page, "#f-period-end-err", problems)
    assert dialog.locator("#f-period-end-err").inner_text() == msg.text("period-backwards")
    dialog.locator("#f-period-end").fill("Sep 30, 2026")
    dialog.get_by_role("button", name="Keep", exact=True).click()
    page.locator(SAVED_TOAST, has_text="Statement kept on the account").wait_for()
    wait(page, ".dialog", problems, state="detached")
    assert [p for p in problems if "/keep" not in p] == []
    page.close()


def test_a_statement_with_no_lines_is_offered_to_be_kept(browser, household):
    """S1.3.3.6: a statement whose lines can't be read says so and offers to keep it as it
    is, its period read from it."""
    h = household
    acct = account(h, "Cov empty", institution="Prairie Trust")
    page, problems = opened(browser, h, acct)
    lines = [BANK, "Statement Period: 09/01/26 - 09/30/26", "Nothing happened."]
    upload(page, "quiet.pdf", text_pdf(lines), PDF)
    page.locator(".dialog footer button.primary").click()
    wait(page, ".dialog .notice.warn", problems, timeout=60_000)
    page.get_by_role("button", name="Keep It without Reading").click()
    to_title(page, problems, "Keep the Statement")
    assert page.locator(".dialog #f-period-start").input_value() == "Sep 1, 2026"
    page.locator(".dialog").get_by_role("button", name="Keep", exact=True).click()
    page.locator(SAVED_TOAST, has_text="Statement kept on the account").wait_for()
    assert problems == []
    page.close()


def test_a_statement_the_reader_refuses_says_why_and_is_offered_to_be_kept(browser, household):
    """S1.3.3.6: a statement refused for what a line says shows the refusal and offers to keep
    it as it is, its period read from it."""
    h = household
    acct = account(h, "Cov refused", institution="Prairie Trust")
    page, problems = opened(browser, h, acct)
    bad = PRAIRIE.replace("09/22 DUKE ENERGY 188.40", "09/22 DUKE ENERGY -188.40 CR")
    upload(page, "refused.pdf", text_pdf(bad.splitlines()), PDF)
    page.locator(".dialog footer button.primary").click()
    wait(page, ".dialog .notice.warn", problems, timeout=60_000)
    said = page.locator(".dialog .notice.warn").inner_text()
    assert said.startswith(
        msg.text(
            "line-amount-signed-twice",
            {"line": "09/22 DUKE ENERGY -188.40 CR", "text": "-188.40 CR"},
        )
    )
    page.get_by_role("button", name="Keep It without Reading").click()
    to_title(page, problems, "Keep the Statement")
    assert page.locator(".dialog #f-period-start").input_value() == "Sep 1, 2026"
    page.locator(".dialog").get_by_role("button", name="Keep", exact=True).click()
    page.locator(SAVED_TOAST, has_text="Statement kept on the account").wait_for()
    assert problems == []
    page.close()


def test_a_file_the_reader_cant_open_says_why(browser, household):
    h = household
    acct = account(h, "Cov broken", institution="Prairie Trust")
    page, problems = opened(browser, h, acct)
    upload(page, "broken.pdf", b"%PDF-1.4\n" + b"\x00" * 64, PDF)
    page.locator(".dialog footer button.primary").click()
    wait(page, ".dialog .notice.bad", problems, timeout=60_000)
    assert page.locator(".dialog .notice.bad").inner_text() == msg.text("file-pdf-unread")
    assert title(page) == "Import Transactions"
    assert problems == []
    page.close()


def test_a_statement_of_two_accounts_is_saved_part_by_part(browser, household):
    """S1.3.3.5: each part is checked in turn, to the account its header shows or one chosen;
    a part left out adds nothing."""
    h = household
    checking = account(h, "Cov free checking", institution="Prairie Trust", mask="4821")
    page, problems = opened(browser, h, checking)
    upload(page, "both.pdf", text_pdf(COMBINED.replace("UMB Bank, n.a.", BANK).splitlines()), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Part 1 of 2: account ending 4821")
    dialog = page.locator(".dialog")
    assert (
        dialog.locator(".field:has(#f-part-account) .hint")
        .inner_text()
        .startswith("Its header shows ")
    )
    footer = dialog.locator("footer button.primary")
    assert footer.inner_text() == "Save part 1 · next part"
    footer.click()
    to_title(page, problems, "Part 2 of 2: account ending 9030")
    assert dialog.locator(".field:has(#f-part-account) .hint").inner_text() == (
        "No account here ends in 9030."
    )
    assert footer.inner_text() == "Save part 2"
    assert footer.is_disabled(), "no account chosen yet"
    choose(dialog.locator("#f-part-account"), label=checking["name"] + " ··4821")
    expect(footer).to_be_enabled()
    choose(dialog.locator("#f-part-account"), None, "")
    dialog.get_by_role("button", name="Leave This Part Out").click()
    page.locator(SAVED_TOAST, has_text="Statement saved to 1 account").wait_for()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_every_part_left_out_saves_nothing(browser, household):
    h = household
    checking = account(h, "Cov left out", institution="Prairie Trust", mask="4821")
    page, problems = opened(browser, h, checking)
    upload(page, "both.pdf", text_pdf(COMBINED.replace("UMB Bank, n.a.", BANK).splitlines()), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Part 1 of 2: account ending 4821")
    page.get_by_role("button", name="Leave This Part Out").click()
    to_title(page, problems, "Part 2 of 2: account ending 9030")
    page.get_by_role("button", name="Leave This Part Out").click()
    page.locator(SAVED_TOAST, has_text="Every part left out").wait_for()
    assert problems == []
    page.close()


def brokerage_statement(page, problems) -> None:
    lines = (HERE / "steps" / "schwab-brokerage-sep.statement.txt").read_text().splitlines()
    upload(page, "schwab.pdf", text_pdf(lines), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Check the Statement")


def test_a_brokerage_statement_kept_by_snapshots_saves_its_holdings(browser, household):
    """S1.3.3.8, R3.2: an account with no trades of its own takes the statement's positions
    as its holdings; its cash lines show, the trades not read, each opening the trade dialog
    filled in."""
    h = household
    brk = account(h, "Cov snapshots", "brokerage", institution="Charles Schwab")
    page, problems = opened(browser, h, brk)
    brokerage_statement(page, problems)
    dialog = page.locator(".dialog")
    text = dialog.inner_text()
    assert (
        "This account is kept by snapshots: its positions become its holdings on "
        "Sep 30, 2026." in text
    )
    figures = dialog.locator(".kv").first.locator(".k").all_inner_texts()
    assert figures[0] == "Starting value" and "Ending value" in figures
    vti = grid_rows(grid_named(dialog, "Positions on the statement")).filter(
        has_text="VANGUARD TOTAL STOCK MARKET ETF"
    )
    assert vti.locator(".pill").inner_text() == "22.0000 short", "none held yet"
    dialog.get_by_role("link", name="enter it as a trade").first.click()
    trade = page.locator(".dialog").nth(1)
    trade.wait_for()
    # A dialog over another takes ids of its own (d1-).
    filled = {k: value_of(trade, f"#d1-f-{k}")
              for k in ("account", "kind", "symbol", "quantity", "price", "date")}  # fmt: skip
    assert filled == {
        "account": brk["id"],
        "kind": "buy",
        "symbol": "VTI",
        "quantity": "20.0000",
        "price": "290.00",
        "date": "Sep 3, 2026",
    }, filled
    escaped(page, trade)
    assert dialog.locator("footer button.primary").inner_text() == "Save"
    dialog.locator("footer button.primary").click()
    to_title(page, problems, "Imported")
    page.get_by_role("button", name="Done").click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_a_holding_kept_by_snapshots_opens_to_a_stand_in_lot(browser, household):
    """S1.3.3.8, S2.2: an account kept by its statements' snapshots holds what they say as a
    stand-in lot, its basis missing, marked in its lots with why: the history before it was
    never imported."""
    h = household
    brk = account(h, "Cov stand-in", "brokerage", institution="Charles Schwab")
    page, problems = opened(browser, h, brk)
    brokerage_statement(page, problems)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Imported")
    page.get_by_role("button", name="Done").click()
    wait(page, ".dialog", problems, state="detached")
    rows = "main .grid-item > .grid-row:not(.loading)"
    page.goto(f"{h.base}/ui/accounts/{brk['id']}/holdings")
    wait(page, f'{rows}:has-text("VTI")', problems)
    vti = page.locator(rows, has_text="VTI").first
    vti.locator(".grid-toggle").click()
    lots = page.get_by_role("grid", name="Lots of VTI")
    lots.wait_for()
    pill = lots.locator(".pill", has_text="stand-in")
    expect(pill).to_have_count(1)
    expect(pill).to_have_attribute(
        "data-tip", "From the broker's positions: earlier history was not imported"
    )
    assert problems == []
    page.close()


def test_a_statements_reinvested_shares_open_as_a_buy_so_its_income_is_saved_once(
    browser, household
):
    """S2.5.1, S1.3.3.8: the statement's own dividend line is the income; its reinvested
    shares open the trade dialog as a buy, so saving both records the dividend once."""
    h = household
    brk = account(h, "Cov reinvested", "brokerage", institution="Charles Schwab")
    lines = (HERE / "steps" / "schwab-brokerage-sep.statement.txt").read_text().splitlines()
    at = lines.index("09/25 Dividend SCHD SCHWAB US DIVIDEND EQUITY ETF 26.10") + 1
    lines.insert(
        at, "09/25 Reinvest Shares SCHD SCHWAB US DIVIDEND EQUITY ETF 0.9388 27.80 (26.10)"
    )
    page, problems = opened(browser, h, brk)
    upload(page, "schwab.pdf", text_pdf(lines), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Check the Statement")
    dialog = page.locator(".dialog")
    row = grid_rows(grid_named(dialog, "Cash activity")).filter(has_text="Reinvest Shares")
    row.get_by_role("link", name="enter it as a trade").click()
    trade = page.locator(".dialog").nth(1)
    trade.wait_for()
    filled = {k: value_of(trade, f"#d1-f-{k}")
              for k in ("kind", "symbol", "quantity", "price")}  # fmt: skip
    assert filled == {"kind": "buy", "symbol": "SCHD", "quantity": "0.9388", "price": "27.80"}
    trade.locator("footer button.primary").click()
    expect(page.locator(".dialog")).to_have_count(1)
    dialog.locator("footer button.primary").click()
    to_title(page, problems, "Imported")
    page.get_by_role("button", name="Done").click()
    wait(page, ".dialog", problems, state="detached")
    items = h.c.get(f"/ui/api/transactions?account={brk['id']}").json()["items"]
    schd = sorted((x["kind"], f"{x['amount']:.2f}") for x in items if x["symbol"] == "SCHD")
    assert schd == [("buy", "-26.10"), ("dividend", "26.10")], "the income once, the buy none"
    assert problems == []
    page.close()


def test_a_brokerage_statements_positions_are_checked_against_what_is_held(browser, household):
    """S1.3.3.8: an account with trades keeps its lots; the statement's ending value becomes
    a balance anchor, and each position says whether what is held matches, or by how much it
    is over; a cash line left out offers Remember…, as a bank statement's does."""
    h = household
    brk = account(h, "Cov anchored", "brokerage", institution="Charles Schwab")
    for sym, qty, price in (("VTI", "22", "290.00"), ("SCHD", "101", "27.50")):
        amount = f"-{float(qty) * float(price):.2f}"
        made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-03", kind="buy", symbol=sym,
                  quantity=qty, price=price, amount=amount))  # fmt: skip
    page, problems = opened(browser, h, brk)
    brokerage_statement(page, problems)
    dialog = page.locator(".dialog")
    assert "The ending value becomes a balance anchor on Sep 30, 2026." in dialog.inner_text()
    vti = grid_rows(grid_named(dialog, "Positions on the statement")).filter(
        has_text="VANGUARD TOTAL STOCK MARKET ETF"
    )
    assert vti.locator(".pill").inner_text() == "matches"
    schd = grid_rows(grid_named(dialog, "Positions on the statement")).filter(
        has_text="SCHWAB US DIVIDEND EQUITY ETF"
    )
    assert schd.locator(".pill").inner_text() == "1.0000 over"
    assert dialog.locator("footer button.primary").inner_text() == "Save"
    interest = grid_rows(grid_named(dialog, "Cash activity")).filter(has_text="Bank Interest")
    interest.locator(".grid-tick").uncheck()
    expect(interest).to_have_class(re.compile(r"\bdim\b"))
    interest.get_by_text("Remember…").click()
    dialog.locator(".ask-inline").get_by_role("button", name="OK").click()
    interest.get_by_text("Ignored next time").wait_for()
    interest.locator(".grid-tick").check()
    expect(interest.locator(".pill.info")).to_have_text("interest")
    escaped(page, page.locator(".dialog"))
    assert problems == []
    page.close()


def test_a_brokerage_statement_that_doesnt_add_up_names_what_it_cant_read(browser, household):
    """S1.3.3.8: lines it doesn't read (margin, a corporate action) say to enter them by hand;
    lines read that don't add up to the summary's deposits say so."""
    h = household
    brk = account(h, "Cov off by", "brokerage", institution="Charles Schwab")
    text = (HERE / "steps" / "schwab-brokerage-sep.statement.txt").read_text()
    text = text.replace("09/02 Deposit MoneyLink Deposit 10,000.00",
                        "09/02 Deposit MoneyLink Deposit 9,000.00\n"
                        "09/15 Margin Interest Charged (3.50)\n"
                        "09/28 Reorg SCHD spin-off 5.00")  # fmt: skip
    page, problems = opened(browser, h, brk)
    upload(page, "schwab.pdf", text_pdf(text.splitlines()), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Check the Statement")
    dialog = page.locator(".dialog")
    said = dialog.inner_text()
    assert "margin: enter it by hand" in said
    assert "corporate action: enter it by hand" in said
    assert "The lines read do not add up to the summary's deposits." in said
    page.keyboard.press("Escape")
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_an_ofx_file_imports_at_once(browser, household):
    """S1.3.2: a file that names its own transactions needs no check: it is imported, and the
    dialog counts what it added."""
    h = household
    acct = account(h, "Cov OFX")
    page, problems = opened(browser, h, acct)
    upload(page, "bank.ofx", (HERE.parent / "bank.ofx").read_bytes(), "application/x-ofx")
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Imported")
    assert page.locator(".dialog .kv .v").first.inner_text() != "0"
    page.get_by_role("button", name="Done").click()
    wait(page, ".dialog", problems, state="detached")
    assert problems == []
    page.close()


def test_an_upload_that_fails_says_why_on_the_form(browser, household):
    """The upload's answer stood in for a server that refuses it."""
    import json

    h = household
    acct = account(h, "Cov upload fails")
    page, problems = opened(browser, h, acct)
    body = json.dumps({"status": 503, "code": "busy", "detail": "The server is busy."})
    page.route(
        "**/ui/api/accounts/*/imports",
        lambda route: route.fulfill(status=503, content_type="application/json", body=body),
    )
    upload(page, "bank.ofx", (HERE.parent / "bank.ofx").read_bytes(), "application/x-ofx")
    page.locator(".dialog footer button.primary").click()
    wait(page, ".dialog .notice.bad", problems)
    assert page.locator(".dialog .notice.bad").inner_text() == "The server is busy."
    assert page.locator(".dialog footer button.primary").inner_text() == "Import"
    assert [p for p in problems if "/imports" not in p] == []
    page.close()


def test_a_statements_period_is_refused_at_its_field_and_a_guessed_sign_is_marked(
    browser, household
):
    """S1.3.3.3: a line in no section, its sign not written, is marked as guessed; a period
    that ends before it starts is refused at Period to, nothing saved."""
    h = household
    acct = account(h, "Cov guessed", institution="Prairie Trust")
    lines = [BANK, "Statement Period: 09/01/26 - 09/30/26", "Beginning Balance $100.00",
             "Ending Balance $90.00", "09/05 CORNER STORE 10.00"]  # fmt: skip
    page, problems = opened(browser, h, acct)
    upload(page, "guessed.pdf", text_pdf(lines), PDF)
    page.locator(".dialog footer button.primary").click()
    to_title(page, problems, "Check the Statement")
    dialog = page.locator(".dialog")
    pill = grid_named(dialog, "The statement's lines").locator(
        ".pill.info", has_text="sign guessed"
    )
    assert pill.get_attribute("data-tip") == "The reader was not sure of its sign: check it."
    dialog.locator("#f-period-end").fill("Aug 1, 2026")
    dialog.locator("#f-period-end").press("Tab")
    dialog.locator("footer button.primary").click()
    wait(page, "#f-period-end-err", problems)
    assert dialog.locator("#f-period-end-err").inner_text() == msg.text("period-backwards")
    assert dialog.locator(".notice.bad").count() == 0
    escaped(page, page.locator(".dialog"))
    assert [p for p in problems if "/statement" not in p] == []
    page.close()
