"""CI's parts split by measured time (S17.10.1, tests/parts.py): every test in exactly one
part, an xdist_group's tests together, the heavy ones spread, a part's other checks weighed in
its share, and the times gathered from several runs' parts."""

import json

import parts
import pytest

from moolakata.dev import citimes


def test_the_heaviest_go_first_each_to_the_part_with_the_least():
    assert parts.assign([30, 30, 30, 30, 1, 1, 1, 1], 4) == [0, 1, 2, 3, 0, 1, 2, 3]
    # 10 and 6 apart, 5 beside the 6, then 4 beside the 10: 14 / 11.
    assert parts.assign([4, 10, 5, 6], 2) == [0, 0, 1, 1]
    # Equal weights spread in order, as the count's split did.
    assert parts.assign([1.0] * 7, 3) == [0, 1, 2, 0, 1, 2, 0]


def items():
    """Four worlds of 30 s that a split by count put in one part, a group, short tests."""
    out = [(f"tests/test_w.py::test_a_world[{i}]", None) for i in range(28)]
    out += [("tests/test_g.py::test_one", "g"), ("tests/test_g.py::test_two", "g")]
    out += [(f"tests/test_s.py::test_{i}", None) for i in range(40)]
    return out


TIMES = {f"tests/test_w.py::test_a_world[{i}]": 30.0 for i in range(0, 28, 7)}
TIMES |= {"tests/test_g.py::test_one": 20.0, "tests/test_g.py::test_two": 20.0}


def test_every_test_is_in_exactly_one_part_and_a_group_stays_whole():
    tests = items()
    chosen = [parts.choose(tests, k, 7, TIMES, 0.2) for k in range(1, 8)]
    for i, _ in enumerate(tests):
        assert sum(c[i] for c in chosen) == 1, tests[i]
    group = [k for k, c in enumerate(chosen) for i, t in enumerate(tests) if c[i] and t[1] == "g"]
    assert len(set(group)) == 1 and len(group) == 2
    # The same choice every time: each xdist worker makes it on its own.
    assert chosen == [parts.choose(tests, k, 7, TIMES, 0.2) for k in range(1, 8)]


def test_the_heavy_ones_are_spread_where_counting_put_them_together():
    """Every seventh test is a 30 s world: by count all four fell in part 1."""
    tests = items()
    by_count = [sum(TIMES.get(t, 0.2) for i, (t, _) in enumerate(tests) if i % 7 == k)
                for k in range(7)]  # fmt: skip
    by_time = []
    for k in range(1, 8):
        keep = parts.choose(tests, k, 7, TIMES, 0.2)
        by_time.append(sum(TIMES.get(t, 0.2) for (t, _), ok in zip(tests, keep, strict=True) if ok))
    assert max(by_count) > 120 and max(by_time) <= 42
    assert sum(by_time) == sum(by_count)


def test_a_run_writes_its_long_tests_by_name_and_the_short_ones_as_a_total():
    r = parts.Recorder()
    for phase in (0.5, 0.75, 0.1):  # setup, call, teardown
        r.add("tests/test_a.py::test_long", phase)
    r.add("tests/test_a.py::test_short", 0.25)
    r.add("tests/test_a.py::test_other", 0.25)
    assert r.written() == {"tests": {"tests/test_a.py::test_long": 1.4}, "shortTotal": 0.5,
                           "shortCount": 2}  # fmt: skip


def test_a_runs_parts_are_gathered_into_one_file(tmp_path):
    a = {"tests": {"tests/test_a.py::x": 3.0}, "shortTotal": 1.0, "shortCount": 4}
    b = {"tests": {"tests/test_b.py::y": 2.0}, "shortTotal": 2.0, "shortCount": 8}
    assert citimes.gathered([{"tests-1.json": a, "tests-2.json": b}]) == {
        "short": 0.25, "ahead": {},
        "tests": {"tests/test_a.py::x": 3.0, "tests/test_b.py::y": 2.0},
    }  # fmt: skip
    path = tmp_path / "durations.json"
    path.write_text(json.dumps(citimes.gathered([{"tests-1.json": a, "tests-2.json": b}])))
    got = ({"tests/test_a.py::x": 3.0, "tests/test_b.py::y": 2.0}, 0.25, {})
    assert parts.load(path) == got
    assert parts.load(tmp_path / "none.json") == ({}, 1.0, {})
    path.write_text(json.dumps({"short": 0.25, "tests": {}}))
    assert parts.load(path) == ({}, 0.25, {}), "a file from before the checks were measured"


def test_several_runs_are_averaged_test_by_test_so_one_slow_runner_moves_little():
    """A test's time is the mean of the runs that named it, a short test's the mean of every
    short one, and each check's the mean of the runs that measured it."""
    first = {
        "tests-1.json": {"tests": {"t::a": 3.0}, "shortTotal": 1.0, "shortCount": 4},
        "tests-1.checks.json": {"static": 50},
        "tests-2.json": {"tests": {"t::b": 2.0}, "shortTotal": 2.0, "shortCount": 8},
    }
    second = {
        "tests-1.json": {"tests": {"t::a": 5.0, "t::c": 1.5}, "shortTotal": 3.0, "shortCount": 4},
        "tests-1.checks.json": {"static": 71},
        "tests-9.checks.json": {"connector": 20},
    }
    assert citimes.gathered([first, second]) == {
        "short": 0.375,
        "ahead": {"connector": 20.0, "static": 60.5},
        "tests": {"t::a": 4.0, "t::b": 2.0, "t::c": 1.5},
    }
    assert citimes.gathered([{}])["short"] == 1.0, "no short test measured"


def test_the_committed_times_name_tests_of_at_least_keep_seconds():
    if not parts.DURATIONS.exists():
        return
    times, short, ahead = parts.load(parts.DURATIONS)
    assert 0 < short < parts.KEEP
    assert all(t >= parts.KEEP and "::" in n for n, t in times.items())
    assert set(ahead) <= {"static", "connector"}


def test_a_part_running_a_check_beside_its_tests_starts_with_its_time_on_every_worker():
    """S17.10.1: the server's first part runs the static checks and its last the connector's
    tests on top of their share. Each part's tests run on its 4 workers, so a check of 60 s is
    240 s of their tests: the split gives that part so much less."""
    start = parts.ahead("1:static 3:connector", 3, {"static": 60.0, "connector": 15.0}, 4)
    assert start == [240.0, 0.0, 60.0]
    assert parts.ahead("", 3, {"static": 60.0}, 4) == [0.0, 0.0, 0.0]
    assert parts.ahead("2:nothing", 2, {}, 4) == [0.0, 0.0], "a check not yet measured"
    for wrong in ("4:static", "0:static", "1:"):
        with pytest.raises(AssertionError):
            parts.ahead(wrong, 3, {}, 4)
    # 30 tests of 10 s across 3 parts, 100 s each by count; the checks even it out instead.
    tests = [(f"tests/test_t.py::test_{i}", None) for i in range(30)]
    times = {t: 10.0 for t, _ in tests}
    share = [sum(parts.choose(tests, k, 3, times, 0.2, start)) * 10.0 for k in (1, 2, 3)]
    assert share == [0.0, 180.0, 120.0]
    assert [a + b for a, b in zip(start, share, strict=True)] == [240.0, 180.0, 180.0]
    assert parts.assign([5, 5], 2, [0.0, 3.0]) == [0, 1]


def test_conftest_splits_the_parts_with_the_checks_they_run_and_their_workers(
    tmp_path, monkeypatch
):  # fmt: skip
    """The split as each xdist worker makes it, from MK_TEST_PART, MK_TEST_AHEAD, the workers
    of its run and the times."""
    import conftest

    monkeypatch.setattr(parts, "DURATIONS", tmp_path / "durations.json")
    monkeypatch.delenv("MK_TIMINGS", raising=False)  # set in CI's parts: this test's own times
    times = {"short": 0.5, "ahead": {"static": 20.0}, "tests": {"tests/test_t.py::test_0": 100.0}}
    parts.DURATIONS.write_text(json.dumps(times))
    monkeypatch.setenv("MK_TEST_AHEAD", "1:static")
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "4")

    class Item:
        def __init__(self, nodeid):
            self.nodeid = nodeid

        def get_closest_marker(self, _name):
            return None

    class Hook:
        def pytest_deselected(self, items):
            pass

    class Config:
        hook = Hook()

    # Part 1 starts at 80 s (20 s on each of 4 workers): the 100 s test goes to part 2, and
    # the short one to part 1, the lighter then.
    for k, want in ((1, "tests/test_t.py::test_1"), (2, "tests/test_t.py::test_0")):
        monkeypatch.setenv("MK_TEST_PART", f"{k}/2")
        items = [Item("tests/test_t.py::test_0"), Item("tests/test_t.py::test_1")]
        conftest.pytest_collection_modifyitems(Config, items)
        assert [i.nodeid for i in items] == [want]


def test_a_part_splits_by_the_times_mk_timings_names_and_says_which_in_its_log(
    tmp_path, monkeypatch
):  # fmt: skip
    """S17.10.1: CI's first job hands every part of a run the same file (MK_TIMINGS); without
    it, durations.json. A part whose MK_TIMINGS file is missing stops rather than split by
    other times than the rest of its run. Its log's header says which times it used."""
    import conftest

    monkeypatch.setattr(parts, "DURATIONS", tmp_path / "durations.json")
    parts.DURATIONS.write_text(json.dumps({"short": 0.5, "tests": {"t::a": 2.0}}))
    handed = tmp_path / "timings" / "durations.json"
    handed.parent.mkdir()
    handed.write_text(json.dumps({"short": 0.25, "ahead": {"static": 9.0}, "tests": {"t::b": 3.0},
                                  "from": "the mean of main's check runs 11 12"}))  # fmt: skip
    monkeypatch.delenv("MK_TIMINGS", raising=False)
    assert parts.timings() == parts.DURATIONS
    assert parts.load() == ({"t::a": 2.0}, 0.5, {})
    assert parts.source() == str(parts.DURATIONS), "a file that does not say: its path"
    monkeypatch.setenv("MK_TIMINGS", str(handed))
    assert parts.load() == ({"t::b": 3.0}, 0.25, {"static": 9.0})
    assert parts.source() == "the mean of main's check runs 11 12"
    monkeypatch.setenv("MK_TEST_PART", "2/9")
    assert conftest.pytest_report_header(None) == (
        "MK_TEST_PART=2/9, split by the mean of main's check runs 11 12"
    )
    monkeypatch.delenv("MK_TEST_PART")
    assert conftest.pytest_report_header(None) is None, "no parts: nothing to say"
    monkeypatch.setenv("MK_TIMINGS", str(tmp_path / "gone.json"))
    with pytest.raises(AssertionError, match=r"gone\.json: no such file"):
        parts.load()
    monkeypatch.delenv("MK_TIMINGS")
    assert "missing" in parts.source(tmp_path / "none.json")
