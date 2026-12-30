"""Dev mode's linked server (requirements S17.7): doe-parents, linked and active, with its
two users so linked people can be shared with, and what it shares with Jane and John waiting in
its copy, documents of several kinds among it; Candace reads a gift plan here. The copy's access
key is fixed in dev mode only, so its words are known:
`python -m moolakata.dev.seed_links` prints them. Its address is a reserved name that never
resolves, so the hourly exchange, which runs without `--stubs`, reaches nothing."""

import datetime as dt
import hashlib
import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .. import clock, ids
from ..keys import phrase
from ..ledger import types as atypes
from ..links import changes, keys
from ..links.copy import public_of
from ..links.manage import apply_directory
from ..store.entities.links import Link, LinkedItem

DEV_COPY_KEY = hashlib.sha256(b"moolakata dev linked copy").digest()[:16]


def words() -> str:
    return " ".join(phrase.to_words(DEV_COPY_KEY))


def _fixed(label: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(label).digest())


def seed_links(server, s, people: dict) -> None:
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    from ..store.repos import secrets as secret_repo

    # Dev mode's keys are fixed, so the sample data (and the generated mockup) is the same on
    # every run; a real server makes its link key at random (S11.1.3).
    own = _fixed(b"moolakata dev link key")
    secret_repo.put(
        s,
        server.keys.secrets,
        *keys.SECRET,
        keys.b64(own.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())),
        ids.SYSTEM,
    )
    peer = _fixed(b"moolakata dev doe-parents link key")
    link = Link(
        id=ids.new_id("Link"),
        createdById=people["admin"].id,
        state="active",
        role="inviter",
        peerName="doe-parents",
        householdName="Jeremy & Candace",
        householdAvatar=json.dumps({"kind": "initials", "initials": "JC", "color": "c10"}),
        address="https://money.parents.example",
        peerKey=keys.b64(keys.raw_public(peer.public_key())),
        approvedAt=clock.now(),
        approvedById=people["admin"].id,
        lastOkAt=clock.now(),
        pulledAt=clock.now(),
        # On this server's own release, which this server draws with its own code (S11.10.4).
        peerVersion=server.version,
        copyPublicKey=public_of(DEV_COPY_KEY),
        copyKeyAt=clock.now(),
        copyKeyById=people["admin"].id,
        gotUpTo=1,
    )
    s.add(link)
    s.flush()
    apply_directory(
        s,
        link,
        {
            "household": {"serverName": "doe-parents", "name": "Jeremy & Candace"},
            "users": [
                {
                    "id": "User_01m4parentscandace000000a",
                    "username": "candace",
                    "displayName": "Candace Doe",
                    "email": "candace@parents.example",
                    "sex": "female",
                },
                {
                    "id": "User_01m4parentsjeremy0000000b",
                    "username": "jeremy",
                    "displayName": "Jeremy Doe",
                    "email": "jeremy@parents.example",
                    "sex": "male",
                },
            ],
        },
    )
    jane, john = people["jane"].id, people["john"].id
    way = keys.direction(
        keys.fingerprint(keys.raw_public(peer.public_key())),
        keys.fingerprint(keys.raw_public(own.public_key())),
    )
    change = _change(jane, john)
    _documents(server, s, link.id, change, way, jane)
    now = clock.now()
    for it in change["items"]:
        s.add(
            LinkedItem(
                id=ids.new_id("LItem"),
                linkId=link.id,
                remoteId=it["id"],
                kind=it["kind"],
                ownerName=it["ownerName"],
                sharedAt=dt.datetime.fromisoformat(it["sharedAt"]),
                viewers=json.dumps(it["viewers"]),
                createdAt=now,
            )
        )
    s.flush()
    part = changes.seal_part({"upTo": 1, **change}, keys.unb64(public_of(DEV_COPY_KEY)), way)
    _keep(server, link.id, changes.sign(peer, part))
    _reader(s)


def _reader(s) -> None:
    """Candace, at doe-parents, a linked reader of Jane and John's plan for Lisa's birthday,
    with its receipts (S7.8.5)."""
    from sqlalchemy import select

    from ..store.entities.education import GiftPlan, GiftPlanReader, GiftPlanReceiver, Person
    from ..store.entities.users import User

    candace = s.scalars(select(User).where(User.linkId.is_not(None), User.username == "candace"))
    lisa = s.scalars(select(Person).where(Person.name == "Lisa Doe")).one()
    plan = s.scalars(
        select(GiftPlan)
        .join(GiftPlanReceiver, GiftPlanReceiver.planId == GiftPlan.id)
        .where(GiftPlan.occasion == "birthday", GiftPlanReceiver.personId == lisa.id)
    ).one()
    plan.includeReceipts = True
    s.add(GiftPlanReader(planId=plan.id, userId=candace.one().id, createdAt=clock.now()))


# The copy's documents (S11.5.1, S12.10): Joint checking's statement and a receipt on one of its
# transactions, arrived, with another receipt still on its way; and a birth certificate shared
# on its own, filed. Their files are sealed as their source seals them, under fixed seeds, so
# the sample data is the same on every run.
CHECKING = "Acct_01m4parentschecking0000b"
CERTIFICATE = "Docmt_01m4parentscertificate0"


def _documents(server, s, link_id: str, change: dict, way: str, jane: str) -> None:
    """The documents that crossed with the change: each file's entry and its registry's name,
    and the staged blobs of those arrived, recorded as a fetch records them."""
    import base64

    from ..links import sealed
    from ..links.copy import private
    from ..store.entities.links import LinkFile
    from .seed_documents import _bytes, draw

    today = clock.today()
    public = keys.unb64(public_of(DEV_COPY_KEY))
    files_dir = private(server.config.data_dir, link_id, "handoff", "files")

    def thumbnail(img) -> str:
        small = img.copy()
        small.thumbnail((96, 96))
        return "data:image/png;base64," + base64.b64encode(_bytes(small, "PNG")).decode()

    def made(fid, item, name, lines, arrived=True, thumb=False, **meta):
        img = draw(lines)
        data = _bytes(img, "PNG")
        sha = hashlib.sha256(data).hexdigest()
        seed = sealed.seed_of(b"moolakata dev doe-parents files", public, way, fid, sha)
        blob = b"".join(sealed.seal(public, sealed.FILE, way, fid, [data], seed))
        if arrived:
            (files_dir / sealed.staged_name(fid)).write_bytes(blob)
        s.add(
            LinkFile(
                linkId=link_id,
                fileId=fid,
                name=name,
                sealedLength=len(blob),
                sealedSha256=hashlib.sha256(blob).hexdigest(),
                listedUpTo=1,
                missedAt=None if arrived else clock.now(),
            )
        )
        change.setdefault("fetch", []).append(
            {
                "id": fid,
                "name": name,
                "sealedLength": len(blob),
                "sealedSha256": hashlib.sha256(blob).hexdigest(),
            }
        )
        change.setdefault("files", []).append(
            {
                "id": fid,
                "itemId": item,
                "length": len(data),
                "sha256": sha,
                "thumbnail": thumbnail(img) if thumb else None,
                "meta": {"date": None, "amount": None, "payee": None, "text": None, **meta},
            }
        )

    day = (today - dt.timedelta(days=2)).isoformat()
    made("Docmt_01m4parentskroger00001", CHECKING, "IMG_0412.png",
         ["KROGER #0117", day, "", "TOTAL         142.18"], thumb=True, kind="receipt",
         date=day, amount="142.18", payee="Kroger", tags=[],
         transactionId="Txn_01m4parentskroger00001")  # fmt: skip
    month = today.replace(day=1).isoformat()
    made("Docmt_01m4parentsstatement001", CHECKING, "statement.png",
         ["FIFTH THIRD BANK", "Joint checking", f"Statement {month}"], kind="statement",
         date=month, payee="Fifth Third", tags=[])  # fmt: skip
    cvs = (today - dt.timedelta(days=12)).isoformat()
    made("Docmt_01m4parentscvs00000001", CHECKING, "IMG_0398.png",
         ["CVS PHARMACY", cvs, "", "TOTAL          36.20"], arrived=False, kind="receipt",
         date=cvs, amount="36.20", payee="CVS Pharmacy", tags=[],
         transactionId="Txn_01m4parentscvs00000001")  # fmt: skip
    made(CERTIFICATE, CERTIFICATE, "birth-certificate.png",
         ["CERTIFICATE OF BIRTH", "Candace Marie Doe"], kind="certificate",
         payee="Birth certificate", tags=[])  # fmt: skip
    shared = (clock.now() - dt.timedelta(days=30)).isoformat()
    change["items"].append(
        {
            "id": CERTIFICATE,
            "kind": "document",
            "name": "birth-certificate.png",
            "ownerName": "Candace Doe",
            "sharedAt": shared,
            "viewers": [jane],
            "includeReceipts": False,
            "version": 1,
        }
    )


def _keep(server, link_id: str, change: dict) -> None:
    """The change in the copy's inbox as a pull keeps it (link-protocol.md §4.4)."""
    from ..links.copy import private

    d = private(server.config.data_dir, link_id, "handoff", "inbox")
    changes.keep(d, link_id, "0000000001", change, keys.unb64(public_of(DEV_COPY_KEY)))


def _months(n: int, end: float, start: float) -> list[dict]:
    today = clock.today().replace(day=1)
    out = []
    for i in range(n):
        y, m = divmod(today.month - 1 - (n - 1 - i), 12)
        day = dt.date(today.year + y, m + 1, 1)
        out.append({"date": day.isoformat(), "value": f"{start + (end - start) * i / (n - 1):.2f}"})
    return out


def _projection(pid: str) -> tuple[dict, dict]:
    """A retirement projection Candace shares, active and on track: its row, and its detail
    with its fan, its answer and its tracking, as her server worked them out (S12.10.3.4)."""
    year = clock.today().year
    years = list(range(year, year + 25))
    start, spend = 412880.0, 20000.0
    median, v = [], start
    for i in range(len(years)):
        v = v if i == 0 else v * 1.055 - spend * 1.025**i
        median.append(round(v, 2))
    fan = {
        str(k): [round(m * (1 + w * (i**0.5) * 0.1), 2) for i, m in enumerate(median)]
        for k, w in ((10, -1.5), (25, -0.7), (50, 0), (75, 0.9), (90, 2.0))
    }
    real = {k: [round(x / 1.025**i, 2) for i, x in enumerate(v)] for k, v in fan.items()}
    months = _months(9, 412880, 404100)
    row = {
        "id": pid,
        "name": "Retirement income",
        "goal": "retirement",
        "active": True,
        "ownerName": "Candace Doe",
        "builtOnLabel": "Mom's Retirement",
        "headline": "92% chance the money lasts to 95",
        "status": "on track",
    }
    classes = {
        "usStocks": {"return": 7, "volatility": 16},
        "bonds": {"return": 4, "volatility": 6},
        "cash": {"return": 3, "volatility": 1},
    }
    detail = {
        **row,
        "builtOn": {"kind": "accounts", "ids": []},
        "inputs": {"fees": 0.1, "horizonAge": 95},
        "result": {
            "years": years,
            "percentiles": fan,
            "real": real,
            "runs": 1000,
            "seed": 2210,
            "start": "412880.00",
            "weights": {"usStocks": 0.6, "bonds": 0.3, "cash": 0.1},
            "leftOut": [],
            "assumptions": {"classes": classes, "inflation": 2.5},
            "bitcoinModel": "assumption",
            "answer": {
                "kind": "retirement",
                "chance": 0.92,
                "horizonAge": 95,
                "retireYear": year,
                "atRetirement": "412880.00",
            },
        },
        "tracking": {
            "status": "on track",
            "since": months[0]["date"],
            "partial": False,
            "points": [[m["date"], m["value"]] for m in months],
            "band": [
                [
                    m["date"],
                    f"{float(months[0]['value']) * (0.97 + i * 0.002):.2f}",
                    f"{float(months[0]['value']) * (1 + i * 0.002):.2f}",
                    f"{float(months[0]['value']) * (1.03 + i * 0.002):.2f}",
                ]
                for i, m in enumerate(months)
            ],
        },
    }
    return row, detail


def _change(jane: str, john: str) -> dict:
    today = clock.today()
    shared = (clock.now() - dt.timedelta(days=30)).isoformat()
    ira, chk, pf, bud, prj, k401 = (
        "Acct_01m4parentsira000000000a",
        CHECKING,
        "Pfol_01m4parentsretirement0c",
        "Budgt_01m4parentshousehold0d",
        "Prjct_01m4parentsincome0000e",
        "Acct_01m4parents401k0000000f",
    )
    prj_row, prj_detail = _projection(prj)

    def item(i, kind, name, viewers):
        return {
            "id": i,
            "kind": kind,
            "name": name,
            "ownerName": "Candace Doe",
            "sharedAt": shared,
            "viewers": viewers,
            "includeReceipts": False,
            "version": 1,
        }

    def row(name, balance, change, typ, label, inst):
        # As the sharing server's Accounts list writes each row, investing or not: the
        # window's Positions reads it (S12.10.3).
        return {
            "investing": atypes.investing(typ),
            "name": name,
            "balance": balance,
            "change": change,
            "type": typ,
            "typeLabel": label,
            "institution": inst,
            "ownerName": "Candace Doe",
        }

    docs = []
    for v in (jane, john):
        docs += [
            {
                "itemId": chk,
                "path": "",
                "viewer": v,
                "body": {
                    "id": chk,
                    **row(
                        "Joint checking",
                        "18420.55",
                        "-1204.10",
                        "checking",
                        "Checking",
                        "Fifth Third",
                    ),
                },
            },
            {
                "itemId": chk,
                "path": f"/accounts/{chk}",
                "viewer": v,
                "body": {
                    "id": chk,
                    **row(
                        "Joint checking",
                        "18420.55",
                        "-1204.10",
                        "checking",
                        "Checking",
                        "Fifth Third",
                    ),
                    "investing": False,
                },
            },
            {
                "itemId": chk,
                "path": f"/accounts/{chk}/series?range=All",
                "viewer": v,
                "body": {"points": _months(24, 18420.55, 16800), "asOf": today.isoformat()},
            },
            {
                "itemId": chk,
                "path": f"/transactions?account={chk}",
                "viewer": v,
                "body": {
                    "items": [
                        {
                            "date": (today - dt.timedelta(days=d)).isoformat(),
                            "payee": p,
                            "amount": a,
                            "kind": "withdrawal" if a.startswith("-") else "deposit",
                            "categoryLabel": c,
                        }
                        for d, p, a, c in (
                            (2, "Kroger", "-142.18", "Food › Groceries"),
                            (5, "Social Security", "2410.00", "Income › Benefits"),
                            (9, "Duke Energy", "-118.40", "Housing › Utilities"),
                            (12, "CVS Pharmacy", "-36.20", "Health › Pharmacy"),
                        )
                    ],
                    "next": None,
                },
            },
        ]
    docs += [
        {
            "itemId": ira,
            "path": "",
            "viewer": jane,
            "body": {
                "id": ira,
                **row(
                    "Mom's Retirement", "412880.00", "3010.00", "ira", "Traditional IRA", "Vanguard"
                ),
            },
        },
        {
            "itemId": ira,
            "path": f"/accounts/{ira}",
            "viewer": jane,
            "body": {
                "id": ira,
                **row(
                    "Mom's Retirement", "412880.00", "3010.00", "ira", "Traditional IRA", "Vanguard"
                ),
                "investing": True,
            },
        },
        {
            "itemId": ira,
            "path": f"/accounts/{ira}/series?range=All",
            "viewer": jane,
            "body": {"points": _months(36, 412880, 351200), "asOf": today.isoformat()},
        },
        {
            "itemId": ira,
            "path": f"/accounts/{ira}/holdings",
            "viewer": jane,
            "body": {
                "cash": "2480.00",
                "total": "412880.00",
                "holdings": [
                    {
                        "symbol": "VTI",
                        "name": "Vanguard Total Stock Market ETF",
                        "quantity": "820",
                        "value": "244196.00",
                        "gain": "61240.00",
                    },
                    {
                        "symbol": "BND",
                        "name": "Vanguard Total Bond Market ETF",
                        "quantity": "1600",
                        "value": "117376.00",
                        "gain": "-2110.00",
                    },
                    {
                        "symbol": "VXUS",
                        "name": "Vanguard Total International Stock ETF",
                        "quantity": "760",
                        "value": "48828.00",
                        "gain": "6904.00",
                    },
                ],
            },
        },
        {
            "itemId": ira,
            "path": f"/transactions?account={ira}",
            "viewer": jane,
            "body": {
                "items": [
                    {
                        "date": (today - dt.timedelta(days=11)).isoformat(),
                        "payee": "Dividend · VTI",
                        "amount": "842.10",
                        "kind": "dividend",
                        "categoryLabel": "Income › Dividends",
                    },
                    {
                        "date": (today - dt.timedelta(days=40)).isoformat(),
                        "payee": "RMD distribution",
                        "amount": "-4200.00",
                        "kind": "withdrawal",
                        "categoryLabel": "",
                    },
                ],
                "next": None,
            },
        },
        {
            "itemId": pf,
            "path": "",
            "viewer": jane,
            "body": {
                "id": pf,
                "name": "Retirement",
                "value": "412880.00",
                "ownerName": "Candace Doe",
            },
        },
        {
            "itemId": pf,
            "path": f"/portfolios/{pf}",
            "viewer": jane,
            "body": {
                "id": pf,
                "name": "Retirement",
                "value": "412880.00",
                "ownerName": "Candace Doe",
                # Built from Candace's IRA, shared with Jane, and her 401(k), which isn't: it
                # is named, its figures left out (S5.1.1, S10.3.4).
                "builtFrom": [
                    {
                        "id": ira,
                        "name": "Mom's Retirement",
                        "type": "ira",
                        "typeLabel": "Traditional IRA",
                        "shared": True,
                    },
                    {
                        "id": k401,
                        "name": "Candace's 401(k)",
                        "type": "401k",
                        "typeLabel": "401(k)",
                        "shared": False,
                    },
                ],
            },
        },
        {
            "itemId": pf,
            "path": f"/portfolios/{pf}/holdings",
            "viewer": jane,
            "body": {
                "cash": "2480.00",
                "total": "412880.00",
                "holdings": [
                    {
                        "symbol": "VTI",
                        "name": "Vanguard Total Stock Market ETF",
                        "value": "244196.00",
                        "weight": "59.1",
                    },
                    {
                        "symbol": "BND",
                        "name": "Vanguard Total Bond Market ETF",
                        "value": "117376.00",
                        "weight": "28.4",
                    },
                    {
                        "symbol": "VXUS",
                        "name": "Vanguard Total International Stock ETF",
                        "value": "48828.00",
                        "weight": "11.8",
                    },
                ],
            },
        },
        {
            "itemId": pf,
            "path": f"/portfolios/{pf}/series?range=All",
            "viewer": jane,
            "body": {
                "points": _months(36, 412880, 351200),
                "benchmark": "VT",
                "twr": "17.6",
                "irr": "17.1",
                "contributed": "0.00",
                "growth": "61680.00",
                "start": "351200.00",
                "end": "412880.00",
            },
        },
        {
            "itemId": pf,
            "path": f"/portfolios/{pf}/returns",
            "viewer": jane,
            # A page, as a list route answers a linked server (S13.8.5): each account's
            # returns shared with Jane, then the portfolio's.
            "body": {
                "items": [
                    {
                        "id": ira,
                        "name": "Mom's Retirement",
                        "periods": {
                            "1M": "1.0",
                            "3M": "3.2",
                            "YTD": "9.9",
                            "1Y": "11.4",
                            "3Y": "7.5",
                        },
                        "empty": [],
                    },
                    {
                        "id": pf,
                        "name": "Retirement",
                        "periods": {
                            "1M": "0.9",
                            "3M": "3.1",
                            "YTD": "9.8",
                            "1Y": "11.2",
                            "3Y": "7.4",
                        },
                        "empty": [],
                    },
                ],
                "total": 2,
                "offset": 0,
                "limit": 100,
            },
        },
        {
            "itemId": bud,
            "path": "",
            "viewer": jane,
            "body": {"id": bud, "name": "Household", "ownerName": "Candace Doe"},
        },
    ]
    rows, totals = _budget(bud, chk, jane, today)
    docs += [
        {"itemId": prj, "path": "", "viewer": jane, "body": prj_row},
        {"itemId": prj, "path": f"/projections/{prj}", "viewer": jane, "body": prj_detail},
    ]
    return {
        "upTo": 1,
        "from": None,
        "asOf": clock.now().isoformat(),
        "full": True,
        "items": [
            item(ira, "account", "Mom's Retirement", [jane]),
            item(chk, "account", "Joint checking", [jane, john]),
            item(pf, "portfolio", "Retirement", [jane]),
            item(bud, "budget", "Household", [jane]),
            item(prj, "projection", "Retirement income", [jane]),
        ],
        "removed": [],
        "rows": rows,
        "totals": totals,
        "docs": docs,
        "docsRemoved": [],
    }


def _budget(bud: str, chk: str, jane: str, today: dt.date) -> tuple[list, list]:
    """The parents' budget as a link brings it (S11.3.1.2): its rows, and the monthly totals of
    its account for Jane, from which the window works its figures out: this month's, and one
    of 18 months back, the plan holding since, which the window's month list opens as its
    source's does (S11.3)."""
    month = today.replace(day=1)
    y, m = divmod(month.year * 12 + month.month - 1 - 18, 12)
    back = dt.date(y, m + 1, 1)
    plan = (("Groceries", "600.00", "-412.80"), ("Utilities", "280.00", "-236.40"),
            ("Health", "150.00", "-186.20"))  # fmt: skip
    cats = {name: f"Cat_01m4parents{name.lower():0<11}"[:30] for name, _, _ in plan}

    def rec(table, key, **row):
        return {"table": table, "itemId": bud, "key": key, "row": {**row, "changeSeq": 1}}

    rows = [
        rec("Budget", bud, id=bud, name="Household", method="tracking", reserves=False,
            moves=False, startMonth=back.isoformat(), version=1, deleted=False),
    ]  # fmt: skip
    for name, amount, _ in plan:
        rows.append(rec("Category", cats[name], id=cats[name], name=name, kind="expense",
                        deleted=False))  # fmt: skip
        line = f"BdgLn_01m4parents{name.lower():0<10}"[:30]
        rows.append(rec("BudgetLine", line, id=line, budgetId=bud, categoryId=cats[name],
                        fromMonth=back.isoformat(), amount=amount, out=False, cadence="month",
                        rollover=False, overspend="carry", deleted=False))  # fmt: skip
    # A move from Groceries to Health, by Candace (S7.11).
    candace, savings = "User_01m4parentscandace0000000", "Acct_01m4parentssavings0000000"
    move = "BdgMv_01m4parentsgroceries0000"
    rows.append(rec("BudgetMove", move, id=move, budgetId=bud, month=month.isoformat(),
                    amount="40.00", fromCategoryId=cats["Groceries"],
                    toCategoryId=cats["Health"], createdById=candace,
                    createdAt=f"{month.isoformat()}T15:00:00+00:00", version=1,
                    deleted=False))  # fmt: skip
    spent = [[cats[name], actual, month.replace(day=3).isoformat()] for name, _, actual in plan]
    figures = {
        "month": month.isoformat(),
        "accounts": [
            {"account": chk, "card": False, "order": 0, "categories": spent, "movedOut": "0",
             "movedIn": "0", "uncategorized": 0, "balance": None, "paid": "0"}
        ],
        # What entered from the parents' savings, which the budget names but doesn't share
        # with Jane: one sum (S7.1.1).
        "moved": [{"account": savings, "amount": "250.00"}],
    }  # fmt: skip
    stamp = {"version": 1, "day": today.isoformat()}

    def total(key, body):
        return {"itemId": bud, "viewer": jane, "key": key, "figures": body, "stamp": stamp}

    # What recurs: the water bill from the joint checking; and from Candace's savings, not
    # shared with Jane, what its series in and its series out come to a month, by its name
    # alone (S7.5.3).
    nxt = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=12)
    recurring = [
        {"payee": "City Water", "accountId": chk, "accountName": "Joint checking",
         "every": "month", "last": month.replace(day=12).isoformat(), "next": nxt.isoformat(),
         "usual": "-64.20", "lastAmount": "-64.20", "count": 18, "missed": False,
         "changed": False},
        {"payee": None, "accountId": savings, "accountName": "Candace's savings",
         "every": "month", "last": None, "next": None, "usual": "12.40", "lastAmount": None,
         "count": None, "missed": False, "changed": False},
        {"payee": None, "accountId": savings, "accountName": "Candace's savings",
         "every": "month", "last": None, "next": None, "usual": "-150.00", "lastAmount": None,
         "count": None, "missed": False, "changed": False},
    ]  # fmt: skip
    old = {
        "month": back.isoformat(),
        "accounts": [
            {"account": chk, "card": False, "order": 0,
             "categories": [[cats["Groceries"], "-321.45", back.replace(day=4).isoformat()]],
             "movedOut": "0", "movedIn": "0", "uncategorized": 0, "balance": None, "paid": "0"}
        ],
    }  # fmt: skip
    return rows, [
        total(f"month:{back.isoformat()[:7]}", old),
        total(f"month:{month.isoformat()[:7]}", figures),
        total(
            "plan",
            {
                "categories": [],
                "elsewhere": {},
                "projections": {},
                "accounts": [
                    {"id": chk, "name": "Joint checking", "type": "checking"},
                    {"id": savings, "name": "Candace's savings", "type": "savings"},
                ],
                "users": {candace: "Candace Doe"},
            },
        ),
        total(
            "recurring", {"items": recurring, "total": len(recurring), "offset": 0, "limit": 100}
        ),
    ]


if __name__ == "__main__":
    print(words())
