"""Changes made as a dialog's draft makes them (requirements S13.8.11): one record changed or
deleted through the save, for tests of what a change does rather than of the save itself."""

from decimal import Decimal


def answering(r) -> list[dict]:
    """The confirmation that answers each question a 409 asked by its first answer, as the
    browser sends it (S13.8.11.5)."""
    return [
        {"recordId": a["recordId"], "code": a["code"], "answer": a["answers"][0]["code"]}
        for a in r.json()["confirm"]
    ]


def needs(r) -> bool:
    """Whether a save answered that it needs its questions answered."""
    return r.status_code == 409 and r.json()["code"] == "confirmation-needed"


def _save(c, op: dict, confirm: bool):
    r = c.post("/ui/api/save", json={"ops": [op]})
    if confirm and needs(r):
        r = c.post("/ui/api/save", json={"ops": [op], "confirmation": answering(r)})
    return r


def change(c, entity: str, record: dict, confirm: bool = False, **fields):
    """`record` (as read, with its id and version) with `fields` changed; `confirm` answers
    the questions the change asks."""
    op = {"op": "update", "entity": entity, "id": record["id"], "version": record["version"],
          "fields": fields}  # fmt: skip
    return _save(c, op, confirm)


def remove(c, entity: str, record: dict, confirm: bool = False):
    op = {"op": "delete", "entity": entity, "id": record["id"], "version": record["version"]}
    return _save(c, op, confirm)


def default_set(c) -> dict:
    """The caller's default assumption set (S6.3.2), as /assumptions lists it: no id while they
    keep the one they started with."""
    return next(x for x in c.get("/ui/api/assumptions").json()["sets"] if x["isDefault"])


def saved(r) -> dict:
    """The record a one-op save answered with."""
    assert r.status_code == 200, r.text
    return r.json()["saved"][0]["record"]


def asked(r) -> list[str]:
    """The codes of the questions a save asked."""
    assert needs(r), r.text
    return [a["code"] for a in r.json()["confirm"]]


def edit(c, entity: str, path: str, confirm: bool = False, **fields):
    """`fields` changed on the record its route `path` reads, at the version it has now."""
    return change(c, entity, c.get(path).json(), confirm, **fields)


def drop(c, entity: str, path: str, confirm: bool = False):
    """The record its route `path` reads, deleted at the version it has now."""
    return remove(c, entity, c.get(path).json(), confirm)


def new_id(prefix: str) -> str:
    """An id as the browser makes one, from the server's clock (schema.md §2)."""
    from test_save import made_at

    from moolakata import clock

    return made_at(prefix, clock.now())


def loan_parts(c) -> dict[str, str]:
    """The shipped categories a new loan's split parts start in, as its dialog fills them in
    (S1.9.7.1)."""
    from moolakata.loans import BUDGET_PARTS

    by_key = {x["builtIn"]: x["id"] for x in c.get("/ui/api/categories").json()["items"]}
    return {f: by_key[k] for f, k in BUDGET_PARTS.items()}


def terms(c, account_id: str, **values):
    """A loan's terms set as the account's dialogs set them (S1.9): made when it has none, its
    split's categories the shipped ones as the dialog fills them in, else changed."""
    have = c.get(f"/ui/api/accounts/{account_id}/loan").json()["terms"]
    if have is None:
        op = {"op": "create", "entity": "Loan", "id": new_id("Loan"),
              "fields": {"accountId": account_id, **loan_parts(c), **values}}  # fmt: skip
        return _save(c, op, False)
    return change(c, "Loan", have, **values)


def sell(c, item_id: str, soldOn, proceeds, fees="0"):
    """An item's sale recorded (S1.10.5)."""
    path = f"/ui/api/items/{item_id}"
    return edit(c, "Item", path, soldOn=soldOn, proceeds=proceeds, saleFees=fees)


def plan529(c, account_id: str, **values):
    """A 529's plan set as its Settings set it (S1.8.1): made when it has none, else changed."""
    have = c.get(f"/ui/api/accounts/{account_id}/plan529").json()
    if have["id"] is None:
        op = {"op": "create", "entity": "EdPln", "id": new_id("EdPln"),
              "fields": {"accountId": account_id, **values}}  # fmt: skip
        return _save(c, op, False)
    return change(c, "EdPln", have, **values)


def giving_plan(c, year: int, **values):
    """A year's giving plan set as its dialog sets it (S7.9.1): made when there is none, else
    changed."""
    have = c.get("/ui/api/giving", params={"year": year}).json()["plan"]
    if have is None:
        op = {"op": "create", "entity": "GvPln", "id": new_id("GvPln"),
              "fields": {"year": year, **values}}  # fmt: skip
        return _save(c, op, False)
    return change(c, "GvPln", have, **values)


def wallet(c, account_id: str, text: str, gap_limit: int | None = None):
    """A wallet's keys and addresses set as its account's draft sets them (S1.6.1)."""
    fields = {"walletKeys": text} | ({"gapLimit": gap_limit} if gap_limit else {})
    return edit(c, "Acct", f"/ui/api/accounts/{account_id}", **fields)


def reconcile(c, account_id: str, date: str, balance: str) -> dict:
    """A statement to tick off against (S1.11.6), started as its dialog starts it."""
    fields = {"accountId": account_id, "statementDate": date, "statementBalance": balance}
    op = {"op": "create", "entity": "Recon", "id": new_id("Recon"), "fields": fields}
    return saved(_save(c, op, False))


def share_prefix(kind: str) -> str:
    """The save kind of a shareable kind's shares: its share table's prefix."""
    from moolakata.store.tables.shares import SHARES

    return SHARES[kind].info["prefix"]


def share(c, kind: str, item_id: str, users=None, groups=None, receipts=None, too=False):
    """An item shared as its dialog's draft shares it (S10.4): for each user and group named,
    its grant made, changed or taken away (`none`); Include receipts per linked server; with
    `too`, a portfolio's accounts its people can't see shared at Read in a second save, each
    with the group or person the portfolio is shared with, as the dialog's Share these
    accounts too does. The last save's answer."""
    v = c.get(f"/ui/api/shares/{kind}/{item_id}").json()
    linked = {u["id"]: link["linkId"] for link in v["links"] for u in link["users"]}
    people = v["users"] + [x for g in v["links"] for x in g["users"]]
    have = {("userId", u["id"]): u for u in people}
    have |= {("groupId", g["id"]): g for g in v["groups"]}
    receipts = receipts or {}
    wanted = [(("userId", k), x) for k, x in (users or {}).items()]
    wanted += [(("groupId", k), x) for k, x in (groups or {}).items()]
    for (field, gid), g in have.items():
        if g.get("shareId") and linked.get(gid) in receipts and (field, gid) not in dict(wanted):
            wanted.append(((field, gid), g["allow"]))
    entity = share_prefix(kind)
    ops = []
    for (field, gid), allow in wanted:
        g = have.get((field, gid)) or {}
        rec = {
            "targetId": item_id,
            field: gid,
            "allow": allow,
            "includeReceipts": bool(receipts.get(linked.get(gid), g.get("includeReceipts"))),
        }
        if not g.get("shareId"):
            if allow != "none":
                ops.append({"op": "create", "entity": entity, "id": new_id(entity), "fields": rec})
        elif allow == "none":
            ops.append(
                {"op": "delete", "entity": entity, "id": g["shareId"], "version": g["version"]}
            )
        else:
            fields = {k: rec[k] for k in ("allow", "includeReceipts")}
            ops.append(
                {
                    "op": "update",
                    "entity": entity,
                    "id": g["shareId"],
                    "version": g["version"],
                    "fields": fields,
                }
            )
    r = c.post("/ui/api/save", json={"ops": ops})
    if too and r.status_code == 200:
        v = c.get(f"/ui/api/shares/{kind}/{item_id}").json()
        yours = {a["id"] for a in v["accounts"] if a["yours"]}
        ops = [
            {
                "op": "create",
                "entity": share_prefix("account"),
                "id": new_id(share_prefix("account")),
                "fields": {"targetId": aid, key: to[key], "allow": "read"},
            }
            for to in v["shareToo"]
            for key in ("groupId" if to["groupId"] else "userId",)
            for aid in to["accountIds"]
            if aid in yours
        ]
        if ops:
            r = c.post("/ui/api/save", json={"ops": ops})
    return r


def save_settings(c, values: dict):
    """Settings saved as their sections' drafts save them (S16): each key's record changed, or
    made when it has none. The save's answer: a value its definition refuses names its key."""
    v = c.get("/ui/api/settings").json()
    ops = []
    for key, value in values.items():
        ref = v["records"].get(key)
        if ref:
            op = {"op": "update", "entity": "Setng", "id": ref["id"], "version": ref["version"],
                  "fields": {"value": value}}  # fmt: skip
        else:
            op = {"op": "create", "entity": "Setng", "id": new_id("Setng"),
                  "fields": {"key": key, "value": value}}  # fmt: skip
        ops.append(op)
    return c.post("/ui/api/save", json={"ops": ops})


def tag(c, name: str) -> str:
    """The caller's tag of this name (S2.6): its id, the tag made through the save when new."""
    have = {t["name"]: t["id"] for t in c.get("/ui/api/tags").json()["items"]}
    if name.lower() in have:
        return have[name.lower()]
    op = {"op": "create", "entity": "Tag", "id": new_id("Tag"), "fields": {"name": name}}
    return saved(c.post("/ui/api/save", json={"ops": [op]}))["id"]


# A trade's dialog fills its fees in (0, or $0.65 for an option), and a blank is refused
# (R3.11): a test's trade without them has the 0 typed. One that means a blank sends None.
TRADES = ("buy", "sell", "reinvest", "transfer-in", "transfer-out", "reward", "buy-to-open",
          "sell-to-open", "buy-to-close", "sell-to-close")  # fmt: skip


def _filled(entity: str, fields: dict, c=None) -> dict:
    if entity == "Txn" and fields.get("kind") in TRADES and "fees" not in fields:
        return {**fields, "fees": "0"}
    if (
        entity == "Filng"
        and c is not None
        and "dueDate" not in fields
        and not fields.get("amendsId")
        and fields.get("jurisdiction", "federal") == "federal"
    ):
        # An original federal return's due date as its field's **default** fills it in
        # (R3.11): the book's federal due date. Others are typed by the test.
        book = c.get(f"/ui/api/tax-books/{fields['bookId']}").json()
        return {**fields, "dueDate": book["federalDue"]}
    return fields


def create(c, entity: str, confirm: bool = False, **fields):
    """A record made as a form's draft makes it: an id made the browser's way, through the
    save; the save's answer."""
    fields = _filled(entity, fields, c)
    op = {"op": "create", "entity": entity, "id": new_id(entity), "fields": fields}
    return _save(c, op, confirm)


def attach(c, document_id: str, item_id: str, kind: str = "transaction"):
    """A document attached as its dialog's draft attaches it (S9.3): a link made. The save's
    answer."""
    return create(c, "DcLnk", documentId=document_id, kind=kind, itemId=item_id)


def detach(c, document_id: str, item_id: str):
    """A document's link to `item_id` taken away, as its dialog's draft takes it away."""
    links = c.get(f"/ui/api/documents/{document_id}").json()["links"]
    return remove(c, "DcLnk", next(x for x in links if x["itemId"] == item_id))


def loan_payment(c, loan_id: str, date: str, amount, from_account: str | None = None,
                 transaction: str | None = None, parts: dict | None = None):  # fmt: skip
    """A loan payment as its dialog's draft records it (S1.9.3): the loan's transaction split
    by the schedule (or by `parts`), with its bank half made from `from_account`, or paired
    with the bank `transaction` already recorded. The save's answer."""
    amount = str(amount)
    r = c.get(f"/ui/api/accounts/{loan_id}/loan/split", params={"date": date, "amount": amount})
    # A split refused (a date before the loan starts) leaves the draft its transaction alone,
    # for the save to refuse in its turn.
    split = r.json() if r.status_code == 200 else {"categories": {}}
    values = parts or {k: split[k] for k in split["categories"]}
    txn = {"accountId": loan_id, "date": date, "amount": amount, "payee": "Payment",
           "kind": "transfer" if from_account or transaction else "deposit"}  # fmt: skip
    ops = []
    if from_account:
        name = c.get(f"/ui/api/accounts/{loan_id}").json()["name"]
        bank = {"op": "create", "entity": "Txn", "id": new_id("Txn"),
                "fields": {"accountId": from_account, "date": date, "amount": f"-{amount}",
                           "kind": "transfer", "payee": name}}  # fmt: skip
        ops.append(bank)
        txn["transferWithId"] = bank["id"]
    elif transaction:
        txn["transferWithId"] = transaction
    tid = new_id("Txn")
    ops.insert(0, {"op": "create", "entity": "Txn", "id": tid, "fields": txn})
    for part, value in values.items():
        if Decimal(str(value or 0)):
            ops.append({"op": "create", "entity": "Split", "id": new_id("Split"),
                        "fields": {"transactionId": tid, "amount": str(value),
                                   "categoryId": split["categories"].get(part)}})  # fmt: skip
    return c.post("/ui/api/save", json={"ops": ops})


def option_trade(c, account_id: str, day: str, action: str, underlying: str, right: str,
                 strike, expiry: str, contracts, premium, fees="0", multiplier=None,
                 confirm: bool = False):  # fmt: skip
    """An option trade as its dialog's draft records it (S3.2): a transaction of the trade's
    kind with its contract, its amount the cash the trade comes to. The save's answer."""
    from moolakata import options

    amount = options.cash(action, Decimal(str(contracts)), Decimal(str(premium)),
                          Decimal(str(fees or 0)), int(multiplier or 100))  # fmt: skip
    fields = {"accountId": account_id, "date": day, "kind": action, "symbol": underlying,
              "right": right, "strike": str(strike), "expiry": expiry,
              "quantity": str(contracts), "price": str(premium), "fees": str(fees or 0),
              "amount": str(amount), "multiplier": multiplier}  # fmt: skip
    return create(c, "Txn", confirm, **fields)


class Made:
    """A save that made records, read as the record it was asked to make (`json()`), or as
    the refusal: for tests of what a made record does rather than of the save itself."""

    def __init__(self, r, made_id: str, read=None, parent=None):
        self.r, self.status_code, self.text, self.headers = r, r.status_code, r.text, r.headers
        self._id, self._read, self._parent = made_id, read, parent

    def parent(self):
        """What the record belongs to, as read after: a tax book its filing or document."""
        assert self.status_code == 200, self.text
        return self._parent()

    def json(self):
        if self.status_code != 200:
            return self.r.json()
        record = next(x for x in self.r.json()["saved"] if x["id"] == self._id)["record"]
        return self._read(record) if self._read else record


def instrument(c, symbol: str = "", instrument_id: str = "") -> dict:
    """An instrument by its symbol or id, read from the database as the client's server holds
    it (no screen searches the instruments): its id, symbol and class."""
    from sqlalchemy import select

    from moolakata.store.entities.accounts import Instrument

    with c.app.state.server.db.read(unscoped="test: an instrument") as s:
        i = s.scalars(
            select(Instrument).where(
                Instrument.id == instrument_id if instrument_id else Instrument.symbol == symbol,
                Instrument.deleted.is_(False),
            )
        ).one()
        return {"id": i.id, "symbol": i.symbol, "instrumentClass": i.instrumentClass}


def split(c, account_id: str, date: str, ratio: str, symbol: str = "MSFT") -> Made:
    """A split recorded as Positions records it, a corporate action (S2.4.1), read as its
    transaction (to delete it, its action goes with it), or as the refusal."""
    inst = instrument(c, symbol)
    record_id = new_id("CorpA")
    op = _op(
        "CorpA",
        {
            "accountId": account_id,
            "instrumentId": inst["id"],
            "kind": "split",
            "date": date,
            "ratio": ratio,
        },
        record_id,
    )
    r = c.post("/ui/api/save", json={"ops": [op]})
    return Made(r, record_id, read=lambda action: action["transactions"][0])


def _op(entity: str, fields: dict, record_id: str | None = None) -> dict:
    return {"op": "create", "entity": entity, "id": record_id or new_id(entity), "fields": fields}


def budget_accounts(c, budget: dict, ids: list[str], month: str | None = None, roles=None):
    """The budget's accounts set as its settings dialog sets them (S7.1.7): an account taken
    out from `month` on ends the month before (with no month, it was never counted); one
    added counts from `month` (none: since the budget began). `roles` maps an account to its
    chosen `paidFromId` / `movedFromId`. The save's answer."""
    have = c.get(f"/ui/api/budgets/{budget['id']}/accounts").json()["items"]
    first = month + "-01" if month and len(month) == 7 else month
    ops, counted = [], set()
    for m in have:
        if m["untilMonth"] is not None:
            continue
        if m["accountId"] in ids:
            counted.add(m["accountId"])
            chosen = (roles or {}).get(m["accountId"])
            if chosen:
                ops.append({"op": "update", "entity": "BdgAc", "id": m["id"],
                            "version": m["version"], "fields": {**_bare(m), **chosen}})  # fmt: skip
            continue
        if first is None or (m["fromMonth"] or "") >= first:
            ops.append({"op": "delete", "entity": "BdgAc", "id": m["id"], "version": m["version"]})
        else:
            y, mo = int(first[:4]), int(first[5:7])
            last = f"{y if mo > 1 else y - 1}-{mo - 1 if mo > 1 else 12:02d}-01"
            ops.append({"op": "update", "entity": "BdgAc", "id": m["id"], "version": m["version"],
                        "fields": {**_bare(m), "untilMonth": last}})  # fmt: skip
    for a in ids:
        if a not in counted:
            fields = {"budgetId": budget["id"], "accountId": a, "fromMonth": first,
                      **((roles or {}).get(a) or {})}  # fmt: skip
            ops.append(_op("BdgAc", fields))
    return c.post("/ui/api/save", json={"ops": ops})


def _bare(record: dict) -> dict:
    return {k: v for k, v in record.items() if k not in ("id", "version")}


def make(c, entity: str, confirm: bool = False, **fields) -> Made:
    """A record made as its form's draft makes it, with the records that come with it: a
    transaction's parts (`splits`), a sale's lots picked (`picks`, each a lotId and quantity)
    and tags by name (`tags`), a rule's tags by name, a filing's estimated payments
    (`payments`), a gift plan's new person and occasions."""
    first = new_id(entity)
    before, after, read = [], [], None
    fields = _filled(entity, fields, c)
    if entity in ("Txn", "Rule") and "tags" in fields:
        fields["tagIds"] = [tag(c, name) for name in fields.pop("tags") or []]
    if entity == "Txn":
        after += [_op("Split", {"transactionId": first, **p}) for p in fields.pop("splits", [])]
        after += [_op("LotPk", {"saleId": first, **p}) for p in fields.pop("picks", [])]
    if entity == "Filng":
        after += [_op("EstPy", {"filingId": first, **p}) for p in fields.pop("payments", [])]
    if entity == "Bdgt":
        after += [
            _op("BdgAc", {"budgetId": first, "accountId": a}) for a in fields.pop("accountIds", [])
        ]
    if entity == "GfPln":
        # A person made in the same save (`sex` and the person's fields) is its first receiver;
        # its maker gives in it unless `givers` or `giverGroups` say who does (S7.7.5).
        if "sex" in fields:
            keys = ("name", "sex", "birthMonth", "birthDay", "birthYear", "diedOn", "private",
                    "differentPerson")  # fmt: skip
            person = {k: fields.pop(k) for k in keys if k in fields}
            pid = new_id("Persn")
            before.append(_op("Persn", person, pid))
            fields["receivers"] = [pid, *fields.get("receivers", [])]
        fields.setdefault("occasion", "birthday")
        if "givers" not in fields and "giverGroups" not in fields:
            fields["givers"] = [c.get("/ui/api/session").json()["user"]["id"]]
        from moolakata import clock

        year = fields.pop("budgetYear", None) or clock.today().year
        if "budget" in fields:
            after.append(
                _op("GfBdg", {"planId": first, "year": year, "amount": fields.pop("budget")})
            )
        for b in fields.pop("budgets", []):
            after.append(_op("GfBdg", {"planId": first, "year": year, **b}))

        def read(_record):
            return c.get(f"/ui/api/gift-plans/{first}").json()

    ops = [*before, _op(entity, fields, first), *after]
    r = c.post("/ui/api/save", json={"ops": ops})
    if confirm and needs(r):
        r = c.post("/ui/api/save", json={"ops": ops, "confirmation": answering(r)})
    parent = None
    if "bookId" in fields:
        book = fields["bookId"]

        def parent():
            return c.get(f"/ui/api/tax-books/{book}").json()

    return Made(r, first, read, parent)


def plain(words) -> str:
    """Words that name amounts (S12.3, S17.3.11), as an API answer, a model or Said, written
    out as an export writes them: the table's words, its text."""
    from moolakata.said import Said

    if isinstance(words, str):
        return words
    if isinstance(words, Said):
        return words.plain()
    if isinstance(words, dict):
        return words.get("text") or words.get("message") or ""
    return words.text
