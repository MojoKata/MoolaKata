"""The MCP endpoint (requirements S10.9): read-only tools through a user's access token, limited
to the token's chosen items, rate limited, and recorded in Activity."""

import pytest
from conftest import make_user, new_client, sign_in
from edits import giving_plan, make, remove, saved
from test_accounts import add, new_account

from moolakata import mcp
from moolakata.ui.accounts import AccountRow


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def token(c, **body) -> str:
    r = make(c, "Token", **{"name": "Claude", **body})
    assert r.status_code == 200, r.text
    return r.json()["secret"]


def rpc(client, secret, method, params=None, id_=1, **headers):
    return client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}},
        headers={"Authorization": f"Bearer {secret}", "Origin": "", **headers},
    )


def call(client, secret, name, **args):
    r = rpc(client, secret, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.text
    return r.json()["result"]


@pytest.fixture
def agent(server):
    with new_client(server) as c:
        c.headers.pop("Origin", None)
        yield c


def test_an_assistant_initializes_and_lists_read_only_tools(jane, agent):
    secret = token(jane)
    r = rpc(agent, secret, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert res["protocolVersion"] == "2025-06-18" and res["serverInfo"]["name"] == "MoolaKata"
    note = agent.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert note.status_code == 202
    tools = rpc(agent, secret, "tools/list").json()["result"]["tools"]
    assert {"list_accounts", "list_transactions", "get_tax_panels"} <= {t["name"] for t in tools}
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
    assert rpc(agent, secret, "resources/list").json()["error"]["code"] == -32601


def test_tools_read_what_the_user_can_see_and_record_each_call(server, jane, agent):
    a = new_account(jane, name="Everyday checking", type="checking")
    add(jane, a["id"], amount="-42.50", payee="Blue Bottle Coffee")
    make_user(server, "john")
    john = sign_in(server, "john")
    hidden = new_account(john, name="John's own", type="checking")
    secret = token(jane)
    out = call(agent, secret, "list_accounts")
    assert not out["isError"]
    names = [x["name"] for x in out["structuredContent"]["result"]]
    assert names == ["Everyday checking"]
    # An account's row, never its detail: its notes stay on its page (S10.9).
    assert set(out["structuredContent"]["result"][0]) == set(AccountRow.model_fields)
    txns = call(agent, secret, "list_transactions", account_id=a["id"])
    assert [t["payee"] for t in txns["structuredContent"]["result"]] == ["Blue Bottle Coffee"]
    refused = call(agent, secret, "get_account_holdings", account_id=hidden["id"])
    assert refused["isError"]
    assert call(agent, secret, "list_transactions", nonsense=1)["isError"]
    for wrong in ({"limit": -1}, {"limit": 100000}, {"limit": "5"}, {"from": "yesterday"}):
        assert call(agent, secret, "list_transactions", **wrong)["isError"], wrong
    assert call(agent, secret, "list_positions", kind="bonds")["isError"]
    assert call(agent, secret, "get_budget_month", budget_id="x", month="Oct")["isError"]
    feed = jane.get("/ui/api/activity").json()
    texts = [e["text"] for e in (feed["items"] if isinstance(feed, dict) else feed)]
    assert any("access token Claude read list accounts" in x for x in texts), texts[:5]
    listed = jane.get("/ui/api/profile/tokens").json()["items"][0]
    assert listed["lastUsedAt"]


def test_giving_reads_the_users_own_plan(jane, agent):
    saved(giving_plan(jane, 2026, targetKind="amount", amount="5000"))
    out = call(agent, token(jane), "get_giving", year=2026)
    assert not out["isError"], out
    assert out["structuredContent"]["result"]["plan"]["targetKind"] == "amount"


def test_giving_reads_a_plan_shared_with_the_user_and_refuses_another(server, jane, agent):
    """S7.9.1, S10.9: `plan` chooses a giving plan the user reads, as the Giving screen's
    choice does; none, their own; one they don't read is refused as the route refuses it."""
    from edits import share

    make_user(server, "john")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    hers = saved(giving_plan(jane, 2026, targetKind="amount", amount="5000"))
    his = saved(giving_plan(john, 2026, targetKind="amount", amount="700"))
    secret = token(john)
    own = call(agent, secret, "get_giving", year=2026)["structuredContent"]["result"]
    assert own["plan"]["id"] == his["id"]
    assert call(agent, secret, "get_giving", year=2026, plan=hers["id"])["isError"]
    assert john.get("/ui/api/giving", params={"year": 2026, "plan": hers["id"]}).status_code == 404
    share(jane, "giving-plan", hers["id"], users={john_id: "read"})
    out = call(agent, secret, "get_giving", year=2026, plan=hers["id"])
    assert not out["isError"], out
    assert out["structuredContent"]["result"]["plan"]["id"] == hers["id"]
    tools = rpc(agent, secret, "tools/list").json()["result"]["tools"]
    (giving,) = [t for t in tools if t["name"] == "get_giving"]
    assert "plan" in giving["inputSchema"]["properties"]


def test_a_chosen_items_token_reads_only_its_items(server, jane, agent):
    a = new_account(jane, name="Brokerage", type="brokerage")
    b = new_account(jane, name="Checking", type="checking")
    add(jane, b["id"], amount="-10.00", payee="Hidden payee")
    secret = token(jane, scope="chosen", items=[{"kind": "account", "id": a["id"]}])
    names = [x["name"] for x in call(agent, secret, "list_accounts")["structuredContent"]["result"]]
    assert names == ["Brokerage"]
    assert call(agent, secret, "list_transactions")["structuredContent"]["result"] == []
    assert call(agent, secret, "list_transactions", account_id=b["id"])["isError"]
    whole = call(agent, secret, "list_budgets")
    said = "This token reads only its chosen accounts and portfolios."
    assert whole == {"content": [{"type": "text", "text": said}], "isError": True}


def test_the_endpoint_refuses_without_a_live_token_or_from_a_web_page(server, jane, agent):
    assert rpc(agent, "mkt_nope.nope", "ping").status_code == 401
    r = agent.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401 and "Bearer" in r.headers["www-authenticate"]
    secret = token(jane)
    assert rpc(agent, secret, "ping").json()["result"] == {}
    assert rpc(agent, secret, "ping", Origin="https://evil.example").status_code == 403
    assert agent.get("/mcp", headers={"Authorization": f"Bearer {secret}"}).status_code == 405
    # A token is never a way into the app's own API.
    r = agent.get("/ui/api/accounts", headers={"Authorization": f"Bearer {secret}"})
    assert r.status_code == 401
    saved(remove(jane, "Token", jane.get("/ui/api/profile/tokens").json()["items"][0]))
    assert rpc(agent, secret, "ping").status_code == 401


def test_calls_are_limited_to_60_a_minute_per_token(server, jane, agent, monkeypatch):
    monkeypatch.setattr(mcp, "LIMIT", mcp.ratelimit.Window(60, 60))
    secret = token(jane)
    for _ in range(60):
        assert rpc(agent, secret, "ping").status_code == 200
    r = rpc(agent, secret, "ping")
    assert r.status_code == 429 and r.headers["retry-after"]
    # The assistant is told why, in the words it can pass on.
    assert (r.json()["code"], r.json()["detail"]) == (
        "rate-limited",
        "Too many calls. Try again in a moment.",
    )
    assert rpc(agent, token(jane, name="Another"), "ping").status_code == 200


def test_every_tool_is_in_the_api_reference():
    """docs/api.md lists each MCP tool (S10.9): a new tool without its row fails here."""
    from moolakata import paths
    from moolakata.mcp import TOOLS

    text = (paths.ROOT / "docs" / "api.md").read_text()
    missing = [name for name in TOOLS if f"| `{name}`" not in text]
    assert missing == []


def test_tool_names_and_arguments_are_snake_case():
    """MCP's spelling for names and arguments, the one exception to camelCase (S13.8.2)."""
    import re

    from moolakata.mcp import TOOLS

    names = [*TOOLS, *(a for t in TOOLS.values() for a in t.params)]
    assert [n for n in names if not re.fullmatch(r"[a-z]+(_[a-z]+)*", n)] == []


@pytest.mark.parametrize(
    "method, params, said",
    [
        ("initialize", [1], "params is an object."),
        ("tools/call", [1], "params is an object."),
        ("tools/call", "list_accounts", "params is an object."),
        ("tools/call", {"name": ["list_accounts"]}, "No tool ['list_accounts']."),
        (
            "tools/call",
            {"name": "list_accounts", "arguments": [{"a": 1}]},
            "arguments is an object.",
        ),
        ("tools/call", {"name": "list_accounts", "arguments": "x"}, "arguments is an object."),
    ],
)
def test_params_name_or_arguments_of_the_wrong_type_are_invalid_params(
    jane, agent, method, params, said
):
    """JSON-RPC's -32602 for params, a tool's name or its arguments not of their type, saying
    which (S10.9.6)."""
    secret = token(jane)
    r = agent.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["error"] == {"code": -32602, "message": said}


def _made(r) -> dict:
    assert r.status_code == 200, r.text
    return r.json()


def test_every_tool_answers_a_whole_token_as_its_screen_does(server, jane, agent):
    """S10.9: each tool reads with the screens' own code: positions, portfolios, budgets and
    their months, gifts coming up, tax books and their panels."""
    acct = new_account(jane, name="Taxable", type="brokerage")
    p = _made(make(jane, "Portf", name="Growth", accountIds=[acct["id"]], benchmark="60-40"))
    b = _made(make(jane, "Bdgt", name="Household", accountIds=[acct["id"]]))
    me = jane.get("/ui/api/session").json()["user"]["id"]
    book = _made(make(jane, "TaxBk", year=2026, filers=[me]))["id"]
    secret = token(jane)

    def result(name, **args):
        out = call(agent, secret, name, **args)
        assert not out["isError"], (name, out)
        return out["structuredContent"]["result"]

    assert result("list_transactions") == []  # every account the user reads: none has any
    assert {"open", "closed", "summary"} <= set(result("list_positions"))
    assert set(result("list_positions", kind="options")) >= {"open", "closed"}
    # Every account together, as the Portfolios screen lists it first, and the one made.
    assert [x["id"] for x in result("list_portfolios")] == ["all", p["id"]]
    one = result("get_portfolio", portfolio_id=p["id"])
    assert one["portfolio"]["id"] == p["id"] and {"holdings", "returns"} <= set(one)
    assert b["id"] in [x["id"] for x in result("list_budgets")]
    month = result("get_budget_month", budget_id=b["id"], month="2026-10")
    assert month["month"] == "2026-10-01"
    assert result("list_upcoming_gifts") == []  # nobody with a birthday or holiday yet
    assert [x["id"] for x in result("list_tax_books")["books"]] == [book]
    assert result("get_tax_panels", book_id=book)


def test_a_chosen_items_token_reads_only_its_portfolios_and_positions(server, jane, agent):
    """S10.9: a chosen-items token's positions are its accounts' alone, without the totals of
    every account; its portfolios are those chosen, and another is refused."""
    a = new_account(jane, name="Chosen", type="brokerage")
    b = new_account(jane, name="Other", type="brokerage")
    mine = _made(make(jane, "Portf", name="Mine", accountIds=[a["id"]], benchmark="60-40"))
    other = _made(make(jane, "Portf", name="Other", accountIds=[b["id"]], benchmark="60-40"))
    items = [{"kind": "account", "id": a["id"]}, {"kind": "portfolio", "id": mine["id"]}]
    secret = token(jane, scope="chosen", items=items)
    positions = call(agent, secret, "list_positions")["structuredContent"]["result"]
    assert "summary" not in positions
    listed = call(agent, secret, "list_portfolios")["structuredContent"]["result"]
    assert [x["id"] for x in listed] == [mine["id"]], "never every account's together"
    refused = call(agent, secret, "get_portfolio", portfolio_id=other["id"])
    assert refused["isError"]
    assert refused["content"][0]["text"] == "This token does not read that portfolio."
    assert not call(agent, secret, "get_portfolio", portfolio_id=mine["id"])["isError"]


@pytest.mark.parametrize(
    ("name", "args", "said"),
    [
        ("get_account_holdings", {}, "get_account_holdings needs account_id."),
        ("get_account_holdings", {"account_id": ""}, "get_account_holdings needs account_id."),
        ("list_accounts", {"limit": 5}, "list_accounts takes nothing."),
        (
            "list_transactions",
            {"wrong": 1},
            "list_transactions takes account_id, from, to, payee, limit.",
        ),
        ("list_transactions", {"payee": "x" * 201}, "payee is a string of at most 200 characters."),
        ("list_transactions", {"payee": 5}, "payee is a string of at most 200 characters."),
        ("list_transactions", {"limit": True}, "limit is a whole number."),
        ("list_transactions", {"limit": "5"}, "limit is a whole number."),
        ("list_transactions", {"limit": 0}, "limit is from 1 to 500."),
        ("list_transactions", {"limit": 501}, "limit is from 1 to 500."),
        ("list_transactions", {"from": "2026-13-01"}, "from is a date such as 2026-10-14."),
        ("list_positions", {"kind": "bonds"}, "kind is one of all, stocks, options, crypto."),
        (
            "get_budget_month",
            {"budget_id": "Bdgt_x", "month": "2026-1"},
            "month does not have the form ^\\d{4}-\\d{2}$.",
        ),
        ("get_giving", {"year": 1899}, "year is from 1900 to 2200."),
    ],
)
def test_a_tools_arguments_are_checked_against_its_schema(jane, agent, name, args, said):
    """S10.9.5: arguments a tool doesn't take, one it needs left out or blank, or one not of
    its schema are refused as the tool's error, saying which and why."""
    out = call(agent, token(jane), name, **args)
    assert out == {"content": [{"type": "text", "text": said}], "isError": True}


def test_an_argument_exactly_at_its_bound_is_taken(jane, agent):
    """S10.9.5: at most 500 transactions, and a string of at most 200 characters; the bounds
    themselves are taken, as the schema's minimum and maximum say."""
    secret = token(jane)
    for args in ({"limit": 1}, {"limit": 500}, {"payee": "x" * 200}):
        out = call(agent, secret, "list_transactions", **args)
        assert out["isError"] is False, (args, out)


def test_a_call_from_the_servers_own_origin_is_answered_and_from_another_refused(jane, agent):
    """S10.9.6: only an Origin naming another site is refused; the server's own (its scheme
    and host) is answered, and the same host under another scheme is another site."""
    secret = token(jane)
    assert rpc(agent, secret, "ping", Origin="https://mk.test").json()["result"] == {}
    assert rpc(agent, secret, "ping", Origin="http://mk.test").status_code == 403


def test_a_date_not_of_its_form_is_refused_where_a_tool_reads_it():
    """A date the schema let through (checked there too) is still refused where it is read."""
    from moolakata.errors import Problem

    assert mcp._date(None) is None and mcp._date("") is None
    with pytest.raises(Problem) as e:
        mcp._date("14/10/2026")
    assert (e.value.status, e.value.code, e.value.detail) == (
        422,
        "date-unreadable",
        "'14/10/2026' is not a date such as 2026-10-14.",
    )


def test_a_body_not_json_or_not_one_request_is_a_parse_or_request_error(jane, agent):
    """JSON-RPC 2.0: a body that isn't JSON is -32700; JSON that isn't one request is -32600;
    a response sent to the server (no id) is taken and not answered."""
    secret = token(jane)
    headers = {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"}
    r = agent.post("/mcp", content=b"{not json", headers=headers)
    assert r.status_code == 400
    assert r.json() == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32700, "message": "Not JSON."},
    }
    for body in ([{"jsonrpc": "2.0", "id": 1, "method": "ping"}], {"jsonrpc": "1.0", "id": 1,
                 "method": "ping"}, {"jsonrpc": "2.0", "id": 1}):  # fmt: skip
        r = agent.post("/mcp", json=body, headers=headers)
        assert r.status_code == 400 and r.json()["error"] == {
            "code": -32600,
            "message": "One JSON-RPC 2.0 request.",
        }
    r = agent.post("/mcp", json={"jsonrpc": "2.0", "method": "ping"}, headers=headers)
    assert r.status_code == 202 and r.content == b""


def test_the_tools_are_s10_9_5s_with_their_arguments_and_the_whole_households_marked(jane, agent):
    """S10.9.5: the twelve tools, each listed under its own name with its arguments; those about
    the whole household (budgets, gifts, giving, taxes) are marked, and only they, so a
    chosen-items token is refused them. The table is built at import (`tool`)."""
    from moolakata.mcp import TOOLS, Tool

    assert list(TOOLS) == [
        "list_accounts",
        "get_account_holdings",
        "list_transactions",
        "list_positions",
        "list_portfolios",
        "get_portfolio",
        "list_budgets",
        "get_budget_month",
        "list_upcoming_gifts",
        "get_giving",
        "list_tax_books",
        "get_tax_panels",
    ]
    assert [name for name, t in TOOLS.items() if t.name != name] == []
    assert {name for name, t in TOOLS.items() if t.whole} == {
        "list_budgets",
        "get_budget_month",
        "list_upcoming_gifts",
        "get_giving",
        "list_tax_books",
        "get_tax_panels",
    }
    for t in TOOLS.values():
        assert isinstance(t.description, str) and t.description, t.name
        assert isinstance(t.params, dict) and isinstance(t.required, list), t.name
        assert set(t.required) <= set(t.params) and callable(t.run), t.name
    # A tool without arguments takes none; one with them, each of its own type.
    assert TOOLS["list_accounts"] == Tool(
        "list_accounts",
        "Every account the token reads: its type, balance and 30-day change.",
        {},
        [],
        mcp._list_accounts,
        False,
    )
    assert TOOLS["get_account_holdings"] == Tool(
        "get_account_holdings",
        "What an investing account holds: each instrument's quantity, value, cost and gain.",
        {"account_id": {"type": "string"}},
        ["account_id"],
        mcp._holdings,
        False,
    )
    tools = rpc(agent, token(jane), "tools/list").json()["result"]["tools"]
    assert tools[:2] == [
        {
            "name": "list_accounts",
            "description": "Every account the token reads: its type, balance and 30-day change.",
            "inputSchema": {
                "type": "object",
                "properties": {},
                "required": [],
                "additionalProperties": False,
            },
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        },
        {
            "name": "get_account_holdings",
            "description": (
                "What an investing account holds: each instrument's quantity, value, cost and gain."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"account_id": {"type": "string"}},
                "required": ["account_id"],
                "additionalProperties": False,
            },
            "annotations": {"readOnlyHint": True, "openWorldHint": False},
        },
    ]


def test_an_account_outside_a_chosen_items_token_is_refused_saying_so(server, jane, agent):
    """S10.9.5: a chosen-items token reads only its accounts; asked for another's holdings or
    transactions, the tool says why."""
    a = new_account(jane, name="Chosen", type="brokerage")
    b = new_account(jane, name="Other", type="brokerage")
    secret = token(jane, scope="chosen", items=[{"kind": "account", "id": a["id"]}])
    said = {"content": [{"type": "text", "text": "This token does not read that account."}]}
    for name, args in (
        ("get_account_holdings", {"account_id": b["id"]}),
        ("list_transactions", {"account_id": b["id"]}),
    ):
        assert call(agent, secret, name, **args) == {**said, "isError": True}, name
    assert not call(agent, secret, "get_account_holdings", account_id=a["id"])["isError"]


def test_an_item_outside_a_chosen_items_token_is_not_found_as_the_screens_answer_one(server, jane):
    """An account or portfolio a chosen-items token doesn't read is not found to it, as the
    screens answer one the user doesn't read (404, `not-found`): it isn't told the item is
    there. Everything else it reads, and a token for everything reads all."""
    from moolakata.errors import Problem

    make_user(server, "john")
    john = sign_in(server, "john")
    acct = new_account(john, name="John's own", type="brokerage")
    port = _made(make(john, "Portf", name="His", accountIds=[acct["id"]], benchmark="60-40"))
    screens = [
        jane.get(f"/ui/api/accounts/{acct['id']}/holdings"),
        jane.get(f"/ui/api/portfolios/{port['id']}"),
    ]
    assert [(r.status_code, r.json()["code"]) for r in screens] == [(404, "not-found")] * 2

    w = mcp.Who(token=None, caller=None, chosen={"account": {"Acct_a"}, "portfolio": {"Portf_a"}})
    with pytest.raises(Problem) as account:
        mcp._account_ok(w, "Acct_b")
    with pytest.raises(Problem) as portfolio:
        mcp._portfolio_ok(w, "Portf_b")
    assert [(e.value.status, e.value.code, e.value.detail) for e in (account, portfolio)] == [
        (404, "token-account-unread", "This token does not read that account."),
        (404, "token-portfolio-unread", "This token does not read that portfolio."),
    ]
    mcp._account_ok(w, "Acct_a")
    mcp._portfolio_ok(w, "Portf_a")
    everything = mcp.Who(token=None, caller=None, chosen=None)
    mcp._account_ok(everything, "Acct_b")
    mcp._portfolio_ok(everything, "Portf_b")


def test_a_chosen_items_tokens_positions_are_its_accounts_open_and_closed_rows(jane, agent):
    """S10.9.5: a chosen-items token's positions, open and closed, are those of its accounts,
    as the Positions screen shows them; a position's row names its account (`accountId`)."""
    from test_positions import trade

    a = new_account(jane, name="Chosen", type="brokerage")
    b = new_account(jane, name="Other", type="brokerage")
    for acct in (a, b):
        trade(jane, acct["id"], "2026-01-05", "buy", "10", "100")
        trade(jane, acct["id"], "2026-02-05", "sell", "4", "110")
    screen = jane.get("/ui/api/positions").json()
    assert sorted(r["accountId"] for r in screen["open"]) == sorted([a["id"], b["id"]])
    secret = token(jane, scope="chosen", items=[{"kind": "account", "id": a["id"]}])
    out = call(agent, secret, "list_positions")["structuredContent"]["result"]
    for rows in ("open", "closed"):
        mine = [r for r in screen[rows] if r["accountId"] == a["id"]]
        assert len(mine) == 1, rows
        assert [(r["accountId"], r["symbol"]) for r in out[rows]] == [
            (r["accountId"], r["symbol"]) for r in mine
        ], rows


def test_without_a_bearer_token_a_call_is_refused_saying_what_is_needed(server, jane, agent):
    """S10.9.1, S10.9.6: the token is sent as a bearer token (RFC 6750): without one, or with a
    live token under another scheme, the call is refused with a bearer challenge and words
    that say where a token comes from."""
    secret = token(jane)
    for auth in (None, f"Digest {secret}"):  # "Digest " is as long as "Bearer "
        r = agent.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Authorization": auth} if auth else {},
        )
        assert r.status_code == 401, auth
        assert r.headers["www-authenticate"] == 'Bearer realm="MoolaKata MCP"'
        assert (r.json()["code"], r.json()["detail"]) == (
            "token-refused",
            "An access token is required, as a bearer token: make one in Profile › Access tokens.",
        )
    assert rpc(agent, secret, "ping").status_code == 200


def test_every_answer_is_a_json_rpc_2_0_response_with_its_requests_id(jane, agent):
    """S10.9.6: JSON-RPC 2.0, whose response names its version and carries the request's id,
    a number or a string, beside the result."""
    secret = token(jane)
    for id_ in (7, "call-1"):
        r = rpc(agent, secret, "ping", id_=id_)
        assert r.json() == {"jsonrpc": "2.0", "id": id_, "result": {}}


def test_every_answer_says_it_is_json_and_refused_ones_too(jane, agent):
    """S10.9.6: an answer is JSON, and its content type says so, a refusal's as well."""
    secret = token(jane)
    for r in (rpc(agent, secret, "ping"), agent.post("/mcp", content=b"{", headers={
        "Authorization": f"Bearer {secret}", "Content-Type": "application/json"})):  # fmt: skip
        # A media type is read in any case (RFC 9110 §8.3.1).
        assert r.headers["content-type"].lower() == "application/json"


def test_an_answer_never_carries_a_number_json_has_no_words_for():
    """S13.8.2: JSON (RFC 8259) has no NaN or infinity, so an answer holding one is never
    written, rather than sent as text a client can't read."""
    for bad in (float("nan"), float("inf")):
        with pytest.raises(ValueError):
            mcp._answer({"jsonrpc": "2.0", "id": 1, "result": {"x": bad}})


def test_a_tokens_caller_is_never_an_admin_even_on_an_admins_token(server, admin_client):
    """S10.9.3: Settings and other users' data are never reached through a token, so its
    caller is the token's user without a session and without an admin's rights, though the
    user is an admin."""
    from starlette.requests import Request

    secret = token(admin_client)
    header = f"Bearer {secret}".encode()
    w = mcp._who(server, Request({"type": "http", "headers": [(b"authorization", header)]}))
    assert w.caller.user.username == "admin"
    assert (w.caller.session, w.caller.admin) == (None, False)
    assert w.caller.admin is False  # a bool, as a session's caller has it
    assert w.chosen is None


def test_a_tools_answer_is_its_result_as_exact_json_text_and_not_an_error(jane, agent):
    """MCP's tools/call result: the answer as JSON text, for a client that reads only text,
    its numbers exact (S13.8.2: a balance is `0.00`, never a float), beside the structured
    content and `isError` false."""
    from decimal import Decimal

    from moolakata import exactjson

    new_account(jane, name="Everyday checking", type="checking")
    out = call(agent, token(jane), "list_accounts")
    assert set(out) == {"content", "structuredContent", "isError"} and out["isError"] is False
    (text,) = out["content"]
    assert set(text) == {"type", "text"} and text["type"] == "text"
    assert '"balance": 0.00' in text["text"]
    (row,) = exactjson.loads(text["text"])
    assert (row["name"], row["balance"]) == ("Everyday checking", Decimal("0.00"))
    assert [r["id"] for r in out["structuredContent"]["result"]] == [row["id"]]


def test_a_tools_structured_content_is_the_same_exact_json_as_its_text(jane, agent):
    """S13.8.2: MCP's JSON goes through the exact encoder, so the structured content holds the
    text's own value, a balance the number `0.00`, never the encoder's internal mark."""
    from moolakata import exactjson

    new_account(jane, name="Everyday checking", type="checking")
    r = rpc(agent, token(jane), "tools/call", {"name": "list_accounts", "arguments": {}})
    assert b"\\u0000" not in r.content
    out = exactjson.loads(r.content)["result"]
    assert out["structuredContent"]["result"] == exactjson.loads(out["content"][0]["text"])


def test_a_call_without_arguments_takes_none(jane, agent):
    """MCP: a tools/call's `arguments` may be left out; the tool then runs with none."""
    secret = token(jane)
    new_account(jane, name="Everyday checking", type="checking")
    r = rpc(agent, secret, "tools/call", {"name": "list_accounts"})
    assert r.status_code == 200, r.text
    out = r.json()["result"]
    assert not out["isError"], out
    assert [x["name"] for x in out["structuredContent"]["result"]] == ["Everyday checking"]


def test_a_call_missing_several_arguments_is_told_each_it_needs(jane, agent, monkeypatch):
    """S10.9.5: the tool's error names every argument it needs that the call left out, in its
    order, as it names those it takes. No tool needs two today, so one is added here."""
    two = mcp.Tool("needs_two", "A tool needing two arguments.", {"a": {"type": "string"},
                   "b": {"type": "string"}}, ["a", "b"], mcp._list_accounts)  # fmt: skip
    monkeypatch.setitem(mcp.TOOLS, "needs_two", two)
    out = call(agent, token(jane), "needs_two")
    assert out == {"content": [{"type": "text", "text": "needs_two needs a, b."}], "isError": True}


def test_each_call_is_recorded_in_activity_as_the_users_own_via_the_token(server, jane, agent):
    """S10.9.4, S10.8, S10.1.10.2: each call is recorded in Activity under the token's name,
    done by the token's user and theirs (the entry's owner), via the token by name: no
    service user, and never System."""
    import json

    from sqlalchemy import select

    from moolakata.store.entities.core import Activity

    me = jane.get("/ui/api/session").json()["user"]["id"]
    call(agent, token(jane), "list_accounts")
    (item,) = [e for e in jane.get("/ui/api/activity").json()["items"] if e["kind"] == "mcp.called"]
    assert {k: item[k] for k in ("actorId", "actorName", "system", "via", "text")} == {
        "actorId": me,
        "actorName": "Jane",
        "system": False,
        "via": "access token Claude",
        "text": "Jane's access token Claude read list accounts",
    }
    with server.db.tx(unscoped="test") as s:
        (a,) = s.scalars(select(Activity).where(Activity.kind == "mcp.called")).all()
        assert (a.actorId, a.ownerId, a.via, json.loads(a.detail)) == (
            me,
            me,
            "access token Claude",
            {"name": "Claude", "tool": "list_accounts"},
        )
