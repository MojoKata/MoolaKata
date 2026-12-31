"""Dev mode's projections (requirements S17.7): Jane and John's retirement, active on their
Retirement portfolio, two scenarios beside it (one with a Mix over Time), and a savings target
over the emergency fund."""

import json

from sqlalchemy import select

from .. import clock, exactjson, ids, projections, sharing
from .. import people as household
from ..store.entities.accounts import Account
from ..store.entities.projections import Projection
from ..store.entities.sharing import Portfolio


def seed_projections(s, people: dict) -> None:
    jane, john = people["jane"], people["john"]
    retirement = s.scalars(select(Portfolio).where(Portfolio.name == "Retirement")).first()
    couple = [{"personId": household.of_user(s, u.id).id, "retireAge": 62} for u in (john, jane)]
    base = {
        "contribution": {"taxable": 10000, "deferred": 20000, "growth": 3},
        "withdrawal": {"method": "fixed", "amount": 70000},
        "drawFrom": ["taxable", "deferred", "free"],
        "income": [
            {
                "label": "Jane's Social Security",
                "person": 0,
                "fromAge": 67,
                "monthly": 2900,
                "inflates": True,
                "taxed": 85,
            },
            {
                "label": "John's Social Security",
                "person": 1,
                "fromAge": 67,
                "monthly": 2400,
                "inflates": True,
                "taxed": 85,
            },
        ],
        "horizonAge": 95,
        "fees": 0.1,
    }
    built = (
        {"kind": "portfolio", "id": retirement.id}
        if retirement
        else {"kind": "typed", "taxable": 480000}
    )

    def make(name, goal, inputs, on=built, active=False):
        p = Projection(
            id=ids.new_id("Prjct"),
            ownerId=jane.id,
            name=name,
            goal=goal,
            builtOn=json.dumps(on),
            inputs=json.dumps(inputs),
        )
        s.add(p)
        s.flush()
        if active:
            # Active with its baseline, set together (the table's check).
            base = exactjson.dumps(projections.make_baseline(projections.compute(s, p, jane.id)))
            p.active, p.baseline, p.baselineAt = True, base, clock.now()
        return p

    ret = make("Retire at 62", "retirement", {**base, "people": couple}, active=True)
    make(
        "Retire at 60",
        "retirement",
        {**base, "people": [{**x, "retireAge": 60} for x in couple]},
    )
    # Its mix moving toward bonds as Jane nears 65 (S6.4.3).
    glide = [
        {"date": f"{clock.today().year + 5}-01-01",
         "mix": {"usStocks": 50, "intlStocks": 15, "bonds": 30, "cash": 5}},
        {"age": 65, "person": 1,
         "mix": {"usStocks": 30, "intlStocks": 10, "bonds": 50, "cash": 10}},
    ]  # fmt: skip
    make(
        "Retire at 65",
        "retirement",
        {**base, "people": [{**x, "retireAge": 65} for x in couple], "mixOverTime": glide},
    )
    fund = s.scalars(select(Account).where(Account.name == "Emergency savings")).first()
    if fund is not None:
        make(
            "House deposit",
            "savings",
            {
                "target": 22000,
                "date": f"{clock.today().year + 2}-06-01",
                "monthly": 800,
                "fees": 0.1,
            },
            on={"kind": "accounts", "ids": [fund.id]},
            active=True,
        )
    # John follows the retirement plan with Jane.
    s.add(
        sharing.new_share(
            "projection",
            ret.id,
            "write",
            user_id=john.id,
            by=jane.id,
        )
    )
