"""The parts of web/release.sh written in Python (docs/RELEASE.md), each ending with its verdict.

python -m moolakata.dev.release check-docker-hub [VERSION] [--yes]
python -m moolakata.dev.release check-ghcr
python -m moolakata.dev.release prepare VERSION
python -m moolakata.dev.release deploy VERSION [--lab] [--hosts FILE] [--only NAME,..]
                                               [--no-record]
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from ... import paths
from . import hosts as host_file
from . import images, registries
from .report import Report


def version(text: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", text):
        raise argparse.ArgumentTypeError(f"must be a version like 0.2.0: {text}")
    return text


def release_of_tree() -> str:
    """The release the tree is at or heading for: web/VERSION without its -dev."""
    return paths.version().removesuffix("-dev")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="web/release.sh", description=__doc__)
    # Run inside another command of release.sh (setup, watch, check, publish): its lines are that
    # command's, with no verdict of its own, and its exit status is the number of its problems.
    p.add_argument("--part", action="store_true", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)
    hub = sub.add_parser("check-docker-hub")
    hub.add_argument("version", nargs="?", type=version, default=None)
    hub.add_argument("--yes", action="store_true", help="make the changes without asking")
    sub.add_parser("check-ghcr")
    prep = sub.add_parser("prepare")
    prep.add_argument("version", type=version)
    dep = sub.add_parser("deploy")
    dep.add_argument("version", type=version)
    dep.add_argument("--lab", action="store_true", help="this machine's Docker and the TrueNAS lab")
    dep.add_argument("--hosts", type=Path, default=host_file.FILE)
    dep.add_argument("--only", default="", help="these hosts of the file alone, by name")
    dep.add_argument("--no-record", action="store_true", help="no branch, no pull request")
    a = p.parse_args(argv)
    report = Report(a.cmd)
    listed = images.load()
    if a.cmd == "check-docker-hub":
        registries.check_docker_hub(listed, report, a.version or "", release_of_tree(), a.yes)
    elif a.cmd == "check-ghcr":
        registries.check_ghcr(listed, report)
    elif a.cmd == "prepare":
        from .prepare import prepare

        def hub_check(listed, report):
            registries.check_docker_hub(listed, report, "", a.version)

        prepare(a.version, report, hub=hub_check)
    elif a.cmd == "deploy":
        from .deploy import deploy

        if a.lab:
            done = subprocess.run(
                ["docker", "version", "--format", "{{.Server.Version}}"],  # noqa: S607
                capture_output=True,
                text=True,
            )
            chosen, problems = host_file.lab_hosts(done.stdout.strip()), []
        else:
            chosen, problems = host_file.load(a.hosts)
        only = {n for n in a.only.split(",") if n}
        unknown = only - {h.name for h in chosen}
        problems += [f"--only names {n}, which is not a host there" for n in sorted(unknown)]
        for line in problems:
            # A problem of the file names its fix already; one of --only gets the file's shape.
            fix = "" if line.startswith("no hosts:") else "docs/RELEASE.md §10 gives its shape"
            report.fail(line, fix)

        if not problems:
            deploy(
                a.version,
                [h for h in chosen if not only or h.name in only],
                report,
                record_it=not a.no_record,
            )
    if a.part:
        return min(len(report.failed), 100)
    return report.verdict()


if __name__ == "__main__":
    sys.exit(main())
