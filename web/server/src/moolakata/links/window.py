"""The linked window's reads, as a copy's worker serves them (requirements S11.10.1, S12.10.3):
what a household shares with the person viewing, drawn from its copy by the release that wrote
it, and the pages that draw it, that release's own. The server in front checks who may see the
copy and that it is unlocked, and names the person (`MK-Viewer`); this app sees only the copies
its worker opened, never the main database.

The copy's own files (receipts and documents) are served here too, from the blobs the server
staged, opened with the copy's private key, which the server handed this worker at the unlock
(S11.9.3.1)."""

import json
import re
from pathlib import Path

from fastapi import FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select

from .. import exactjson
from .. import pages as pages_rules
from ..store.sortings import ordered

VIEWER = "mk-viewer"
# The items the server in front's own records name the person for (`LinkedItem`), which bound
# what the copy shows them: who sees what is the main database's, never the copy's (S11.9.7).
ITEMS = "mk-items"


def _engine(request: Request, link_id: str):
    """The open copy, for reads: they never take its write lock, so a read waits on no apply
    under way (S11.9.5.3)."""
    engine = request.app.state.copies.get(link_id)
    return engine.execution_options(mk_mode="read") if engine is not None else None


def _locked() -> JSONResponse:
    return JSONResponse(
        {"code": "copy-locked", "detail": "This household's copy is locked."}, status_code=423
    )


def _mine_items(conn, user_id: str, request: Request | None = None) -> set[str]:
    """The items the copy shares with this person, of those the server in front names them
    for, when it names them (`ITEMS`)."""
    from . import copydb

    mine = {
        r.id
        for r in conn.execute(
            ordered(select(copydb.Item.c.id, copydb.Item.c.viewers), "default", model=copydb.Item)
        )
        if user_id in json.loads(r.viewers)
    }
    allowed = _allowed(request)
    return mine if allowed is None else mine & allowed


def _allowed(request: Request | None) -> set[str] | None:
    """The items the server in front names the person for; None when it names none (a test
    of this app alone), and none at all when what it sent doesn't read."""
    raw = request.headers.get(ITEMS) if request is not None else None
    if raw is None:
        return None
    try:
        got = json.loads(raw)
    except ValueError:
        return set()
    return {x for x in got if isinstance(x, str)} if isinstance(got, list) else set()


# A shared budget's screens, worked out in the worker from its rows and the monthly totals its
# source sent, with the same code the source's own screens use (S7.3.10, S11.3.1.2).
_BUDGET = re.compile(r"^/budgets/([^/?]+)/(month|trends|cash-flow|recurring)(?:\?(.*))?$")


def _budget_doc(conn, viewer: str, budget_id: str, screen: str, query: str | None) -> str | None:
    """One of a shared budget's screens for this person, as JSON; None while it hasn't
    arrived or isn't shared with them."""
    from urllib.parse import parse_qs

    from .. import clock
    from ..budgets import cash_flow_of, figures, trends_of
    from ..budgets.totals import Copy, listed_transactions
    from ..ui import budgets as ui
    from . import copydb
    from .serve import _document

    item = conn.execute(
        select(copydb.Item).where(copydb.Item.c.id == budget_id, copydb.Item.c.kind == "budget")
    ).first()
    if item is None or viewer not in json.loads(item.viewers):
        return None
    T = copydb.Totals
    totals = {
        r.key: exactjson.loads(r.figures)
        for r in conn.execute(
            ordered(
                select(T).where(T.c.itemId == budget_id, T.c.viewer == viewer),
                "default",
                model=T,
            )
        )
    }
    if screen == "recurring":
        got = totals.get("recurring")
        return None if got is None else exactjson.dumps(got, separators=(",", ":"))
    rows: dict[str, list[dict]] = {}
    for r in conn.execute(
        ordered(
            select(copydb.Row).where(copydb.Row.c.itemId == budget_id), "default", model=copydb.Row
        )
    ):
        rows.setdefault(r.tbl, []).append(exactjson.loads(r.body))
    if not rows.get("Budget") or "plan" not in totals:
        return None
    # The accounts shared with them here, whose transactions they see, and those the budget is
    # built from, named (S10.3.4); any other is *an account not shared*.
    seen = {
        it.id: it.name
        for it in conn.execute(select(copydb.Item).where(copydb.Item.c.kind == "account"))
        if viewer in json.loads(it.viewers)
    }
    # What is listed to sort in an account shared with them, read from that account's own
    # transactions as the copy holds them (S11.3).
    wanted = sorted(listed_transactions(totals))
    R = copydb.Row
    transactions = (
        {
            r.key: exactjson.loads(r.body)
            for r in conn.execute(
                select(R.c.key, R.c.body).where(
                    R.c.tbl == "Transaction",
                    R.c.key.in_(wanted),
                    R.c.itemId.in_(sorted(seen)),
                )
            )
        }
        if wanted
        else {}
    )
    basis = Copy.of(rows, totals, transactions)
    names = basis.accounts | seen
    q = {k: v[-1] for k, v in parse_qs(query or "").items()}
    today = clock.today()
    month = ui._month(q.get("month"))
    if screen == "month":
        m = figures(basis, month, today)
        readable = {r.projectionId for r in m.rows if r.projection}
        moves = ui.moves_out(
            [mv for mv in basis.moves if mv.month == m.month], basis.tree, basis.users, names
        )
        out = ui.month_out(m, names, set(seen), readable, moves, basis.budget.version)
    elif screen == "trends":
        # As many months as the source's own Trends takes (S7.4).
        months = max(3, min(36, int(q["months"]))) if (q.get("months") or "").isdigit() else 12
        found = trends_of(basis, month, q.get("category"), months)
        out = [ui.TrendPoint(month=x, planned=p, actual=a) for x, p, a in found]
    else:
        f = cash_flow_of(basis, month)
        out = ui.CashFlow(
            month=month,
            sources=[ui.Flow(name=n, amount=a) for n, a in f["sources"]],
            uses=[ui.Flow(name=n, amount=a) for n, a in f["uses"]],
            income=f["income"],
            spending=f["spending"],
        )
    return exactjson.dumps(_document(out), separators=(",", ":"))


def app(pages: dict | None = None) -> FastAPI:
    """The window's routes; `app.state.copies` holds each opened copy's engine, by link.
    `pages` names this release's pages, which draw the window (S11.10.1): their folder and
    the release."""
    api = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    api.state.copies = {}
    api.state.files = {}  # by link: how to open one of its staged files
    pages = pages or {}
    ui = Path(str(pages["ui"])).resolve() if pages.get("ui") else None
    api.state.ui = ui
    version = str(pages.get("version") or "")

    def _missing(code: str = "not-found", detail: str = "Not found") -> JSONResponse:
        return JSONResponse({"code": code, "detail": detail}, status_code=404)

    @api.get("/ui/linked/{link_id}/v/{release}/{rel:path}")
    def file(link_id: str, release: str, rel: str):
        """One of this release's files, by its own rules (S17.3.5): under a path of its own
        release, kept a year as its files are."""
        if release != version:
            # A page of the release its source ran before: the window reloads it.
            return _missing(
                "old-version", "This page is not from the household's current release: reload it."
            )
        target = pages_rules.served(ui, rel) if ui is not None else None
        if target is None:
            return _missing()
        return Response(
            target.read_bytes(),
            media_type=pages_rules.TYPES[target.suffix],
            headers={"Cache-Control": pages_rules.cache(version, False)},
        )

    @api.get("/ui/linked/{link_id}")
    @api.get("/ui/linked/{link_id}/{rest:path}")
    def page(
        link_id: str,
        base: str = Header(alias="mk-base"),
        nonce: str = Header(alias="mk-nonce"),
    ):
        """The window's page: this release's index.html, its files where the server in front
        serves them (`base`), its import map under the nonce the server's policy allows."""
        if ui is None or not (ui / "index.html").is_file():
            return _missing()
        html = pages_rules.fill(
            (ui / "index.html").read_text(),
            version=version,
            base=base,
            nonce=nonce,
            dev=False,
            shots=pages_rules.has_shots(ui),
        )
        return Response(html, media_type="text/html; charset=utf-8")

    @api.get("/ui/api/linked/{link_id}/items")
    def items(link_id: str, request: Request, viewer: str = Header(alias=VIEWER)):
        """What this household shares with you, each with its row (S12.10.3.4)."""
        from . import copydb

        engine = _engine(request, link_id)
        if engine is None:
            return _locked()
        out = []
        with engine.connect() as conn:
            rows = {
                r.itemId: exactjson.loads(r.body)
                for r in conn.execute(
                    ordered(
                        select(copydb.Doc).where(
                            copydb.Doc.c.path == "", copydb.Doc.c.viewer == viewer
                        ),
                        "default",
                        model=copydb.Doc,
                    )
                )
            }
            mine = _mine_items(conn, viewer, request)
            for it in conn.execute(ordered(select(copydb.Item), "default", model=copydb.Item)):
                if it.id not in mine:
                    continue
                out.append(
                    {
                        "id": it.id,
                        "kind": it.kind,
                        "name": it.name,
                        "ownerName": it.ownerName,
                        "asOf": it.asOf,
                        "row": rows.get(it.id),
                    }
                )
        return Response(exactjson.dumps(out), media_type="application/json")

    @api.get("/ui/api/linked/{link_id}/doc")
    def doc(link_id: str, path: str, request: Request, viewer: str = Header(alias=VIEWER)):
        """One document of an item shared with you, as its source answered it for you."""
        from . import copydb

        engine = _engine(request, link_id)
        if engine is None:
            return _locked()
        with engine.connect() as conn:
            mine = _mine_items(conn, viewer, request)
            screen = _BUDGET.match(path)
            if screen:
                body = _budget_doc(conn, viewer, *screen.groups())
                owner = screen.group(1)
            else:
                got = conn.execute(
                    select(copydb.Doc.c.body, copydb.Doc.c.itemId).where(
                        copydb.Doc.c.path == path, copydb.Doc.c.viewer == viewer
                    )
                ).first()
                body, owner = (got.body, got.itemId) if got is not None else (None, None)
        if body is None or owner not in mine:
            return JSONResponse(
                {
                    "code": "not-shared",
                    "detail": "That is not shared with you, or has not arrived yet.",
                },
                status_code=404,
            )
        # Kept as its source wrote it, exact numbers and all (S13.8.2).
        return Response(content=body, media_type="application/json")

    @api.get("/ui/api/linked/{link_id}/files")
    def files(link_id: str, request: Request, viewer: str = Header(alias=VIEWER)):
        """The receipts that crossed with items shared with you (S11.5.1)."""
        from . import copydb

        engine = _engine(request, link_id)
        if engine is None:
            return _locked()
        with engine.connect() as conn:
            mine = _mine_items(conn, viewer, request)
            out = [
                _file(r)
                for r in conn.execute(ordered(select(copydb.File), "default", model=copydb.File))
                if r.itemId in mine
            ]
        return Response(exactjson.dumps(out), media_type="application/json")

    @api.get("/ui/api/linked/{link_id}/files/{file_id}")
    def file_bytes(
        link_id: str, file_id: str, request: Request, viewer: str = Header(alias=VIEWER)
    ):
        """One of the copy's files, for a person its item names: streamed from its staged blob
        through decryption, its type found from its bytes when it was placed and again now, and
        its hash, signed at its source, checked before its last piece goes (S11.9.6.4,
        S11.9.6.5). The server in front adds its own rules for files on the way out."""
        from . import copydb, sealed

        engine = _engine(request, link_id)
        if engine is None:
            return _locked()
        with engine.connect() as conn:
            r = conn.execute(select(copydb.File).where(copydb.File.c.id == file_id)).first()
            if r is None or r.itemId not in _mine_items(conn, viewer, request):
                return _missing("not-shared", "That file is not shared with you.")
        if not r.fileName:
            return _missing(
                "not-arrived",
                "This file has not arrived yet: it is asked for again at the next exchange.",
            )
        opener = request.app.state.files.get(link_id)
        chunks = opener(r.fileName, r.id) if opener is not None else None
        if chunks is None:
            return _missing("not-arrived", "This file has not arrived yet.")
        try:
            first = next(chunks, b"")
        except OSError, sealed.SealError:
            return JSONResponse(
                {"code": "file-unreadable", "detail": "This file cannot be opened."},
                status_code=500,
            )
        return _served(r, first, chunks)

    return api


def _served(r, first: bytes, chunks):
    """A file's answer: shown inline under its own name when its bytes are a type a receipt
    may be and the one found when it was placed (S9.4), an iPhone photo as JPEG."""
    import hashlib
    from urllib.parse import quote

    from fastapi.responses import StreamingResponse

    from .. import receipts
    from . import sealed

    kind = receipts.sniff(first[:16])
    if kind is None or kind != r.contentType:
        _close(chunks)
        return JSONResponse(
            {"code": "file-type", "detail": "That file is not of a type that can be shown."},
            status_code=415,
        )
    meta = json.loads(r.meta or "{}")
    name = meta.get("fileName") if isinstance(meta, dict) else None
    shown = name if isinstance(name, str) and name.strip() else "file"
    headers = {
        "Content-Disposition": "inline; filename*=UTF-8''" + quote(shown),
        "Cache-Control": "private, no-store",
    }
    h = hashlib.sha256(first)

    def checked():
        # Each piece goes once the next is read, so the last goes only after the hash checks:
        # a file that is not the one its source sent ends the answer cut off (S11.9.6.5).
        held = first
        try:
            for chunk in chunks:
                h.update(chunk)
                yield held
                held = chunk
        finally:
            _close(chunks)
        if h.hexdigest() != r.sha256:
            raise sealed.SealError("the file is not the one its source sent")
        yield held

    if kind == "image/heic":
        try:
            jpeg = receipts.as_jpeg(b"".join(checked()))
        except Exception:
            return JSONResponse(
                {"code": "file-type", "detail": "That photo cannot be shown."}, status_code=415
            )
        return Response(jpeg, media_type="image/jpeg", headers=headers)

    async def pieces():
        # Read in the worker's own loop, a piece a job: no thread is left waiting between the
        # server's asks for the next piece.
        for piece in checked():
            yield piece

    return StreamingResponse(pieces(), media_type=kind, headers=headers)


def _close(chunks) -> None:
    close = getattr(chunks, "close", None)
    if close is not None:
        close()


def _file(r) -> dict:
    """A receipt's row, as the window lists it (S11.5.1)."""
    return {
        "id": r.id,
        "itemId": r.itemId,
        "contentType": r.contentType,
        "length": r.length,
        "thumbnail": r.thumbnail,
        "meta": json.loads(r.meta or "{}"),
        # False while its file hasn't arrived: asked for again at each exchange.
        "arrived": bool(r.fileName),
    }
