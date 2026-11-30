"""Mutation runs (requirements S17.5.12, docs/mutation-testing.md): the mutation skill's script,
agents/skills/mutation/mutate.py, with this project's config, web/server/mutation.toml.
`web/dev.sh mutate` runs the script itself; this module loads it, set up with the config, for
what reads the runs here (the hardening page, from the records) and for the config's tests."""

import importlib.util

from .. import paths

CONFIG = paths.WEB / "server" / "mutation.toml"
SCRIPT = paths.ROOT / "agents" / "skills" / "mutation" / "mutate.py"


def _load():
    spec = importlib.util.spec_from_file_location("mutation_skill", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.setup(CONFIG)
    return module


core = _load()
RECORDS = core.RECORDS  # each run's record, <name>.json, and survivors/<area>.json
COUNTED = core.COUNTED  # a record's outcomes, in order


def main(argv: list[str] | None = None) -> int:
    return core.main(argv)
