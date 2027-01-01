"""The tax tables (requirements S16.11): per year, figures that ship with MoolaKata and are
updated with it, which an admin can correct in Settings › Tax Tables if the IRS changes one
before an update. Projections take contribution limits and the bitcoin models' published
figures from here; taxes, 529s and giving take the rest as they are built.

Each figure is one value, with a kind that says how it is checked and shown: money
(dollars), percent, number, age (whole or half years), period (a divisor above zero), month,
or yes/no. Figures that go together are checked together at Save (`clashes`): a Roth IRA
phase-out's end above its start, the due date's day one its month has.
The bitcoin models' figures are kept apart, once (modelfigures.py, S16.19).
"""

import datetime as dt
import json
import math
from dataclasses import dataclass, replace

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..store.entities.projections import TaxFigure
from ..store.sortings import ordered


@dataclass(frozen=True)
class Figure:
    key: str
    label: str
    kind: str  # money, percent, number, age, period, month, yesno
    group: str
    source: str


# Required minimum distributions (S6.5.3, S8.6): each tax year ships the rules the law had
# that year, corrected as the rest are, so a tax book reads its own year's and a projection,
# which runs on into years no table ships, this year's. The age they start at, by birth date:
# 70½ through 2019 (IRC §401(a)(9)(C) before the SECURE Act); from 2020, 72 for those born
# July 1, 1949 or later (SECURE Act §114); from 2023, 73 born 1951 to 1959 and 75 born 1960 or
# later (SECURE 2.0 Act §107, whose text gives those born in 1959 both 73 and 75; the IRS's
# 2024 regulations settle it as 73: T.D. 10001, 89 FR 58886, sets Treas. Reg.
# §1.401(a)(9)-2(b)(2)(iv) and (vi) and reserves (v) for 1959, which REG-103529-23, 89 FR 58644,
# proposes as 73; both read in Internal Revenue Bulletin 2024-33). And the Uniform Lifetime
# Table: Treas. Reg. §1.401(a)(9)-9's of 2002 for distribution years through 2021, ages 70 to
# "115 and over" (IRS Publication 590-B (2019), Table III), its 2022 revision from then on, ages
# 72 to "120 and over" (Publication 590-B (2025), Table III).
RMD_GROUP = "Required minimum distributions"
RMD_SPANS = (
    ("BeforeJuly1949", "before July 1, 1949"),
    ("July1949To1950", "July 1, 1949 to 1950"),
    ("1951To1959", "1951 to 1959"),
    ("From1960", "1960 or later"),
)
# By the first tax year each held from: the ages of RMD_SPANS, in order, and their source, one
# for them all or one each.
_SECURE2 = "SECURE 2.0 Act §107"
_RMD_AGES = (
    (2016, (70.5, 70.5, 70.5, 70.5), "IRS Publication 590-B (2019)"),
    (2020, (70.5, 72, 72, 72), "SECURE Act §114"),
    (2023, (70.5, 72, 73, 75), (
        _SECURE2,
        _SECURE2,
        f"{_SECURE2}; Treas. Reg. §1.401(a)(9)-2(b)(2)(iv) (T.D. 10001, 2024); born 1959: Prop."
        " Treas. Reg. §1.401(a)(9)-2(b)(2)(v) (REG-103529-23, 2024)",
        f"{_SECURE2}; Treas. Reg. §1.401(a)(9)-2(b)(2)(vi) (T.D. 10001, 2024)",
    )),
)  # fmt: skip
# The Uniform Lifetime Table by the first tax year it held from: its first age, its periods
# from that age on (the last one's "and over"), and its source.
_UNIFORM = (
    (2016, 70, (
        27.4, 26.5, 25.6, 24.7, 23.8, 22.9, 22.0, 21.2, 20.3, 19.5, 18.7, 17.9, 17.1, 16.3, 15.5,
        14.8, 14.1, 13.4, 12.7, 12.0, 11.4, 10.8, 10.2, 9.6, 9.1, 8.6, 8.1, 7.6, 7.1, 6.7, 6.3,
        5.9, 5.5, 5.2, 4.9, 4.5, 4.2, 3.9, 3.7, 3.4, 3.1, 2.9, 2.6, 2.4, 2.1, 1.9,
    ), "Treas. Reg. §1.401(a)(9)-9 (2002)"),
    (2022, 72, (
        27.4, 26.5, 25.5, 24.6, 23.7, 22.9, 22.0, 21.1, 20.2, 19.4, 18.5, 17.7, 16.8, 16.0, 15.2,
        14.4, 13.7, 12.9, 12.2, 11.5, 10.8, 10.1, 9.5, 8.9, 8.4, 7.8, 7.3, 6.8, 6.4, 6.0, 5.6,
        5.2, 4.9, 4.6, 4.3, 4.1, 3.9, 3.7, 3.5, 3.4, 3.3, 3.1, 3.0, 2.9, 2.8, 2.7, 2.5, 2.3, 2.0,
    ), "Treas. Reg. §1.401(a)(9)-9 (2022)"),
)  # fmt: skip
# The years whose RMDs the law waived, each with its source: 2020's by the CARES Act §2203.
# Any other year ships none waived, and a waiver of one is a correction like any figure's.
_WAIVED = {2020: "CARES Act §2203"}
WAIVED_SOURCE = "IRC §401(a)(9)"
UNIFORM_FIRST = min(t[1] for t in _UNIFORM)
UNIFORM_LAST = max(t[1] + len(t[2]) - 1 for t in _UNIFORM)


def _held(rules: tuple, year: int) -> tuple:
    """The rule of `rules` (by the first tax year each held from) a tax year had."""
    return [r for r in rules if r[0] <= year][-1]


def _rmd(year: int) -> dict:
    """A tax year's RMD figures: its ages by span of birth dates and its table's periods."""
    # Run only at import, building SHIPPED, so a mutation can't change it in force; its
    # result is tested (test_rmd_years).
    # pragma: no mutate start
    _, ages, _ = _held(_RMD_AGES, year)
    _, first, periods, _ = _held(_UNIFORM, year)
    return {
        "rmdWaived": year in _WAIVED,
        **{f"rmdAge{key}": age for (key, _), age in zip(RMD_SPANS, ages, strict=True)},
        **{f"rmdPeriod{first + i}": p for i, p in enumerate(periods)},
    }
    # pragma: no mutate end


FIGURES = [
    Figure("iraLimit", "IRA contribution limit", "money", "Retirement", "IRS"),
    Figure("iraCatchUp", "IRA catch-up (50+)", "money", "Retirement", "IRS"),
    Figure("k401Deferral", "401(k) employee deferral", "money", "Retirement", "IRS"),
    Figure("k401CatchUp", "401(k) catch-up (50–59, 64+)", "money", "Retirement", "IRS"),
    Figure("k401CatchUp6063", "401(k) catch-up (60–63)", "money", "Retirement", "IRS"),
    Figure("hsaSelf", "HSA, self-only", "money", "Retirement", "IRS"),
    Figure("hsaFamily", "HSA, family", "money", "Retirement", "IRS"),
    Figure("hsaCatchUp", "HSA catch-up (55+)", "money", "Retirement", "IRS"),
    # Where a Roth IRA contribution phases out, by the return's filing status: the modified
    # AGI it starts at and the one it ends at (S8.6).
    *(
        Figure(
            f"rothPhaseOut{status}{end}",
            f"Roth IRA phase-out {word} ({who})",
            "money",
            "Retirement",
            "IRS",
        )
        for status, who in (
            ("Single", "single, head of household"),
            ("Joint", "joint, qualifying surviving spouse"),
            ("Separate", "married filing separately"),
        )
        for end, word in (("Start", "starts"), ("End", "ends"))
    ),
    Figure("giftExclusion", "Annual gift exclusion", "money", "Gifts and giving", "IRS"),
    Figure("rothFrom529", "529 to Roth IRA, lifetime", "money", "Gifts and giving", "IRS"),
    Figure("qcdLimit", "QCD limit", "money", "Gifts and giving", "IRS"),
    Figure("collectiblesRate", "Collectibles rate (max)", "percent", "Taxes", "IRS"),
    # A dependent child's unearned income above which Form 8615 applies (S8.14.5.3).
    Figure("form8615Threshold", "Form 8615 unearned income", "money", "Taxes", "IRS"),
    # The federal return's due date in the following year: its month and its day (S8.15.3).
    Figure("federalDueMonth", "Federal return due, month", "month", "Taxes", "IRS"),
    Figure("federalDueDay", "Federal return due, day", "number", "Taxes", "IRS"),
    # A year of college, tuition, fees, room and board, for the education goal (S6.2.2).
    Figure(
        "collegePublic",
        "College a year, public four-year (in-state)",
        "money",
        "Education",
        "NCES Digest of Education Statistics, table 330.10",
    ),
    Figure(
        "collegePrivate",
        "College a year, private nonprofit four-year",
        "money",
        "Education",
        "NCES Digest of Education Statistics, table 330.10",
    ),
    # Metal spot from the trusts' share prices (S4.3): troy ounces each share holds, which
    # falls a little each year by the trust's fee.
    Figure("slvOzPerShare", "Silver per SLV share (troy oz)", "number", "Metal spot", "iShares"),
    Figure("ppltOzPerShare", "Platinum per PPLT share (troy oz)", "number", "Metal spot", "abrdn"),
    Figure("pallOzPerShare", "Palladium per PALL share (troy oz)", "number", "Metal spot", "abrdn"),
    # Required minimum distributions (S6.5.3, S8.6): the age they start at by birth date, and
    # the Uniform Lifetime Table's distribution period at each age of either table; a year
    # ships the rows of its own, each with its source (`of_year`). And whether the year's RMDs
    # are waived: a tax book of that year owes none, a projection's year of it takes none.
    Figure("rmdWaived", "RMDs waived", "yesno", RMD_GROUP, ""),
    *(
        Figure(f"rmdAge{key}", f"RMD age, born {who}", "age", RMD_GROUP, "")
        for key, who in RMD_SPANS
    ),
    *(
        Figure(f"rmdPeriod{age}", f"Uniform Lifetime period at {age}", "period", RMD_GROUP, "")
        for age in range(UNIFORM_FIRST, UNIFORM_LAST + 1)
    ),
]
BY_KEY = {f.key: f for f in FIGURES}

# The figures of a tax year, for every year a tax book may cover (ten back, S8.14): the IRS's
# limits and thresholds as they were. 2019's and 2020's returns were due on the postponed
# dates; the 60-63 catch-up starts in 2025 (before, it is the usual one); a 529 rolled over to
# a Roth from 2024.
_PAST = (
    # year, IRA, catch-up, 401(k), catch-up, 60-63, HSA self, family, gift exclusion, 529 to
    # Roth, QCD, Form 8615, federal due
    (2016, 5500, 1000, 18000, 6000, 6000, 3350, 6750, 14000, 0, 100000, 2100, [4, 15]),
    (2017, 5500, 1000, 18000, 6000, 6000, 3400, 6750, 14000, 0, 100000, 2100, [4, 15]),
    (2018, 5500, 1000, 18500, 6000, 6000, 3450, 6900, 15000, 0, 100000, 2100, [4, 15]),
    (2019, 6000, 1000, 19000, 6000, 6000, 3500, 7000, 15000, 0, 100000, 2200, [7, 15]),
    (2020, 6000, 1000, 19500, 6500, 6500, 3550, 7100, 15000, 0, 100000, 2200, [5, 17]),
    (2021, 6000, 1000, 19500, 6500, 6500, 3600, 7200, 15000, 0, 100000, 2200, [4, 15]),
    (2022, 6000, 1000, 20500, 6500, 6500, 3650, 7300, 16000, 0, 100000, 2300, [4, 15]),
    (2023, 6500, 1000, 22500, 7500, 7500, 3850, 7750, 17000, 0, 100000, 2500, [4, 15]),
    (2024, 7000, 1000, 23000, 7500, 7500, 4150, 8300, 18000, 35000, 105000, 2600, [4, 15]),
)
# The Roth IRA phase-out's modified AGI by year, as the IRS published it: single and head of
# household, then married filing jointly and qualifying surviving spouse. Married filing
# separately is $0 to $10,000 every year (IRC §408A(c)(3)).
_ROTH = {
    2016: ([117000, 132000], [184000, 194000]),
    2017: ([118000, 133000], [186000, 196000]),
    2018: ([120000, 135000], [189000, 199000]),
    2019: ([122000, 137000], [193000, 203000]),
    2020: ([124000, 139000], [196000, 206000]),
    2021: ([125000, 140000], [198000, 208000]),
    2022: ([129000, 144000], [204000, 214000]),
    2023: ([138000, 153000], [218000, 228000]),
    2024: ([146000, 161000], [230000, 240000]),
    2025: ([150000, 165000], [236000, 246000]),
    2026: ([153000, 168000], [242000, 252000]),
}


def _roth(year: int) -> dict:
    # Run only at import, building SHIPPED, so a mutation can't change it in force; its
    # result is tested (test_every_year_ships_its_roth_phase_outs).
    # pragma: no mutate start
    single, joint = _ROTH[year]
    return {
        "rothPhaseOutSingleStart": single[0],
        "rothPhaseOutSingleEnd": single[1],
        "rothPhaseOutJointStart": joint[0],
        "rothPhaseOutJointEnd": joint[1],
        "rothPhaseOutSeparateStart": 0,
        "rothPhaseOutSeparateEnd": 10000,
    }
    # pragma: no mutate end


_KEYS = (
    "iraLimit",
    "iraCatchUp",
    "k401Deferral",
    "k401CatchUp",
    "k401CatchUp6063",
    "hsaSelf",
    "hsaFamily",
    "giftExclusion",
    "rothFrom529",
    "qcdLimit",
    "form8615Threshold",
)

SHIPPED: dict[int, dict] = {
    # The HSA catch-up at 55 is the statute's $1,000, not indexed (IRC §223(b)(3)).
    **{
        row[0]: {
            **dict(zip(_KEYS, row[1:-1], strict=True)),
            "federalDueMonth": row[-1][0],
            "federalDueDay": row[-1][1],
            "collectiblesRate": 28,
            "hsaCatchUp": 1000,
            **_roth(row[0]),
            **_rmd(row[0]),
        }
        for row in _PAST
    },
    2025: {
        **_roth(2025),
        **_rmd(2025),
        "iraLimit": 7000,
        "iraCatchUp": 1000,
        "k401Deferral": 23500,
        "k401CatchUp": 7500,
        "k401CatchUp6063": 11250,
        "hsaSelf": 4300,
        "hsaFamily": 8550,
        "hsaCatchUp": 1000,
        "giftExclusion": 19000,
        "rothFrom529": 35000,
        "qcdLimit": 108000,
        "collectiblesRate": 28,
        "form8615Threshold": 2700,
        "federalDueMonth": 4,
        "federalDueDay": 15,
        "collegePublic": 26000,
        "collegePrivate": 58000,
        "slvOzPerShare": 0.8634,
        "ppltOzPerShare": 0.0915,
        "pallOzPerShare": 0.0915,
    },
    2026: {
        **_roth(2026),
        **_rmd(2026),
        "iraLimit": 7500,
        "iraCatchUp": 1100,
        "k401Deferral": 24500,
        "k401CatchUp": 8000,
        "k401CatchUp6063": 11250,
        "hsaSelf": 4400,
        "hsaFamily": 8750,
        "hsaCatchUp": 1000,
        "giftExclusion": 19000,
        "rothFrom529": 35000,
        "qcdLimit": 111000,
        "collectiblesRate": 28,
        "form8615Threshold": 2700,
        "federalDueMonth": 4,
        "federalDueDay": 15,
        "collegePublic": 27100,
        "collegePrivate": 60300,
        "slvOzPerShare": 0.8591,
        "ppltOzPerShare": 0.0909,
        "pallOzPerShare": 0.0909,
    },
}


def rmd_age(figures: dict, birth_year: int, birth_month: int | None = None) -> float:
    """The age a person's required minimum distributions start at, by their birth date, as a
    year's figures (`figures`) give it: a whole age or a half one (70½). A birth month not
    known reads as the year's first half, the earlier RMD, as the one missed is the costly
    one (S8.6)."""
    if birth_year < 1949 or (birth_year == 1949 and (birth_month or 1) < 7):
        span = "BeforeJuly1949"
    elif birth_year <= 1950:
        span = "July1949To1950"
    elif birth_year <= 1959:
        span = "1951To1959"
    else:
        span = "From1960"
    return figures[f"rmdAge{span}"]


def rmd_start(figures: dict, birth_year: int, birth_month: int | None = None) -> int:
    """The first year a person owes an RMD, as a year's figures give it: the year they reach
    the age `rmd_age` gives. A half-year age is reached six months after that birthday, so
    one born July to December reaches 70½ the year after they turn 70 (S8.6)."""
    months = round(rmd_age(figures, birth_year, birth_month) * 12)
    return birth_year + (months + (birth_month or 1) - 1) // 12


def _rows(figures: dict) -> list[int]:
    """The ages of the Uniform Lifetime Table a year's figures hold, its own table's alone."""
    return sorted(int(k.removeprefix("rmdPeriod")) for k in figures if k.startswith("rmdPeriod"))


def rmd_period(figures: dict, age: int) -> float | None:
    """The Uniform Lifetime Table's distribution period at an age, as a year's figures give it:
    a year's RMD is the balance at the end of the year before over it. None below the table's
    first age; its last row from that age on."""
    rows = _rows(figures)
    if age < rows[0]:
        return None
    return float(figures[f"rmdPeriod{min(age, rows[-1])}"])


def years() -> list[int]:
    return sorted(SHIPPED)


def _year(year: int) -> int:
    """A year the tables don't reach yet uses the latest one shipped."""
    known = years()
    return year if year in SHIPPED else (known[-1] if year > known[-1] else known[0])


def of_year(year: int) -> list[Figure]:
    """The figures a year ships: a past tax year has its tax figures only; the college costs
    and the metal per share start with the years that use them. Its RMD figures are its own
    rules', each with its source, its table's last row the one that holds from its age on."""
    y = _year(year)
    ages = _held(_RMD_AGES, y)[2]
    _, first, periods, table = _held(_UNIFORM, y)
    last = f"rmdPeriod{first + len(periods) - 1}"
    out = []
    for f in FIGURES:
        if f.key not in SHIPPED[y]:
            continue
        if f.key == "rmdWaived":
            f = replace(f, source=_WAIVED.get(y, WAIVED_SOURCE))
        elif f.key.startswith("rmdAge"):
            span = [f"rmdAge{key}" for key, _ in RMD_SPANS].index(f.key)
            f = replace(f, source=ages if isinstance(ages, str) else ages[span])
        elif f.key.startswith("rmdPeriod"):
            f = replace(f, source=table, label=f.label + (" and over" if f.key == last else ""))
        out.append(f)
    return out


def figures(s: Session, year: int) -> dict[str, object]:
    """A year's figures, with any admin's corrections. A figure a past year doesn't ship (one
    only today's figures need) is the earliest year's that has it; never an RMD figure, as
    each year ships its own rules (a table of other ages among them would be read as its).
    The year is the caller's to name, never taken for this one."""
    y = _year(year)
    out = {
        **{
            k: v
            for later in sorted(SHIPPED, reverse=True)
            for k, v in SHIPPED[later].items()
            if BY_KEY[k].group != RMD_GROUP
        },
        **SHIPPED[y],
    }
    for row in s.scalars(
        ordered(
            select(TaxFigure).where(TaxFigure.year == y, TaxFigure.deleted == false()), "default"
        )
    ):
        if row.key in BY_KEY:
            out[row.key] = json.loads(row.value)
    return out


def waived(s: Session) -> set[int]:
    """The tax years whose RMDs are waived, with any admin's corrections: only years the tables
    ship, since a waiver is one year's law and a year no table ships has none (S6.5.3)."""
    out = {y: f["rmdWaived"] for y, f in SHIPPED.items()}
    for row in s.scalars(
        ordered(
            select(TaxFigure).where(TaxFigure.key == "rmdWaived", TaxFigure.deleted == false()),
            "default",
        )
    ):
        if row.year in out:
            out[row.year] = json.loads(row.value)
    return {y for y, v in out.items() if v is True}


def corrected(s: Session, year: int) -> set[str]:
    return {
        r.key
        for r in s.scalars(
            ordered(
                select(TaxFigure).where(TaxFigure.year == year, TaxFigure.deleted == false()),
                "default",
            )
        )
    }


class Invalid(ValueError):
    """A figure's refusal: the code of its words (S17.3.11)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _finite(v) -> bool:
    """A number: never a yes or no, NaN or an infinity (R3.11)."""
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def _whole(v, low: int, high: int) -> bool:
    return _finite(v) and v == int(v) and low <= v <= high


def check(key: str, value) -> object:
    """One figure's own refusal, by its kind, any value that is not one of it refused alike;
    those that go together are `clashes`'."""
    f = BY_KEY.get(key)
    if f is None:
        raise Invalid("figure-unknown")
    # A yes/no is one, never a number read as one (R3.11).
    if f.kind == "yesno":
        if not isinstance(value, bool):
            raise Invalid("figure-yesno-invalid")
        return value
    # An age is in whole or half years, 70½ typed as 70.5 (S16.11).
    if f.kind == "age" and not (_finite(value) and _whole(value * 2, 2, UNIFORM_LAST * 2)):
        raise Invalid("rmd-age-invalid")
    if f.kind == "period" and not (_finite(value) and value > 0):
        raise Invalid("rmd-divisor-invalid")
    if f.kind == "month" and not _whole(value, 1, 12):
        raise Invalid("due-month-invalid")
    if key == "federalDueDay" and not _whole(value, 1, 31):
        raise Invalid("due-day-invalid")
    if f.kind == "percent" and not (_finite(value) and 0 <= value <= 100):
        raise Invalid("figure-percent-invalid")
    if not _finite(value) or value < 0:
        raise Invalid("figure-number-invalid")
    if f.kind == "age":
        return int(value) if value == int(value) else float(value)
    return int(value) if f.kind == "month" or key == "federalDueDay" else value


def clashes(values: dict) -> dict[str, str]:
    """Figures of a year that don't fit together, by the key to refuse and the code of why: a
    phase-out's end at or below its start (S8.6), the due date's day one its month hasn't
    (S8.15.3)."""
    out = {}
    for status in ("Single", "Joint", "Separate"):
        start, end = values[f"rothPhaseOut{status}Start"], values[f"rothPhaseOut{status}End"]
        if end <= start:
            out[f"rothPhaseOut{status}End"] = "phase-out-end-below-start"
    try:
        dt.date(2001, int(values["federalDueMonth"]), int(values["federalDueDay"]))
    except ValueError:
        out["federalDueDay"] = "due-day-not-in-month"
    return out
