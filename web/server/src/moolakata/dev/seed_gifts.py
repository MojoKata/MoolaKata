"""Dev mode's gifts (requirements S17.7): Jane and John's gift plans for Lisa's birthday and
for Christmas with Lisa and Bart, Jane's own for Candace on Mother's Day, her friend John Smith
on Diwali and John at Christmas; gifts from idea to given across this year and last, within
those plans and direct; and one received by Jane and John with its thank-you."""

from decimal import Decimal as D

from sqlalchemy import select

from .. import clock, ids
from ..store.entities.education import (
    Gift,
    GiftBudget,
    GiftPerson,
    GiftPlan,
    GiftPlanGiver,
    GiftPlanReceiver,
    GiftReceiver,
    Person,
)


def seed_gifts(s, people: dict) -> None:
    jane, john = people["jane"], people["john"]
    year = clock.today().year
    now = clock.now()

    def named(name: str) -> Person:
        return s.scalars(select(Person).where(Person.name == name)).one()

    lisa, bart = named("Lisa Doe"), named("Bart Doe")
    candace, jsmith = named("Candace Doe"), named("John Smith")
    him = s.get(Person, john.personId)

    def plan(occasion, receivers, givers, budget=None, each=None, **kw):
        gp = GiftPlan(id=ids.new_id("GfPln"), occasion=occasion, **kw)
        s.add(gp)
        s.flush()
        for p in receivers:
            s.add(GiftPlanReceiver(planId=gp.id, personId=p.id, createdAt=now))
        for u in givers:
            s.add(GiftPlanGiver(planId=gp.id, userId=u.id, createdAt=now))
        if budget is not None:
            s.add(GiftBudget(id=ids.new_id("GfBdg"), planId=gp.id, year=year - 1, amount=D(budget)))
        for p, amount in (each or {}).items():
            s.add(
                GiftBudget(
                    id=ids.new_id("GfBdg"), planId=gp.id, personId=p.id, year=year, amount=D(amount)
                )
            )
        s.flush()
        return gp

    birthday = plan(
        "birthday", [lisa], [jane, john], 300, notes="Loves drawing and horses. Shoe size 1."
    )
    christmas = plan(
        "holiday", [lisa, bart], [jane, john], 400, {lisa: 200, bart: 200}, holiday="christmas"
    )
    mothers = plan("holiday", [candace], [jane], 80, holiday="mothers-day")
    diwali = plan("holiday", [jsmith], [jane], 50, holiday="diwali")
    his = plan("holiday", [him], [jane], 200, holiday="christmas", notes="Size L.")

    def gift(whom, description, status, y=None, cost=None, gp=None, **kw):
        g = Gift(
            id=ids.new_id("Gift"),
            ownerId=kw.pop("by", jane).id,
            planId=gp.id if gp else None,
            description=description,
            status=status,
            occasionYear=y,
            cost=D(cost) if cost else None,
            **kw,
        )
        s.add(g)
        s.flush()
        for p in whom:
            s.add(GiftPerson(giftId=g.id, personId=p.id, createdAt=now))
        return g

    gift([lisa], "Watercolour set", "idea", gp=birthday)
    gift([lisa], "Riding lessons, a block of five", "planned", year, "180", birthday, by=john)
    gift([lisa], "Horse encyclopedia", "idea")
    gift([lisa], "LEGO castle", "given", year - 1, "89.99", birthday)
    gift([lisa], "Art easel", "given", year - 1, "64.00", christmas)
    gift([bart], "Noise-cancelling headphones", "planned", year, "120", christmas)
    gift([bart], "Concert tickets", "given", year, "180.00", occasion="birthday")
    gift([jsmith], "Cookbook", "given", year, "40.00", diwali)
    gift([candace], "Framed photo of Lisa", "given", year, "45.00", mothers)
    gift([him], "Watch strap, brown leather", "planned", year, "120", his)
    gift(
        [lisa, bart],
        "Board game for the family",
        "bought",
        year,
        "39.99",
        christmas,
        store="Target",
    )
    scarf = gift(
        [candace],
        "Wool scarf",
        "received",
        year - 1,
        occasion="holiday:christmas",
        thankYou=True,
    )
    for u in (jane, john):
        s.add(GiftReceiver(giftId=scarf.id, userId=u.id, createdAt=now))
