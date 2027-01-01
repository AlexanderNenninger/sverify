"""Engine profiles from outside sverify (`sverify.engines`): a package
registers an `EnginePlugin` under the entry-point group `sverify.engines`,
beside sverify's own engines, and the routes, the settings check, the version
check and `semantics=` take it in. The Lean side, a checker over `builtinEntries ++ [an entry]`, is
`docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean`.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import replace
from importlib.metadata import entry_points
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from sqlglot.dialects.duckdb import DuckDB

import sverify as sv
from _arrow_store import ArrowStore
from _repo import ROOT, needs_repo
from sverify import _checker, _engine_settings, _engines, _plugins, routes
from sverify.cli import _sql
from sverify.cli._common import UsageError
from sverify.engines import (
    PLUGIN_API,
    PLUGIN_API_OLDEST,
    EnginePlugin,
    Profile,
    Runner,
    Setting,
    SQLFrontEnd,
    Store,
)
from sverify.errors import EngineMissingError, PluginConflictError
from sverify.routes import EngineSettingsError, EngineVersionError


class DummyStore(ArrowStore):
    """The dummy engine's store (`EnginePlugin.store`): it keeps its
    incremental views' state, as its own handles."""


def _no_run(*args: Any, **kwargs: Any) -> Any:
    raise NotImplementedError("the dummy engine runs no plan")


DUMMY = EnginePlugin(
    engine="dummy",
    runner=Runner(
        run=_no_run,
        version=lambda: "1.2.3",
        restore=lambda s: f"dummy.set({s.name!r}, {s.expected[0]!r})",
    ),
    store=DummyStore,
    # It has no checker of its own here: the tests use sverify's.
    profile=Profile(
        versions=("1.2.0",),
        translation="the dummy writer, proved (DummyEngine.dummy_sound)",
    ),
    built_for=PLUGIN_API,
)


@pytest.fixture
def installed(install_plugins: Callable[..., None], state_engine: Callable[..., None]) -> None:
    """The dummy profile installed, beside a broken entry point and one that
    loads something else."""
    strict = Setting("dummy_mode", ("strict",), "refuse", affects="every value")
    state_engine("dummy", settings=(strict,))
    install_plugins(
        ("dummy", DUMMY),
        ("broken", ImportError("no module named dummy_broken")),
        ("other", object()),
    )


def test_no_profile_from_outside_by_default() -> None:
    assert "dummy" not in _plugins.plugins()


def test_a_profile_from_outside_is_loaded(installed: None) -> None:
    with pytest.warns(_plugins.EnginePluginWarning) as warned:
        found = _plugins.plugins.__wrapped__()
    # `sverify-fabric` (#3016) is a plugin only where it is installed: the
    # wheel tests don't install it yet.
    fabric = {"fabric"} if find_spec("sverify_fabric") else set()
    assert set(found) == {"dummy", "duckdb", "polars", "spark", "snowflake", "substrait"} | fabric
    assert {str(w.message).split("'")[1] for w in warned} == {"broken", "other"}


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_the_routes_take_it_in(installed: None) -> None:
    assert routes.profiles()["dummy"].versions == ("1.2.0",)
    assert DUMMY.profile is not None
    assert routes.translations()["dummy"] == DUMMY.profile.translation
    assert routes.installed_version("dummy") == "1.2.3"
    assert routes.check_version("dummy", "1.2.0") is None
    with pytest.raises(EngineVersionError, match="probed at 1.2.0"):
        routes.check_version("dummy", "2.0.0")


def _service(monkeypatch: pytest.MonkeyPatch, install: Callable[..., None], listed: dict) -> None:
    """A service whose profile states its range, with `listed` as the checker's profiles."""
    profile = Profile(versions=("1.2.0", "1.4.1"), version_range=("1.2.0", "2.0"))
    install(("svc", EnginePlugin(engine="svc", profile=profile, built_for=PLUGIN_API)))
    monkeypatch.setattr(routes, "_options_json", lambda: {"profiles": listed})


@pytest.mark.parametrize("listed", [{}, {"svc": {"engine": "svc", "versions": ["1.2.0", "1.4.1"]}}])
def test_a_stated_range_covers_the_versions_in_it(
    monkeypatch: pytest.MonkeyPatch, install_plugins: Callable[..., None], listed: dict
) -> None:
    """A service states its range: inside it an unprobed version warns, whichever
    minor it is, and outside it is refused. It holds where the package's own
    checker lists the profile too."""
    _service(monkeypatch, install_plugins, listed)
    for v in ("1.2.0", "1.4.1"):
        assert routes.check_version("svc", v) is None
    for v in ("1.2.7", "1.3.0", "1.99.0"):
        with pytest.warns(routes.EngineVersionWarning, match=f"svc {v} .* what 1.4.1 does"):
            assert routes.check_version("svc", v)
    for v in ("1.1.9", "2.0.0", "nightly"):
        with pytest.raises(EngineVersionError, match=r"needs a version of svc in >=1\.2\.0,<2\.0"):
            routes.check_version("svc", v)


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({}, "without versions"),
        ({"versions": ("1.2.0",), "manifest": "m.json"}, "with a manifest"),
        ({"versions": ("1.2.0", "2.0.0")}, "leaves out the probed versions 2.0.0"),
        ({"versions": ("1.1.9",)}, "leaves out the probed versions 1.1.9"),
        ({"versions": ("1.2.0",), "version_range": ("2.0", "1.2")}, "must be below"),
        ({"versions": ("1.2.0",), "version_range": ("1.2.0", "2")}, "a major and a minor"),
        ({"versions": ("1.2.0",), "version_range": ("1.2.0",)}, "two versions as text"),
        ({"versions": ("1.2.0",), "version_range": (1.2, 2.0)}, "two versions as text"),
    ],
)
def test_a_range_that_does_not_fit_is_refused(fields: dict[str, Any], why: str) -> None:
    stated: dict[str, Any] = {"version_range": ("1.2.0", "2.0"), **fields}
    with pytest.raises(ValueError, match=why):
        Profile(**stated)


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_an_engine_users_install_states_no_range(engine: str) -> None:
    """Its range is the probed minors, which its package's bound repeats (D70)."""
    pytest.importorskip(f"sverify_{engine}")
    profile = _plugins.plugins()[engine].profile
    assert profile is not None and profile.version_range is None


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_its_settings_are_checked(installed: None) -> None:
    assert _engine_settings.differences("dummy", {"dummy_mode": "strict"}) == []
    with pytest.raises(EngineSettingsError, match=r"dummy_mode.*dummy\.set\('dummy_mode'"):
        routes.check_settings("dummy", {"dummy_mode": "loose"})


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_semantics_needs_a_checker_with_the_profile(installed: None) -> None:
    con = sv.connect()
    con.put("t", pa.table({"i": [1, 2]}))
    t = con.table("t")
    # The checker in use is sverify's own, which has no profile "dummy".
    said = "no profile of the engine 'dummy'.*SVERIFY_CHECKER"
    with pytest.raises(EngineMissingError, match=said):
        sv.verify(t.filter(t.i > 0), semantics="dummy")  # type: ignore[arg-type]


@needs_repo
def test_the_released_snapshot_writes_sql_and_reaches_no_verdict_and_no_run() -> None:
    """With sverify's own checker, what `sverify-snowflake`'s was released with
    (`_checker._released_entry`) is enough to write SQL; its semantics and a run
    need that package's checker."""
    pytest.importorskip("sverify_snowflake")
    if _checker.knows("snowflake"):
        pytest.skip("the checker in use is Snowflake's")
    assert _checker._released_entry("snowflake") is not None
    con = sv.connect()
    con.put("t", pa.table({"i": [1, 2]}))
    t = con.table("t")
    report = sv.verify(t.filter(t.i > 0))
    assert "SELECT" in report.to_sql("snowflake")
    said = "no profile of the engine 'snowflake'"
    with pytest.raises(EngineMissingError, match=said):
        sv.verify(t.filter(t.i > 0), semantics="snowflake")  # type: ignore[arg-type]
    with pytest.raises(EngineMissingError, match=said):
        report.route("snowflake")
    for unverified in (False, True):
        with pytest.raises(EngineMissingError, match=said):
            report.run(con, engine="snowflake", unverified=unverified)


def test_only_a_package_sverify_names_has_a_released_snapshot() -> None:
    assert _checker._released_entry("dummy") is None


def _toy_lift(query, schemas, semantics):
    """A toy dialect that reads DuckDB's text, as an engine's package would read its own."""
    from sverify_duckdb.sql import lift_duckdb as lift

    return lift(query, schemas, "portable" if semantics == "toy" else semantics)


TOY = EnginePlugin(
    engine="toy", profile=Profile(), sql=SQLFrontEnd("toy", _toy_lift), built_for=PLUGIN_API
)
NO_PROFILE = EnginePlugin(engine="bare", sql=SQLFrontEnd("bare", _toy_lift), built_for=PLUGIN_API)


@pytest.fixture
def sql_dialects(install_plugins: Callable[..., None]) -> None:
    install_plugins(("toy", TOY), ("bare", NO_PROFILE))


def test_duckdb_reads_sql_through_the_same_registry_entry() -> None:
    plugin, front = _plugins.sql_front_end("duckdb")
    assert plugin.engine == "duckdb" and front.read == "duckdb"


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_a_dialect_from_outside_is_lifted_through_the_seam(
    install_plugins: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    install_plugins(("toy", _with_checker(TOY, monkeypatch)))
    t = ibis.table({"a": "int64"}, name="t")
    via_toy = sv.sql("SELECT a + 1 AS b FROM t", dialect="toy", semantics="toy", tables={"t": t})  # type: ignore[call-overload]
    via_duckdb = sv.sql("SELECT a + 1 AS b FROM t", tables={"t": t})
    # An expression whose every step names "toy" is verified under it by
    # default (ruling 405), and the checker has no toy profile: name one.
    assert (
        sv.verify(via_toy, on_inferred="off", semantics="portable").verdict
        == sv.verify(via_duckdb, on_inferred="off").verdict
    )
    op: Any = via_toy.op()
    assert op.dialect == "toy"


def _with_checker(plugin: EnginePlugin, monkeypatch: pytest.MonkeyPatch) -> EnginePlugin:
    """`plugin` with a profile that names the checker in use, which makes its engine a
    semantics (#6846)."""
    assert plugin.profile is not None
    monkeypatch.setenv("SVERIFY_CHECKER", str(own := _checker.checker_path()))
    return replace(plugin, profile=replace(plugin.profile, checker=own))


class NearDuck(DuckDB):
    """A dialect SQLGlot lacks, as an engine's package registers it: under `nearduck`."""


NEARDUCK = EnginePlugin(
    engine="nearduck",
    profile=Profile(),
    sql=SQLFrontEnd(
        "nearduck", lambda query, schemas, semantics: _toy_lift(query, schemas, "portable")
    ),
    built_for=PLUGIN_API,
)


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_a_struct_a_step_in_an_outside_dialect_does_not_name(
    install_plugins: Callable[..., None],
) -> None:
    """Left out of the plan as under DuckDB's dialect (#6516) where SQLGlot reads the text,
    and kept where it knows no such dialect."""
    from sverify.ibis_substrait import to_substrait_json

    install_plugins(("nearduck", NEARDUCK), ("toy", TOY))
    t = ibis.table({"a": "int64", "payload": "struct<x: int64>"}, name="t")

    def step(query: str, dialect: str) -> Any:
        return sv.sql(query, dialect=dialect, tables={"t": t})

    left_out = step("SELECT a FROM t WHERE a > 0", "nearduck")
    assert '"payload"' not in to_substrait_json(left_out)
    con = sv.connect("duckdb")
    con.put("t", pa.table({"a": [1, -1], "payload": [{"x": 1}, None]}))
    report = sv.verify(left_out, on_inferred="off", semantics="portable")
    assert report.run(con).to_pylist() == [{"a": 1}]
    for query, dialect in (("SELECT payload FROM t", "nearduck"), ("SELECT a FROM t", "toy")):
        assert '"payload"' in to_substrait_json(step(query, dialect))


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_an_unknown_dialect_names_the_installed_ones(sql_dialects: None) -> None:
    from sverify._plugins import sql_front_ends

    t = ibis.table({"a": "int64"}, name="t")
    # Spark's package reads its SQL too, where it is installed (#866).
    names = ", ".join(repr(n) for n in sorted(sql_front_ends()))
    assert {"bare", "duckdb", "toy"} <= set(sql_front_ends())
    with pytest.raises(ValueError, match=f"dialect must be {names}, not 'postgres'"):
        sv.sql("SELECT a FROM t", dialect="postgres", tables={"t": t})


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_a_dialect_whose_plugin_has_no_checker_profile_is_refused(sql_dialects: None) -> None:
    t = ibis.table({"a": "int64"}, name="t")
    with pytest.raises(ValueError, match="brings no checker profile"):
        sv.sql("SELECT a FROM t", dialect="bare", semantics="bare", tables={"t": t})  # type: ignore[call-overload]
    sv.sql(
        "SELECT a FROM t", dialect="bare", tables={"t": t}
    )  # the reference reading is the front-end's to offer


def test_the_checker_precedence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    mine = tmp_path / "substrait-check-dummy"
    mine.touch()
    monkeypatch.delenv("SVERIFY_CHECKER", raising=False)
    monkeypatch.delenv("SVERIFY_CHECK", raising=False)
    monkeypatch.setattr(
        _plugins,
        "plugins",
        lambda: {
            "dummy": EnginePlugin(
                engine="dummy",
                profile=Profile(checker=mine),
                built_for=PLUGIN_API,
            )
        },
    )
    assert _checker._checker_file() == mine
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "env-checker"))
    assert _checker._checker_file() == tmp_path / "env-checker"
    monkeypatch.delenv("SVERIFY_CHECKER")
    monkeypatch.setattr(
        _plugins,
        "plugins",
        lambda: {
            "a": EnginePlugin(engine="a", profile=Profile(checker=mine), built_for=PLUGIN_API),
            "b": EnginePlugin(
                engine="b", profile=Profile(checker=tmp_path / "other"), built_for=PLUGIN_API
            ),
        },
    )
    with pytest.raises(ValueError, match="a, b each name a checker"):
        _checker._checker_file()


def test_an_installed_record_replaces_the_built_in_one_whole(
    install_plugins: Callable[..., None], tmp_path: Path
) -> None:
    """One engine has one record (#3396): a package's record for an engine
    sverify has a record of its own for (`substrait`) replaces that one whole."""
    own = EnginePlugin(
        engine="substrait",
        profile=Profile(checker=tmp_path / "substrait-check-own"),
        built_for=PLUGIN_API,
    )
    install_plugins(("substrait", own), first=True)
    assert _plugins.plugins()["substrait"] is own


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_an_engine_two_records_claim_is_refused_by_name(
    install_plugins: Callable[..., None],
) -> None:
    """Two installed records of one engine register neither (ruling 403,
    amendment B): any use of the name raises, naming both, and the reference
    and the other engines work as before. So does an engine whose record did
    not load."""
    with pytest.warns(_plugins.EnginePluginWarning, match="both register the engine 'twin'"):
        install_plugins(
            ("twin", EnginePlugin(engine="twin", title="One", built_for=PLUGIN_API)),
            ("twin", EnginePlugin(engine="twin", title="Two", built_for=PLUGIN_API)),
            ("gone", ImportError("no module named gone_engine")),
            first=True,
        )
        assert "twin" not in _plugins.plugins()
    for use in (
        lambda: _plugins.find("twin"),
        lambda: _plugins.sql_front_end("twin"),
        lambda: sv.verify(ibis.table({"a": "int64"}, name="t"), semantics="twin"),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError, match="both register the engine 'twin'.*uninstall one"):
            use()
    with pytest.raises(UsageError, match="both register the engine 'twin'"):
        _sql.read_query(Path("q.sql"), "twin")  # sverify check --dialect twin
    with pytest.raises(ValueError, match="'gone'.*did not load: no module named gone_engine"):
        _plugins.find("gone")
    assert _plugins.find("duckdb") is not None
    sv.verify(ibis.table({"a": "int64"}, name="t"))


def test_a_dialect_two_engines_read_is_refused(install_plugins: Callable[..., None]) -> None:
    """Two installed engines that read one SQL dialect register neither
    front-end (#3605): reading it raises, naming both, whichever order the
    registry holds them in, and the other dialects read as before."""
    from sverify.errors import PluginConflictError

    def front(read: str) -> SQLFrontEnd:
        return SQLFrontEnd(read=read, lift=_toy_lift)

    with pytest.warns(_plugins.EnginePluginWarning, match="'one' and 'two' both read"):
        install_plugins(
            ("one", EnginePlugin(engine="one", sql=front("twinql"), built_for=PLUGIN_API)),
            ("two", EnginePlugin(engine="two", sql=front("twinql"), built_for=PLUGIN_API)),
        )
    assert "twinql" not in _plugins.sql_front_ends()
    with pytest.raises(PluginConflictError, match="'one' and 'two' both read.*'twinql'"):
        _plugins.sql_front_end("twinql")
    # `sv.sql` keeps the type and its code (#4271).
    with pytest.raises(PluginConflictError, match="'one' and 'two' both read"):
        sv.sql("SELECT 1 AS x", dialect="twinql")
    assert PluginConflictError.code == "plugin_conflict"
    assert issubclass(PluginConflictError, ValueError)
    assert _plugins.sql_front_end("duckdb")[0].engine == "duckdb"


def test_the_state_store_is_the_engine_s(installed: None) -> None:
    """The engine a view runs on keeps its state: an instance of its plugin's
    store (`EnginePlugin.store`, #1189). sverify has none of its own,
    and an engine without one runs no incremental view."""
    from sverify._state import store_for
    from sverify.engines import Store
    from sverify_duckdb import DuckDBStore

    assert isinstance(store_for("dummy"), DummyStore)
    assert isinstance(store_for("duckdb"), DuckDBStore)
    with pytest.raises(TypeError):
        Store()  # type: ignore[abstract]
    with pytest.raises(ValueError, match=r"'snowflake' keeps no pipeline state .*'duckdb'"):
        store_for("snowflake")


def test_an_engine_that_only_runs_plans_names_no_store(
    install_plugins: Callable[..., None],
) -> None:
    """An engine that runs plans and keeps no pipeline state names no store,
    and a refresh on it is refused by name (#5006)."""
    from sverify._store import store_for

    runs = EnginePlugin(engine="runsonly", runner=Runner(run=_no_run), built_for=PLUGIN_API)
    install_plugins(("runsonly", runs))
    with pytest.raises(ValueError, match=r"'runsonly' keeps no pipeline state .*'duckdb'"):
        store_for("runsonly")


@pytest.mark.parametrize(
    "package", ["sverify_duckdb", "sverify_polars", "sverify_spark", "sverify_fabric"]
)
def test_an_engine_package_is_built_for_this_plugin_api(package):
    """A build from main carries the release's version, so only the revision
    an engine's record states tells it from PyPI's sverify (#1585, #5001).
    The engine packages move with every bump."""
    mod = pytest.importorskip(package)
    assert mod.PLUGIN.built_for == PLUGIN_API


@needs_repo
def test_the_oldest_plugin_api_has_its_upgrading_note():
    """Raising `PLUGIN_API_OLDEST` drops the plugins built for the revisions
    below it, which F423 allows one minor release after their deprecation: the
    release says so in `docs/upgrading.md`, or until it is cut in a note in
    `docs/upgrading.d/` (#5001)."""
    pages = [ROOT / "docs/upgrading.md", *sorted((ROOT / "docs/upgrading.d").glob("*.md"))]
    assert any(f"`PLUGIN_API_OLDEST` is {PLUGIN_API_OLDEST}" in p.read_text() for p in pages)


#: PLUGIN_API and EnginePlugin's fields; change both together.
PINNED = (
    21,
    (
        "engine",
        "title",
        "profile",
        "dialect",
        "sql",
        "runner",
        "store",
        "refuses",
        "built_for",
    ),
)

#: The fields of the records a plugin builds inside `EnginePlugin`, and
#: `Store`'s public methods (sorted), at `PINNED`'s
#: revision (#3596); change them with it.
PINNED_PARTS = {
    "Setting": ("name", "expected", "action", "affects", "options"),
    "SQLFrontEnd": ("read", "lift", "assumes", "types"),
    "Lifted": (
        "plan",
        "schema",
        "differences",
        "context",
        "partial_sums",
        "typed_lists",
        "counts_days",
    ),
    "Profile": (
        "checker",
        "manifest",
        "versions",
        "version_range",
        "translation",
        "guard_free_theorem",
        "floor_division",
        "refuse_plan",
    ),
    "Runner": (
        "run",
        "local",
        "modules",
        "credentials",
        "issue_free",
        "run_tables",
        "fallbacks",
        "read_route",
        "session",
        "version",
        "run_version",
        "read_settings",
        "restore",
        "refuse_plan",
        "refuse_declared_types",
        "fired_check",
    ),
    "Store methods": (
        "apply",
        "consolidated",
        "content_digest",
        "copy",
        "duplicate_key_rows",
        "duplicate_keys",
        "expanded",
        "filter_rows",
        "footer_bounds",
        "has_negative",
        "ibis",
        "in_place",
        "kept",
        "key_counts",
        "key_indices",
        "matching",
        "memory_limit_error",
        "merge",
        "missing",
        "negated",
        "prune",
        "read",
        "reads",
        "refuse_uncompared",
        "retire",
        "row_count",
        "sink_writer",
        "split_matching",
        "weighted",
        "weights_in",
        "where_refusal",
        "widen",
        "with_keys",
        "without_keys",
        "write_files",
    ),
}


def test_plugin_api_is_bumped_with_the_plugin_fields():
    """Engine packages check `_meta.PLUGIN_API` (#1585). Changing
    `EnginePlugin`'s fields, or those of the records inside it, or what a
    `Store` defines, means bumping it, and the pins below with it."""
    import dataclasses

    from sverify import _meta
    from sverify.engines import EnginePlugin, Lifted, Profile, Setting, SQLFrontEnd, Store

    fields = tuple(f.name for f in dataclasses.fields(EnginePlugin))
    assert (_meta.PLUGIN_API, fields) == PINNED
    parts = {
        c.__name__: tuple(f.name for f in dataclasses.fields(c))
        for c in (Setting, SQLFrontEnd, Lifted, Profile, Runner)
    }
    parts["Store methods"] = tuple(
        sorted(n for n, v in vars(Store).items() if callable(v) and not n.startswith("_"))
    )
    assert parts == PINNED_PARTS


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_the_report_names_the_front_end_that_read_the_sql(sql_dialects: None) -> None:
    """Ruling 427, amendment A (Q7): `Report.sql_front_ends` holds one record
    per dialect, DuckDB's included, in the report and in its JSON; the text
    names the others'. A transformation without SQL has none."""
    from sverify.types import Reading

    t = ibis.table({"a": "int64"}, name="t")
    toy = sv.verify(
        sv.sql("SELECT a AS b FROM t", dialect="toy", tables={"t": t}), on_inferred="off"
    )
    assert toy.sql_front_ends == (Reading("toy", "test_profile_plugins", None, ""),)
    assert "sql read by test_profile_plugins (toy)" in toy.notes
    back = sv.Report.from_json(toy.to_json())
    assert back.sql_front_ends == toy.sql_front_ends
    duck = sv.verify(sv.sql("SELECT a AS b FROM t", tables={"t": t}), on_inferred="off")
    [read] = duck.sql_front_ends
    assert (read.dialect, read.package) == ("duckdb", "sverify-duckdb") and read.version
    assert not any(n.startswith("sql read by") for n in duck.notes)
    assert sv.verify(t.select(b=t.a), on_inferred="off").sql_front_ends == ()


def test_a_lifted_query_needs_its_plan_and_schema_only() -> None:
    """Ruling 427 (Q1): `Lifted` is part of the plugin interface, one class
    that `sverify.sql_lift` re-exports, and each optional field claims
    nothing by default."""
    from sverify import sql_lift
    from sverify.engines import Lifted

    assert sql_lift.Lifted is Lifted
    lifted = Lifted({"relations": []}, ibis.schema({"a": "int64"}))
    assert (lifted.differences, lifted.context, dict(lifted.partial_sums)) == ((), None, {})


@pytest.mark.parametrize("dialect", sorted(_plugins.sql_front_ends()))
def test_the_core_refuses_another_engine_s_semantics(dialect: str) -> None:
    """Ruling 427 (Q2): a dialect's text is read under its engine's semantics
    or the portable one. The core refuses any other before the lift, by
    `sverify.sql` and by the lift itself."""
    plugin, _ = _plugins.sql_front_end(dialect)
    other = next(e for e in ("duckdb", "spark", "polars") if e != plugin.engine)
    with pytest.raises(ValueError, match=f"semantics must be .*, not '{other}'"):
        sv.sql("SELECT 1 AS a FROM t", dialect=dialect, semantics=other)  # type: ignore[call-overload]
    with pytest.raises(ValueError, match=f"read under semantics '{plugin.engine}' or 'portable'"):
        _plugins.lift_sql(dialect, "SELECT 1 AS a", {}, other)


@pytest.mark.filterwarnings("ignore::sverify._plugins.EnginePluginWarning")
def test_the_lift_is_not_called_for_another_engine_s_semantics(
    install_plugins: Callable[..., None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ruling 427 (Q2): a front-end that forgot to refuse another engine's
    semantics is never asked to lift under it, here or from the CLI."""
    from sverify.cli import main

    calls: list[str] = []

    def lift(query: str, schemas: Any, semantics: str) -> Any:
        calls.append(semantics)
        return _toy_lift(query, schemas, semantics)

    lax = EnginePlugin(
        engine="lax", profile=Profile(), sql=SQLFrontEnd("lax", lift), built_for=PLUGIN_API
    )
    install_plugins(("lax", _with_checker(lax, monkeypatch)))
    with pytest.raises(ValueError, match="read under semantics 'lax' or 'portable', not 'duckdb'"):
        _plugins.lift_sql("lax", "SELECT 1 AS a", {}, "duckdb")
    t = ibis.table({"a": "int64"}, name="t")
    with pytest.raises(ValueError, match="semantics must be 'lax' or 'portable', not 'duckdb'"):
        sv.sql("SELECT a FROM t", dialect="lax", semantics="duckdb", tables={"t": t})  # type: ignore[call-overload]
    (tmp_path / "q.sql").write_text("SELECT a FROM t")
    (tmp_path / "s.yaml").write_text("t:\n  a: BIGINT\n")
    argv = ["check", str(tmp_path / "q.sql"), "--schema", str(tmp_path / "s.yaml")]
    assert main([*argv, "--dialect", "lax", "--semantics", "duckdb"]) == 2
    assert calls == []
    sv.sql("SELECT a FROM t", dialect="lax", semantics="portable", tables={"t": t})
    assert calls and set(calls) == {"portable"}


# An engine from outside that runs plans (#852): a runtime and the secrets
# its runs take. The toy runner hands the plan to DuckDB and keeps what it
# was given.

_GIVEN: dict[str, Any] = {}


def _toy_runner(con, plan_json, session, *, keep, finite, tie_free, credentials=None, **_):
    from sverify.engines import run

    _GIVEN["credentials"] = credentials
    return run(con, plan_json, "duckdb", finite=finite, tie_free=tie_free)


TOY_RUNNER = EnginePlugin(
    engine="toyrun",
    runner=Runner(run=_toy_runner, credentials={"token": "toyrun-token"}),
    store=ArrowStore,
    built_for=PLUGIN_API,
)


@pytest.fixture
def toy_runner(install_plugins: Callable[..., None]) -> None:
    install_plugins(("toyrun", TOY_RUNNER))
    _GIVEN.clear()


def test_a_record_registered_in_code_is_an_engine_until_the_block_ends() -> None:
    """#5000: `profiles.installed` registers a record as its package would,
    engine lists included, and takes it away again."""
    import sverify.engines

    assert TOY_RUNNER.runner is not None
    toy = replace(TOY_RUNNER, runner=replace(TOY_RUNNER.runner, local=True))
    assert "toyrun" not in sverify.engines.ENGINES
    with _plugins.installed(toy):
        assert _plugins.plugins()["toyrun"] is toy
        assert "toyrun" in sverify.engines.ENGINES
    assert "toyrun" not in _plugins.plugins()
    assert "toyrun" not in sverify.engines.ENGINES
    from sverify.sql import DIALECTS

    assert DIALECTS == _engines.DIALECTS


def test_two_records_in_code_for_one_engine_conflict() -> None:
    """Two records of one engine conflict as two packages' do: neither is used."""
    twin = replace(TOY_RUNNER)
    with (
        pytest.warns(_plugins.EnginePluginWarning, match="both register the engine 'toyrun'"),
        _plugins.installed(TOY_RUNNER, twin),
        pytest.raises(PluginConflictError),
    ):
        _plugins.plugins()["toyrun"]


@sv.transform()
def _positive(t):
    return t.filter(t.x > 0)


def _toy_node():
    from sverify.io import StaticSource

    return _positive(StaticSource(pa.table({"x": [-1, 2, 3]}), name="t"))


def test_a_plugin_engine_runs_by_name_and_gets_its_secrets_by_reference(
    toy_runner: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`sverify.engines.run` runs a plan on an engine a package registers, by
    its name, and hands its runner the secrets it takes as `Secret`
    references resolved through the configured resolver (#775): no value
    passes through sverify."""
    from sverify.engines import run
    from sverify.io import Secret

    assert "plugin" in (run.__doc__ or "")
    con = sv.connect()
    con.create("t", ibis.schema({"x": "int64"}), [(-1,), (2,), (3,)])
    plan = _toy_node().internal_plan
    monkeypatch.setenv("TOYRUN_TOKEN", "by-name")
    monkeypatch.setenv("OTHER_TOKEN", "by-reference")
    assert sorted(r["x"] for r in run(con, plan, "toyrun").to_pylist()) == [2, 3]
    token = _GIVEN["credentials"]["token"]
    assert isinstance(token, Secret) and token.ref == "toyrun-token"
    assert token.value() == "by-name"
    run(con, plan, "toyrun", credentials={"token": "env:OTHER_TOKEN"})
    assert _GIVEN["credentials"]["token"].value() == "by-reference"
    with pytest.raises(
        ValueError, match="'toyrun' takes no secret 'password'; its runner takes 'token'"
    ):
        run(con, plan, "toyrun", credentials={"password": "env:OTHER_TOKEN"})
    with pytest.raises(ValueError, match="'duckdb' takes no secret 'token'"):
        run(con, plan, "duckdb", credentials={"token": "env:OTHER_TOKEN"})


def test_the_plugins_load_whichever_module_is_imported_first():
    """An engine package loads while sverify reads its plugins, so what it
    imports at module level must not need the registry (#3396): a cycle
    shows as a plugin that did not load. Each first import runs in a fresh
    interpreter, all at once."""
    import subprocess
    import sys

    pytest.importorskip("sverify_duckdb")
    firsts = ["sverify", "sverify.engine", "sverify.errors", "sverify.engines", "sverify_duckdb"]
    runs = {
        first: subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import warnings; warnings.simplefilter('error')\n"
                f"import {first}\n"
                "from sverify.engines import plugins\n"
                "print(sorted(plugins()))\n",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for first in firsts
    }
    for first, p in runs.items():
        out, err = p.communicate()
        assert p.returncode == 0, f"import {first} first: {err}"
        assert "duckdb" in out, f"import {first} first: {out}"


@pytest.mark.parametrize("name", ["portable", "reference"])
def test_no_plugin_takes_the_portable_semantics_name(
    install_plugins: Callable[..., None], name: str
) -> None:
    """#4277: the portable semantics belongs to no engine. A record that
    registers it, or an entry point of that name that does not load, is
    skipped with a warning, and `verify` never reads it."""

    def refuse(plan: object) -> None:
        raise AssertionError("the portable semantics read a plugin's refusal")

    # A record registered in code is checked as it registers (`installed`).
    with pytest.warns(_plugins.EnginePluginWarning, match=f"{name!r} is the portable"):
        install_plugins(
            (
                name,
                EnginePlugin(
                    engine=name,
                    profile=Profile(refuse_plan=refuse),
                    built_for=PLUGIN_API,
                ),
            )
        )
    found = _plugins.plugins()
    assert name not in found and _plugins.find(name) is None
    assert sv.verify(ibis.table({"a": "int64"}, name="t")).verdict == sv.Verdict.PROVED
    install_plugins((name, ImportError("no module named acme")))
    with pytest.warns(_plugins.EnginePluginWarning, match=f"{name!r} is the portable"):
        assert _plugins.find(name) is None


def test_a_writers_plan_refusal_holds_without_a_route() -> None:
    """#4277: `Dialect.refuse_plan` refuses SQL for a writer that has no
    profile, so no route checks it first."""
    from sverify.sql import dialect_of

    class Acme(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def refuse_plan(self, plan: dict) -> None:
            raise ValueError("Acme writes no plan yet")

    t = ibis.table({"x": "int64"}, name="t")
    with pytest.raises(routes.RouteError, match="Acme writes no plan yet"):
        sv.verify(t.select(t.x)).to_sql(Acme("acme"))


def test_a_plugin_that_names_itself_portable_is_skipped(
    install_plugins: Callable[..., None],
) -> None:
    """#4277: the record's own name is checked too, not only its entry
    point's."""
    install_plugins(("acme", EnginePlugin(engine="portable", built_for=PLUGIN_API)))
    with pytest.warns(_plugins.EnginePluginWarning, match="'portable' is the portable"):
        found = _plugins.plugins()
    assert "portable" not in found and "acme" not in found


def test_a_skipped_portable_entry_point_leaves_its_value_to_the_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#4277: an entry point skipped for its reserved name is not read, so
    another entry point of the same module:attribute still loads."""

    class Named:
        def __init__(self, name: str) -> None:
            self.name, self.value = name, "pkg:PLUGIN"

        def load(self) -> EnginePlugin:
            return EnginePlugin(engine="acme", built_for=PLUGIN_API)

    eps = [*entry_points(group=_plugins.GROUP), Named("portable"), Named("acme")]
    monkeypatch.setattr(
        _plugins, "entry_points", lambda group: eps if group == _plugins.GROUP else []
    )
    _plugins.plugins.cache_clear()
    try:
        with pytest.warns(_plugins.EnginePluginWarning, match="'portable' is the portable"):
            found = _plugins.plugins()
        assert "acme" in found
    finally:
        _plugins.plugins.cache_clear()


def test_an_engine_under_the_old_group_is_skipped_and_named(monkeypatch) -> None:
    """#5004: sverify no longer reads the group `sverify.profiles`. It loads
    nothing from there, warns once, and a call that names the engine says why
    it is missing."""

    class Old:
        name, value = "acme", "acme_pkg:PLUGIN"

        def load(self) -> None:
            raise AssertionError("the old group is not loaded")

    old = {_plugins.GROUP: list(entry_points(group=_plugins.GROUP)), "sverify.profiles": [Old()]}
    monkeypatch.setattr(_plugins, "entry_points", lambda group: old[group])
    _plugins._old_group.cache_clear()
    _plugins.plugins.cache_clear()
    try:
        with pytest.warns(_plugins.EnginePluginWarning, match="'acme'.*no longer reads") as seen:
            assert "acme" not in _plugins.plugins()
            _plugins.plugins.cache_clear()
            _plugins.plugins()
        assert len([w for w in seen if "acme" in str(w.message)]) == 1
        t = ibis.table({"x": "int64"}, name="t")
        with pytest.raises(EngineMissingError, match="under 'sverify.engines'"):
            sv.verify(t.select(t.x), semantics="acme")
    finally:
        _plugins._old_group.cache_clear()
        _plugins.plugins.cache_clear()


def test_a_package_under_both_groups_loads_without_a_warning(monkeypatch) -> None:
    """#5004: a release that works with sverify 0.12 and 0.13 registers its
    engine under both groups. It loads from the new one, and is not said to be
    skipped."""

    class Both:
        name, value = "acme", "acme_pkg:PLUGIN"

        def load(self) -> EnginePlugin:
            return EnginePlugin(engine="acme", built_for=PLUGIN_API)

    new = [*entry_points(group=_plugins.GROUP), Both()]
    groups = {_plugins.GROUP: new, "sverify.profiles": [Both()]}
    monkeypatch.setattr(_plugins, "entry_points", lambda group: groups[group])
    _plugins._old_group.cache_clear()
    _plugins.plugins.cache_clear()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", _plugins.EnginePluginWarning)
            assert "acme" in _plugins.plugins()
        assert _plugins.not_installed("acme") is None
    finally:
        _plugins._old_group.cache_clear()
        _plugins.plugins.cache_clear()


def test_a_writers_refusal_without_a_message_still_refuses() -> None:
    """#4277: a `refuse_plan` that raises `ValueError()` refuses the SQL too."""
    from sverify.sql import dialect_of

    class Acme(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def refuse_plan(self, plan: dict) -> None:
            raise ValueError

    t = ibis.table({"x": "int64"}, name="t")
    with pytest.raises(routes.RouteError, match="acme refuses the plan"):
        sv.verify(t.select(t.x)).to_sql(Acme("acme"))


# -- one engine's install leaves the others as they were (#4278) ----------------


#: An engine that runs on PyArrow and DuckDB's modules and knows its own
#: version better than their distributions do.
_ACME_RUNNER = Runner(
    run=_no_run,
    modules=("pyarrow", "duckdb"),
    version=lambda: "4.2.1",
    session=lambda obj: getattr(obj, "acme", False),
)


def _lift_acme(sql: str, tables: Any, semantics: str) -> Any:
    raise AssertionError("acme's front-end is never asked here")


ACME = EnginePlugin(
    engine="acme",
    runner=_ACME_RUNNER,
    store=ArrowStore,
    sql=SQLFrontEnd("acme", _lift_acme),
    built_for=PLUGIN_API,
)


@pytest.fixture
def acme(
    install_plugins: Callable[..., None],
    state_engine: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sverify import _engines

    state_engine("acme", guards=("make_date",))

    install_plugins(("acme", ACME))
    monkeypatch.setattr(_engines, "MODULES", {**_engines.MODULES, "acme": _ACME_RUNNER.modules})


def test_a_sink_records_the_version_routing_reads(acme: None) -> None:
    """The runner's own version, then a session's, as the routes read them,
    not the first module's distribution."""

    class Session:
        acme = True
        version = "4.3.0"

    assert _plugins.runtime("acme")["engine_version"] == "4.2.1"
    assert _plugins.runtime(Session())["engine_version"] == "4.3.0"
    assert routes.installed_version("acme") == "4.2.1"


def test_a_guard_another_engine_lists_still_runs_where_it_runs(acme: None) -> None:
    """DuckDB runs every guard (`sverify_raise`); acme listing the date guard
    takes nothing from it."""
    import json

    from sverify import _support

    t = ibis.table({"y": "int64", "m": "int64", "d": "int64"}, name="t")
    plan = json.loads(sv.verify(t.select(x=ibis.date(t.y, t.m, t.d))).internal_plan or "")
    _support.check(plan, "duckdb")
    _support.check(plan, "acme")
    with pytest.raises(ValueError, match="make_date") as refused:
        _support.check(plan, "polars")
    assert "RANGE frame" not in str(refused.value)


def test_an_alias_does_not_make_an_engines_sql_ambiguous(acme: None) -> None:
    """acme runs on DuckDB's module, and a DuckDB backend's SQL is still DuckDB's;
    a name only aliases name two engines' front-ends is refused, naming them."""
    from types import SimpleNamespace

    from sverify.ibis_substrait import relations
    from sverify.plan_json import ProducerUnsupported

    pytest.importorskip("sverify_duckdb")
    assert relations._backend_sql([SimpleNamespace(name="duckdb")]) == ("portable", "duckdb")
    assert relations._backend_sql([SimpleNamespace(name="acme")]) == ("portable", "acme")
    with pytest.raises(ProducerUnsupported, match="pyarrow.*acme.*twin"):
        twin = EnginePlugin(
            engine="twin",
            runner=_ACME_RUNNER,
            sql=SQLFrontEnd("twin", _lift_acme),
            built_for=PLUGIN_API,
        )
        with pytest.MonkeyPatch.context() as m:
            from sverify import _engines

            found = {**_plugins.plugins(), "twin": twin}
            m.setattr(_plugins, "plugins", lambda: found)
            m.setattr(_engines, "MODULES", {**_engines.MODULES, "twin": _ACME_RUNNER.modules})
            relations._backend_sql([SimpleNamespace(name="pyarrow")])


def test_a_guard_no_engine_lists_is_checked_as_a_function_where_no_engine_is_installed() -> None:
    """For an engine sverify has no plugin of, an unlisted guard is
    `sverify_raise` like any function, checked by `supported` as before
    #4278, and a guard an installed engine lists still names that engine."""
    import json

    from sverify import _support

    t = ibis.table({"y": "int64", "m": "int64", "d": "int64"}, name="t")
    plan = json.loads(sv.verify(t.select(x=ibis.date(t.y, t.m, t.d))).internal_plan or "")
    assert _support.supported("sverify_raise", "nowhere")
    _support.check(plan, "nowhere")


def test_a_guard_an_installed_engine_lists_names_it_where_no_engine_is_installed(
    acme: None,
) -> None:
    """The other half of the test above: with acme listing the date guard,
    an engine without a plugin is refused, naming the engines that run it."""
    import json

    from sverify import _support

    t = ibis.table({"y": "int64", "m": "int64", "d": "int64"}, name="t")
    plan = json.loads(sv.verify(t.select(x=ibis.date(t.y, t.m, t.d))).internal_plan or "")
    with pytest.raises(ValueError, match=r"make_date.* runs on .*acme.*: nowhere has no way"):
        _support.check(plan, "nowhere")


def test_an_engine_without_sql_keeps_its_backend_from_an_alias(
    acme: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polars has no SQL front-end: an engine that runs on its module doesn't
    read a Polars backend's SQL in its place (#4278)."""
    from types import SimpleNamespace

    from sverify import _engines
    from sverify.ibis_substrait import relations
    from sverify.plan_json import ProducerUnsupported

    if "polars" not in _plugins.plugins():
        pytest.skip("needs the polars engine")
    monkeypatch.setattr(_engines, "MODULES", {**_engines.MODULES, "acme": ("polars",)})
    with pytest.raises(ProducerUnsupported, match="Ibis backend polars"):
        relations._backend_sql([SimpleNamespace(name="polars")])


def test_the_checker_record_asks_no_engine_for_its_version(
    acme: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A report records the package of the engine that names the checker, and
    never asks that engine for its version: Snowflake's would run a query
    (#4278)."""
    import sys

    def gone() -> str:
        raise RuntimeError("the connection is gone")

    monkeypatch.setitem(vars(_ACME_RUNNER), "version", gone)
    monkeypatch.setattr(_checker, "_checker_source", lambda: (Path(sys.executable), "acme"))
    assert _checker.checker_record()["source"] == "acme"


def test_the_runner_names_every_keyword_the_core_passes_its_runners():
    """`Runner.run` and `run_tables` get keywords beyond the three every
    runner takes; each is in the contract, so a plugin written from it
    accepts them (#4279)."""
    import inspect
    import re

    from sverify import engine
    from sverify.engines import Runner, Store

    source = inspect.getsource(engine._run_plan) + inspect.getsource(engine.run_guard_free)
    passed = set(re.findall(r'extra\["(\w+)"\]', source)) | set(
        re.findall(r'\{"(\w+)": \w+\} if', source)
    )
    assert passed >= {"rows", "unchecked", "issue_free", "credentials"}
    # The class's text: its docstring and its attributes' (`issue_free`'s).
    doc = inspect.getsource(Runner)
    assert {k for k in passed if f"`{k}`" not in doc} == set()
    assert "put(name, table, calendar)" in inspect.getsource(Store)


# -- the registry's own consistency (#4502) --------------------------------------


def test_the_registry_is_read_only() -> None:
    """Z69: the front-ends and the engine lists are derived from it once, so an
    edit would leave a lookup by name disagreeing with them."""
    found = _plugins.plugins()
    record = found["duckdb"]
    edits: tuple[Callable[[], object], ...] = (
        lambda: found.__setitem__("x", record),
        lambda: found.__delitem__("duckdb"),
        lambda: found.__ior__({"x": record}),
        lambda: found.pop("duckdb"),
        found.popitem,
        found.clear,
        lambda: found.setdefault("x", record),
        lambda: found.update(x=record),
    )
    for edit in edits:
        with pytest.raises(TypeError, match="registry is read-only"):
            edit()
    assert found["duckdb"] is record and "x" not in found


def test_a_runners_default_credentials_cannot_be_edited() -> None:
    """Z70: one mapping shared by every runner that names none."""
    with pytest.raises(TypeError):
        Runner(run=_no_run).credentials["token"] = "x"  # type: ignore[index]


class _PartOfAStore(Store):
    """It implements `merge` and leaves out the operations that group rows."""

    def merge(self, plan, schema, a, b, *, keep):
        raise NotImplementedError


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        (EnginePlugin(engine="MyDB", built_for=PLUGIN_API), "an engine's name is lower case"),
        (
            EnginePlugin(engine="part", store=_PartOfAStore, built_for=PLUGIN_API),
            "has a store that leaves out consolidated, duplicate_key_rows",
        ),
        (
            EnginePlugin(engine="idle", store=ArrowStore, built_for=PLUGIN_API),
            "has a store and no runner",
        ),
        (
            EnginePlugin(engine="unstated"),
            "states no built_for; this sverify takes plugin interface",
        ),
        (
            EnginePlugin(engine="newer", built_for=PLUGIN_API + 1),
            f"built for plugin interface {PLUGIN_API + 1}, newer than this sverify",
        ),
        (
            EnginePlugin(engine="older", built_for=PLUGIN_API_OLDEST - 1),
            f"built for plugin interface {PLUGIN_API_OLDEST - 1}, older than this sverify takes",
        ),
    ],
    ids=["mixed case", "part of a store", "a store, no runner", "no built_for", "newer", "older"],
)
def test_a_record_sverify_cannot_use_is_skipped(
    install_plugins: Callable[..., None], record: EnginePlugin, reason: str
) -> None:
    """Z71, Z73: a mixed-case name is unreachable by a connection's lookup, and
    an engine with part of a store would fail in the middle of a refresh."""
    # Registered in code, a record warns where it is registered.
    with pytest.warns(_plugins.EnginePluginWarning, match=reason):
        install_plugins((record.engine, record))
    found = _plugins.plugins()
    assert record.engine not in found and _plugins.find(record.engine) is None


def test_a_session_two_engines_recognise_is_refused(
    install_plugins: Callable[..., None],
) -> None:
    """Z72: neither is picked by its place in the registry."""

    class Session:
        acme = True

    twin = EnginePlugin(engine="twin", runner=_ACME_RUNNER, built_for=PLUGIN_API)
    install_plugins(("acme", ACME), ("twin", twin))
    with pytest.raises(PluginConflictError, match="'acme', 'twin' each recognise this Session"):
        _plugins.find(Session())
    assert _plugins.find("twin") is twin and _plugins.find(object()) is None


def test_a_refused_writer_registration_adds_nothing() -> None:
    """Z77: the unary kinds must not stay where the binary ones are refused."""
    from sverify.sql import core

    unary, binary = dict(core.UN_KINDS), dict(core.BIN_KINDS)
    cases = len(core.CALLS), len(core.EXPRS)
    taken = next(iter(binary))
    with pytest.raises(ValueError, match="kinds registered twice"):
        core.register(
            lambda *_: None,
            lambda *_: None,
            un_kinds={"z77_probe": "int"},
            bin_kinds={taken: binary[taken]},
        )
    assert (unary, binary) == (core.UN_KINDS, core.BIN_KINDS)
    assert (len(core.CALLS), len(core.EXPRS)) == cases


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"refuses": {"md55": ("no md5", "hash it first")}}, "lists refuses 'md55'"),
        ({"refuses": {("nth_valeu", "RANGE"): ("", "")}}, "lists refuses 'nth_valeu'"),
        (
            {"refuses": {("nth_value", "RANGE offsets"): ("", "")}},
            r"lists refuses \('nth_value', 'RANGE offsets'\), whose frame is none of 'ROWS'",
        ),
        ({"refuses": {("lag", "ROWS"): ("", "")}}, r"lists refuses .*, but lag reads no frame"),
        ({"sql": SQLFrontEnd("duckdbb", _toy_lift)}, "reads the SQL dialect 'duckdbb'"),
    ],
    ids=["refuses", "refuses-pair", "frame", "frameless", "sql"],
)
def test_a_misspelt_name_is_refused_at_first_use(
    install_plugins: Callable[..., None], fields: dict[str, Any], message: str
) -> None:
    """A name the record states that sverify has no table row of is refused
    by name where the engine is first used, not silently never matched
    (#5002); loading the record checks nothing, so importing sverify starts
    no checker."""
    install_plugins(("typo", EnginePlugin(engine="typo", built_for=PLUGIN_API, **fields)))
    assert "typo" in _plugins.plugins()
    with pytest.raises(PluginConflictError, match=f"the record of the engine 'typo' {message}"):
        _plugins.find("typo")
    with pytest.raises(PluginConflictError, match=message):
        _plugins.plugins()["typo"]  # and at every use after


def _stating(monkeypatch: pytest.MonkeyPatch, engine: str, **functions: list[str]) -> None:
    """The checker's tables, with `engine` in them listing `functions`."""
    found = _checker._options()
    row = {"extra": [], "window": [], "guards": [], "refused": [], **functions}
    monkeypatch.setattr(
        _checker,
        "_checked_options",
        lambda at: {**found, "functions": {**found["functions"], engine: row}},
    )
    _checker._entry.cache_clear()


@pytest.mark.parametrize(
    ("listed", "named"),
    [
        ({"extra": ["sum", "summ"]}, "the function 'summ'"),
        ({"window": ["std_dv"]}, "the function 'std_dv'"),
        ({"guards": ["Overflow in a RANGE frmae"]}, "the guard 'Overflow in a RANGE frmae'"),
    ],
    ids=["extra", "window", "guards"],
)
def test_a_misspelt_name_in_a_profile_is_refused(
    monkeypatch: pytest.MonkeyPatch, listed: dict[str, list[str]], named: str
) -> None:
    """The checker takes any name in an engine's lists; a misspelt one is
    refused where it is read, not silently never matched (#5002)."""
    _stating(monkeypatch, "typo", **listed)
    with pytest.raises(PluginConflictError, match=f"the engine 'typo' lists {named}"):
        _checker.engine_entry(EnginePlugin(engine="typo", built_for=PLUGIN_API))
    _checker._entry.cache_clear()


def test_an_engine_whose_checker_is_missing_answers_nothing(
    monkeypatch: pytest.MonkeyPatch, install_plugins: Callable[..., None]
) -> None:
    """A record that names a checker, where the one in use doesn't know its engine (#5011):
    each question the checker answers for that engine raises the same error. Listing the
    record, and a refusal on another engine, work."""
    from sverify import _context, _support
    from sverify.sql import dialect_of

    bare = EnginePlugin(engine="bare", dialect=lambda: dialect_of("duckdb"), built_for=PLUGIN_API)
    install_plugins(("dummy", _with_checker(DUMMY, monkeypatch)), ("bare", bare))
    said = "the checker in use has no profile of the engine 'dummy'"
    for ask in (
        lambda: _engine_settings.settings_of("dummy"),
        lambda: routes.check_settings("dummy"),
        lambda: _support.supported("median", "dummy"),
        lambda: _context._clock(ibis.memtable({"x": [1]}), [], "dummy"),
    ):
        with pytest.raises(EngineMissingError, match=said):
            ask()
    assert "dummy" in _plugins.plugins()
    assert "dummy" not in _support.refusal("flatten", "polars")
    # An engine without a profile has no settings and only the functions every engine runs.
    assert _engine_settings.settings_of("bare") == ()
    assert _support.supported("sum", "bare") and not _support.supported("mode", "bare")


def test_a_refused_engine_stops_no_run_on_another(install_plugins: Callable[..., None]) -> None:
    """A margin check asks whether some engine's store holds its input: an
    engine whose record is refused, though its name comes first, isn't used."""
    from sverify.report import _pinned
    from sverify_duckdb import DuckDBStore

    held = DuckDBStore().keep_table(pa.table({"x": [1]}))
    wrong = {"summ": ("", "")}
    install_plugins(("acme", EnginePlugin(engine="acme", refuses=wrong, built_for=PLUGIN_API)))
    with pytest.raises(PluginConflictError):
        _plugins.find("acme")
    assert _pinned(held)
    assert not _pinned(object())


def test_an_entry_point_named_for_another_engine_is_skipped(
    install_plugins: Callable[..., None],
) -> None:
    """The entry point's name is its engine's (#5002): a record under another
    name warns and is skipped, so no engine registers under a name nothing
    looks up."""
    with pytest.warns(_plugins.EnginePluginWarning, match="'typos'.*registers the engine 'typo'"):
        install_plugins(("typos", EnginePlugin(engine="typo", built_for=PLUGIN_API)))
        assert "typo" not in _plugins.plugins()
    assert "typos" not in _plugins.plugins()


def test_the_installed_records_name_only_what_sverify_knows() -> None:
    """Every installed record, sverify's own engines' among them, passes the
    first-use check (#5002)."""
    unknown = {e: _plugins._unknown_name(p) for e, p in _plugins.plugins().items()}
    assert {e: r for e, r in unknown.items() if r} == {}
