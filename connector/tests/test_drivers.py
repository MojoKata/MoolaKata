"""The drivers (requirements S18.9): OFX Direct Connect and Schwab against mocks of their
institutions, and what each sends: files MoolaKata's importer reads, for the accounts whose
sync names the Connection."""

import datetime as dt
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest
from moolakata_connector import client, texts
from moolakata_connector.drivers import Account, registry
from moolakata_connector.drivers.ofx_direct import OfxDirect, request
from moolakata_connector.drivers.schwab import Schwab, to_ofx


class Fake(client.Transport):
    """An institution answering by path, recording what it was asked."""

    def __init__(self, answers):
        super().__init__(client.Egress())
        self.answers = answers
        self.calls = []

    def request(self, method, url, headers, body, pins=None):
        u = urlsplit(url)
        self.egress.check(u.hostname or "")
        self.calls.append((method, url, headers, body))
        status, reply = self.answers(method, u, headers, body)
        return client.Answer(
            status, {}, reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        )


OFX_OK = b"".join(
    [
        b"OFXHEADER:100\r\nDATA:OFXSGML\r\nVERSION:102\r\nSECURITY:NONE\r\nENCODING:USASCII\r\nCHARSET:1252\r\nCOMPRESSION:NONE\r\nOLDFILEUID:NONE\r\nNEWFILEUID:NONE\r\n\r\n<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS>",
        b"<DTSERVER>20261001<LANGUAGE>ENG</SONRS></SIGNONMSGSRSV1><BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STATUS><CODE>0<SEVERITY>INFO</STATUS>",
        b"<STMTRS><CURDEF>USD<BANKACCTFROM><BANKID>101000695<ACCTID>00001204<ACCTTYPE>CHECKING</BANKACCTFROM><BANKTRANLIST><DTSTART>20260901<DTEND>20260930<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260912<TRNAMT>-42.37<FITID>f1<NAME>SHELL</STMTTRN></BANKTRANLIST><LEDGERBAL><BALAMT>3457.63<DTASOF>20260930</LEDGERBAL></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>",
    ]
)
OFX_BAD = OFX_OK.replace(b"<SONRS><STATUS><CODE>0", b"<SONRS><STATUS><CODE>15500")


def test_the_ofx_request_names_the_account_and_signs_in():
    settings = {
        "url": "https://ofx.cu.example/ofx",
        "org": "CU",
        "fid": "1204",
        "accountType": "CHECKING",
        "accountId": "00001204",
        "bankId": "101000695",
    }
    body = request(settings, {"username": "jane", "password": "pw"}, dt.date(2026, 9, 1)).decode()
    assert body.startswith("OFXHEADER:100") and "<USERID>jane<USERPASS>pw" in body
    assert "<BANKID>101000695<ACCTID>00001204<ACCTTYPE>CHECKING" in body
    assert "<DTSTART>20260901" in body and "<ORG>CU<FID>1204" in body
    card = request({**settings, "accountType": "CREDITCARD"}, {}, dt.date(2026, 9, 1)).decode()
    assert "<CCSTMTRQ><CCACCTFROM><ACCTID>00001204" in card
    inv = request({**settings, "accountType": "INVESTMENT"}, {}, dt.date(2026, 9, 1)).decode()
    assert (
        "<INVSTMTRQ><INVACCTFROM><BROKERID>101000695<ACCTID>00001204" in inv and "<INCPOS>" in inv
    )


def test_the_ofx_request_escapes_what_it_carries_and_alters_nothing():
    # SGML values escape &, < and >; a character Windows-1252 can't hold is refused
    # with a message, never sent as "?".
    settings = {"url": "https://ofx.cu.example/ofx", "org": "A&B <CU>", "accountId": "1204"}
    body = request(settings, {"username": "al<ice", "password": "p<ss&word>€"}, dt.date(2026, 9, 1))
    text = body.decode("cp1252")
    assert "<USERID>al&lt;ice<USERPASS>p&lt;ss&amp;word&gt;€<LANGUAGE>" in text
    assert "<ORG>A&amp;B &lt;CU&gt;<FID>" in text
    sent = Fake(lambda *a: (200, OFX_OK))
    out = OfxDirect().run(settings, {"username": "al", "password": "zażółć"}, [], sent)
    assert (out.state, out.code, out.values) == (
        "failing",
        "connection.ofx-value-unsendable",
        {"what": "password"},
    )
    assert sent.calls == [], "nothing is sent when a value cannot be carried as typed"


def test_ofx_direct_posts_the_statement_to_the_account_with_those_last_four():
    settings = {
        "url": "https://ofx.cu.example/ofx",
        "org": "CU",
        "fid": "1204",
        "accountType": "CHECKING",
        "accountId": "00001204",
        "bankId": "101000695",
    }
    good = Fake(lambda m, u, h, b: (200, OFX_OK) if b"<USERPASS>pw" in b else (200, OFX_BAD))
    good.egress.allow("ofx.cu.example")
    d = OfxDirect()
    assert d.hosts_for(settings) == ("ofx.cu.example",)
    accounts = [
        Account("Acct_1", "Everyday ••1204", ["ofx"]),
        Account("Acct_2", "Other ••9999", []),
    ]
    r = d.run(settings, {"username": "jane", "password": "pw"}, accounts, good)
    assert r.state == "ok" and [f.account_id for f in r.files] == ["Acct_1"]
    assert r.files[0].data == OFX_OK and r.files[0].fmt == "ofx"
    assert r.found == [{"name": "Checking", "last4": "1204"}]
    assert good.calls[0][2]["Content-Type"] == "application/x-ofx"
    r = d.run(settings, {"username": "jane", "password": "wrong"}, accounts, good)
    assert r.state == "needs-sign-in" and r.files == []
    assert d.run({**settings, "url": "http://plain"}, {}, accounts, good).state == "failing"
    # Another host than the one named is refused by the allowlist.
    strict = Fake(lambda *a: (200, OFX_OK))
    with pytest.raises(client.EgressRefused):
        d.run({**settings, "url": "https://elsewhere.example/ofx"}, {}, accounts, strict)


SCHWAB_ACCOUNT = {
    "securitiesAccount": {
        "accountNumber": "12344417",
        "type": "MARGIN",
        "positions": [
            {
                "instrument": {
                    "symbol": "VTI",
                    "cusip": "922908769",
                    "assetType": "ETF",
                    "description": "Vanguard Total Stock Market ETF",
                },
                "longQuantity": 10.5,
                "shortQuantity": 0,
                "averagePrice": 250.1,
                "marketValue": 2888.75,
            }
        ],
        "currentBalances": {"cashBalance": 1200.5, "liquidationValue": 4089.25},
    }
}
SCHWAB_TXNS = [
    {
        "activityId": 9001,
        "time": "2026-09-12T14:03:00+0000",
        "type": "TRADE",
        "description": "BUY TRADE",
        "netAmount": -1251.0,
        "transferItems": [
            {
                "instrument": {"symbol": "VTI", "cusip": "922908769", "assetType": "ETF"},
                "amount": 5,
                "price": 250.2,
                "cost": -1251.0,
            },
            {"instrument": {"assetType": "CURRENCY", "symbol": "USD"}, "amount": 1251.0},
        ],
    },
    {
        "activityId": 9002,
        "time": "2026-09-20T09:00:00+0000",
        "type": "DIVIDEND_OR_INTEREST",
        "description": "QUALIFIED DIVIDEND (VTI)",
        "netAmount": 8.12,
        "transferItems": [
            {"instrument": {"symbol": "VTI", "cusip": "922908769", "assetType": "ETF"}, "amount": 0}
        ],
    },
    {
        "activityId": 9003,
        "time": "2026-09-25T09:00:00+0000",
        "type": "ELECTRONIC_FUND",
        "description": "ACH deposit",
        "netAmount": 500.0,
        "transferItems": [
            {"instrument": {"assetType": "CURRENCY", "symbol": "USD"}, "amount": 500.0}
        ],
    },
]


def schwab_answers(expired_refresh=False):
    def answer(method, u, headers, body):
        if u.path == "/v1/oauth/token":
            form = parse_qs(body.decode())
            if form.get("grant_type") == ["refresh_token"] and expired_refresh:
                return 401, {"error": "invalid_grant"}
            if form.get("grant_type") == ["authorization_code"] and form.get("code") != ["abc"]:
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": "at-1", "refresh_token": "rt-1", "expires_in": 1800}
        if headers.get("Authorization") != "Bearer at-1":
            return 401, {}
        if u.path == "/trader/v1/accounts/accountNumbers":
            return 200, [{"accountNumber": "12344417", "hashValue": "HASH1"}]
        if u.path == "/trader/v1/accounts":
            return 200, [SCHWAB_ACCOUNT]
        if u.path == "/trader/v1/accounts/HASH1/transactions":
            return 200, SCHWAB_TXNS
        return 404, {}

    return answer


def test_schwab_signs_in_from_the_landed_address_keeps_the_refresh_token_and_posts_ofx():
    from urllib.parse import parse_qs

    d = Schwab()
    start = d.sign_in({"appKey": "KEY"})
    assert start.startswith("https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY")
    state = parse_qs(urlsplit(start).query)["state"][0]
    assert d.sign_in({"appKey": "KEY"}) == start, "one sign-in address while it waits"
    # An address pasted back from a sign-in this connector didn't start is refused.
    forged = d.run(
        {"appKey": "KEY"},
        {"appSecret": "SECRET", "landed": "https://127.0.0.1/?code=abc&state=other"},
        [],
        Fake(schwab_answers()),
    )
    assert (forged.state, forged.code) == ("needs-sign-in", "connection.schwab-sign-in-other")
    http = Fake(schwab_answers())
    http.egress.allow(*d.hosts)
    accounts = [
        Account("Acct_1", "Individual ••4417", ["ofx"]),
        Account("Acct_2", "IRA ••0921", []),
    ]
    r = d.run(
        {"appKey": "KEY"},
        {"appSecret": "SECRET", "landed": f"https://127.0.0.1/?code=abc&session=x&state={state}"},
        accounts,
        http,
    )
    assert r.state == "ok", (r.code, r.values)
    assert r.credentials["refreshToken"] == "rt-1" and r.credentials["appSecret"] == "SECRET"
    assert r.credentials["refreshUntil"] > time.time() + 6 * 86400
    assert r.found == [{"name": "Margin", "last4": "4417"}]
    assert [f.account_id for f in r.files] == ["Acct_1"] and r.files[0].fmt == "ofx"
    token_call = http.calls[0]
    assert token_call[2]["Authorization"].startswith("Basic ") and b"code=abc" in token_call[3]
    # MoolaKata's own importer reads what was made: positions, the trade, the dividend, cash.
    from moolakata.importers import ofx as mk_ofx

    parsed = mk_ofx.read(r.files[0].data)
    assert parsed.accountKind == "investment" and parsed.accountNumber == "12344417"
    kinds = sorted(row.kind for row in parsed.rows)
    assert kinds == ["buy", "dividend", "transfer"], kinds
    buy = next(row for row in parsed.rows if row.kind == "buy")
    assert str(buy.quantity) == "5" and str(buy.price) == "250.2" and buy.security == "922908769"
    assert parsed.securities["922908769"].symbol == "VTI"
    assert len(parsed.positions) == 1 and str(parsed.positions[0].quantity) == "10.5"
    assert parsed.balances and str(parsed.balances[0][1]) == "1200.5"
    # A second run uses the access token; past its life, the refresh token; past seven days,
    # the owner must sign in again, at the address reported.
    http.calls.clear()
    r2 = d.run({"appKey": "KEY"}, r.credentials, accounts, http)
    assert r2.state == "ok" and http.calls[0][1].endswith("/accounts/accountNumbers")
    expired = {**r.credentials, "accessUntil": 0, "refreshUntil": 0}
    r3 = d.run({"appKey": "KEY"}, expired, accounts, http)
    assert r3.state == "needs-sign-in" and "authorize" in r3.sign_in
    stale = Fake(schwab_answers(expired_refresh=True))
    stale.egress.allow(*d.hosts)
    r4 = d.run({"appKey": "KEY"}, {**r.credentials, "accessUntil": 0}, accounts, stale)
    assert r4.state == "needs-sign-in"


def test_schwab_ofx_names_every_security_once():
    data = to_ofx(
        SCHWAB_ACCOUNT["securitiesAccount"], SCHWAB_TXNS, dt.datetime(2026, 10, 1, tzinfo=dt.UTC)
    )
    text = data.decode()
    assert text.count("<STOCKINFO>") == 1 and "<TICKER>VTI" in text
    assert "<BUYSTOCK>" in text and "<INCOME>" in text and "<INVBANKTRAN>" in text
    assert "<DTSTART>20260912120000" in text


def test_every_driver_is_registered_with_its_limits():
    names = set(registry())
    assert names == {"ofx-direct", "schwab"}
    # What a driver is unless it says otherwise: its declared hosts, nothing bound, no
    # sign-in, and a run it must write itself.
    from moolakata_connector.drivers import Driver

    base = Driver()
    assert (base.hosts_for({"url": "https://x"}), base.binds({}), base.sign_in({})) == (
        (),
        None,
        None,
    )
    with pytest.raises(NotImplementedError):
        base.run({}, None, [], None)


def test_a_schwab_run_names_what_it_left_out(monkeypatch):
    # S18.9.2: a transaction the driver can't write whole is named in the Connection's
    # message, never dropped unsaid (the connector corpus has the rest).
    import test_drivers as here

    future = {
        "activityId": 9100,
        "time": "2026-09-22T14:00:00+0000",
        "type": "TRADE",
        "description": "BUY E-MINI S&P 500",
        "netAmount": -2.25,
        "transferItems": [{"instrument": {"assetType": "FUTURE", "symbol": "/ESZ26"}, "amount": 1}],
    }
    monkeypatch.setattr(here, "SCHWAB_TXNS", [*SCHWAB_TXNS, future])
    d = Schwab()
    http = Fake(schwab_answers())
    http.egress.allow(*d.hosts)
    creds = {"appSecret": "S", "accessToken": "at-1", "accessUntil": time.time() + 600}
    r = d.run({"appKey": "KEY"}, creds, [Account("Acct_1", "Individual ••4417", ["ofx"])], http)
    assert r.state == "ok" and len(r.files) == 1
    assert (r.code, r.values["left"]) == ("connection.statements-left-out", 1)
    assert r.values["names"] == "••4417 20260922 TRADE: BUY E-MINI S&P 500"


def test_ofx_direct_names_what_the_server_answered():
    # S18.9.2.1: an answer that isn't an OFX sign-on, or a code of its own, is failing with
    # it; a line break in a value is never sent.
    settings = {"url": "https://ofx.cu.example/ofx", "org": "CU", "accountId": "1204"}
    d, creds = OfxDirect(), {"username": "jane", "password": "pw"}
    refused = OFX_OK.replace(b"<SONRS><STATUS><CODE>0", b"<SONRS><STATUS><CODE>2000")
    for status, body, said in (
        (500, OFX_OK, ("connection.ofx-http-refused", {"status": 500})),
        (200, b"<html>maintenance</html>", ("connection.ofx-http-refused", {"status": 200})),
        (200, refused, ("connection.ofx-refused", {"code": "2000"})),
    ):
        http = Fake(lambda *a, s=status, b=body: (s, b))
        http.egress.allow("ofx.cu.example")
        r = d.run(settings, creds, [], http)
        assert (r.state, (r.code, r.values)) == ("failing", said)
    sent = Fake(lambda *a: (200, OFX_OK))
    for field, value in (("username", "jane\r\n<USERPASS>x"), ("password", "p\nw")):
        r = d.run(settings, {**creds, field: value}, [], sent)
        assert (r.state, r.code, r.values) == (
            "failing",
            "connection.ofx-value-not-one-line",
            {"what": field},
        )
    assert sent.calls == []


def schwab_run(txns, positions=(), answers=None):
    """A Schwab run with a live access token, its account holding `positions`."""
    acct = {**SCHWAB_ACCOUNT["securitiesAccount"], "positions": list(positions)}

    def answer(method, u, headers, body):
        if u.path == "/trader/v1/accounts/accountNumbers":
            return 200, [{"accountNumber": "12344417", "hashValue": "HASH1"}]
        if u.path == "/trader/v1/accounts":
            return 200, [{"securitiesAccount": acct}]
        return 200, txns

    d = Schwab()
    http = Fake(answers or answer)
    http.egress.allow(*d.hosts)
    creds = {"appSecret": "S", "accessToken": "at-1", "accessUntil": time.time() + 600}
    return d.run({"appKey": "KEY"}, creds, [Account("Acct_1", "Individual ••4417", ["ofx"])], http)


def test_schwab_refusing_or_failing_is_said_and_a_sign_in_needs_the_app_key():
    def refusing(status):
        return lambda m, u, h, b: (status, {"message": "no"})

    r = schwab_run([], answers=refusing(401))
    assert (r.state, r.code) == ("needs-sign-in", "connection.schwab-token-refused")
    assert r.sign_in.startswith("https://api.schwabapi.com/v1/oauth/authorize?client_id=KEY")
    with pytest.raises(texts.Coded) as e:
        schwab_run([], answers=refusing(503))
    assert (e.value.code, e.value.values) == (
        "connection.schwab-http-refused",
        {"status": 503, "path": "/accounts/accountNumbers"},
    )
    d = Schwab()
    assert d.sign_in({}) is None and d.sign_in({"appKey": ""}) is None
    landed = {"appSecret": "S", "landed": "https://127.0.0.1/?state=x"}
    r = d.run({}, landed, [], Fake(refusing(500)))
    assert (r.state, r.code) == ("needs-sign-in", "connection.schwab-no-code")
    assert r.sign_in is None


def option(**over):
    return {"assetType": "OPTION", "symbol": "AAPL  261120C00150000", **over}


def test_schwab_writes_what_it_can_whole_and_names_the_rest():
    # S18.9.2: a pending or cancelled transaction isn't one yet; an option's terms come from
    # its OCC symbol when Schwab doesn't give them, with 100 shares a contract; a position
    # with no OFX form writes nothing; anything else it can't write whole is named.
    import re as re_mod

    when = "2026-09-0{}T10:00:00+0000"
    txns = [
        {"activityId": 1, "status": "PENDING", "type": "TRADE", "time": when.format(1)},
        {"activityId": 2, "status": "INVALID", "type": "TRADE", "time": when.format(1)},
        {
            "activityId": 3,
            "time": when.format(2),
            "type": "TRADE",
            "description": "BUY TO OPEN",
            "netAmount": -310.65,
            "transferItems": [
                {
                    "instrument": option(),
                    "amount": 1,
                    "price": 3.1,
                    "cost": -310.0,
                    "positionEffect": "OPENING",
                },
                {
                    "instrument": {"assetType": "CURRENCY", "symbol": "CURRENCY_USD"},
                    "feeType": "COMMISSION",
                    "cost": -0.65,
                },
            ],
        },
        {
            "activityId": 4,
            "time": when.format(3),
            "type": "RECEIVE_AND_DELIVER",
            "description": "SHARES TRANSFERRED IN",
            "netAmount": 0,
            "transferItems": [
                {"instrument": {"assetType": "INDEX", "symbol": "$SPX"}, "amount": 3}
            ],
        },
        {
            "activityId": 5,
            "time": when.format(4),
            "type": "RECEIVE_AND_DELIVER",
            "description": "OPTION EXPIRATION",
            "netAmount": 0,
            "transferItems": [
                {"instrument": option(symbol="AAPL  261120P00140000"), "amount": -1},
                {"instrument": {"assetType": "INDEX", "symbol": "$SPX"}, "amount": 0},
            ],
        },
        {
            "activityId": 6,
            "time": when.format(5),
            "type": "SMA_ADJUSTMENT",
            "description": "SMA ADJ",
            "netAmount": 12.5,
        },
    ]
    positions = [
        {"instrument": option(), "longQuantity": 1, "shortQuantity": 0, "marketValue": 320},
        {"instrument": {"assetType": "FUTURE", "symbol": "/ESZ26"}, "longQuantity": 1},
        {
            "instrument": {"assetType": "EQUITY", "symbol": "XYZ", "cusip": "98765X101"},
            "longQuantity": 2,
            "shortQuantity": 2,
            "marketValue": 0,
        },
    ]
    r = schwab_run(txns, positions)
    assert r.state == "ok"
    assert (r.code, r.values) == (
        "connection.statements-left-out",
        {"n": 1, "left": 2, "held": 1, "both": "yes",
         "names": "••4417 20260903 RECEIVE_AND_DELIVER: SHARES TRANSFERRED IN; ••4417 20260905 "
                  "SMA_ADJUSTMENT: SMA ADJ; ••4417 position /ESZ26 (FUTURE)"},
    )  # fmt: skip
    # The words, where they are the point: the counts first, then what was left out.
    assert texts.text(r.code, r.values).startswith("1 statement; 2 transactions and 1 position")
    text = r.files[0].data.decode("cp1252")
    assert re_mod.findall(r"<FITID>([^<]+)", text) == ["3", "5"], "nothing pending or cancelled"
    assert "<OPTBUYTYPE>BUYTOOPEN<SHPERCTRCT>100" in text and "<COMMISSION>0.65" in text
    assert "<OPTTYPE>CALL<STRIKEPRICE>150<DTEXPIRE>20261120<SHPERCTRCT>100" in text
    assert "<OPTTYPE>PUT<STRIKEPRICE>140<DTEXPIRE>20261120" in text
    assert "<OPTACTION>EXPIRE<UNITS>1<SHPERCTRCT>100" in text
    assert "/ESZ26" not in text and "$SPX" not in text, "no OFX form: no position, no security"
    assert "<UNIQUEIDTYPE>CUSIP</SECID><HELDINACCT>CASH<POSTYPE>LONG<UNITS>0<UNITPRICE>0" in text
    assert "<UNITS>1<UNITPRICE>3.2<MKTVAL>320" in text, "a contract's price per share"
    from moolakata.importers import ofx as mk_ofx

    assert mk_ofx.read(r.files[0].data).accountNumber == "12344417", "MoolaKata reads it"


def test_an_option_whose_terms_schwab_doesnt_give_is_left_out_and_named():
    # S18.9.2.5: no right, no expiry and no OCC symbol: never written with made-up terms.
    # Its position, its trade and its end are left out of the file and named; one whose terms
    # Schwab gives is written with them.
    vague = {"assetType": "OPTION", "symbol": "AAPL WEEKLY", "description": "AAPL CALL"}
    given = {"assetType": "OPTION", "symbol": "AAPL WEEKLY2", "putCall": "PUT",
             "expirationDate": "2026-12-18T00:00:00.000+00:00", "strikePrice": 95.5,
             "optionMultiplier": 10}  # fmt: skip
    when = "2026-09-0{}T10:00:00+0000"
    txns = [
        {"activityId": 1, "time": when.format(1), "type": "TRADE", "description": "BUY TO OPEN",
         "netAmount": -300, "transferItems": [{"instrument": vague, "amount": 1, "price": 3,
         "cost": -300, "positionEffect": "OPENING"}]},
        {"activityId": 2, "time": when.format(2), "type": "RECEIVE_AND_DELIVER",
         "description": "OPTION EXPIRATION", "netAmount": 0,
         "transferItems": [{"instrument": vague, "amount": -1}]},
        {"activityId": 3, "time": when.format(3), "type": "TRADE", "description": "SELL TO OPEN",
         "netAmount": 40, "transferItems": [{"instrument": given, "amount": -1, "price": 4,
         "cost": 40, "positionEffect": "OPENING"}]},
    ]  # fmt: skip
    positions = [
        {"instrument": vague, "longQuantity": 1, "marketValue": 300},
        {"instrument": given, "shortQuantity": 1, "marketValue": -38},
    ]
    r = schwab_run(txns, positions)
    assert r.state == "ok"
    assert (r.code, r.values) == (
        "connection.statements-left-out",
        {"n": 1, "left": 2, "held": 1, "both": "yes",
         "names": "••4417 20260901 TRADE: BUY TO OPEN; ••4417 20260902 RECEIVE_AND_DELIVER: "
                  "OPTION EXPIRATION; ••4417 position AAPL WEEKLY (OPTION)"},
    )  # fmt: skip
    text = r.files[0].data.decode("cp1252")
    assert "AAPL WEEKLY<" not in text and "19700101" not in text, "nothing made up"
    assert text.count("<OPTINFO>") == 1
    assert "<OPTTYPE>PUT<STRIKEPRICE>95.5<DTEXPIRE>20261218<SHPERCTRCT>10" in text
    assert "<OPTSELLTYPE>SELLTOOPEN<SHPERCTRCT>10" in text
    assert "<POSTYPE>SHORT<UNITS>-1<UNITPRICE>3.8<MKTVAL>-38" in text
    from moolakata.importers import ofx as mk_ofx

    assert mk_ofx.read(r.files[0].data).accountNumber == "12344417", "MoolaKata reads it"
