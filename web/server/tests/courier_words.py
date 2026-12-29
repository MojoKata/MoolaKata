"""Courier's templates, read from the checkout for the server's tests (requirements S19.7.3.4).
The server holds none of an email's words: its image has no copy of them. Its tests hold every
email it makes to Courier's own check (conftest's `_emails_held_to_couriers_check`), and read
what an email in the outbox says as Courier would write it."""

import functools
import importlib.util
import sys
from types import ModuleType

from moolakata import paths

PATH = paths.ROOT / "courier" / "moolakata_courier" / "mail_templates.py"


@functools.cache
def templates() -> ModuleType:
    name = "moolakata_courier_mail_templates"
    spec = importlib.util.spec_from_file_location(name, PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


def check(template: str, values, address: str | None) -> dict:
    """Courier's own check of an email's values, as `mail.check` in the tests."""
    return templates().check(template, values, address)


def subject(w) -> str:
    """An outbox email's subject, as Courier writes it."""
    return templates().render(w.template, w.values).subject


def text(w) -> str:
    """An outbox email's text part, as Courier writes it."""
    return templates().render(w.template, w.values).text
