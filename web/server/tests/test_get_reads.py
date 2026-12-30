"""A GET only reads (requirements S14.1.4): no GET handler opens a write transaction
(`Database.tx()`, BEGIN IMMEDIATE), which takes the database's one write lock, so a slow GET
would hold up every write, and a GET waiting on another's lock fails as "database is locked".

Read from the code: each GET route's handler, and every function of the server's it can reach
by name (its own module's, one it imports, a module's function called through it, one passed
as an argument, or a dependency named in `Depends(...)`), is searched for `.tx(`. The few that
must write while answering a GET are listed in WRITES with their reasons; the search stops at
them."""

import ast
import textwrap
from pathlib import Path

from moolakata import paths

SRC = paths.ROOT / "web" / "server" / "src" / "moolakata"

# The functions a GET may reach that write, each with why it must.
WRITES = {
    "moolakata.ui.deps._resolve": "a session ended, rotated or touched once a minute (S13.7.1)",
    "moolakata.ui.linked._note_viewed": "who viewed linked data, once an hour (S11.8)",
    "moolakata.releases.catalog.drew": (
        "an entry's first draw of a copy, once per entry per server run (S11.7.5)"
    ),
    "moolakata.ui.settings.opened_email": "a kept email opened is recorded (S10.2)",
    "moolakata.links.keys.signing_key": "the link key, made the first time it is needed (S11.1.3)",
}

Key = tuple[str, str]  # (module, function)


def _module(root: Path, path: Path) -> tuple[str, str]:
    """The module's name, and the name relative imports start from (a package's own)."""
    parts = list(path.relative_to(root.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        return ".".join(parts[:-1]), ".".join(parts)
    return ".".join(parts), ".".join(parts)


def _source(base: str, level: int, module: str | None) -> str:
    if level == 0:
        return module or ""
    parts = base.split(".")[:-level]
    return ".".join(parts + ([module] if module else []))


def _is_get(f) -> bool:
    for d in f.decorator_list:
        if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)):
            continue
        if d.func.attr == "get":
            return True
        if d.func.attr == "api_route":
            methods = next((k.value for k in d.keywords if k.arg == "methods"), None)
            if methods is not None and "GET" in ast.literal_eval(methods):
                return True
    return False


class Graph:
    """The server's functions, by module and name: what each calls, which open `.tx(`, and
    which are GET handlers."""

    def __init__(self, sources: dict[str, tuple[str, str]]) -> None:
        self.calls: dict[Key, set[Key]] = {}
        self.writes: dict[Key, list[int]] = {}
        self.gets: list[Key] = []
        for module, (base, text) in sources.items():
            self._read(module, base, ast.parse(text), set(sources))

    def _read(self, module: str, base: str, tree, modules: set[str]) -> None:
        names: dict[str, Key] = {}  # a name imported from a module
        aliases: dict[str, str] = {}  # a name for a module
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                src = _source(base, n.level, n.module)
                for a in n.names:
                    if f"{src}.{a.name}" in modules:
                        aliases[a.asname or a.name] = f"{src}.{a.name}"
                    else:
                        names[a.asname or a.name] = (src, a.name)
            elif isinstance(n, ast.Import):
                for a in n.names:
                    if a.name in modules:
                        aliases[a.asname or a.name] = a.name
        own = {
            n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }

        def target(e) -> Key | None:
            if isinstance(e, ast.Name):
                if e.id in own:
                    return (module, e.id)
                return names.get(e.id)
            if (
                isinstance(e, ast.Attribute)
                and isinstance(e.value, ast.Name)
                and e.value.id in aliases
            ):
                return (aliases[e.value.id], e.attr)
            return None

        for f in ast.walk(tree):
            if not isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            key = (module, f.name)
            calls = self.calls.setdefault(key, set())
            writes = self.writes.setdefault(key, [])
            if _is_get(f):
                self.gets.append(key)
            for c in ast.walk(f):
                if not isinstance(c, ast.Call):
                    continue
                if isinstance(c.func, ast.Attribute) and c.func.attr == "tx":
                    writes.append(c.lineno)
                # The function called, a function passed to it, and a dependency.
                for e in [c.func, *c.args, *(k.value for k in c.keywords)]:
                    if (t := target(e)) is not None:
                        calls.add(t)

    def reached(self, start: Key, stop=frozenset()) -> dict[Key, list[str]]:
        """Each function reached from `start` that opens `.tx(`, with the path to it; the
        search goes no further than those in `stop`."""
        paths_ = {start: [f"{start[0]}.{start[1]}"]}
        queue, found = [start], {}
        while queue:
            k = queue.pop(0)
            if self.writes.get(k):
                found[k] = paths_[k]
            if f"{k[0]}.{k[1]}" in stop:
                continue
            for c in sorted(self.calls.get(k, ())):
                if c in self.calls and c not in paths_:
                    paths_[c] = [*paths_[k], f"{c[0]}.{c[1]}"]
                    queue.append(c)
        return found


def _server() -> Graph:
    sources = {}
    for path in sorted(SRC.rglob("*.py")):
        module, base = _module(SRC, path)
        sources[module] = (base, path.read_text())
    return Graph(sources)


def test_no_get_opens_a_write_transaction():
    g = _server()
    assert len(g.gets) > 100  # every route module read
    problems = [
        f"GET {get[0]}.{get[1]} writes: {' -> '.join(path)}"
        for get in g.gets
        for k, path in g.reached(get, frozenset(WRITES)).items()
        if f"{k[0]}.{k[1]}" not in WRITES
    ]
    assert not problems, "\n".join(problems)


def test_each_listed_write_still_writes_and_a_get_reaches_it():
    g = _server()
    reached = {f"{k[0]}.{k[1]}" for get in g.gets for k in g.reached(get, frozenset(WRITES))}
    for name in WRITES:
        module, _, fn = name.rpartition(".")
        assert g.writes.get((module, fn)), f"{name} opens no write: take it off WRITES"
        assert name in reached, f"no GET reaches {name}: take it off WRITES"


# The test's own rules.


def _graph(**modules: str) -> Graph:
    sources = {}
    for name, text in modules.items():
        module = f"pkg.{name}"
        sources[module] = (module, textwrap.dedent(text))
    return Graph(sources)


def _found(g: Graph, get: str, stop=frozenset()) -> dict[str, list[str]]:
    module, _, fn = get.rpartition(".")
    return {f"{k[0]}.{k[1]}": p for k, p in g.reached((module, fn), stop).items()}


def test_a_write_reached_through_another_module_is_found_with_its_path():
    g = _graph(
        routes="""
        from . import helpers
        from .deps import who

        @router.get("/a")
        def a(c=Depends(who)):
            return helpers.load()
        """,
        helpers="""
        def load():
            return _save()

        def _save():
            with srv.db.tx(user="u") as s:
                pass
        """,
        deps="""
        def who():
            with srv.db.read(user="u") as s:
                pass
        """,
    )
    assert g.gets == [("pkg.routes", "a")]
    assert _found(g, "pkg.routes.a") == {
        "pkg.helpers._save": ["pkg.routes.a", "pkg.helpers.load", "pkg.helpers._save"]
    }


def test_a_dependency_and_a_function_passed_along_are_followed():
    g = _graph(
        routes="""
        from .deps import admin

        def _touch():
            with srv.db.tx(unscoped="x"):
                pass

        @router.get("/b")
        def b(c=Depends(admin)):
            return run(_touch)

        @router.api_route("/c", methods=["GET", "POST"])
        def c():
            pass

        @router.post("/d")
        def d():
            _touch()
        """,
        deps="""
        def admin(c=Depends(caller)):
            return c

        def caller():
            with srv.db.tx(unscoped="session"):
                pass
        """,
    )
    assert sorted(g.gets) == [("pkg.routes", "b"), ("pkg.routes", "c")]
    assert set(_found(g, "pkg.routes.b")) == {"pkg.routes._touch", "pkg.deps.caller"}
    assert _found(g, "pkg.routes.c") == {}


def test_the_search_stops_at_a_listed_write():
    g = _graph(
        routes="""
        @router.get("/e")
        def e():
            noted()

        def noted():
            with srv.db.tx(user="u"):
                pass
            deeper()

        def deeper():
            with srv.db.tx(user="u"):
                pass
        """
    )
    assert set(_found(g, "pkg.routes.e")) == {"pkg.routes.noted", "pkg.routes.deeper"}
    assert set(_found(g, "pkg.routes.e", frozenset({"pkg.routes.noted"}))) == {"pkg.routes.noted"}


def test_a_package_reads_its_relative_imports_from_itself(tmp_path):
    (tmp_path / "pkg" / "sub").mkdir(parents=True)
    init = tmp_path / "pkg" / "sub" / "__init__.py"
    assert _module(tmp_path / "pkg", init) == ("pkg.sub", "pkg.sub.__init__")
    assert _source("pkg.sub.__init__", 1, "x") == "pkg.sub.x"
    assert _source("pkg.sub.mod", 2, None) == "pkg"
    assert _source("pkg.sub.mod", 0, "os") == "os"
