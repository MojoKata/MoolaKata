"""A recurring series (requirements S7.5), its schedule on the calendar (S7.5.1) and *Cash before
payday* as a running balance (S7.6.1)."""

import calendar
import datetime as dt
import random
from decimal import Decimal
from types import SimpleNamespace

import pytest

from moolakata.alerts import _dips
from moolakata.budgets import recurring
from moolakata.budgets.recurring import LAST, Schedule

d = dt.date


MADE = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)  # a stand-in's, sorted as a transaction is


def _t(day, amount, payee, **more):
    return SimpleNamespace(**{"date": day, "amount": Decimal(amount), "payee": payee,
                              "accountId": "a", "transferId": None, "instrumentId": None,
                              "categoryId": None, "createdAt": MADE,
                              "id": f"Txn_{day}_{payee}_{amount}", **more})  # fmt: skip


# ---------- the generator ----------


def test_a_day_past_a_months_end_falls_on_its_last_day():
    s = Schedule(d(2026, 1, 31), months=1, days=(31,))
    assert s.between(d(2026, 1, 1), d(2026, 4, 30)) == [
        d(2026, 1, 31), d(2026, 2, 28), d(2026, 3, 31), d(2026, 4, 30),
    ]  # fmt: skip
    leap = Schedule(d(2028, 1, 31), months=1, days=(LAST,))
    assert d(2028, 2, 29) in leap.between(d(2028, 2, 1), d(2028, 2, 29))


def test_twice_a_month_on_the_15th_and_the_last_day():
    s = Schedule(d(2026, 1, 15), months=1, days=(15, LAST))
    assert s.between(d(2026, 2, 1), d(2026, 3, 31)) == [
        d(2026, 2, 15), d(2026, 2, 28), d(2026, 3, 15), d(2026, 3, 31),
    ]  # fmt: skip


def test_quarterly_and_yearly_keep_their_month():
    q = Schedule(d(2026, 2, 10), months=3, days=(10,))
    assert q.between(d(2026, 1, 1), d(2026, 12, 31)) == [
        d(2026, 2, 10), d(2026, 5, 10), d(2026, 8, 10), d(2026, 11, 10),
    ]  # fmt: skip
    y = Schedule(d(2028, 2, 29), months=12, days=(29,))
    assert y.between(d(2029, 1, 1), d(2029, 12, 31)) == [d(2029, 2, 28)]


def test_weekly_steps_by_seven_days_either_side_of_its_anchor():
    s = Schedule(d(2026, 10, 7), step=7)
    assert s.between(d(2026, 9, 28), d(2026, 10, 22)) == [
        d(2026, 9, 30), d(2026, 10, 7), d(2026, 10, 14), d(2026, 10, 21),
    ]  # fmt: skip


def test_a_weekly_schedules_dates_run_to_the_last_day_asked_included():
    s = Schedule(d(2026, 10, 7), step=7)
    assert s.between(d(2026, 10, 7), d(2026, 10, 21)) == [
        d(2026, 10, 7), d(2026, 10, 14), d(2026, 10, 21),
    ]  # fmt: skip


def test_days_of_the_month_with_no_months_given_come_every_month():
    s = Schedule(d(2026, 1, 10), days=(10,))
    assert s.between(d(2026, 1, 1), d(2026, 3, 31)) == [
        d(2026, 1, 10), d(2026, 2, 10), d(2026, 3, 10),
    ]  # fmt: skip


@pytest.mark.parametrize("seed", range(20))
def test_dates_are_in_order_within_the_range_and_on_the_days(seed):
    rnd = random.Random(seed)
    months = rnd.choice([1, 3, 12])
    days = tuple(sorted(rnd.sample([1, 5, 15, 28, 30, LAST], rnd.choice([1, 2]))))
    s = Schedule(d(2026, rnd.randint(1, 12), 1), months=months, days=days)
    first = d(2026, 1, 1) + dt.timedelta(days=rnd.randint(0, 200))
    last = first + dt.timedelta(days=rnd.randint(30, 900))
    got = s.between(first, last)
    assert got == sorted(set(got)) and all(first <= x <= last for x in got)
    for x in got:
        end = calendar.monthrange(x.year, x.month)[1]
        assert x.day in {min(k, end) for k in days}


# ---------- found from history, round trip ----------


@pytest.mark.parametrize("seed", range(12))
def test_a_schedule_found_from_its_history_never_drifts(seed):
    """Generated: a schedule makes a history, its dates paid up to a day early (a weekend);
    the schedule found from it keeps to the true one for a year ahead, date for date, within
    that day, where stepping by an average gap drifts further each month."""
    rnd = random.Random(seed)
    kind = rnd.choice(["month", "twice", "week", "2 weeks"])
    if kind == "month":
        s = Schedule(d(2026, 1, 1), months=1, days=(rnd.choice([1, 5, 15, 20, LAST]),))
    elif kind == "twice":
        s = Schedule(d(2026, 1, 1), months=1, days=rnd.choice([(1, 15), (15, LAST)]))
    else:
        s = Schedule(d(2026, 1, 5) + dt.timedelta(days=rnd.randint(0, 6)),
                     step=7 if kind == "week" else 14)  # fmt: skip
    due = s.between(d(2026, 2, 1), d(2026, 9, 30))
    jitter = 0 if s.step == 7 else 1
    paid = [x - dt.timedelta(days=rnd.randint(0, jitter)) for x in due]
    (found,) = recurring.detect([_t(x, "-120.00", "Daycare") for x in paid], d(2026, 10, 1))
    truth = s.between(due[-1] + dt.timedelta(days=1), d(2027, 9, 30))
    ahead = found.schedule.between(found.next, d(2027, 9, 30) + dt.timedelta(days=jitter))
    assert len(ahead) >= len(truth), (kind, found.schedule)
    for want, got in zip(truth, ahead, strict=False):
        assert abs((got - want).days) <= jitter, (kind, found.schedule, want, got)


# ---------- the series and its schedule found ----------


def test_payees_that_differ_only_in_reference_numbers_and_punctuation_are_one_series():
    """S7.5.1: the same payee, its reference numbers aside, however they are set off."""
    payees = ["NETFLIX.COM 8843", "NETFLIX.COM*9921", "Netflix.com #1207"]
    txns = [_t(d(2026, m, 3), "-15.49", p) for m, p in zip((8, 9, 10), payees, strict=True)]
    (found,) = recurring.detect(txns, d(2026, 10, 20))
    assert (found.payee, found.count, found.next) == ("Netflix.com #1207", 3, d(2026, 11, 3))


def test_a_weekly_series_keeps_the_weekday_of_its_latest_payment():
    """Every other payment a day late (a Thursday for a Wednesday): the schedule steps from the
    latest one, so the next is the Wednesday after it."""
    paid = [d(2026, 9, 2), d(2026, 9, 10), d(2026, 9, 16), d(2026, 9, 24), d(2026, 9, 30)]
    (found,) = recurring.detect([_t(x, "-40.00", "Lessons") for x in paid], d(2026, 10, 1))
    assert found.every == "week" and found.next == d(2026, 10, 7)
    assert found.schedule.between(d(2026, 10, 1), d(2026, 10, 31)) == [
        d(2026, 10, 7), d(2026, 10, 14), d(2026, 10, 21), d(2026, 10, 28),
    ]  # fmt: skip


def test_a_bill_moved_to_another_day_is_expected_on_its_latest_day_from_its_last_six():
    """The most recent six dates count, a tie going to the latest (S7.5.1): three on the 10th
    and three since on the 20th, the 10th's older fourth left out, is the 20th."""
    paid = [d(2026, m, 10) for m in (1, 2, 3, 4)] + [d(2026, m, 20) for m in (5, 6, 7)]
    (found,) = recurring.detect([_t(x, "-85.00", "City Water") for x in paid], d(2026, 8, 1))
    assert found.every == "month" and found.next == d(2026, 8, 20)
    assert found.schedule.between(d(2026, 8, 1), d(2026, 10, 31)) == [
        d(2026, 8, 20), d(2026, 9, 20), d(2026, 10, 20),
    ]  # fmt: skip


def test_twice_a_month_keeps_both_days_after_a_skipped_payment():
    """The 1st and the 15th, the 1st of November skipped: the last two payments both on the
    15th, it still comes on the 1st and the 15th."""
    paid = [d(2026, m, day) for m in range(6, 11) for day in (1, 15)] + [d(2026, 11, 15)]
    (found,) = recurring.detect([_t(x, "-300.00", "Loan") for x in paid], d(2026, 11, 16))
    assert found.every == "twice a month" and found.next == d(2026, 12, 1)
    assert found.schedule.between(d(2026, 12, 1), d(2027, 1, 31)) == [
        d(2026, 12, 1), d(2026, 12, 15), d(2027, 1, 1), d(2027, 1, 15),
    ]  # fmt: skip


def test_twice_a_month_now_paid_on_one_day_a_month_is_expected_on_that_day_only():
    """Every 15 days to June, then on the 1st each month: still twice a month by its gaps, but
    its six latest all fall on the 1st, so it comes on the 1st alone (not the 31st an older
    payment fell on)."""
    paid = [d(2026, 1, 1) + dt.timedelta(days=15 * i) for i in range(10)]
    paid += [d(2026, m, 1) for m in range(6, 12)]
    (found,) = recurring.detect([_t(x, "-250.00", "Tutor") for x in paid], d(2026, 11, 2))
    assert found.every == "twice a month" and found.next == d(2026, 12, 1)
    assert found.schedule.between(d(2026, 11, 2), d(2027, 1, 31)) == [
        d(2026, 12, 1), d(2027, 1, 1),
    ]  # fmt: skip


def test_quarterly_and_yearly_series_come_every_quarter_and_every_year():
    quarterly = [d(2025, 5, 10), d(2025, 8, 10), d(2025, 11, 10), d(2026, 2, 10), d(2026, 5, 10)]
    (q,) = recurring.detect([_t(x, "-210.00", "Insurance") for x in quarterly], d(2026, 6, 1))
    assert q.every == "quarter" and q.next == d(2026, 8, 10)
    assert q.schedule.between(d(2026, 6, 1), d(2027, 6, 1)) == [
        d(2026, 8, 10), d(2026, 11, 10), d(2027, 2, 10), d(2027, 5, 10),
    ]  # fmt: skip
    yearly = [d(y, 3, 5) for y in (2023, 2024, 2025, 2026)]
    (y,) = recurring.detect([_t(x, "-20.00", "Domain") for x in yearly], d(2026, 4, 1))
    assert y.every == "year" and y.next == d(2027, 3, 5)
    assert y.schedule.between(d(2026, 4, 1), d(2028, 12, 31)) == [d(2027, 3, 5), d(2028, 3, 5)]


def test_the_last_15_months_are_calendar_months_back_to_the_same_day():
    """S7.5.1: the window begins on the same day 15 months back; where that month has no such
    day, on its last day."""
    assert recurring.since(d(2026, 10, 13)) == d(2025, 7, 13)
    assert recurring.since(d(2026, 3, 15)) == d(2024, 12, 15)
    assert recurring.since(d(2026, 5, 31)) == d(2025, 2, 28)
    assert recurring.since(d(2025, 5, 30)) == d(2024, 2, 29)


def test_a_yearly_series_is_two_transactions_a_year_apart_amounts_within_half():
    """S7.5.1: 15 months hold two of a yearly payment, so two a year apart (give or take 12
    days), same payee and sign, the smaller at least half the larger, are a yearly series;
    two at any other interval, or too far apart in amount, are none."""
    today = d(2026, 6, 1)

    def found(first, second, a="-100.00", b="-100.00"):
        return recurring.detect([_t(first, a, "Domain"), _t(second, b, "Domain")], today)

    (y,) = found(d(2025, 3, 5), d(2026, 3, 5), b="-50.00")
    assert (y.every, y.next, y.count) == ("year", d(2027, 3, 5), 2)
    assert len(found(d(2025, 3, 5), d(2026, 3, 17))) == 1
    assert found(d(2025, 3, 5), d(2026, 3, 18)) == []
    assert found(d(2025, 3, 5), d(2026, 3, 5), b="-49.99") == []
    assert found(d(2026, 3, 5), d(2026, 4, 5)) == []  # monthly needs three
    assert recurring.detect([_t(d(2026, 3, 5), "-100.00", "Domain")], today) == []


def test_a_late_payment_is_expected_today_until_the_day_it_is_missed():
    """S7.6.1: rent due on the 1st with a monthly series' tolerance of 4 days: on the 7th, the
    last day it is not yet missed, it is expected today; on the 8th it is missed and not
    expected, only the next month's."""
    txns = [_t(d(2026, m, 1), "-1200.00", "Rent") for m in range(4, 11)]
    (late,) = recurring.detect(txns, d(2026, 11, 7))
    assert (late.next, late.tolerance, late.missed) == (d(2026, 11, 1), 4, False)
    assert late.due(d(2026, 11, 7), d(2026, 12, 1)) == [d(2026, 11, 7), d(2026, 12, 1)]
    (missed,) = recurring.detect(txns, d(2026, 11, 8))
    assert missed.missed
    assert missed.due(d(2026, 11, 8), d(2026, 12, 1)) == [d(2026, 12, 1)]


def test_with_transfers_counted_a_top_up_is_a_series_and_a_trade_is_none():
    """S7.6.1: a regular top-up is a series once transfers count, as a bill is; a trade never
    is."""
    top_ups = [_t(d(2026, m, 2), "500.00", "From Joint", transferId=f"Txn_{m}") for m in (7, 8, 9)]
    bills = [_t(d(2026, m, 9), "-60.00", "Phone") for m in (7, 8, 9)]
    trades = [
        _t(d(2026, m, 15), "-100.00", "Brokerage", instrumentId="Instr_vti") for m in (7, 8, 9)
    ]
    seen = [recurring.WithTransfers(t) for t in top_ups + bills + trades]
    found = recurring.detect(seen, d(2026, 9, 20))
    assert [x.payee for x in found] == ["From Joint", "Phone"]


def test_a_transaction_of_nothing_a_transfer_a_trade_or_one_without_a_payee_is_in_no_series():
    """S7.5: three monthly ones of each kind make no series, and neither those passed over nor
    a payee seen only twice keeps the series after them from being found."""
    months = (7, 8, 9)
    passed = [_t(d(2026, m, 5), "0.00", "Gym") for m in months]
    passed += [_t(d(2026, m, 6), "-500.00", "To Savings", transferId=f"Txn_{m}") for m in months]
    passed += [_t(d(2026, m, 7), "-100.00", "Brokerage", instrumentId="Instr_vti") for m in months]
    passed += [_t(d(2026, m, 8), "-20.00", "") for m in months]
    twice = [_t(d(2026, m, 9), "-35.00", "Hardware Store") for m in (8, 9)]
    rent = [_t(d(2026, m, 1), "-1200.00", "Rent") for m in months]
    found = recurring.detect(passed + twice + rent, d(2026, 9, 20))
    assert [x.payee for x in found] == ["Rent"]


def test_a_payee_seen_once_keeps_no_series_after_it_from_being_found():
    """S7.5: a payee seen only once is no series, and the payees after it are still looked at."""
    once = [_t(d(2026, 6, 20), "-80.00", "Plumber")]
    rent = [_t(d(2026, m, 1), "-1200.00", "Rent") for m in (7, 8, 9)]
    found = recurring.detect(once + rent, d(2026, 9, 20))
    assert [x.payee for x in found] == ["Rent"]


def test_money_in_and_money_out_from_one_payee_are_two_series_however_small():
    """S7.5: a series is one payee and one sign; interest of a dollar a month is money in, apart
    from the same credit union's monthly fee."""
    interest = [_t(d(2026, m, 28), "1.00", "Credit Union") for m in (6, 7, 8, 9)]
    fee = [_t(d(2026, m, 1), "-12.00", "Credit Union") for m in (6, 7, 8, 9)]
    found = recurring.detect(interest + fee, d(2026, 9, 29))
    assert [(x.payee, x.every, x.usual, x.lastAmount) for x in found] == [
        ("Credit Union", "month", Decimal("-12.00"), Decimal("-12.00")),
        ("Credit Union", "month", Decimal("1.00"), Decimal("1.00")),
    ]


def test_payments_every_15_days_are_twice_a_month_the_interval_nearest_their_gap():
    """S7.5: 15 days is within two weeks' tolerance too, but nearer twice a month's 15.22."""
    paid = [d(2026, 6, 1) + dt.timedelta(days=15 * i) for i in range(6)]
    (found,) = recurring.detect([_t(x, "-90.00", "Cleaner") for x in paid], d(2026, 8, 20))
    assert found.every == "twice a month"


def test_payments_a_day_off_a_week_each_time_are_weekly():
    """S7.5: every 8 days is a week, give or take the day an interval allows."""
    paid = [d(2026, 8, 3) + dt.timedelta(days=8 * i) for i in range(5)]
    (found,) = recurring.detect([_t(x, "-25.00", "Car Wash") for x in paid], d(2026, 9, 5))
    assert found.every == "week"


def test_a_gap_half_again_the_usual_one_counts_in_the_average_gap():
    """Only a gap longer than half again the middle one is a skipped payment left out of the
    average; three of 14 days and one of exactly 21 average 15.75 days, twice a month."""
    paid = [d(2026, 1, 5), d(2026, 1, 19), d(2026, 2, 2), d(2026, 2, 16), d(2026, 3, 9)]
    (found,) = recurring.detect([_t(x, "-60.00", "Piano") for x in paid], d(2026, 3, 10))
    assert found.every == "twice a month"


def test_a_monthly_bill_with_a_month_skipped_is_still_monthly():
    """S7.5: April's rent skipped, its 61-day gap is left out of the average and counts as two
    months, so the series is monthly and next comes on the 1st."""
    paid = [d(2026, m, 1) for m in (1, 2, 3, 5, 6)]
    (found,) = recurring.detect([_t(x, "-1200.00", "Rent") for x in paid], d(2026, 6, 2))
    assert (found.every, found.next) == ("month", d(2026, 7, 1))


def test_a_weekly_payment_skipped_now_and_then_is_still_weekly():
    """S7.5: three weeks skipped in eight payments, each one after a skip paid a day late (15
    days, two weeks give or take a day): a gap near twice the interval counts as near."""
    gaps = [7, 15, 7, 15, 7, 15, 7]
    paid = [d(2026, 8, 5)]
    for g in gaps:
        paid.append(paid[-1] + dt.timedelta(days=g))
    (found,) = recurring.detect([_t(x, "-40.00", "Lessons") for x in paid], d(2026, 10, 18))
    assert (found.every, found.count) == ("week", 8)


def test_payments_averaging_a_month_but_mostly_far_from_one_are_no_series():
    """S7.5: most gaps (three in four) must be near the interval; two of six are not enough."""
    paid = [d(2026, 1, 1)]
    for g in (30, 31, 20, 40, 21, 39):
        paid.append(paid[-1] + dt.timedelta(days=g))
    assert recurring.detect([_t(x, "-75.00", "Plumber") for x in paid], d(2026, 7, 2)) == []


def test_amounts_as_far_as_half_from_the_usual_one_are_steady():
    """S7.5: amounts within half of the usual one, $50 and $150 about a usual $100 included."""
    amounts = ("-50.00", "-100.00", "-150.00", "-100.00")
    txns = [_t(d(2026, m, 12), a, "Electric") for m, a in zip((6, 7, 8, 9), amounts, strict=True)]
    (found,) = recurring.detect(txns, d(2026, 9, 13))
    assert found.usual == Decimal("-100.00")


def test_only_a_fixed_price_moved_5_percent_or_more_is_flagged_changed():
    """S7.5: a $10 subscription now $10.50 (exactly 5%) has changed; a $30 one still $30 hasn't;
    a phone bill that varies ($60, $72, then $54) never has, its last amount aside."""
    months = (5, 6, 7, 8, 9)

    def series(payee, day, amounts):
        return [_t(d(2026, m, day), a, payee) for m, a in zip(months, amounts, strict=True)]

    txns = series("Streaming", 3, ["-10.00"] * 4 + ["-10.50"])
    txns += series("Gym", 4, ["-30.00"] * 5)
    txns += series("Phone", 5, ["-60.00", "-60.00", "-72.00", "-72.00", "-54.00"])
    found = recurring.detect(txns, d(2026, 9, 10))
    assert {x.payee: x.changed for x in found} == {"Streaming": True, "Gym": False, "Phone": False}


def test_a_fixed_price_keeps_its_amounts_within_2_percent_and_none_is_without_amounts():
    """A fixed price: half its amounts or more within 2% of the usual one, $98 and $102 about
    $100 included; no amounts, or a usual of nothing, is none."""
    assert recurring._fixed([Decimal(98), Decimal(102), Decimal(98)], Decimal(100))
    assert not recurring._fixed([Decimal(97), Decimal(103)], Decimal(100))
    assert not recurring._fixed([], Decimal(100))
    assert not recurring._fixed([Decimal(0)], Decimal(0))


# ---------- cash before payday ----------


def _series(txns, today):
    return recurring.detect(txns, today)


def test_a_weekly_payment_counts_every_week_before_payday():
    """S7.6.1: $700 on the 2nd, payday the 15th, daycare $400 every week (the 4th and the 11th): the
    account dips below zero on the 11th."""
    today = d(2026, 11, 2)
    txns = [_t(d(2026, m, 15), "3000.00", "Payroll") for m in range(6, 11)]
    txns += [_t(d(2026, 10, 7) - dt.timedelta(days=7 * i), "-400.00", "Daycare") for i in range(8)]
    txns += [_t(d(2026, 10, 28), "-400.00", "Daycare"), _t(d(2026, 10, 21), "-400.00", "Daycare"),
             _t(d(2026, 10, 14), "-400.00", "Daycare")]  # fmt: skip
    dip, horizon, paid = _dips(_series(txns, today), Decimal("700.00"), today)
    assert (dip, horizon, paid) == (d(2026, 11, 11), d(2026, 11, 15), True)


def test_a_payment_due_today_counts():
    today = d(2026, 11, 5)
    txns = [_t(d(2026, m, 5), "-600.00", "Rent") for m in range(5, 11)]
    txns += [_t(d(2026, m, 20), "2000.00", "Payroll") for m in range(5, 11)]
    dip, _, _ = _dips(_series(txns, today), Decimal("500.00"), today)
    assert dip == today


def test_a_payment_a_few_days_late_counts_today_and_a_missed_one_doesnt():
    txns = [_t(d(2026, m, 1), "-600.00", "Rent") for m in range(4, 11)]
    txns += [_t(d(2026, m, 20), "2000.00", "Payroll") for m in range(4, 11)]
    late = _dips(_series(txns, d(2026, 11, 3)), Decimal("500.00"), d(2026, 11, 3))
    assert late is not None and late[0] == d(2026, 11, 3)
    missed = _dips(_series(txns, d(2026, 11, 12)), Decimal("500.00"), d(2026, 11, 12))
    assert missed is None


def test_a_twice_monthly_payment_before_a_monthly_payday():
    today = d(2026, 11, 2)
    txns = [_t(d(2026, m, day), "-300.00", "Loan") for m in range(5, 11) for day in (1, 15)]
    txns += [_t(d(2026, m, 28), "3000.00", "Payroll") for m in range(5, 11)]
    dip, horizon, _ = _dips(_series(txns, today), Decimal("500.00"), today)
    assert (dip, horizon) == (d(2026, 11, 15), d(2026, 11, 28))


def test_with_no_money_in_the_horizon_is_a_month():
    today = d(2026, 11, 2)
    txns = [_t(d(2026, 10, 7) - dt.timedelta(days=7 * i), "-100.00", "Daycare") for i in range(8)]
    found = _dips(_series(txns, today), Decimal("350.00"), today)
    assert found is not None and found[2] is False
    assert found[0] == d(2026, 11, 25)  # the 4th, 11th, 18th, 25th: $350 lasts three
