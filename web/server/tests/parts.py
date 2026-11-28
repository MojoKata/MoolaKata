"""CI's parts (requirements S17.10.1): `MK_TEST_PART=k/n` keeps the k-th of n parts of the tests
the marks chose, split by measured time so the parts take about as long as each other. A unit
is a test, or an xdist_group's tests together (they run one after another); each weighs its
tests' times from `durations.json`, a test not named there what a short test takes. A part that
runs a check beside its tests (`MK_TEST_AHEAD`: the server's first part runs the static checks
and its last the connector's tests) starts with that check's time on each of its workers, which
wait for it. The units go longest first, each to the part with the least so far, the first such
on a tie: every xdist worker collects the same tests, so each makes the same choice. Times out
of date make the parts less even, never a test run twice or not at all.

With `MK_DURATIONS=<file>`, a run writes what its tests took (setup, call and teardown): those
of at least KEEP seconds by name, the rest as a total and a count; `web/check` writes what its
other parts took beside it (`.checks.json` for `.json`). `web/dev.sh ci-durations` gathers
several CI runs' files into `durations.json`, each time the mean of the runs that measured it,
so one slow runner moves the split little."""

import json
from collections import defaultdict
from pathlib import Path

DURATIONS = Path(__file__).parent / "durations.json"
KEEP = 1.0  # seconds: a test at least this long is named in durations.json


def load(path: Path | None = None) -> tuple[dict[str, float], float, dict[str, float]]:
    """The named tests' times, what a test not named takes, and each check's beside them."""
    path = path or DURATIONS
    if not path.exists():
        return {}, 1.0, {}
    d = json.loads(path.read_text())
    return d["tests"], d["short"], d.get("ahead", {})


def ahead(given: str, n: int, took: dict[str, float], workers: int) -> list[float]:
    """Each part's start, from `given` (`1:static 9:connector`: the parts that run a check
    beside their tests): the check's time on each of the part's workers, a check not measured
    yet nothing."""
    start = [0.0] * n
    for word in given.split():
        k, _, name = word.partition(":")
        assert name and 1 <= int(k) <= n, f"MK_TEST_AHEAD: {word} for {n} parts"
        start[int(k) - 1] += took.get(name, 0.0) * workers
    return start


def assign(weights: list[float], n: int, start: list[float] | None = None) -> list[int]:
    """Each unit's part (0 to n-1): the heaviest first, each to the part with the least, the
    parts starting from `start` (nothing by default)."""
    load = list(start) if start else [0.0] * n
    out = [0] * len(weights)
    for i in sorted(range(len(weights)), key=lambda i: (-weights[i], i)):
        p = min(range(n), key=lambda j: (load[j], j))
        out[i] = p
        load[p] += weights[i]
    return out


def choose(items: list[tuple[str, str | None]], k: int, n: int, times: dict[str, float],
           short: float, start: list[float] | None = None) -> list[bool]:  # fmt: skip
    """Whether each test, given as (node id, its xdist_group or None), is in part k of n."""
    units: dict[str, list[int]] = {}
    for i, (nodeid, group) in enumerate(items):
        units.setdefault(f"group:{group}" if group else nodeid, []).append(i)
    keys = list(units)
    weights = [sum(times.get(items[i][0], short) for i in units[u]) for u in keys]
    part = assign(weights, n, start)
    keep = [False] * len(items)
    for u, p in zip(keys, part, strict=True):
        for i in units[u]:
            keep[i] = p == k - 1
    return keep


class Recorder:
    """What each test took, added up over its phases, for MK_DURATIONS."""

    def __init__(self) -> None:
        self.took: dict[str, float] = defaultdict(float)

    def add(self, nodeid: str, duration: float) -> None:
        self.took[nodeid] += duration

    def written(self) -> dict:
        long = {t: round(s, 1) for t, s in sorted(self.took.items()) if s >= KEEP}
        rest = [s for s in self.took.values() if s < KEEP]
        return {"tests": long, "shortTotal": round(sum(rest), 2), "shortCount": len(rest)}
