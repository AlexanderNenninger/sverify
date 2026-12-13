"""Engine profiles from outside sverify (`sverify.profiles`): a package
registers a `ProfilePlugin` under the entry-point group `sverify.profiles`,
beside sverify's own engines, and the routes, the settings check, the version
check and `semantics=` take it in. The Lean side, a checker over `builtinEntries ++ [an entry]`, is
`docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean`.
"""

from __future__ import annotations

from collections.abc import Iterator
from importlib.metadata import entry_points
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _arrow_store import ArrowStore
from sverify import _checker, _engine_settings, profiles, routes
from sverify.cli import _sql
from sverify.cli._common import UsageError
from sverify.engines.plan import to_sql, written_plan
from sverify.profiles import Profile, ProfilePlugin, Setting, SQLFrontEnd
from sverify.routes import EngineSettingsError, EngineVersionError


class DummyRuntime(ArrowStore):
    """The dummy engine's runtime (`ProfilePlugin.runtime`): its instances keep
    its incremental views' state, as its own handles."""

    version = staticmethod(lambda: "1.2.3")
    restore = staticmethod(lambda s: f"dummy.set({s.name!r}, {s.expected[0]!r})")


DUMMY = ProfilePlugin(
    engine="dummy",
    runtime=DummyRuntime,
    # It has no checker of its own here: the tests use sverify's.
    profile=Profile(
        versions=("1.2.0",),
        translation="the dummy writer, proved (DummyEngine.dummy_sound)",
        settings=(Setting("dummy_mode", ("strict",), "refuse", affects="every value"),),
    ),
)


class _EntryPoint:
    def __init__(self, name: str, value: object) -> None:
        self.name = name
        self._value = value

    def load(self) -> object:
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The dummy profile installed, beside a broken entry point and one that
    loads something else."""
    found = [
        *entry_points(group=profiles.GROUP),
        _EntryPoint("dummy", DUMMY),
        _EntryPoint("broken", ImportError("no module named dummy_broken")),
        _EntryPoint("other", object()),
    ]
    monkeypatch.setattr(profiles, "entry_points", lambda group: found)
    profiles.plugins.cache_clear()
    yield
    profiles.plugins.cache_clear()


def test_no_profile_from_outside_by_default() -> None:
    assert "dummy" not in profiles.plugins()


def test_a_profile_from_outside_is_loaded(installed: None) -> None:
    with pytest.warns(profiles.ProfilePluginWarning) as warned:
        found = profiles.plugins.__wrapped__()
    # `sverify-fabric` (#3016) is a plugin only where it is installed: the
    # wheel tests don't install it yet.
    fabric = {"fabric"} if find_spec("sverify_fabric") else set()
    assert set(found) == {"dummy", "duckdb", "polars", "spark", "snowflake", "substrait"} | fabric
    assert {str(w.message).split("'")[1] for w in warned} == {"broken", "other"}


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_the_routes_take_it_in(installed: None) -> None:
    assert routes.profiles()["dummy"].versions == ("1.2.0",)
    assert DUMMY.profile is not None
    assert routes.translations()["dummy"] == DUMMY.profile.translation
    assert routes.installed_version("dummy") == "1.2.3"
    assert routes.check_version("dummy", "1.2.0") is None
    with pytest.raises(EngineVersionError, match="probed at 1.2.0"):
        routes.check_version("dummy", "2.0.0")


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_its_settings_are_checked(installed: None) -> None:
    assert _engine_settings.differences("dummy", {"dummy_mode": "strict"}) == []
    with pytest.raises(EngineSettingsError, match=r"dummy_mode.*dummy\.set\('dummy_mode'"):
        routes.check_settings("dummy", {"dummy_mode": "loose"})


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_semantics_needs_a_checker_with_the_profile(installed: None) -> None:
    con = sv.connect()
    con.put("t", pa.table({"i": [1, 2]}))
    t = con.table("t")
    # The checker in use is sverify's own, which has no profile "dummy".
    with pytest.raises(ValueError, match='no profile "dummy".*SVERIFY_CHECKER'):
        sv.verify(t.filter(t.i > 0), semantics="dummy")  # type: ignore[arg-type]


def _toy_lift(query, schemas, semantics):
    """A toy dialect that reads DuckDB's text, as an engine's package would read its own."""
    from sverify_duckdb.sql import lift_duckdb as lift

    return lift(query, schemas, "portable" if semantics == "toy" else semantics)


TOY = ProfilePlugin(engine="toy", profile=Profile(), sql=SQLFrontEnd("toy", _toy_lift))
NO_PROFILE = ProfilePlugin(engine="bare", sql=SQLFrontEnd("bare", _toy_lift))


@pytest.fixture
def sql_dialects(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    found = [
        *entry_points(group=profiles.GROUP),
        _EntryPoint("toy", TOY),
        _EntryPoint("bare", NO_PROFILE),
    ]
    monkeypatch.setattr(profiles, "entry_points", lambda group: found)
    profiles.plugins.cache_clear()
    yield
    profiles.plugins.cache_clear()


def test_duckdb_reads_sql_through_the_same_registry_entry() -> None:
    plugin, front = profiles.sql_front_end("duckdb")
    assert plugin.engine == "duckdb" and front.read == "duckdb"


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_a_dialect_from_outside_is_lifted_through_the_seam(sql_dialects: None) -> None:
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


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_an_unknown_dialect_names_the_installed_ones(sql_dialects: None) -> None:
    from sverify.profiles import sql_front_ends

    t = ibis.table({"a": "int64"}, name="t")
    # Spark's package reads its SQL too, where it is installed (#866).
    names = ", ".join(repr(n) for n in sorted(sql_front_ends()))
    assert {"bare", "duckdb", "toy"} <= set(sql_front_ends())
    with pytest.raises(ValueError, match=f"dialect must be {names}, not 'postgres'"):
        sv.sql("SELECT a FROM t", dialect="postgres", tables={"t": t})


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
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
        profiles,
        "plugins",
        lambda: {"dummy": ProfilePlugin("dummy", profile=Profile(checker=mine))},
    )
    assert _checker._checker_file() == mine
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "env-checker"))
    assert _checker._checker_file() == tmp_path / "env-checker"
    monkeypatch.delenv("SVERIFY_CHECKER")
    monkeypatch.setattr(
        profiles,
        "plugins",
        lambda: {
            "a": ProfilePlugin("a", profile=Profile(checker=mine)),
            "b": ProfilePlugin("b", profile=Profile(checker=tmp_path / "other")),
        },
    )
    with pytest.raises(ValueError, match="a, b each name a checker"):
        _checker._checker_file()


def test_snowflake_sql_without_a_profile_is_the_reference_translation() -> None:
    """Without an installed Snowflake profile, a plan verified under the
    reference exports to Snowflake as before: the reference's translation, no
    class claimed, nothing refused."""
    con = sv.connect()
    con.put("orders", pa.table({"id": [1, 2], "amount": [30, 5]}))
    report = sv.verify(
        con.table("orders").filter(_.amount > 10).group_by("id").aggregate(s=_.amount.sum())
    )
    assert "snowflake" not in routes.translations()
    assert report.internal_plan is not None
    assert report.to_sql("snowflake") == to_sql(
        written_plan(report.internal_plan),
        "snowflake",
        deterministic=report.deterministic,
        finite=True,
    )


def test_an_installed_record_replaces_the_built_in_one_whole(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """One engine has one record (#3396): a package's record for an engine
    sverify writes the SQL of (Snowflake) replaces the built-in one whole."""
    private = ProfilePlugin("snowflake", profile=Profile(checker=tmp_path / "substrait-check-sf"))
    builtins = list(entry_points(group=profiles.GROUP))
    found = [_EntryPoint("snowflake", private), *builtins]
    monkeypatch.setattr(profiles, "entry_points", lambda group: found)
    profiles.plugins.cache_clear()
    try:
        assert profiles.plugins()["snowflake"] is private
    finally:
        profiles.plugins.cache_clear()


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_an_engine_two_records_claim_is_refused_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two installed records of one engine register neither (ruling 403,
    amendment B): any use of the name raises, naming both, and the reference
    and the other engines work as before. So does an engine whose record did
    not load."""
    found = [
        *entry_points(group=profiles.GROUP),
        _EntryPoint("twin", ProfilePlugin("twin", title="One")),
        _EntryPoint("twin2", ProfilePlugin("twin", title="Two")),
        _EntryPoint("gone", ImportError("no module named gone_engine")),
    ]
    monkeypatch.setattr(profiles, "entry_points", lambda group: found)
    profiles.plugins.cache_clear()
    try:
        with pytest.warns(profiles.ProfilePluginWarning, match="both register the engine 'twin'"):
            profiles.plugins()
        assert "twin" not in profiles.plugins()
        for use in (
            lambda: profiles.find("twin"),
            lambda: profiles.sql_front_end("twin"),
            lambda: sv.verify(ibis.table({"a": "int64"}, name="t"), semantics="twin"),  # type: ignore[arg-type]
        ):
            with pytest.raises(ValueError, match="both register the engine 'twin'.*uninstall one"):
                use()
        with pytest.raises(UsageError, match="both register the engine 'twin'"):
            _sql.read_query(Path("q.sql"), "twin")  # sverify check --dialect twin
        with pytest.raises(ValueError, match="'gone'.*did not load: no module named gone_engine"):
            profiles.find("gone")
        assert profiles.find("duckdb") is not None
        sv.verify(ibis.table({"a": "int64"}, name="t"))
    finally:
        profiles.plugins.cache_clear()


def test_a_dialect_two_engines_read_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two installed engines that read one SQL dialect register neither
    front-end (#3605): reading it raises, naming both, whichever order the
    registry holds them in, and the other dialects read as before."""
    from sverify.errors import PluginConflictError

    def front(read: str) -> SQLFrontEnd:
        return SQLFrontEnd(read=read, lift=lambda query, schemas, semantics: None)

    found = [
        *entry_points(group=profiles.GROUP),
        _EntryPoint("one", ProfilePlugin("one", sql=front("twinql"))),
        _EntryPoint("two", ProfilePlugin("two", sql=front("twinql"))),
    ]
    monkeypatch.setattr(profiles, "entry_points", lambda group: found)
    profiles.plugins.cache_clear()
    try:
        with pytest.warns(profiles.ProfilePluginWarning, match="'one' and 'two' both read"):
            profiles.plugins()
        assert "twinql" not in profiles.sql_front_ends()
        with pytest.raises(PluginConflictError, match="'one' and 'two' both read.*'twinql'"):
            profiles.sql_front_end("twinql")
        assert PluginConflictError.code == "plugin_conflict"
        assert issubclass(PluginConflictError, ValueError)
        assert profiles.sql_front_end("duckdb")[0].engine == "duckdb"
    finally:
        profiles.plugins.cache_clear()


def test_the_state_store_is_the_engine_s(installed: None) -> None:
    """The engine a view runs on keeps its state: an instance of its plugin's
    runtime (`ProfilePlugin.runtime`, #1189). sverify has none of its own,
    and an engine without one runs no incremental view."""
    from sverify._state import store_for
    from sverify.profiles import Runtime
    from sverify_duckdb import DuckDBStore

    assert isinstance(store_for("dummy"), DummyRuntime)
    assert isinstance(store_for("duckdb"), DuckDBStore)
    with pytest.raises(TypeError):
        Runtime()  # type: ignore[abstract]
    with pytest.raises(ValueError, match=r"'snowflake' keeps no pipeline state .*'duckdb'"):
        store_for("snowflake")


def test_a_runtime_that_only_runs_plans_keeps_no_state() -> None:
    """A runtime that leaves the operations that group rows abstract (an
    engine that runs plans and keeps no pipeline state, as an out-of-tree
    one may) is refused by name, not with Python's `TypeError` (ruling 403,
    amendment C)."""
    from sverify._store import _keeps_state
    from sverify.profiles import Runtime

    class RunsOnly(Runtime):
        def merge(self, plan, schema, a, b, *, keep):
            raise NotImplementedError

    assert not _keeps_state(RunsOnly)
    assert not _keeps_state(None)
    assert _keeps_state(DummyRuntime)


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_an_engine_beside_a_sverify_of_another_build_says_which_to_align(engine):
    """A build from main carries the release's version, so only the plugin
    interface revision tells it from PyPI's sverify (#1585)."""
    import importlib
    import subprocess
    import sys

    pytest.importorskip(f"sverify_{engine}")
    code = f"from sverify import profiles; del profiles.PLUGIN_API\nimport sverify_{engine}\n"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert p.returncode != 0
    assert "ImportError" in p.stderr and "from the same release" in p.stderr
    assert "TypeError" not in p.stderr
    importlib.import_module(f"sverify_{engine}")  # the real pair still imports


#: PLUGIN_API and ProfilePlugin's fields; change both together.
PINNED = (
    14,
    (
        "engine",
        "title",
        "default",
        "profile",
        "dialect",
        "sql",
        "runtime",
        "functions",
        "window_functions",
        "refuses",
        "guards",
        "fired_check",
    ),
)

#: The fields of the records a plugin builds inside `ProfilePlugin`, and
#: `Runtime`'s class attributes and public methods (sorted), at `PINNED`'s
#: revision (#3596); change them with it.
PINNED_PARTS = {
    "Setting": ("name", "expected", "action", "affects", "options"),
    "SQLFrontEnd": ("read", "lift", "assumes", "types"),
    "Profile": (
        "checker",
        "versions",
        "settings",
        "translation",
        "guard_free_theorem",
        "floor_division",
        "context_fact",
        "context_refused",
        "refuse",
    ),
    "Runtime attributes": (
        "credentials",
        "fallbacks",
        "issue_free",
        "local",
        "modules",
        "read_route",
        "read_settings",
        "refuse_declared_types",
        "restore",
        "run",
        "run_tables",
        "session",
        "version",
    ),
    "Runtime methods": (
        "apply",
        "consolidated",
        "copy",
        "duplicate_key_rows",
        "duplicate_keys",
        "expanded",
        "has_negative",
        "ibis",
        "kept",
        "key_counts",
        "key_indices",
        "matching",
        "merge",
        "missing",
        "negated",
        "prune",
        "read",
        "reads",
        "retire",
        "row_count",
        "sink_writer",
        "split_matching",
        "weighted",
        "weights_in",
        "widen",
        "with_keys",
        "without_keys",
    ),
}


def test_plugin_api_is_bumped_with_the_plugin_fields():
    """Engine packages check `_meta.PLUGIN_API` (#1585). Changing
    `ProfilePlugin`'s fields, or those of the records inside it, or what a
    `Runtime` defines, means bumping it, and the pins below with it."""
    import dataclasses

    from sverify import _meta
    from sverify.profiles import Profile, ProfilePlugin, Runtime, Setting, SQLFrontEnd

    fields = tuple(f.name for f in dataclasses.fields(ProfilePlugin))
    assert (_meta.PLUGIN_API, fields) == PINNED
    parts = {
        c.__name__: tuple(f.name for f in dataclasses.fields(c))
        for c in (Setting, SQLFrontEnd, Profile)
    }
    parts["Runtime attributes"] = tuple(sorted(vars(Runtime)["__annotations__"]))
    parts["Runtime methods"] = tuple(
        sorted(n for n, v in vars(Runtime).items() if callable(v) and not n.startswith("_"))
    )
    assert parts == PINNED_PARTS


@pytest.mark.filterwarnings("ignore::sverify.profiles.ProfilePluginWarning")
def test_the_report_names_the_front_end_that_read_the_sql(sql_dialects: None) -> None:
    t = ibis.table({"a": "int64"}, name="t")
    toy = sv.verify(
        sv.sql("SELECT a AS b FROM t", dialect="toy", tables={"t": t}), on_inferred="off"
    )
    assert toy._sql_front_ends == ("test_profile_plugins (toy)",)
    assert "sql read by test_profile_plugins (toy)" in toy.notes
    duck = sv.verify(sv.sql("SELECT a AS b FROM t", tables={"t": t}), on_inferred="off")
    assert duck._sql_front_ends == ()


# An engine from outside that runs plans (#852): a runtime and the secrets
# its runs take. The toy runtime hands the plan to DuckDB and keeps what it
# was given.

_GIVEN: dict[str, Any] = {}


def _toy_runner(con, plan_json, session, *, keep, finite, tie_free, credentials=None, **_):
    from sverify.engines import run

    _GIVEN["credentials"] = credentials
    return run(con, plan_json, "duckdb", finite=finite, tie_free=tie_free)


class ToyRuntime(ArrowStore):
    run = staticmethod(_toy_runner)
    credentials = {"token": "toyrun-token"}


TOY_RUNNER = ProfilePlugin(engine="toyrun", runtime=ToyRuntime)


@pytest.fixture
def toy_runner(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    found = [*entry_points(group=profiles.GROUP), _EntryPoint("toyrun", TOY_RUNNER)]
    monkeypatch.setattr(profiles, "entry_points", lambda group: found)
    profiles.plugins.cache_clear()
    _GIVEN.clear()
    yield
    profiles.plugins.cache_clear()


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


@pytest.mark.parametrize(
    "first", ["sverify", "sverify.engine", "sverify.errors", "sverify.engines", "sverify_duckdb"]
)
def test_the_plugins_load_whichever_module_is_imported_first(first):
    """An engine package loads while sverify reads its plugins, so what it
    imports at module level must not need the registry (#3396): a cycle
    shows as a plugin that did not load."""
    import subprocess
    import sys

    pytest.importorskip("sverify_duckdb")
    code = (
        "import warnings; warnings.simplefilter('error')\n"
        f"import {first}\n"
        "from sverify import profiles\n"
        "print(sorted(profiles.plugins()))\n"
    )
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "duckdb" in p.stdout
