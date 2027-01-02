"""The engines sverify names come from the installed plugins (`sverify.engines`,
#1189): sverify's own engines register theirs as a package from outside does,
and nothing else names an engine. The types that name the profiles agree
with the checker's (`--options`, `"profiles"`, #1166)."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import textwrap
from collections.abc import Callable
from dataclasses import replace
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _default_engine import as_a_user
from _repo import needs_repo
from sverify import _checker, _engines, _plugins, engines, routes
from sverify.contracts import semantics_names
from sverify.engines import PLUGIN_API, EnginePlugin, Runner
from sverify.errors import EngineMissingError, PluginConflictError, UnsupportedError
from sverify.routes import _options_json
from sverify.sql import DIALECTS

BUILTIN = {"duckdb", "polars", "spark", "snowflake", "substrait"}
#: The built-in engines that are packages of their own (`engines/<engine>/`).
PACKAGES = {"polars", "spark", "duckdb", "snowflake"}


def _checker_profiles() -> dict[str, dict]:
    return _options_json()["profiles"]


def _engine_profiles() -> set[str]:
    """The checker's profiles of an engine."""
    return {e for e, p in _checker_profiles().items() if p.get("engine")}


#: The engine whose profile its package's manifest holds (`engines/snowflake/`), which a
#: checkout may not have built.
OWN_MANIFEST = {"snowflake"}


def test_semantics_are_the_checker_s_profiles() -> None:
    """A plan is verified under any profile of the checker but the core: the
    reference (`"portable"` to the user), DuckDB's through its lift, and each
    plugin's that has one (`EnginePlugin.profile`, #1189)."""
    of_checker = set(_checker_profiles()) - OWN_MANIFEST
    named = {"portable" if p == "reference" else p for p in of_checker}
    assert set(semantics_names()) - OWN_MANIFEST == named - {"core"}
    with_profile = {e for e, p in _plugins.plugins().items() if p.profile is not None}
    assert with_profile - OWN_MANIFEST == of_checker - {"core", "reference"}


def test_an_engines_semantics_need_its_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without `sverify-duckdb`, nothing refuses the plans that DuckDB's profile
    refuses, so `verify` takes no `semantics="duckdb"` (#6015)."""
    found = dict(_plugins.plugins())
    monkeypatch.setattr(_plugins, "plugins", lambda: {"substrait": found["substrait"]})
    monkeypatch.setattr(_plugins, "_engine_extras", lambda: {"duckdb": "no_such_module"})
    t = ibis.table({"a": "float64"}, name="t")
    with pytest.raises(EngineMissingError, match=r"sverify\[duckdb\]"):
        sv.verify(t.select(y=t.a.round(1)), semantics="duckdb")


def test_every_engine_has_a_plugin() -> None:
    assert _engine_profiles() <= _engines.NAMED
    assert set(engines.ENGINES) <= _engine_profiles()
    assert set(DIALECTS) <= _engines.NAMED
    # The engines within the 1.x promise, and their names in prose.
    assert set(_engines.SUPPORTED) == {*engines.ENGINES, "spark", "snowflake"}
    assert [_engines.title(e) for e in _engines.SUPPORTED] == [
        "DuckDB",
        "Polars",
        "Snowflake",
        "Spark",
    ]


def test_every_engine_a_plan_runs_on_has_a_translation() -> None:
    assert {*_engine_profiles(), *engines.ENGINES} <= set(_engines.translations())


def test_sverify_registers_its_engines_in_its_metadata() -> None:
    """The built-in engines are entry points of sverify's own distribution:
    an installed wheel without them names no engine."""
    eps = entry_points(group=_plugins.GROUP)
    ours = {ep.name for ep in eps if ep.value.startswith("sverify.")}
    assert ours == BUILTIN - PACKAGES
    # An engine package registers from its own distribution (#1189).
    for e in PACKAGES:
        found = [ep for ep in eps if ep.name == e]
        if not found and e == "snowflake":
            continue  # not in `sverify[all]` (#3872): the wheel tests run without it
        [ep] = found
        assert ep.dist is not None and ep.dist.name == f"sverify-{e}", ep


def test_without_the_entry_points_sverify_names_no_engine() -> None:
    """With no entry points, no engine is left: no path but the plugins'
    reaches one. sverify says so, naming the fix, since an editable install
    from before the entry points existed lands here."""
    code = textwrap.dedent(
        """
        import importlib.metadata as m
        import warnings

        m.entry_points = lambda **kw: []
        import sverify as sv
        from sverify import _plugins

        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            _plugins.plugins()
        assert [str(w.message) for w in seen] == [_plugins.MISSING_BUILTINS], seen
        assert "run `uv sync` in python/" in _plugins.MISSING_BUILTINS
        from sverify import routes
        from sverify.engines import ENGINES
        from sverify.sql import dialect_of

        assert ENGINES == (), ENGINES
        for name in ("duckdb", "polars"):
            try:
                sv.connect(name)
            except ValueError:
                pass
            else:
                raise AssertionError(name)
        for name in ("duckdb", "spark", "snowflake"):
            try:
                dialect_of(name)
            except ValueError as err:
                assert "unknown dialect" in str(err), err
            else:
                raise AssertionError(name)
        assert routes.installed_version("duckdb") is None
        assert routes.translations() == {}
        """
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@pytest.fixture
def twin(install_plugins: Callable[..., None], state_engine: Callable[..., None]) -> EnginePlugin:
    """An engine from outside, `twin`, beside sverify's own: DuckDB's runner
    and dialect under another name, with a setting of its own."""
    from sverify.sql import dialect_of

    duckdb = _plugins.plugins()["duckdb"]
    assert duckdb.profile is not None and duckdb.runner is not None

    plugin = replace(
        duckdb,
        engine="twin",
        dialect=lambda: replace(dialect_of("duckdb"), name="twin"),
        runner=replace(
            duckdb.runner,
            version=lambda: "0.1.0",
            read_settings=lambda names, session: {"twin_mode": "loose"},
            restore=lambda s: f"twin.set({s.name!r})",
        ),
    )
    strict = _plugins.Setting("twin_mode", ("strict",), "refuse", affects="every value")
    state_engine("twin", **{**vars(_checker.engine_entry(duckdb)), "settings": (strict,)})
    install_plugins(("twin", plugin))
    return plugin


def test_an_engine_from_outside_runs_as_the_built_ins_do(twin: EnginePlugin) -> None:
    """A plugin gets what sverify's own engines get, by the same path:
    `connect`, `run`, `to_sql`, its version and its settings check."""
    import pyarrow as pa

    import sverify as sv
    from sverify.engines import run
    from sverify.engines.plan import to_sql, written_plan
    from sverify.sql import dialect_of

    con = sv.connect("twin")  # type: ignore[arg-type]
    assert con.engine == "twin"
    con.put("t", pa.table({"i": [1, 2, 3]}))
    t = con.table("t")
    report = sv.verify(t.filter(t.i > 1))
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    assert run(con, plan, "twin").to_pylist() == [{"i": 2}, {"i": 3}]
    assert to_sql(plan, dialect_of("twin")) == to_sql(plan, dialect_of("duckdb"))
    assert routes.installed_version("twin") == "0.1.0"
    loose = pytest.raises(routes.EngineSettingsError, match=r"twin_mode.*twin\.set\('twin_mode'\)")
    with loose:
        routes.check_settings("twin")
    with loose:
        report.to_sql("twin")  # its own settings, not DuckDB's (#6025)


def test_a_dialect_has_its_engine_s_name(install_plugins: Callable[..., None]) -> None:
    """A dialect named as another engine would take that engine's settings,
    versions and lowering (#6025)."""
    from sverify.sql import dialect_of

    install_plugins(("twin", replace(_plugins.plugins()["duckdb"], engine="twin")))
    with pytest.raises(PluginConflictError, match=r"'twin' writes SQL in a dialect named 'duckdb'"):
        dialect_of("twin")
    assert dialect_of("duckdb").name == "duckdb"


def test_floors_is_what_the_choice_table_says() -> None:
    """`division_type` with `FLOOR` alone, for `//` and `%` (#6904); no record states it."""
    assert {e for e in ("duckdb", "polars", "spark") if _checker.floors(e)} == {"polars"}
    assert not _checker.floors("an engine without a table")


def test_a_direct_run_refuses_what_the_manifest_declares(
    install_plugins: Callable[..., None], state_engine: Callable[..., None]
) -> None:
    """#6021: a runner without a dialect gets no plan with a function its
    manifest refuses, by no route too."""
    import ibis

    from sverify.engine import writer_plan
    from sverify.ibis_substrait import to_substrait_json

    acme = EnginePlugin(
        engine="acme",
        built_for=PLUGIN_API,
        runner=Runner(run=print),
    )
    md5 = _checker.RefusedFunction("md5", "acme has no MD5", (), None)
    state_engine("acme", refused={"md5": md5})
    install_plugins(("acme", acme))
    t = ibis.table({"g": "string"}, name="t")
    writer_plan(to_substrait_json(t.select("g")), acme, stated=True)
    refused = to_substrait_json(t.select(y=t.g.hexdigest("md5")))
    with pytest.raises(UnsupportedError, match="acme has no MD5"):
        writer_plan(refused, acme, stated=True)


@pytest.mark.parametrize("name", ["Dialect", "Connection", "run_sharded"])
@pytest.mark.parametrize("first", ["sverify._engines", "sverify.engine", "sverify.sql"])
def test_a_plugin_may_import_the_public_names(tmp_path: Path, name: str, first: str) -> None:
    """#6018: an engine package imports `sverify.engines`' names at its top,
    whatever module of sverify comes first."""
    info = tmp_path / "acme-1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: acme\nVersion: 1\n")
    (info / "entry_points.txt").write_text("[sverify.engines]\nacme = acme_mod:PLUGIN\n")
    (tmp_path / "acme_mod.py").write_text(
        f"from sverify.engines import {name}, EnginePlugin, Runner\n"
        "PLUGIN = EnginePlugin(\n"
        f"    engine='acme', built_for={PLUGIN_API}, runner=Runner(run=print, local=True)\n"
        ")\n"
    )
    code = (
        f"import {first}\n"
        "from sverify.engine import ENGINES\n"
        "from sverify import engines\n"
        "assert 'acme' in ENGINES and 'acme' in engines.plugins()\n"
    )
    path = os.pathsep.join([str(tmp_path), *sys.path])
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": path},
    )
    assert done.returncode == 0 and "did not load" not in done.stderr, done.stderr


#: Shared modules, with the comparisons of a value with an engine's name
#: they still make (`engine == "polars"`, `x in ("duckdb", "spark")`). An
#: engine's behaviour belongs in its plugin; this count only goes down.
_NAME_TESTS = {
    "contracts.py": 2,  # semantics="polars" and "substrait" (#1166)
    "engine.py": 0,
    "_engine_settings.py": 0,
    "_engines.py": 0,
    "_plugins.py": 0,
    "nodes.py": 0,
    "report.py": 1,  # Polars's streaming check (#1166)
    "routes.py": 0,
    "sql/__init__.py": 0,
    "testing.py": 0,
}


def _name_tests(path: Path) -> int:
    n = 0
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Compare):
            for side in [node.left, *node.comparators]:
                consts = side.elts if isinstance(side, (ast.Tuple, ast.Set, ast.List)) else [side]
                if any(isinstance(c, ast.Constant) and c.value in BUILTIN for c in consts):
                    n += 1
                    break
    return n


@pytest.mark.parametrize("module", sorted(_NAME_TESTS))
def test_shared_code_names_no_engine(module: str) -> None:
    import sverify

    found = _name_tests(Path(sverify.__file__).parent / module)
    assert found <= _NAME_TESTS[module], f"{module}: {found} comparisons with an engine's name"


#: Literals that list two or more engines by name (a tuple, list, set or
#: dict's keys), per file of `sverify` and `sverify_dev`. A list of the
#: engines comes from `sverify._engines`; what is left is per-function data
#: (`_support`, the coverage cases; #1166's PR D) and the catalogue's own
#: columns. This count only goes down.
_NAME_LISTS = {
    "sverify/_functions.py": 6,
    "sverify/_support.py": 2,
    "sverify/engine.py": 1,
    "sverify/report.py": 1,
    "sverify_dev/bugs.py": 2,
    "sverify_dev/canary.py": 1,
    "sverify_dev/catalogue.py": 3,
    "sverify_dev/coverage.py": 1,
    "sverify_dev/coverage_cases/_common.py": 3,
    "sverify_dev/coverage_cases/joins.py": 1,
    "sverify_dev/coverage_cases/numeric.py": 1,
    "sverify_dev/coverage_cases/strings.py": 1,
    "sverify_dev/coverage_cases/temporal.py": 3,
    "sverify_dev/probe_float_arith.py": 2,
    "sverify_dev/probe_statistics.py": 1,
    "sverify_dev/probe_window_sums.py": 1,
    # OpenLineage producers (Spark, Snowflake, Flink, BigQuery), not engines.
    "sverify_dev/sql_files_lineage.py": 1,
}


def _name_lists(path: Path) -> int:
    n = 0
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            elts: list = node.elts
        elif isinstance(node, ast.Dict):
            elts = list(node.keys)
        else:
            continue
        if sum(isinstance(c, ast.Constant) and c.value in BUILTIN for c in elts) >= 2:
            n += 1
    return n


@needs_repo
def test_engine_lists_come_from_the_plugins() -> None:
    import sverify

    src = Path(sverify.__file__).parent.parent
    tools = src.parent / "tools"
    found = {}
    for root in (src / "sverify", tools / "sverify_dev"):
        for f in root.rglob("*.py"):
            if n := _name_lists(f):
                found[f.relative_to(root.parent).as_posix()] = n
    over = {f: n for f, n in found.items() if n > _NAME_LISTS.get(f, 0)}
    assert not over, f"lists of engines by name: {over}; take them from sverify._engines"


def test_the_default_engine_is_the_variable_s_or_the_only_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Where a call names no engine, plans run on the one `SVERIFY_ENGINE`
    names, or else on the only local one; never on whichever was found first
    (U-2026-12-22-default-engine, #5003). Several local engines and no
    variable is an error naming them and the variable, as is a variable that
    names no local engine. With none installed, running a plan is an error
    that names what to install (#1189, #1288). `verify` needs none."""
    found = _plugins.plugins()
    duckdb = found["duckdb"]
    two = {"duckdb": duckdb, "other": duckdb, "substrait": found["substrait"]}
    as_a_user(monkeypatch)
    monkeypatch.setattr(_plugins, "plugins", lambda: {"duckdb": duckdb})
    assert _engines.default() == "duckdb"
    monkeypatch.setattr(_plugins, "plugins", lambda: two)
    with pytest.raises(ValueError, match=r"several engines.*\(duckdb, other\).*SVERIFY_ENGINE"):
        _engines.default()
    monkeypatch.setenv(_engines.ENGINE_VARIABLE, "other")
    assert _engines.default() == "other"
    monkeypatch.setenv(_engines.ENGINE_VARIABLE, "acme")
    with pytest.raises(ValueError, match=r"SVERIFY_ENGINE='acme' names no installed engine"):
        _engines.default()
    remote = EnginePlugin(engine="remote", runner=Runner(run=print), built_for=PLUGIN_API)
    monkeypatch.setattr(_plugins, "plugins", lambda: {**two, "remote": remote})
    monkeypatch.setenv(_engines.ENGINE_VARIABLE, "remote")
    with pytest.raises(ValueError, match=r"'remote' can't be the default engine.*duckdb, other"):
        _engines.default()
    monkeypatch.delenv(_engines.ENGINE_VARIABLE)
    monkeypatch.setattr(_plugins, "plugins", lambda: {"substrait": found["substrait"]})
    no_engine = r"no engine that runs plans is installed.*sverify\[duckdb\]"
    with pytest.raises(EngineMissingError, match=no_engine):
        _engines.default()


def test_the_sql_dialect_agrees_with_the_default_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """`to_sql()` with no dialect raises where running the plan would: two
    local engines and no default. With none installed, it writes DuckDB's
    SQL (ruling 405, D1 and D2)."""
    found = _plugins.plugins()
    duckdb = found["duckdb"]
    two = {"duckdb": duckdb, "other": duckdb, "substrait": found["substrait"]}
    as_a_user(monkeypatch)
    monkeypatch.setattr(_plugins, "plugins", lambda: two)
    with pytest.raises(ValueError, match=r"several engines run plans here \(duckdb, other\)"):
        _engines.sql_dialect()
    none = {"duckdb": replace(duckdb, runner=None, store=None), "substrait": found["substrait"]}
    monkeypatch.setattr(_plugins, "plugins", lambda: none)
    assert _engines.sql_dialect() is _plugins.writes(found["duckdb"])


def test_an_unnamed_engine_or_dialect_is_the_default_engine_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ruling 405 Q1: where a value picks who runs or writes a proved plan,
    None is the default engine's: `Report.to_sql`, `Node.to_sql` and
    `Report.route`."""
    import ibis

    import sverify as sv
    from sverify.testing import source

    t = ibis.table({"id": "!int64", "x": "!int64"}, name="t")
    report = sv.verify(t.select(t.id, y=t.x))
    monkeypatch.setenv(_engines.ENGINE_VARIABLE, "duckdb")
    default = _engines.default()
    assert report.to_sql() == report.to_sql(default)
    assert report.route() == report.route(default)

    @sv.transform()
    def same(t):
        return t.select(t.id, y=t.x)

    node = source([], {"id": "!int64", "x": "!int64"}, name="t").pipe(same)
    assert node.to_sql() == node.to_sql(default)


def test_a_runner_that_reads_its_version_late_is_checked_before_the_run(monkeypatch) -> None:
    """`Runner.run_version` (#4276): a verified run and a node's refresh read
    the version on the run's connection before anything runs, and refuse one
    outside the range; `unverified=True` runs it with a warning."""
    import pyarrow as pa

    import sverify as sv
    from sverify.io import StaticSource
    from sverify.routes import EngineVersionError, UnverifiedRunWarning

    duckdb = _plugins.plugins()["duckdb"]
    assert duckdb.runner is not None
    asked: list[Any] = []

    # DuckDB's runner, made to read its version late, on the run's connection.
    monkeypatch.setitem(vars(duckdb.runner), "version", lambda: None)
    monkeypatch.setitem(vars(duckdb.runner), "run_version", lambda s: asked.append(s) or "0.0.1")
    con = sv.connect("duckdb")
    con.put("t", pa.table({"i": [1, 2, 3]}))
    t = con.table("t")
    report = sv.verify(t.filter(t.i > 1))
    with pytest.raises(EngineVersionError, match="duckdb 0.0.1 is outside the range"):
        report.run(con, "duckdb")
    assert asked == [None]
    with pytest.warns(UnverifiedRunWarning, match="duckdb 0.0.1 is outside"):
        assert report.run(con, "duckdb", unverified=True).num_rows == 2
    node = StaticSource(pa.table({"i": [1, 2]}), name="t").pipe(sv.transform()(lambda t: t))
    with pytest.raises(EngineVersionError):
        node.refresh(engine="duckdb")
    assert asked == [None, None, None]


def test_a_runner_that_reads_no_version_is_refused_a_verified_run(monkeypatch) -> None:
    """A runner that tells no version before the run and reads none on the
    run's connection, as a plugin from before `Runner.run_version` (#4992):
    a verified run and a node's refresh are refused, not run unchecked (D70);
    `unverified=True` runs it with a warning."""
    import pyarrow as pa

    import sverify as sv
    from sverify.io import StaticSource
    from sverify.routes import EngineVersionError, UnverifiedRunWarning

    duckdb = _plugins.plugins()["duckdb"]
    assert duckdb.runner is not None and duckdb.runner.run_version is None
    monkeypatch.setitem(vars(duckdb.runner), "version", lambda: None)
    con = sv.connect("duckdb")
    con.put("t", pa.table({"i": [1, 2, 3]}))
    t = con.table("t")
    report = sv.verify(t.filter(t.i > 1))
    with pytest.raises(EngineVersionError, match="duckdb's version is unknown before the run"):
        report.run(con, "duckdb")
    with pytest.warns(UnverifiedRunWarning, match="version is unknown"):
        assert report.run(con, "duckdb", unverified=True).num_rows == 2
    node = StaticSource(pa.table({"i": [1, 2]}), name="t").pipe(sv.transform()(lambda t: t))
    with pytest.raises(EngineVersionError, match="version is unknown"):
        node.refresh(engine="duckdb")


@sv.transform()
def _big(orders):
    return orders.filter(orders.amount > 10)


def test_with_two_engines_and_no_variable_a_call_that_names_one_runs_on_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With DuckDB and Polars installed and `SVERIFY_ENGINE` unset, work that
    belongs to no engine is done by the engine the call runs on: a refresh
    on Polars groups its source's change log, and a DuckDB connection has
    DuckDB's Ibis backend. Where nothing names an engine, as a bare
    `snapshot_diff`, it refuses, naming the engines and the variable (the
    ruling on engine-less work, amending ruling 403, E-2 and F-C; #5003)."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_duckdb")
    from sverify.incremental import snapshot_diff
    from sverify.io import Changes, StaticSource, from_frame
    from sverify.testing import assert_contract

    as_a_user(monkeypatch)
    assert {"duckdb", "polars"} <= set(_engines.LOCAL)
    orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")
    node = _big(orders)
    node.refresh(engine="polars")
    orders.apply(Changes(inserts=pa.table({"id": [3], "amount": [40]})))
    node.refresh(engine="polars")
    assert sorted(node.to_arrow().column("id").to_pylist()) == [1, 3]
    rows = pa.table({"id": [1, 2], "amount": [30, 5]})
    frames = _big(from_frame(lambda: rows, name="orders", schema=rows.schema))
    frames.refresh(engine="polars")  # its source diffs the frame before a pipeline is made
    rows = pa.table({"id": [2, 3], "amount": [5, 40]})
    frames.refresh(engine="polars")
    assert frames.to_arrow().column("id").to_pylist() == [3]
    assert sv.connect("duckdb")._in_ibis() is not None
    big = assert_contract(node, data={"orders": [(1, 30), (2, 5)]}, engine="polars")
    assert big is not None
    assert big.column("id").to_pylist() == [1]
    with pytest.raises(ValueError, match=r"several engines.*duckdb.*polars.*SVERIFY_ENGINE"):
        snapshot_diff(pa.table({"a": [1]}), pa.table({"a": [2]}))


def test_with_two_engines_and_no_variable_a_pipeline_runs_on_its_engine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A pipeline built by hand on Polars, with DuckDB installed too and
    `SVERIFY_ENGINE` unset: its sources, views, applied changes and refresh
    group rows on Polars's store, an Iceberg source's files are read as
    Polars reads them, and a static source's own `apply` of a delete, which
    no engine runs, refuses naming the engines and the variable (ruling 514,
    R1 and R5)."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_duckdb")
    sql_catalog = pytest.importorskip("pyiceberg.catalog.sql")
    from sverify.incremental import Pipeline
    from sverify.io import Changes, IcebergSource, StaticSource

    as_a_user(monkeypatch)
    con = sv.connect("polars")
    con.put("fees", pa.table({"id": [1, 2], "fee": [3, 4]}))
    pipe = Pipeline(con, "polars")
    orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")
    o = pipe.source("orders", orders)
    big = pipe.view("big", o.filter(o.amount > 10))
    f = con.table("fees")
    dear = pipe.view("dear", f.filter(f.fee > 3))
    pipe.apply({"fees": Changes(inserts=[(3, 5)], deletes=[(2, 4)])})
    orders.apply(Changes(inserts=[(3, 40)]))
    pipe.refresh()
    assert sorted(big.rows()) == [(1, 30), (3, 40)]
    assert dear.rows() == [(3, 5)]

    catalog = sql_catalog.SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}"
    )
    catalog.create_namespace("db")
    schema = pa.schema({"id": pa.int64(), "amount": pa.int64()})
    table = catalog.create_table("db.orders", schema=schema)
    table.append(pa.table({"id": [1, 2], "amount": [30, 5]}))
    node = _big(IcebergSource(catalog, "db.orders"))
    node.refresh(engine="polars")
    table.append(pa.table({"id": [3], "amount": [40]}))
    node.refresh(engine="polars")
    assert sorted(node.to_arrow().column("id").to_pylist()) == [1, 3]

    with pytest.raises(ValueError, match=r"several engines.*duckdb.*polars.*SVERIFY_ENGINE"):
        orders.apply(Changes(deletes=[(1, 30)]))


def test_an_operation_the_running_engine_lacks_is_the_default_engine_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Polars's store has no `sink_writer`, so the check of a sink's rows
    before a first write falls through to the default engine's, also inside a
    refresh on Polars; with no default there is none, and the call does not
    refuse (ruling 514, R1)."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_duckdb")
    from sverify import _store
    from sverify.io._sink import breaking_rows

    polars = _store.store_for("polars")
    assert polars.sink_writer() is None
    rows = pa.table({"a": [1, -1]})
    with _store.running_on("polars"):
        monkeypatch.setenv(_engines.ENGINE_VARIABLE, "duckdb")
        assert breaking_rows(rows, {"positive": "a > 0"}, polars) == {"positive": 1}
        monkeypatch.delenv(_engines.ENGINE_VARIABLE)
        assert breaking_rows(rows, {"positive": "a > 0"}, polars) is None


def test_a_connection_whose_engine_has_no_ibis_backend_takes_the_default_engine_s(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An engine whose store gives no Ibis tables (`Store.ibis`): its
    connection takes the default engine's, also inside a refresh on that
    engine, and has none where no engine is the default (ruling 514, R1)."""
    pytest.importorskip("sverify_duckdb")
    polars = pytest.importorskip("sverify_polars")
    from sverify import _store

    monkeypatch.setattr(polars.PolarsStore, "ibis", lambda self: None)
    with _store.running_on("polars"):
        monkeypatch.setenv(_engines.ENGINE_VARIABLE, "duckdb")
        assert sv.connect("polars")._in_ibis() is not None
        monkeypatch.delenv(_engines.ENGINE_VARIABLE)
        assert sv.connect("polars")._in_ibis() is None


@pytest.mark.parametrize("default", ["", "duckdb", "polars"], ids=["unset", "itself", "another"])
def test_a_duckdb_connection_is_the_same_whichever_engine_is_the_default(
    monkeypatch: pytest.MonkeyPatch, default: str
) -> None:
    """`sv.connect("duckdb")` binds its tables to DuckDB's Ibis backend, and
    `sv.connect("polars")` binds none, whatever `SVERIFY_ENGINE` names: the
    Polars replay caught a connection that asked whether it was the default,
    and read narrow floats and fixed-size lists otherwise (#5003)."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_duckdb")
    from sverify.engine import _NoBackend

    if default:
        monkeypatch.setenv(_engines.ENGINE_VARIABLE, default)
    else:
        as_a_user(monkeypatch)
    assert not isinstance(sv.connect("duckdb")._source, _NoBackend)
    assert isinstance(sv.connect("polars")._source, _NoBackend)


def test_verify_and_a_connection_s_files_need_no_default_engine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With two engines and no variable, `verify` suggests a condition on text
    (`UPPER`) without asking for an engine, and a connection reads the files
    of a table it holds on its own engine (ruling 514, R1; #5003)."""
    pytest.importorskip("sverify_polars")
    deltalake = pytest.importorskip("deltalake")
    import ibis

    from sverify.io import DeltaSource

    as_a_user(monkeypatch)
    t = ibis.table({"s": "string"}, name="t")
    assert sv.verify(t.select(u=t.s.upper()), semantics="duckdb").verdict is not None
    assert sv.verify(t.filter(t.s.ilike("a%"))).verdict is not None
    deltalake.write_deltalake(tmp_path / "t", pa.table({"a": [1, 2]}))
    scan = DeltaSource(str(tmp_path / "t"), name="t")._native()
    assert scan is not None
    for engine in ("duckdb", "polars"):
        con = sv.connect(engine)
        con.put("t", scan.scan)
        assert con._arrow["t"].column("a").to_pylist() == [1, 2]


def test_a_node_over_a_frame_is_built_before_an_engine_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source without a declared schema takes its first batch for the
    schema when a transform reads it: before `refresh(engine=...)` can name an
    engine, so with two engines and no variable it asks for none (#5003)."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_duckdb")
    from sverify.io import from_frame

    as_a_user(monkeypatch)
    rows = pa.table({"id": [1, 1, 2], "amount": [30, 30, 5]})
    source = from_frame(lambda: rows, name="orders")
    assert source.schema().names == ["id", "amount"]
    assert source.latest() == 1
    assert source.snapshot().table.sort_by("id").to_pylist() == rows.to_pylist()


def test_the_tables_of_a_run_on_spark_are_held_without_a_default_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refresh that names Spark keeps its sources' tables on a connection
    of the engine Spark's store holds them in, DuckDB. With two engines and no
    variable it asked for the default one, and every refresh on Spark refused
    (ruling 514, R1; #5003)."""
    pytest.importorskip("sverify_polars")
    pytest.importorskip("sverify_duckdb")
    pytest.importorskip("sverify_spark")
    from sverify import _store

    for default in ("", "polars"):
        monkeypatch.setenv(_engines.ENGINE_VARIABLE, default)
        assert _store.holds_tables("spark") == "duckdb"
        assert _store.holds_tables("polars") == "polars"
        assert _store.holds_tables("duckdb") == "duckdb"


def test_an_installed_engine_is_not_called_unknown(install_plugins: Callable[..., None]) -> None:
    """#6855: `sv.connect` on an engine whose runner isn't local, or that has none."""
    import sverify as sv

    install_plugins(
        ("acme", EnginePlugin(engine="acme", runner=Runner(run=print), built_for=PLUGIN_API)),
        ("reader", EnginePlugin(engine="reader", built_for=PLUGIN_API)),
    )
    for engine, why in {
        "acme": r"runner isn't local \(`Runner.local`\): name it in a run",
        "reader": "'reader' brings no runner",
        "nope": "unknown engine 'nope'",
    }.items():
        with pytest.raises(ValueError, match=why):
            sv.connect(engine)  # type: ignore[arg-type]


def test_the_facts_of_an_engine_from_outside_are_its_packages(install_plugins) -> None:
    """#6855: this repository's folder holds only the facts of sverify's own engines."""
    install_plugins(("acme", EnginePlugin(engine="acme", built_for=PLUGIN_API)))
    assert _plugins.facts_of("duckdb") == "engines/duckdb/facts"
    assert _plugins.facts_of("acme") == "its package's facts"
    dict.__getattribute__(_plugins.plugins(), "packages")["acme"] = "acme-engine==1.2"
    assert _plugins.facts_of("acme") == "the facts of acme-engine==1.2"


def test_an_engine_from_outside_is_not_told_to_install_a_version_of_itself(monkeypatch) -> None:
    """Toy SQL reports DuckDB's version (ruling 683 A), so no version of its own fixes this."""
    from sverify import routes
    from sverify.errors import EngineVersionError

    known = {"acme": routes.EngineProfile("acme", ("2.0.0",), None)}
    monkeypatch.setattr(routes, "profiles", lambda: known)
    says = r"the version that acme's runner reports to be in >=2\.0\.0,<2\.1"
    with pytest.raises(EngineVersionError, match=says):
        routes.check_version("acme", "1.9.0")
