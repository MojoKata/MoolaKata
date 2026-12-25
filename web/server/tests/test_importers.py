import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest

from moolakata.importers import csvfile, ofx
from moolakata.importers.parsed import Position, ReadError, Row, Security

FIX = Path(__file__).parent / "fixtures"


def test_ofx_bank_statement():
    p = ofx.read((FIX / "bank.ofx").read_bytes())
    assert p.accountKind == "bank" and p.institution == "First Example Bank"
    assert (p.coveredFrom, p.coveredTo) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert [r.kind for r in p.rows] == [
        "deposit",
        "withdrawal",
        "withdrawal",
        "transfer",
        "interest",
    ]
    assert p.rows[1].amount == D("-142.18") and p.rows[1].fitId == "20260903-1"
    assert p.balances == [(dt.date(2026, 9, 30), D("5629.09"))]


def test_ofx_dates_are_never_shifted_by_time_zone():
    data = (
        (FIX / "bank.ofx")
        .read_bytes()
        .replace(b"<DTPOSTED>20260903", b"<DTPOSTED>20260903230000[-5:EST]")
    )
    p = ofx.read(data)
    assert p.rows[1].date == dt.date(2026, 9, 3)


def test_ofx_brokerage_trades_positions_and_securities():
    p = ofx.read((FIX / "brokerage.ofx").read_bytes())
    assert p.accountKind == "investment"
    sec = p.securities["922908769"]
    assert sec.symbol == "VTI" and sec.cusip == "922908769"
    kinds = [(r.kind, r.quantity, r.amount) for r in p.rows]
    assert ("buy", D(10), D("-2500.00")) in kinds
    assert ("sell", D(5), D("1500.00")) in kinds
    assert any(r.kind == "dividend" and r.dividendType == "ordinary" for r in p.rows)
    assert p.positions[0].quantity == D(15)
    assert p.balances == [(dt.date(2026, 9, 30), D("2317.40"))]


def test_ofx_option_trades_and_their_ends():
    # OPTBUYTYPE and OPTSELLTYPE give the four option trades, CLOSUREOPT the option's end;
    # a contract is named by its OCC ticker, or by the terms OPTINFO gives.
    p = ofx.read((FIX / "options.ofx").read_bytes())
    assert p.securities["AAPL260918P150"].symbol == "AAPL260918P00150000"
    assert p.securities["MSFT261218C480"].symbol == "MSFT261218C00480000"
    assert p.securities["MSFT261218C480"].multiplier == 100
    got = [(r.kind, r.quantity, r.amount) for r in p.rows if r.security]
    assert got == [
        ("sell-to-open", D(2), D("598.70")),
        ("buy-to-open", D(1), D("-520.65")),
        ("sell-to-close", D(1), D("699.35")),
        ("buy", D(200), D("-30000.10")),
        ("assign", D(2), D(0)),
    ]
    assert p.rows[-1].relFitId == "A1"


def test_csv_option_rows_are_contracts():
    data = (
        b"Date,Action,Symbol,Quantity,Price,Fees & Comm,Amount\n"
        b"08/03/2026,Sell to Open,AAPL 09/18/2026 150.00 P,2,3.00,1.30,598.70\n"
        b"09/18/2026,Assigned,AAPL 09/18/2026 150.00 P,2,,,\n"
        b"09/18/2026,Buy,AAPL,200,150.00,,-30000.00\n"
    )
    p = csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
    assert [r.kind for r in p.rows] == ["sell-to-open", "assign", "buy"]
    assert p.rows[0].security == "AAPL260918P00150000"
    assert p.securities["AAPL260918P00150000"].instrumentClass == "option"
    plain = data.replace(b"Sell to Open", b"Sell")
    with pytest.raises(ReadError) as refused:
        csvfile.read(plain, csvfile.propose(plain, trades=True)["mapping"])
    assert str(refused.value) == (
        "Row 2: AAPL260918P00150000 is an option, and its action does not say whether it opens "
        "or closes (Buy to Open, Sell to Close, Expired, Assigned). Record it on Positions, or "
        "fix the file's action."
    )


def test_an_option_row_of_part_of_a_contract_refuses_the_file_naming_the_row():
    """S3.9.1, S3.2.1: contracts are whole: a CSV's option row trading or ending part of one
    refuses the file, naming the row, never rounded; a whole count written below 0 is read, and
    shares still come in parts."""
    head = b"Date,Action,Symbol,Quantity,Price,Fees & Comm,Amount\n"
    for row, n in ((b"08/03/2026,Sell to Open,AAPL 09/18/2026 150.00 P,1.5,3.00,,450.00\n",
                    "1.5"),
                   (b"09/18/2026,Expired,AAPL 09/18/2026 150.00 P,-0.5,,,\n", "0.5")):  # fmt: skip
        data = head + b"08/01/2026,Buy,VTI,1.25,100.00,,-125.00\n" + row
        with pytest.raises(ReadError) as refused:
            csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
        assert str(refused.value) == (
            f"Row 3: AAPL260918P00150000 is an option, and {n} is not a whole number of "
            "contracts. Record it on Positions, or fix the file's quantity."
        )
    data = head + b"08/03/2026,Sell to Open,AAPL 09/18/2026 150.00 P,-2,3.00,,600.00\n"
    p = csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
    assert [(r.kind, r.quantity) for r in p.rows] == [("sell-to-open", D(2))]


@pytest.mark.parametrize(
    ("written", "becomes", "day", "n"),
    [
        (b"<UNITS>-2<UNITPRICE>3.00", b"<UNITS>-1.5<UNITPRICE>3.00", "Aug 3, 2026", "1.5"),
        (b"<OPTACTION>ASSIGN<UNITS>2", b"<OPTACTION>ASSIGN<UNITS>2.5", "Sep 18, 2026", "2.5"),
    ],
)
def test_an_ofx_option_row_of_part_of_a_contract_refuses_the_file(written, becomes, day, n):
    """S3.9.1, S3.2.1: a trade or an end of part of a contract refuses the file, naming the
    option and the day."""
    data = (FIX / "options.ofx").read_bytes()
    assert data.count(written) == 1
    with pytest.raises(ReadError) as refused:
        ofx.read(data.replace(written, becomes))
    assert str(refused.value) == (
        f"AAPL260918P00150000 on {day}: {n} is not a whole number of contracts. Fix the file, "
        "or record it on Positions."
    )


def test_an_option_rows_action_names_its_trade_or_its_end_in_any_brokers_words():
    """S3.2.1: a CSV's option row says whether it opens or closes, or how it ended. A buy is
    written "buy" or "bought", a sale "sell" or "sold", a close "close" or "closing", in any
    case."""
    data = (
        b"Date,Action,Symbol,Quantity,Price,Fees & Comm,Amount\n"
        b"08/03/2026,Buy to Open,AAPL 09/18/2026 150.00 P,1,3.00,0.65,-300.65\n"
        b"08/04/2026,YOU BOUGHT OPENING TRANSACTION,AAPL 09/18/2026 150.00 P,1,3.10,,-310.00\n"
        b"08/05/2026,Sell to Close,AAPL 09/18/2026 150.00 P,1,3.50,0.65,349.35\n"
        b"08/06/2026,YOU SOLD CLOSING TRANSACTION,AAPL 09/18/2026 150.00 P,1,3.60,,360.00\n"
        b"08/07/2026,Bought To Close,AAPL 09/18/2026 150.00 P,1,1.00,,-100.00\n"
        b"09/18/2026,Expired,AAPL 09/18/2026 150.00 P,1,,,\n"
        b"09/18/2026,Exercised,AAPL 09/18/2026 150.00 P,1,,,\n"
    )
    p = csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
    assert [r.kind for r in p.rows] == [
        "buy-to-open",
        "buy-to-open",
        "sell-to-close",
        "sell-to-close",
        "buy-to-close",
        "expire",
        "exercise",
    ]


def test_an_option_rows_action_that_names_no_side_is_refused():
    """S3.2.1: an option row whose action says it closes but not whether it buys or sells
    can't be read as a trade, and refuses the file, naming the row."""
    data = (
        b"Date,Action,Symbol,Quantity,Price,Amount\n"
        b"08/03/2026,Closing Transaction,AAPL 09/18/2026 150.00 P,1,3.00,300.00\n"
    )
    with pytest.raises(ReadError) as refused:
        csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
    assert str(refused.value).startswith("Row 2: AAPL260918P00150000 is an option, and its ")


def test_not_ofx_is_refused():
    with pytest.raises(ReadError):
        ofx.read(b"OFXHEADER:100\n<OFX><nonsense")


CSV = b"""Account: Checking ****4821
Exported 2026-10-01

Posted Date,Description,Debit,Credit,Balance
09/01/2026,ACME PAYROLL,,"3,120.00","4,120.00"
09/03/2026,KROGER #123,142.18,,"3,977.82"
09/05/2026,CAFE,(4.50),,"3,973.32"
"""


def test_a_newest_first_csv_is_read_oldest_first():
    # Each day's last running balance is its latest row's, not its first in the file.
    from moolakata.ledger import balances

    data = (
        b"Date,Description,Amount,Balance\n"
        b"2026-09-02,Lunch,-12.00,968.00\n"
        b"2026-09-02,Coffee,-5.00,980.00\n"
        b"2026-09-01,Groceries,-15.00,985.00\n"
    )
    p = csvfile.read(data, csvfile.propose(data)["mapping"])
    assert [r.payee for r in p.rows] == ["Groceries", "Coffee", "Lunch"]

    class T:
        def __init__(self, i, r):
            self.date, self.runningBalance, self.amount = r.date, r.runningBalance, r.amount
            self.createdAt, self.id = i, str(i)

    pts = balances.points([], [T(i, r) for i, r in enumerate(p.rows)])
    assert [(d.day, b) for d, b, _, _ in pts] == [(1, D("985.00")), (2, D("968.00"))]


def test_csv_proposal_finds_the_header_and_columns():
    p = csvfile.propose(CSV)
    m = p["mapping"]
    assert m["skipRows"] == 2
    assert (m["date"], m["payee"], m["debit"], m["credit"], m["balance"]) == (
        "Posted Date",
        "Description",
        "Debit",
        "Credit",
        "Balance",
    )
    assert m["dateFormat"] == "%m/%d/%Y" and m["amount"] is None
    assert len(p["sample"]) == 3


def test_a_csvs_header_is_the_first_of_its_first_15_rows_of_two_cells_one_naming_a_date():
    """S1.3.2: banks write account details above the header, and a header names a date
    column, whatever its words around "date"; a note of one cell is never the header."""
    notes = [["Account", "4821"]] * 14
    assert csvfile.header_row([*notes, ["Date", "Amount"]]) == 14
    assert csvfile.header_row([*notes, ["Account", "4821"], ["Date", "Amount"]]) == 0, (
        "past the first 15 rows none is looked for"
    )
    rows = [["Statement date 09/30/2026"], ["Settlement Date", "Amount"]]
    assert csvfile.header_row(rows) == 1


def test_a_proposal_guesses_trade_columns_only_for_an_account_that_holds_instruments():
    """S1.3.2: the action, symbol, quantity, price and fees are guessed only for an account
    that holds instruments; for any other they are left unchosen, as a column not found is."""
    data = (
        b"Date,Action,Symbol,Quantity,Price,Fees,Amount,Description\n"
        b"2026-01-05,Buy,VTI,10,250.00,0,-2500.00,Bought\n"
    )
    plain = {
        "delimiter": ",",
        "skipRows": 0,
        "negateAmounts": False,
        "date": "Date",
        "amount": "Amount",
        "debit": None,
        "credit": None,
        "payee": "Description",
        "memo": None,
        "balance": None,
        "id": None,
        "action": None,
        "symbol": None,
        "quantity": None,
        "price": None,
        "fees": None,
        "dateFormat": "%Y-%m-%d",
    }
    assert csvfile.propose(data)["mapping"] == plain
    assert csvfile.propose(data, trades=True)["mapping"] == {
        **plain,
        "action": "Action",
        "symbol": "Symbol",
        "quantity": "Quantity",
        "price": "Price",
        "fees": "Fees",
    }


def test_a_proposals_preview_is_its_first_eight_rows():
    rows = [f"2026-09-{d:02},Shop {d},-{d}.00\n" for d in range(1, 11)]
    p = csvfile.propose(("Date,Description,Amount\n" + "".join(rows)).encode())
    assert p["sample"] == [r.strip().split(",") for r in rows[:8]]


def test_a_proposals_date_format_is_read_from_the_rows_that_reach_the_date_column():
    """A total row short of the date column is passed over, not read as a date."""
    data = b"Description,Amount,Date\nCoffee,4.50,2026-09-02\nTotal,4.50\n"
    assert csvfile.propose(data)["mapping"]["dateFormat"] == "%Y-%m-%d"


def test_a_semicolon_csv_is_read_by_its_own_delimiter():
    data = b"Date;Description;Amount\n2026-09-02;Coffee, large;-4.50\n"
    m = csvfile.propose(data)["mapping"]
    assert (m["delimiter"], m["date"], m["payee"], m["amount"]) == (
        ";",
        "Date",
        "Description",
        "Amount",
    )
    p = csvfile.read(data, m)
    assert [(r.date, r.payee, r.amount) for r in p.rows] == [
        (dt.date(2026, 9, 2), "Coffee, large", D("-4.50"))
    ]


def test_csv_reads_with_its_mapping():
    p = csvfile.read(CSV, csvfile.propose(CSV)["mapping"])
    assert [r.amount for r in p.rows] == [D("3120.00"), D("-142.18"), D("-4.50")]
    assert p.rows[2].runningBalance == D("3973.32")
    assert (p.coveredFrom, p.coveredTo) == (dt.date(2026, 9, 1), dt.date(2026, 9, 5))


@pytest.mark.parametrize(
    "text, value",
    [
        ("$1,234.56", D("1234.56")),
        ("(12.00)", D("-12")),
        ("12.00-", D("-12")),
        ("1.234,56", D("1234.56")),
        ("−7.25", D("-7.25")),
        ("12.00 USD", D("12.00")),
        ("1 234.56", D("1234.56")),
        ("", None),
        ("-", None),
        ("--", None),
    ],
)
def test_amounts_as_banks_write_them(text, value):
    assert csvfile.amount(text) == value


def test_an_amount_with_anything_but_its_figure_left_is_refused():
    with pytest.raises(ReadError, match=r"^'4\.50X' is not an amount$"):
        csvfile.amount("4.50X")


@pytest.mark.parametrize("text", ["(12.00", "12.00)", " (12.00 "])
def test_an_amounts_bracket_without_its_pair_is_refused(text):
    """A bracket says a negative amount only with its pair: one alone is not an amount."""
    with pytest.raises(ReadError) as refused:
        csvfile.amount(text)
    assert str(refused.value) == f"{text!r} is not an amount"


def test_card_exports_with_positive_spending():
    data = b"Date,Description,Amount\n2026-09-02,Coffee,4.50\n2026-09-03,Refund,-10.00\n"
    m = csvfile.propose(data)["mapping"]
    m["negateAmounts"] = True
    p = csvfile.read(data, m)
    assert [r.amount for r in p.rows] == [D("-4.50"), D("10.00")]


def test_trade_history_csv():
    data = (
        b"Date,Action,Symbol,Quantity,Price,Fees,Amount\n"
        b"2026-01-05,Buy,VTI,10,250.00,0,-2500.00\n"
        b"2026-06-30,Dividend,VTI,,,,18.40\n"
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    assert m["symbol"] == "Symbol" and m["action"] == "Action"
    p = csvfile.read(data, m)
    assert [r.kind for r in p.rows] == ["buy", "dividend"]
    assert p.rows[0].quantity == D(10) and "VTI" in p.securities


def test_bad_rows_name_their_row():
    data = b"Date,Description,Amount\n2026-09-02,Coffee,4.50\nyesterday,Tea,3.00\n"
    m = csvfile.propose(data)["mapping"]
    m["dateFormat"] = "%Y-%m-%d"
    with pytest.raises(ReadError, match="Row 3"):
        csvfile.read(data, m)


def test_a_csv_that_cant_be_read_says_why():
    """S1.3.2: a file that isn't text, text in no encoding read here, an empty file, a file with
    nothing below its header, a column the mapping names that isn't there, and an amount that
    isn't one, named by its row."""
    with pytest.raises(ReadError, match=r"^This is not a text file\.$"):
        csvfile.decode(b"Date\x00,Amount\n")
    with pytest.raises(ReadError, match=r"^The file's text cannot be read\.$"):
        csvfile.decode(b"Date,Payee\n\x81\x8d\x8f\xff\n")
    assert csvfile.decode("Date,Payee\nCafé\n".encode("cp1252")) == "Date,Payee\nCafé\n"
    with pytest.raises(ReadError, match=r"^The file is empty\.$"):
        csvfile.propose(b"")
    data = b"Date,Description,Amount\n2026-09-02,Coffee,4.50\n"
    m = csvfile.propose(data)["mapping"]
    with pytest.raises(ReadError, match=r"^The file has no rows below its header\.$"):
        csvfile.read(b"Account 4821\n", {**m, "skipRows": 1})
    assert csvfile.read(b"Date,Description,Amount\n", m).rows == [], "a header alone adds nothing"
    with pytest.raises(ReadError, match="no column called 'Amount'"):
        csvfile.read(b"Date,Description,Total\n2026-09-02,Coffee,4.50\n", m)
    with pytest.raises(ReadError, match=r"Row 2: 'four fifty' is not an amount"):
        csvfile.read(b"Date,Description,Amount\n2026-09-02,Coffee,four fifty\n", m)
    with pytest.raises(ReadError, match="Must choose the date column"):
        csvfile.read(data, {**m, "date": None})


def test_a_mapping_names_each_column_it_lacks_at_its_field():
    """S1.3.2, R3.11: no date column, no date format, no amount (nor debit and credit), and no
    description (nor symbol), each refused at its field in its words."""
    assert csvfile.check_mapping({}) == [
        ("date", "Must choose the date column."),
        ("dateFormat", "Must choose how the dates are written."),
        ("amount", "Must choose the amount column, or the debit and credit columns."),
        ("payee", "Must choose the description or payee column."),
    ]
    whole = {"date": "D", "dateFormat": "%Y-%m-%d", "debit": "Out", "symbol": "S"}
    assert csvfile.check_mapping(whole) == []
    credit = {"date": "D", "dateFormat": "%Y-%m-%d", "credit": "In", "payee": "P"}
    assert csvfile.check_mapping(credit) == [], "a credit column alone is an amount"


def test_a_csv_row_without_a_date_is_passed_over():
    data = b"Date,Description,Amount\n2026-09-02,Coffee,4.50\n,Subtotal,4.50\n"
    p = csvfile.read(data, csvfile.propose(data)["mapping"])
    assert [r.payee for r in p.rows] == ["Coffee"]


def test_a_csv_proposal_without_a_date_column_starts_at_the_top():
    """No row in the first 15 names a date: the header is taken as the first row, and no
    date column is proposed."""
    data = b"When,Payee,Amount\n2026-09-02,Coffee,4.50\n"
    p = csvfile.propose(data)
    assert p["mapping"]["skipRows"] == 0 and p["mapping"]["date"] is None


def test_a_csv_proposal_with_an_amount_column_drops_debit_and_credit():
    data = b"Date,Description,Amount,Debit,Credit\n2026-09-02,Coffee,-4.50,4.50,\n"
    m = csvfile.propose(data)["mapping"]
    assert (m["amount"], m["debit"], m["credit"]) == ("Amount", None, None)
    for other in (b"Debit", b"Credit"):
        data = b"Date,Description,Amount," + other + b"\n2026-09-02,Coffee,-4.50,4.50\n"
        m = csvfile.propose(data)["mapping"]
        assert (m["amount"], m["debit"], m["credit"]) == ("Amount", None, None), other


def test_a_cash_foreign_tax_row_is_money_out():
    data = (
        b"Date,Action,Symbol,Description,Amount\n"
        b"2026-06-30,Foreign Tax Paid,,Withheld,3.10\n"
        b"2026-06-30,Foreign Tax Paid,VXUS,Withheld,2.00\n"
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    p = csvfile.read(data, m)
    assert [(r.kind, r.amount) for r in p.rows] == [
        ("foreign-tax", D("-3.10")),
        ("foreign-tax", D("-2.00")),
    ]


SCHWAB_HEAD = b'"Date","Action","Symbol","Description","Quantity","Price","Fees & Comm","Amount"\n'


def test_a_schwab_csvs_capital_gain_distributions_are_typed_as_the_1099_div_reports_them():
    """S2.5: a fund's *Long Term Cap Gain* is a capital-gain distribution (1099-DIV box 2a), and
    its *Short Term Cap Gain* an ordinary dividend (box 1a), as the ledger records one; neither
    is read as a deposit by its sign (#774)."""
    data = SCHWAB_HEAD + (
        b'"12/15/2026","Long Term Cap Gain","SWPPX","SCHWAB S&P 500 INDEX","","","","$41.20"\n'
        b'"12/15/2026","Short Term Cap Gain","SWPPX","SCHWAB S&P 500 INDEX","","","","$3.05"\n'
        b'"12/16/2026","Cash Dividend","SCHD","SCHWAB US DIVIDEND EQUITY ETF","","","","$9.10"\n'
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    assert (m["action"], m["symbol"], m["amount"]) == ("Action", "Symbol", "Amount")
    p = csvfile.read(data, m)
    assert [(r.kind, r.amount, r.security, r.dividendType) for r in p.rows] == [
        ("capital-gain", D("41.20"), "SWPPX", "capital-gain"),
        ("dividend", D("3.05"), "SWPPX", "ordinary"),
        ("dividend", D("9.10"), "SCHD", None),
    ]


def test_a_schwab_csvs_dividends_and_reinvested_distributions_keep_their_1099_div_types():
    """S2.5: a dividend is typed as the 1099-DIV reports it: *Qualified Dividend* and *Qual Div
    Reinvest* qualified, *Non-Qualified Div* ordinary, and a reinvested *Long Term Cap Gain* a
    capital-gain distribution, a *Short Term Cap Gain* an ordinary dividend; a plain *Cash
    Dividend* and *Reinvest Dividend* have no type. Schwab writes a reinvestment's shares as a
    *Reinvest Shares* row of its own, so a reinvested distribution's row is its income, and the
    shares row the buy, carrying none (#786)."""
    name = "SCHWAB US DIVIDEND EQUITY ETF"
    data = (
        SCHWAB_HEAD
        + "".join(
            f'"12/{day}/2026","{action}","{symbol}","{name}","{qty}","{price}","","{amount}"\n'
            for day, action, symbol, qty, price, amount in [
                (10, "Qualified Dividend", "SCHD", "", "", "$20.00"),
                (10, "Non-Qualified Div", "SCHD", "", "", "$1.10"),
                (11, "Cash Dividend", "SCHD", "", "", "$9.10"),
                (12, "Qual Div Reinvest", "SCHD", "", "", "$87.42"),
                (12, "Reinvest Shares", "SCHD", "3.0442", "$28.72", "-$87.42"),
                (13, "Reinvest Dividend", "SCHD", "", "", "$5.00"),
                (15, "Long Term Cap Gain Reinvest", "SWPPX", "", "", "$41.20"),
                (15, "Short Term Cap Gain Reinvest", "SWPPX", "", "", "$3.05"),
                (15, "Reinvest Shares", "SWPPX", "0.3222", "$137.33", "-$44.25"),
            ]
        ).encode()
    )
    p = csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
    got = [(r.kind, r.amount, r.security, r.quantity, r.dividendType) for r in p.rows]
    assert got == [
        ("dividend", D("20.00"), "SCHD", None, "qualified"),
        ("dividend", D("1.10"), "SCHD", None, "ordinary"),
        ("dividend", D("9.10"), "SCHD", None, None),
        ("dividend", D("87.42"), "SCHD", None, "qualified"),
        ("reinvest", D("-87.42"), "SCHD", D("3.0442"), None),
        ("dividend", D("5.00"), "SCHD", None, None),
        ("dividend", D("41.20"), "SWPPX", None, "capital-gain"),
        ("dividend", D("3.05"), "SWPPX", None, "ordinary"),
        ("reinvest", D("-44.25"), "SWPPX", D("0.3222"), None),
    ]


def test_a_reinvested_distribution_written_with_its_shares_is_its_income_and_the_buy():
    """S2.5: a reinvested distribution written as one row with the shares it bought is read as
    an OFX file's is: its income, typed, under the row's id with `-in`, then the buy, carrying
    none, with the row's id, shares, price and running balance."""
    data = (
        b"Date,Id,Action,Symbol,Quantity,Price,Amount,Balance\n"
        b"2026-12-15,R1,Long Term Cap Gain Reinvest,SWPPX,0.3,137.33,41.20,0.00\n"
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    assert (m["id"], m["balance"]) == ("Id", "Balance")
    day = dt.date(2026, 12, 15)
    assert csvfile.read(data, m).rows == [
        Row(day, "dividend", D("41.20"), "R1-in", security="SWPPX", dividendType="capital-gain"),
        Row(
            day,
            "reinvest",
            D("-41.20"),
            "R1",
            security="SWPPX",
            quantity=D("0.3"),
            price=D("137.33"),
            runningBalance=D("0.00"),
        ),
    ]


def test_a_reinvested_distributions_income_keeps_its_rows_description_and_memo():
    """S2.5: a reinvested distribution's income row carries the row's description and memo.
    Written without shares (as Schwab writes it, the shares a row of their own), the row is its
    income alone: under the row's own id, with its running balance. Written with its shares,
    it is the income, under the row's id with `-in` (none when the row has none), then the
    buy, which keeps the running balance: the last of the two."""
    data = (
        b"Date,Id,Action,Symbol,Description,Memo,Quantity,Price,Amount,Balance\n"
        b"2026-12-15,R1,Qual Div Reinvest,SCHD,SCHWAB US DIVIDEND,Dec payout,,,87.42,500.00\n"
        b"2026-12-16,,Long Term Cap Gain Reinvest,SWPPX,SCHWAB S&P 500,Year end,0.3,137.33,"
        b"41.20,541.20\n"
    )
    m = {"date": "Date", "dateFormat": "%Y-%m-%d", "id": "Id", "action": "Action",
         "symbol": "Symbol", "payee": "Description", "memo": "Memo", "quantity": "Quantity",
         "price": "Price", "amount": "Amount", "balance": "Balance"}  # fmt: skip
    day, next_day = dt.date(2026, 12, 15), dt.date(2026, 12, 16)
    words = {"payee": "SCHWAB S&P 500", "memo": "Year end", "security": "SWPPX"}
    assert csvfile.read(data, m).rows == [
        Row(
            day,
            "dividend",
            D("87.42"),
            "R1",
            payee="SCHWAB US DIVIDEND",
            memo="Dec payout",
            security="SCHD",
            dividendType="qualified",
            runningBalance=D("500.00"),
        ),
        Row(next_day, "dividend", D("41.20"), None, **words, dividendType="capital-gain"),
        Row(
            next_day,
            "reinvest",
            D("-41.20"),
            None,
            **words,
            quantity=D("0.3"),
            price=D("137.33"),
            runningBalance=D("541.20"),
        ),
    ]


def test_a_csv_rows_kind_without_action_words_is_its_amounts_sign_and_a_0_its_columns():
    """S1.3.2, R3.11: a row whose action names no kind is a deposit above 0 and a withdrawal
    below; a $0 row is a deposit only when written in the credit column alone, so one with no
    column to say (a single amount column) is a withdrawal."""
    assert [csvfile._kind(None, D(v)) for v in ("0.01", "-0.01", "0")] == [
        "deposit",
        "withdrawal",
        "withdrawal",
    ]
    assert [csvfile._kind("", D(0), side) for side in (1, -1, 0)] == [
        "deposit",
        "withdrawal",
        "withdrawal",
    ]
    assert csvfile._kind("Bought", D(0), 1) == "buy"


def test_a_transfer_naming_an_instrument_and_a_quantity_moves_shares_by_its_sign():
    """S1.3.2: a transfer row that names an instrument and a quantity moves shares, in for a
    positive quantity and out for a negative one, with no cash whatever amount it writes; one
    naming no instrument, or no quantity, is a transfer of cash."""
    data = SCHWAB_HEAD + (
        b'"10/01/2026","Security Transfer","VTI","VANGUARD TOTAL STOCK MKT ETF","10","","",""\n'
        b'"10/02/2026","Security Transfer","SCHD","SCHWAB US DIVIDEND EQUITY ETF","-4","","",'
        b'"$0.00"\n'
        b'"10/03/2026","MoneyLink Transfer","","Tfr JOINT HOUSEHOLD","","","","$1,500.00"\n'
        b'"10/04/2026","Internal Transfer","XYZ","Tfr IRA","","","","-$20.00"\n'
        # Exactly one share is still a positive quantity: in.
        b'"10/05/2026","Security Transfer","VTI","VANGUARD TOTAL STOCK MKT ETF","1","","",""\n'
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    assert (m["action"], m["symbol"], m["quantity"]) == ("Action", "Symbol", "Quantity")
    p = csvfile.read(data, m)
    assert [(r.kind, r.amount, r.security, r.quantity) for r in p.rows] == [
        ("transfer-in", D(0), "VTI", D(10)),
        ("transfer-out", D(0), "SCHD", D(4)),
        ("transfer", D("1500.00"), None, None),
        ("transfer", D("-20.00"), None, None),
        ("transfer-in", D(0), "VTI", D(1)),
    ]
    assert set(p.securities) == {"VTI", "SCHD"}


def test_a_reinvested_dividend_is_income_once_and_a_buy_with_none():
    # S2.5: a dividend row carries the income; the buy carries none, so the income panel
    # counts $100 as $100 of 1099-DIV, never $200.
    p = ofx.read((FIX / "reinvest.ofx").read_bytes())
    got = [(r.kind, r.amount, r.dividendType) for r in p.rows]
    assert got == [("dividend", D("100.00"), "ordinary"), ("reinvest", D("-100.00"), None)]
    assert p.rows[1].quantity == D("0.4") and p.rows[1].price == D("250.00")


@pytest.mark.parametrize(
    "symbol, cls",
    [
        ("FXAIX", "mutual-fund"),
        ("SWVXX", "mutual-fund"),
        ("VTI", "equity"),
        ("BRK.B", "equity"),
        ("GOOGL", "equity"),
        ("912828ZT0", "other"),
        ("TARGET 2045 TRUST", "other"),
    ],
)
def test_a_csv_security_is_classed_by_its_symbols_shape(symbol, cls):
    """Five letters ending in X is a fund; any other ticker a listed share, which the
    price sources fetch; anything else isn't known."""
    from moolakata.store.repos.ledger import class_by_symbol

    assert class_by_symbol(symbol) == cls


def test_a_trades_cash_follows_its_action():
    """A buy's cash goes out and a sale's comes in, whatever sign the file writes;
    shares moved in or out move no cash; the account's own currency is cash."""
    data = (
        b"Date,Action,Symbol,Quantity,Amount\n"
        b"2026-09-01,Deposit,USD,1000,1000.00\n"
        b"2026-09-02,Buy,BTC,0.01,600.00\n"
        b"2026-09-03,Sell,BTC,0.005,-310.00\n"
        b"2026-09-04,Receive,ETH,1,2500.00\n"
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    m["payee"] = "Action"
    p = csvfile.read(data, m)
    got = [(r.kind, r.amount, r.security) for r in p.rows]
    assert got == [
        ("deposit", D("1000.00"), None),
        ("buy", D("-600.00"), "BTC"),
        ("sell", D("310.00"), "BTC"),
        ("transfer-in", D(0), "ETH"),
    ]


def test_notes_below_a_csvs_rows_are_left_out():
    """The rows end at the first blank line after them; a blank line between the
    header and the first row doesn't end them."""
    data = (
        b"Date,Description,Amount\n\n2026-09-01,Pay,100.00\n2026-09-02,Shop,-10.00\n\n"
        b'"Downloaded 10/01/2026 9:14 am"\n"Not for distribution."\n'
    )
    assert csvfile.looks_like_csv(data)
    proposal = csvfile.propose(data)
    assert proposal["trailer"] == 2 and len(proposal["sample"]) == 2
    assert [r.payee for r in csvfile.read(data, proposal["mapping"]).rows] == ["Pay", "Shop"]


def test_a_blank_line_after_a_csvs_first_row_ends_its_rows():
    """S1.3.2: the rows end at the first blank line below them, even after one row."""
    data = b"Date,Description,Amount\n2026-09-01,Pay,100.00\n\nExported 10/01/2026,by,web\n"
    proposal = csvfile.propose(data)
    assert proposal["trailer"] == 1
    assert proposal["sample"] == [["2026-09-01", "Pay", "100.00"]]
    assert [r.payee for r in csvfile.read(data, proposal["mapping"]).rows] == ["Pay"]


def test_a_single_days_rows_keep_their_order_when_the_balances_dont_tell():
    """Rows that chain neither way, or have no balances, stay in the file's order."""
    data = (
        b"Date,Description,Amount,Balance\n2026-09-01,One,-1.00,50.00\n2026-09-01,Two,-2.00,70.00\n"
    )
    assert [r.payee for r in csvfile.read(data, csvfile.propose(data)["mapping"]).rows] == [
        "One",
        "Two",
    ]
    bare = b"Date,Description,Amount\n2026-09-01,One,-1.00\n2026-09-01,Two,-2.00\n"
    assert [r.payee for r in csvfile.read(bare, csvfile.propose(bare)["mapping"]).rows] == [
        "One",
        "Two",
    ]


def _order(rows: bytes) -> list[str]:
    data = b"Date,Description,Amount,Balance\n" + rows
    return [r.payee for r in csvfile.read(data, csvfile.propose(data)["mapping"]).rows]


def test_a_csvs_rows_are_read_oldest_first_by_their_first_and_last_dates_then_their_balances():
    """S1.11.2: a file whose last row is older than its first is newest first, two rows
    included; when its first and last rows are of the same day the running balances tell (each
    row's balance, less its amount, is the next one's), whatever the rows between say; a file
    whose first row is older than its last is kept in its order, whatever the balances say."""
    assert _order(b"2026-09-02,Lunch,-12.00,968.00\n2026-09-01,Groceries,-15.00,980.00\n") == [
        "Groceries",
        "Lunch",
    ]
    assert _order(b"2026-09-01,Lunch,-12.00,968.00\n2026-09-01,Coffee,-5.00,980.00\n") == [
        "Coffee",
        "Lunch",
    ]
    chained_up = (
        b"2026-09-02,One,-1.00,50.00\n2026-09-01,Two,-2.00,51.00\n2026-09-02,Three,-3.00,53.00\n"
    )
    assert _order(chained_up) == ["Three", "Two", "One"]
    oldest_first = (
        b"2026-09-01,One,-1.00,50.00\n2026-09-02,Two,-2.00,51.00\n2026-09-02,Three,-3.00,53.00\n"
    )
    assert _order(oldest_first) == ["One", "Two", "Three"]


def test_a_single_days_rows_whose_balances_chain_both_ways_keep_their_order():
    """S1.11.2: when each row's balance follows from the one above it by its own amount and
    from the one below it by the other's, the balances can't tell the order, and the file's is
    kept."""
    assert _order(b"2026-09-01,Refund,5.00,100.00\n2026-09-01,Charge,-5.00,95.00\n") == [
        "Refund",
        "Charge",
    ]


def test_only_neighboring_rows_that_both_have_a_balance_chain():
    """S1.11.2: a row without a running balance is left out of the chain, and its neighbors'
    balances still tell the order."""
    assert _order(
        b"2026-09-01,One,-1.00,50.00\n2026-09-01,Two,-2.00,51.00\n2026-09-01,Three,-3.00,\n"
    ) == ["Three", "Two", "One"]


def test_a_bank_csvs_rows_are_read_whole():
    """S1.3.2: each row's date, amount, description, memo and id; a row's kind is a deposit
    when its amount is above 0 and a withdrawal otherwise, a written 0.00 staying a $0
    transaction; a row without a date is passed over wherever it is, and cells past a short
    row's end are blank. A mapping without a delimiter reads by commas."""
    data = (
        b"Date,Description,Amount,Memo,Transaction ID\n"
        b"2026-09-01,Payroll,1.00,September,T1\n"
        b"2026-09-02,Kroger,-142.18,,T2\n"
        b",Subtotal,-141.18,,\n"
        b"2026-09-03,Interest,0.50,,\n"
        b"2026-09-04,Adjustment,0.00,,T4\n"
        b"2026-09-06,Short,-2.00\n"
    )
    m = csvfile.propose(data)["mapping"]
    assert (m["delimiter"], m["memo"], m["id"]) == (",", "Memo", "Transaction ID")
    want = [
        Row(dt.date(2026, 9, 1), "deposit", D("1.00"), "T1", "Payroll", "September"),
        Row(dt.date(2026, 9, 2), "withdrawal", D("-142.18"), "T2", "Kroger", ""),
        Row(dt.date(2026, 9, 3), "deposit", D("0.50"), None, "Interest", ""),
        Row(dt.date(2026, 9, 4), "withdrawal", D("0.00"), "T4", "Adjustment", ""),
        Row(dt.date(2026, 9, 6), "withdrawal", D("-2.00"), None, "Short", None),
    ]
    assert csvfile.read(data, m).rows == want
    assert csvfile.read(data, {**m, "delimiter": None}).rows == want
    del m["delimiter"]
    assert csvfile.read(data, m).rows == want


def test_a_0_row_of_a_debit_and_credit_file_takes_its_columns_kind():
    """S1.3.2: a written 0.00 is a $0 transaction; in a file of debit and credit columns its
    column says which: a deposit when written as a credit alone, a withdrawal as a debit or as
    both. A card's file read with its amounts turned turns the columns too."""
    data = (
        b"Date,Description,Debit,Credit\n"
        b"2026-09-01,Rebate,,0.00\n"
        b"2026-09-02,Fee waived,0.00,\n"
        b"2026-09-03,Adjustment,0.00,0.00\n"
    )
    m = csvfile.propose(data)["mapping"]
    assert (m["debit"], m["credit"]) == ("Debit", "Credit")
    assert [(r.kind, r.amount) for r in csvfile.read(data, m).rows] == [
        ("deposit", D(0)),
        ("withdrawal", D(0)),
        ("withdrawal", D(0)),
    ]
    turned = csvfile.read(data, {**m, "negateAmounts": True}).rows
    assert [r.kind for r in turned] == ["withdrawal", "deposit", "withdrawal"]


def test_a_trade_historys_rows_are_read_whole():
    """S1.3.2: a trade's cash takes its action's sign (a buy's and a fee's out), shares or
    coins moved in or out and coins received as income move no cash (S8.5), and the account's
    own currency is cash. A row's symbol is a security when it trades it, never for a deposit,
    a withdrawal, a fee or a transfer of cash, nor for a cash row without one; its price, and
    its fees as a positive figure (none for 0), are read."""
    data = (
        b"Date,Action,Symbol,Quantity,Price,Fees,Amount,Description\n"
        b"2026-09-01,Buy,VTI,10,250.00,-1.30,2501.30,Bought\n"
        b"2026-09-02,Interest,,,,,0.40,Cash interest\n"
        b"2026-09-03,Interest,usd,,,,0.10,Sweep interest\n"
        b"2026-09-04,Fee,XYZ,,,,2.00,Advisory fee\n"
        b"2026-09-05,Deposit,XYZ,,,0,100.00,In\n"
        b"2026-09-06,Withdrawal,XYZ,,,,-50.00,Out\n"
        b"2026-09-07,Transfer,XYZ,5,,,0,Moved\n"
        b"2026-09-08,Send,BTC,0.01,,,-600.00,Sent\n"
        b"2026-09-09,Staking reward,ETH,0.1,,,25.00,Earned\n"
    )
    p = csvfile.read(data, csvfile.propose(data, trades=True)["mapping"])
    assert p.rows == [
        Row(
            dt.date(2026, 9, 1),
            "buy",
            D("-2501.30"),
            payee="Bought",
            security="VTI",
            quantity=D(10),
            price=D("250.00"),
            fees=D("1.30"),
        ),
        Row(dt.date(2026, 9, 2), "interest", D("0.40"), payee="Cash interest"),
        Row(dt.date(2026, 9, 3), "interest", D("0.10"), payee="Sweep interest"),
        Row(dt.date(2026, 9, 4), "fee", D("-2.00"), payee="Advisory fee"),
        Row(dt.date(2026, 9, 5), "deposit", D("100.00"), payee="In"),
        Row(dt.date(2026, 9, 6), "withdrawal", D("-50.00"), payee="Out"),
        Row(dt.date(2026, 9, 7), "transfer-in", D(0), payee="Moved", security="XYZ", quantity=D(5)),
        Row(
            dt.date(2026, 9, 8),
            "transfer-out",
            D(0),
            payee="Sent",
            security="BTC",
            quantity=D("0.01"),
        ),
        Row(dt.date(2026, 9, 9), "reward", D(0), payee="Earned", security="ETH", quantity=D("0.1")),
    ]
    assert p.securities == {
        s: Security(key=s, symbol=s, name=None, instrumentClass="other")
        for s in ("VTI", "XYZ", "BTC", "ETH")
    }


def test_a_trade_rows_action_that_names_no_kind_reads_as_cash_by_its_amounts_sign():
    """S1.3.2: a row of a trade history whose action is blank or names none of the known words
    (a broker's *Journal*) is cash, read as a bank row is: a deposit above 0, a withdrawal
    otherwise, a written 0.00 included."""
    data = (
        b"Date,Action,Symbol,Amount,Description\n"
        b"2026-09-01,Journal,,1.00,In\n"
        b"2026-09-02,Journal,,0.00,Nothing\n"
        b"2026-09-03,Journal,XYZ,-0.01,Out\n"
        b"2026-09-04,,,25.00,Unnamed\n"
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    assert (m["action"], m["symbol"]) == ("Action", "Symbol")
    assert csvfile.read(data, m).rows == [
        Row(dt.date(2026, 9, 1), "deposit", D("1.00"), payee="In"),
        Row(dt.date(2026, 9, 2), "withdrawal", D(0), payee="Nothing"),
        Row(dt.date(2026, 9, 3), "withdrawal", D("-0.01"), payee="Out"),
        Row(dt.date(2026, 9, 4), "deposit", D("25.00"), payee="Unnamed"),
    ]


@pytest.mark.parametrize(
    "row",
    [
        b"2026-09-01,Journal,XYZ,10,0.00\n",
        b"2026-09-01,Cash in Lieu,XYZ,0.5,12.34\n",
        b"2026-09-01,,XYZ,5,0.00\n",
    ],
)
def test_a_row_moving_shares_whose_action_names_no_kind_is_refused_naming_it(row):
    """S1.3.2, R3.11: a row that names an instrument and a quantity moves shares, and only its
    action says how; one whose action names none of the known words (or none at all) can't be
    read as cash with the shares left out, so the file is refused, naming the row and its
    action, as an option's row that doesn't say whether it opens or closes is (#729)."""
    data = b"Date,Action,Symbol,Quantity,Amount\n" + row
    m = csvfile.propose(data, trades=True)["mapping"]
    assert (m["action"], m["symbol"], m["quantity"]) == ("Action", "Symbol", "Quantity")
    with pytest.raises(ReadError) as refused:
        csvfile.read(data, m)
    _, action, symbol, quantity, _ = row.decode().split(",")
    assert str(refused.value) == (
        f"Row 2: {symbol} moves {quantity}, and its action ({action or 'blank'}) does not say "
        "how (Buy, Sell, Reinvest, Transfer, Split). Record it on Positions, or fix the file's "
        "action."
    )


def test_an_action_column_names_a_rows_kind_without_a_symbol_column():
    """S1.3.2: for an account that holds instruments the action column is one the owner names;
    a cash row's kind follows it whether or not the file has a symbol column, as it does for a
    row whose symbol cell is blank (#721)."""
    data = (
        b"Date,Type,Description,Amount\n"
        b"2026-09-01,Interest,Cash interest,0.40\n"
        b"2026-09-02,Foreign Tax Paid,Withheld,3.10\n"
    )
    m = csvfile.propose(data, trades=True)["mapping"]
    assert (m["action"], m["symbol"]) == ("Type", None)
    assert [(r.kind, r.amount) for r in csvfile.read(data, m).rows] == [
        ("interest", D("0.40")),
        ("foreign-tax", D("-3.10")),
    ]


@pytest.mark.parametrize(
    "data",
    [
        b"Date,Description,Amount\n2026-09-01,Pay,100.00\n2026-09-02,Pending,\n",
        b"Date,Description,Amount\n2026-09-01,Pay,100.00\n2026-09-02,Pending\n",
        b"Date,Description,Debit,Credit\n2026-09-01,Pay,,100.00\n2026-09-02,Pending,,\n",
    ],
    ids=["blank", "missing", "debit-and-credit-blank"],
)
def test_a_bank_row_without_an_amount_is_refused_naming_it(data):
    """R3.11: a blank is never read as 0. A bank row's kind is its amount's sign (S1.3.2), and
    a blank has none: a row with no amount (its cell blank, past a short row's end, or both its
    debit and credit blank) refuses the file, naming the row, as an amount that doesn't read
    does. A written 0.00 stays a $0 transaction (#725)."""
    with pytest.raises(ReadError) as refused:
        csvfile.read(data, csvfile.propose(data)["mapping"])
    assert str(refused.value) == "Row 3: the amount is required for a cash row."


def test_a_comma_that_cant_group_thousands_is_the_decimal_point():
    """A comma groups thousands only before three digits; one before any other count can only
    be the decimal point, as it is in `1.234,56`. A semicolon-split file writes its small
    amounts so (#722)."""
    assert csvfile.amount("4,50") == D("4.50")
    assert csvfile.amount("-1234,5") == D("-1234.5")
    assert csvfile.amount("1,2345") == D("1.2345")
    assert csvfile.amount("1,234") == D("1234")
    assert csvfile.amount("12,345,678") == D("12345678")


def test_an_ofx_date_not_written_as_a_date_is_none():
    from moolakata.importers.ofx import _raw

    assert _raw("20260930200000[-5:EST]") == dt.date(2026, 9, 30)
    assert _raw("") is None and _raw("2026-09") is None


def test_an_ofx_brokers_other_actions_and_securities():
    """S1.3.2: shares moved in and out, a return of capital, an expense and margin interest as
    fees, a long-term gain, interest and a 2-for-1 split; a journal between sub-accounts is no
    row. A fund named a money market is one, an option without an OCC ticker keeps the file's,
    and a file without its institution's name has none."""
    p = ofx.read((FIX / "actions.ofx").read_bytes())
    assert p.institution is None and p.accountNumber == "X7654321"
    got = [(r.kind, r.amount, r.quantity, r.dividendType) for r in p.rows]
    assert got == [
        ("transfer-in", D(0), D(5), None),
        ("transfer-out", D(0), D(2), None),
        ("return-of-capital", D("12.00"), None, None),
        ("fee", D("-3.00"), None, None),
        ("fee", D("-4.00"), None, None),
        ("capital-gain", D("40.00"), None, "capital-gain"),
        ("interest", D("2.00"), None, None),
        ("split", D(0), None, None),
    ]
    assert p.rows[-1].splitRatio == D(2)
    assert p.securities["31617H102"].instrumentClass == "money-market"
    opt = p.securities["OPT1"]
    assert (opt.symbol, opt.instrumentClass, opt.multiplier) == ("XYZ OPTION", "option", 100)
    assert p.positions == [] and p.balances == []


def test_an_ofx_file_without_its_lists_reads_as_empty():
    """S1.3.2: a bank statement with no transaction list is its balance alone; a broker's with
    no transaction list, or no securities list, or an empty one, has none of them."""
    bank = (FIX / "bank.ofx").read_bytes()
    start, end = bank.index(b"<BANKTRANLIST>"), bank.index(b"</BANKTRANLIST>")
    p = ofx.read(bank[:start] + bank[end + len(b"</BANKTRANLIST>") :])
    assert p.rows == [] and p.balances == [(dt.date(2026, 9, 30), D("5629.09"))]
    assert (p.coveredFrom, p.coveredTo) == (None, None)
    broker = (FIX / "actions.ofx").read_bytes()
    start, end = broker.index(b"<INVTRANLIST>"), broker.index(b"</INVTRANLIST>")
    bare = broker[:start] + broker[end + len(b"</INVTRANLIST>") :]
    seclist = bare[bare.index(b"<SECLISTMSGSRSV1>") : bare.index(b"</OFX>")]
    p = ofx.read(bare.replace(seclist, b""))
    assert (p.rows, p.securities, p.accountKind) == ([], {}, "investment")
    empty = b"<SECLISTMSGSRSV1><SECLIST></SECLIST></SECLISTMSGSRSV1>\n"
    assert ofx.read(bare.replace(seclist, empty)).securities == {}


def test_an_ofx_file_of_no_statement_or_of_several_is_refused():
    """S1.3.2: one account's statement at a time."""
    bank = (FIX / "bank.ofx").read_bytes()
    start, end = bank.index(b"<BANKMSGSRSV1>"), bank.index(b"</OFX>")
    with pytest.raises(ReadError) as refused:
        ofx.read(bank[:start] + bank[end:])
    assert str(refused.value) == "The file holds no statement."
    block = bank[start + len(b"<BANKMSGSRSV1>") : bank.index(b"</BANKMSGSRSV1>")]
    twice = bank.replace(block, block + block.replace(b"<TRNUID>1", b"<TRNUID>2"))
    with pytest.raises(ReadError) as refused:
        ofx.read(twice)
    assert str(refused.value) == (
        "Only one account can be imported at a time, and this file holds statements for "
        "several: download each account on its own."
    )


def test_a_file_is_ofx_by_its_header_or_its_ofx_tag_in_its_first_2048_bytes():
    """S1.3.2: an OFX or QFX file is told by its `OFXHEADER` line (SGML) or its `<OFX>` tag
    (either version), in any case, within its first 2048 bytes; either alone is enough."""
    assert ofx.looks_like_ofx((FIX / "bank.ofx").read_bytes())
    assert ofx.looks_like_ofx(b"ofxheader:100\nDATA:OFXSGML\n")
    assert ofx.looks_like_ofx(b'<?xml version="1.0"?>\n<ofx><SIGNONMSGSRSV1>')
    assert not ofx.looks_like_ofx(b"Date,Amount\n2026-09-01,5.00\n")
    assert ofx.looks_like_ofx(b" " * 2043 + b"<OFX>")
    assert not ofx.looks_like_ofx(b" " * 2044 + b"<OFX>")


def test_an_ofx_dates_day_is_its_first_eight_digits_as_written():
    """S14.9.3: a date's day is the year, month and day the institution wrote first, whatever
    time or time zone follows; fewer than eight digits is no date of its own."""
    from moolakata.importers.ofx import _raw

    assert _raw("20261130") == dt.date(2026, 11, 30)
    assert _raw(" 20261130[-5:EST] ") == dt.date(2026, 11, 30)
    assert _raw("2026113") is None


def test_an_ofx_statements_period_and_balance_are_on_the_days_written():
    """S14.9.3: a statement's period and its balance's day are the days the bank wrote, never
    moved to the next by an evening's time in UTC."""
    data = (FIX / "bank.ofx").read_bytes()
    for tag, day in ((b"DTSTART", b"20260901"), (b"DTEND", b"20260930"), (b"DTASOF", b"20260930")):
        data = data.replace(b"<%s>%s" % (tag, day), b"<%s>%s230000[-5:EST]" % (tag, day))
    p = ofx.read(data)
    assert (p.coveredFrom, p.coveredTo) == (dt.date(2026, 9, 1), dt.date(2026, 9, 30))
    assert p.balances == [(dt.date(2026, 9, 30), D("5629.09"))]


def test_rows_sharing_a_fitid_are_each_on_their_own_day():
    """S14.9.3: a file may repeat a FITID; each such row keeps the day written on it, in the
    file's order."""
    data = (
        (FIX / "bank.ofx")
        .read_bytes()
        .replace(
            b"<DTPOSTED>20260903<TRNAMT>-142.18<FITID>20260903-1",
            b"<DTPOSTED>20260903230000[-5:EST]<TRNAMT>-142.18<FITID>SAME",
        )
        .replace(
            b"<DTPOSTED>20260910<TRNAMT>-1850.00<FITID>20260910-1",
            b"<DTPOSTED>20260910230000[-5:EST]<TRNAMT>-1850.00<FITID>SAME",
        )
    )
    p = ofx.read(data)
    assert [(r.fitId, r.date) for r in p.rows] == [
        ("20260901-1", dt.date(2026, 9, 1)),
        ("SAME", dt.date(2026, 9, 3)),
        ("SAME", dt.date(2026, 9, 10)),
        ("20260915-1", dt.date(2026, 9, 15)),
        ("20260930-1", dt.date(2026, 9, 30)),
    ]


def test_an_ofx_card_statement_is_read_as_a_cards():
    """S1.3.2: a credit card's statement (CCSTMTRS) is a card's, read as a bank's is."""
    data = (
        (FIX / "bank.ofx")
        .read_bytes()
        .replace(b"<BANKMSGSRSV1><STMTTRNRS>", b"<CREDITCARDMSGSRSV1><CCSTMTTRNRS>")
        .replace(b"</STMTTRNRS></BANKMSGSRSV1>", b"</CCSTMTTRNRS></CREDITCARDMSGSRSV1>")
        .replace(b"<STMTRS>", b"<CCSTMTRS>")
        .replace(b"</STMTRS>", b"</CCSTMTRS>")
        .replace(
            b"<BANKACCTFROM><BANKID>021000021<ACCTID>000123456789<ACCTTYPE>CHECKING</BANKACCTFROM>",
            b"<CCACCTFROM><ACCTID>4111000011112222</CCACCTFROM>",
        )
    )
    p = ofx.read(data)
    assert (p.accountKind, p.accountNumber) == ("card", "4111000011112222")
    assert [r.kind for r in p.rows] == [
        "deposit",
        "withdrawal",
        "withdrawal",
        "transfer",
        "interest",
    ]
    assert p.balances == [(dt.date(2026, 9, 30), D("5629.09"))]


def _bank(rows: bytes, start: bytes = b"20260901", end: bytes = b"20260930"):
    """A bank's OFX file whose transaction list, from `start` to `end`, is `rows`."""
    data = (FIX / "bank.ofx").read_bytes()
    first = data.index(b"<BANKTRANLIST>")
    last = data.index(b"</BANKTRANLIST>")
    head = b"<BANKTRANLIST><DTSTART>%s<DTEND>%s\n" % (start, end)
    return ofx.read(data[:first] + head + rows + data[last:])


def test_an_ofx_bank_statements_period_is_the_one_written_beyond_its_rows():
    """S1.3.2: a statement covers the period the bank wrote for it, though its first and last
    rows fall inside it."""
    p = _bank(
        b"<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260903<TRNAMT>5.00<FITID>R1</STMTTRN>\n",
        start=b"20260825",
        end=b"20261005",
    )
    assert (p.coveredFrom, p.coveredTo) == (dt.date(2026, 8, 25), dt.date(2026, 10, 5))


def _stmttrn(trntype: bytes, posted: bytes, amount: bytes, fitid: bytes, rest: bytes = b""):
    return b"<STMTTRN><TRNTYPE>%s<DTPOSTED>%s<TRNAMT>%s<FITID>%s%s</STMTTRN>\n" % (
        trntype,
        posted,
        amount,
        fitid,
        rest,
    )


def test_an_ofx_bank_statements_rows_are_read_whole():
    """S1.3.2: a bank's row is read with its kind from its type, or, for a type that names
    none, from its amount's sign (a deposit above 0, a withdrawal otherwise, a written 0.00
    included), on the day the bank wrote (S14.9.3), with its id, its name as its payee, and its
    memo."""
    p = _bank(
        _stmttrn(b"INT", b"20260902230000[-5:EST]", b"2.00", b"R1", b"<NAME>Bank<MEMO>Sweep")
        + _stmttrn(b"OTHER", b"20260903", b"0.50", b"R2")
        + _stmttrn(b"OTHER", b"20260904", b"0.00", b"R3")
        + _stmttrn(b"OTHER", b"20260905", b"-3.00", b"R4", b"<MEMO>Held")
    )
    assert p.rows == [
        Row(dt.date(2026, 9, 2), "interest", D("2.00"), "R1", payee="Bank", memo="Sweep"),
        Row(dt.date(2026, 9, 3), "deposit", D("0.50"), "R2"),
        Row(dt.date(2026, 9, 4), "withdrawal", D(0), "R3"),
        Row(dt.date(2026, 9, 5), "withdrawal", D("-3.00"), "R4", memo="Held"),
    ]


PAYEE = (
    b"<PAYEE><NAME>City Water<ADDR1>1 Main St<CITY>Kansas City<STATE>MO"
    b"<POSTALCODE>64106<PHONE>555-0100</PAYEE>"
)


def test_a_bank_rows_payee_is_its_payees_name_when_it_has_no_name():
    """S1.3.2: a bank's row names its payee by its NAME or, in its place, its PAYEE aggregate's
    name; either is the row's payee (#735)."""
    p = _bank(_stmttrn(b"PAYMENT", b"20260903", b"-40.00", b"R1", PAYEE))
    assert [r.payee for r in p.rows] == ["City Water"]


def test_a_brokers_cash_rows_payee_is_its_payees_name_when_it_has_no_name():
    """S1.3.2: a broker's cash row names its payee as a bank's row does (#735)."""
    rows = _broker(
        b"<INVBANKTRAN><STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260103<TRNAMT>-40.00<FITID>C1"
        + PAYEE
        + b"</STMTTRN><SUBACCTFUND>CASH</INVBANKTRAN>\n"
    )
    assert [r.payee for r in rows] == ["City Water"]


def test_a_bank_rows_date_is_the_one_written_whatever_its_fitid_holds():
    """S14.9.3: a bank's row is on the day the bank wrote, never moved by a time zone, for a
    FITID written with an entity (`&amp;`) as for any other (#728)."""
    p = _bank(
        b"<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260902230000[-5:EST]<TRNAMT>5.00"
        b"<FITID>R&amp;1</STMTTRN>\n"
    )
    assert [(r.fitId, r.date) for r in p.rows] == [("R&1", dt.date(2026, 9, 2))]


def _broker(rows: bytes) -> list[Row]:
    """The rows of a broker's OFX file whose transaction list is `rows`."""
    data = (FIX / "brokerage.ofx").read_bytes()
    start = data.index(b"<INVTRANLIST>")
    end = data.index(b"</INVTRANLIST>")
    head = b"<INVTRANLIST><DTSTART>20260101<DTEND>20260930\n"
    return ofx.read(data[:start] + head + rows + data[end:]).rows


def _sec(key: bytes) -> bytes:
    return b"<SECID><UNIQUEID>" + key + b"<UNIQUEIDTYPE>CUSIP</SECID>"


def test_an_ofx_brokers_cash_rows_are_read_whole():
    """S1.3.2: a broker's cash row is read as a bank's is: its kind from its type, or, for a
    type that names none, from its amount's sign (a deposit above 0, a withdrawal otherwise, a
    written 0.00 included), on the day the broker wrote (S14.9.3), with its id, payee and
    memo."""

    def cash(trntype: bytes, posted: bytes, amount: bytes, fitid: bytes, rest: bytes = b""):
        return (
            b"<INVBANKTRAN><STMTTRN><TRNTYPE>%s<DTPOSTED>%s<TRNAMT>%s<FITID>%s%s</STMTTRN>"
            b"<SUBACCTFUND>CASH</INVBANKTRAN>\n" % (trntype, posted, amount, fitid, rest)
        )

    rows = _broker(
        cash(b"INT", b"20260102230000[-5:EST]", b"2.00", b"C1", b"<NAME>Bank<MEMO>Sweep")
        + cash(b"OTHER", b"20260103", b"0.50", b"C2")
        + cash(b"OTHER", b"20260104", b"0.00", b"C3")
        + cash(b"OTHER", b"20260105", b"-3.00", b"C4")
    )
    assert rows == [
        Row(dt.date(2026, 1, 2), "interest", D("2.00"), "C1", payee="Bank", memo="Sweep"),
        Row(dt.date(2026, 1, 3), "deposit", D("0.50"), "C2"),
        Row(dt.date(2026, 1, 4), "withdrawal", D(0), "C3"),
        Row(dt.date(2026, 1, 5), "withdrawal", D("-3.00"), "C4"),
    ]


def test_a_rows_date_is_the_one_written_whatever_its_fitid_holds():
    """S14.9.3: a row's date is the day the institution wrote, never moved by a time zone,
    for a FITID written with an entity (`&amp;`) as for any other (#728)."""
    rows = _broker(
        b"<INVBANKTRAN><STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260102230000[-5:EST]<TRNAMT>5.00"
        b"<FITID>C&amp;1</STMTTRN><SUBACCTFUND>CASH</INVBANKTRAN>\n"
        b"<BUYSTOCK><INVBUY><INVTRAN><FITID>B&amp;1<DTTRADE>20260105230000[-5:EST]</INVTRAN>"
        + _sec(b"922908769")
        + b"<UNITS>1<UNITPRICE>250.00<TOTAL>-250.00<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVBUY>"
        b"<BUYTYPE>BUY</BUYSTOCK>\n"
    )
    assert [(r.fitId, r.date) for r in rows] == [
        ("C&1", dt.date(2026, 1, 2)),
        ("B&1", dt.date(2026, 1, 5)),
    ]


def test_an_ofx_brokers_trades_are_read_whole():
    """S1.3.2: a trade of options, shares bought and shares sold carry their security,
    quantity, price and total on the day the broker wrote (S14.9.3); their fees are the
    commission and the fees added, either alone, and none when both are 0."""
    tran = b"<INVTRAN><FITID>%s<DTTRADE>%s<MEMO>%s</INVTRAN>"
    rows = _broker(
        b"<BUYOPT><INVBUY>"
        + tran % (b"O1", b"20260105230000[-5:EST]", b"Open")
        + _sec(b"OPT1")
        + b"<UNITS>1<UNITPRICE>5.20<COMMISSION>0.65<FEES>0.10<TOTAL>-520.75"
        b"<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVBUY><OPTBUYTYPE>BUYTOOPEN<SHPERCTRCT>100"
        b"</BUYOPT>\n"
        b"<BUYSTOCK><INVBUY>"
        + tran % (b"B1", b"20260106", b"Buy")
        + _sec(b"922908769")
        + b"<UNITS>10<UNITPRICE>250.00<COMMISSION>0<FEES>0.10<TOTAL>-2500.10"
        b"<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVBUY><BUYTYPE>BUY</BUYSTOCK>\n"
        b"<SELLSTOCK><INVSELL>"
        + tran % (b"S1", b"20260107", b"Sell")
        + _sec(b"922908769")
        + b"<UNITS>-4<UNITPRICE>300.00<COMMISSION>1.00<TOTAL>1199.00"
        b"<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVSELL><SELLTYPE>SELL</SELLSTOCK>\n"
        b"<SELLSTOCK><INVSELL>"
        + tran % (b"S2", b"20260108", b"Sell free")
        + _sec(b"922908769")
        + b"<UNITS>-1<UNITPRICE>301.00<COMMISSION>0<TOTAL>301.00"
        b"<SUBACCTSEC>CASH<SUBACCTFUND>CASH</INVSELL><SELLTYPE>SELL</SELLSTOCK>\n"
    )
    vti = "922908769"
    assert rows == [
        Row(
            dt.date(2026, 1, 5),
            "buy-to-open",
            D("-520.75"),
            "O1",
            memo="Open",
            security="OPT1",
            quantity=D(1),
            price=D("5.20"),
            fees=D("0.75"),
        ),
        Row(
            dt.date(2026, 1, 6),
            "buy",
            D("-2500.10"),
            "B1",
            memo="Buy",
            security=vti,
            quantity=D(10),
            price=D("250.00"),
            fees=D("0.10"),
        ),
        Row(
            dt.date(2026, 1, 7),
            "sell",
            D("1199.00"),
            "S1",
            memo="Sell",
            security=vti,
            quantity=D(4),
            price=D("300.00"),
            fees=D("1.00"),
        ),
        Row(
            dt.date(2026, 1, 8),
            "sell",
            D("301.00"),
            "S2",
            memo="Sell free",
            security=vti,
            quantity=D(1),
            price=D("301.00"),
        ),
    ]


def test_an_ofx_brokers_income_and_other_actions_name_their_security():
    """S1.3.2, S2.5: income, a reinvestment, shares moved in, a split, a return of capital and
    an expense each name the security they are on. A short-term gain is a capital gain; a
    reinvested long-term gain is income of its own type; a 3-for-2 split's ratio is 1.5."""
    tran = b"<INVTRAN><FITID>%s<DTTRADE>%s</INVTRAN>"
    vti = b"922908769"
    acct = b"<SUBACCTSEC>CASH<SUBACCTFUND>CASH"
    rows = _broker(
        b"<INCOME>"
        + tran % (b"G1", b"20260201")
        + _sec(vti)
        + b"<INCOMETYPE>CGSHORT<TOTAL>7.00"
        + acct
        + b"</INCOME>\n<REINVEST>"
        + tran % (b"R1", b"20260202")
        + _sec(vti)
        + b"<INCOMETYPE>CGLONG<TOTAL>-30.00<SUBACCTSEC>CASH<UNITS>0.1<UNITPRICE>290.00"
        b"<COMMISSION>1.00</REINVEST>\n<TRANSFER>"
        + tran % (b"T1", b"20260203")
        + _sec(vti)
        + b"<SUBACCTSEC>CASH<UNITS>5<TFERACTION>IN<POSTYPE>LONG</TRANSFER>\n<SPLIT>"
        + tran % (b"P1", b"20260204")
        + _sec(vti)
        + b"<SUBACCTSEC>CASH<OLDUNITS>2<NEWUNITS>3<NUMERATOR>3<DENOMINATOR>2</SPLIT>\n<RETOFCAP>"
        + tran % (b"C1", b"20260206")
        + _sec(vti)
        + b"<TOTAL>12.00"
        + acct
        + b"</RETOFCAP>\n<INVEXPENSE>"
        + tran % (b"E1", b"20260207")
        + _sec(vti)
        + b"<TOTAL>3.00"
        + acct
        + b"</INVEXPENSE>\n"
    )
    key = vti.decode()
    assert rows == [
        Row(
            dt.date(2026, 2, 1),
            "capital-gain",
            D("7.00"),
            "G1",
            security=key,
            dividendType="capital-gain",
        ),
        Row(
            dt.date(2026, 2, 2),
            "dividend",
            D("30.00"),
            "R1-in",
            security=key,
            dividendType="capital-gain",
        ),
        Row(
            dt.date(2026, 2, 2),
            "reinvest",
            D("-30.00"),
            "R1",
            security=key,
            quantity=D("0.1"),
            price=D("290.00"),
            fees=D("1.00"),
        ),
        Row(dt.date(2026, 2, 3), "transfer-in", D(0), "T1", security=key, quantity=D(5)),
        Row(dt.date(2026, 2, 4), "split", D(0), "P1", security=key, splitRatio=D("1.5")),
        Row(dt.date(2026, 2, 6), "return-of-capital", D("12.00"), "C1", security=key),
        Row(dt.date(2026, 2, 7), "fee", D("-3.00"), "E1", security=key),
    ]


def test_an_ofx_texts_entities_are_unescaped_as_ofxtools_gives_them():
    """OFX 2.3: a text's `&amp;`, `&lt;`, `&gt;` and `&nbsp;` (and XML's `&apos;` and `&quot;`)
    are read as the characters they stand for, as ofxtools reads them, so the file's ids
    written with them match the rows ofxtools gives."""
    assert ofx._text("C&amp;1&nbsp;&lt;O&apos;Neil&gt;&quot;Q&quot;") == 'C&1 <O\'Neil>"Q"'
    assert ofx._text("&NBSP;&APOS;&QUOT;") == "&NBSP;&APOS;&QUOT;"


def _split(
    figures: bytes, key: bytes = b"922908769", ticker: bool = True, name: bool = True
) -> None:
    """A broker's file of one split of the security `key` whose ratio is `figures`, read."""
    data = (FIX / "brokerage.ofx").read_bytes()
    if not ticker:
        data = data.replace(b"<TICKER>VTI", b"")
    if not name:
        data = data.replace(b"<SECNAME>Vanguard Total Stock Market ETF", b"")
    start = data.index(b"<INVTRANLIST>")
    end = data.index(b"</INVTRANLIST>")
    rows = (
        b"<INVTRANLIST><DTSTART>20260101<DTEND>20260930\n<SPLIT><INVTRAN><FITID>P1"
        b"<DTTRADE>20260204</INVTRAN>"
        + _sec(key)
        + b"<SUBACCTSEC>CASH<OLDUNITS>2<NEWUNITS>3"
        + figures
        + b"</SPLIT>\n"
    )
    ofx.read(data[:start] + rows + data[end:])


@pytest.mark.parametrize(
    "figures, ratio",
    [
        (b"<NUMERATOR>2<DENOMINATOR>0", "2:0"),
        (b"<NUMERATOR>0<DENOMINATOR>1", "0:1"),
        (b"<NUMERATOR>0.00<DENOMINATOR>0", "0.00:0"),
        # A decimal comma, as some institutions write it, is 0 all the same.
        (b"<NUMERATOR>0,0<DENOMINATOR>1", "0,0:1"),
        (b"<NUMERATOR>3<DENOMINATOR>", "3:blank"),
        (b"<DENOMINATOR>2", "blank:2"),
    ],
)
def test_an_ofx_split_whose_ratio_has_a_0_or_a_blank_is_refused_naming_its_security(figures, ratio):
    """S2.4, R3.11: a split's ratio with a 0 or a blank in it is no split that can be, so the
    file is refused at it, naming its security and the ratio as written, never kept without a
    ratio, as an option of 0 shares a contract is (#736)."""
    with pytest.raises(ReadError) as refused:
        _split(figures)
    assert str(refused.value) == (
        f"VTI's split of {ratio} cannot be applied: fix the file, or record the split on Positions."
    )


@pytest.mark.parametrize(
    "key, ticker, name, named",
    [
        (b"922908769", True, True, "VTI"),
        (b"922908769", False, True, "Vanguard Total Stock Market ETF"),
        (b"922908769", False, False, "922908769"),
        (b"000000000", True, True, "000000000"),
    ],
    ids=["ticker", "name", "neither", "id"],
)
def test_a_refused_splits_security_is_named_by_its_ticker_else_its_name_else_its_id(
    key, ticker, name, named
):
    with pytest.raises(ReadError) as refused:
        _split(b"<NUMERATOR>2<DENOMINATOR>0", key, ticker, name)
    assert str(refused.value).startswith(f"{named}'s split of 2:0 cannot be applied")


def _splits_read(splits: list[tuple[bytes, bytes]], seclist: bytes) -> None:
    """A broker's file of the splits, each (its security's id, its ratio's figures), and the
    securities list `seclist`, read."""
    data = (FIX / "brokerage.ofx").read_bytes()
    rows = b"".join(
        b"<SPLIT><INVTRAN><FITID>P%d<DTTRADE>20260204</INVTRAN>%s<SUBACCTSEC>CASH<OLDUNITS>2"
        b"<NEWUNITS>3%s</SPLIT>\n" % (n, _sec(key), figures)
        for n, (key, figures) in enumerate(splits)
    )
    start, end = data.index(b"<INVTRANLIST>"), data.index(b"</INVTRANLIST>")
    data = data[:start] + b"<INVTRANLIST><DTSTART>20260101<DTEND>20260930\n" + rows + data[end:]
    start = data.index(b"<SECLIST>") + len(b"<SECLIST>")
    ofx.read(data[:start] + seclist + data[data.index(b"</SECLIST>") :])


def test_a_files_splits_are_each_checked_and_its_first_refused_one_named():
    """S2.4, R3.11: every split of the file is checked, the good ones passed over, so a 0 in a
    later one is refused, naming its own security by the ticker its securities list gives,
    though an option on it, listed after, names it as its underlying."""
    seclist = (
        b"<STOCKINFO>"
        + _secinfo(b"922908769", b"CUSIP", b"Vanguard Total Stock Market ETF", b"VTI")
        + b"</STOCKINFO>\n<STOCKINFO>"
        + _secinfo(b"111111111", b"CUSIP", b"Example Co", b"XYZ")
        + b"</STOCKINFO>\n"
        + _optinfo(
            b"O1",
            b"PUT EXAMPLE $10",
            b"XYZ SEP 26 PUT",
            b"<OPTTYPE>PUT<STRIKEPRICE>10.00<DTEXPIRE>20260918",
            b"111111111",
        )
    )
    good = b"<NUMERATOR>3<DENOMINATOR>2"
    with pytest.raises(ReadError) as refused:
        _splits_read([(b"922908769", good), (b"111111111", b"<NUMERATOR>0<DENOMINATOR>1")], seclist)
    assert str(refused.value) == (
        "XYZ's split of 0:1 cannot be applied: fix the file, or record the split on Positions."
    )


def test_a_split_naming_no_security_refuses_the_file_in_its_own_words():
    """S1.3.2, R3.11: a split whose security's id is blank, its ratio good, names nothing its
    shares could be recorded on."""
    with pytest.raises(ReadError) as refused:
        _split(b"<NUMERATOR>2<DENOMINATOR>1", b"")
    assert str(refused.value) == (
        "A split in the file names no security. Record it on Positions, or fix the file."
    )


def test_a_security_with_no_id_refuses_the_file_in_its_own_words():
    """S1.3.2, R3.11: a security the file lists with a blank id is none rows could name."""
    seclist = b"<STOCKINFO>" + _secinfo(b"", b"CUSIP", b"Example Co", b"XYZ") + b"</STOCKINFO>\n"
    with pytest.raises(ReadError) as refused:
        _splits_read([], seclist)
    assert str(refused.value) == "A security in the file has no id. Fix the file."


def test_an_ofx_splits_ratio_that_isnt_a_number_is_refused_as_ofxtools_refuses_it():
    with pytest.raises(ReadError) as refused:
        _split(b"<NUMERATOR>two<DENOMINATOR>1")
    assert "cannot be read as OFX or QFX" in str(refused.value)


def test_a_reinvestments_income_row_is_its_dividend_on_its_day_security_and_memo():
    """S2.5: a reinvestment is its income plus a buy. The income row is on the buy's day, of
    its security, with its memo, under the buy's id marked `-in` (so the two stay apart), for
    the amount the buy spends. Interest reinvested is interest; any other income a dividend,
    of the type its income type names, and ordinary when it names none (other income)."""
    vti = b"922908769"
    rows = _broker(
        b"<REINVEST><INVTRAN><FITID>R1<DTTRADE>20260302<MEMO>Dividend reinvested</INVTRAN>"
        + _sec(vti)
        + b"<INCOMETYPE>DIV<TOTAL>-100.00<SUBACCTSEC>CASH<UNITS>0.4<UNITPRICE>250.00"
        b"</REINVEST>\n<REINVEST><INVTRAN><FITID>R2<DTTRADE>20260303<MEMO>Sweep interest"
        b"</INVTRAN>"
        + _sec(vti)
        + b"<INCOMETYPE>INTEREST<TOTAL>-4.00<SUBACCTSEC>CASH<UNITS>0.016<UNITPRICE>250.00"
        b"</REINVEST>\n<REINVEST><INVTRAN><FITID>R3<DTTRADE>20260304</INVTRAN>"
        + _sec(vti)
        + b"<INCOMETYPE>MISC<TOTAL>-1.00<SUBACCTSEC>CASH<UNITS>0.004<UNITPRICE>250.00"
        b"</REINVEST>\n"
    )
    key = vti.decode()
    assert rows == [
        Row(
            dt.date(2026, 3, 2),
            "dividend",
            D("100.00"),
            "R1-in",
            memo="Dividend reinvested",
            security=key,
            dividendType="ordinary",
        ),
        Row(
            dt.date(2026, 3, 2),
            "reinvest",
            D("-100.00"),
            "R1",
            memo="Dividend reinvested",
            security=key,
            quantity=D("0.4"),
            price=D("250.00"),
        ),
        Row(
            dt.date(2026, 3, 3),
            "interest",
            D("4.00"),
            "R2-in",
            memo="Sweep interest",
            security=key,
        ),
        Row(
            dt.date(2026, 3, 3),
            "reinvest",
            D("-4.00"),
            "R2",
            memo="Sweep interest",
            security=key,
            quantity=D("0.016"),
            price=D("250.00"),
        ),
        Row(
            dt.date(2026, 3, 4),
            "dividend",
            D("1.00"),
            "R3-in",
            security=key,
            dividendType="ordinary",
        ),
        Row(
            dt.date(2026, 3, 4),
            "reinvest",
            D("-1.00"),
            "R3",
            security=key,
            quantity=D("0.004"),
            price=D("250.00"),
        ),
    ]


def _seclist(items: bytes) -> dict[str, Security]:
    """The securities of a broker's OFX file whose securities list is `items`."""
    data = (FIX / "brokerage.ofx").read_bytes()
    start = data.index(b"<SECLIST>") + len(b"<SECLIST>")
    end = data.index(b"</SECLIST>")
    return ofx.read(data[:start] + items + data[end:]).securities


def _secinfo(key: bytes, kind: bytes, name: bytes, ticker: bytes | None = None) -> bytes:
    tick = b"" if ticker is None else b"<TICKER>" + ticker
    return b"<SECINFO><SECID><UNIQUEID>%s<UNIQUEIDTYPE>%s</SECID><SECNAME>%s%s</SECINFO>" % (
        key,
        kind,
        name,
        tick,
    )


def test_an_ofx_brokers_securities_are_read_whole_by_their_kind_id_name_and_ticker():
    """S1.3.2: each security of a broker's file is kept under the id the file names it by,
    with its ticker trimmed and in capitals (none when the file gives none), its name, its
    class by its kind of security, and its id as its CUSIP only when the file says it is one.
    Only a mutual fund named a money market, in any case, is a money market fund; a stock or
    ETF so named is still a stock."""
    got = _seclist(
        b"<STOCKINFO>"
        + _secinfo(b"922908769", b"CUSIP", b"Vanguard Total Stock Market ETF", b" vti ")
        + b"</STOCKINFO>\n<STOCKINFO>"
        + _secinfo(b"US0000000001", b"ISIN", b"Example Money Market ETF")
        + b"</STOCKINFO>\n<MFINFO>"
        + _secinfo(b"31617H102", b"CUSIP", b"Fidelity Government MONEY MARKET", b"SPAXX")
        + b"</MFINFO>\n<MFINFO>"
        + _secinfo(b"922908710", b"CUSIP", b"Vanguard 500 Index Admiral", b"VFIAX")
        + b"</MFINFO>\n<DEBTINFO>"
        + _secinfo(b"912828XX1", b"CUSIP", b"US Treasury 2030")
        + b"<PARVALUE>1000<DEBTTYPE>COUPON</DEBTINFO>\n<OTHERINFO>"
        + _secinfo(b"X1", b"OTHER", b"Gold certificate", b"GLDC")
        + b"</OTHERINFO>\n"
    )
    assert got == {
        "922908769": Security(
            "922908769", "VTI", "Vanguard Total Stock Market ETF", "equity", "922908769"
        ),
        "US0000000001": Security("US0000000001", None, "Example Money Market ETF", "equity"),
        "31617H102": Security(
            "31617H102", "SPAXX", "Fidelity Government MONEY MARKET", "money-market", "31617H102"
        ),
        "922908710": Security(
            "922908710", "VFIAX", "Vanguard 500 Index Admiral", "mutual-fund", "922908710"
        ),
        "912828XX1": Security("912828XX1", None, "US Treasury 2030", "bond", "912828XX1"),
        "X1": Security("X1", "GLDC", "Gold certificate", "other"),
    }


def _optinfo(key: bytes, name: bytes, ticker: bytes, terms: bytes, under: bytes = b"") -> bytes:
    return b"<OPTINFO>%s%s<SHPERCTRCT>100%s</OPTINFO>\n" % (
        _secinfo(key, b"OTHER", name, ticker),
        terms,
        b"" if not under else b"<SECID><UNIQUEID>%s<UNIQUEIDTYPE>CUSIP</SECID>" % under,
    )


def test_an_ofx_option_is_named_by_its_occ_ticker_its_name_or_its_terms_in_that_order():
    """S3.2.1: a broker's option is named by the OCC ticker its ticker is written as, else the
    one its name is written as, else the one its terms make (its underlying's ticker, its
    right, strike and expiry); terms without an underlying's ticker or with a strike of 0 make
    none, and the file's own ticker is kept. A contract holds the shares the file gives."""
    stocks = (
        b"<STOCKINFO>"
        + _secinfo(b"111111111", b"CUSIP", b"Example Co", b"XYZ")
        + b"</STOCKINFO>\n<STOCKINFO>"
        + _secinfo(b"222222222", b"CUSIP", b"No Ticker Co")
        + b"</STOCKINFO>\n"
    )
    put = b"<OPTTYPE>PUT<STRIKEPRICE>10.00<DTEXPIRE>20260918"
    call = b"<OPTTYPE>CALL<STRIKEPRICE>20.00<DTEXPIRE>20261218"
    got = _seclist(
        stocks
        # Its ticker is OCC's, its name isn't, and it names no underlying.
        + _optinfo(b"O1", b"PUT APPLE INC $150", b"aapl  260918p00150000", put)
        # Its name is OCC's dated form, its ticker isn't, and it names no underlying.
        + _optinfo(b"O2", b"AAPL 09/18/2026 150.00 P", b"APPLE PUT", put)
        # Neither is: its terms, a put on XYZ.
        + _optinfo(b"O3", b"PUT EXAMPLE $10", b"XYZ SEP 26 PUT", put, b"111111111")
        # Its underlying has no ticker.
        + _optinfo(b"O4", b"CALL NO TICKER $20", b"NTC DEC 26 CALL", call, b"222222222")
        # A strike of 0.
        + _optinfo(
            b"O5",
            b"CALL EXAMPLE $0",
            b"XYZ ZERO CALL",
            b"<OPTTYPE>CALL<STRIKEPRICE>0<DTEXPIRE>20261218",
            b"111111111",
        )
    )
    options = {
        k: (s.symbol, s.instrumentClass, s.multiplier) for k, s in got.items() if k[0] == "O"
    }
    assert options == {
        "O1": ("AAPL260918P00150000", "option", 100),
        "O2": ("AAPL260918P00150000", "option", 100),
        "O3": ("XYZ260918P00010000", "option", 100),
        "O4": ("NTC DEC 26 CALL", "option", 100),
        "O5": ("XYZ ZERO CALL", "option", 100),
    }


def test_an_ofx_options_terms_name_it_by_the_expiry_written():
    """S14.9.3: an option named by its terms takes its expiry as the file wrote it, an evening
    time west of UTC never moving it to the next day; an id written with an entity is found as
    the security's (#728)."""
    got = _seclist(
        b"<STOCKINFO>"
        + _secinfo(b"111111111", b"CUSIP", b"Example Co", b"XYZ")
        + b"</STOCKINFO>\n"
        + _optinfo(
            b"O&amp;1",
            b"PUT EXAMPLE $10",
            b"XYZ SEP 26 PUT",
            b"<OPTTYPE>PUT<STRIKEPRICE>10.00<DTEXPIRE>20260918230000[-5:EST]",
            b"111111111",
        )
    )
    assert got["O&1"].symbol == "XYZ260918P00010000"


def test_an_ofx_contract_of_0_shares_is_refused_naming_its_security():
    """S3.2.1, R3.11: a 0 is refused, never read as a default. An option whose SHPERCTRCT is 0
    holds no shares a contract that can be, so the file is refused, naming the security, rather
    than the contract being given 100 (#736)."""
    with pytest.raises(ReadError) as refused:
        _seclist(
            b"<OPTINFO>"
            + _secinfo(b"O1", b"OTHER", b"A contract", b"AAPL260918P00150000")
            + b"<OPTTYPE>PUT<STRIKEPRICE>150<DTEXPIRE>20260918<SHPERCTRCT>0</OPTINFO>\n"
        )
    assert str(refused.value) == (
        "The option AAPL260918P00150000 has no shares a contract (its SHPERCTRCT is 0): fix "
        "the file, or record the option on Positions."
    )


def test_an_ofx_brokers_period_balance_and_positions_are_on_the_days_written():
    """S1.3.2, S14.9.3: a broker's statement covers the period written for it, beyond its rows,
    and its cash balance and every position (its security's id, units and market value) are
    on the statement's day as written, never moved by an evening's time in UTC, whatever day a
    position's price is from."""
    data = (
        (FIX / "brokerage.ofx")
        .read_bytes()
        .replace(b"<DTASOF>20260930", b"<DTASOF>20260930230000[-5:EST]")
        .replace(
            b"<DTSTART>20260101<DTEND>20260930",
            b"<DTSTART>20251231230000[-5:EST]<DTEND>20261001230000[-5:EST]",
        )
        .replace(
            b"<DTPRICEASOF>20260930</INVPOS></POSSTOCK>",
            b"<DTPRICEASOF>20260929</INVPOS></POSSTOCK>\n<POSMF><INVPOS>"
            + _sec(b"31617H102")
            + b"<HELDINACCT>CASH<POSTYPE>LONG<UNITS>120.5<UNITPRICE>1.00<MKTVAL>120.50"
            b"<DTPRICEASOF>20260930230000[-5:EST]</INVPOS></POSMF>",
        )
    )
    p = ofx.read(data)
    assert (p.coveredFrom, p.coveredTo) == (dt.date(2025, 12, 31), dt.date(2026, 10, 1))
    assert p.balances == [(dt.date(2026, 9, 30), D("2317.40"))]
    assert p.positions == [
        Position("922908769", dt.date(2026, 9, 30), D(15), D("4500.00")),
        Position("31617H102", dt.date(2026, 9, 30), D("120.5"), D("120.50")),
    ]


# ---------- importers.parsed: an option's ticker, and what crosses the reader's pipe ----------


@pytest.mark.parametrize(
    ("text", "ticker"),
    [
        ("O:AAPL  250117C00150000", "AAPL250117C00150000"),
        ("aapl 01/17/25 $150 c", "AAPL250117C00150000"),
        ("AAPL 02/29/00 150.00 C", "AAPL000229C00150000"),  # 00 is 2000, a leap year
        ("AAPL 01/21/2000 150.00 C", "AAPL000121C00150000"),
        ("AAPL 01/21/0000 150.00 C", None),  # no year 0
        ("-AAPL250117C150", "AAPL250117C00150000"),
        ("-MSFT261218P482.5", "MSFT261218P00482500"),
        ("AAPL251317C00150000", None),  # month 13
        ("AAPL 02/30/2025 150.00 C", None),
        ("-AAPL250230C150", None),
        ("AAPL", None),
        (None, None),
    ],
)
def test_an_option_is_named_by_its_occ_ticker_however_written(text, ticker):
    """S3.2: the OCC ticker, a statement's dated form and the short form; a dated form's
    two-digit year is in the 2000s, a four-digit one as written. A day that isn't one, or
    anything else, is no option."""
    from moolakata.importers.parsed import occ_symbol

    assert occ_symbol(text) == ticker


def _parsed(**kw) -> dict:
    from moolakata.importers.parsed import ParsedFile, Position, Row, Security, to_json

    p = ParsedFile(
        format="ofx",
        rows=[
            Row(
                date=dt.date(2026, 9, 1),
                kind="buy",
                amount=D("-10.00"),
                security="X",
                quantity=D(1),
                price=D(10),
            )
        ],
        securities={"X": Security("X", "VTI", "Total market", "etf", "922908769", None)},
        positions=[Position("X", dt.date(2026, 9, 30), D(1), D("10.50"))],
        balances=[(dt.date(2026, 9, 30), D("5.00"))],
        institution="Example",
        accountKind="investment",
    )
    p.cover()
    return to_json(p) | kw


def test_a_parsed_file_crosses_the_pipe_whole():
    from moolakata.importers.parsed import from_json

    p = from_json(_parsed())
    assert (p.coveredFrom, p.coveredTo) == (dt.date(2026, 9, 1), dt.date(2026, 9, 1))
    assert p.rows[0].price == D(10) and p.securities["X"].cusip == "922908769"
    assert p.positions[0].marketValue == D("10.50") and p.balances == [(dt.date(2026, 9, 30), D(5))]


def test_a_parsed_files_every_field_crosses_the_pipe_as_it_was():
    """S9.8.4.2: what the reader's worker finds reaches the server as it found it, the file's
    account number and kind included (the import is matched to an account by them)."""
    from moolakata.importers.parsed import ParsedFile, from_json, to_json

    p = ParsedFile(
        format="ofx",
        rows=[
            Row(
                dt.date(2026, 9, 1),
                "sell",
                D("990.00"),
                "F1",
                payee="Broker",
                memo="Sold",
                security="X",
                quantity=D(2),
                price=D("500.00"),
                fees=D("10.00"),
                dividendType="ordinary",
                runningBalance=D("1000.00"),
                relFitId="F0",
            ),
            Row(dt.date(2026, 9, 2), "split", D(0), security="X", splitRatio=D("1.5")),
        ],
        securities={"X": Security("X", "XYZ", "Example Co", "option", "123456789", 100)},
        positions=[Position("X", dt.date(2026, 9, 30), D(1), D("10.50"))],
        balances=[(dt.date(2026, 9, 30), D("5.00"))],
        coveredFrom=dt.date(2026, 8, 1),
        coveredTo=dt.date(2026, 9, 30),
        institution="Example",
        accountNumber="X1234567",
        accountKind="investment",
    )
    assert from_json(to_json(p)) == p


ROW = {"date": "2026-09-01", "kind": "buy", "amount": "-10.00"}
SEC = {"key": "X", "instrumentClass": "etf"}


def test_a_field_exactly_at_its_bound_crosses_the_pipe():
    """S9.8.4.2: a text of its longest length, a number of 40 characters, and a count of 1 or of
    10,000 are well formed; one past each is refused."""
    from moolakata.importers.parsed import from_json

    row = ROW | {"kind": "k" * 30, "memo": "m" * 500, "amount": "1" * 40}
    for count in (1, 10_000):
        p = from_json(_parsed(rows=[row], securities={"X": SEC | {"multiplier": count}}))
        assert (p.rows[0].kind, p.rows[0].memo) == ("k" * 30, "m" * 500)
        assert p.rows[0].amount == D("1" * 40)
        assert p.securities["X"].multiplier == count
    # Each bounded text at its longest: a dividend type and an account kind of 20 or 30, a
    # ticker and an instrument class of 40, a CUSIP of 20, an account number of 60.
    longest = {"symbol": "s" * 40, "instrumentClass": "c" * 40, "cusip": "9" * 20}
    p = from_json(
        _parsed(
            rows=[ROW | {"dividendType": "d" * 30}],
            securities={"X": SEC | longest},
            accountNumber="n" * 60,
            accountKind="a" * 20,
        )
    )
    assert p.rows[0].dividendType == "d" * 30
    s = p.securities["X"]
    assert (s.symbol, s.instrumentClass, s.cusip) == ("s" * 40, "c" * 40, "9" * 20)
    assert (p.accountNumber, p.accountKind) == ("n" * 60, "a" * 20)


@pytest.mark.parametrize(
    ("change", "what"),
    [
        ({"rows": "none"}, "a parsed file"),
        ({"format": "pdf"}, "a parsed file"),
        ({"rows": ["x"]}, "a row"),
        ({"rows": [ROW | {"splitRatio": "2"}]}, "a row"),
        ({"rows": [ROW | {"date": 20260901}]}, "a date"),
        ({"rows": [ROW | {"date": "2026-13-01"}]}, "a date"),
        ({"rows": [ROW | {"date": None}]}, "a date"),
        ({"rows": [ROW | {"kind": None}]}, "a text field"),
        ({"rows": [ROW | {"kind": "k" * 31}]}, "a text field"),
        ({"rows": [ROW | {"memo": "m" * 501}]}, "a text field"),
        ({"rows": [ROW | {"amount": 10}]}, "a number"),
        ({"rows": [ROW | {"amount": None}]}, "a number"),
        ({"rows": [ROW | {"amount": "1" * 41}]}, "a number"),
        ({"rows": [ROW | {"amount": "ten"}]}, "a number"),
        ({"rows": [ROW | {"amount": "NaN"}]}, "a number"),
        ({"rows": [ROW | {"amount": "Infinity"}]}, "a number"),
        ({"securities": ["X"]}, "the securities"),
        ({"securities": {"X": "VTI"}}, "a security"),
        ({"securities": {"X": SEC | {"multiplier": 0}}}, "a count"),
        ({"securities": {"X": SEC | {"multiplier": True}}}, "a count"),
        ({"securities": {"X": SEC | {"multiplier": 10_001}}}, "a count"),
        ({"positions": ["x"]}, "a position"),
        ({"balances": [["2026-09-30"]]}, "a balance"),
        ({"balances": ["2026-09-30"]}, "a balance"),
        ({"rows": [ROW | {"dividendType": "d" * 31}]}, "a text field"),
        ({"securities": {"X": SEC | {"symbol": "s" * 41}}}, "a text field"),
        ({"securities": {"X": SEC | {"instrumentClass": "c" * 41}}}, "a text field"),
        ({"securities": {"X": SEC | {"cusip": "9" * 21}}}, "a text field"),
        ({"accountNumber": "n" * 61}, "a text field"),
        ({"accountKind": "a" * 21}, "a text field"),
    ],
)
def test_what_the_reader_answers_is_refused_unless_its_every_field_is_well_formed(change, what):
    """S9.8.4.2: a parsed file from the reader's worker is checked field by field; a field of
    the wrong shape, a number not finite, or a count out of range refuses it whole."""
    from moolakata.importers.parsed import Malformed, from_json

    with pytest.raises(Malformed) as e:
        from_json(_parsed(**change))
    assert str(e.value) == what


POS = {"security": "X", "asOf": "2026-09-30", "quantity": "1"}


@pytest.mark.parametrize(
    ("change", "what"),
    [
        ({"securities": {"X": {"instrumentClass": "etf"}}}, "a text field"),
        ({"securities": {"X": SEC | {"instrumentClass": None}}}, "a text field"),
        ({"securities": {None: SEC}}, "a text field"),
        ({"positions": [POS | {"security": None}]}, "a text field"),
        ({"positions": [POS | {"asOf": None}]}, "a date"),
        ({"positions": [POS | {"quantity": None}]}, "a number"),
        ({"balances": [[None, "5.00"]]}, "a date"),
        ({"balances": [["2026-09-30", None]]}, "a number"),
    ],
)
def test_a_field_its_record_cant_be_without_is_refused_when_missing(change, what):
    """S9.8.4.2: a security is named by its key and class, a position by its security, day and
    quantity, a balance by its day and amount; the reader's answer without one is refused whole,
    never read with a blank in its place."""
    from moolakata.importers.parsed import Malformed, from_json

    assert from_json(_parsed(positions=[POS])).positions[0].quantity == D(1)
    with pytest.raises(Malformed) as e:
        from_json(_parsed(**change))
    assert str(e.value) == what


def test_a_parsed_file_of_up_to_10000_securities_is_taken_and_one_more_refused():
    """S9.8.4.2: the reader's answer is bounded; a file naming exactly the most securities is
    taken."""
    from moolakata.importers.parsed import Malformed, from_json

    most = {f"S{i}": SEC | {"key": f"S{i}"} for i in range(10_000)}
    assert len(from_json(_parsed(securities=most)).securities) == 10_000
    with pytest.raises(Malformed, match="the securities"):
        from_json(_parsed(securities=most | {"S10000": SEC | {"key": "S10000"}}))


def test_a_parsed_file_with_every_field_set_crosses_the_pipe_unchanged():
    """S9.8.4.2: every field the reader's worker sends arrives as it sent it, none dropped on
    the way: a row's memo, fees, dividend type and related trade among them, and a split's
    ratio."""
    from moolakata.importers.parsed import ParsedFile, Position, Row, Security, from_json, to_json

    p = ParsedFile(
        format="csv",
        rows=[
            Row(
                date=dt.date(2026, 9, 2),
                kind="dividend",
                amount=D("12.34"),
                fitId="F1",
                payee="Vanguard",
                memo="Qualified dividend",
                security="X",
                quantity=D("1.5"),
                price=D("8.2267"),
                fees=D("0.25"),
                dividendType="qualified",
                runningBalance=D("1012.34"),
                relFitId="F0",
            ),
            Row(date=dt.date(2026, 9, 3), kind="split", amount=D(0), security="X", splitRatio=D(2)),
        ],
        securities={"X": Security("X", "VTI", "Total market", "etf", "922908769", 100)},
        positions=[Position("X", dt.date(2026, 9, 30), D(1), D("10.50"))],
        balances=[(dt.date(2026, 9, 30), D("5.00"))],
        coveredFrom=dt.date(2026, 9, 1),
        coveredTo=dt.date(2026, 9, 30),
        institution="Example",
        accountNumber="1234",
        accountKind="investment",
    )
    assert from_json(to_json(p)) == p


def test_a_parsed_file_of_rows_up_to_the_limit_is_taken_and_one_more_refused(monkeypatch):
    """S9.8.4.2: the reader's answer is bounded; a file of exactly the most rows is taken. The
    bound is lowered here so the test needn't send 200,000 rows."""
    from moolakata.importers import parsed

    monkeypatch.setattr(parsed, "MAX_ROWS", 2)
    assert len(parsed.from_json(_parsed(rows=[ROW, ROW])).rows) == 2
    with pytest.raises(parsed.Malformed, match="a parsed file"):
        parsed.from_json(_parsed(rows=[ROW, ROW, ROW]))


def test_a_parsed_file_that_isnt_one_is_refused():
    from moolakata.importers.parsed import Malformed, from_json

    for bad in (None, [], {"format": "ofx"}):
        with pytest.raises(Malformed, match="a parsed file"):
            from_json(bad)
    assert from_json(_parsed(securities=None, positions=None, balances=None)).positions == []
    assert from_json(_parsed(coveredFrom=None)).coveredFrom is None, "a file of no dates"
    assert (
        from_json(_parsed(rows=[ROW], securities={"X": SEC | {"multiplier": 100}}))
        .securities["X"]
        .multiplier
        == 100
    )


def test_a_file_with_a_nul_in_its_first_4096_bytes_is_not_text():
    """S1.3.2: a NUL byte near the start marks a binary file; only the first 4096 bytes are
    looked at."""
    with pytest.raises(ReadError, match="not a text file"):
        csvfile.decode(b"a" * 4095 + b"\x00")
    assert csvfile.decode(b"a" * 4096 + b"\x00") == "a" * 4096 + "\x00"


def test_a_file_looks_like_a_csv_when_the_last_two_of_its_tables_first_ten_lines_are_split():
    """S1.3.2: the longest stretch of lines between blank ones is the table, and the last two of
    its first ten lines must each hold a comma, a semicolon or a tab; a note above the header
    without a blank line between, or a line past the tenth, doesn't count. A single line, plain
    text or an empty file is no table. Only the first 64 KiB is looked at."""
    assert csvfile.looks_like_csv(b"Date,Amount\n2026-09-01,5.00\n")
    assert csvfile.looks_like_csv(b"Date;Amount\n2026-09-01;5.00\n")
    assert csvfile.looks_like_csv(b"Date\tAmount\n2026-09-01\t5.00\n")
    assert csvfile.looks_like_csv(b"Account notes\nDate,Amount\n2026-09-01,5.00\n")
    rows = b"Date,Amount\n" + b"2026-09-01,5.00\n" * 9
    assert csvfile.looks_like_csv(rows + b"Total 45.00\n")
    assert not csvfile.looks_like_csv(b"Date,Amount\n")
    assert not csvfile.looks_like_csv(b"Dear customer\nThank you\n")
    assert not csvfile.looks_like_csv(b"Date,Amount\nThank you\n")
    assert not csvfile.looks_like_csv(b"")
    assert not csvfile.looks_like_csv(b"\n  \n")
    assert csvfile.looks_like_csv(b"a,b\n" + b"x" * 65531 + b",")
    assert not csvfile.looks_like_csv(b"a,b\n" + b"x" * 65532 + b",")


def test_a_csvs_delimiter_is_a_comma_a_semicolon_or_a_tab_from_its_first_8192_characters():
    """S1.3.2: the delimiter is guessed among a comma, a semicolon and a tab from the start of the
    file; a file split by none of them (a pipe) is read as one column, by commas."""
    assert csvfile._table("Date;Amount\n2026-09-01;5.00\n")[0] == ";"
    assert csvfile._table("FAX|BOX\nTAX|WAX\n") == (",", [["FAX|BOX"], ["TAX|WAX"]], [False, False])
    assert csvfile._table("x" * 8191 + ";")[0] == ";"
    assert csvfile._table("x" * 8192 + ";")[0] == ","
