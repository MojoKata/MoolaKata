"""Courier's words, read from the checkout for the server's tests (requirements S19.7.3.4): the
server holds none of them, its image has no copy of them. The tests read what an email in the
outbox says as Courier would write it."""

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


def subject(w) -> str:
    """An outbox email's subject, as Courier writes it."""
    return templates().render(w.template, w.values).subject


def text(w) -> str:
    """An outbox email's text part, as Courier writes it."""
    return templates().render(w.template, w.values).text
