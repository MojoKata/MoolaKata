"""The tax tables (requirements S16.11): per year, figures that ship with MoolaKata and are
updated with it, which an admin can correct in Settings › Tax Tables if the IRS changes one
before an update. Projections take contribution limits and the bitcoin models' published
figures from here; taxes, 529s and giving take the rest as they are built.

Each figure is one value, with a kind that says how it is checked and shown: money
(dollars), percent, number, or month. Figures that go together are checked together at Save
(`clashes`): a Roth IRA phase-out's end above its start, the due date's day one its month has.
The bitcoin models' figures are kept apart, once (modelfigures.py, S16.19).
"""

import datetime as dt
import json
import math
from dataclasses import dataclass

from sqlalchemy import false, select
from sqlalchemy.orm import Session

from ..store.entities.projections import TaxFigure
from ..store.sortings import ordered


@dataclass(frozen=True)
class Figure:
    key: str
    label: str
    kind: str  # money, percent, number, month
    group: str
    source: str


FIGURES = [
    Figure("iraLimit", "IRA contribution limit", "money", "Retirement", "IRS"),
    Figure("iraCatchUp", "IRA catch-up (50+)", "money", "Retirement", "IRS"),
    Figure("k401Deferral", "401(k) employee deferral", "money", "Retirement", "IRS"),
    Figure("k401CatchUp", "401(k) catch-up (50–59, 64+)", "money", "Retirement", "IRS"),
    Figure("k401CatchUp6063", "401(k) catch-up (60–63)", "money", "Retirement", "IRS"),
    Figure("hsaSelf", "HSA, self-only", "money", "Retirement", "IRS"),
    Figure("hsaFamily", "HSA, family", "money", "Retirement", "IRS"),
    Figure("hsaCatchUp", "HSA catch-up (55+)", "money", "Retirement", "IRS"),
    Figure("rmdAge", "RMD starting age", "number", "Retirement", "IRS"),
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
]
BY_KEY = {f.key: f for f in FIGURES}

# The figures of a tax year, for every year a tax book may cover (ten back, S8.14): the IRS's
# limits and thresholds as they were. 2019's and 2020's returns were due on the postponed
# dates; the 60-63 catch-up starts in 2025 (before, it is the usual one); a 529 rolled over to
# a Roth from 2024; the RMD age was 70½ until 2019.
_PAST = (
    # year, IRA, catch-up, 401(k), catch-up, 60-63, HSA self, family, RMD age, gift
    # exclusion, 529 to Roth, QCD, Form 8615, federal due
    (2016, 5500, 1000, 18000, 6000, 6000, 3350, 6750, 70.5, 14000, 0, 100000, 2100, [4, 15]),
    (2017, 5500, 1000, 18000, 6000, 6000, 3400, 6750, 70.5, 14000, 0, 100000, 2100, [4, 15]),
    (2018, 5500, 1000, 18500, 6000, 6000, 3450, 6900, 70.5, 15000, 0, 100000, 2100, [4, 15]),
    (2019, 6000, 1000, 19000, 6000, 6000, 3500, 7000, 70.5, 15000, 0, 100000, 2200, [7, 15]),
    (2020, 6000, 1000, 19500, 6500, 6500, 3550, 7100, 72, 15000, 0, 100000, 2200, [5, 17]),
    (2021, 6000, 1000, 19500, 6500, 6500, 3600, 7200, 72, 15000, 0, 100000, 2200, [4, 15]),
    (2022, 6000, 1000, 20500, 6500, 6500, 3650, 7300, 72, 16000, 0, 100000, 2300, [4, 15]),
    (2023, 6500, 1000, 22500, 7500, 7500, 3850, 7750, 73, 17000, 0, 100000, 2500, [4, 15]),
    (2024, 7000, 1000, 23000, 7500, 7500, 4150, 8300, 73, 18000, 35000, 105000, 2600, [4, 15]),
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
    "rmdAge",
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
        }
        for row in _PAST
    },
    2025: {
        **_roth(2025),
        "iraLimit": 7000,
        "iraCatchUp": 1000,
        "k401Deferral": 23500,
        "k401CatchUp": 7500,
        "k401CatchUp6063": 11250,
        "hsaSelf": 4300,
        "hsaFamily": 8550,
        "hsaCatchUp": 1000,
        "rmdAge": 73,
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
        "iraLimit": 7500,
        "iraCatchUp": 1100,
        "k401Deferral": 24500,
        "k401CatchUp": 8000,
        "k401CatchUp6063": 11250,
        "hsaSelf": 4400,
        "hsaFamily": 8750,
        "hsaCatchUp": 1000,
        "rmdAge": 73,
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


# Required minimum distributions (S6.5, S8.6), shipped with the app and updated with it, kept
# once rather than by tax year: the law's starting age by year of birth, and the Uniform
# Lifetime Table's distribution periods, from IRS Publication 590-B (Appendix B, Table III;
# Treas. Reg. 1.401(a)(9)-9 as of 2022). The year's `rmdAge` figure above is the age a tax book
# reads for its own year; a projection runs on into years no table ships, so it reads the age
# a person's birth year sets (SECURE 2.0 Act §107): 72 born by 1950 (70½ before July 1949, a
# start long past for any projection), 73 born 1951–1959, 75 born 1960 or later.
RMD_SOURCE = "IRS Publication 590-B"
RMD_AGES = ((1950, 72), (1959, 73))
RMD_AGE_LATER = 75
UNIFORM_LIFETIME = {
    72: 27.4, 73: 26.5, 74: 25.5, 75: 24.6, 76: 23.7, 77: 22.9, 78: 22.0, 79: 21.1, 80: 20.2,
    81: 19.4, 82: 18.5, 83: 17.7, 84: 16.8, 85: 16.0, 86: 15.2, 87: 14.4, 88: 13.7, 89: 12.9,
    90: 12.2, 91: 11.5, 92: 10.8, 93: 10.1, 94: 9.5, 95: 8.9, 96: 8.4, 97: 7.8, 98: 7.3,
    99: 6.8, 100: 6.4, 101: 6.0, 102: 5.6, 103: 5.2, 104: 4.9, 105: 4.6, 106: 4.3, 107: 4.1,
    108: 3.9, 109: 3.7, 110: 3.5, 111: 3.4, 112: 3.3, 113: 3.1, 114: 3.0, 115: 2.9, 116: 2.8,
    117: 2.7, 118: 2.5, 119: 2.3, 120: 2.0,
}  # fmt: skip
UNIFORM_LAST = 120  # the table's last row, "120 and over"


def rmd_age(birth_year: int) -> int:
    """The age a person's required minimum distributions start at, by their year of birth."""
    for last, age in RMD_AGES:
        if birth_year <= last:
            return age
    return RMD_AGE_LATER


def rmd_period(age: int) -> float | None:
    """The Uniform Lifetime Table's distribution period at an age: a year's RMD is the balance
    at the end of the year before over it. None below the table's first age."""
    if age < min(UNIFORM_LIFETIME):
        return None
    return UNIFORM_LIFETIME[min(age, UNIFORM_LAST)]


def years() -> list[int]:
    return sorted(SHIPPED)


def _year(year: int) -> int:
    """A year the tables don't reach yet uses the latest one shipped."""
    known = years()
    return year if year in SHIPPED else (known[-1] if year > known[-1] else known[0])


def of_year(year: int) -> list[Figure]:
    """The figures a year ships: a past tax year has its tax figures only; the college costs
    and the metal per share start with the years that use them."""
    return [f for f in FIGURES if f.key in SHIPPED[_year(year)]]


def figures(s: Session, year: int) -> dict[str, object]:
    """A year's figures, with any admin's corrections. A figure a past year doesn't ship (one
    only today's figures need) is the earliest year's that has it. The year is the caller's to
    name, never taken for this one."""
    y = _year(year)
    out = {
        **{k: v for later in sorted(SHIPPED, reverse=True) for k, v in SHIPPED[later].items()},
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
    pass


def _finite(v) -> bool:
    """A number: never a yes or no, NaN or an infinity (R3.11)."""
    return isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)


def check(key: str, value) -> object:
    """One figure's own refusal; those that go together are `clashes`'."""
    f = BY_KEY.get(key)
    if f is None:
        raise Invalid("there is no such figure")
    if not _finite(value) or value < 0:
        raise Invalid("a number, zero or more")
    if f.kind == "percent" and value > 100:
        raise Invalid("a percentage up to 100")
    if f.kind == "month" and (value != int(value) or not 1 <= value <= 12):
        raise Invalid("a month")
    if key == "federalDueDay" and (value != int(value) or not 1 <= value <= 31):
        raise Invalid("a day of the month, 1 to 31")
    return int(value) if f.kind == "month" or key == "federalDueDay" else value


def clashes(values: dict) -> dict[str, str]:
    """Figures of a year that don't fit together, by the key to refuse and why: a phase-out's
    end at or below its start (S8.6), the due date's day one its month hasn't (S8.15.3)."""
    out = {}
    for status in ("Single", "Joint", "Separate"):
        start, end = values[f"rothPhaseOut{status}Start"], values[f"rothPhaseOut{status}End"]
        if end <= start:
            out[f"rothPhaseOut{status}End"] = "Must be above where the phase-out starts."
    try:
        dt.date(2001, int(values["federalDueMonth"]), int(values["federalDueDay"]))
    except ValueError:
        out["federalDueDay"] = "Must be a day its month has."
    return out
