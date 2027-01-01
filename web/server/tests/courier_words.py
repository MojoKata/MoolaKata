"""Courier's words, read from the checkout for the server's tests (requirements S19.7.3.4): the
server holds none of them, its image has no copy of them. The tests read what an email in the
outbox says as Courier would write it."""

import functools
import importlib.util
import sys
from types import ModuleType

from moolakata import paths

FOLDER = paths.ROOT / "courier" / "moolakata_courier"
PATH = FOLDER / "mail_templates.py"


@functools.cache
def templates() -> ModuleType:
    """Courier's templates and the words they take from its table (its `texts`, its copy of the
    formatter), loaded by their files under a package of their own, so nothing else of
    Courier's runs here."""
    package = "moolakata_courier_words"
    stub = ModuleType(package)
    stub.__path__ = [str(FOLDER)]
    sys.modules[package] = stub
    name = f"{package}.mail_templates"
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
