"""Aggregation: `GROUP BY` with `COUNT`, `SUM`, `MIN`, `MAX`, `AVG`.

* Lean's semantics (`aggregateEval`) agrees with DuckDB on random tables,
  including NULLs, empty tables (a global aggregate still gives one row),
  `DISTINCT` and `FILTER (WHERE …)` measures, and `HAVING`.
* Polars and DuckDB, which run the plan Lean writes, give Lean's rows, with
  doubles added in Lean's list order, so the same bits.
* Integer `SUM` may overflow, so it comes with a warning; the engines
  running the plan raise instead.
* The grouping columns are a key of the result, and contracts see through
  `COUNT`, `MIN`/`MAX` and the sign of a `SUM`.
"""

import itertools
import json
import math
import re
from fractions import Fraction

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify import routes
from sverify._lean_eval import LeanRaised, inline_tables, lean_assumed, lean_values
from sverify.contracts import decode_double
from sverify.engine import connect, run_plan, substrait_json, written_plan
from sverify.engines import ENGINES
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import arrow_rows
from sverify.testing import canonical, duckdb_sql
from sverify_dev.examples import orders
from sverify_polars import engine as polars_engine

T = ibis.schema({"a": "int64", "b": "int64", "s": "string"})
F = ibis.schema({"k": "int64", "x": "float64"})

small = st.one_of(st.none(), st.integers(-2, 3))
t_rows = st.lists(st.tuples(small, small, st.sampled_from(["x", "y", "é", None])), max_size=7)
doubles = st.one_of(
    st.none(),
    st.sampled_from([0.5, 1.0, 2.25, -3.0, math.inf, -math.inf, math.nan]),
)
f_rows = st.lists(st.tuples(st.one_of(st.none(), st.integers(0, 2)), doubles), max_size=7)

EXACT = [
    "SELECT a, COUNT(*), SUM(b), MIN(b), MAX(b) FROM t GROUP BY a",
    "SELECT COUNT(*), COUNT(b), SUM(b), MIN(a), MAX(s) FROM t",
    "SELECT a, COUNT(DISTINCT b), SUM(DISTINCT b) FROM t GROUP BY a",
    "SELECT a, SUM(b) FILTER (WHERE b > 0), COUNT(*) FILTER (WHERE s = 'x') FROM t GROUP BY a",
    "SELECT a, COUNT(*) AS n FROM t GROUP BY a HAVING COUNT(*) > 1",
    "SELECT a + b, COUNT(*) FROM t GROUP BY a + b",
    "SELECT s, a, MIN(b) FROM t GROUP BY s, a",
    "SELECT s, MIN(s), MAX(s), COUNT(DISTINCT a) FROM t GROUP BY s",
    "SELECT a, MAX(b > 0), MIN(b > 0) FROM t GROUP BY a",
    "SELECT DISTINCT a + 1 FROM t",
]


def duckdb_rows_of(sql: str, schema: ibis.Schema, rows: list) -> list[tuple]:
    """DuckDB running `sql`, the oracle for the lifted plan."""
    con = connect()
    con.create("t", schema, rows)
    out = duckdb_sql(con, sql)
    return list(zip(*(c.to_pylist() for c in out.columns), strict=True))


def run(sql: str, schema: ibis.Schema, rows: list) -> tuple[list[tuple], list[tuple]]:
    expected = duckdb_rows_of(sql, schema, rows)
    con = connect()
    con.create("t", schema, rows)
    plan = inline_tables(json.loads(substrait_json(con, sql, semantics="duckdb")), {"t": rows})
    return lean_values(json.dumps(plan)), expected


@pytest.mark.parametrize("sql", EXACT)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=t_rows)
def test_aggregates_match_duckdb(sql, t):
    got, expected = run(sql, T, t)
    assert canonical(got) == canonical(expected)


def engine_rows(sql: str, schema: ibis.Schema, rows: list, *engines: str) -> dict[str, list[tuple]]:
    con = connect()
    con.create("t", schema, rows)
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    return {
        e: [tuple(r.values()) for r in run_plan(con, plan, e).to_pylist()]
        for e in engines or ("polars", "duckdb")
    }


@pytest.mark.parametrize("sql", EXACT)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=t_rows)
def test_engines_match_duckdb(sql, t):
    out = engine_rows(sql, T, t)
    assert canonical(out["polars"]) == canonical(out["duckdb"])
    assert canonical(out["polars"]) == canonical(duckdb_rows_of(sql, T, t))


def test_engines_raise_where_sum_wraps():
    rows = [(1, 2**62, "x"), (1, 2**62, "y")]
    sql = "SELECT a, SUM(b) FROM t GROUP BY a"
    with pytest.raises(polars_engine.IntegerOverflow):
        engine_rows(sql, T, rows)
    con = connect()
    con.create("t", T, rows)
    with pytest.raises(duckdb.Error, match="overflow in SUM"):
        run_plan(con, written_plan(substrait_json(con, sql, semantics="duckdb")), "duckdb")


def close(x: object, y: object) -> bool:
    """Lean prints doubles with six decimals."""
    if isinstance(x, float) and isinstance(y, float):
        if math.isnan(x) or math.isnan(y):
            return math.isnan(x) and math.isnan(y)
        return x == y or math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-6)
    return x == y


FLOATS = [
    "SELECT k, SUM(x), AVG(x), COUNT(x) FROM t GROUP BY k",
    "SELECT x, COUNT(*) FROM t GROUP BY x",
    "SELECT k, AVG(k) FROM t GROUP BY k",
    "SELECT AVG(x), SUM(x) FROM t",
]


@pytest.mark.parametrize("sql", FLOATS)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=f_rows)
def test_double_aggregates_match_duckdb(sql, t):
    got, expected = run(sql, F, t)
    # Lean prints tiny doubles (±0.0) as their codes.
    floats = {i for row in expected for i, v in enumerate(row) if isinstance(v, float)}
    got = [
        tuple(
            decode_double(v) if i in floats and isinstance(v, int) else v for i, v in enumerate(row)
        )
        for row in got
    ]
    # Group keys are exact: sort both by them (rendered), then compare loosely.
    got, expected = sorted(got, key=repr), sorted(expected, key=repr)
    assert len(got) == len(expected)
    for g, e in zip(got, expected, strict=True):
        assert all(close(x, y) for x, y in zip(g, e, strict=True)), (g, e)


@pytest.mark.parametrize("sql", FLOATS)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=f_rows)
def test_engines_add_doubles_in_lean_order(sql, t):
    """Both engines add in Lean's list order, so they agree bit for bit; with
    DuckDB running the SQL, whose order is its own, only approximately. A double sum
    of `+inf` and `-inf` is NaN on all three, as DuckDB computes it (#341)."""
    out = engine_rows(sql, F, t)
    assert canonical(out["polars"]) == canonical(out["duckdb"])  # bit for bit
    expected = sorted(duckdb_rows_of(sql, F, t), key=repr)
    got = sorted(out["polars"], key=repr)
    if both_infinities(sql, t):  # NaN on DuckDB itself, and so on both engines
        assert any(isinstance(v, float) and math.isnan(v) for r in expected for v in r), expected
    assert len(got) == len(expected)
    for g, e in zip(got, expected, strict=True):
        assert all(close(x, y) for x, y in zip(g, e, strict=True)), (g, e)


def both_infinities(sql: str, rows: list) -> bool:
    """Does a `SUM(x)` or `AVG(x)` of `sql` see `+inf` and `-inf` in one group?"""
    if "SUM(x)" not in sql and "AVG(x)" not in sql:
        return False
    groups: dict = {}
    for k, x in rows:
        groups.setdefault(k if "GROUP BY k" in sql else None, set()).add(x)
    return any(math.inf in g and -math.inf in g for g in groups.values())


EXTREMES = "SELECT k, MIN(x), MAX(x), COUNT(x) FROM t GROUP BY k"


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=f_rows)
def test_min_and_max_of_doubles_match_duckdb(t):
    # DuckDB orders doubles as the model does, -∞ < … < +∞ < NaN (#371).
    got, expected = run(EXTREMES, F, t)
    lean = engine_rows(EXTREMES, F, t, "duckdb")["duckdb"]
    assert canonical(lean) == canonical(expected)
    floats = {1, 2}
    got = [
        tuple(
            decode_double(v) if i in floats and isinstance(v, int) else v for i, v in enumerate(r)
        )
        for r in got
    ]
    got, expected = sorted(got, key=repr), sorted(expected, key=repr)
    for g, e in zip(got, expected, strict=True):
        assert all(close(x, y) for x, y in zip(g, e, strict=True)), (g, e)


def test_avg_of_doubles_rounds_past_the_values():
    # IEEE's mean of three 0.1 is 0.10000000000000002, above every value, so
    # the reference claims no bound on an `AVG` of doubles (#85 bounds it).
    rows = [(1, 0.1), (1, 0.1), (1, 0.1)]
    sql = "SELECT k, AVG(x) FROM t GROUP BY k"
    mean = (0.1 + 0.1 + 0.1) / 3
    assert mean > 0.1
    assert engine_rows(sql, F, rows) == {"polars": [(1, mean)], "duckdb": [(1, mean)]}


def test_min_and_max_of_doubles_run_on_polars():
    # #697: NaN is the greatest double on both engines. Of two zeros either is
    # the result (ruling 301): Polars's sign is the platform's
    # (polars-min-max-zero), so `canonical` compares them as one.
    rows = [(1, 0.5), (1, math.nan), (2, -0.0), (2, 0.0), (3, None), (4, math.nan)]
    got = engine_rows(EXTREMES, F, rows)
    assert canonical(got["polars"]) == canonical(got["duckdb"])


samples = ibis.table({"host": "!string", "cpu": "!float64"}, name="samples")


def test_min_and_max_of_doubles_are_proved():
    # #371: `MIN` and `MAX` of doubles are among the values.
    report = sv.verify(
        samples.group_by("host").aggregate(lo=samples.cpu.min(), hi=samples.cpu.max()),
        requires={"samples": [_.cpu >= 0, _.cpu <= 100]},
        ensures=[_.hi <= 100, _.lo >= 0, _.lo <= _.hi, _.hi.notnull()],
    )
    assert report.verdict == sv.Verdict.PROVED, report.details()


def test_rollup_contract_is_proved():
    # #372: a per-minute rollup's contract, from the issue.
    s = ibis.table({"host": "!string", "ts": "!timestamp(6)", "cpu": "!int32"}, name="s")
    m = s.mutate(minute=s.ts.truncate("m"))
    g = m.group_by(["host", "minute"]).aggregate(
        n=m.count(), avg=m.cpu.mean(), lo=m.cpu.min(), mx=m.cpu.max()
    )
    report = sv.verify(
        g,
        requires={"s": [_.cpu >= 0, _.cpu <= 1000]},
        ensures=[_.mx.notnull(), _.mx <= 1000, _.lo <= _.mx, _.avg.notnull()],
        on_inferred="ignore",  # the truncated ts's bound
    )
    assert report.verdict == sv.Verdict.PROVED, report.details()
    assert str(report.facts["mx"]) == "an integer in [0, 1000]"
    # The reference rounds the exact mean once (D25), so it stays within the
    # inputs' bound (#1160). Its relation to the group's own max is not tracked.
    report = sv.verify(
        g, requires={"s": [_.cpu >= 0, _.cpu <= 1000]}, ensures=[_.mx >= _.avg, _.avg <= 1000]
    )
    assert [c.proved for c in report.ensures] == [False, True]


def test_avg_of_doubles_is_bounded_by_its_inputs():
    # The exact mean rounded once (D25, #1160) lies within the inputs' bound;
    # the relation to the group's own max is not tracked.
    g = samples.group_by("host").aggregate(avg=samples.cpu.mean(), hi=samples.cpu.max())
    report = sv.verify(
        g,
        requires={"samples": [_.cpu >= 0, _.cpu <= 100]},
        ensures=[_.avg.notnull(), _.avg <= 100, _.avg <= _.hi],
    )
    assert [c.proved for c in report.ensures] == [True, True, False]


def test_decimal_avg_is_bounded_by_its_inputs():
    # #237: a decimal `AVG` is its exact `SUM` by its `COUNT`, rounded.
    t = ibis.table({"k": "!int64", "q": "!decimal(12, 2)"}, name="lineitem")
    g = t.group_by("k").aggregate(avg_q=t.q.mean())
    report = sv.verify(
        g, requires={"lineitem": [_.q >= 1, _.q <= 50]}, ensures=[_.avg_q >= 1, _.avg_q <= 50]
    )
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS, report.details()


def test_decimal_avg_over_a_window_is_bounded_by_its_inputs():
    # #2015: over a window too, a decimal `AVG` is its frame's `SUM` by its
    # `COUNT`, so it stays within its inputs (NULL for a frame without values).
    t = ibis.table({"k": "!int64", "q": "!decimal(12, 2)"}, name="lineitem")
    w = t.mutate(avg_q=t.q.mean().over(ibis.window(group_by="k")))
    report = sv.verify(
        w,
        requires={"lineitem": [_.q >= 1, _.q <= 50]},
        ensures=[_.avg_q.isnull() | ((_.avg_q >= 1) & (_.avg_q <= 50))],
    )
    assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS), report.details()


def test_a_sum_minus_its_window_average_fits():
    # #2015 (TPC-DS Q89's shape): monthly sums of bounded prices over at most
    # 10^12 rows, and each one's difference from their average per store,
    # which divides by that average.
    t = ibis.table({"item": "int64", "store": "int64", "price": "decimal(7, 2)"}, name="sales")
    monthly = t.group_by(["item", "store"]).aggregate(total=t.price.sum())
    m = monthly.mutate(avg=monthly.total.mean().over(ibis.window(group_by="store")))
    q = m.filter(ibis.ifelse(m.avg != 0, (m.total - m.avg).abs() / m.avg, None) > ibis.literal(0.1))
    report = sv.verify(q, requires={"sales": [_.price.between(0.01, 300), sv.max_rows(10**12)]})
    assert not report.errors, report.details()


def test_avg_of_a_nullable_column_may_be_null():
    t = ibis.table({"k": "!int64", "x": "float64"}, name="readings")
    g = t.group_by("k").aggregate(avg=t.x.mean(), hi=t.x.max())
    # A group may have only NULLs.
    report = sv.verify(g, ensures=[_.avg.notnull(), _.hi.notnull()])
    assert [c.proved for c in report.ensures] == [False, False]


def test_integer_sum_overflow_is_assumed_and_checked_on_the_data():
    # Lean's sum is exact, so an integer SUM may leave 64 bits, and the
    # reference raises there. Nothing bounds a group's rows yet (#219), so
    # `verify` assumes each sum fits, as it assumes inferred bounds, and the
    # job checks it on the data while it runs.
    report = sv.verify(orders.aggregate(total=orders.amount.sum()))
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS
    assert [str(i) for i in report.assumed] == ["SUM overflow: sum(amount)"]
    assert "assumes: SUM of amount fits 64 bits in every group" in report.details()
    # Without inference it is an error like any other.
    strict = sv.verify(orders.aggregate(total=orders.amount.sum()), on_inferred="off")
    assert [str(i) for i in strict.errors] == ["SUM overflow: sum(amount)"]
    assert strict.verdict == sv.Verdict.UNPROVED and not strict.assumed
    assert "checks it while it runs" in strict.details()


def test_a_sum_of_a_flag_fits_by_the_row_bound():
    # A group has fewer than 2^63 rows, as `COUNT(*)` is a BIGINT (the size
    # hypothesis, `Rel.sumRows`): a SUM of values in [0, 1] or [-1, 1] fits
    # 64 bits with no row cap (#437).
    jobs = ibis.table({"workflow": "!string", "conclusion": "!string"}, name="jobs")
    flag = (jobs.conclusion == "success").ifelse(1, 0)
    t = jobs.group_by("workflow").aggregate(passed=flag.sum())
    for report in (sv.verify(t), sv.verify(t, on_inferred="off")):
        assert report.verdict == sv.Verdict.PROVED, report.details()
        assert not report.issues and not report.assumed
        assert not any(h.startswith("SUM of") for h in report._hints)
    sign = (jobs.conclusion == "success").ifelse(1, -1)
    report = sv.verify(jobs.group_by("workflow").aggregate(net=sign.sum()), on_inferred="off")
    assert report.verdict == sv.Verdict.PROVED and not report.issues, report.details()
    # Values in [0, 2] still need a row cap: 2 · (2^63 - 1) leaves 64 bits.
    double = (jobs.conclusion == "success").ifelse(2, 0)
    t = jobs.group_by("workflow").aggregate(points=double.sum())
    assert [i.kind for i in sv.verify(t).assumed] == ["SUM overflow"]
    report = sv.verify(t, on_inferred="off")
    assert [i.kind for i in report.errors] == ["SUM overflow"]
    assert any(
        "it is in [0, 2]. The job checks the sum as it runs; " in h
        and "any group of up to 4,611,686,018,427,387,903 rows fits 64 bits" in h
        for h in report._hints
    ), report._hints


def test_an_assumed_sum_names_its_column():
    # The assumed line names the column the SUM adds up, as its hint does
    # (#480): here the base column behind a projection over a join.
    customers = ibis.table({"customer_id": "!int64", "city": "!string"}, name="customers")
    sales = ibis.table({"customer_id": "!int64", "amount_cents": "!int64"}, name="sales")
    joined = sales.left_join(customers, sales.customer_id == customers.customer_id)
    g = (
        joined.select(city=customers.city, amount_cents=sales.amount_cents)
        .group_by("city")
        .aggregate(revenue_cents=_.amount_cents.sum())
    )
    report = sv.verify(g, requires={"sales": [_.amount_cents >= 0]})
    assumed = "SUM of `amount_cents` fits 64 bits in every group"
    assert any(
        h.startswith(
            "SUM of `amount_cents`: the job checks the sum as it runs. To prove it, bound it"
        )
        for h in report._hints
    )
    assert "assumes: SUM of amount_cents fits 64 bits in every group" in report.details()
    assert assumed in report._repr_markdown_()
    assert "$" not in report.details() + report._repr_markdown_()
    # A SUM of an expression names it in the user's terms (#655).
    t = ibis.table({"k": "!int64", "b": "int64"}, name="t")
    report = sv.verify(t.group_by("k").aggregate(s=(t.b * 2).sum()))
    assert [(i.expr, i.column) for i in report.assumed] == [("($1 * 2)", None)]
    assert "assumes: SUM of b * 2 fits" in report.details()


def test_a_bounded_sum_over_bounded_rows_is_proved_outright():
    # A FETCH bounds the rows, `requires` the values: the sum fits 64 bits,
    # with nothing to assume.
    first = orders.limit(1000)
    bounded = {"orders": [_.amount >= -1_000_000, _.amount <= 1_000_000]}
    report = sv.verify(
        first.aggregate(total=first.amount.sum()), requires=bounded, on_inferred="off"
    )
    assert report.verdict == sv.Verdict.PROVED, report.details()
    assert not report.assumed
    # Without the bound on the values, or on the rows, it may overflow.
    report = sv.verify(first.aggregate(total=first.amount.sum()), on_inferred="off")
    assert [i.kind for i in report.errors] == ["SUM overflow"]
    report = sv.verify(
        orders.aggregate(total=orders.amount.sum()), requires=bounded, on_inferred="off"
    )
    assert [i.kind for i in report.errors] == ["SUM overflow"]


by_customer = orders.group_by("customer").aggregate(
    n=orders.count(), total=orders.amount.sum(), top=orders.amount.max()
)


def test_aggregate_postconditions_are_proved():
    report = sv.verify(
        by_customer,
        requires={"orders": [_.amount >= 0]},
        ensures=[
            # Every group has a row (#229).
            _.n >= 1,
            _.n.notnull(),
            _.total.isnull() | (_.total >= 0),
            _.top.isnull() | (_.top >= 0),
            sv.unique("customer"),
        ],
    )
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS, report.details()
    # Nothing bounds a group's rows (#219): the SUM is assumed to fit.
    assert [i.kind for i in report.assumed] == ["SUM overflow"]
    assert str(report.facts["n"]) == "an integer ≥ 1"
    # `amount >= 0` rules out NULL, so each group has a maximum (#372).
    assert str(report.facts["top"]) == "an integer ≥ 0"


def test_sum_has_no_upper_bound():
    report = sv.verify(
        by_customer,
        requires={"orders": [_.amount <= 10]},
        ensures=[_.top.isnull() | (_.top <= 10), _.total.isnull() | (_.total <= 10)],
    )
    assert [c.proved for c in report.ensures] == [True, False]


def test_a_global_aggregate_has_one_row():
    report = sv.verify(orders.aggregate(n=orders.count()), ensures=[sv.unique()])
    assert report.verdict == sv.Verdict.PROVED, report.details()


def test_errors_in_measures_are_reported():
    expr = orders.group_by("customer").aggregate(q=(100 // orders.amount).sum())
    report = sv.verify(expr, on_inferred="off")
    assert any(i.kind == "division by zero" for i in report.errors)
    guarded = (
        orders.filter(orders.amount != 0)
        .group_by("customer")
        .aggregate(q=(100 // orders.amount).max())
    )
    assert not sv.verify(guarded).errors


B = ibis.table({"a": "int64", "b": "int64"}, name="t")
i64 = st.integers(-(2**63), 2**63 - 1)


def bit_fold(op, vs: list) -> int | None:
    """`AggFn.bit`: the operation over the non-NULL values, NULL without one."""
    vs = [v for v in vs if v is not None]
    if not vs:
        return None
    acc = -1 if op == "and" else 0
    for v in vs:
        acc = acc & v if op == "and" else acc | v if op == "or" else acc ^ v
    return acc


@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=st.lists(st.tuples(small, st.one_of(st.none(), i64)), max_size=7))
def test_bit_aggregates_match_every_engine(t):
    """`AggFn.bit` (#53): the 64-bit operation folded over the non-NULL values."""
    expr = B.group_by("a").aggregate(
        x=B.b.bit_and(), o=B.b.bit_or(), r=B.b.bit_xor(), p=B.b.bit_xor(where=B.b > 0)
    )
    groups: dict = {}
    for a, b in t:
        groups.setdefault(a, []).append(b)
    expected = sorted(
        (
            (a, bit_fold("and", vs), bit_fold("or", vs), bit_fold("xor", vs),
             bit_fold("xor", [v for v in vs if v is not None and v > 0]))
            for a, vs in groups.items()
        ),
        key=repr,
    )  # fmt: skip
    plan = to_substrait_json(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": t})))
    assert sorted(lean, key=repr) == expected
    con = connect()
    con.create("t", B.schema(), t)
    written = written_plan(plan)
    for engine in ENGINES:
        got = [tuple(r.values()) for r in run_plan(con, written, engine).to_pylist()]
        assert sorted(got, key=repr) == expected, engine


# #54: variance and standard deviation with each engine's own algorithm,
# compared approximately (#85 will bound the error).
V = ibis.table({"k": "int64", "x": "float64", "i": "int64"}, name="t")
finite = st.one_of(
    st.none(),
    st.sampled_from([0.0, 0.1, -2.5, 1e150, -1e-300, math.nan]),
    st.floats(-1e6, 1e6, allow_nan=False),
)
v_rows = st.lists(
    st.tuples(st.integers(0, 2), finite, st.one_of(st.none(), st.integers(-(10**6), 10**6))),
    max_size=8,
)


def var_expr():
    return V.group_by("k").aggregate(
        vs=V.x.var(), vp=V.x.var(how="pop"), ss=V.x.std(), sp=V.x.std(how="pop"), vi=V.i.var()
    )


def decoded(rows: list[tuple]) -> list[tuple]:
    """Lean writes doubles as codes; NaN as text so it equals itself."""
    out = []
    for r in rows:
        vals = [r[0], *(None if v is None else decode_double(v) if isinstance(v, int) else v
                        for v in r[1:])]  # fmt: skip
        out.append(tuple("nan" if isinstance(v, float) and v != v else v for v in vals))
    return sorted(out, key=repr)


def near(x: object, y: object) -> bool:
    """Equal up to the algorithm's rounding (and Lean's six printed decimals)."""
    if isinstance(x, float) and isinstance(y, float):
        return math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-6)
    return x == y


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(rows=v_rows)
def test_variance_agrees_across_engines(rows):
    con = connect()
    con.create("t", V.schema(), rows)
    plan = to_substrait_json(var_expr())
    lean = decoded(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))))
    written = written_plan(plan)
    for engine in ENGINES:
        got = decoded(arrow_rows(run_plan(con, written, engine)))
        assert len(got) == len(lean), engine
        for g, e in zip(got, lean, strict=True):
            assert all(near(x, y) for x, y in zip(g, e, strict=True)), (engine, g, e)
            # Only the sign is claimed exactly: never negative.
            assert all(not isinstance(x, float) or x != x or x >= 0 for x in g[1:]), g


def test_variance_meaning():
    """A sample of one value is NULL; a population of one is 0."""
    con = connect()
    rows = [(1, 1.5, 1), (1, 2.25, 2), (1, -3.0, 3), (2, 7.0, 4), (2, None, None)]
    con.create("t", V.schema(), rows)
    mean = (1.5 + 2.25 - 3.0) / 3
    ss = sum((x - mean) * (x - mean) for x in (1.5, 2.25, -3.0))
    expected = [
        (1, ss / 2, ss / 3, math.sqrt(ss / 2), math.sqrt(ss / 3), 1.0),
        (2, None, 0.0, None, 0.0, None),
    ]
    written = written_plan(to_substrait_json(var_expr()))
    for engine in ENGINES:
        got = decoded(arrow_rows(run_plan(con, written, engine)))
        for g, e in zip(got, expected, strict=True):
            assert all(near(x, y) for x, y in zip(g, e, strict=True)), (engine, g, e)
    report = sv.verify(var_expr())
    assert all(
        str(report.facts[c]) == "a double ≥ 0.0 or NULL" for c in ("vs", "vp", "ss", "sp")
    ), report.facts


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_variance_of_an_infinity_raises(engine):
    """`inf - mean` would be NaN, which no operation creates (#257)."""
    con = connect()
    con.create("t", V.schema(), [(1, math.inf, 1), (1, 2.0, 2)])
    with pytest.raises(Exception, match="(?i)domain|NaN"):
        run_plan(con, written_plan(to_substrait_json(var_expr())), engine)
    report = sv.verify(var_expr())
    assert "domain error" in [i.kind for i in report.issues]
    bounded = sv.verify(var_expr(), requires={"t": [_.x < 1e300, _.x > -1e300]})
    assert "domain error" not in [i.kind for i in bounded.issues]


#: #3802's groups (ruling 417): a finite partial sum that overflows beside an
#: infinity, its mirror, both infinities and a NaN among finite values.
PARTIAL_OVERFLOWS = [
    [1.7e308, 1.7e308, -math.inf],
    [-1.7e308, -1.7e308, math.inf],
    [1.7e308, 1.7e308, math.inf],
    [1.7e308, -math.inf, math.inf],
    [1.7e308, 1.7e308, math.nan],
]


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("xs", PARTIAL_OVERFLOWS, ids=str)
@pytest.mark.parametrize("fn", ["sum", "mean", "window"])
def test_a_sum_is_the_reference_s_or_raises_in_every_order(target, engine, xs, fn):
    """In every order of its values, a double `SUM`, `AVG` or window `SUM`
    gives the reference's value or raises: a NaN or an infinity the values do
    not explain is a partial sum that overflowed (`Shim.sum_unexplained`,
    ruling 417), which raises "overflow to infinity" (#3802)."""
    t = ibis.table({"i": "int64", "x": "float64"}, name="t")
    expr = (
        t.aggregate(v=getattr(t.x, fn)())
        if fn != "window"
        else t.select(v=t.x.sum().over(ibis.window()))
    )
    plan = to_substrait_json(expr)
    written = written_plan(plan)
    for order in itertools.permutations(xs):
        rows = list(enumerate(order))
        try:
            data = json.dumps(inline_tables(json.loads(plan), {"t": rows}))
            want = {repr(v) for (v,) in lean_values(data)}
        except Exception:  # noqa: BLE001 - the reference raises: so must the engine
            want = None
        con = connect()
        con.create("t", t.schema(), rows)
        try:
            got = {repr(v) for v in run_plan(con, written, target).column("v").to_pylist()}
        except Exception as e:  # noqa: BLE001 - an engine's raise, by its message
            assert re.search("(?i)overflow|infinit|domain|NaN", str(e)), (order, e)
            continue
        assert got == want, (order, got, want)


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("zero", [0.0, -0.0], ids=["+0", "-0"])
def test_a_sum_beside_either_zero_overflows(target, engine, zero):
    """#4441 W10: a `SUM` of finite values that overflows raises on every engine
    beside `-0.0` as beside `0.0`, and the reference reports it for both."""
    t = ibis.table({"x": "float64"}, name="t")
    rows = [(1.7e308,), (1.7e308,), (zero,)]
    plan = to_substrait_json(t.aggregate(v=t.x.sum()))
    assert lean_assumed(json.dumps(inline_tables(json.loads(plan), {"t": rows}))) is not None
    con = connect()
    con.create("t", t.schema(), rows)
    with pytest.raises(Exception, match="overflows? to infinity"):
        run_plan(con, written_plan(plan), target).column("v").to_pylist()


# #55: FIRST and LAST in a given order, NULLs skipped; ties in list order.
P = ibis.table({"k": "int64", "x": "string", "o": "int64"}, name="t")


def first_last(rows: list, last: bool, desc: bool) -> dict:
    """Python's reference: per group, the first (or last) non-NULL `x` after a
    stable sort by `o` (NULLs last, as Ibis orders)."""
    out: dict = {}
    for k in {r[0] for r in rows}:
        grp = [r for r in rows if r[0] == k and r[1] is not None]
        nulls = [r for r in grp if r[2] is None]
        vals = sorted((r for r in grp if r[2] is not None), key=lambda r: r[2], reverse=desc)
        # `sorted` is stable, but reverse=True keeps ties in order too.
        ordered = vals + nulls
        out[k] = (ordered[-1] if last else ordered[0])[1] if ordered else None
    return out


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 2),
            st.one_of(st.none(), st.sampled_from(["a", "b", "c"])),
            st.one_of(st.none(), st.integers(0, 3)),
        ),
        max_size=8,
    )
)
def test_first_and_last_follow_their_order(rows):
    expr = P.group_by("k").aggregate(
        f=P.x.first(order_by=P.o), l=P.x.last(order_by=P.o), d=P.x.first(order_by=ibis.desc(P.o))
    )
    plan = to_substrait_json(expr)
    expected = sorted(
        (k, first_last(rows, False, False)[k], first_last(rows, True, False)[k],
         first_last(rows, False, True)[k])
        for k in {r[0] for r in rows}
    )  # fmt: skip
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))))
    assert lean == expected
    con = connect()
    con.create("t", P.schema(), rows)
    got = sorted(tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist())
    assert got == expected


def test_first_and_last_are_determined_by_a_key():
    """Ties make the choice the engine's, unless the group and order columns
    contain a key (`Rel.windowsTotal`); DuckDB and Polars give the same pick."""
    expr = P.group_by("k").aggregate(f=P.x.first(order_by=P.o))
    assert not sv.verify(expr).deterministic
    assert sv.verify(expr, requires={"t": [sv.unique("k", "o")]}).deterministic
    con = connect()
    con.create("t", P.schema(), [(1, "a", 2), (1, None, 0), (1, "b", 1)])
    written = written_plan(to_substrait_json(expr))
    for engine in ("duckdb", "polars"):  # NULLs skipped (`AggFn.pick`)
        assert run_plan(con, written, engine).to_pylist() == [{"k": 1, "f": "b"}], engine
    # Without an order every row ties: determined only by a key on the group.
    any_row = P.group_by("k").aggregate(f=P.x.first())
    assert not sv.verify(any_row, requires={"t": [sv.unique("k", "o")]}).deterministic
    assert sv.verify(any_row, requires={"t": [sv.unique("k")]}).deterministic


# #55: Ibis's distinct(on=) is FIRST/LAST of each other column without an
# order, each column on its own (DuckDB may take them from different rows).
D = ibis.table({"name": "string", "a": "int64", "b": "int64"}, name="t")


@pytest.mark.parametrize("keep", ["first", "last", None])
@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    rows=st.lists(
        st.tuples(
            st.sampled_from(["x", "y", None]),
            st.one_of(st.none(), st.integers(0, 3)),
            st.one_of(st.none(), st.integers(0, 3)),
        ),
        max_size=6,
    )
)
def test_distinct_on_runs_as_lean_says(keep, rows):
    """DuckDB's written plan breaks every tie in Lean's list order."""
    plan = to_substrait_json(D.distinct(on="name", keep=keep))
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))), key=repr)
    con = connect()
    con.create("t", D.schema(), rows)
    got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
    assert sorted((tuple(r.values()) for r in got), key=repr) == lean


def test_distinct_on_proves_nothing_about_one_row():
    """Each kept column may come from a different row of its group, so `a <= b`,
    true on every row, is not proved; nor is anything else unless `name` is a
    key, which makes each group one row."""
    expr = D.distinct(on="name")
    rows_ok = [_.a <= _.b, _.a.notnull(), _.b.notnull()]
    report = sv.verify(expr, requires={"t": rows_ok}, ensures=[_.a <= _.b])
    assert not report.deterministic
    assert report.verdict == sv.Verdict.UNPROVED
    # LAST of each column skips NULLs on its own: a and b from different rows.
    con = connect()
    con.create("t", D.schema(), [("x", 1, 5), ("x", 3, None), ("x", None, 2)])
    got = run_plan(
        con, written_plan(to_substrait_json(D.distinct(on="name", keep="last"))), "duckdb"
    )
    assert [tuple(r.values()) for r in got.to_pylist()] == [("x", 3, 2)]
    keyed = sv.verify(expr, requires={"t": [*rows_ok, sv.unique("name")]}, ensures=[_.a <= _.b])
    assert keyed.deterministic


# #54: covariance and correlation of pairs of doubles, each engine's own
# algorithm; CORR is NULL where the SQL standard says (DuckDB gives NaN).
C = ibis.table({"k": "int64", "x": "float64", "y": "float64"}, name="t")


def cov_expr():
    return C.group_by("k").aggregate(cs=C.x.cov(C.y), cp=C.x.cov(C.y, how="pop"), r=C.x.corr(C.y))


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 2),
            # Ordinary values: near the subnormals each engine's algorithm
            # rounds its own way (DuckDB's CORR then gives NaN).
            st.one_of(st.none(), st.integers(-1000, 1000).map(lambda i: i / 4)),
            st.one_of(st.none(), st.integers(-1000, 1000).map(lambda i: i / 8)),
        ),
        max_size=8,
    )
)
def test_covariance_agrees_with_duckdb(rows):
    plan = to_substrait_json(cov_expr())
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))), key=repr)
    con = connect()
    con.create("t", C.schema(), rows)
    got = sorted(
        (tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist()),
        key=repr,
    )
    lean = sorted((tuple(decode_double(v) if isinstance(v, int) and i else v
                         for i, v in enumerate(r)) for r in lean), key=repr)  # fmt: skip
    assert len(got) == len(lean)
    for g, e in zip(got, lean, strict=True):
        assert all(near(a, b) for a, b in zip(g, e, strict=True)), (g, e)


BOOLS = ibis.table({"g": "int64", "year": "int64"}, name="t")


def booleans_cov(t, fn: str, where: bool, how: str):
    cond = t.year.isin([2009, 2015]) if where else None
    return getattr(t.g > 34.0, fn)(t.g <= 34.0, where=cond, how=how)


@pytest.mark.parametrize("where", [False, True], ids=["no_cond", "cond"])
@pytest.mark.parametrize(
    ("fn", "how"), [("corr", "pop"), ("cov", "pop"), ("cov", "sample")]
)  # Ibis's DuckDB has no sample correlation
def test_covariance_of_booleans_is_written_and_agrees(fn, where, how):
    """#2158: the checker's run-time check of a plan over booleans takes `abs`
    of a double built from an `IF`, which the writer once read as an integer
    and compared with an integer zero. Lean, the written plan on DuckDB and
    Ibis's own DuckDB give the same value."""
    rows = [(10, 2009), (40, 2015), (50, 2015), (None, 2015), (20, 2000), (35, 2009)]
    expr = booleans_cov(BOOLS, fn, where, how).name("v").as_table()
    plan = to_substrait_json(expr)
    (lean,) = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    con = connect()
    con.create("t", BOOLS.schema(), rows)
    (written,) = sv.verify(expr, on_inferred="warn").run(con, "duckdb").column("v").to_pylist()
    memtable = ibis.memtable(pa.table({"g": [r[0] for r in rows], "year": [r[1] for r in rows]}))
    expected = ibis.duckdb.connect().execute(booleans_cov(memtable, fn, where, how))
    lean_value = decode_double(lean[0]) if isinstance(lean[0], int) else lean[0]
    assert near(lean_value, written) and near(written, expected), (lean, written, expected)


def test_correlation_is_null_where_the_standard_says():
    """Fewer than two pairs, or a side whose values are all equal: NULL (DuckDB's
    own CORR gives NaN); Polars decides it the same way (ruling 374)."""
    con = connect()
    rows = [
        (1, 1.0, 2.0),
        (1, 2.0, 4.0),
        (2, 1.0, 1.0),
        (2, 1.0, 2.0),
        (3, None, 1.0),
        (4, 1.0, 1.0),
    ]
    con.create("t", C.schema(), rows)
    written = written_plan(to_substrait_json(cov_expr()))
    got = sorted(tuple(r.values()) for r in run_plan(con, written, "duckdb").to_pylist())
    assert got == [
        (1, 1.0, 0.5, 1.0),
        (2, 0.0, 0.0, None),
        (3, None, None, None),
        (4, None, 0.0, None),
    ]
    on_polars = sorted(tuple(r.values()) for r in run_plan(con, written, "polars").to_pylist())
    assert on_polars == got


def test_covariance_of_an_infinity_raises():
    """`inf - mean` would be NaN, which no operation creates (#257): `verify`
    reports a domain error, bounds rule it out, and DuckDB raises."""
    report = sv.verify(cov_expr())
    assert "domain error" in [i.kind for i in report.issues]
    finite = [_.x < 1e300, _.x > -1e300, _.y < 1e300, _.y > -1e300]
    assert "domain error" not in [
        i.kind for i in sv.verify(cov_expr(), requires={"t": finite}).issues
    ]
    con = connect()
    con.create("t", C.schema(), [(1, math.inf, 1.0), (1, 2.0, 3.0)])
    with pytest.raises(Exception, match="(?i)domain"):
        run_plan(con, written_plan(to_substrait_json(cov_expr())), "duckdb")


# #55: STRING_AGG (Ibis's group_concat) in a given order, NULLs skipped.
def joined(rows: list, sep: str, desc: bool) -> dict:
    """Python's reference: per group, the non-NULL `x` after a stable sort by
    `o` (NULLs last, as Ibis orders), joined by `sep`; None without values."""
    out: dict = {}
    for k in {r[0] for r in rows}:
        grp = [r for r in rows if r[0] == k and r[1] is not None]
        nulls = [r for r in grp if r[2] is None]
        vals = sorted((r for r in grp if r[2] is not None), key=lambda r: r[2], reverse=desc)
        out[k] = sep.join(r[1] for r in vals + nulls) if grp else None
    return out


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 2),
            st.one_of(st.none(), st.sampled_from(["a", "b", "", "é"])),
            st.one_of(st.none(), st.integers(0, 3)),
        ),
        max_size=8,
    )
)
def test_group_concat_follows_its_order(rows):
    expr = P.group_by("k").aggregate(
        s=P.x.group_concat(",", order_by=P.o), d=P.x.group_concat("--", order_by=ibis.desc(P.o))
    )
    plan = to_substrait_json(expr)
    up, down = joined(rows, ",", False), joined(rows, "--", True)
    expected = sorted(((k, up[k], down[k]) for k in up), key=repr)
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))), key=repr)
    assert lean == expected
    con = connect()
    con.create("t", P.schema(), rows)
    got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
    assert sorted((tuple(r.values()) for r in got), key=repr) == expected


def test_group_concat_is_determined_by_a_key():
    """Ties make the order the engine's, unless the group and order columns
    contain a key (`Rel.windowsTotal`); without `order_by` every row ties."""
    expr = P.group_by("k").aggregate(s=P.x.group_concat(",", order_by=P.o))
    assert not sv.verify(expr).deterministic
    assert sv.verify(expr, requires={"t": [sv.unique("k", "o")]}).deterministic
    con = connect()
    con.create("t", P.schema(), [(1, "a", 2), (1, None, 0), (1, "b", 1)])
    written = written_plan(to_substrait_json(expr))
    for engine in ("duckdb", "polars"):
        assert run_plan(con, written, engine).to_pylist() == [{"k": 1, "s": "b,a"}], engine
    unordered = P.group_by("k").aggregate(s=P.x.group_concat(","))
    assert not sv.verify(unordered).deterministic
    assert not sv.verify(unordered, requires={"t": [sv.unique("k", "o")]}).deterministic
    assert sv.verify(unordered, requires={"t": [sv.unique("k")]}).deterministic


def test_unordered_group_concat_proves_only_what_holds_for_every_order():
    """Without `order_by` the order of the strings is open: a postcondition
    is proved only where it holds for every order (D24), the report names the
    open elements and the aggregate, and DuckDB joins the strings of each
    group in the input's order."""
    expr = P.group_by("k").aggregate(s=P.x.group_concat(","))
    report = sv.verify(expr, ensures=[_.s == "a,b"])
    assert report.verdict == sv.Verdict.UNPROVED
    assert report.ensures[0].ignores == ("elements",)
    assert [p.op for p in report._tie_places] == ["aggregate"]
    assert "STRING_AGG" in report._tie_places[0].what
    rows = [(1, "a", 1), (1, "b", 2), (2, None, 3), (1, None, 4)]
    con = connect()
    con.create("t", P.schema(), rows)
    got = run_plan(con, written_plan(to_substrait_json(expr)), "duckdb").to_pylist()
    assert sorted((r["k"], r["s"]) for r in got) == [(1, "a,b"), (2, None)]


# #53: exact quantiles, the mode and arg_min/arg_max, which need every value
# of a group. DuckDB runs them; other engines refuse them for now (#271).
Q = ibis.table({"k": "int64", "i": "int64", "x": "float64", "s": "string"}, name="t")


def quantile_expr():
    return Q.group_by("k").aggregate(
        m=Q.i.median(),
        q=Q.x.quantile(0.25),
        p=Q.x.quantile(0.9),
        d=Q.s.median(),
        mo=Q.i.mode(),
        ms=Q.s.mode(),
        lo=Q.s.argmin(Q.i),
        hi=Q.i.argmax(Q.x),
    )


def _double_key(v: float) -> tuple:
    """Doubles as DuckDB and the model order them: NaN above `+inf`."""
    return (v != v, 0.0 if v != v else v)


def ref_cont(vals: list, q: Fraction) -> float | None:
    """`QUANTILE_CONT`: between the values at `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉`."""
    if not vals:
        return None
    s = sorted((float(v) for v in vals), key=_double_key)
    p = (len(s) - 1) * q
    f = math.floor(p)
    if p == f:
        return s[f]
    w = float(p - f)
    return s[f] * (1 - w) + s[f + 1] * w


def ref_disc(vals: list, q: Fraction, key=None) -> object:
    """`QUANTILE_DISC`: the value at position `⌈n·q⌉`, at least the first."""
    if not vals:
        return None
    s = sorted(vals, key=key)
    return s[max(math.ceil(len(s) * q), 1) - 1]


def ref_mode(vals: list) -> object:
    """The most frequent value, the smallest of those that tie."""
    if not vals:
        return None
    top = max(vals.count(v) for v in vals)
    return min(v for v in vals if vals.count(v) == top)


def ref_arg(rows: list, value: int, key: int, largest: bool) -> object:
    """The value at the row with the smallest (largest) key, over the rows
    where neither is NULL; of rows that tie, the first."""
    kept = [r for r in rows if r[value] is not None and r[key] is not None]
    if not kept:
        return None
    best = (max if largest else min)(_double_key(r[key]) for r in kept)
    return next(r[value] for r in kept if _double_key(r[key]) == best)


def quantile_reference(rows: list) -> list[tuple]:
    out = []
    for k in sorted({r[0] for r in rows}):
        g = [r for r in rows if r[0] == k]
        ints = [r[1] for r in g if r[1] is not None]
        xs = [r[2] for r in g if r[2] is not None]
        ss = [r[3] for r in g if r[3] is not None]
        out.append((
            k,
            ref_cont(ints, Fraction(1, 2)),
            ref_cont(xs, Fraction(1, 4)),
            ref_cont(xs, Fraction(9, 10)),
            ref_disc(ss, Fraction(1, 2)),
            ref_mode(ints),
            ref_mode(ss),
            ref_arg(g, 3, 1, False),
            ref_arg(g, 1, 2, True),
        ))  # fmt: skip
    return out


def same_rows(got: list[tuple], expected: list[tuple]) -> bool:
    def eq(a: object, b: object) -> bool:
        if isinstance(a, float) and isinstance(b, float):
            return (a != a and b != b) or near(a, b)
        return a == b

    return len(got) == len(expected) and all(
        len(g) == len(e) and all(eq(a, b) for a, b in zip(g, e, strict=True))
        for g, e in zip(got, expected, strict=True)
    )


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 2),
            st.one_of(st.none(), st.integers(-3, 3)),
            # No -inf: between -inf and +inf the interpolation is NaN, which
            # the model and the written SQL keep at +inf (a test of its own).
            st.one_of(
                st.none(), st.sampled_from([0.5, 1.0, 2.25, -3.0, 1e300, math.inf, math.nan])
            ),
            st.one_of(st.none(), st.sampled_from(["a", "b", "c"])),
        ),
        max_size=9,
    )
)
def test_quantiles_mode_and_arg_min_agree_with_duckdb(rows):
    """Lean, a Python reference and DuckDB running the plan Lean writes give
    the same rows, the interpolated doubles up to rounding."""
    plan = to_substrait_json(quantile_expr())
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))))
    lean = [tuple(decode_double(v) if isinstance(v, int) and i in (1, 2, 3) else v
                  for i, v in enumerate(r)) for r in lean]  # fmt: skip
    expected = quantile_reference(rows)
    assert same_rows(lean, expected), (lean, expected)
    con = connect()
    con.create("t", Q.schema(), rows)
    got = sorted(tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist())
    assert same_rows(got, expected), (got, expected)


def test_quantile_cont_between_infinities_raises():
    """DuckDB's `lo·(1−d) + hi·d` is NaN between -inf and +inf, a NaN created
    from numbers: the reference raises there (#561, D21), as `--raises` says
    (#4441 W26). `Rel.eval` keeps its clamped `+inf`, a value no verified plan
    sees, and the written SQL raises."""
    rows = [(1, 1, -math.inf, "a"), (1, 2, math.inf, "b")]
    plan = to_substrait_json(Q.group_by("k").aggregate(q=Q.x.quantile(0.5)))
    data = json.dumps(inline_tables(json.loads(plan), {"t": rows}))
    with pytest.raises(LeanRaised, match="domain"):
        lean_values(data)
    lean = lean_values(data, rows_only=True)
    assert [decode_double(v) if isinstance(v, int) else v for _, v in lean] == [math.inf]
    con = connect()
    con.create("t", Q.schema(), rows)
    assert math.isnan(duckdb_sql(con, "SELECT quantile_cont(x, 0.5) FROM t").column(0)[0].as_py())
    with pytest.raises(Exception, match="domain error"):
        run_plan(con, written_plan(plan), "duckdb")


def test_quantile_cont_between_infinities_raises_beside_a_nan():
    """A NaN elsewhere in the group does not explain the NaN between the
    position's neighbours -inf and +inf (`quantileOpposite`, #4492 Y13)."""
    rows = [(1, 1, -math.inf, "a"), (1, 2, math.inf, "b"), (1, 3, math.nan, "c")]
    plan = to_substrait_json(Q.group_by("k").aggregate(q=Q.x.quantile(0.25)))
    con = connect()
    con.create("t", Q.schema(), rows)
    with pytest.raises(Exception, match="domain error"):
        run_plan(con, written_plan(plan), "duckdb")


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("fn", ["sum", "mean"])
def test_a_window_sum_of_both_infinities_raises(engine, fn, request):
    """+inf and -inf in one frame sum to NaN, which no operation creates
    (#257): the window raises as the grouped aggregate does (#4492 Y6)."""
    t = ibis.table({"i": "int64", "x": "float64"}, name="t")
    w = ibis.window(order_by="i", preceding=None, following=0)
    expr = t.mutate(s=getattr(t.x, fn)().over(w))
    con = connect()
    con.create("t", t.schema(), [(1, math.inf), (2, -math.inf)])
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    with pytest.raises(Exception, match="domain error"):
        run_plan(con, written_plan(to_substrait_json(expr)), target, tie_free=False)


def test_quantiles_lie_between_the_smallest_and_largest_value():
    """The median and quantiles lie in [MIN, MAX] of their column, and
    `arg_min`'s result is one of the column's values."""
    expr = Q.group_by("k").aggregate(
        m=Q.i.median(), q=Q.x.quantile(0.9), d=Q.i.quantile(0.3), mo=Q.i.mode(), a=Q.i.argmin(Q.x)
    )
    # A key on the group and `x` settles `arg_min`'s ties.
    report = sv.verify(
        expr,
        requires={"t": [_.i >= 0, _.i <= 10, _.x >= -1.0, _.x <= 2.0, sv.unique("k", "x")]},
        ensures=[
            _.m.isnull() | ((_.m >= 0.0) & (_.m <= 10.0)),
            _.q.isnull() | ((_.q >= -1.0) & (_.q <= 2.0)),
            _.d.isnull() | ((_.d >= 0) & (_.d <= 10)),
            _.mo.isnull() | (_.mo <= 10),
            _.a.isnull() | ((_.a >= 0) & (_.a <= 10)),
        ],
    )
    assert report.verdict == sv.Verdict.PROVED, report.details()


def test_arg_min_is_determined_by_a_key_and_mode_by_its_value():
    """`arg_min` picks among rows that tie on the key, so it is the engine's
    choice unless the group and the key contain a unique key; `mode` breaks
    its ties by its own value, which rows that tie share."""
    assert sv.verify(Q.group_by("k").aggregate(m=Q.i.mode())).deterministic
    expr = Q.group_by("k").aggregate(a=Q.s.argmin(Q.i))
    assert not sv.verify(expr).deterministic
    assert sv.verify(expr, requires={"t": [sv.unique("k", "i")]}).deterministic


@pytest.mark.parametrize(
    ("call", "engines"),
    [
        (lambda: Q.s.quantile(0.3), {"polars": "quantile_disc", "spark": "quantile_disc"}),
        (lambda: Q.i.mode(), {"polars": "mode", "spark": None}),
        (lambda: Q.i.min(), {"polars": None, "spark": None}),
        (lambda: Q.i.max(), {"polars": None, "spark": None}),
    ],
    ids=["quantile_disc", "mode", "min", "max"],
)
def test_a_named_exception_shows_in_the_report_where_the_plan_calls_it(call, engines):
    """A plan that calls `QUANTILE_DISC` (Polars, Spark) or `MODE` (Polars) is
    realized there by the writer's own translation, outside every proof: the
    engine's evidence is `tested`, and the shims name the function and its facts
    (ruling 369, K3). `MIN` and `MAX` carry no such line (K4), and Spark's `MODE`
    is native. `QUANTILE_DISC` is a quantile of strings: numbers give `QUANTILE_CONT`."""
    report = sv.verify(Q.group_by("k").aggregate(r=call()))
    assert report.verdict == sv.Verdict.PROVED, report.details()
    for engine, name in engines.items():
        route = routes.choose(report, engine)
        lines = [x for x in route.shims if "outside every proof" in x]
        if name is None:
            assert not lines, (engine, route.shims)
        else:
            assert route.evidence == "tested", (engine, route)
            assert [x.split(":")[0] for x in lines] == [name], (engine, route.shims)


def test_the_median_of_doubles_is_open():
    """The reference allows `QUANTILE_CONT` of doubles any double between the
    two neighbours (`contAllowed`), so the result is not determined, and the
    report says where."""
    report = sv.verify(Q.group_by("k").aggregate(q=Q.x.median()))
    assert not report.deterministic
    assert [p.op for p in report._tie_places] == ["aggregate"]
    assert "between the two neighbours" in report._tie_places[0].what


def _cont(engine: str, xs: list, q: float = 0.5) -> float:
    """`QUANTILE_CONT` of the doubles `xs`, one group, on `engine`."""
    con = connect()
    con.create("t", Q.schema(), [(1, 1, x, "a") for x in xs])
    written = written_plan(to_substrait_json(Q.group_by("k").aggregate(v=Q.x.quantile(q))))
    return run_plan(con, written, engine).column("v").to_pylist()[0]


@pytest.mark.parametrize("engine", ["polars", "spark"])
@pytest.mark.parametrize(
    ("xs", "q", "want"),
    [
        # Finite neighbours: `lo + (hi − lo)·w`, untouched.
        ([1.0, 2.0, 4.0], 0.25, 1.5),
        ([1.0, 2.0, 4.0], 0.75, 3.0),
        ([3.0], 0.3, 3.0),
        # A `-∞` lower neighbour: the engine's NaN is written as `-∞` (`Shim.quant_diff_guard`).
        ([-math.inf, 1.0], 0.5, -math.inf),
        # A difference that overflows: the engine's `+∞` is the lower neighbour.
        ([-1e308, 1e308], 0.5, -1e308),
        # An infinite upper neighbour gives `+∞`, a neighbour; so do two `+∞`.
        ([1.0, math.inf], 0.5, math.inf),
        ([math.inf, math.inf], 0.5, math.inf),
        # A NaN upper neighbour is a value between the neighbours too.
        ([1.0, math.nan], 0.5, math.nan),
        # Also above a `-∞` lower neighbour, where the `-∞` correction is not
        # taken (#2983): DuckDB and the reference's evaluator give NaN there.
        ([-math.inf, math.nan], 0.5, math.nan),
        ([-math.inf, math.nan], 0.9, math.nan),
    ],
)
def test_a_continuous_quantile_lies_between_its_neighbours(engine, xs, q, want):
    """`QUANTILE_CONT` on Polars and Spark (#2540): the exact neighbours of
    `(n − 1)·q`, `lo + (hi − lo)·w` between them, and the two values
    `LINEAR_DIFF` leaves them for corrected back to a neighbour."""
    got = _cont(engine, xs, q)
    assert got == want or (math.isnan(got) and math.isnan(want)), (xs, q, got)


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_continuous_quantile_that_rounds_past_its_upper_neighbour_is_kept_below_it(engine):
    """`lo + (hi − lo)·w` rounds past `hi` where `hi − lo` rounds up and `w`
    is 1 in doubles (a fraction of 18 decimals): the written value is kept
    between the neighbours (`Shim.quant_diff_guard`)."""
    lo, hi = -1.602231670102243e-13, -1.1676937592056292e-17
    assert lo + (hi - lo) * 1.0 > hi
    con = connect()
    con.create("t", Q.schema(), [(1, 1, lo, "a"), (1, 1, hi, "a")])
    sql = "SELECT quantile_cont(x, 0.999999999999999999) AS v FROM t"
    got = run_plan(con, written_plan(substrait_json(con, sql)), engine).column("v").to_pylist()[0]
    assert got == hi


#: Groups over the neighbours' edge classes (#2824, ruling 319), keyed by their position.
CONT_GROUPS = [
    [3.0],
    [2.0, 1.0],
    [4.0, 1.0, 2.0],
    [7.0, -2.0, 0.5, 9.0, 3.0, 1.0, 8.0],
    [2.0, 1.0, 2.0, 3.0, 2.0],  # ties at the neighbours
    [1.0, None, 3.0, None],
    [-0.0, 0.0],
    [0.0, -0.0, 1.0],
    [math.nan, 1.0, 2.0],  # NaN sorts greatest
    [math.nan, math.nan],
    [None, None],
]
CONT_QS = ["0", "0.25", "0.3", "0.5", "0.75", "1"]


def _assert_between(got: float | None, values: list, q: str) -> None:
    """`got` lies between the values at `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉` of the non-NULL
    `values` in the reference's order, as `contAllowed` asks; NULL for none."""
    s = sorted((v for v in values if v is not None), key=_double_key)
    if not s:
        assert got is None, (values, q, got)
        return
    p = (len(s) - 1) * Fraction(q)
    lo, hi = s[math.floor(p)], s[math.ceil(p)]
    assert got is not None, (values, q)
    assert _double_key(lo) <= _double_key(got) <= _double_key(hi), (values, q, got)


@pytest.mark.parametrize("grouped", [True, False])
@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_continuous_quantiles_neighbours_are_the_references(engine, grouped):
    """The writers' choice of neighbours is trusted (`trusted-base.md`): grouped and
    ungrouped, with a `FILTER` that drops every row of one group, the engine's value
    and the reference's lie between the neighbours."""
    # `i = 0` marks the rows the FILTER drops: all of the last group's.
    rows = [(k, 1, x, "a") for k, xs in enumerate(CONT_GROUPS) for x in xs]
    rows += [(len(CONT_GROUPS), 0, 5.0, "a")]
    groups = [*CONT_GROUPS, []]
    if grouped:
        expr = Q.group_by("k").aggregate(
            **{f"q{j}": Q.x.quantile(float(q), where=Q.i == 1) for j, q in enumerate(CONT_QS)}
        )
        cases = [(groups[k], q) for k in range(len(groups)) for q in CONT_QS]
    else:
        picked = [3, len(CONT_GROUPS)]
        cases = [(groups[k], q) for k in picked for q in CONT_QS]
        expr = Q.aggregate(
            **{f"q{k}_{j}": Q.x.quantile(float(q), where=(Q.k == k) & (Q.i == 1))
               for k in picked for j, q in enumerate(CONT_QS)}
        )  # fmt: skip
    plan = to_substrait_json(expr)

    def flat(out: list) -> list:
        if grouped:
            return [v for r in sorted(out, key=lambda r: r[0]) for v in r[1:]]
        return [v for r in out for v in r]

    lean = flat(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))))
    con = connect()
    con.create("t", Q.schema(), rows)
    got = flat([tuple(r.values()) for r in run_plan(con, written_plan(plan), engine).to_pylist()])
    for (values, q), ref, value in zip(cases, lean, got, strict=True):
        _assert_between(decode_double(ref) if isinstance(ref, int) else ref, values, q)
        _assert_between(value, values, q)


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_a_continuous_quantile_of_minus_and_plus_infinity_raises(engine):
    """`-∞` beside `+∞` makes a NaN, which the reference raises (#561)."""
    with pytest.raises(Exception, match="(?i)domain|NaN"):
        _cont(engine, [-math.inf, math.inf], 0.5)


@pytest.mark.parametrize("engine", ["polars", "spark"])
@settings(deadline=None, max_examples=25, suppress_health_check=[HealthCheck.too_slow])
@given(
    xs=st.lists(st.floats(-1e6, 1e6, allow_nan=False), min_size=1, max_size=12),
    q=st.sampled_from([0.0, 0.1, 0.25, 0.5, 0.9, 1.0]),
)
def test_a_continuous_quantile_is_between_the_exact_neighbours(engine, xs, q):
    """On finite values the result lies between the values at the floor and
    the ceiling of the exact position `(n − 1)·q`, as `contAllowed` asks."""
    got = _cont(engine, xs, q)
    s = sorted(xs)
    pos = Fraction(len(s) - 1) * Fraction(str(q))
    lo, hi = s[math.floor(pos)], s[math.ceil(pos)]
    assert lo <= got <= hi, (s, q, got)


@pytest.mark.parametrize(
    ("agg", "message"),
    [
        (Q.x.approx_median(), "each engine's own estimate"),
        (Q.x.approx_quantile(0.5), "each engine's own estimate"),
    ],
)
def test_quantile_refusals_say_what(agg, message):
    with pytest.raises(Exception, match=message):
        to_substrait_json(Q.group_by("k").aggregate(v=agg))


@settings(max_examples=30, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.integers(0, 2),
            st.one_of(st.none(), st.integers(-3, 3)),
            st.just(0.0),
            st.just("a"),
        ),
        max_size=9,
    )
)
def test_mode_of_an_expression_agrees_with_duckdb(rows):
    """`mode(i + 1)` is projected as a column first (#1909): Lean and DuckDB
    give the same rows."""
    plan = to_substrait_json(Q.group_by("k").aggregate(m=(Q.i + 1).mode()))
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))), key=repr)
    con = connect()
    con.create("t", Q.schema(), rows)
    got = sorted(
        (tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist()),
        key=repr,
    )
    assert [tuple(r) for r in lean] == got, (lean, got)


@settings(max_examples=30, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.integers(0, 2),
            st.one_of(st.none(), st.integers(-3, 3)),
            st.one_of(st.none(), st.sampled_from([0.5, 1.0, 2.25, -3.0])),
            st.just("a"),
        ),
        max_size=9,
    )
)
def test_quantile_of_several_fractions_agrees_with_duckdb(rows):
    """`quantile([0.25, 0.5])` is the array of two measures (#1910)."""
    plan = to_substrait_json(Q.group_by("k").aggregate(q=Q.x.quantile([0.25, 0.5])))
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    con = connect()
    con.create("t", Q.schema(), rows)
    got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
    assert len(lean) == len(got)
    lean_by_k = {
        k: None if qs is None else [decode_double(v) if isinstance(v, int) else v for v in qs]
        for k, qs in lean
    }
    for r in got:
        assert (lean_by_k[r["k"]] is None) == (r["q"] is None)
        if r["q"] is not None:
            assert lean_by_k[r["k"]] == pytest.approx(r["q"])


@pytest.mark.parametrize("one", [False, True])
@pytest.mark.parametrize("where", [False, True])
@settings(max_examples=30, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.integers(0, 2),
            st.one_of(st.none(), st.integers(-1, 1)),
            st.just(0.0),
            st.one_of(st.none(), st.sampled_from(["a", "b"])),
        ),
        max_size=9,
    )
)
def test_count_distinct_of_rows_agrees_with_duckdb(one, where, rows):
    """`nunique()` of a table counts its distinct rows, NULLs equal (#1912);
    of a table of one column, its distinct values: no NULL (#4337)."""
    t = ibis.table({"i": "int64"}, name="t") if one else Q
    rows = [(i,) for _k, i, _x, _s in rows] if one else rows
    expr = t.aggregate(n=t.nunique(where=t.i > 0 if where else None))
    plan = to_substrait_json(expr)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    con = connect()
    con.create("t", t.schema(), rows)
    got = [tuple(r.values()) for r in run_plan(con, written_plan(plan), "duckdb").to_pylist()]
    assert [tuple([v]) if not isinstance(v, tuple) else v for v in lean] == got
    expect = duckdb_sql(con, ibis.to_sql(expr, dialect="duckdb")).to_pylist()
    assert got == [tuple(r.values()) for r in expect]


def test_count_distinct_of_rows_reads_every_column():
    """`nunique()` of a table compares whole rows (#4336): a binary column,
    which no other part reads, stays in the plan, and DISTINCT over it is
    refused rather than left out."""
    t = ibis.table({"id": "int64", "payload": "binary"}, name="t")
    with pytest.raises(sv.errors.UnsupportedError, match="DISTINCT over it"):
        sv.verify(t.aggregate(n=t.nunique()))


def test_arbitrary_is_one_of_the_groups_values():
    """`arbitrary()` is `first()` without an order (#1920): a non-NULL value
    of the group, which a contract can bound but does not determine."""
    expr = Q.group_by("k").aggregate(a=Q.i.arbitrary(where=Q.s == "a"))
    report = sv.verify(
        expr,
        requires={"t": [_.i >= 0, _.i <= 10]},
        ensures=[_.a.isnull() | ((_.a >= 0) & (_.a <= 10))],
    )
    assert report.verdict == sv.Verdict.PROVED, report.details()


def test_group_concat_with_a_constant_expression_as_separator():
    """`sep=ibis.literal(":") + ":"` folds to `"::"` (#1914)."""
    sep = ibis.literal(":") + ":"  # pyrefly: ignore
    expr = Q.group_by("k").aggregate(c=Q.s.group_concat(sep, where=Q.i > 0))
    plan = json.loads(to_substrait_json(expr))
    assert '"string": "::"' in json.dumps(plan)


DEC = ibis.table({"k": "int64", "d": "decimal(10, 2)"}, name="t")


def test_quantile_of_a_decimal_is_refused_with_the_way_out():
    """No engine gives one value for it (#1921): the message names the cast."""
    for agg in (DEC.d.median(), DEC.d.quantile(0.5)):
        with pytest.raises(
            Exception, match=r"no engine gives one value.*cast the column to float64"
        ):
            to_substrait_json(DEC.group_by("k").aggregate(q=agg))


def test_quantile_of_a_decimal_cast_to_float64_verifies_and_runs():
    from decimal import Decimal

    expr = DEC.group_by("k").aggregate(q=DEC.d.cast("float64").quantile(0.5))
    report = sv.verify(
        expr,
        requires={"t": [_.d >= 0, _.d <= 10]},
        ensures=[_.q.isnull() | ((_.q >= 0.0) & (_.q <= 10.0))],
    )
    assert report.verdict == sv.Verdict.PROVED, report.details()
    con = connect()
    con.create(
        "t", DEC.schema(), [(1, Decimal("1.25")), (1, Decimal("2.50")), (1, Decimal("4.75"))]
    )
    got = run_plan(con, written_plan(to_substrait_json(expr)), "duckdb").to_pylist()
    assert got == [{"k": 1, "q": 2.5}]


@pytest.mark.parametrize("engine", ["polars", "spark"])
def test_argmin_and_argmax_route_to_polars_and_spark(engine):
    """A proved `argmin`/`argmax` routes to Polars and Spark (#2540): Lean writes
    it as `first` ordered by the key, which both run."""
    report = sv.verify(Q.group_by("k").aggregate(a=Q.i.argmin(Q.x), b=Q.s.argmax(Q.i)))
    assert report.verdict == sv.Verdict.PROVED, report.details()
    assert report.route(engine).cls != "refused", report.route(engine).why


def _calls(plan: str) -> set[str]:
    return {
        e["extensionFunction"]["name"].split(":")[0]
        for e in json.loads(plan).get("extensions", [])
        if "extensionFunction" in e
    }


@pytest.mark.parametrize(
    ("make", "semantics"),
    [
        (lambda t: t.group_by("k").aggregate(a=t.i.argmin(t.x), b=t.s.argmax(t.i)), "portable"),
        (lambda t: t.group_by("k").aggregate(a=t.i.argmin(t.x, where=t.i > 1)), "portable"),
        ("SELECT k, arg_min(i, x) AS a FROM t GROUP BY k", "portable"),
        ("SELECT k, arg_max(i, x) FILTER (WHERE i > 1) AS a FROM t GROUP BY k", "portable"),
        ("SELECT k, arg_max(i, x) AS a FROM t GROUP BY k", "duckdb"),
        (lambda t: t.group_by("k").aggregate(a=t.i.argmin(t.x)), "polars"),
        (lambda t: t.group_by("k").aggregate(a=t.i.argmax(t.x)), "spark"),
    ],
    ids=["grouped", "where=", "SQL", "SQL FILTER", "semantics=duckdb", "semantics=polars",
         "semantics=spark"],
)  # fmt: skip
def test_no_writer_receives_a_raw_argmin(make, semantics):
    """Polars and Spark list `arg_min`/`arg_max` (#2540) because Lean writes
    them as `first` ordered by the key on every path to a writer: grouped,
    with a FILTER, from SQL, and under each engine's semantics."""
    con = connect()
    con.create("t", Q.schema(), [(1, 2, 1.0, "a"), (1, 3, 0.5, "b")])
    if isinstance(make, str):
        plan = substrait_json(con, make, semantics)
    else:
        plan = to_substrait_json(make(Q), semantics=semantics)
    written = written_plan(plan)
    assert {"arg_min", "arg_max"} & _calls(plan)
    assert not {"arg_min", "arg_max"} & _calls(written)
    assert "first" in _calls(written)


def test_argmin_over_a_window_reaches_no_writer():
    """Over a window, Lean has no `arg_min`: the plan is refused before any
    writer, so the gate's list cannot let one through."""
    with pytest.raises(Exception, match="unsupported window function: arg_min"):
        written_plan(to_substrait_json(Q.mutate(a=Q.i.argmin(Q.x).over(group_by="k"))))
