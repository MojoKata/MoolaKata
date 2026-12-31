"""The import routes' edges (requirements S1.3, S1.3.3, S1.9.3): each refusal at its field or
status with its code and words, uploads held and let go, a reader that fails, a statement with
no lines, a brokerage photo, a row left out that is gone or changed meanwhile, and an import's
run: its job, what the reader's worker is asked and the mapping it reads a CSV with."""

import datetime as dt
from pathlib import Path

import pytest
from conftest import make_user, sign_in
from test_accounts import new_account, upload, wait_job
from test_brokerage import SCHWAB
from test_reading import text_pdf
from test_statements import COMBINED, UMB, _body, _import

from moolakata import clock, settings
from moolakata.ids import SYSTEM
from moolakata.ui import imports

FIX = Path(__file__).parent / "fixtures"
CSV = b"Date,Description,Amount\n2026-09-01,Pay,100.00\n2026-09-02,Shop,-10.00\n"


@pytest.fixture
def jane(server):
    make_user(server, "jane")
    return sign_in(server, "jane")


def _refused(r) -> tuple:
    body = r.json()
    if body.get("errors"):
        e = body["errors"][0]
        return r.status_code, e["field"], e["code"], e["message"]
    return r.status_code, None, body["code"], body["detail"]


def _held(c, account_id: str, data: bytes = CSV, name: str = "export.csv") -> str:
    """A CSV held for its mapping: its upload's id."""
    result = upload(c, account_id, name, data)["result"]
    assert result["needsMapping"], result
    return result["uploadId"]


# ---------- what an upload is refused for ----------


def test_an_upload_too_large_empty_or_not_a_statement_is_refused(server, jane):
    """S13.7.6, S16.8: past Settings › Imports' size, at its status; empty, at the file; to keep,
    anything but a PDF or a photo, by its content."""
    a = new_account(jane)
    with server.db.tx(unscoped="test") as s:
        settings.put(s, "importMaxMb", 1, SYSTEM)
    big = b"x" * (1024 * 1024 + 1)
    for path in (
        f"/ui/api/accounts/{a['id']}/imports",
        f"/ui/api/accounts/{a['id']}/statements/keep",
    ):
        r = jane.post(path, files={"file": ("big.csv", big)})
        assert _refused(r) == (413, None, "too-large", "Too large: files must be at most 1 MB.")
        r = jane.post(path, files={"file": ("empty.csv", b"")})
        assert _refused(r) == (
            422,
            "file",
            "file-empty",
            "Empty file: choose one with something in it.",
        )
    r = jane.post(f"/ui/api/accounts/{a['id']}/statements/keep", files={"file": ("a.csv", CSV)})
    assert _refused(r) == (
        415,
        None,
        "statement-type-unsupported",
        "Must be a statement: a PDF or a photo of one.",
    )


def test_a_job_that_isnt_yours_or_isnt_there_is_not_found(server, jane):
    make_user(server, "john")
    john = sign_in(server, "john")
    a = new_account(jane)
    r = jane.post(f"/ui/api/accounts/{a['id']}/imports", files={"file": ("e.csv", CSV)})
    job = r.json()
    assert john.get(f"/ui/api/jobs/{job['id']}").status_code == 404
    assert jane.get("/ui/api/jobs/Job_nothing").status_code == 404
    wait_job(jane, job)


# ---------- uploads held for the person to check ----------


def test_an_upload_held_is_let_go_once_it_expires(server, jane):
    """S1.3.2: an upload waits 30 minutes for its mapping; one past that is gone, and the next
    upload sweeps it."""
    a = new_account(jane, institution="Credit Union")
    first = _held(jane, a["id"])
    clock.fix(clock.now() + dt.timedelta(minutes=imports.HELD_MINUTES + 1))
    try:
        _held(jane, a["id"], name="export2.csv")
        assert first not in imports._held, "swept by the next upload"
        r = jane.post(f"/ui/api/imports/{first}/mapping", json={"mapping": {}})
        assert _refused(r)[2] == "upload-gone"
    finally:
        clock.fix(None)


def test_the_oldest_upload_gives_way_past_what_may_be_held_at_once(server, jane):
    """S13.7.5: uploads held for one person stay within what may be in flight; the oldest is let
    go first."""
    from moolakata.middleware import IN_FLIGHT

    class Large(bytes):
        """As large as may be in flight, without the memory."""

        def __len__(self) -> int:
            return IN_FLIGHT

    a = new_account(jane, institution="Credit Union")
    first = _held(jane, a["id"])
    imports._held[first].data = Large()
    second = _held(jane, a["id"], name="export2.csv")
    assert first not in imports._held and second in imports._held


def test_a_persons_oldest_uploads_give_way_until_what_they_hold_fits(monkeypatch):
    """S13.7.6: a new upload lets go of its person's oldest held ones, one at a time, only
    until all they hold is within what may be in flight; exactly that much stays, and someone
    else's are never let go."""
    from moolakata import middleware

    monkeypatch.setattr(imports, "_held", {})
    monkeypatch.setattr(middleware, "IN_FLIGHT", 10)
    start = dt.datetime(2026, 9, 1, 12, 0, tzinfo=dt.UTC)

    def hold(size: int, seconds: int, user: str = "Usr_jane") -> str:
        monkeypatch.setattr(clock, "_fixed", start + dt.timedelta(seconds=seconds))
        return imports._hold(b"x" * size, "Acct_a", user, "export.csv")

    def janes() -> set:
        return {k for k, h in imports._held.items() if h.userId == "Usr_jane"}

    other = hold(9, 0, user="Usr_john")
    a = hold(4, 1)
    b = hold(6, 2)
    assert janes() == {a, b}, "exactly what may be in flight stays"
    c = hold(4, 3)
    assert janes() == {b, c}, "the oldest goes, and only it"
    d = hold(7, 4)
    assert janes() == {d}, "both older ones go when one is not enough"
    assert other in imports._held


def test_an_upload_is_swept_from_the_instant_it_expires(monkeypatch):
    """S1.3.2: an upload waits 30 minutes. An expiry counts from its instant on, so the next
    upload sweeps one whose time has come, as the routes refuse it (`_held_for`,
    `apply_mapping`), and keeps one still a moment short of it."""
    monkeypatch.setattr(imports, "_held", {})
    start = dt.datetime(2026, 9, 1, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", start)
    first = imports._hold(b"x", "Acct_a", "Usr_jane", "export.csv")
    until = start + dt.timedelta(minutes=imports.HELD_MINUTES)
    assert imports._held[first].until == until
    monkeypatch.setattr(clock, "_fixed", until - dt.timedelta(microseconds=1))
    imports._hold(b"x", "Acct_a", "Usr_jane", "export2.csv")
    assert first in imports._held
    monkeypatch.setattr(clock, "_fixed", until)
    imports._hold(b"x", "Acct_a", "Usr_jane", "export3.csv")
    assert first not in imports._held


def test_an_upload_is_gone_to_its_routes_from_the_instant_it_expires(monkeypatch):
    """S1.3.2: an upload waits 30 minutes for its check. An expiry counts from its instant on:
    a moment short of it the upload is still its person's, from it on it is gone, as it is to
    anyone else at any time."""
    from types import SimpleNamespace

    from moolakata.errors import Problem

    monkeypatch.setattr(imports, "_held", {})
    start = dt.datetime(2026, 9, 1, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(clock, "_fixed", start)
    key = imports._hold(b"x", "Acct_a", "Usr_jane", "export.csv")
    jane, john = SimpleNamespace(id="Usr_jane"), SimpleNamespace(id="Usr_john")
    until = start + dt.timedelta(minutes=imports.HELD_MINUTES)
    monkeypatch.setattr(clock, "_fixed", until - dt.timedelta(microseconds=1))
    assert imports._held_for(key, jane) is imports._held[key]
    with pytest.raises(Problem):
        imports._held_for(key, john)
    monkeypatch.setattr(clock, "_fixed", until)
    with pytest.raises(Problem):
        imports._held_for(key, jane)


GONE = (404, None, "upload-gone", "That upload has expired: choose the file again.")


def test_another_persons_upload_is_gone_to_you(server, jane):
    """S1.3.3: what someone else uploaded is never reached by its id: to them it is gone, in the
    words of an upload that has expired, at every route that takes it."""
    make_user(server, "john")
    john = sign_in(server, "john")
    a = new_account(jane, institution="UMB Bank", keptBy=["file"])
    found = _import(jane, a["id"], text_pdf(UMB.splitlines()), keep=True)["result"]
    for path, body in (
        (f"/ui/api/imports/{found['uploadId']}/keep", {"periodStart": "2026-09-01"}),
        (f"/ui/api/imports/{found['uploadId']}/statement", _bodyless()),
        (f"/ui/api/imports/{found['uploadId']}/brokerage", {"periodStart": "2026-09-01",
                                                            "periodEnd": "2026-09-30"}),
    ):  # fmt: skip
        assert _refused(john.post(path, json=body)) == GONE


def _bodyless() -> dict:
    return {"periodStart": "2026-09-01", "periodEnd": "2026-09-30", "opening": "0.00",
            "closing": "0.00", "rows": []}  # fmt: skip


# ---------- a CSV's mapping ----------


def test_a_mapping_that_doesnt_read_the_file_is_refused_at_the_mapping(server, jane):
    a = new_account(jane, institution="Credit Union")
    held = _held(jane, a["id"])
    mapping = upload(jane, a["id"], "again.csv", CSV)["result"]["mapping"]
    r = jane.post(
        f"/ui/api/imports/{held}/mapping", json={"mapping": {**mapping, "dateFormat": "%d/%m/%Y"}}
    )
    status, field, code, message = _refused(r)
    assert (status, field, code) == (422, "mapping", "mapping-does-not-read")
    assert message == "Row 2: the date is not written as %d/%m/%Y."


def test_a_mapping_saved_again_replaces_the_owners_and_one_that_no_longer_reads_fails(server, jane):
    """S1.3.2: the mapping saved for an institution is replaced by the next one saved; a file the
    saved mapping can't read fails its import in the reader's words."""
    from moolakata.store.entities.accounts import ImportMapping

    a = new_account(jane, institution="Credit Union")
    held = [upload(jane, a["id"], name, CSV)["result"] for name in ("one.csv", "two.csv")]
    for h, memo in zip(held, ("Description", None), strict=True):
        mapping = {**h["mapping"], "memo": memo}
        r = jane.post(f"/ui/api/imports/{h['uploadId']}/mapping", json={"mapping": mapping})
        assert wait_job(jane, r.json())["state"] == "done"
        with server.db.read(unscoped="test") as s:
            [row] = s.query(ImportMapping).all()
            assert ('"memo": "Description"' in row.columns) == (memo is not None)
    job = upload(jane, a["id"], "other.csv", b"When,Payee,Total\n2026-09-03,Cafe,-4.50\n")
    assert job["state"] == "failed"
    assert job["error"] == {
        "code": "import-failed",
        "message": "The file has no column called 'Date'.",
    }


# ---------- statements ----------


def test_a_statement_the_reader_cant_open_or_that_holds_no_lines(server, jane):
    """S1.3.3: a file that looks like a PDF but isn't fails in the reader's words, whether
    imported or kept; one with no transactions is offered to be kept, with its period."""
    a = new_account(jane, institution="UMB Bank")
    broken = b"%PDF-1.4\n" + b"\x00" * 64
    for keep in (False, True):
        job = _import(jane, a["id"], broken, keep=keep)
        assert job["state"] == "failed" and job["error"]["code"] == "statement-unreadable", job
        assert job["error"]["message"].startswith("Could not read it: ")
    lines = ["UMB Bank, n.a.", "Statement Period: 09/01/26 - 09/30/26", "Nothing happened."]
    job = _import(jane, a["id"], text_pdf(lines))
    err = job["error"]
    assert (job["state"], err["code"], err["message"]) == ("failed", "statement-empty",
                                                         imports.EMPTY)  # fmt: skip
    assert (err["periodStart"], err["periodEnd"]) == ("2026-09-01", "2026-09-30")
    assert err["uploadId"] in imports._held, "kept as it is, if the person likes"


def test_a_statements_save_and_keep_refuse_a_period_backwards_or_missing(server, jane):
    a = new_account(jane, institution="UMB Bank", keptBy=["file"])
    review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    body = _body(review, periodStart="2026-10-01", periodEnd="2026-09-30")
    assert _refused(jane.post(url, json=body)) == (
        422,
        "periodEnd",
        "period-backwards",
        "Must end after it starts.",
    )
    keep = f"/ui/api/imports/{review['uploadId']}/keep"
    assert _refused(jane.post(keep, json={"periodStart": "2026-09-01"})) == (
        422,
        "periodEnd",
        "period-missing",
        "This field is required.",
    )
    r = jane.post(keep, json={"periodStart": "2026-10-01", "periodEnd": "2026-09-30"})
    assert _refused(r)[1:3] == ("periodEnd", "period-backwards")
    # A CSV held for its mapping is no statement to save.
    held = _held(jane, new_account(jane, name="Card", institution="Credit Union")["id"])
    r = jane.post(f"/ui/api/imports/{held}/statement", json=_body(review))
    assert _refused(r)[0:3] == (404, None, "upload-gone")


def test_a_statement_that_doesnt_add_up_is_refused_by_how_much_and_a_line_left_out_isnt_added(
    server, jane
):
    """S1.3.3.3: the lines the account will hold must take the opening balance to the closing
    one; short of it, the save is refused at the difference's acceptance, saying by how much.
    A line left out counts for nothing and isn't added, even once the difference is accepted."""
    a = new_account(jane, institution="UMB Bank")
    review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    body = _body(review)
    assert body["rows"][-1]["amount"] == "-3079.42", "the check paid"
    body["rows"][-1]["include"] = False
    assert _refused(jane.post(url, json=body)) == (
        422,
        "acceptDifference",
        "statement-does-not-add-up",
        "Not balanced: the transactions are 3,079.42 short of the closing balance. "
        "Correct them, or accept the difference.",
    )
    r = jane.post(url, json={**body, "acceptDifference": True})
    assert r.status_code == 200, r.text
    assert r.json()["result"]["added"] == 5


def test_a_statement_of_one_day_is_saved(server, jane):
    """S1.3.3.3: a period is refused only when it ends before it starts; one that starts and
    ends on the same day is a statement's period."""
    a = new_account(jane, institution="UMB Bank")
    lines = [
        "UMB Bank, n.a.",
        "Statement Period: 09/30/26 - 09/30/26",
        "Beginning Balance on 09/30/26 $100.00",
        "Ending Balance on 09/30/26 $90.00",
        "Withdrawals and Other Debits",
        "09/30 POS KROGER #412 10.00",
    ]
    review = _import(jane, a["id"], text_pdf(lines))["result"]
    assert (review["periodStart"], review["periodEnd"]) == ("2026-09-30", "2026-09-30")
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=_body(review))
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert (result["added"], result["coveredFrom"], result["coveredTo"]) == (
        1,
        "2026-09-30",
        "2026-09-30",
    )


def test_a_statement_saved_adds_its_lines_by_sign_and_name_and_its_balances_and_is_done(
    server, jane, monkeypatch
):
    """S1.3.3.3, S13.8.7: each line kept is added as money in (a deposit) or out (a withdrawal,
    a line of 0.00 too, as every importer reads one), its payee its description as written
    less the spaces around it, none when it has none; the opening balance is the account's on
    the day before the period starts and the closing one on its last day. The save answers
    with its job, done, which its person finds again, and their live stream is told the
    account changed."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Anchor, Transaction

    a = new_account(jane, institution="UMB Bank")
    me = a["ownerId"]
    review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
    lines = [
        ("2026-09-05", "  INTEREST PAID ", "0.50"),
        ("2026-09-10", "POS KROGER #412", "-10.00"),
        ("2026-09-12", "SERVICE CHARGE WAIVED", "0.00"),
        ("2026-09-20", "", "1.00"),
    ]
    body = {
        "periodStart": "2026-09-01",
        "periodEnd": "2026-09-30",
        "opening": "100.00",
        "closing": "91.50",
        "rows": [{"date": d, "description": t, "amount": x} for d, t, x in lines],
    }
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 200, r.text
    job = r.json()
    assert (job["kind"], job["state"], job["progress"], job["error"]) == (
        "import",
        "done",
        1.0,
        None,
    )
    assert job["result"]["added"] == 4
    assert jane.get(f"/ui/api/jobs/{job['id']}").json() == job
    assert told == [
        (("job", {"id": job["id"], "state": "done"}), {"users": [me]}),
        (("import", {"accountId": a["id"]}), {"users": [me]}),
    ]
    with server.db.read(unscoped="test") as s:
        added = s.scalars(
            select(Transaction).where(Transaction.accountId == a["id"]).order_by(Transaction.date)
        ).all()
        anchors = s.scalars(select(Anchor).where(Anchor.accountId == a["id"])).all()
        assert [(str(x.date), x.kind, str(x.amount), x.payeeRaw) for x in added] == [
            ("2026-09-05", "deposit", "0.50", "INTEREST PAID"),
            ("2026-09-10", "withdrawal", "-10.00", "POS KROGER #412"),
            ("2026-09-12", "withdrawal", "0.00", "SERVICE CHARGE WAIVED"),
            ("2026-09-20", "deposit", "1.00", None),
        ]
        assert sorted((str(x.date), str(x.balance), x.source) for x in anchors) == [
            ("2026-08-31", "100.00", "statement"),
            ("2026-09-30", "91.50", "statement"),
        ]


def test_a_statement_is_kept_dated_by_its_periods_end_and_read_as_it_was(server, jane, statement):
    """S1.3.3.6: the statement saved is kept as a document dated by the last day of its period,
    its text kept as the reader read it (here a scan's OCR), so the document says how."""
    a = new_account(jane, institution="UMB Bank")
    job, _ = statement(a["ownerId"], a["id"], UMB, method="ocr")
    review = job.result
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=_body(review))
    assert r.status_code == 200, r.text
    rc = jane.get(f"/ui/api/documents/{r.json()['result']['documentId']}").json()
    assert (rc["date"], rc["readMethod"]) == ("2026-09-30", "ocr")


def test_a_statement_of_no_file_name_is_imported_as_statement(server, jane):
    """S1.3.3: an upload's name is how its import is listed; a file sent with none is listed
    as *statement*. S1.11.7: it is listed as covering its whole period, from the day the
    period starts, before its first line's (09/03)."""
    a = new_account(jane, institution="UMB Bank")
    job = server.jobs.create("import", a["ownerId"])
    data = text_pdf(UMB.splitlines())
    imports._run_statement(server, job, a["id"], a["ownerId"], data, "", "application/pdf")
    review = job.result
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=_body(review))
    assert r.status_code == 200, r.text
    listed = jane.get(f"/ui/api/accounts/{a['id']}/imports").json()["items"]
    assert [(x["format"], x["fileName"], x["coveredFrom"], x["coveredTo"]) for x in listed] == [
        ("statement", "statement", "2026-09-01", "2026-09-30")
    ]


def test_a_statement_saved_by_one_who_now_only_reads_the_account_writes_nothing(server):
    """S9.6: write access is checked again as a statement is saved, as it may have been taken
    away since it was read: the save is refused in the refusal's words before the file is
    written to be kept."""
    from edits import share
    from test_statements import _shared

    jane, john, acct, ids = _shared(server, institution="UMB Bank")
    review = _import(john, acct["id"], text_pdf(UMB.splitlines()))["result"]
    assert share(jane, "account", acct["id"], users={ids["john"]: "read"}).status_code == 200
    r = john.post(f"/ui/api/imports/{review['uploadId']}/statement", json=_body(review))
    assert _refused(r) == (
        403,
        None,
        "share-read-only",
        "You can read this account but not change it.",
    )
    kept = server.config.documents_dir
    assert not kept.exists() or [p for p in kept.rglob("*") if p.is_file()] == []


def test_a_part_that_isnt_one_of_the_statements_is_refused(server, jane):
    checking = new_account(jane, name="Free Checking", mask="4821", institution=None)
    lines = [x for x in COMBINED.splitlines() if not x.startswith("UMB Bank")]
    review = _import(jane, checking["id"], text_pdf(lines))["result"]
    assert [p["institution"] for p in review["parts"]] == [None, None], "named by none"
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    for part in (None, 2, -1):
        r = jane.post(url, json=_body(review["parts"][0], part=part, accountId=checking["id"]))
        assert _refused(r) == (
            422,
            "part",
            "part-unknown",
            "Must be one of the statement's 2 parts.",
        )


def test_a_statement_of_no_institution_teaches_no_layout_and_a_second_teaches_its_own(server, jane):
    """S1.3.3.4: what is learned is kept per institution: a statement naming none, on an account
    naming none, teaches nothing; the next statement from an institution changes what the first
    taught."""
    from moolakata.store.entities.accounts import StatementLayout

    nameless = new_account(jane, name="Nameless", institution=None)
    lines = [x for x in UMB.splitlines() if not x.startswith("UMB Bank")]
    review = _import(jane, nameless["id"], text_pdf(lines))["result"]
    assert review["institution"] is None
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=_body(review))
    assert r.status_code == 200, r.text

    def layouts() -> list[str]:
        with server.db.read(unscoped="test") as s:
            return [x.layout for x in s.query(StatementLayout).all()]

    assert layouts() == []
    a = new_account(jane, institution="UMB Bank")
    for remember in ([], ["Daily balance"]):
        review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
        body = _body(review, remember=remember)
        assert (
            jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body).status_code
            == 200
        )
    [layout] = layouts()
    assert "daily balance" in layout


def _layout_of(server, owner_id: str, institution: str) -> dict:
    """What an owner's layout for an institution has learned."""
    import json

    from test_statements import _layouts

    return json.loads(_layouts(server)[(owner_id, institution)])


def test_a_statement_teaches_each_kept_lines_section_as_it_was_read_by_its_line_or_its_words(
    server, jane
):
    """S1.3.3.4: a statement teaches its institution's layout the sign the person gave each line
    they kept, by the section it was read in. A line is found by its place in what was read
    (its `line`), whatever the person changed of its words; sent with none, by its date and
    words. A line left out teaches nothing, and one the person typed in, read in no section,
    teaches nothing either. A place past what was read, or before it, is refused at the line,
    never looked for by its words (R3.11)."""
    a = new_account(jane, institution="UMB Bank")
    review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
    body = _body(review, acceptDifference=True)
    rows = body["rows"]
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    read = len(rows)
    for wrong in (read, -1):
        rows[5]["line"] = wrong
        r = jane.post(url, json=body)
        assert r.status_code == 422, r.text
        assert [(e["field"], e["code"], e["values"]) for e in r.json()["errors"]] == [
            ("rows.5.line", "line-unknown", {"rows_count": read})
        ]
    # The first payroll's words changed, only its line finds it: the second, left out, is the
    # deposits' only other line.
    rows[0] |= {"description": "Acme payroll", "line": 0}
    rows[1] |= {"include": False, "line": 1}
    del rows[5]["line"]  # the check: found by its date and words
    # A line the person typed in, found neither way.
    rows.append({"date": "2026-09-25", "description": "Cash deposit", "amount": "100.00"})
    r = jane.post(url, json=body)
    assert r.status_code == 200, r.text
    assert _layout_of(server, a["ownerId"], "UMB Bank") == {
        "signs": {
            "checks paid": -1,
            "deposits and other credits": 1,
            "withdrawals and other debits": -1,
        },
        "skip": [],
    }


def test_a_layout_keeps_what_it_learned_and_forgets_a_line_to_ignore_as_asked(server, jane):
    """S1.3.3.4: the next statement from an institution adds to what its layout learned: a
    section none of its kept lines is in keeps the sign it had, and the lines to ignore are
    those the person asked for, less any they asked to stop ignoring."""
    a = new_account(jane, institution="UMB Bank")
    review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
    body = _body(review, remember=["Daily balance"])
    assert jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body).is_success
    october = UMB.replace("09/", "10/")
    review = _import(jane, a["id"], text_pdf(october.splitlines()))["result"]
    body = _body(
        review, acceptDifference=True, remember=["Online transfer"], forget=["Daily balance"]
    )
    for x in body["rows"][2:]:
        x["include"] = False  # only the deposits kept
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 200, r.text
    assert _layout_of(server, a["ownerId"], "UMB Bank") == {
        "signs": {
            "checks paid": -1,
            "deposits and other credits": 1,
            "withdrawals and other debits": -1,
        },
        "skip": ["online transfer"],
    }


# ---------- brokerage statements ----------


def test_a_brokerage_photo_is_offered_to_be_kept_and_a_bank_statement_read_as_one(
    server, jane, monkeypatch
):
    """S1.3.3.8: a photo of a brokerage statement isn't read; a statement in an investing account
    that isn't a broker's is read as a bank's."""
    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    real = imports._read

    def as_photo(srv, job, data, media):
        got = real(srv, job, data, media)
        return got[0], "ocr"

    monkeypatch.setattr(imports, "_read", as_photo)
    job = _import(jane, a["id"], text_pdf(SCHWAB.splitlines()))
    err = job["error"]
    assert (job["state"], err["code"]) == ("failed", "brokerage-photo")
    assert (err["periodStart"], err["periodEnd"]) == ("2026-09-01", "2026-09-30")
    monkeypatch.setattr(imports, "_read", real)
    review = _import(jane, a["id"], text_pdf(UMB.splitlines()))["result"]
    assert review.get("kind") != "brokerage" and len(review["rows"]) == 6


def test_a_brokerage_save_refuses_what_isnt_its_statement(server, jane):
    """S1.3.3.8: a bank statement's upload isn't a brokerage statement's; a period backwards and
    an instrument MoolaKata doesn't know are refused at their fields."""
    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    review = _import(jane, a["id"], text_pdf(SCHWAB.splitlines()))["result"]
    url = f"/ui/api/imports/{review['uploadId']}/brokerage"
    body = {"periodStart": "2026-09-01", "periodEnd": "2026-09-30"}
    r = jane.post(url, json={**body, "periodStart": "2026-10-01"})
    assert _refused(r) == (
        422,
        "periodEnd",
        "period-backwards",
        "Must end after it starts.",
    )
    stranger = {"label": "X", "instrumentId": "Instr_01m8gc3c7ceds8ftpyrfccktqg", "cash": False}
    r = jane.post(url, json={**body, "positions": [stranger]})
    assert _refused(r) == (
        422,
        "positions",
        "instrument-unknown",
        "Must be one of the instruments here.",
    )
    bank = new_account(jane, institution="UMB Bank")
    other = _import(jane, bank["id"], text_pdf(UMB.splitlines()))["result"]
    r = jane.post(f"/ui/api/imports/{other['uploadId']}/brokerage", json=body)
    assert _refused(r)[0:3] == (404, None, "upload-gone")


def test_a_brokerage_position_saved_without_its_name_is_refused_naming_it(server, jane):
    """S1.3.3.8.2, R3.11: a position is kept by its name, so one sent blank (only a crafted
    request sends one) is refused at Save, named by the symbol it was sent with, else by the
    symbol or CUSIP its statement line was read with, and nothing is saved."""
    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    pdf = text_pdf(SCHWAB.replace("AAPL APPLE INC", "037833100 APPLE INC").splitlines())
    review = _import(jane, a["id"], pdf)["result"]
    url = f"/ui/api/imports/{review['uploadId']}/brokerage"
    body = {"periodStart": "2026-09-01", "periodEnd": "2026-09-30"}
    sent = [
        {k: p[k] for k in ("label", "symbol", "quantity", "price", "marketValue", "cash")}
        for p in review["positions"]
    ]

    def blank(i: int, **change) -> list[dict]:
        return [{**p, "label": " ", **change} if n == i else p for n, p in enumerate(sent)]

    for positions, named in [
        (blank(1), "VTI"),
        (blank(1, symbol=None), "VTI"),
        (blank(0), "037833100"),
        ([*sent, {"label": "", "cash": False}], None),
    ]:
        r = jane.post(url, json={**body, "positions": positions})
        message = (
            f"A name is required for each position ({named})."
            if named
            else "A name is required for each position."
        )
        code = "position-unnamed-at" if named else "position-unnamed"
        assert _refused(r) == (422, "positions", code, message)
    r = jane.post(url, json={**body, "positions": sent})
    assert r.status_code == 200, r.text


def test_a_brokerage_statement_remembered_twice_keeps_both(server, jane):
    from moolakata.store.entities.accounts import StatementLayout

    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    for remember in (["MoneyLink Transfer"], ["Bank Interest"]):
        review = _import(jane, a["id"], text_pdf(SCHWAB.splitlines()))["result"]
        body = {"periodStart": review["periodStart"], "periodEnd": review["periodEnd"],
                "remember": remember}  # fmt: skip
        r = jane.post(f"/ui/api/imports/{review['uploadId']}/brokerage", json=body)
        assert r.status_code == 200, r.text
    with server.db.read(unscoped="test") as s:
        [row] = s.query(StatementLayout).all()
    assert "moneylink transfer" in row.layout and "bank interest" in row.layout


# ---------- a loan's rows left out ----------


def test_a_row_left_out_gone_or_changed_meanwhile(server):
    """S1.9.3, S13.8.6: leaving out a row already gone is not found; one changed since it was
    read answers its current form to try again."""
    from test_loans_routes import BEFORE, _kept, _leave_out, _mortgage_and_checking, loan_ofx

    c, _, loan = _mortgage_and_checking(server)
    imp = upload(c, loan["id"], "home.ofx", loan_ofx(*BEFORE))["result"]["importId"]
    payment, _ = _kept(c, imp)
    r = _leave_out(c, [{**payment, "version": payment["version"] + 1}])
    [stale] = r.json()["current"]
    assert r.status_code == 412 and (stale["entity"], stale["id"]) == ("ImpLO", payment["id"])
    assert stale["current"]["reason"] == payment["reason"] and stale["current"]["fits"] is False
    assert _leave_out(c, [payment]).status_code == 200
    r = _leave_out(c, [payment])
    assert r.status_code == 404


def test_an_imports_rows_left_out_are_its_own_until_let_go_and_one_on_the_start_day_fits(server):
    """S1.9.3: an import's route lists the rows it left out, not another import's, and not one
    let go (Leave Them Out); a row dated on the day the loan starts fits."""
    from edits import saved, terms
    from test_loans_routes import BEFORE, _kept, _leave_out, _mortgage_and_checking, loan_ofx

    c, _, loan = _mortgage_and_checking(server)
    first = upload(c, loan["id"], "home.ofx", loan_ofx(*BEFORE))["result"]["importId"]
    data = loan_ofx(("20251210", "-30.00", "d2"))
    second = upload(c, loan["id"], "fee.ofx", data)["result"]["importId"]
    [fee] = _kept(c, second)
    assert (fee["date"], fee["amount"], fee["importId"]) == ("2025-12-10", "-30.00", second)
    payment, draw = _kept(c, first)
    assert [(x["date"], x["importId"]) for x in (payment, draw)] == [
        ("2025-12-15", first),
        ("2025-12-20", first),
    ]
    assert _leave_out(c, [fee]).status_code == 200
    assert _kept(c, second) == []
    saved(terms(c, loan["id"], startDate="2025-12-20"))
    assert [x["fits"] for x in _kept(c, first)] == [False, True]


def test_an_import_or_a_row_left_out_that_isnt_there_is_not_found(server):
    """S1.9.3, S13.8.11.4: the rows of an import that isn't there are not found; a row left out
    already let go is not found either, at its own record in the save's refusals."""
    from test_loans_routes import BEFORE, _kept, _leave_out, _mortgage_and_checking, loan_ofx

    c, _, loan = _mortgage_and_checking(server)
    imp = upload(c, loan["id"], "home.ofx", loan_ofx(*BEFORE))["result"]["importId"]
    r = c.get(f"/ui/api/imports/{imp}x/left-out")
    assert _refused(r) == (404, None, "not-found", "Not found")
    payment, _ = _kept(c, imp)
    assert _leave_out(c, [payment]).status_code == 200
    r = _leave_out(c, [payment])
    assert r.status_code == 404
    assert [{k: e[k] for k in ("field", "code", "values", "id")} for e in r.json()["errors"]] == [
        {"field": None, "code": "not-found", "values": {}, "id": payment["id"]}
    ]


def test_a_row_left_out_is_never_made_or_changed_by_a_save_and_says_so(server):
    """S1.9.3: a row left out is kept by its import, then only added or let go: a save that
    makes one or changes one is refused at that record in words saying so."""
    from edits import change, make
    from test_loans_routes import BEFORE, _kept, _mortgage_and_checking, loan_ofx

    c, _, loan = _mortgage_and_checking(server)
    imp = upload(c, loan["id"], "home.ofx", loan_ofx(*BEFORE))["result"]["importId"]
    payment, _ = _kept(c, imp)
    r = make(c, "ImpLO", importId=imp, date="2025-12-01", kind="deposit", amount="1.00",
             reason="typed")  # fmt: skip
    [e] = r.json()["errors"]
    assert (e["field"], e["code"], e["message"]) == (
        None,
        "left-out-kept",
        "Cannot add a row left out here: it is kept by its import.",
    )
    [e] = change(c, "ImpLO", payment, reason="changed").json()["errors"]
    assert (e["field"], e["code"], e["message"], e["id"]) == (
        None,
        "left-out-unchanged",
        "Cannot change a row left out: add it, or leave it out.",
        payment["id"],
    )
    assert _kept(c, imp)[0] == payment


def test_leaving_out_two_loans_rows_in_one_save_ends_each_alert_and_tells_each_account(
    server, monkeypatch
):
    """S1.9.3, S12.11.2: Leave Them Out over the imports of two loans in one save lets every
    row go as the person's doing, ends each import's alert, and tells the person's pages of
    each loan's imports."""
    from edits import saved, terms
    from test_loans_routes import BEFORE, _kept, _leave_out, _mortgage_and_checking, loan_ofx

    from moolakata import alerts
    from moolakata.store.entities.accounts import ImportLeftOut

    c, _, home = _mortgage_and_checking(server)
    cabin = new_account(c, name="Cabin", type="mortgage")
    saved(terms(c, cabin["id"], principal="50000", startDate="2026-01-01", termMonths=120,
                rate="6"))  # fmt: skip
    imps = [
        upload(c, a["id"], "loan.ofx", loan_ofx(*BEFORE))["result"]["importId"]
        for a in (home, cabin)
    ]
    alerts.evaluate(server)
    opened = c.get("/ui/api/alerts").json()["open"]
    assert sorted(a["actPath"] for a in opened if a["kind"] == "import-left-out") == sorted(
        f"/imports/{i}/left-out" for i in imps
    )
    rows = [x for i in imps for x in _kept(c, i)]
    assert len(rows) == 4
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    assert _leave_out(c, rows).status_code == 200
    me = c.get("/ui/api/session").json()["user"]["id"]
    with server.db.read(unscoped="test: rows let go") as s:
        assert {s.get(ImportLeftOut, x["id"]).deletedById for x in rows} == {me}
    resolved = c.get("/ui/api/alerts").json()["resolved"]
    assert sorted((a["title"].split(":")[0], a["resolution"]) for a in resolved) == [
        ("Cabin", "the rows were left out"),
        ("Home", "the rows were left out"),
    ]
    assert [(a, kw) for a, kw in told if a[0] == "import"] == [
        (("import", {"accountId": a["id"]}), {"users": [me]}) for a in (home, cabin)
    ]


def test_a_row_left_out_reads_in_its_current_form_for_whoever_reads_its_loan(server):
    """S1.9.3, S13.8.6: a row left out's current form, what a stale save is answered with, is
    read by whoever reads the loan, as its import's route lists it to them."""
    from edits import share
    from test_loans_routes import BEFORE, _kept, _mortgage_and_checking, loan_ofx

    from moolakata.store.entities.users import User
    from moolakata.ui import save
    from moolakata.ui.deps import Caller

    c, _, loan = _mortgage_and_checking(server)
    imp = upload(c, loan["id"], "home.ofx", loan_ofx(*BEFORE))["result"]["importId"]
    make_user(server, "john")
    john = sign_in(server, "john")
    john_id = john.get("/ui/api/session").json()["user"]["id"]
    assert share(c, "account", loan["id"], users={john_id: "read"}).status_code == 200
    seen, _ = _kept(john, imp)
    with server.db.read(user=john_id) as s:
        ctx = save.Ctx(s, Caller(s.get(User, john_id), s, False), None, frozenset())
        got = imports._left_out_read(ctx, seen["id"])
    assert (got.id, got.version, got.date.isoformat(), str(got.amount), got.reason) == (
        seen["id"],
        seen["version"],
        seen["date"],
        seen["amount"],
        seen["reason"],
    )
    assert not got.access.writable and not seen["access"]["writable"]


# ---------- what is left of the routes ----------


def test_an_import_that_fails_unexpectedly_says_so_and_logs_it(server, jane, monkeypatch, caplog):
    """S13.7.9: a fault in an import fails its job with words for an admin to look up, and the
    log keeps what happened; the person sees no internals."""
    from moolakata.store.repos import ledger

    def broken(*_a, **_k):
        raise RuntimeError("a bug")

    monkeypatch.setattr(ledger, "apply_import", broken)
    a = new_account(jane)
    job = upload(jane, a["id"], "bank.ofx", (FIX / "bank.ofx").read_bytes())
    assert job["state"] == "failed" and job["error"] == {
        "code": "import-failed",
        "message": "The import failed; an admin can find it in the log.",
    }
    assert any("failed" in r.getMessage() and r.exc_info for r in caplog.records)


def test_a_parts_line_past_what_was_read_is_refused_and_a_part_left_out_isnt_looked_at(jane):
    """S1.3.3.5, R3.11: a part's line is one of the lines its part was read as, refused at the
    line as the part is decided; a part left out is saved with nothing of it read."""
    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    review = _import(jane, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    part = review["parts"][0]
    body = _body(part, part=0, accountId=checking["id"])
    body["rows"][0]["line"] = len(part["rows"])
    r = jane.post(url, json=body)
    assert r.status_code == 422, r.text
    assert [(e["field"], e["code"]) for e in r.json()["errors"]] == [
        ("rows.0.line", "line-unknown")
    ]
    r = jane.post(url, json={**body, "accountId": None, "leftOut": True})
    assert r.status_code == 200, r.text
    assert r.json()["result"] == {"part": 0, "remaining": [1]}


def test_a_statement_of_several_accounts_saved_with_parts_left_out(server, jane):
    """S1.3.3.5: a part left out adds nothing; with every part left out nothing is kept."""
    from moolakata.store.entities.documents import Document

    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    for leave in ((1,), (0, 1)):
        review = _import(jane, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
        url = f"/ui/api/imports/{review['uploadId']}/statement"
        for i, part in enumerate(review["parts"]):
            extra = {"leftOut": True} if i in leave else {"accountId": checking["id"]}
            r = jane.post(url, json=_body(part, part=i, **extra))
            assert r.status_code == 200, r.text
        done = r.json()["result"]
        assert done["leftOutParts"] == list(leave)
        assert [p["part"] for p in done["parts"]] == [i for i in (0, 1) if i not in leave]
        if len(leave) == 2:
            assert done["documentId"] is None, "nothing saved, nothing kept"
    with server.db.read(unscoped="test") as s:
        assert s.query(Document).count() == 1, "kept once, by the save that kept a part"


def test_a_statements_part_is_refused_as_it_is_decided_without_an_account_it_may_write(server):
    """S1.3.3.5, S9.6: a part of a statement of several accounts is checked as it is decided:
    refused at its account when none is chosen, or when the person only reads the one chosen;
    a part refused is not taken as decided."""
    from test_statements import _shared

    _, jane, savings, _ = _shared(server, allow="read", owner="john", sharer="jane",
                                  name="Savings", type="savings", institution="UMB Bank",
                                  mask="9030")  # fmt: skip
    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    review = _import(jane, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
    part = review["parts"][1]
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    r = jane.post(url, json=_body(part, part=1))
    assert _refused(r) == (
        422,
        "accountId",
        "account-missing",
        "This field is required.",
    )
    r = jane.post(url, json=_body(part, part=1, accountId=savings["id"]))
    assert _refused(r) == (
        403,
        None,
        "share-read-only",
        "You can read this account but not change it.",
    )
    assert imports._held[review["uploadId"]].decisions == {}


def test_a_statements_parts_are_saved_with_the_last_counting_each_line_already_there_once(
    server, jane, monkeypatch
):
    """S1.3.3.5, S1.3.3.3, S13.8.7: a part decided answers with the parts still to decide;
    the last decided saves every part to its account, a line already in the account counting
    towards the part's closing balance though the person unticked it, never added again (both
    as each part is decided and as all are saved). The answer names each part's account, what
    it added and left out, the parts left out, the document and the account the statement was
    uploaded to; the upload is let go and the person's live stream told of each account
    filled."""
    from sqlalchemy import select
    from test_accounts import add

    from moolakata.store.entities.accounts import Transaction

    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    savings = new_account(jane, name="Savings", type="savings", institution="UMB Bank", mask="1111")
    me = checking["ownerId"]
    add(jane, checking["id"], "2000.00", day="2026-09-15")
    review = _import(jane, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
    parts = review["parts"]
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    url = f"/ui/api/imports/{review['uploadId']}/statement"
    first = _body(parts[0], part=0, accountId=checking["id"])
    assert (first["rows"][0]["date"], first["rows"][0]["amount"]) == ("2026-09-15", "2000.00")
    first["rows"][0]["include"] = False
    r = jane.post(url, json=first)
    assert r.status_code == 200, r.text
    decided = r.json()
    assert decided["result"] == {"part": 0, "remaining": [1]}
    r = jane.post(url, json=_body(parts[1], part=1, accountId=savings["id"]))
    assert r.status_code == 200, r.text
    job = r.json()
    document = job["result"]["documentId"]
    assert document and job["result"] == {
        "parts": [
            {"part": 0, "accountId": checking["id"], "added": 1, "leftOutLines": []},
            {"part": 1, "accountId": savings["id"], "added": 2, "leftOutLines": []},
        ],
        "leftOutParts": [],
        "documentId": document,
        "accountId": checking["id"],
    }
    assert review["uploadId"] not in imports._held
    assert told == [
        (("job", {"id": decided["id"], "state": "done"}), {"users": [me]}),
        (("job", {"id": job["id"], "state": "done"}), {"users": [me]}),
        (("import", {"accountId": checking["id"]}), {"users": [me]}),
        (("import", {"accountId": savings["id"]}), {"users": [me]}),
    ]
    with server.db.read(unscoped="test") as s:
        there = s.scalars(
            select(Transaction)
            .where(Transaction.accountId == checking["id"])
            .order_by(Transaction.date)
        ).all()
    assert [(str(x.date), str(x.amount)) for x in there] == [
        ("2026-09-15", "2000.00"),
        ("2026-09-20", "-1500.00"),
    ]


def test_a_statement_whose_upload_is_let_go_as_its_parts_are_saved_is_still_saved(server, jane):
    """S1.3.3.5, S13.8.1: an upload let go elsewhere (another tab's Cancel) while its parts are
    being saved is gone already when the save lets go of it; the save still answers, done."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from moolakata.store.entities.accounts import Import

    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    review = _import(jane, checking["id"], text_pdf(COMBINED.splitlines()))["result"]
    held = review["uploadId"]
    url = f"/ui/api/imports/{held}/statement"
    r = jane.post(url, json=_body(review["parts"][1], part=1, leftOut=True))
    assert r.status_code == 200, r.text

    def let_go(s, *_):
        # The person's Cancel elsewhere, landing as the import is written.
        if any(isinstance(x, Import) for x in s.new):
            assert jane.delete(f"/ui/api/imports/{held}").status_code == 200

    event.listen(Session, "before_flush", let_go)
    try:
        r = jane.post(url, json=_body(review["parts"][0], part=0, accountId=checking["id"]))
    finally:
        event.remove(Session, "before_flush", let_go)
    assert r.status_code == 200, r.text
    assert (r.json()["state"], r.json()["result"]["parts"][0]["added"]) == ("done", 2)
    assert held not in imports._held


def test_a_statement_kept_with_reading_off_is_kept_unread(server, jane, admin_client):
    """S1.3.3.6: with statement reading off, a statement is still kept, by its name alone."""
    from edits import save_settings

    assert save_settings(admin_client, {"readStatements": False}).status_code == 200
    a = new_account(jane, institution="UMB Bank", keptBy=["file"])
    found = _import(jane, a["id"], text_pdf(UMB.splitlines()), keep=True)["result"]
    assert (found["periodStart"], found["periodEnd"]) == (None, None)
    r = jane.post(
        f"/ui/api/imports/{found['uploadId']}/keep",
        json={"periodStart": "2026-09-01", "periodEnd": "2026-09-30"},
    )
    assert r.status_code == 200, r.text


def test_an_upload_let_go_twice_or_by_another_answers_the_same(server, jane):
    """S13.8.1: letting go of an upload already gone, or of someone else's, answers as letting
    go of one's own, and leaves the other's held."""
    make_user(server, "john")
    john = sign_in(server, "john")
    held = _held(jane, new_account(jane, institution="Credit Union")["id"])
    r = john.delete(f"/ui/api/imports/{held}")
    assert r.status_code == 200 and r.json()["deleted"]["id"] == held
    assert held in imports._held
    for _ in range(2):
        r = jane.delete(f"/ui/api/imports/{held}")
        assert r.status_code == 200 and r.json()["deleted"]["id"] == held
    assert held not in imports._held


def test_forgetting_an_ignored_line_of_an_institution_with_none_changes_nothing(server, jane):
    body = {"institution": "Nowhere Bank", "kind": "bank", "start": "daily balance"}
    r = jane.post("/ui/api/statement-layouts/ignored/forget", json=body)
    assert r.status_code == 204
    assert jane.get("/ui/api/statement-layouts/ignored").json()["items"] == []


def test_rows_added_from_those_left_out_take_the_importers_rules(server):
    """S2.7.3, S1.9.3: a row Add Them adds is categorized by the rules of who adds it, as a row
    the import added would have been."""
    from edits import make, saved, terms
    from test_loans_routes import BEFORE, _kept, _mortgage_and_checking, loan_ofx
    from test_rules import cats

    c, _, loan = _mortgage_and_checking(server)
    category = cats(c)["Food › Groceries"]
    assert make(c, "Rule", payeeMatch="servicer", categoryId=category).status_code == 200
    imp = upload(c, loan["id"], "home.ofx", loan_ofx(*BEFORE))["result"]["importId"]
    saved(terms(c, loan["id"], startDate="2025-12-01"))
    rows = [x["id"] for x in _kept(c, imp)]
    assert c.post(f"/ui/api/imports/{imp}/left-out", json={"rows": rows}).json() == []
    got = c.get(f"/ui/api/transactions?account={loan['id']}").json()["items"]
    assert [x["categoryId"] for x in got] == [category, category]


# ---------- an import's run (S1.3.2, S9.8.4.2, S13.8.7) ----------


@pytest.fixture
def run(server, monkeypatch):
    """An import run here, to its end, as the pool runs it: its job, and what the reader's
    worker was asked (the job, the person whose file it is and whether to propose a trade
    history's columns) with the job's state and progress as it was asked. The worker still
    answers: this only watches its boundary."""
    from moolakata import parsing

    real = parsing._call
    now = {}

    def watched(op, data, user=None, **params):
        job = now["job"]
        now["asked"].append((op, user, params.get("trades"), job.state, job.progress))
        return real(op, data, user=user, **params)

    monkeypatch.setattr(parsing, "_call", watched)

    def run(user_id: str, account_id: str, data: bytes, mapping=None, save=False):
        now["job"], now["asked"] = server.jobs.create("import", user_id), []
        imports._run(server, now["job"], account_id, user_id, data, "file", mapping, save)
        return now["job"], now["asked"]

    return run


def _ofx(rows: bool = True) -> bytes:
    """The bank's OFX file; without `rows`, one of no transactions and no dates it covers."""
    text = (FIX / "bank.ofx").read_bytes()
    if rows:
        return text
    kept = [x for x in text.split(b"\n") if not x.startswith((b"<STMTTRN>", b"<BANKTRANLIST>"))]
    return b"\n".join(kept).replace(b"</BANKTRANLIST>", b"")


def _mapping(server, run, user_id: str, account_id: str) -> dict:
    """The mapping the worker proposes for CSV, for a run to read it with."""
    job, _ = run(user_id, account_id, CSV)
    assert job.result["needsMapping"], job.result
    imports._held.pop(job.result["uploadId"])
    return job.result["mapping"]


def test_an_import_reads_its_file_as_its_person_once_running_and_says_what_it_did(
    server, jane, run, monkeypatch
):
    """S13.8.7, S9.8.4.2: the job is running while the worker reads the file, the worker is
    told whose file it is, and the job ends done with what the import did and the dates the file
    covers (none when it covers none); the person's live stream is told the account changed."""
    told = []
    monkeypatch.setattr(server.events, "publish", lambda *a, **kw: told.append((a, kw)))
    a = new_account(jane)
    me = a["ownerId"]
    job, asked = run(me, a["id"], _ofx())
    assert asked == [("ofx", me, None, "running", 0.1)]
    assert (job.state, job.progress, job.error) == ("done", 1.0, None)
    assert job.result == {
        "importId": job.result["importId"],
        "added": 5,
        "matched": 0,
        "changed": 0,
        "transfers": 0,
        "categorized": 0,
        "coveredFrom": "2026-09-01",
        "coveredTo": "2026-09-30",
        "warnings": [],
        "leftOutLines": [],
        "accountId": a["id"],
    }
    assert job.result["importId"].startswith("Imprt_")
    assert told[-1] == (("import", {"accountId": a["id"]}), {"users": [me]})
    job, _ = run(me, a["id"], _ofx(rows=False))
    assert job.state == "done", job.error
    got = job.result
    assert (got["added"], got["coveredFrom"], got["coveredTo"]) == (0, None, None)


def test_a_csv_without_its_owners_mapping_is_held_with_a_proposal_for_what_the_account_holds(
    server, jane, run
):
    """S1.3.2: the first CSV from an institution asks which columns are which; the worker
    proposes them, a trade history's too for an account that holds instruments, and the job ends
    done with the upload held for the person to check."""
    for kind, trades in (("checking", False), ("brokerage", True)):
        a = new_account(jane, type=kind, institution="Credit Union")
        job, asked = run(a["ownerId"], a["id"], CSV)
        assert asked == [("csv-propose", a["ownerId"], trades, "running", 0.1)]
        assert (job.state, job.progress, job.error) == ("done", 1.0, None)
        assert set(job.result) == {
            "needsMapping", "uploadId", "trades", "headers", "sample", "mapping", "trailer"
        }  # fmt: skip
        assert job.result["needsMapping"] is True and job.result["trades"] is trades
        assert job.result["headers"] == ["Date", "Description", "Amount"]
        assert job.result["uploadId"] in imports._held


def test_a_csv_is_read_with_the_mapping_saved_for_its_institution(server, jane, run):
    """S1.3.2: a mapping is saved per institution, an account with none being one of its own;
    a CSV into an account of an institution with one is read with it straight away, and one
    from another institution, or with the mapping deleted, asks again."""
    from moolakata.store.entities.accounts import ImportMapping

    def reads(account) -> bool:
        job, asked = run(account["ownerId"], account["id"], CSV)
        assert job.state == "done", job.error
        if job.result.get("needsMapping"):
            imports._held.pop(job.result["uploadId"])
            return False
        assert asked == [("csv", account["ownerId"], None, "running", 0.1)]
        assert (job.progress, job.result["added"]) == (1.0, 2)
        return True

    for institution in ("Credit Union", None):
        first = new_account(jane, name="First", institution=institution)
        me = first["ownerId"]
        job, _ = run(me, first["id"], CSV, _mapping(server, run, me, first["id"]), save=True)
        assert (job.state, job.result["added"]) == ("done", 2), job.error
        assert reads(new_account(jane, name="Second", institution=institution))
    assert not reads(new_account(jane, name="Other", institution="Other Bank"))
    with server.db.tx(unscoped="test") as s:
        for m in s.query(ImportMapping).all():
            m.mark_deleted(SYSTEM, clock.now())
    assert not reads(new_account(jane, name="Third", institution="Credit Union"))


def test_a_mapping_used_without_saving_it_is_not_kept(server, jane, run):
    """S1.3.2: a mapping the person chose not to save reads this file only; the next CSV from
    the institution asks again."""
    from moolakata.store.entities.accounts import ImportMapping

    a = new_account(jane, institution="Credit Union")
    me = a["ownerId"]
    job, asked = run(me, a["id"], CSV, _mapping(server, run, me, a["id"]), save=False)
    assert asked == [("csv", me, None, "running", 0.1)]
    assert (job.state, job.result["added"]) == ("done", 2), job.error
    with server.db.read(unscoped="test") as s:
        assert s.query(ImportMapping).all() == []
    job, _ = run(me, a["id"], CSV)
    assert job.result["needsMapping"] is True


def test_a_csv_into_a_shared_account_uses_its_owners_mapping_never_the_sharers(server, run):
    """S1.3.2: the mapping is the account owner's, which whoever imports into the account uses:
    a write sharer's own mapping for the same institution is not the owner's."""
    from test_statements import _shared

    _, john, acct, ids = _shared(server, institution="Credit Union")
    his = new_account(john, institution="Credit Union")
    mapping = _mapping(server, run, ids["john"], his["id"])
    job, _ = run(ids["john"], his["id"], CSV, mapping, save=True)
    assert job.state == "done", job.error
    job, asked = run(ids["john"], acct["id"], CSV)
    assert asked == [("csv-propose", ids["john"], False, "running", 0.1)]
    assert job.result["needsMapping"] is True


def test_an_import_by_one_who_only_reads_the_account_fails_in_its_refusals_words(server, run):
    """S9.6, S13.8.7: write access is checked again as the import runs, as it may have been
    taken away since the upload; the job fails in the refusal's own words."""
    from test_statements import _shared

    _, _, acct, ids = _shared(server, allow="read")
    job, _ = run(ids["john"], acct["id"], _ofx())
    assert (job.state, job.result) == ("failed", None)
    assert job.error == {
        "code": "import-failed",
        "message": "You can read this account but not change it.",
    }


def test_a_mapping_saved_into_a_shared_account_is_its_owners_for_its_institution(server, run):
    """S1.3.2: a mapping saved by whoever imports is the account owner's, for the account's
    institution: it replaces neither the importer's own mapping for that institution nor the
    owner's for another."""
    import json

    from test_statements import _shared

    from moolakata.store.entities.accounts import ImportMapping

    jane, john, acct, ids = _shared(server, institution="Credit Union")
    his = new_account(john, institution="Credit Union")
    mapping = _mapping(server, run, ids["john"], his["id"])
    other = new_account(jane, name="Other", institution="Other Bank")
    for user, account in ((ids["john"], his), (ids["jane"], other)):
        job, _ = run(user, account["id"], CSV, mapping, save=True)
        assert job.state == "done", job.error
    job, _ = run(ids["john"], acct["id"], CSV, {**mapping, "memo": "Description"}, save=True)
    assert job.state == "done", job.error
    with server.db.read(unscoped="test") as s:
        saved = {
            (m.ownerId, m.institution): json.loads(m.columns).get("memo")
            for m in s.query(ImportMapping).all()
        }
    assert saved == {
        (ids["john"], "Credit Union"): None,
        (ids["jane"], "Other Bank"): None,
        (ids["jane"], "Credit Union"): "Description",
    }


# ---------- a statement's run (S1.3.3) ----------


@pytest.fixture
def statement(server, monkeypatch):
    """A statement's import run here, to its end, as the pool runs it: its job, and what the
    reader's worker was asked (the time it has, the pages it may scan, whose file it is) with
    the job's state and progress as it was asked. The worker still reads it: this only watches
    its boundary, and, given a `method`, says it read the file that way (a photo's OCR); given
    `keep`, it runs as a statement to keep (S1.3.3.6), read unless `reads` is off, as Settings ›
    Imports' statement reading may be."""
    from moolakata.documents import reading

    now = {"asked": [], "method": None}

    class Watched(reading.Worker):
        def read(self, data, media, limit=reading.TIME_LIMIT, pages=None, *, user, check=False):
            job = now["job"]
            now["asked"].append((limit, pages, user, job.state, job.progress))
            got = super().read(data, media, limit, pages, user=user, check=check)
            if now["method"] and got[0] == "ok":
                got = (*got[:2], now["method"], *got[3:])
            return got

    monkeypatch.setattr(reading, "Worker", Watched)

    def statement(
        user_id: str,
        account_id: str,
        text: str,
        method: str | None = None,
        keep: bool = False,
        reads: bool = True,
    ):
        now["job"], now["asked"], now["method"] = server.jobs.create("import", user_id), [], method
        data = text_pdf(text.splitlines())
        if keep:
            # To keep, as the upload's route runs it with Settings' reading as given.
            imports._run_keep(
                server, now["job"], account_id, user_id, data, "s.pdf", "application/pdf", reads
            )
        else:
            imports._run_statement(
                server, now["job"], account_id, user_id, data, "s.pdf", "application/pdf"
            )
        return now["job"], now["asked"]

    return statement


def test_a_statement_to_keep_is_read_for_its_period_and_kept_as_it_was_read(
    server, jane, statement
):
    """S1.3.3.6: a statement to keep is read in a worker as one to import is, its job running
    while it is; the job's answer is what the person checks before keeping it: the period and
    institution read, that it was read, its file's name and the account it goes on. Kept, its
    document holds the text as the reader read it (here a scan's OCR), and its import is listed
    under the file's name."""
    from moolakata.documents import ocr, reading

    a = new_account(jane, institution="UMB Bank")
    me = a["ownerId"]
    job, asked = statement(me, a["id"], UMB, method="ocr", keep=True)
    assert asked == [(reading.STATEMENT_TIME_LIMIT, ocr.STATEMENT_PAGES, me, "running", 0.1)]
    assert (job.state, job.progress, job.error) == ("done", 1.0, None)
    found = job.result
    assert found == {
        "keep": True,
        "uploadId": found["uploadId"],
        "fileName": "s.pdf",
        "read": True,
        "periodStart": "2026-09-01",
        "periodEnd": "2026-09-30",
        "institution": "UMB Bank, n.a.",
        "accountId": a["id"],
    }
    r = jane.post(
        f"/ui/api/imports/{found['uploadId']}/keep",
        json={"periodStart": "2026-09-01", "periodEnd": "2026-09-30"},
    )
    assert r.status_code == 200, r.text
    rc = jane.get(f"/ui/api/documents/{r.json()['result']['documentId']}").json()
    # The reader gives each line with its runs of spaces as one.
    read = "\n".join(" ".join(x.split()) for x in UMB.splitlines())
    assert (rc["readStatus"], rc["readMethod"], rc["text"]) == ("read", "ocr", read)
    listed = jane.get(f"/ui/api/accounts/{a['id']}/imports").json()["items"]
    assert [(x["format"], x["fileName"]) for x in listed] == [("kept", "s.pdf")]


def test_a_statement_to_keep_with_reading_off_is_kept_unread_for_the_period_typed(
    server, jane, statement
):
    """S1.3.3.6: with Settings › Imports' statement reading off, a statement to keep isn't read:
    no worker is asked, and its job's answer says it wasn't read, with no period or
    institution, for the person to type the period. Kept, its document is not read and waits
    for no reader (`off`)."""
    a = new_account(jane, institution="UMB Bank")
    job, asked = statement(a["ownerId"], a["id"], UMB, keep=True, reads=False)
    assert asked == []
    assert (job.state, job.progress, job.error) == ("done", 1.0, None)
    found = job.result
    assert found == {
        "keep": True,
        "uploadId": found["uploadId"],
        "fileName": "s.pdf",
        "read": False,
        "periodStart": None,
        "periodEnd": None,
        "institution": None,
        "accountId": a["id"],
    }
    r = jane.post(
        f"/ui/api/imports/{found['uploadId']}/keep",
        json={"periodStart": "2026-09-01", "periodEnd": "2026-09-30"},
    )
    assert r.status_code == 200, r.text
    rc = jane.get(f"/ui/api/documents/{r.json()['result']['documentId']}").json()
    assert (rc["readStatus"], rc["readMethod"], rc["text"]) == ("off", None, None)


def _held_as(held: imports.Held) -> tuple:
    """Whose an upload held for its check is, by what name, and what was read of it how."""
    return held.accountId, held.userId, held.fileName, held.lines, held.method


def test_a_card_statement_with_no_period_is_read_dated_by_today_and_on_the_cards_side(
    server, jane, statement, monkeypatch
):
    """S1.3.3.2, S9.8.4.2: a statement is read in a worker told whose file it is, with a
    statement's time and pages; a card's lines and balances are turned to the account's side; a
    statement naming no period has the dates of its lines, which take today's year; each line
    says how sure its sign is and whether the account already holds it, a transaction in
    another account being none of its own (S1.3.3.3)."""
    from decimal import Decimal

    from test_accounts import add
    from test_statements import CARD

    from moolakata.documents import ocr, reading

    monkeypatch.setattr(clock, "_fixed", dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    card = new_account(jane, name="Card", type="credit-card", institution="Example Card Co")
    checking = new_account(jane, name="Checking", mask="1111")
    add(jane, card["id"], "-142.18", day="2026-08-31")
    add(jane, checking["id"], "1203.11", day="2026-09-05")
    text = "\n".join(x for x in CARD.splitlines() if not x.startswith("Opening/Closing"))
    job, asked = statement(card["ownerId"], card["id"], text)
    me = card["ownerId"]
    assert asked == [(reading.STATEMENT_TIME_LIMIT, ocr.STATEMENT_PAGES, me, "running", 0.1)]
    assert (job.state, job.progress, job.error) == ("done", 1.0, None)
    assert job.result == {
        "needsReview": True,
        "uploadId": job.result["uploadId"],
        "fileName": "s.pdf",
        "method": "text",
        "learned": False,
        "accountId": card["id"],
        "loanStart": None,
        "institution": "Example Card Co",
        "periodStart": "2026-08-31",
        "periodEnd": "2026-09-12",
        "opening": Decimal("-1203.11"),
        "closing": Decimal("-842.50"),
        "rows": [
            {
                "date": "2026-08-31",
                "description": "KROGER #412",
                "amount": Decimal("-142.18"),
                "confidence": 60,
                "present": True,
                "ignored": None,
            },
            {
                "date": "2026-09-05",
                "description": "PAYMENT THANK YOU",
                "amount": Decimal("1203.11"),
                "confidence": 92,
                "present": False,
                "ignored": None,
            },
            {
                "date": "2026-09-12",
                "description": "DELTA AIR",
                "amount": Decimal("-700.32"),
                "confidence": 60,
                "present": False,
                "ignored": None,
            },
        ],
    }
    held = imports._held[job.result["uploadId"]]
    assert _held_as(held) == (card["id"], me, "s.pdf", text.splitlines(), "text")
    assert [r.description for r in held.statement.rows] == [
        "KROGER #412", "PAYMENT THANK YOU", "DELTA AIR"
    ]  # fmt: skip


def test_a_part_of_no_lines_in_a_statement_naming_no_period_has_none(
    server, jane, statement, monkeypatch
):
    """S1.3.3.5: each part of a statement of several accounts is dated by the whole's period,
    else by its own lines; a part with no lines in a statement naming no period has none. The
    whole is held, by its name and as it was read, for its parts to be checked."""
    monkeypatch.setattr(clock, "_fixed", dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    checking = new_account(jane, name="Free Checking", institution="UMB Bank")
    lines = [
        "UMB Bank, n.a.",
        "Free Checking Account Number XXXXXX4821",
        "Deposits and Other Credits",
        "09/15 ACME CORP PAYROLL 2,000.00",
        "Savings Account Number XXXXXX9030",
        "Nothing happened.",
    ]
    job, _ = statement(checking["ownerId"], checking["id"], "\n".join(lines))
    assert job.state == "done", job.error
    got = [
        (p["last4"], p["periodStart"], p["periodEnd"], len(p["rows"])) for p in job.result["parts"]
    ]
    assert got == [("4821", "2026-09-15", "2026-09-15", 1), ("9030", None, None, 0)]
    assert (job.result["fileName"], job.result["method"]) == ("s.pdf", "text")
    held = imports._held[job.result["uploadId"]]
    me = checking["ownerId"]
    assert _held_as(held) == (checking["id"], me, "s.pdf", lines, "text")


def test_a_statement_of_several_accounts_offers_each_part_to_the_accounts_it_could_fill(
    server, jane, statement
):
    """S1.3.3.5: each part of a statement of several accounts goes to the one account whose
    last four digits its header shows, else to one the person chooses among those, by name,
    that keep statements and they may write (S1.11): never cash on hand, whatever its digits.
    Each part is read as a statement of its own (named by the whole's institution where neither
    it nor its account names one), its lines marked as already in its account or not
    (S1.3.3.3), and the whole is held, with the first part's parse and each part's, for its
    check."""
    from decimal import Decimal

    from test_accounts import add

    upload_to = new_account(jane, name="Nameless", institution=None, mask="5555")
    checking = new_account(jane, name="Free Checking", institution="UMB Bank", mask="4821")
    savings = new_account(jane, name="Savings", type="savings", institution="UMB Bank", mask="1111")
    new_account(jane, name="Wallet", type="cash", institution=None, mask="9030")
    add(jane, checking["id"], "2000.00", day="2026-09-15")
    me = upload_to["ownerId"]
    job, _ = statement(me, upload_to["id"], COMBINED)
    assert (job.state, job.progress, job.error) == ("done", 1.0, None)

    def row(day: str, description: str, amount: str, present: bool = False) -> dict:
        return {
            "date": day,
            "description": description,
            "amount": Decimal(amount),
            "confidence": 88,
            "present": present,
            "ignored": None,
        }

    def offered(*accounts: dict) -> list[dict]:
        return [{"id": a["id"], "name": a["name"], "mask": a["mask"]} for a in accounts]

    assert job.result == {
        "needsReview": True,
        "uploadId": job.result["uploadId"],
        "fileName": "s.pdf",
        "method": "text",
        "accountId": upload_to["id"],
        "parts": [
            {
                "index": 0,
                "last4": "4821",
                "header": "Free Checking Account Number XXXXXX4821",
                "lineCount": 11,
                "accountId": checking["id"],
                "candidates": offered(checking),
                "institution": "UMB Bank",
                "periodStart": "2026-09-01",
                "periodEnd": "2026-09-30",
                "opening": Decimal("1000.00"),
                "closing": Decimal("1500.00"),
                "rows": [
                    row("2026-09-15", "ACME CORP PAYROLL", "2000.00", present=True),
                    row("2026-09-20", "ONLINE TRANSFER TO SAVINGS", "-1500.00"),
                ],
            },
            {
                "index": 1,
                "last4": "9030",
                "header": "Savings Account Number XXXXXX9030",
                "lineCount": 6,
                "accountId": None,
                "candidates": offered(checking, upload_to, savings),
                "institution": "UMB Bank, n.a.",
                "periodStart": "2026-09-01",
                "periodEnd": "2026-09-30",
                "opening": Decimal("10000.00"),
                "closing": Decimal("11502.10"),
                "rows": [
                    row("2026-09-20", "ONLINE TRANSFER FROM CHECKING", "1500.00"),
                    row("2026-09-30", "INTEREST PAID", "2.10"),
                ],
            },
        ],
    }
    held = imports._held[job.result["uploadId"]]
    # The reader gives each line with its runs of spaces as one.
    read = [" ".join(x.split()) for x in COMBINED.splitlines()]
    assert _held_as(held) == (upload_to["id"], me, "s.pdf", read, "text")
    assert [[r.description for r in p.rows] for p in held.parts] == [
        ["ACME CORP PAYROLL", "ONLINE TRANSFER TO SAVINGS"],
        ["ONLINE TRANSFER FROM CHECKING", "INTEREST PAID"],
    ]
    assert held.statement is held.parts[0]
    assert held.decisions == {}


def test_a_part_of_a_statement_of_several_accounts_is_named_by_the_statements_institution(
    server, jane, statement
):
    """S1.3.3.5, S1.3.3.4: each part is read as a statement of its own from the institution the
    whole names, and what is learned of its layout is kept under that institution, to be found
    for the next statement from it. A page's header repeating the bank's name (*UMB Bank, n.a.
    Page 2 of 3*) near a part's top is no institution of its own: kept under it, a layout would
    not be found again (#730)."""
    checking = new_account(jane, name="Free Checking", institution=None, mask="4821")
    job, _ = statement(checking["ownerId"], checking["id"], COMBINED)
    assert job.state == "done"
    assert [p["institution"] for p in job.result["parts"]] == ["UMB Bank, n.a."] * 2


def test_a_statement_with_no_lines_is_held_to_be_kept_naming_its_period_or_none(
    server, jane, statement
):
    """S1.3.3.6: a statement in which no transactions are found fails as empty, in its words,
    and is held as it was read, under its name and its person's, to be kept if they like; its
    period is the one it names, none when it names none."""
    a = new_account(jane, institution="UMB Bank")
    me = a["ownerId"]
    lines = ["UMB Bank, n.a.", "Nothing happened."]
    job, _ = statement(me, a["id"], "\n".join(lines))
    assert (job.state, job.progress, job.result) == ("failed", 0.1, None)
    assert job.error == {
        "code": "statement-empty",
        "message": imports.EMPTY,
        "uploadId": job.error["uploadId"],
        "fileName": "s.pdf",
        "periodStart": None,
        "periodEnd": None,
    }
    held = imports._held[job.error["uploadId"]]
    assert _held_as(held) == (a["id"], me, "s.pdf", lines, "text")
    assert held.statement is None


@pytest.mark.parametrize(
    "text, line",
    [
        (UMB.replace("09/22 DUKE ENERGY 188.40", "09/22 DUKE ENERGY -188.40 CR"),
         "09/22 DUKE ENERGY -188.40 CR"),
        (COMBINED.replace("09/30 INTEREST PAID 2.10", "09/30 INTEREST PAID (2.10) CR"),
         "09/30 INTEREST PAID (2.10) CR"),
    ],
    ids=["one-account", "several-accounts"],
)  # fmt: skip
def test_a_statement_the_reader_refuses_is_offered_to_be_kept_saying_why(
    server, jane, statement, text, line
):
    """S1.3.3.6: a statement refused for what one of its lines says (a minus and CR both,
    S1.3.3.1) can't be read, so it is offered to be kept as it is, as one with no lines is: the
    job fails in the refusal's words, and the statement is held, with its period, to be kept."""
    a = new_account(jane, institution="UMB Bank", mask="4821")
    job, _ = statement(a["ownerId"], a["id"], text)
    amount = line.split(" ", 3)[3]
    assert job.state == "failed"
    assert job.error == {
        "code": "statement-refused",
        "message": f"The line “{line}” cannot be read: {amount} must have a minus or CR, not "
        "both. It can be kept as it is.",
        "uploadId": job.error["uploadId"],
        "fileName": "s.pdf",
        "periodStart": "2026-09-01",
        "periodEnd": "2026-09-30",
    }
    held = imports._held[job.error["uploadId"]]
    assert _held_as(held)[:3] + _held_as(held)[4:] == (a["id"], a["ownerId"], "s.pdf", "text")
    assert line in held.lines and held.statement is None
    period = {"periodStart": "2026-09-01", "periodEnd": "2026-09-30"}
    r = jane.post(f"/ui/api/imports/{job.error['uploadId']}/keep", json=period)
    assert r.status_code == 200, r.text
    assert wait_job(jane, r.json())["state"] == "done"


def test_a_brokerage_statement_is_held_under_its_name_for_its_check(server, jane, statement):
    """S1.3.3.8: a brokerage statement read from its text is held, by its name, for the person
    to check its positions and cash."""
    from test_brokerage import SCHWAB

    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    job, _ = statement(a["ownerId"], a["id"], SCHWAB)
    assert job.state == "done", job.error
    got = job.result
    assert (got["kind"], got["fileName"], got["method"]) == ("brokerage", "s.pdf", "text")
    held = imports._held[got["uploadId"]]
    # The reader gives each line with its runs of spaces as one.
    read = [" ".join(x.split()) for x in SCHWAB.splitlines()]
    assert _held_as(held) == (a["id"], a["ownerId"], "s.pdf", read, "text")


def _instruments(server, *made: tuple) -> dict[str, str]:
    """Instruments MoolaKata knows, as a security's first trade or a price source makes them:
    (symbol, name, class[, CUSIP]) each; their ids by symbol, else by name."""
    from moolakata.store.repos import ledger as repo

    with server.db.tx(unscoped="test") as s:
        return {m[0] or m[1]: repo.instrument(s, *m).id for m in made}


def _bought(c, account_id: str, *buys: tuple) -> None:
    """Buys entered in an account: (symbol, quantity, price, day) each."""
    from decimal import Decimal

    from edits import make

    for sym, qty, price, day in buys:
        amount = (-Decimal(qty) * Decimal(price)).quantize(Decimal("0.01"))
        r = make(
            c,
            "Txn",
            accountId=account_id,
            date=day,
            kind="buy",
            symbol=sym,
            quantity=qty,
            price=price,
            amount=str(amount),
        )
        assert r.status_code == 200, r.text


def _ignoring(server, owner_id: str, institution: str, *starts: str) -> None:
    """What a person asked to be ignored on their brokerage statements from an institution, as
    a statement's save keeps it (S1.3.3.4)."""
    import json

    from moolakata import ids as idgen
    from moolakata.importers import brokerage
    from moolakata.store.entities.accounts import StatementLayout

    with server.db.tx(unscoped="test") as s:
        s.add(
            StatementLayout(
                id=idgen.new_id("Lyout"),
                ownerId=owner_id,
                institution=institution,
                layout=json.dumps(brokerage.learn(None, list(starts))),
            )
        )


def test_a_brokerage_photo_is_held_to_be_kept_naming_its_period_or_none(server, jane, statement):
    """S1.3.3.8, S1.3.3.6: a photo or scan of a brokerage statement isn't read, its tables not
    surviving OCR reliably: its job fails in words saying so, and it is held as it was read,
    under its name and its person's, to be kept if they like; its period is the one it names,
    none when it names none."""
    from test_brokerage import EMPOWER

    a = new_account(jane, name="Acme 401(k)", type="401k", institution="Empower")
    me = a["ownerId"]
    lines = [x for x in EMPOWER.splitlines() if not x.startswith("Statement Period")]
    job, _ = statement(me, a["id"], "\n".join(lines), method="ocr")
    assert (job.state, job.progress, job.result) == ("failed", 0.1, None)
    assert job.error == {
        "code": "brokerage-photo",
        "message": "A photo of a brokerage statement is not read: its tables do not survive OCR "
        "reliably. Upload the PDF to have it read, or keep this one.",
        "uploadId": job.error["uploadId"],
        "fileName": "s.pdf",
        "periodStart": None,
        "periodEnd": None,
    }
    held = imports._held[job.error["uploadId"]]
    # The reader gives each line with its runs of spaces as one.
    read = [" ".join(x.split()) for x in lines]
    assert _held_as(held) == (a["id"], me, "s.pdf", read, "ocr")
    assert held.statement is None


def test_a_brokerage_statement_is_read_for_its_check_against_what_the_account_holds(
    server, jane, statement, monkeypatch
):
    """S1.3.3.8: a brokerage statement is read with what its owner asked to ignore on their
    statements from its institution (S1.3.3.4), and named by the institution it names. Its
    summary and the totals of its cash lines are shown, its positions each beside what the
    account held on the period's last day (never since), a difference its own trade lines
    account for pointed at; the cash line is checked against the account's cash and matched to
    no instrument, whatever its symbol. Its activity is marked as already in the account or
    not (S1.3.3.3), and it is held, as read and parsed, for the person's check."""
    from decimal import Decimal as D

    from test_accounts import add
    from test_brokerage import SCHWAB

    monkeypatch.setattr(clock, "_fixed", dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    me = a["ownerId"]
    ids = _instruments(
        server,
        ("AAPL", "Apple Inc", "equity"),
        ("VTI", "Vanguard Total Stock Market ETF", "etf"),
        ("SCHD", "Schwab US Dividend Equity ETF", "etf"),
        # The sweep fund is an instrument too, priced as any fund is.
        ("SWVXX", "Schwab Value Advantage Money Fund", "mutual-fund"),
    )
    _ignoring(server, me, "Schwab", "Deposit MoneyLink")
    add(jane, a["id"], "145000.00", day="2026-01-02", payee="Opening deposit")
    # AAPL short by the buy on the 12th (a buy since the period's end is no matter), SCHD
    # short by the reinvestment; the deposit is there.
    _bought(
        jane,
        a["id"],
        ("AAPL", "140", "180.00", "2026-01-05"),
        ("VTI", "412", "240.00", "2026-01-05"),
        ("SCHD", "598.1020", "26.00", "2026-01-05"),
        ("AAPL", "5", "250.00", "2026-10-05"),
    )
    add(jane, a["id"], "1500.00", day="2026-09-15", payee="MoneyLink Transfer")
    job, _ = statement(me, a["id"], SCHWAB)
    assert (job.state, job.progress, job.error) == ("done", 1.0, None)

    def position(label, symbol, figures, cash, held, held_basis, hint=None) -> dict:
        quantity, price, value, basis = (D(x) if x else None for x in figures)
        return {
            "label": label,
            "symbol": symbol,
            "instrumentId": None if cash else ids[symbol],
            "quantity": quantity,
            "price": price,
            "marketValue": value,
            "costBasis": basis,
            "cash": cash,
            "held": D(held),
            "heldBasis": D(held_basis) if held_basis else None,
            "difference": quantity - D(held),
            "hint": hint,
        }

    def line(day, description, amount, kind, symbol=None, trade=(), present=False, ignored=None):
        quantity, price = (D(x) for x in trade) if trade else (None, None)
        return {
            "date": day,
            "description": description,
            "amount": D(amount),
            "kind": kind,
            "notRead": kind == "trade",
            "symbol": symbol,
            "quantity": quantity,
            "price": price,
            "present": present,
            "ignored": ignored,
        }

    assert job.result == {
        "needsReview": True,
        "kind": "brokerage",
        "uploadId": job.result["uploadId"],
        "fileName": "s.pdf",
        "method": "text",
        "accountId": a["id"],
        "institution": "Charles Schwab & Co., Inc.",
        "periodStart": "2026-09-01",
        "periodEnd": "2026-09-30",
        "summary": {
            "starting": D("241380.12"),
            "ending": D("246550.65"),
            "deposits": D("1500.00"),
            "withdrawals": D("0.00"),
            "income": D("412.87"),
            "change": D("3257.66"),
        },
        "totals": {"deposits": D("1500.00"), "withdrawals": D(0), "income": D("93.60")},
        "snapshot": False,
        "positions": [
            position(
                "AAPL APPLE INC",
                "AAPL",
                ("150.0000", "254.74", "38210.50", "26104.00"),
                False,
                "140",
                "25200.00",
                "the Sep 12 purchase of 10.0000 is not entered yet",
            ),
            position(
                "VTI VANGUARD TOTAL STOCK MARKET ETF",
                "VTI",
                ("412.0000", "303.74", "125140.88", "98410.00"),
                False,
                "412",
                "98880.00",
            ),
            position(
                "SCHD SCHWAB US DIVIDEND EQUITY ETF",
                "SCHD",
                ("603.2140", "28.72", "17322.11", "15901.22"),
                False,
                "598.102",
                "15550.65",
                "the Sep 24 reinvestment of 5.1120 is not entered yet",
            ),
            # The cash on the period's last day: the deposits less the buys before it.
            position(
                "SWVXX SCHWAB VALUE ADVANTAGE MONEY INV",
                "SWVXX",
                ("6214.33", "1", "6214.33", None),
                True,
                "6869.35",
                None,
            ),
        ],
        "activity": [
            line("2026-09-12", "Buy AAPL APPLE INC", "-2389.10", "trade", "AAPL",
                 ("10.0000", "238.91")),
            line("2026-09-15", "Deposit MoneyLink Transfer from Joint Household", "1500.00",
                 "deposit", present=True, ignored="deposit moneylink"),
            line("2026-09-24", "Dividend SCHD SCHWAB US DIVIDEND EQUITY ETF", "87.42",
                 "dividend", "SCHD"),
            line("2026-09-24", "Reinvest Shares SCHD SCHWAB US DIVIDEND EQUITY ETF", "-87.42",
                 "trade", "SCHD", ("5.1120", "17.10")),
            line("2026-09-30", "Interest Bank Interest SWVXX", "6.18", "interest"),
        ],
    }  # fmt: skip
    held = imports._held[job.result["uploadId"]]
    # The reader gives each line with its runs of spaces as one.
    read = [" ".join(x.split()) for x in SCHWAB.splitlines()]
    assert _held_as(held) == (a["id"], me, "s.pdf", read, "text")
    assert [x.description for x in held.statement.activity] == [
        x["description"] for x in job.result["activity"]
    ]


TRADES = """Charles Schwab & Co., Inc.
Statement Period: September 1-30, 2026
Ending Value $60,000.00
Positions - Equities
AAPL APPLE INC 140.0000 250.00 35,000.00
MSFT MICROSOFT CORP 60.0000 400.00 24,000.00
NVDA NVIDIA CORP 20.0000 50.00 1,000.00
Transaction Detail
09/12 Sell AAPL APPLE INC 10.0000 238.91 2,389.10
09/20 Stock split MSFT MICROSOFT CORP 10.0000 0.00 0.00
09/22 Buy NVDA NVIDIA CORP (1,000.00)
"""


def test_a_difference_is_pointed_at_only_by_a_trade_line_of_its_quantity(server, jane, statement):
    """S1.3.3.8.2: a difference the statement's own trade lines account for is pointed at, a
    sale taking away what a purchase adds; a corporate action is no trade, and a trade line
    whose quantity isn't read accounts for nothing."""
    from decimal import Decimal as D

    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution="Schwab")
    _bought(
        jane,
        a["id"],
        ("AAPL", "150", "180.00", "2026-01-05"),
        ("MSFT", "50", "300.00", "2026-01-05"),
        ("NVDA", "10", "40.00", "2026-01-05"),
    )
    job, _ = statement(a["ownerId"], a["id"], TRADES)
    assert job.state == "done", job.error
    got = [(p["symbol"], p["difference"], p["hint"]) for p in job.result["positions"]]
    assert got == [
        ("AAPL", D("-10.0000"), "the Sep 12 sale of 10.0000 is not entered yet"),
        ("MSFT", D("10.0000"), None),
        ("NVDA", D("10.0000"), None),
    ]
    kinds = [(x["kind"], x["symbol"], x["quantity"]) for x in job.result["activity"]]
    assert kinds == [
        ("trade", "AAPL", D("10.0000")),
        ("corporate-action", "MSFT", D("10.0000")),
        ("trade", "NVDA", None),
    ]


def test_a_brokerage_statement_naming_no_institution_or_period_takes_its_accounts_and_lines(
    server, jane, statement, monkeypatch
):
    """S1.3.3.8: a statement naming no institution is named by its account's; one naming no
    period is dated by its activity, its days in today's year. A position is matched by its
    CUSIP, or by a fund's name (S1.3.3.8.2); the cash line by nothing."""
    from test_brokerage import PLAIN

    monkeypatch.setattr(clock, "_fixed", dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    a = new_account(jane, name="Brokerage", type="brokerage", institution="Example Brokerage")
    ids = _instruments(
        server,
        ("VTI", "Vanguard Total Stock Market ETF", "etf", "922908769"),
        ("BND", "Bond Fund", "mutual-fund"),
        (None, "Money market", "mutual-fund"),
    )
    job, _ = statement(a["ownerId"], a["id"], PLAIN)
    assert job.state == "done", job.error
    got = job.result
    assert (got["institution"], got["periodStart"], got["periodEnd"]) == (
        "Example Brokerage",
        "2026-09-03",
        "2026-09-09",
    )
    assert [(p["label"], p["instrumentId"]) for p in got["positions"]] == [
        ("922908769 VANGUARD TOTAL STOCK MARKET", ids["VTI"]),
        ("Bond Fund", ids["BND"]),
        ("Money market", None),
        ("Vanguard Target Retirement 2045 Fund", None),
    ]


def test_a_plan_statement_naming_no_period_and_no_activity_has_none(
    server, jane, statement, monkeypatch
):
    """S1.3.3.8: a plan statement naming no period and holding no activity is read with none,
    its positions checked against what the plan holds today."""
    from test_brokerage import EMPOWER

    monkeypatch.setattr(clock, "_fixed", dt.datetime(2026, 10, 13, 12, tzinfo=dt.UTC))
    a = new_account(jane, name="Acme 401(k)", type="401k", institution="Empower")
    lines = [x for x in EMPOWER.splitlines() if not x.startswith("Statement Period")]
    job, _ = statement(a["ownerId"], a["id"], "\n".join(lines))
    assert job.state == "done", job.error
    got = job.result
    assert (got["kind"], got["periodStart"], got["periodEnd"], got["snapshot"]) == (
        "brokerage",
        None,
        None,
        True,
    )
    assert [(p["label"], p["held"]) for p in got["positions"]] == [
        ("Vanguard Target Retirement 2045 Trust", None),
        ("Stable Value Fund", None),
    ]


def test_a_brokerage_statement_into_an_account_naming_no_institution_is_read_with_its_layout(
    server, jane
):
    """S1.3.3.8, S1.3.3.4: what a person corrects on a brokerage statement is learned per
    institution, as for banks: into an account naming none, it is kept under the institution
    the statement names, and the next statement from it is read with it (#732)."""
    from test_brokerage import SCHWAB
    from test_statements import _layouts

    a = new_account(jane, name="Individual Brokerage", type="brokerage", institution=None)
    pdf = text_pdf(SCHWAB.splitlines())
    review = _import(jane, a["id"], pdf)["result"]
    body = {
        "periodStart": review["periodStart"],
        "periodEnd": review["periodEnd"],
        "endingValue": review["summary"]["ending"],
        "remember": ["Deposit MoneyLink"],
    }
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/brokerage", json=body)
    assert r.status_code == 200, r.text
    assert [k[1] for k in _layouts(server)] == ["Charles Schwab & Co., Inc."]
    again = _import(jane, a["id"], pdf)["result"]
    assert [x["ignored"] for x in again["activity"]] == [
        None, "deposit moneylink", None, None, None
    ]  # fmt: skip


def test_a_statement_read_by_one_who_only_reads_the_account_holds_nothing(server, statement):
    """S9.6: write access is checked again as a statement is read, as it may have been taken
    away since the upload: nothing is held for one who only reads the account."""
    from test_statements import _shared

    _, _, acct, ids = _shared(server, allow="read", institution="UMB Bank")
    before = set(imports._held)
    job, _ = statement(ids["john"], acct["id"], UMB)
    assert job.state == "failed"
    assert set(imports._held) == before


@pytest.mark.parametrize("keep", [False, True], ids=["read", "keep"])
def test_a_statement_whose_read_breaks_ends_its_job_failed_for_an_admin(
    server, jane, monkeypatch, caplog, keep
):
    """S13.8.7: a statement's job, read to import or to keep, ends however its read stops: one
    that breaks ends failed, in words that send an admin to the log, where it is (#726). The
    reader's worker is the boundary made to break."""
    from moolakata.documents import reading

    def broken(*_args, **_kwargs):
        raise RuntimeError("the worker broke")

    monkeypatch.setattr(reading.Worker, "read", broken)
    a = new_account(jane, institution="UMB Bank")
    job = server.jobs.create("import", a["ownerId"])
    data = text_pdf(UMB.splitlines())
    if keep:
        imports._run_keep(
            server, job, a["id"], a["ownerId"], data, "s.pdf", "application/pdf", True
        )
    else:
        imports._run_statement(server, job, a["id"], a["ownerId"], data, "s.pdf", "application/pdf")
    assert (job.state, job.result, job.error) == (
        "failed",
        None,
        {"code": "import-failed", "message": "The import failed; an admin can find it in the log."},
    )
    assert any(job.id in r.getMessage() and r.exc_info for r in caplog.records)


def test_a_statement_read_refused_write_access_ends_its_job_in_the_refusals_words(server):
    """S13.8.7: long work's job ends and the live stream announces it; a statement read by one
    who can no longer write the account ends failed, in the refusal's words, as an import's
    run does (#726)."""
    from test_statements import _shared

    _, _, acct, ids = _shared(server, allow="read", institution="UMB Bank")
    job = server.jobs.create("import", ids["john"])
    data = text_pdf(UMB.splitlines())
    imports._run_statement(server, job, acct["id"], ids["john"], data, "s.pdf", "application/pdf")
    assert (job.state, job.result) == ("failed", None)
    assert job.error["message"] == "You can read this account but not change it."


def test_a_statement_into_an_account_naming_no_institution_is_known_by_the_one_it_names(
    server, jane
):
    """S1.3.3.4: an account that names no institution takes the one its statement names, and
    what a checked statement teaches is kept under it: the next statement from it is read with
    what was learned, into any of the owner's accounts naming none."""
    nameless = new_account(jane, name="Nameless", institution=None)
    pdf = text_pdf(UMB.splitlines())
    review = _import(jane, nameless["id"], pdf)["result"]
    assert (review["institution"], review["learned"]) == ("UMB Bank, n.a.", False)
    body = _body(review, remember=["Online transfer"])
    r = jane.post(f"/ui/api/imports/{review['uploadId']}/statement", json=body)
    assert r.status_code == 200, r.text
    for account in (nameless, new_account(jane, name="Another", institution=None, mask="1111")):
        again = _import(jane, account["id"], pdf)["result"]
        assert (again["institution"], again["learned"]) == ("UMB Bank, n.a.", True)
        assert [x["ignored"] for x in again["rows"]] == [
            None, None, None, "online transfer", None, None
        ]  # fmt: skip


def test_a_statement_is_read_with_its_accounts_owners_layout_for_its_institution(server):
    """S1.3.3.4: a write sharer's import into the owner's account reads it with what the owner
    learned of the account's institution: never the sharer's own layout for it, nor the owner's
    for another institution."""
    from test_statements import _shared

    from moolakata import ids as idgen
    from moolakata.importers import statements
    from moolakata.store.entities.accounts import StatementLayout

    _, john, acct, ids = _shared(server, institution="UMB Bank")
    learned = statements.learn(None, [], ["Online transfer"], [])

    def layout(owner: str, institution: str) -> None:
        import json

        with server.db.tx(unscoped="test") as s:
            s.add(
                StatementLayout(
                    id=idgen.new_id("Lyout"),
                    ownerId=ids[owner],
                    institution=institution,
                    layout=json.dumps(learned),
                )
            )

    layout("john", "UMB Bank")
    layout("jane", "Other Bank")
    pdf = text_pdf(UMB.splitlines())
    review = _import(john, acct["id"], pdf)["result"]
    assert review["learned"] is False
    assert all(x["ignored"] is None for x in review["rows"])
    layout("jane", "UMB Bank")
    review = _import(john, acct["id"], pdf)["result"]
    assert review["learned"] is True
    assert [x["ignored"] for x in review["rows"]].count("online transfer") == 1


def test_each_transaction_there_answers_for_one_line_of_the_same_date_and_amount():
    """S1.3.3.3: a statement's lines are marked as already in the account by date and amount,
    each transaction there answering for one line only."""
    from collections import Counter
    from decimal import Decimal

    from moolakata.importers.statements import StatementRow

    day, amount = dt.date(2026, 9, 3), Decimal("-5.00")
    rows = [StatementRow(day, "Coffee", amount) for _ in range(3)]
    rows.insert(1, StatementRow(day, "Tea", Decimal("-4.00")))
    assert imports._marked(rows, Counter({(day, amount): 2})) == [True, False, True, False]
    assert imports._marked(rows, Counter()) == [False] * 4


def test_an_import_by_one_made_inactive_since_still_names_them(server, admin_client):
    """R3.14, S1.3: an account's imports list names who made each; an importer made inactive
    since is out of new choices, never out of the record, so the owner still reads their name
    (#766)."""
    from edits import change
    from test_accounts import upload
    from test_statements import _shared

    jane_c, john_c, acct, ids = _shared(server, allow="write", institution="UMB Bank")
    ofx_file = (Path(__file__).parent / "fixtures" / "bank.ofx").read_bytes()
    assert upload(john_c, acct["id"], "bank.ofx", ofx_file)["state"] == "done"
    users = admin_client.get("/ui/api/users").json()["items"]
    john = next(u for u in users if u["id"] == ids["john"])
    assert change(admin_client, "User", john, active=False).status_code == 200
    items = jane_c.get(f"/ui/api/accounts/{acct['id']}/imports").json()["items"]
    assert [(x["fileName"], x["userName"]) for x in items] == [("bank.ofx", "John")]
