"""The lines every web/release.sh command reports (docs/RELEASE.md): one for each thing it checks
or does, `ok` or `FAIL` with how to fix it, `todo` for a step left to a person, then one verdict
line, whose word the exit status repeats. web/release.sh's own bash commands print the same
forms (its `ok`, `fail` and `verdict`)."""

import sys
from typing import TextIO


def problems(n: int) -> str:
    return f"{n} problem" if n == 1 else f"{n} problems"


def line(kind: str, what: str, fix: str = "") -> str:
    """`ok    what`, `FAIL  what (fix)` or `todo  what`: the word padded so the lines align."""
    return f"{kind:<5} {what}" + (f" ({fix})" if fix else "")


class Report:
    def __init__(self, command: str, out: TextIO | None = None):
        self.command = command
        self.out = out or sys.stdout
        self.failed: list[str] = []
        self.todos: list[str] = []

    def _print(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def ok(self, what: str) -> None:
        self._print(line("ok", what))

    def fail(self, what: str, fix: str = "") -> None:
        self.failed.append(what)
        self._print(line("FAIL", what, fix))

    def todo(self, what: str) -> None:
        """A step the command can't do alone, named for the person who does it."""
        self.todos.append(what)
        self._print(line("todo", what))

    def check(self, passed: bool, what: str, fix: str) -> bool:
        if passed:
            self.ok(what)
        else:
            self.fail(what, fix)
        return passed

    def note(self, text: str) -> None:
        """A line that is neither a check nor a step: a value found, what to run next."""
        self._print(f"      {text}")

    def verdict(self) -> int:
        """The last line, and the exit status: 0 only when nothing failed."""
        if self.failed:
            self._print(f"release.sh {self.command}: FAILED: {problems(len(self.failed))}")
            return 1
        left = len(self.todos)
        tail = f", {left} step{'s' if left != 1 else ''} left to a person (todo)" if left else ""
        self._print(f"release.sh {self.command}: ok{tail}")
        return 0
