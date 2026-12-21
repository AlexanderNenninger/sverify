"""An `ibis.param` that `verify` leaves unbound is any value of its type, read
from the context, and each run binds it (#354, ruling 434)."""

import datetime as dt
import re

import ibis
import ibis.expr.types as ir
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.errors import PreconditionError
from sverify.plan_json import Unsupported


def param(ty: str) -> ir.Scalar:
    """`ibis.param` of the type spelled `ty`."""
    return ibis.param(ibis.dtype(ty))


ROWS = pa.table({"id": pa.array([1, 2, 3], pa.int64()), "x": pa.array([1, 5, None], pa.int64())})


#: Values without NULL, for bounds that a NULL would break.
FULL = pa.table({"id": pa.array([1, 2, 3], pa.int64()), "x": pa.array([1, 5, 7], pa.int64())})


@pytest.fixture
def con():
    c = sv.connect()
    c.put("t", ROWS)
    c.put("u", FULL)
    return c


def rows(table: pa.Table) -> list[dict]:
    return sorted(table.to_pylist(), key=lambda r: r["id"])


# T1: proved with the parameter unbound, and a run binds it as verify would have.
@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("value", [None, -1, 2, 5])
def test_a_run_binds_what_verify_would_have_bound(con, engine, value):
    t = con.table("t")
    p = param("int64")
    expr = t.filter(t.x > p).select("id", "x")
    report = sv.verify(expr, requires={"t": [sv.unique("id")]}, ensures=[sv.unique("id")])
    assert report.verdict == sv.Verdict.PROVED, str(report)
    bound = sv.verify(expr, params={p: value}, requires={"t": [sv.unique("id")]})
    assert rows(report.run(con, engine, params={p: value})) == rows(bound.run(con, engine))


# T2: the parameter's type decides whether it may be NULL (N1).
def test_a_non_null_parameter_proves_not_null(con):
    t = con.table("t")
    for ty, verdict in [("int64", sv.Verdict.UNPROVED), ("!int64", sv.Verdict.PROVED)]:
        p = param(ty)
        report = sv.verify(t.select("id", y=p), ensures=[_.y.notnull()], counterexamples=0)
        assert report.verdict == verdict, (ty, str(report))
    with pytest.raises(ValueError, match=r"param1 \(!int64\) = None.*non-null"):
        report.run(con, params={p: None})


# T4: the refusals, each by name.
def test_a_run_needs_a_value_for_each_unbound_parameter_and_no_other(con):
    t = con.table("t")
    p, q, other = param("int64"), param("int64"), param("int64")
    report = sv.verify(t.filter(t.x > p).select("id"))
    with pytest.raises(ValueError, match=r"no value for param1 \(int64\)"):
        report.run(con)
    with pytest.raises(ValueError, match="verify bound it, or the plan does not read it"):
        report.run(con, params={p: 1, other: 2})
    with pytest.raises(TypeError, match="parameter's type int64"):
        report.run(con, params={p: "one"})
    with pytest.raises(TypeError, match="ibis.param expressions"):
        report.run(con, params={t.x: 1})
    # One `verify` bound is no parameter of the run's.
    both = sv.verify(t.filter((t.x > p) & (t.x < q)).select("id"), params={q: 9})
    with pytest.raises(ValueError, match="verify bound it"):
        both.run(con, params={p: 1, q: 2})
    assert rows(both.run(con, params={p: 1})) == [{"id": 2}]
    assert "param1 (int64) = 9" in str(both)
    assert "param2 (int64) (the last run bound 1)" in str(both)


def test_to_sql_and_transform_refuse_an_unbound_parameter(con):
    t = con.table("t")
    p = param("int64")
    with pytest.raises(ValueError, match=r"param1 \(int64\) unbound.*to_sql writes no parameters"):
        sv.verify(t.filter(t.x > p)).to_sql("duckdb")

    @sv.transform()
    def above(s):
        return s.filter(s.x > p)

    with pytest.raises(TypeError, match="does not bind parameters yet"):
        above(t)


@pytest.mark.parametrize("ty", ["time", "timestamp('UTC')", "binary", "array<int64>"])
def test_a_parameter_type_the_context_cannot_hold_is_refused(con, ty):
    t = con.table("t")
    with pytest.raises(Unsupported, match=re.escape(f"param({ty}) is not supported unbound")):
        sv.verify(t.select("id", v=param(ty)))


@pytest.mark.parametrize(
    ("ty", "value"),
    [
        ("int8", 3),
        ("float64", 1.5),
        ("decimal(10, 2)", 1.25),
        ("string", "a"),
        ("boolean", True),
        ("date", dt.date(2024, 1, 2)),
        ("timestamp", dt.datetime(2024, 1, 2, 3)),
    ],
)
def test_each_type_the_context_holds_runs(con, ty, value):
    t = con.table("t")
    p = param(ty)
    report = sv.verify(t.select("id", v=p))
    got = report.run(con, params={p: value}).column("v").to_pylist()
    want = ibis.literal(value, type=ty).op().value  # pyrefly: ignore[missing-attribute]
    assert got == [want] * 3


# T5: no engine fact gates a parameter, while `ibis.now()` stays refused on Polars.
def test_polars_runs_a_parameter_and_refuses_the_clock(con):
    t = con.table("u")
    p = param("!int64")
    report = sv.verify(
        t.select("id", y=t.x + p),
        requires={"u": [_.x >= 0, _.x <= 10]},
        semantics="polars",
        on_inferred="warn",
    )
    assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS), str(report)
    assert rows(report.run(con, "polars", params={p: 1}))[1] == {"id": 2, "y": 6}
    with pytest.raises(Unsupported, match="its own"):
        sv.verify(t.select("id", n=ibis.now()), semantics="polars")


# T6: a counterexample shows the parameter's value, from the context's one row.
def test_a_counterexample_shows_the_parameter():
    t = ibis.table({"id": "!int64", "x": "!int64"}, name="t")
    p = param("!int64")
    report = sv.verify(
        t.select("id", y=t.x - p),
        requires={"t": [_.x >= 0, _.x < 100]},
        ensures=[_.y >= 0],
        on_inferred="ignore",
    )
    (c,) = report.unproved
    assert c.counterexample is not None
    assert "param1 (!int64) = " in str(c.counterexample)
    assert "sverify_context(" not in str(c.counterexample)


# T7: an overflow bound lands on the parameter: the report names the fixes
# there are (C8), and under on_inferred="warn" a run checks it on the binding.
def test_an_inferred_bound_on_a_parameter_is_checked_on_the_binding(con):
    t = con.table("u")
    p = param("!int64")
    expr = t.select("id", y=t.x + p)
    requires = {"u": [_.x >= 0, _.x <= 10]}
    needs = sv.verify(expr, requires=requires)
    assert needs.verdict == sv.Verdict.UNPROVED
    (n,) = needs.needs
    assert (n.table, n.column) == ("sverify_context", "param1")
    assert "state requires={param1: [(_ < " in n.text
    assert "or bind it at verify (params=), or take on_inferred='warn'" in n.text
    assert "sverify_context" not in needs.suggested_requires
    warned = sv.verify(expr, requires=requires, on_inferred="warn")
    assert rows(warned.run(con, params={p: 5}))[0] == {"id": 1, "y": 6}
    with pytest.raises(PreconditionError, match=r"param1 \(!int64\) = 9223372036854775807"):
        warned.run(con, params={p: 2**63 - 1})


# T3: a condition keyed by the parameter proves what needs it (C1), the
# report lists it (C5), and a run checks it on the binding.
def test_a_condition_keyed_by_the_parameter_is_assumed_and_checked(con):
    t = con.table("u")
    p = param("!int64")
    expr = t.select("id", y=t.x * 0 + p)
    assert sv.verify(expr, ensures=[_.y > 0]).verdict == sv.Verdict.UNPROVED
    report = sv.verify(expr, requires={"u": [_.x.notnull()], p: [_ > 0]}, ensures=[_.y > 0])
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert report.requires["sverify_context"] == ["param1 > 0"]
    assert "sverify_context: param1 > 0" in str(report)
    assert {r["y"] for r in report.run(con, params={p: 3}).to_pylist()} == {3}
    broken = re.escape("param1 (!int64) = -1 breaks param1 > 0")
    with pytest.raises(PreconditionError, match=broken):
        report.run(con, params={p: -1})


def test_suggested_requires_passed_back_to_verify_is_accepted(con):
    """A condition keyed by a parameter is the context's, which a contract cannot
    name: `suggested_requires` leaves it out, so it goes back to `verify` (X40)."""
    t = con.table("u")
    p = param("!int64")
    expr = t.select("id", y=t.x * 0 + p)
    ensures = [_.y > 0]
    report = sv.verify(expr, requires={"u": [_.x.notnull()], p: [_ > 0]}, ensures=ensures)
    assert "sverify_context" not in report.suggested_requires
    again = sv.verify(expr, requires=report.suggested_requires, ensures=ensures)
    assert again.verdict == sv.Verdict.UNPROVED  # the parameter's own condition is not suggested


# C1: a condition may read the other parameters; each run checks it.
def test_a_condition_across_parameters_is_checked_on_the_binding(con):
    t = con.table("u")
    lo, hi = param("!int64"), param("!int64")
    d = hi - lo  # pyrefly: ignore[unsupported-operation]
    expr = t.filter((t.x >= lo) & (t.x <= hi)).select("id", d=d)
    report = sv.verify(
        expr, requires={lo: [_ >= 0, lo <= hi], hi: [_ >= 0, _ <= 100]}, ensures=[_.d <= 100]
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert report.requires["sverify_context"] == [
        "param1 >= 0",
        "param1 <= param2",
        "param2 >= 0",
        "param2 <= 100",
    ]
    assert rows(report.run(con, params={lo: 2, hi: 6})) == [{"id": 2, "d": 4}]
    with pytest.raises(PreconditionError, match=re.escape("breaks param1 <= param2")):
        report.run(con, params={lo: 6, hi: 2})


# T4: the refusals of C1, C3 and C7, each by name.
@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda t, p, q: {p: ["param1 > 0"]}, "under param1 (int64) is a SQL string"),
        (lambda t, p, q: {p: [sv.unique("id")]}, "unique(id) under param1 (int64) is not"),
        (lambda t, p, q: {p: [sv.max_rows(1)]}, "under param1 (int64) is not supported"),
        (lambda t, p, q: {p: [t.x > p]}, "a condition under param1 (int64) reads a table"),
        (lambda t, p, q: {q: [_ > 0]}, "a key is an ibis.param(int64) the plan does not read"),
        (lambda t, p, q: {p: [_ > q]}, "reads an ibis.param(int64) the plan does not read"),
        (
            lambda t, p, q: {"u": [_.x > p]},
            "a condition in the requires of 'u' reads the unbound parameter param1 (int64)",
        ),
        (lambda t, p, q: [_.x > p], "a condition in requires reads the unbound parameter"),
    ],
)
def test_a_parameter_condition_is_refused_by_name(con, make, message):
    t = con.table("u")
    p, q = param("int64"), param("int64")
    with pytest.raises(ValueError, match=re.escape(message)):
        sv.verify(t.select("id", y=t.x + p), requires=make(t, p, q))


def test_a_postcondition_on_a_parameter_and_a_bound_key_are_refused(con):
    t = con.table("u")
    p = param("int64")
    expr = t.select("id", y=t.x + p)
    with pytest.raises(ValueError, match=re.escape("a postcondition reads the unbound parameter")):
        sv.verify(expr, ensures=[_.y > p])
    with pytest.raises(ValueError, match=re.escape("is bound at verify (params=)")):
        sv.verify(expr, params={p: 1}, requires={p: [_ > 0]})


# #4502 Z8: two runs on one connection, each binding its own parameter, read
# their own values. Each run waits inside its binding for the other: without a
# lock on the connection's binding, the second run's row replaces the first's
# before the first reads it.
def test_concurrent_runs_on_one_connection_read_their_own_parameters(con, monkeypatch):
    import contextlib
    import threading

    from sverify import report as report_module

    t = con.table("t")
    p = param("int64")
    report = sv.verify(t.filter(t.x > p).select("id"), requires={"t": [sv.unique("id")]})
    meet = threading.Barrier(2)
    real = report_module.Report._run_rows

    def waits(self, *args, **kwargs):
        # Broken when the other run waits for this one's binding to end.
        with contextlib.suppress(threading.BrokenBarrierError):
            meet.wait(timeout=0.5)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(report_module.Report, "_run_rows", waits)
    got: dict[int, list[int]] = {}

    def run(value: int) -> None:
        got[value] = sorted(report.run(con, params={p: value}).column("id").to_pylist())

    threads = [threading.Thread(target=run, args=(v,)) for v in (0, 4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert got == {0: [1, 2], 4: [2]}
