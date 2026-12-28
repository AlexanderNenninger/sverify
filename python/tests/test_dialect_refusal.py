"""A dialect's own refusals (`Dialect.refuse_plan`) hold on every path that
writes SQL, checked by the writer on the plan it writes (#4606)."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass

import ibis
import pytest

import sverify as sv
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

    if engine == "polars":
        expr = _W.select(y=_W.i + 1)
    else:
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
