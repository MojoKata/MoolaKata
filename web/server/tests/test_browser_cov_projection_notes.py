"""A retirement's form and the notes under its chart, driven in headless Chromium (requirements
S6): a couple's tax-deferred contribution names whose it is, a New Projection for a couple says
both people; the notes name an account counted with another's RMDs and a holding whose basis is
not known; a Mix over Time point moved between a date
and an age, a share left blank; a projection's own Draw Returns and span cleared again. What a
test makes it takes away again."""

import pytest
from browser import choices, choose, made, picked, signed_in, wait
from edits import change, make, remove, saved
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.xdist_group("cov_projection_notes")]


def _me(h) -> str:
    return h.c.get("/ui/api/profile").json()["personId"]


def _gone(h, kind: str, path: str, *records) -> None:
    for r in records:
        made(remove(h.c, kind, h.c.get(f"/ui/api/{path}/{r['id']}").json(), confirm=True))


def _retire(h, name: str, built: dict, **inputs) -> dict:
    given = {
        "people": [{"personId": _me(h), "retireAge": 62}],
        "contribution": {"taxable": 20000, "growth": 0},
        "horizonAge": 95,
        "fees": 0.1,
        **inputs,
    }
    return made(make(h.c, "Prjct", name=name, goal="retirement", builtOn=built, inputs=given))


def _run(page, problems) -> None:
    page.click('form.card:has(h3:has-text("Inputs")) button:has-text("Run")')
    wait(page, '.toast:has-text("Recomputed")', problems)


def _inputs(h, p) -> dict:
    return h.c.get(f"/ui/api/projections/{p['id']}").json()["inputs"]


TYPED = {"kind": "typed", "taxable": 400000, "allocation": {"usStocks": 60, "bonds": 40}}


def test_a_couples_tax_deferred_contribution_names_whose_it_is(browser, household):
    """S6.5.1: for a couple, the tax-deferred contribution has a Whose, the first person's at
    first; chosen, it is saved with the contributions."""
    h = household
    partner = made(make(h.c, "Persn", name="Contrib partner", sex="male", birthDate="1975-01-01"))
    couple = [{"personId": _me(h), "retireAge": 62}, {"personId": partner["id"], "retireAge": 62}]
    p = _retire(h, "Contribution whose", TYPED, people=couple,
                contribution={"deferred": 10000, "growth": 0})  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}",
                                   "#x-contribution-whose")  # fmt: skip
        assert choices(page, "#x-contribution-whose")[1] == "Contrib partner"
        assert picked(page, "#x-contribution-whose") == "0"
        choose(page, "#x-contribution-whose", "1")
        _run(page, problems)
        assert _inputs(h, p)["contribution"] == {"deferred": 10000, "growth": 0, "whose": 1}
        assert problems == []
        page.close()
    finally:
        _gone(h, "Prjct", "projections", p)
        _gone(h, "Persn", "persons", partner)


def test_a_new_projection_for_a_couple_names_both_and_whose_contribution(browser, household):
    """S6.2.1, S6.5.1: Who offers Me and the partner Profile names; a couple's New Projection
    is both of them, its tax-deferred money and contribution the first person's at first."""
    h = household
    partner = made(make(h.c, "Persn", name="Wed partner", sex="male", birthDate="1976-01-01"))
    made(make(h.c, "Rltn", person1Id=_me(h), person2Id=partner["id"], relation="spouse",
              fromDate="2010-06-01"))  # fmt: skip
    pid = None
    try:
        page, problems = signed_in(browser, h, "/ui/projections",
                                   'button:has-text("New Projection")')  # fmt: skip
        page.click('button:has-text("New Projection")')
        dialog = page.locator(".dialog")
        wait(page, ".dialog #f-name", problems)
        dialog.locator("#f-name").fill("Cov couple plan")
        choose(dialog, "#f-who", "couple")
        expect(dialog.locator("#x-typed-whose")).to_have_count(1)
        assert choices(dialog, "#x-typed-whose")[1] == "Wed partner"
        dialog.get_by_role("button", name="Save", exact=True).click()
        page.wait_for_url("**/ui/projections/Prjct_*")
        pid = page.url.rsplit("/", 1)[1]
        got = h.c.get(f"/ui/api/projections/{pid}").json()
        assert [x["personId"] for x in got["inputs"]["people"]] == [_me(h), partner["id"]]
        assert got["inputs"]["contribution"]["whose"] == 0
        assert problems == []
        page.close()
    finally:
        if pid:
            _gone(h, "Prjct", "projections", {"id": pid})
        for r in h.c.get("/ui/api/relationships").json()["items"]:
            if r["relation"] == "spouse" and "Wed partner" in (r["person1"]["name"],
                                                         r["person2"]["name"]):  # fmt: skip
                made(remove(h.c, "Rltn", r))
        _gone(h, "Persn", "persons", partner)


def test_the_notes_under_the_chart_name_what_they_count(browser, household):
    """S6.5.1, S6.5.2, S6.4.2.5: an IRA of none of its people counts with the first one's
    RMDs; shares moved in without their basis count as all gain, named by their ticker."""
    h = household
    partner = made(make(h.c, "Persn", name="Notes partner", sex="female", birthDate="1970-01-01"))
    ira = made(make(h.c, "Acct", name="Notes IRA", type="ira"))
    brk = made(make(h.c, "Acct", name="Notes brokerage", type="brokerage"))
    made(make(h.c, "Txn", accountId=ira["id"], date="2026-01-05", kind="deposit",
              amount="5000.00"))  # fmt: skip
    made(make(h.c, "Txn", accountId=brk["id"], date="2020-03-02", kind="buy", symbol="VTI",
              quantity="3", price="150.00", amount="-450.00"))  # fmt: skip
    made(make(h.c, "Txn", accountId=brk["id"], date="2026-09-02", kind="transfer-in",
              symbol="VTI", quantity="4", amount="0"))  # fmt: skip
    built = {"kind": "accounts", "ids": [ira["id"], brk["id"]]}
    p = _retire(h, "Notes", built, people=[{"personId": partner["id"], "retireAge": 62}])
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}",
                                   '[data-help="counted-with-rmds"]')  # fmt: skip
        expect(page.locator('[data-help="counted-with-rmds"]')).to_have_text(
            "Notes IRA: counted with Notes partner's RMDs"
        )
        expect(page.locator('[data-help="basis-not-known"]')).to_have_text(
            "Basis not known: VTI in Notes brokerage counted as all gain"
        )
        assert problems == []
        page.close()
    finally:
        _gone(h, "Prjct", "projections", p)
        _gone(h, "Acct", "accounts", ira, brk)
        _gone(h, "Persn", "persons", partner)


def test_a_point_moves_between_a_date_and_an_age_and_a_blank_share_is_none(browser, household):
    """S6.4.3: a point at a person's age moved to a date keeps its mix, a share left blank is
    none and left out; an education goal's point is at its beneficiary's age."""
    h = household
    mix = [{"age": 70, "person": 0, "mix": {"usStocks": 50, "bonds": 50}}]
    p = _retire(h, "Point moves", TYPED, mixOverTime=mix)
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#x-mix-when-0")
        choose(page, "#x-mix-when-0", "date")
        page.fill("#x-mix-date-0", "2040-01-01")
        page.fill("#x-mix-bonds-0", "")
        page.fill("#x-mix-usStocks-0", "100")
        _run(page, problems)
        assert _inputs(h, p)["mixOverTime"] == [{"date": "2040-01-01", "mix": {"usStocks": 100}}]
        assert problems == []
        page.close()
    finally:
        _gone(h, "Prjct", "projections", p)


def test_an_education_point_is_at_the_beneficiarys_age(browser, household):
    """S6.4.3: an education goal's point is a date or its beneficiary's age, whose no other."""
    h = household
    child = made(make(h.c, "Persn", name="Point child", sex="female", birthDate="2018-01-01"))
    inputs = {"beneficiary": {"kind": "person", "id": child["id"]}, "startAge": 18,
              "schoolYears": 4, "costBasis": "public", "monthly": 200, "fees": 0.1,
              "mixOverTime": [{"date": "2030-01-01", "mix": {"usStocks": 100}}]}  # fmt: skip
    p = made(make(h.c, "Prjct", name="Point school", goal="education",
                  builtOn={"kind": "typed", "amount": 20000, "allocation": {"usStocks": 100}},
                  inputs=inputs))  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#x-mix-when-0")
        choose(page, "#x-mix-when-0", "age")
        page.fill("#x-mix-age-0", "12")
        _run(page, problems)
        assert _inputs(h, p)["mixOverTime"] == [{"age": 12, "mix": {"usStocks": 100}}]
        assert problems == []
        page.close()
    finally:
        _gone(h, "Prjct", "projections", p)
        _gone(h, "Persn", "persons", child)


def test_a_point_added_to_one_not_worked_out_starts_with_no_mix(browser, household):
    """S6.4.3, R3.11: with no mix to start from (it cannot be worked out: its person has no
    birth date, cleared after it was saved), a new point's shares are blank, never a guess."""
    h = household
    nobody = made(make(h.c, "Persn", name="Cleared birth", sex="male", birthDate="1970-01-01"))
    p = _retire(h, "Not worked out", TYPED, people=[{"personId": nobody["id"], "retireAge": 62}])
    nobody = saved(change(h.c, "Persn", nobody, birthDate=None))
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}", "#f-fees")
        page.click('button:has-text("Add Point")')
        expect(page.locator("#x-mix-usStocks-0")).to_have_value("")
        expect(page.locator("#x-mix-bonds-0")).to_have_value("")
        assert [x for x in problems if "422" not in x] == []
        page.close()
    finally:
        _gone(h, "Prjct", "projections", p)
        _gone(h, "Persn", "persons", nobody)


def test_its_own_draw_returns_and_span_cleared_follow_its_set_again(browser, household):
    """S6.3, S6.4.2.5: a projection's own Draw Returns and span, cleared, are left out, so it
    follows its assumption set again."""
    h = household
    p = _retire(h, "Own draw", TYPED,
                overrides={"drawReturns": "pastYears", "span": {"from": 1990}})  # fmt: skip
    try:
        page, problems = signed_in(browser, h, f"/ui/projections/{p['id']}",
                                   "#f-override-span-from")  # fmt: skip
        page.fill("#f-override-span-from", "")
        choose(page, "#f-override-draw-returns", "")
        _run(page, problems)
        assert "overrides" not in _inputs(h, p)
        assert problems == []
        page.close()
    finally:
        _gone(h, "Prjct", "projections", p)
