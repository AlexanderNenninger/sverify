"""Engine settings against the profile's (#444, beside D14's version check):
a routed run reads the settings it will run under and refuses, or warns,
where they differ from those the profile's facts were probed under."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator
from dataclasses import replace

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import _engine_settings, _plugins, routes
from sverify.errors import EngineSettingsError, EngineSettingsWarning, PluginConflictError
from sverify_duckdb import database


@pytest.fixture
def con() -> sv.engine.Connection:
    c = sv.connect()
    c.put("t", pa.table({"k": [2, None, 1], "i": [3, 4, 5]}))
    return c


@pytest.fixture
def duckdb_global() -> Iterator:
    """`SET GLOBAL` on another cursor of the process's database, reset after."""
    other = database.cursor()
    changed: list[str] = []

    def set_global(name: str, value: str) -> None:
        other.execute(f"SET GLOBAL {name} = {value}").fetchall()
        changed.append(name)

    yield set_global
    for name in changed:
        other.execute(f"RESET GLOBAL {name}").fetchall()


@pytest.fixture
def affinity() -> Iterator:
    """Polars's engine affinity, restored after."""
    import polars as pl

    before = os.environ.get("POLARS_ENGINE_AFFINITY")
    yield pl.Config.set_engine_affinity
    if before is None:
        os.environ.pop("POLARS_ENGINE_AFFINITY", None)
    else:
        os.environ["POLARS_ENGINE_AFFINITY"] = before


def test_the_defaults_are_the_profiles() -> None:
    for engine in ("duckdb", "polars"):
        assert _engine_settings.differences(engine) == [], engine
        assert routes.check_settings(engine) == []


@pytest.mark.parametrize(
    ("name", "value", "named"),
    [
        ("integer_division", "true", "integer_division is True"),
        ("error_on_division_by_zero", "false", "error_on_division_by_zero is False"),
        ("ieee_floating_point_ops", "false", "ieee_floating_point_ops is False"),
        ("default_collation", "'nocase'", "default_collation is 'nocase'"),
        (
            "scalar_subquery_error_on_multiple_rows",
            "false",
            "scalar_subquery_error_on_multiple_rows is False",
        ),
        ("enable_optimizer", "false", "enable_optimizer is False"),
        ("disabled_optimizers", "'filter_pushdown'", "disabled_optimizers is 'filter_pushdown'"),
    ],
)
def test_a_duckdb_setting_a_choice_depends_on_refuses(
    con, duckdb_global, name: str, value: str, named: str
) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i // 2), requires={"t": [_.i.between(-100, 100)]})
    duckdb_global(name, value)
    [setting] = [s for s in _engine_settings.settings_of("duckdb") if s.name == name]
    why = "which this plan relies on" if setting.options else "sverify refuses every run"
    with pytest.raises(EngineSettingsError, match=f"{named}.*{why}"):
        report.run(con, "duckdb", route="auto")
    # #655: the message says how to restore it.
    with pytest.raises(EngineSettingsError, match=f"restore it with `SET GLOBAL {name} = "):
        report.run(con, "duckdb")


@pytest.mark.parametrize(
    ("name", "value", "named"),
    [
        ("default_null_order", "'nulls_first'", "default_null_order is 'NULLS_FIRST'"),
        ("default_order", "'desc'", "default_order is 'DESC'"),
        ("integer_division", "true", "integer_division is True"),
    ],
)
def test_a_setting_the_plan_does_not_rely_on_warns(
    con, duckdb_global, name: str, value: str, named: str
) -> None:
    """#655: a sort states its NULLS LAST, and the written SQL spells it out,
    so the session's default null order changes nothing the plan relies on."""
    t = con.table("t")
    report = sv.verify(
        t.order_by(t.i).select("k", j=t.i + 1), requires={"t": [_.i.between(-100, 100)]}
    )
    duckdb_global(name, value)
    with pytest.warns(EngineSettingsWarning, match=f"{named}.*this plan does not rely on it"):
        report.run(con, "duckdb")
    assert report.routes["duckdb"].taken == "translated"


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_a_power_is_refused_without_ieee_operations(duckdb_global, semantics: str) -> None:
    """With `ieee_floating_point_ops` off DuckDB raises on a zero to a negative power, where a
    proof says that the plan doesn't raise (#5171). No option of `pow` names the setting, so
    every run is refused while it is off."""
    con = sv.connect()
    con.put("t", pa.table({"x": [0.0], "y": [-1.0], "i": [0]}))
    report = sv.verify(
        "SELECT i, pow(x, y) AS q FROM t",
        tables={"t": {"x": "DOUBLE NOT NULL", "y": "DOUBLE NOT NULL", "i": "BIGINT NOT NULL"}},
        ensures=["i IS NOT NULL"],
        semantics=semantics,
        on_inferred="warn",
    )
    if semantics == "duckdb":
        assert report.run(con, "duckdb").to_pylist() == [{"i": 0, "q": float("inf")}]
    duckdb_global("ieee_floating_point_ops", "false")
    with pytest.raises(
        EngineSettingsError, match="restore it with `SET GLOBAL ieee_floating_point_ops = "
    ):
        report.run(con, "duckdb")


def test_a_session_set_on_another_cursor_is_not_seen(con) -> None:
    """sverify runs on a cursor of its own: a session-scoped `SET` on
    another cursor leaves it at the profile's settings. (Some settings,
    such as `default_null_order`, are global in DuckDB 2.0, and a plain
    `SET` reaches every cursor; the check sees those.)"""
    other = database.cursor()
    other.execute("SET integer_division = true").fetchall()
    try:
        t = con.table("t")
        report = sv.verify(t.select("k"))
        report.run(con, "duckdb", route="auto")
        assert report.routes["duckdb"].taken == "translated"
    finally:
        other.execute("RESET integer_division").fetchall()


def test_a_global_only_setting_is_seen_from_any_cursor(con) -> None:
    other = database.cursor()
    other.execute("SET default_null_order = 'nulls_first'").fetchall()
    try:
        t = con.table("t")
        with pytest.warns(EngineSettingsWarning, match="default_null_order"):
            sv.verify(t.select("k")).run(con, "duckdb", route="auto")
    finally:
        other.execute("RESET GLOBAL default_null_order").fetchall()


def _settings_warnings(report: sv.Report) -> tuple[str, ...]:
    """The route's warnings but the engine-version one: DuckDB 2.0.1 is installed and not yet a
    probed version (#2045), which these tests are not about."""
    return tuple(w for w in report.routes["duckdb"].warnings if "is not a version" not in w)


def test_the_time_zone_is_not_checked(con, duckdb_global) -> None:
    """No choice depends on the session's zone: the written SQL never reads
    it (duckdb-time-zones)."""
    t = con.table("t")
    report = sv.verify(t.select("k"))
    duckdb_global("TimeZone", "'America/New_York'")
    report.run(con, "duckdb", route="auto")
    assert _settings_warnings(report) == ()


def test_the_calendar_is_not_checked_and_insertion_order_warns(con, duckdb_global) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k"))
    duckdb_global("Calendar", "'japanese'")
    report.run(con, "duckdb", route="auto")
    assert _settings_warnings(report) == ()
    duckdb_global("preserve_insertion_order", "false")
    with pytest.warns(EngineSettingsWarning, match="preserve_insertion_order is False"):
        report.run(con, "duckdb", route="auto")


@pytest.mark.parametrize("value", ["in-memory", "gpu"])
def test_polars_refuses_an_engine_other_than_streaming(con, monkeypatch, value: str) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k"))
    monkeypatch.setenv("POLARS_ENGINE_AFFINITY", value)
    with pytest.raises(EngineSettingsError, match=f"engine_affinity is '{value}'"):
        report.run(con, "polars", route="auto")


def test_polars_streaming_variables_are_not_refused(con, monkeypatch) -> None:
    """Streaming is the engine sverify runs (#605)."""
    t = con.table("t")
    report = sv.verify(t.select("k"))
    monkeypatch.setenv("POLARS_FORCE_STREAMING", "1")
    monkeypatch.setenv("POLARS_AUTO_STREAMING", "1")
    report.run(con, "polars", route="auto")
    assert report.routes["polars"].taken == "translated"


def test_a_setting_nothing_relies_on_warns(state_engine) -> None:
    extra = _engine_settings.Setting("threads", (4,), "warn", affects="nothing sverify relies on")
    state_engine("duckdb", settings=(extra,))
    with pytest.warns(EngineSettingsWarning, match="threads is 8"):
        assert routes.check_settings("duckdb", {"threads": 8})
    assert routes.check_settings("duckdb", {"threads": 4}) == []


def test_polars_engine_affinity(con, affinity) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i + 1), requires={"t": [_.i.between(-100, 100)]})
    affinity("streaming")
    report.run(con, "polars", route="auto")
    affinity("in-memory")
    with pytest.raises(
        EngineSettingsError,
        match="engine_affinity is .in-memory.*engines/polars/facts that name engine_affinity",
    ):
        report.run(con, "polars", route="auto")
    # DuckDB does not read Polars's settings.
    report.run(con, "duckdb", route="auto")


@pytest.fixture
def reads(monkeypatch) -> Callable[..., None]:
    """DuckDB with another reader of its settings, as an engine from outside may bring. The
    registry is read-only, and a second installed record of the engine a conflict."""

    def install(read_settings) -> None:
        duckdb = _plugins.plugins()["duckdb"]
        assert duckdb.runner is not None
        runner = replace(duckdb.runner, read_settings=read_settings)
        changed = replace(duckdb, runner=runner)
        looked_up = _plugins.plugins
        found = {**looked_up(), "duckdb": changed}
        monkeypatch.setattr(_plugins, "plugins", lambda: found)

    return install


def test_a_setting_nobody_read_refuses(reads, duckdb_global) -> None:
    """Ruling 687, the review's case: the reader answers nothing, and under `nocase` both
    rows came back for a proved plan that keeps one."""
    con = sv.connect("duckdb")
    con.put("t", pa.table({"s": ["a", "A"]}))
    t = con.table("t")
    report = sv.verify(t.filter(t.s == "a"))
    duckdb_global("default_collation", "'nocase'")
    reads(lambda names, session: {})
    with pytest.raises(
        EngineSettingsError,
        match="reported no value for the setting default_collation.*install a release of",
    ):
        report.run(con, "duckdb")


@pytest.mark.parametrize(
    ("name", "refuses"),
    [
        ("default_collation", True),
        ("preserve_insertion_order", False),  # a setting that only warns
        ("default_null_order", False),  # the plan states its NULLS LAST
    ],
)
def test_one_setting_left_out(con, reads, name: str, refuses: bool) -> None:
    runner = _plugins.plugins()["duckdb"].runner
    assert runner is not None and (read := runner.read_settings) is not None
    reads(lambda names, session: read([n for n in names if n != name], session))
    t = con.table("t")
    report = sv.verify(t.order_by(t.i).select("k"))
    said = f"reported no value for the setting {name}"
    if refuses:
        with pytest.raises(EngineSettingsError, match=said):
            report.run(con, "duckdb")
    else:
        with pytest.warns(EngineSettingsWarning, match=said):
            assert report.run(con, "duckdb").num_rows == 3


def test_a_runner_that_reads_no_settings_is_refused(con, reads) -> None:
    reads(None)
    t = con.table("t")
    with pytest.raises(PluginConflictError, match="'duckdb'.*has no `Runner.read_settings`"):
        sv.verify(t.select("k")).run(con, "duckdb")


def test_values_are_compared_normalised() -> None:
    assert (
        _engine_settings.differences(
            "duckdb",
            {
                "default_null_order": "NULLS_LAST",
                "default_order": "ASCENDING",
                "integer_division": "false",
                "error_on_division_by_zero": True,
                "ieee_floating_point_ops": "True",
                "default_collation": "",
                "scalar_subquery_error_on_multiple_rows": "true",
                "enable_optimizer": True,
                "disabled_optimizers": "",
                "preserve_insertion_order": True,
            },
        )
        == []
    )


def test_a_run_records_the_settings_it_read(con, duckdb_global) -> None:
    """#1130: the route records every setting the profile assumes, as read
    from the session the run uses, and the report JSON carries them."""
    from sverify import report_json

    t = con.table("t")
    report = sv.verify(
        t.order_by(t.i).select("k", j=t.i + 1), requires={"t": [_.i.between(-100, 100)]}
    )
    report.run(con, "duckdb")
    read = dict(report.routes["duckdb"].settings)
    assert set(read) == {s.name for s in _engine_settings.settings_of("duckdb")}
    assert read["integer_division"] is False
    duckdb_global("default_order", "'desc'")
    with pytest.warns(EngineSettingsWarning):
        report.run(con, "duckdb")
    route = report.routes["duckdb"]
    assert dict(route.settings)["default_order"] == "DESC"
    d = report_json.route_json(route)
    assert d["settings"]["default_order"] == "DESC"
    assert report_json.route(d) == route


@needs_repo
def test_every_setting_is_named_by_its_engines_evidence() -> None:
    """A `Setting` does not list its facts (#3402): a fact names the settings
    it was probed under, in its `settings` field or its text, and a replay
    ledger the settings it replays. Each setting of an engine whose facts are
    in the repository is named by one of them."""
    checked = 0
    for engine, plugin in _plugins.plugins().items():
        folder = ROOT / "engines" / engine
        if plugin.profile is None or not (folder / "facts").is_dir():
            continue
        evidence = " ".join(
            p.read_text(encoding="utf-8")
            for d in ("facts", "replay")
            for p in sorted(folder.glob(f"{d}/*.json"))
        )
        for s in _engine_settings.settings_of(engine):
            assert re.search(rf"(?<![\w.]){re.escape(s.name)}(?![\w.])", evidence), (
                f"no fact or replay ledger of {engine} names {s.name}"
            )
            checked += 1
    assert checked >= 19


def test_a_setting_in_the_old_positional_form_raises() -> None:
    """Before #3402 the fourth argument was the facts; such a call raises
    instead of reading the facts as `affects`."""
    with pytest.raises(TypeError):
        _plugins.Setting("x", ("y",), "refuse", ("x-fact",), "what it changes")  # pyrefly: ignore[bad-argument-count]
    s = _plugins.Setting("x", ("y",), "refuse", affects="what it changes", options=("o",))
    assert (s.affects, s.options) == ("what it changes", ("o",))


def test_a_plan_in_input_order_refuses_without_insertion_order(duckdb_global) -> None:
    """#4359, U64: with `preserve_insertion_order` off, a parallel insert numbers
    the copied rows in any order, so a plan that follows its input's row
    order is refused; an unordered plan still runs."""
    import ibis

    from sverify.errors import UnsupportedError
    from sverify.ibis_substrait import to_substrait_json
    from sverify_duckdb import engine as duckdb_engine

    t = ibis.table({"x": "int64"}, name="t")
    ordered = to_substrait_json(t.select(r=ibis.ntile(2).over(order_by=t.x)))
    plain = to_substrait_json(t.select(r=t.x + 1))
    data = {"t": pa.table({"x": [3, 1, 2]})}
    assert duckdb_engine.run(ordered, data).num_rows == 3
    duckdb_global("preserve_insertion_order", "false")
    with pytest.raises(UnsupportedError, match="preserve_insertion_order"):
        duckdb_engine.run(ordered, data)
    assert duckdb_engine.run(plain, data).column(0).to_pylist() == [4, 2, 3]
