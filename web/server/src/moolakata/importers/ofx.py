"""OFX and QFX files (requirements S1.3.2), read with ofxtools: bank, card and investment
statements, with brokers' trades, positions and securities."""

import datetime as dt
import io
from decimal import Decimal, InvalidOperation
from xml.sax import saxutils

from ofxtools.Parser import OFXTree

from .parsed import ParsedFile, Position, ReadError, Row, Security, occ, occ_symbol

BANK_KINDS = {
    "INT": "interest",
    "DIV": "dividend",
    "FEE": "fee",
    "SRVCHG": "fee",
    "XFER": "transfer",
    "CREDIT": "deposit",
    "DEP": "deposit",
    "DIRECTDEP": "deposit",
    "DEBIT": "withdrawal",
    "ATM": "withdrawal",
    "POS": "withdrawal",
    "CHECK": "withdrawal",
    "PAYMENT": "withdrawal",
    "CASH": "withdrawal",
    "DIRECTDEBIT": "withdrawal",
    "REPEATPMT": "withdrawal",
}
INCOME_TYPES = {
    "DIV": "ordinary",
    "INTEREST": None,
    "CGLONG": "capital-gain",
    "CGSHORT": "capital-gain",
    "MISC": None,
}
SEC_CLASSES = {
    "STOCKINFO": "equity",
    "MFINFO": "mutual-fund",
    "DEBTINFO": "bond",
    "OPTINFO": "option",
    "OTHERINFO": "other",
}
# The four option trades and an option's three ends (S3.2-S3.4).
OPTION_TRADES = {
    "BUYTOOPEN": "buy-to-open",
    "BUYTOCLOSE": "buy-to-close",
    "SELLTOOPEN": "sell-to-open",
    "SELLTOCLOSE": "sell-to-close",
}
OPTION_ENDS = {"EXPIRE": "expire", "ASSIGN": "assign", "EXERCISE": "exercise"}


def looks_like_ofx(head: bytes) -> bool:
    text = head[:2048].decode("latin-1", "replace").upper()
    return "OFXHEADER" in text or "<OFX>" in text


def _raw(text: str | None) -> dt.date | None:
    r = (text or "").strip()
    if len(r) < 8 or not r[:8].isdigit():
        return None
    return dt.date(int(r[:4]), int(r[4:6]), int(r[6:8]))


def _text(raw: str) -> str:
    """A text as ofxtools gives it: with its entities unescaped (OFX 2.3), so a FITID written
    `C&amp;1` is found as the row's `C&1`."""
    return saxutils.unescape(raw, {"&nbsp;": " ", "&apos;": "'", "&quot;": '"'})


def _splits(root) -> None:
    """A split whose ratio has a 0 or a blank in it is no split that can be: the file is
    refused at it, naming its security and the ratio it gave, never kept without a ratio
    (R3.11); so is a security, or a split, that names no security's id. Read as written, since
    ofxtools refuses a blank without saying where."""
    names = {}
    for el in root.iter("SECINFO"):
        key = (el.findtext("SECID/UNIQUEID") or "").strip()
        if not key:
            raise ReadError("A security in the file has no id. Fix the file.")
        ticker = (el.findtext("TICKER") or "").strip().upper()
        names[_text(key)] = ticker or (el.findtext("SECNAME") or "").strip()
    for el in root.iter("SPLIT"):
        key = (el.findtext("SECID/UNIQUEID") or "").strip()
        if not key:
            raise ReadError(
                "A split in the file names no security. Record it on Positions, or fix the file."
            )
        key = _text(key)
        figures = [(el.findtext(tag) or "").strip() for tag in ("NUMERATOR", "DENOMINATOR")]
        if all(f and not _zero(f) for f in figures):
            continue
        ratio = ":".join(f or "blank" for f in figures)
        raise ReadError(
            f"{names.get(key) or key}'s split of {ratio} cannot be applied: fix the file, or "
            "record the split on Positions."
        )


def _zero(figure: str) -> bool:
    """Whether a figure as written is 0; one that isn't a number is left for ofxtools to
    refuse."""
    try:
        return Decimal(figure.replace(",", ".")) == 0
    except InvalidOperation:
        return False


class RawDates:
    """Every date in the file as the institution wrote it: ofxtools converts them to UTC,
    which moves an evening's date to the next day (S14.9.3). A transaction's is found
    by its FITID and its place among the rows with that FITID, since a file may repeat one;
    an option's expiry by its security's id; the statement's own (its period, its balance's
    day) by where it sits."""

    def __init__(self, root) -> None:
        self.root = root
        self.rows: dict[tuple[str, int], dt.date] = {}
        self.expiries: dict[str, dt.date] = {}
        seen: dict[str, int] = {}
        for el in root.iter():
            if el.tag == "OPTINFO":
                key = _text(el.findtext("SECINFO/SECID/UNIQUEID"))
                self.expiries[key] = _raw(el.findtext("DTEXPIRE"))
            if el.tag not in ("STMTTRN", "INVTRAN"):
                continue
            # ofxtools has checked each has its FITID and its date: a file without them is
            # refused before this reads it.
            fitid = _text(el.findtext("FITID"))
            n = seen[fitid] = seen.get(fitid, 0) + 1
            self.rows[(fitid, n)] = _raw(el.findtext("DTPOSTED") or el.findtext("DTTRADE"))
        self.taken: dict[str, int] = {}

    def row(self, fitid: str) -> dt.date:
        """The next row's with this FITID, in the file's order: every row's is read above."""
        n = self.taken[fitid] = self.taken.get(fitid, 0) + 1
        return self.rows[(fitid, n)]

    def expiry(self, key: str) -> dt.date:
        """An option's expiry, by its security's id: ofxtools requires OPTINFO's DTEXPIRE."""
        return self.expiries[key]

    def at(self, path: str) -> dt.date | None:
        """The statement's own date at `path`: ofxtools requires each one read here and refuses
        one that doesn't start with its day (YYYYMMDD)."""
        return _raw(self.root.findtext(path))


def read(data: bytes) -> ParsedFile:
    tree = OFXTree()
    try:
        tree.parse(io.BytesIO(data))
        _splits(tree.getroot())
        ofx = tree.convert()
    except ReadError:
        raise
    except Exception as e:
        raise ReadError(f"This file cannot be read as OFX or QFX ({type(e).__name__}).") from None
    dates = RawDates(tree.getroot())
    statements = list(ofx.statements)
    if not statements:
        raise ReadError("The file holds no statement.")
    if len(statements) > 1:
        raise ReadError(
            "Only one account can be imported at a time, and this file holds statements for "
            "several: download each account on its own."
        )
    st = statements[0]
    out = ParsedFile(format="ofx")
    try:
        out.institution = ofx.signonmsgsrsv1.sonrs.fi.org
    except AttributeError:
        out.institution = None
    # Every statement's account aggregate has its ACCTID: ofxtools requires it.
    out.accountNumber = st.account.acctid
    name = type(st).__name__
    if name == "INVSTMTRS":
        out.accountKind = "investment"
        _securities(ofx, out, dates)
        _investment(st, out, dates)
    else:
        out.accountKind = "card" if name == "CCSTMTRS" else "bank"
        _bank(st, out, dates)
    out.cover()
    return out


def _bank(st, out: ParsedFile, dates: RawDates) -> None:
    tl = st.banktranlist
    if tl is not None:
        out.coveredFrom = dates.at(".//BANKTRANLIST/DTSTART")
        out.coveredTo = dates.at(".//BANKTRANLIST/DTEND")
        for t in tl:
            out.rows.append(
                Row(
                    date=dates.row(t.fitid),
                    kind=BANK_KINDS.get(t.trntype, "deposit" if t.trnamt > 0 else "withdrawal"),
                    amount=t.trnamt,
                    fitId=t.fitid,
                    payee=_payee(t),
                    memo=t.memo,
                )
            )
    # ofxtools refuses a bank or card statement without its ledger balance.
    out.balances.append((dates.at(".//LEDGERBAL/DTASOF"), st.ledgerbal.balamt))


def _payee(t) -> str | None:
    """A row's payee: its NAME, or in its place its PAYEE aggregate's NAME (OFX 11.4.3). To
    ofxtools an aggregate is a list, empty for PAYEE, so it is tested against None."""
    if t.name:
        return t.name
    return t.payee.name if t.payee is not None else None


def _securities(ofx, out: ParsedFile, dates: RawDates) -> None:
    # None when the file has no securities list; empty when it has one with nothing in it.
    seclist = ofx.seclistmsgsrsv1
    if not seclist:
        return
    tickers = {
        s.secinfo.secid.uniqueid: (s.secinfo.ticker or "").strip().upper() for s in ofx.securities
    }
    for s in ofx.securities:
        info = s.secinfo
        # ofxtools' securities list holds only these five aggregates.
        cls = SEC_CLASSES[type(s).__name__]
        if cls == "mutual-fund" and info.secname and "money market" in info.secname.lower():
            cls = "money-market"
        cusip = info.secid.uniqueid if info.secid.uniqueidtype == "CUSIP" else None
        symbol = (info.ticker or "").strip().upper() or None
        multiplier = None
        if cls == "option":
            # A contract by its OCC ticker, or, when the file's ticker isn't one, by the terms
            # OPTINFO gives: the underlying it names, the right, the strike and the expiry.
            symbol = (
                occ_symbol(symbol)
                or occ_symbol(info.secname)
                or _occ_of(s, tickers, dates)
                or symbol
            )
            # ofxtools requires SHPERCTRCT; a 0 is no count of shares and is refused, never
            # read as the usual 100 (R3.11).
            if not s.shperctrct:
                raise ReadError(
                    f"The option {symbol or info.secname} has no shares a contract (its "
                    "SHPERCTRCT is 0): fix the file, or record the option on Positions."
                )
            multiplier = int(s.shperctrct)
        out.securities[info.secid.uniqueid] = Security(
            key=info.secid.uniqueid,
            symbol=symbol,
            name=info.secname,
            instrumentClass=cls,
            cusip=cusip,
            multiplier=multiplier,
        )


def _occ_of(s, tickers: dict[str, str], dates: RawDates) -> str | None:
    # ofxtools gives OPTINFO its underlying's SECID, None when the file names none.
    under = s.secid
    root = tickers.get(under.uniqueid) if under is not None else None
    if not root or s.opttype not in ("CALL", "PUT") or not s.strikeprice or not s.dtexpire:
        return None
    # The expiry as the file wrote it, never moved by a time zone (S14.9.3).
    return occ(root, dates.expiry(s.secinfo.secid.uniqueid), s.opttype[0], s.strikeprice)


def _investment(st, out: ParsedFile, dates: RawDates) -> None:
    tl = st.invtranlist
    asof = dates.at(".//INVSTMTRS/DTASOF")
    if tl is not None:
        out.coveredFrom = dates.at(".//INVTRANLIST/DTSTART")
        out.coveredTo = dates.at(".//INVTRANLIST/DTEND")
        for t in tl:
            out.rows += _inv_rows(t, dates)
        _whole_contracts(out)
    if st.invposlist is not None:
        for p in st.invposlist:
            pos = p.invpos
            out.positions.append(
                Position(
                    security=pos.secid.uniqueid,
                    # The units are the statement's, whatever day the price is from.
                    asOf=asof,
                    quantity=pos.units,
                    marketValue=pos.mktval,
                )
            )
    if st.invbal is not None and st.invbal.availcash is not None:
        out.balances.append((asof, st.invbal.availcash))


def _whole_contracts(out: ParsedFile) -> None:
    """Contracts are whole (S3.9.1): a row trading, ending or moving part of one refuses the
    file, naming its option and day, never rounded."""
    for r in out.rows:
        sec = out.securities.get(r.security)
        if sec is None or sec.instrumentClass != "option" or r.quantity is None:
            continue
        if r.quantity != r.quantity.to_integral_value():
            raise ReadError(
                f"{sec.symbol or sec.name} on {r.date:%b %-d, %Y}: {abs(r.quantity)} is not a "
                "whole number of contracts. Fix the file, or record it on Positions."
            )


def _inv_rows(t, dates: RawDates) -> list[Row]:
    row = _inv_row(t, dates)
    if row is None:
        return []
    if row.kind != "reinvest":
        return [row]
    # A reinvestment is its income plus a buy (S2.5): the income row carries the income, and
    # the buy carries none, so the income panel counts it once. Interest reinvested (a sweep's,
    # a money market's) is interest; any other income, a dividend.
    interest = t.incometype == "INTEREST"
    income = Row(
        date=row.date,
        kind="interest" if interest else "dividend",
        amount=-row.amount,
        fitId=f"{row.fitId}-in",
        memo=row.memo,
        security=row.security,
        dividendType=None if interest else row.dividendType or "ordinary",
    )
    row.dividendType = None
    return [income, row]


def _inv_row(t, dates: RawDates) -> Row | None:
    name = type(t).__name__
    if name == "INVBANKTRAN":
        s = t.stmttrn
        return Row(
            date=dates.row(s.fitid),
            kind=BANK_KINDS.get(s.trntype, "deposit" if s.trnamt > 0 else "withdrawal"),
            amount=s.trnamt,
            fitId=s.fitid,
            payee=_payee(s),
            memo=s.memo,
        )
    tran = t.invtran
    date = dates.row(tran.fitid)
    base = {"date": date, "fitId": tran.fitid, "memo": tran.memo}
    sec = getattr(t, "secid", None)
    key = sec.uniqueid if sec is not None else None
    fees = (getattr(t, "commission", None) or Decimal(0)) + (getattr(t, "fees", None) or Decimal(0))
    if name in ("BUYOPT", "SELLOPT"):
        return Row(
            kind=OPTION_TRADES[t.optbuytype if name == "BUYOPT" else t.optselltype],
            amount=t.total,
            security=key,
            quantity=abs(t.units),
            price=t.unitprice,
            fees=fees or None,
            **base,
        )
    if name == "CLOSUREOPT":
        return Row(
            kind=OPTION_ENDS[t.optaction],
            amount=Decimal(0),
            security=key,
            quantity=abs(t.units),
            relFitId=t.relfitid,
            **base,
        )
    if name.startswith("BUY"):
        return Row(
            kind="buy",
            amount=t.total,
            security=key,
            quantity=abs(t.units),
            price=t.unitprice,
            fees=fees or None,
            **base,
        )
    if name.startswith("SELL"):
        return Row(
            kind="sell",
            amount=t.total,
            security=key,
            quantity=abs(t.units),
            price=t.unitprice,
            fees=fees or None,
            **base,
        )
    if name == "INCOME":
        kind = {"INTEREST": "interest", "CGLONG": "capital-gain", "CGSHORT": "capital-gain"}.get(
            t.incometype, "dividend"
        )
        return Row(
            kind=kind,
            amount=t.total,
            security=key,
            dividendType=INCOME_TYPES.get(t.incometype),
            **base,
        )
    if name == "REINVEST":
        return Row(
            kind="reinvest",
            amount=-abs(t.total),
            security=key,
            quantity=t.units,
            price=t.unitprice,
            fees=fees or None,
            dividendType=INCOME_TYPES.get(t.incometype),
            **base,
        )
    if name == "TRANSFER":
        kind = "transfer-in" if t.tferaction == "IN" else "transfer-out"
        return Row(kind=kind, amount=Decimal(0), security=key, quantity=abs(t.units), **base)
    if name == "SPLIT":
        # Its figures are each above 0 or below it: `_splits` refused any other.
        ratio = t.numerator / t.denominator
        return Row(kind="split", amount=Decimal(0), security=key, splitRatio=ratio, **base)
    if name == "RETOFCAP":
        return Row(kind="return-of-capital", amount=t.total, security=key, **base)
    if name in ("INVEXPENSE", "MARGININTEREST"):
        return Row(kind="fee", amount=-abs(t.total), security=key, **base)
    return None
