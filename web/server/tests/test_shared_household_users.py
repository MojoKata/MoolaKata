"""The users the browser tests make: each username is made by one test only. The household is
shared by every test on a worker, in whatever order they come (S17.5.2), so a name two tests
make is taken for whichever comes second, and its save is refused."""

import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent

# A user made on the household: joined, made through the API, or typed into a user's dialog.
MADE = re.compile(
    r"""\bjoin\(\s*\w+,\s*"(?P<joined>[^"]+)"
      | \busername="(?P<made>[^"]+)"
      | get_by_label\("Username",\s*exact=True\)\.fill\("(?P<typed>[^"]+)"\)""",
    re.X,
)
# The seeded users, typed only to be refused as taken.
SEEDED = {"admin", "john", "jane"}


def test_each_username_a_browser_test_makes_is_made_by_one_test_only():
    where = defaultdict(set)
    for path in sorted(HERE.glob("test_browser_*.py")):
        test = None
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if m := re.match(r"def (test_\w+)", line):
                test = m.group(1)
            for m in MADE.finditer(line):
                name = next(g for g in m.groups() if g)
                if name not in SEEDED:
                    where[name].add(f"{path.name}::{test or f'line {n}'}")
    assert where, "the pattern finds the users the tests make"
    assert {k: sorted(v) for k, v in where.items() if len(v) > 1} == {}
