"""The MCP endpoint (requirements S10.9): `/mcp`, the Model Context Protocol over Streamable
HTTP, for an AI assistant holding one of a user's access tokens.

1. **Read only.** Every tool reads, through the user's shares at the moment of the call, with
   the same code the screens use. A token caller is never an admin, so nothing reaches
   Settings or other users' data; secrets are never in what the screens read either.
2. **A chosen-items token** reads only its accounts and portfolios: lists are filtered to them,
   and the tools about the whole household (budgets, gifts, giving, taxes) refuse it.
3. **Each call** is limited to 60 a minute per token, notes the token's last use, and is
   recorded in Activity under the token's name.
4. JSON-RPC 2.0 over POST, answered as JSON; there is no server-sent stream, so GET is refused.
   A request with an Origin header from elsewhere (a web page) is refused, as the protocol asks.
"""

import datetime as dt
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace

from fastapi import APIRouter, Request
from fastapi.responses import Response

from . import activity, clock, exactjson, ratelimit, tokens
from .errors import Problem
from .store.entities.users import AccessToken

router = APIRouter(tags=["mcp"], include_in_schema=False)  # not part of the UI's contract
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
LIMIT = ratelimit.Window(60, 60)
INSTRUCTIONS = (
    "This server holds a household's finances: accounts, holdings, transactions, portfolios, "
    "budgets, gifts, giving and taxes. Every tool reads; nothing can be changed here. Amounts "
    "are US dollars, as exact JSON numbers; dates are ISO 8601 (2026-10-14)."
)


@dataclass
class Tool:
    name: str
    description: str
    params: dict  # JSON Schema properties
    required: list[str]
    run: Callable
    whole: bool = False  # about the whole household: refused to a chosen-items token


@dataclass
class Who:
    token: AccessToken
    caller: object  # ui.deps.Caller
    chosen: dict[str, set[str]] | None  # None: everything the user can see


TOOLS: dict[str, Tool] = {}


# Run only at import, building TOOLS, so a mutation can't change it in force; what it builds is
# tested (test_mcp.py, its test of the tools, their arguments and the whole household's).
# pragma: no mutate start
def tool(name: str, description: str, params: dict | None = None, required=(), whole=False):
    def add(fn):
        TOOLS[name] = Tool(name, description, params or {}, list(required), fn, whole)
        return fn

    return add
    # pragma: no mutate end


def _req(srv):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(server=srv)))


def _dump(x):
    if isinstance(x, list):
        return [_dump(i) for i in x]
    if isinstance(x, dict):
        return {k: _dump(v) for k, v in x.items()}
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


def _account_ok(w: Who, account_id: str) -> None:
    if w.chosen is not None and account_id not in w.chosen["account"]:
        raise Problem(404, "not-found", "This token does not read that account.")


def _portfolio_ok(w: Who, portfolio_id: str) -> None:
    if w.chosen is not None and portfolio_id not in w.chosen["portfolio"]:
        raise Problem(404, "not-found", "This token does not read that portfolio.")


def _accounts_of(w: Who, rows: list[dict]) -> list[dict]:
    if w.chosen is None:
        return rows
    return [r for r in rows if r.get("id", r.get("accountId")) in w.chosen["account"]]


# ---------- the tools


@tool("list_accounts", "Every account the token reads: its type, balance and 30-day change.")
def _list_accounts(srv, w, args):
    from .ui import accounts

    rows = _dump(accounts.list_accounts(_req(srv), w.caller))
    return _accounts_of(w, rows)


@tool(
    "get_account_holdings",
    "What an investing account holds: each instrument's quantity, value, cost and gain.",
    {"account_id": {"type": "string"}},
    ["account_id"],
)
def _holdings(srv, w, args):
    from .ui import accounts

    _account_ok(w, args["account_id"])
    return _dump(accounts.account_holdings(args["account_id"], _req(srv), w.caller))


def _dates(start: str | None, end: str | None) -> str | None:
    """From and to as the list's date filter (S13.8.5.3); each a day, or refused."""
    bounds = {"$gte": _date(start), "$lte": _date(end)}
    kept = {k: v.isoformat() for k, v in bounds.items() if v is not None}
    return json.dumps({"date": kept}) if kept else None


@tool(
    "list_transactions",
    "Transactions, newest first, in one account or all of them, between two dates, optionally "
    "matching a payee. At most 500.",
    {
        "account_id": {"type": "string"},
        "from": {"type": "string", "format": "date"},
        "to": {"type": "string", "format": "date"},
        "payee": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 500},
    },
)
def _transactions(srv, w, args):
    from .ui import transactions
    from .ui.conventions import Paging

    if args.get("account_id"):
        _account_ok(w, args["account_id"])
        wanted = [args["account_id"]]
    elif w.chosen is not None:
        wanted = sorted(w.chosen["account"]) or ["-"]
    else:
        wanted = []
    page = transactions.list_transactions(
        _req(srv),
        w.caller,
        Paging(offset=0, limit=int(args.get("limit") or 100)),
        f=transactions.TxnFilters(
            account=wanted,
            payee=args.get("payee"),
            filter=_dates(args.get("from"), args.get("to")),
        ),
        sort="-date",
    )
    return _dump(page)["items"]


@tool(
    "list_positions",
    "Open and closed positions across investing accounts, with realized and unrealized gains.",
    {"kind": {"type": "string", "enum": ["all", "stocks", "options", "crypto"]}},
)
def _positions(srv, w, args):
    from .ui import positions

    v = _dump(positions.list_positions(_req(srv), args.get("kind") or "all", c=w.caller))
    if w.chosen is not None:
        v["open"] = _accounts_of(w, v["open"])
        v["closed"] = _accounts_of(w, v["closed"])
        v.pop("summary", None)
    return v


@tool("list_portfolios", "The portfolios the token reads: each one's accounts and value.")
def _portfolios(srv, w, args):
    from .ui import portfolios

    rows = _dump(portfolios.list_portfolios(_req(srv), w.caller))
    if w.chosen is not None:
        rows = [r for r in rows if r.get("id") in w.chosen["portfolio"]]
    return rows


@tool(
    "get_portfolio",
    "One portfolio: its value, holdings added up by instrument, and returns by period.",
    {"portfolio_id": {"type": "string"}},
    ["portfolio_id"],
)
def _portfolio(srv, w, args):
    from .ui import portfolios

    pid = args["portfolio_id"]
    _portfolio_ok(w, pid)
    return {
        "portfolio": _dump(portfolios.get_portfolio(pid, _req(srv), w.caller)),
        "holdings": _dump(portfolios.portfolio_holdings(pid, _req(srv), w.caller)),
        "returns": _dump(portfolios.portfolio_returns(pid, _req(srv), w.caller)),
    }


@tool("list_budgets", "The budgets the user can see.", whole=True)
def _budgets(srv, w, args):
    from .ui import budgets

    return _dump(budgets.list_budgets(_req(srv), w.caller))


@tool(
    "get_budget_month",
    "One budget's month: planned and spent by category, income, and what was not planned.",
    {"budget_id": {"type": "string"}, "month": {"type": "string", "pattern": "^\\d{4}-\\d{2}$"}},
    ["budget_id"],
    whole=True,
)
def _budget_month(srv, w, args):
    from .ui import budgets

    return _dump(budgets.budget_month(args["budget_id"], _req(srv), w.caller, args.get("month")))


@tool("list_upcoming_gifts", "The occasions of the gift plans one gives in, coming up.", whole=True)
def _gifts(srv, w, args):
    from .ui import gifts

    return _dump(gifts.list_upcoming(_req(srv), w.caller))


@tool(
    "get_giving",
    "A year's giving: donations by organization, the giving plan and what is left of it. "
    "The user's own plan, or with `plan` the id of one shared with them for that year "
    "(listed under `shared`); one they cannot read is refused.",
    {"year": {"type": "integer", "minimum": 1900, "maximum": 2200}, "plan": {"type": "string"}},
    whole=True,
)
def _giving(srv, w, args):
    from .ui import giving

    # The Giving screen's choice of plan, refused as its route refuses it (S7.9.1).
    return _dump(giving.get_giving(_req(srv), args.get("year"), args.get("plan"), c=w.caller))


@tool("list_tax_books", "The tax books the user can see: one a tax year.", whole=True)
def _books(srv, w, args):
    from .ui import taxes

    return _dump(taxes.list_books(_req(srv), w.caller))


@tool(
    "get_tax_panels",
    "A tax book's panels: gains (Form 8949, Schedule D), income, retirement, deductions, giving, "
    "education, gifts, loans and property, and what is missing.",
    {"book_id": {"type": "string"}},
    ["book_id"],
    whole=True,
)
def _panels(srv, w, args):
    from .ui import taxpanels

    return _dump(taxpanels.get_panels(args["book_id"], _req(srv), w.caller))


def _date(v):
    if not v:
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        raise Problem(422, "date-invalid", f"{v!r} is not a date such as 2026-10-14.") from None


# ---------- the protocol


def _who(srv, request: Request) -> Who:
    from .ui.deps import Caller

    auth = request.headers.get("authorization", "")
    raw = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    with srv.db.read(unscoped="mcp: who") as s:
        found = tokens.find(s, raw) if raw else None
    if found is None:
        raise Problem(
            401,
            "token-refused",
            "An access token is required, as a bearer token: make one in Profile › Access tokens.",
            headers={"WWW-Authenticate": 'Bearer realm="MoolaKata MCP"'},
        )
    t, user = found
    LIMIT.check(t.id, "calls")
    return Who(t, Caller(user, None, False), None if t.scope == "all" else tokens.chosen(t))


def _result(id_, result) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _error(id_, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _tools_list() -> dict:
    return {
        "tools": [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": {
                    "type": "object",
                    "properties": t.params,
                    "required": t.required,
                    "additionalProperties": False,
                },
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
            }
            for t in TOOLS.values()
        ]
    }


def _call(srv, w: Who, params: dict) -> dict:
    """A tool's answer; `params` has been checked by `_params_wrong`."""
    name = params["name"]
    args = params.get("arguments", {})
    t = TOOLS[name]
    if set(args) - set(t.params):
        return _tool_error(f"{name} takes {', '.join(t.params) or 'nothing'}.")
    if missing := [r for r in t.required if not args.get(r)]:
        return _tool_error(f"{name} needs {', '.join(missing)}.")
    if wrong := _invalid(t, args):
        return _tool_error(wrong)
    if t.whole and w.chosen is not None:
        return _tool_error("This token reads only its chosen accounts and portfolios.")
    with srv.db.tx(unscoped="mcp: call") as s:
        tok = s.get(AccessToken, w.token.id)
        tok.lastUsedAt = clock.now()
        activity.record(
            s,
            "mcp.called",
            actor=w.caller.id,
            owner=w.caller.id,
            via=f"access token {w.token.name}",
            detail={"name": w.token.name, "tool": name},
        )
    try:
        out = t.run(srv, w, args)
    except Problem as e:
        return _tool_error(e.detail)
    return {
        "content": [{"type": "text", "text": exactjson.dumps(out)}],
        "structuredContent": {"result": out},
        "isError": False,
    }


def _params_wrong(method: str, params) -> str | None:
    """Why a request's params aren't of their JSON-RPC type, or None: an object, and for a
    tools/call a known tool's name and an object of arguments (S10.9.6)."""
    if not isinstance(params, dict):
        return "params is an object."
    if method != "tools/call":
        return None
    name = params.get("name")
    if not isinstance(name, str) or name not in TOOLS:
        return f"No tool {name!r}."
    if not isinstance(params.get("arguments", {}), dict):
        return "arguments is an object."
    return None


def _invalid(t: Tool, args: dict) -> str | None:
    """What is wrong with a call's arguments against its tool's schema, or None (S10.9.5)."""
    for key, value in args.items():
        schema = t.params[key]
        if schema["type"] == "integer":
            low, high = schema.get("minimum"), schema.get("maximum")
            if isinstance(value, bool) or not isinstance(value, int):
                return f"{key} is a whole number."
            if (low is not None and value < low) or (high is not None and value > high):
                return f"{key} is from {low} to {high}."
        elif not isinstance(value, str) or len(value) > 200:
            return f"{key} is a string of at most 200 characters."
        elif "enum" in schema and value not in schema["enum"]:
            return f"{key} is one of {', '.join(schema['enum'])}."
        elif "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            return f"{key} does not have the form {schema['pattern']}."
        elif schema.get("format") == "date":
            try:
                dt.date.fromisoformat(value)
            except ValueError:
                return f"{key} is a date such as 2026-10-14."
    return None


def _tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        return True
    return origin == f"{request.url.scheme}://{request.headers.get('host', '')}"


def _answer(body: dict, status_code: int = 200) -> Response:
    """A JSON-RPC answer through the exact encoder (S13.8.2), the structured content too: an
    amount is the number `0.00`, never the encoder's mark."""
    text = exactjson.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return Response(text, status_code=status_code, media_type="application/json")


@router.post("/mcp")
async def mcp_post(request: Request):
    srv = request.app.state.server
    if not _origin_ok(request):
        raise Problem(403, "origin-refused", "MCP calls do not come from web pages.")
    w = _who(srv, request)
    try:
        msg = exactjson.loads(await request.body())
    except ValueError:
        return _answer(_error(None, -32700, "Not JSON."), status_code=400)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _answer(_error(None, -32600, "One JSON-RPC 2.0 request."), status_code=400)
    method, id_, params = msg["method"], msg.get("id"), msg.get("params", {})
    if id_ is None:  # a notification, or a response: nothing to answer
        return Response(status_code=202)
    if wrong := _params_wrong(method, params):
        return _answer(_error(id_, -32602, wrong))
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _answer(
            _result(
                id_,
                {
                    "protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "MoolaKata", "version": srv.version},
                    "instructions": INSTRUCTIONS,
                },
            )
        )
    if method == "ping":
        return _answer(_result(id_, {}))
    if method == "tools/list":
        return _answer(_result(id_, _tools_list()))
    if method == "tools/call":
        from starlette.concurrency import run_in_threadpool

        out = await run_in_threadpool(_call, srv, w, params)
        return _answer(_result(id_, out))
    return _answer(_error(id_, -32601, f"This MCP server does not do {method!r}."))


@router.get("/mcp")
@router.delete("/mcp")
def mcp_other():
    return Response(status_code=405, headers={"Allow": "POST"})
