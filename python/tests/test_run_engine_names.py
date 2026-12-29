"""`Report.run` makes the same checks however its engine is named (#6016, #6017): by its name in
any case, by the connection's default, or by a session of the caller's.

Ten thousand times 0.1 add up to 1000.0, correctly rounded, so the group doesn't pass `> 1000`.
DuckDB and Spark add them up to a little more, and a run without the margin check returned it."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import _plugins
from sverify.errors import PostconditionError, PreconditionError
from sverify.testing import assert_contract

SCHEMA = pa.schema([("g", pa.int64()), ("x", pa.float64())])
HAVING = "SELECT g, SUM(x) AS s FROM t GROUP BY g HAVING SUM(x) > 1000"
#: 20 rows in two groups, of which a LIMIT without an order takes 15: an open choice.
TOP = "SELECT g, SUM(x) AS s FROM (SELECT * FROM t LIMIT 15) AS u GROUP BY g HAVING SUM(x) > 3"
IN_RANGE = {"t": [_.x.between(0, 1000)]}
FORMS = ("default", "name", "upper", "title", "session")


class Session:
    """A session of the caller's that counts as false, as an empty container does."""

    def __bool__(self) -> bool:
        return False


def table(xs: list[float]) -> pa.Table:
    return pa.table({"g": [i % 2 if len(xs) == 20 else 1 for i in range(len(xs))], "x": xs}, SCHEMA)


def named(engine: str, form: str, monkeypatch: Any, seen: list[Any]) -> tuple[Any, Any]:
    """A connection, and `engine` as `form` names it. Each run appends the session it got to
    `seen`. Spark's own session is the one it recognises; another engine's runner gets one."""
    if engine == "spark":
        from spark_session import needs_jvm

        needs_jvm()
    plugin = _plugins.find(engine)
    assert plugin is not None and plugin.runner is not None
    runner = plugin.runner
    inner = runner.run

    def run(con: Any, plan: str, session: Any, **kw: Any) -> Any:
        seen.append(session)
        return inner(con, plan, None if isinstance(session, Session) else session, **kw)

    monkeypatch.setitem(vars(runner), "run", run)
    if engine != "spark":
        monkeypatch.setitem(vars(runner), "session", lambda obj: isinstance(obj, Session))
    con = sv.connect("duckdb" if engine == "spark" else engine)
    if form == "session":
        if engine != "spark":
            return con, Session()
        from spark_session import session

        return con, session()
    if form == "default" and engine == "spark":
        pytest.skip("a connection's own engine is a local one")
    names = {"default": None, "name": engine, "upper": engine.upper(), "title": engine.title()}
    return con, names[form]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("form", FORMS)
def test_the_margin_check_runs_however_the_engine_is_named(engine, form, monkeypatch):
    seen: list[Any] = []
    con, on = named(engine, form, monkeypatch, seen)
    report = sv.verify(HAVING, tables={"t": SCHEMA}, requires=IN_RANGE)
    assert report.verdict == "proved" and len(report._margin_checks) == 1
    con.put("t", table([600.0, 600.0]))
    assert report.run(con, on).to_pylist() == [{"g": 1, "s": 1200.0}]
    for near in ([500.0, 500.0], [0.1] * 10_000):
        con.put("t", table(near))
        with pytest.raises(PreconditionError, match=r"1 group\(s\) have s within its bound"):
            report.run(con, on)
    # Every plan of the runs, the checks' included, reached the session that was given.
    assert seen and all(s is (on if form == "session" else None) for s in seen)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("form", FORMS)
def test_the_check_and_the_run_share_their_input_however_named(engine, form, monkeypatch):
    """Over a LIMIT, the check and the run read one table, or the rows keep Lean's order; a
    run that finds no check gives neither (`_share_margins`, `_run_rows`)."""
    con, on = named(engine, form, monkeypatch, [])
    report = sv.verify(TOP, tables={"t": SCHEMA}, requires=IN_RANGE)
    assert report._margin_choices(engine) == "a LIMIT"
    shared: list[Any] = []
    real = report._check_margins

    def spy(con: Any, on: Any, target: str, deterministic: bool, share: Any) -> int:
        shared.append(share)
        return real(con, on, target, deterministic, share)

    monkeypatch.setattr(report, "_check_margins", spy)
    con.put("t", table([1.0] * 20))
    report.run(con, on)
    assert len(shared) == 1 and shared[0] is not None


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("form", FORMS)
def test_the_output_is_checked_on_the_engine_that_was_given(engine, form, monkeypatch):
    """#6017: a postcondition left to the output ran on the engine's own session."""
    seen: list[Any] = []
    con, on = named(engine, form, monkeypatch, seen)

    @sv.transform(ensures=[sv.unique("g")], on_unproved="check")
    def ids(t):
        return t.select(t.g)

    report = ids(sv.io.StaticSource(table([1.0]), name="t")).report
    con.put("t", table([1.0]))
    assert report.run(con, on).to_pylist() == [{"g": 1}]
    con.put("t", table([1.0, 2.0]))
    with pytest.raises(PostconditionError, match=r"1 output row\(s\) violate unique"):
        report.run(con, on)
    assert seen and all(s is (on if form == "session" else None) for s in seen)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_refresh_runs_on_a_session_that_counts_as_false(engine, monkeypatch):
    """#6017: the view ran on the connection's own engine instead."""
    seen: list[Any] = []
    _con, on = named(engine, "session", monkeypatch, seen)
    source = sv.io.StaticSource(table([1.0, 2.0]), name="t")

    @sv.transform()
    def ids(t):
        return t.select(t.g, t.x)

    node = ids(source)
    node.refresh(engine=on)
    source.apply(sv.io.Changes(inserts=table([3.0])))
    node.refresh(engine=on)
    assert sorted(node.to_arrow()["x"].to_pylist()) == [1.0, 2.0, 3.0]
    assert seen and all(s is on for s in seen)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_views_checks_run_on_a_session_that_counts_as_false(engine, monkeypatch):
    """`check_engine`: the checks ran on the engine of the refresh instead."""
    seen: list[Any] = []
    _con, on = named(engine, "session", monkeypatch, seen)

    @sv.transform(ensures=[sv.unique("x")], on_unproved="check", check_engine=on)
    def ids(t):
        return t.select(t.x)

    ids(sv.io.StaticSource(table([1.0, 2.0]), name="t")).refresh(engine=engine)
    assert any(s is on for s in seen)


@pytest.mark.parametrize("order", [("duckdb", "polars"), ("polars", "duckdb")], ids="-".join)
@pytest.mark.parametrize("condition", ["row precondition", "postcondition"])
def test_the_checks_follow_a_node_to_another_engine(order, condition, monkeypatch):
    """Each refresh of one node checks its data on the engine it was given."""
    seen: dict[str, list[Any]] = {e: [] for e in order}
    for engine in order:
        named(engine, "name", monkeypatch, seen[engine])
    source = sv.io.StaticSource(table([1.0]), name="t")
    checks: dict[str, Any] = (
        {"requires": {"t": [_.x < 10]}}
        if condition == "row precondition"
        else {"ensures": [sv.unique("x")], "on_unproved": "check"}
    )

    @sv.transform(**checks)
    def ids(t):
        return t.select(t.g, t.x)

    node = ids(source)
    for i, engine in enumerate((*order, *order)):
        for plans in seen.values():
            plans.clear()
        if i:
            source.apply(sv.io.Changes(inserts=table([1.0 + i])))
        node.refresh(engine=engine)
        assert [e for e, plans in seen.items() if plans] == [engine]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_contract_is_tested_on_a_session_that_counts_as_false(engine, monkeypatch):
    seen: list[Any] = []
    _con, on = named(engine, "session", monkeypatch, seen)

    @sv.transform()
    def ids(t):
        return t.select(t.g)

    node = ids(sv.io.StaticSource(table([1.0]), name="t"))
    assert_contract(node, {"t": table([1.0])}, engine=on)
    assert seen and all(s is on for s in seen)


def test_a_margin_check_is_not_looked_up_by_another_name():
    """A name that no engine has finds no check, so it is an error and not an answer."""
    report = sv.verify(HAVING, tables={"t": SCHEMA}, requires=IN_RANGE)
    assert len(report._margins_on("duckdb")) == 1
    for name in ("DUCKDB", "duck", str(Session()), ""):
        with pytest.raises(ValueError, match="no engine is named"):
            report._margins_on(name)
