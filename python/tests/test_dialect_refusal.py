"""A dialect's own refusals (`Dialect.refuse_plan`) hold on every path that
writes SQL, checked by the writer on the plan it writes (#4606)."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify import _plugins
from sverify.engine import run_plan, writer_refusal
from sverify.engines.plan import to_sql
from sverify.nodes import Node
from sverify.sql import Dialect, Unsupported, dialect_of
from sverify.sql.core import to_sql as to_core_sql

T = ibis.table({"x": "int64"}, name="t")


def _plan() -> str:
    plan = sv.verify(T.select("x")).internal_plan
    assert plan is not None
    return plan


def _refusing(name: str, refuses=lambda plan: True):
    """A DuckDB-like dialect named `name` that refuses the plans `refuses` picks."""

    class Refusing(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def refuse_plan(self, plan: dict) -> None:
            if refuses(plan):
                raise ValueError("this writer refuses the plan")

    return Refusing(name)


def test_the_public_writer_refuses() -> None:
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        to_sql(_plan(), _refusing("acme"))


def test_a_node_without_a_report_refuses() -> None:
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        Node("t", T.select("x"), []).to_sql(_refusing("acme"))


def test_a_dialect_under_a_registered_engines_name_keeps_its_refusal() -> None:
    """The route check reads DuckDB's registered dialect; the writer reads
    the one passed."""
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        sv.verify(T.select("x")).to_sql(_refusing("duckdb"))


def test_the_optimized_plan_is_the_one_checked() -> None:
    """A dialect that refuses a plan without an aggregate takes the DISTINCT,
    and refuses the bare read the optimizer leaves where `x` is unique."""
    d = _refusing("duckdb", lambda plan: '"aggregate"' not in json.dumps(plan))
    report = sv.verify(T.distinct(), requires={"t": [sv.unique("x")]})
    assert "SELECT" in report.to_sql(d)
    with pytest.raises(Unsupported, match="this writer refuses the plan"):
        report.to_sql(d, optimize=True)


def test_a_refusal_without_a_message_still_refuses() -> None:
    class Silent(type(dialect_of("duckdb"))):  # type: ignore[misc]
        def refuse_plan(self, plan: dict) -> None:
            raise ValueError

    with pytest.raises(Unsupported, match="acme refuses the plan"):
        to_sql(_plan(), Silent("acme"))


_W = ibis.table(
    {"g": "int64", "s": "string", "p": "string", "d": "date", "x": "float64", "i": "int64"},
    name="t",
)


@pytest.mark.parametrize(
    "expr",
    [
        _W.select(m=_W.s.like(_W.p)),
        _W.group_by("g").aggregate(c=_W.d.collect()),
        _W.select(v=_W.x.var().over(ibis.window(order_by=_W.i, rows=(None, 0)))),
    ],
    ids=["like-a-column", "array-agg-of-dates", "var-over-a-growing-frame"],
)
def test_a_route_refuses_what_its_runner_cannot_translate(expr) -> None:
    """#4359, U41, U42, U44: Polars's route admitted these by their function
    names, and the run then refused them. The route asks the runner's own
    check (`Runner.refuse_plan`, a translation that runs nothing)."""
    pytest.importorskip("sverify_polars")
    route = sv.verify(expr, on_inferred="ignore").route("polars")
    assert route.refused, route.why


def test_two_settings_of_one_dialect_are_asked_apart() -> None:
    """#6022: what one instance accepts says nothing of another of its name."""
    from sverify.engine import writer_plan
    from sverify.ibis_substrait import to_substrait_json

    @dataclass(frozen=True)
    class Acme(Dialect):
        blocked: bool = False

        def refuse_plan(self, plan: dict) -> None:
            if self.blocked:
                raise ValueError("Acme is blocked")

    plan = to_substrait_json(T.select("x"))
    writer_plan(plan, Acme("acme"), stated=True)
    with pytest.raises(Unsupported, match="Acme is blocked"):
        writer_plan(plan, Acme("acme", blocked=True), stated=True)
    writer_plan(plan, Acme("acme"), stated=True)


def test_to_sql_keeps_one_text_per_plan_and_options(monkeypatch) -> None:
    """#4359: the memo's key holds every option, so two option sets are two
    entries, the same call again is the same entry, and the least recently
    used goes past `WRITTEN_LIMIT`."""
    from sverify.ibis_substrait import to_substrait_json
    from sverify.sql.core import _base

    monkeypatch.setattr(_base, "WRITTEN_LIMIT", 2)
    _base.forget_written()
    plan = to_substrait_json(T.select(y=T.x + 1))
    duckdb = dialect_of("duckdb")
    plain = _base.to_sql(plan, duckdb)
    _base.to_sql(plan, duckdb, guards=False)
    assert len(_base._WRITTEN) == 2  # noqa: SLF001
    assert _base.to_sql(plan, duckdb) == plain
    _base.to_sql(plan, duckdb, rows="multiset")
    # The key's options: (dialect, digest, deterministic, guards, unchecked, finite, rows).
    kept = [(k[3], k[6]) for k in _base._WRITTEN]  # noqa: SLF001
    assert kept == [(True, "sequence"), (True, "multiset")]


def test_to_sql_keeps_a_text_per_switch_and_checker(monkeypatch, tmp_path) -> None:
    """#4359: what the writer reads besides its arguments is in the memo's
    key: the `PRUNE_COLUMNS` switch and the checker's build."""
    from sverify.engine import checker_path
    from sverify.ibis_substrait import to_substrait_json
    from sverify.sql.core import _base

    if sys.platform == "win32":
        pytest.skip("the other checker is a /bin/sh script, which Windows cannot run")
    wide = ibis.table({"a": "int64", "unread": "int64"}, name="t")
    plan = to_substrait_json(wide.filter(wide.a > 0).select("a"))
    duckdb = dialect_of("duckdb")
    _base.forget_written()
    pruned = _base.to_sql(plan, duckdb)
    monkeypatch.setattr(_base, "PRUNE_COLUMNS", False)
    full = _base.to_sql(plan, duckdb)
    assert '"unread"' in full and '"unread"' not in pruned
    assert len(_base._WRITTEN) == 2  # noqa: SLF001
    other = tmp_path / "substrait-check"
    other.write_text(f'#!/bin/sh\nexec "{checker_path()}" "$@"\n')
    other.chmod(0o755)
    monkeypatch.setenv("SVERIFY_CHECKER", str(other))
    assert _base.to_sql(plan, duckdb) == full
    assert len(_base._WRITTEN) == 3  # noqa: SLF001


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_route_asks_about_the_plan_a_run_takes(engine: str) -> None:
    """#4359: a run takes the plan as the checker writes it (`written_plan`),
    each implicit cast stated. The engine refuses this one as given, so a route
    that asked about that form refused a plan the engine runs."""
    pytest.importorskip(f"sverify_{engine}")
    from sverify import _plugins
    from sverify.engine import writer_refusal, written_plan

    expr = _W.filter(_W.d - ibis.date("1970-01-05") > ibis.interval(days=1))
    report = sv.verify(expr, requires=[ibis._.i.between(0, 9)], on_inferred="ignore")
    assert report.internal_plan is not None
    plugin = _plugins.find(engine)
    assert writer_refusal(report.internal_plan, plugin) is not None
    assert writer_refusal(written_plan(report.internal_plan), plugin) is None
    route = report.route(engine)
    assert route.taken == "translated", route.why


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_route_takes_an_asof_join_with_a_tolerance(engine: str) -> None:
    """#4359: a tolerance is written only in a plan without runtime errors,
    which the report knows and the route's check does not: it asks as the most
    permissive report would, and the run decides."""
    pytest.importorskip(f"sverify_{engine}")
    left = ibis.table({"t": "int64", "x": "int64"}, name="l")
    right = ibis.table({"t": "int64", "y": "int64"}, name="r")
    joined = sv.asof_join(left, right, on="t", tolerance=5)
    bound = [ibis._.t.between(0, 100)]
    report = sv.verify(joined, requires={"l": bound, "r": bound}, on_inferred="ignore")
    route = report.route(engine)
    assert route.taken == "translated", route.why


def test_duckdb_refuses_a_decimal_38_38_text_by_its_writer() -> None:
    """#4359: DuckDB's own scan for a `DECIMAL(38, 38)` cast to text is gone;
    the writer's refusal (`decimal_to_str`) is the route's, with the same
    message, for a cast the result reads and one it does not."""
    from sverify.ibis_substrait import to_substrait_json

    t = ibis.table({"x": "int64", "d": "decimal(38,38)"}, name="t")
    duckdb = dialect_of("duckdb")
    for expr in (t.select(s=t.d.cast("string")), t.mutate(s=t.d.cast("string")).select("x")):
        with pytest.raises(ValueError, match=r"DECIMAL\(38, 38\) cast to VARCHAR"):
            duckdb.refuse_plan(json.loads(to_substrait_json(expr)))


def test_the_default_refusal_leaves_a_runs_options_to_the_run() -> None:
    """#4359: a plan written only without its checks is not refused by the
    default `Dialect.refuse_plan`, which every path that writes asks: a
    guard-free run writes it, and a checked one is refused as it is written."""
    from sverify.ibis_substrait import to_substrait_json
    from sverify_duckdb.dialect import DuckDBDialect

    class NoChecks(DuckDBDialect):
        def raise_(self, *_a, **_k) -> str:
            raise Unsupported("a check is not written here; run it without checks")

    plan = to_substrait_json(_W.select(y=_W.s.repeat(_W.i)))
    dialect = NoChecks("duckdb")
    with pytest.raises(Unsupported, match="a check is not written"):
        to_core_sql(plan, dialect)
    dialect.refuse_plan(json.loads(plan))
    assert to_core_sql(plan, dialect, guards=False)


def _asks_the_runner(monkeypatch: pytest.MonkeyPatch, refuse: Any, ran: list[str]) -> None:
    """DuckDB, whose dialect lets the plan through, with a runner that `refuse` is asked of
    and that notes each run in `ran`."""
    duckdb = _plugins.plugins()["duckdb"]
    own = duckdb.runner
    assert own is not None

    def run(*args: Any, **how: Any) -> Any:
        ran.append("run")
        return own.run(*args, **how)

    runner = replace(own, run=run, refuse_plan=refuse)
    found = {**_plugins.plugins(), "duckdb": replace(duckdb, runner=runner)}
    monkeypatch.setattr(_plugins, "plugins", lambda: found)


def _no_rows_of(kind: str) -> Any:
    """A hook that refuses a plan over a column of the Arrow type `kind`."""

    def refuse(plan: dict, tables: dict[str, pa.Table]) -> None:
        assert all(rows.num_rows == 0 for rows in tables.values())
        types = [str(f.type) for rows in tables.values() for f in rows.schema]
        if kind in types:
            raise ValueError(f"this runner reads no {kind}")

    return refuse


def test_a_runner_is_asked_after_its_dialect(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ruling 688, D-2: the route of an engine with a `Dialect` asks both, and the first
    refusal is the one shown."""
    ran: list[str] = []
    _asks_the_runner(monkeypatch, _no_rows_of("int64"), ran)
    report = sv.verify(T.select("x"))
    route = report.route("duckdb")
    assert route.refused and "this runner reads no int64" in route.why
    con = sv.connect("duckdb")
    con.put("t", pa.table({"x": [1]}))
    with pytest.raises(sv.errors.RouteError, match="this runner reads no int64"):
        report.run(con)
    assert ran == []
    monkeypatch.setattr(type(dialect_of("duckdb")), "refuse_plan", _raise("the dialect says no"))
    assert "the dialect says no" in sv.verify(T.select("x")).route("duckdb").why


def _raise(why: str) -> Any:
    def refuse(self: Any, plan: dict) -> None:
        raise ValueError(why)

    return refuse


_S = ibis.table({"x": "int64", "s": "binary"}, name="t")


def test_a_runner_sees_the_types_a_plan_does_not_give(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ruling 688, D-3: a plan doesn't give a binary column's type. The route asks with the schema
    the plan was verified for, and a run that had no route asks with its own tables."""
    ran: list[str] = []
    _asks_the_runner(monkeypatch, _no_rows_of("binary"), ran)
    step = _S.select("s", y=_S.x + 1)
    report = sv.verify(step, requires=[ibis._.x.between(0, 9)], on_inferred="ignore")
    assert report.internal_plan is not None
    assert writer_refusal(report.internal_plan, _plugins.find("duckdb")) is None
    assert "this runner reads no binary" in report.route("duckdb").why
    con = sv.connect("duckdb")
    con.put("t", pa.table({"x": [1], "s": [b"a"]}))
    with pytest.raises(sv.errors.UnsupportedError, match="this runner reads no binary"):
        run_plan(con, report.internal_plan, "duckdb")
    assert ran == []


def test_a_refused_refresh_leaves_sink_and_state_as_they_were(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Ruling 688, D-3: the runner is asked before the refresh writes anything."""
    deltalake = pytest.importorskip("deltalake")
    from sverify.io import DeltaSink, DeltaSource

    rows = pa.table({"x": [1, 2], "s": [b"a", b"b"]})
    deltalake.write_deltalake(str(tmp_path / "t"), rows)
    source = DeltaSource(str(tmp_path / "t"), name="t")

    @sv.transform()
    def kept(t):
        return t.filter(t.x > 0)

    def refresh() -> None:
        kept(source).write(DeltaSink(str(tmp_path / "out"))).refresh(engine="duckdb")

    refresh()
    deltalake.write_deltalake(str(tmp_path / "t"), rows, mode="append")

    def files() -> dict[str, bytes]:
        found = (p for p in tmp_path.rglob("*") if p.is_file())
        return {str(p.relative_to(tmp_path)): p.read_bytes() for p in found}

    before, ran = files(), []
    with monkeypatch.context() as m:
        _asks_the_runner(m, _no_rows_of("binary"), ran)
        with pytest.raises(sv.errors.RouteError, match="this runner reads no binary"):
            refresh()
    assert files() == before and ran == []
    refresh()
    assert deltalake.DeltaTable(str(tmp_path / "out")).to_pyarrow_table().num_rows == 4


def test_a_later_node_refused_at_its_run_resumes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Ruling 688, H-3: the route asks with the schema the plan was verified for. The table `u`
    then changes inside its map, so only the run of `second` sees it, when `first` is written."""
    deltalake = pytest.importorskip("deltalake")
    from sverify.io import DeltaSink, DeltaSource

    def write(nullable: bool) -> None:
        kind = pa.map_(pa.string(), pa.field("value", pa.int64(), nullable=nullable))
        rows = pa.table({"x": [1, 2], "m": pa.array([[("a", 1)], [("b", 2)]], kind)})
        deltalake.write_deltalake(
            str(tmp_path / "u"), rows, mode="overwrite", schema_mode="overwrite"
        )

    @sv.transform()
    def first(t):
        return t.filter(t.x > 0)

    @sv.transform()
    def second(f, u):
        return f.join(u, "x").select("x", "m")

    def job(at: str) -> Any:
        t, u = (DeltaSource(str(tmp_path / n), name=n) for n in "tu")
        stored = first(t).write(DeltaSink(str(tmp_path / at / "first")))
        return second(stored, u).write(DeltaSink(str(tmp_path / at / "second")))

    def rows(at: str, node: str) -> list[dict[str, Any]]:
        table = deltalake.DeltaTable(str(tmp_path / at / node)).to_pyarrow_table()
        return sorted(table.to_pylist(), key=lambda r: r["x"])

    def no_null_values(plan: dict, tables: dict[str, pa.Table]) -> None:
        kinds = [f.type for t in tables.values() for f in t.schema if pa.types.is_map(f.type)]
        if any(k.item_field.nullable for k in kinds):
            raise ValueError("this runner reads no map with NULLs")

    deltalake.write_deltalake(str(tmp_path / "t"), pa.table({"x": [1, 2]}))
    write(nullable=False)
    node, ran = job("one"), []
    write(nullable=True)
    with monkeypatch.context() as m:
        _asks_the_runner(m, no_null_values, ran)
        with pytest.raises(sv.errors.UnsupportedError, match="second: this runner") as refused:
            node.refresh(engine="duckdb")
    assert "Written before it in this refresh: first" in str(refused.value)
    assert [r["x"] for r in rows("one", "first")] == [1, 2]
    assert not (tmp_path / "one" / "second").exists()
    with monkeypatch.context() as m:
        _asks_the_runner(m, no_null_values, ran)
        with pytest.raises(sv.errors.UnsupportedError, match="second: this runner") as again:
            node.refresh(engine="duckdb")
    assert "Written before it" not in str(again.value)  # `first` had nothing new
    job("one").refresh(engine="duckdb")
    job("fresh").refresh(engine="duckdb")
    assert rows("one", "second") == rows("fresh", "second") != []
