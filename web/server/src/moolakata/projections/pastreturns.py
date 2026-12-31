"""Past years' returns (requirements S6.4.2.5, S16.21): each asset class's yearly return, as
shipped with MoolaKata and updated with the tax tables, that a Monte Carlo run drawing *from past
years* takes whole years of. Read only: a past year's return is history, not a figure an admin
corrects.

US stocks, bonds, cash, real estate and metals are Aswath Damodaran's historical returns (NYU
Stern), whose terms put no conditions on their use (docs/dependencies.md, Shipped data): the
workbook's *Returns by year* sheet, each a percentage to two places. International stocks and
crypto ship none: international stocks for want of an index whose terms let it ship, crypto as
it always follows its bitcoin model (S6.4.2.5.2).
"""

from dataclasses import dataclass

SOURCE = "Aswath Damodaran, NYU Stern: Historical Returns on Stocks, Bonds and Bills"
TAKEN = "2026-12-10"  # the date the workbook was taken


@dataclass(frozen=True)
class Series:
    asset_class: str
    series: str  # what it measures
    source: str


SERIES = [
    Series(
        "usStocks", "The S&P 500 with dividends (other large-company indexes before 1957)", SOURCE
    ),
    Series("bonds", "The 10-year US Treasury bond, its maturity kept at 10 years", SOURCE),
    Series("cash", "The 3-month US Treasury bill, at the year's average rate", SOURCE),
    Series(
        "realEstate",
        "US home prices (Shiller's series, the Case-Shiller index from 1977), their price alone",
        SOURCE,
    ),
    Series("metals", "Gold, by the ounce", SOURCE),
]
CLASSES = [s.asset_class for s in SERIES]

# Each year: its returns in percent, in the order of SERIES. From the workbook, never edited by
# hand: a new year's row and any year revised come with an update.
_ROWS = (
    (1928, 43.81, 0.84, 3.08, 1.49, 0.10),
    (1929, -8.30, 4.20, 3.16, -2.06, -0.15),
    (1930, -25.12, 4.54, 4.55, -4.30, 0.10),
    (1931, -43.84, -2.56, 2.31, -8.15, -17.38),
    (1932, -8.64, 8.79, 1.07, -10.47, 21.28),
    (1933, 49.98, 1.86, 0.96, -3.81, 27.26),
    (1934, -1.19, 7.96, 0.28, 2.91, 31.75),
    (1935, 46.74, 4.47, 0.17, 9.77, 0.43),
    (1936, 31.94, 5.02, 0.17, 3.22, 0.09),
    (1937, -35.34, 1.38, 0.28, 2.56, -0.23),
    (1938, 29.28, 4.21, 0.06, -0.87, 0.17),
    (1939, -1.10, 4.41, 0.05, -1.30, -1.23),
    (1940, -10.67, 5.40, 0.04, 3.31, -1.66),
    (1941, -12.77, -2.02, 0.13, -8.38, 0.00),
    (1942, 19.17, 2.29, 0.34, 3.33, 0.00),
    (1943, 25.06, 2.49, 0.38, 11.45, 0.00),
    (1944, 19.03, 2.58, 0.38, 16.58, 0.00),
    (1945, 35.82, 3.80, 0.38, 11.78, 2.54),
    (1946, -8.43, 3.13, 0.38, 24.10, 0.00),
    (1947, 5.20, 0.92, 0.60, 21.26, 0.00),
    (1948, 5.70, 1.95, 1.04, 2.06, 0.00),
    (1949, 18.30, 4.66, 1.12, 0.09, -8.70),
    (1950, 30.81, 0.43, 1.20, 3.64, 9.56),
    (1951, 23.68, -0.30, 1.52, 6.05, 0.00),
    (1952, 18.15, 2.27, 1.72, 4.41, -0.35),
    (1953, -1.21, 4.14, 1.89, 11.52, 0.69),
    (1954, 52.56, 3.29, 0.94, 0.92, 0.57),
    (1955, 32.60, -1.34, 1.72, 0.00, -0.03),
    (1956, 7.44, -2.26, 2.62, 0.91, -0.11),
    (1957, -10.46, 6.80, 3.22, 2.72, -0.11),
    (1958, 43.72, -2.10, 1.77, 0.66, 0.43),
    (1959, 12.06, -2.65, 3.39, 0.11, 0.00),
    (1960, 0.34, 11.64, 2.87, 0.77, 0.48),
    (1961, 26.64, 2.06, 2.35, 0.98, -0.06),
    (1962, -8.81, 5.69, 2.77, 0.32, -0.06),
    (1963, 22.61, 1.68, 3.16, 2.14, -0.40),
    (1964, 16.42, 3.73, 3.55, 1.26, 0.03),
    (1965, 12.40, 0.72, 3.95, 1.66, 0.06),
    (1966, -9.97, 2.91, 4.86, 1.22, 0.03),
    (1967, 23.80, -1.58, 4.29, 2.32, -0.51),
    (1968, 10.81, 3.27, 5.34, 4.13, 12.47),
    (1969, -8.24, -5.01, 6.67, 6.99, 5.01),
    (1970, 3.56, 16.75, 6.39, 8.22, -9.45),
    (1971, 14.22, 9.79, 4.33, 4.24, 16.69),
    (1972, 18.76, 2.82, 4.06, 2.98, 48.78),
    (1973, -14.31, 3.66, 7.04, 3.42, 72.96),
    (1974, -25.90, 1.99, 7.85, 10.07, 66.15),
    (1975, 37.00, 3.61, 5.79, 6.77, -24.80),
    (1976, 23.83, 15.98, 4.98, 8.18, -4.10),
    (1977, -6.98, 1.29, 5.26, 14.65, 22.64),
    (1978, 6.51, -0.78, 7.18, 15.72, 37.01),
    (1979, 18.52, 0.67, 10.05, 13.74, 126.55),
    (1980, 31.74, -2.99, 11.39, 7.40, 15.19),
    (1981, -4.70, 8.20, 14.04, 5.10, -32.60),
    (1982, 20.42, 32.81, 11.09, 0.56, 15.62),
    (1983, 22.34, 3.20, 8.95, 4.75, -16.80),
    (1984, 6.15, 13.73, 9.92, 4.68, -19.38),
    (1985, 31.24, 25.71, 7.72, 7.47, 6.00),
    (1986, 18.49, 24.28, 6.15, 9.61, 18.96),
    (1987, 5.81, -4.96, 5.96, 7.85, 24.53),
    (1988, 16.54, 8.22, 6.89, 7.22, -15.26),
    (1989, 31.48, 17.69, 8.39, 4.39, -2.84),
    (1990, -3.06, 6.24, 7.75, -0.69, -3.11),
    (1991, 30.23, 15.00, 5.54, -0.17, -8.56),
    (1992, 7.49, 9.36, 3.51, 0.82, -5.73),
    (1993, 9.97, 14.21, 3.07, 2.16, 17.68),
    (1994, 1.33, -8.04, 4.37, 2.52, -2.17),
    (1995, 37.20, 23.48, 5.66, 1.79, 0.98),
    (1996, 22.68, 1.43, 5.15, 2.43, -4.59),
    (1997, 33.10, 9.94, 5.20, 4.02, -21.41),
    (1998, 28.34, 14.92, 4.91, 6.44, -0.83),
    (1999, 20.89, -8.25, 4.78, 7.68, 0.85),
    (2000, -9.03, 16.66, 6.00, 9.29, -5.44),
    (2001, -11.85, 5.57, 3.48, 6.68, 0.75),
    (2002, -21.97, 15.12, 1.64, 9.56, 25.57),
    (2003, 28.36, 0.38, 1.03, 9.81, 19.89),
    (2004, 10.74, 4.49, 1.40, 13.64, 4.65),
    (2005, 4.83, 2.87, 3.22, 13.51, 17.77),
    (2006, 15.61, 1.96, 4.85, 1.73, 23.20),
    (2007, 5.48, 10.21, 4.48, -5.40, 31.92),
    (2008, -36.55, 20.10, 1.40, -12.00, 4.32),
    (2009, 25.94, -11.12, 0.15, -3.85, 25.04),
    (2010, 14.82, 8.46, 0.14, -4.12, 29.24),
    (2011, 2.10, 16.04, 0.05, -3.89, 12.02),
    (2012, 15.89, 2.97, 0.09, 6.44, 5.68),
    (2013, 32.15, -9.10, 0.06, 10.72, -27.61),
    (2014, 13.52, 10.75, 0.03, 4.50, 0.12),
    (2015, 1.38, 1.28, 0.05, 5.19, -12.11),
    (2016, 11.77, 0.69, 0.32, 5.31, 8.10),
    (2017, 21.61, 2.80, 0.95, 6.21, 12.66),
    (2018, -4.23, -0.02, 1.97, 4.52, -0.93),
    (2019, 31.21, 9.64, 2.11, 3.69, 19.08),
    (2020, 18.02, 11.33, 0.36, 10.43, 24.17),
    (2021, 28.47, -4.42, 0.04, 18.86, -3.75),
    (2022, -18.04, -17.83, 2.09, 5.65, 0.55),
    (2023, 26.06, 3.88, 5.28, 5.68, 13.26),
    (2024, 24.88, -1.64, 5.18, 3.96, 25.96),
    (2025, 17.72, 7.80, 4.21, 1.58, 66.22),
)  # fmt: skip

# Each class's return by year, as a fraction.
RETURNS: dict[str, dict[int, float]] = {
    c: {row[0]: row[1 + i] / 100 for row in _ROWS} for i, c in enumerate(CLASSES)
}
FIRST = min(row[0] for row in _ROWS)
LAST = max(row[0] for row in _ROWS)


def first_last(asset_class: str) -> tuple[int, int] | None:
    """The first and last year a class ships, or None for one that ships none."""
    years = RETURNS.get(asset_class)
    return (min(years), max(years)) if years else None


def shipped(start: int, end: int) -> bool:
    """Whether the span from `start` to `end` holds a year any class ships."""
    return start <= LAST and end >= FIRST and start <= end


def span_returns(start: int, end: int) -> dict[str, list[float | None]]:
    """Each class that ships returns, its return for each year of the span in order, None for a
    year it has none of (S6.4.2.5.1)."""
    return {c: [RETURNS[c].get(y) for y in range(start, end + 1)] for c in CLASSES}


def missing(asset_class: str, start: int, end: int) -> dict | None:
    """How a class held is drawn from its assumptions over the span (S6.4.2.5.1): None when the
    span is all years it ships; else `before` its first year and `after` its last, each the
    year or None, both None when it has no year of the span."""
    have = first_last(asset_class)
    if have is not None and have[0] <= start and end <= have[1]:
        return None
    if have is None or end < have[0] or start > have[1]:
        return {"before": None, "after": None}
    return {
        "before": have[0] if start < have[0] else None,
        "after": have[1] if end > have[1] else None,
    }
