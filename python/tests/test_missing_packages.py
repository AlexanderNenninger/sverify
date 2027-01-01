"""A result never depends on which engine packages are installed (ruling 583,
#6015): where a call names an engine whose package is missing it raises
`EngineMissingError`, and every other call gives what it gives with it."""

from __future__ import annotations

import ast
import contextlib
import importlib.util
from collections.abc import Callable, Iterator
from importlib.metadata import entry_points
from typing import Any

import ibis
import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import _engine_settings, _plugins, _store
from sverify.contracts import semantics_names
from sverify.errors import EngineMissingError
from sverify.ibis_substrait import to_substrait_json
from sverify_dev.coverage_cases import CASES

ENGINES = ("duckdb", "polars", "spark")
#: What is taken away: each engine's package, and all of them.
MISSING = [*((e,) for e in ENGINES), ENGINES]
#: Every engine whose semantics `verify` takes, but sverify's own `substrait`:
#: a new one is tested without its package too.
NAMED = tuple(e for e in semantics_names() if e not in ("portable", "substrait"))
t = ibis.table({"a": "int64", "b": "int64", "x": "float64"}, name="t")


@contextlib.contextmanager
def without(names: tuple[str, ...]) -> Iterator[None]:
    """sverify as it is where the packages of the engines `names` are not installed."""
    gone = dict.fromkeys(names, "no_such_module")
    extras = {**_plugins._engine_extras(), **gone}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            _plugins,
            "entry_points",
            lambda group: [ep for ep in entry_points(group=group) if ep.name not in gone],
        )
        patch.setattr(_plugins, "_engine_extras", lambda: extras)
        _plugins._changed()
        try:
            yield
        finally:
            patch.undo()
            _plugins._changed()


def outcome(call: Callable[[], Any]) -> Any:
    """What `call` gives, or its error as text."""
    try:
        return call()
    except Exception as e:  # noqa: BLE001 - the error is what is compared
        return f"{type(e).__name__}: {e}"


def needs(result: Any, names: tuple[str, ...]) -> bool:
    """Whether `result` is the error that names one of the missing packages."""
    return isinstance(result, str) and any(
        result.startswith(f"EngineMissingError: engine {n!r} is not installed") for n in names
    )


def raises_for(engine: str) -> Any:
    """Expect the error that names `engine`'s extra."""
    return pytest.raises(EngineMissingError, match=rf"sverify\[{engine}\]")


@pytest.mark.parametrize("missing", [*((e,) for e in NAMED), NAMED], ids="+".join)
def test_a_call_that_names_a_missing_engine_raises(missing: tuple[str, ...]) -> None:
    """Under every way to name it, before a plan is written. `//` is the one the
    producer writes as the engine rounds it, `round` one that DuckDB's profile
    refuses, and `now` one that needs an engine fact."""
    queries = [t.select(y=t.a // t.b), t.select(y=t.x.round(1)), t.select(y=ibis.now())]
    with without(missing):
        for engine in missing:
            for query in queries:
                with raises_for(engine):
                    sv.verify(query, semantics=engine)
                with raises_for(engine):
                    to_substrait_json(query, semantics=engine)
            with raises_for(engine):
                sv.verify(t, ensures=["a > 0"], semantics=engine)
            with raises_for(engine):
                sv.transform(semantics=engine)(lambda t: t)
            by_name: list[Callable[[str], Any]] = [
                _engine_settings.settings_of,
                _store.store_for,
                _store.holds_tables,
                sv.connect,
            ]
            for call in by_name:
                with raises_for(engine):
                    call(engine)


def test_an_ibis_table_of_a_missing_engine_raises() -> None:
    """Only the engine's package says that DuckDB declares an ENUM where Ibis
    reads a string, so no table of its backend is read without it."""
    duckdb = pytest.importorskip("duckdb")
    con = ibis.duckdb.from_connection(duckdb.connect())
    con.raw_sql("CREATE TABLE odd (k BIGINT, e ENUM ('a', 'b'))")
    table = con.table("odd")
    with pytest.raises(sv.errors.UnsupportedError, match="ENUM"):
        to_substrait_json(table)
    with without(("duckdb",)), raises_for("duckdb"):
        to_substrait_json(table)


def plans(semantics: str) -> list[Any]:
    """The written plan of every coverage case that Ibis builds, or its error."""
    cases = [c for c in CASES if c.expected != "upstream"]
    return [
        (c.label, outcome(lambda c=c: to_substrait_json(c.build(), semantics=semantics)))
        for c in cases
    ]


@pytest.mark.parametrize("semantics", ["portable", *ENGINES])
def test_a_missing_package_changes_no_plan(semantics: str) -> None:
    """Every coverage case gives the same plan or the same refusal without each
    package, or the error that names it."""
    full = plans(semantics)
    for missing in MISSING:
        with without(missing):
            free = plans(semantics)
        for (case, a), (_, b) in zip(full, free, strict=True):
            if semantics in missing:
                assert needs(b, missing), (missing, case, b)
            else:
                assert a == b or needs(b, missing), (missing, case, a, b)


def _reports() -> Any:
    """`python/scripts/ci/engine_free_reports.py`, whose cases CI's `no-duckdb`
    job runs with the packages really removed."""
    path = ROOT / "python/scripts/ci/engine_free_reports.py"
    spec = importlib.util.spec_from_file_location("engine_free_reports", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@needs_repo
def test_a_missing_package_changes_no_report() -> None:
    """The same for whole reports, verdict and text, under every semantics."""
    reports = _reports()
    calls = {
        f"{name} under {s}": call
        for s in ("portable", *ENGINES)
        for name, call in reports.cases(s).items()
        if name != "DuckDB's semantics"
    }

    def render() -> dict[str, Any]:
        return {n: reports.without_evidence(reports.rendered(c)) for n, c in calls.items()}

    full = render()
    for missing in MISSING:
        with without(missing):
            free = render()
        for name, b in free.items():
            named = name.rpartition(" under ")[2] in missing
            if named or b != full[name]:
                assert needs(b.get("error"), missing), (missing, name, b, full[name])


#: The lookups of an engine that may be missing (`_plugins.find`,
#: `plugins().get`), by the function that holds them, with why no result
#: depends on the answer. Any other lookup by name is `_plugins.need`.
LOOKUPS = {
    "_checker.py:need_profile": "the run, or the verdict it is asked for, raises first",
    "_engine_settings.py:_current": "`settings_of`, called beside it, raises",
    "_engine_settings.py:restore": "words a setting that `settings_of` gave",
    "_engines.py:title": "the engine's name in prose",
    "_plugins.py:find": "the lookup itself",
    "_plugins.py:need": "raises",
    "_plugins.py:_installed_version": "a record of the version, None where unknown",
    "_plugins.py:runtime": "a record of the version, None where unknown",
    "_plugins.py:check_declared_types": "raises for one of sverify's engines",
    "_store.py:_shared": "the engine a connection runs on, which `connect` found",
    "cli/_main.py:_memory_note": "a note before the refresh, which raises",
    "cli/_sql.py:read_query": "refuses a name two records claim; the check raises",
    "contracts.py:_checked_semantics": "raises",
    "engine.py:Connection.__init__": "raises",
    "engine.py:_run_plan": "raises",
    "engine.py:runs_guard_free": "part of a run, which raises first",
    "report.py:Report._bind_context": "raises",
    "report.py:Report._share_margins": "part of a run, which raises first",
    "report.py:Report.run": "raises first",
    "report.py:Report._streaming": "part of a run, which raises first",
    "routes.py:run_version": "`choose`, which takes the version, raises",
    "routes.py:engine_name": "raises for a session no engine recognises",
    "routes.py:choose": "`need`, called before it, raises",
    "routes.py:choose.taken": "`choose` raises first",
    "routes.py:no_route": "`choose` raises first; the reason names no package then",
    "sql/__init__.py:dialect_of": "raises",
    "testing.py:duckdb_rows": "raises",
}


@needs_repo
def test_every_lookup_says_what_a_missing_package_does() -> None:
    """A new lookup by name uses `_plugins.need`, or says here why a missing
    package gives no other result."""
    package = ROOT / "python/src/sverify"
    found: set[str] = set()

    def walk(node: ast.AST, where: str, file: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = where
            if isinstance(child, ast.FunctionDef | ast.ClassDef):
                inner = f"{where}.{child.name}" if where else child.name
            if isinstance(child, ast.Call) and _looks_up(ast.unparse(child.func), file):
                found.add(f"{file}:{where}")
            walk(child, inner, file)

    for path in sorted(package.rglob("*.py")):
        walk(ast.parse(path.read_text(encoding="utf-8")), "", str(path.relative_to(package)))
    assert found == set(LOOKUPS)


def _looks_up(call: str, file: str) -> bool:
    own = file == "_plugins.py" and call == "find"
    return own or call in {"_plugins.find", "plugged.find"} or call.endswith("plugins().get")
