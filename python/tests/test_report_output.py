"""`Report.output` types a decimal column as the checker does, which is the type
a run returns (#1484): Ibis's `AVG` and `SUM` of a decimal differ from the
reference's (`docs/portable-semantics.md`, Decimals)."""

import decimal

import ibis
import ibis.expr.datatypes as dt
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS


def ibis_type(arrow: pa.DataType):
    return dt.dtype(ibis.formats.pyarrow.PyArrowType.to_ibis(arrow))


def table():
    return ibis.table({"h": "string", "a": "decimal(10, 2)", "i": "int32", "j": "int64"}, name="t")


def data():
    return pa.table(
        {
            "h": ["a", "a"],
            "a": pa.array([decimal.Decimal("1.50"), decimal.Decimal("2.25")], pa.decimal128(10, 2)),
            "i": pa.array([1, 2], pa.int32()),
            "j": [1, 2],
        }
    )


def run_types(report, tbl, engine, **kw):
    con = sv.connect()
    con.put("t", tbl)
    return {f.name: ibis_type(f.type) for f in report.run(con, engine, **kw).schema}


CASES3 = {
    "decimal AVG": lambda t: t.group_by("h").aggregate(m=t.a.mean()),
    "integer mean": lambda t: t.group_by("h").aggregate(m=t.i.mean(), n=t.j.mean()),
    "decimal SUM": lambda t: t.group_by("h").aggregate(s=t.a.sum()),
}


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("name", CASES3)
def test_output_equals_the_types_a_run_returns(name, engine):
    t = table()
    report = sv.verify(CASES3[name](t))
    try:
        got = run_types(report, data(), engine, unverified=True)
    except Exception as e:  # noqa: BLE001 - a plan an engine does not run (#271)
        if engine == "polars" and "Unsupported" in type(e).__name__:
            pytest.skip(str(e))
        raise
    assert dict(report.output) == got


def test_the_report_states_the_reference_decimal_types():
    t = table()
    report = sv.verify(t.group_by("h").aggregate(m=t.a.mean(), s=t.a.sum()))
    # AVG is DECIMAL(p + 4, s + 4), SUM DECIMAL(min(38, p + 10), s); Ibis says (10, 2) and (38, 2).
    assert report.output["m"] == dt.Decimal(14, 6)
    assert report.output["s"] == dt.Decimal(20, 2)


@pytest.mark.parametrize("name", ["decimal AVG", "decimal SUM"])
def test_output_equals_the_run_under_the_duckdb_profile(name):
    t = table()
    report = sv.verify(CASES3[name](t), semantics="duckdb")
    assert dict(report.output) == run_types(report, data(), "duckdb")


def dtable(p, s):
    return ibis.table(
        {"h": "string", "a": f"decimal({p}, {s})", "b": f"decimal({p}, {s})"}, name="t"
    )


#: The coverage cases have no decimal column, so the sweep is its own: every
#: decimal aggregate and arithmetic over several widths.
SWEEP = {
    "sum": lambda t: t.group_by("h").aggregate(x=t.a.sum()),
    "avg": lambda t: t.group_by("h").aggregate(x=t.a.mean()),
    "sum and avg, no keys": lambda t: t.aggregate(x=t.a.sum(), y=t.a.mean()),
    "min and max": lambda t: t.group_by("h").aggregate(x=t.a.min(), y=t.a.max()),
    "sum where": lambda t: t.group_by("h").aggregate(x=t.a.sum(where=t.b > 0)),
    "count and sum": lambda t: t.group_by("h").aggregate(n=t.a.count(), x=t.a.sum()),
    "passthrough": lambda t: t.select("h", "a"),
    "sum of a sum": lambda t: t.group_by("h").aggregate(x=t.a.sum()).aggregate(y=ibis._.x.sum()),
}


@pytest.mark.parametrize("pq", [(10, 2), (18, 0), (20, 6), (30, 4)])
@pytest.mark.parametrize("name", SWEEP)
def test_output_decimals_equal_the_run_on_a_sweep_of_decimal_aggregates(name, pq):
    """Run on empty tables: each decimal output column has the type the run
    returns on DuckDB."""
    t = dtable(*pq)
    report = sv.verify(SWEEP[name](t))
    con = sv.connect()
    con.put("t", t.schema().to_pyarrow().empty_table())
    got = report.run(con, "duckdb", unverified=True).schema
    for f in got:
        want = report.output[f.name]
        if want.is_decimal():
            assert want == ibis_type(f.type), f.name


def test_a_windows_decimal_sum_names_its_64_bit_limit():
    """A window's decimal `SUM` is checked at 64 bits of its unscaled value, not
    at its type's digits as an aggregate's: the report says so, with the
    running total that is refused at the column's scale (#4441 W9)."""
    t = ibis.table({"b": "int64", "d": "decimal(18,10)"}, name="t")
    report = sv.verify(t.select(t.b, s=t.d.sum().over(ibis.window(order_by=t.b, rows=(None, 0)))))
    (issue,) = [i for i in report.assumed if i.kind == "SUM overflow"]
    assert issue.hint is not None
    assert "64 bits of its unscaled value" in issue.hint and "#4441" in issue.hint
    assert "past about 9.2e8" in issue.hint
    assert "64 bits of its unscaled value" in str(report)
    aggregate = sv.verify(t.aggregate(s=t.d.sum()))
    assert all("unscaled" not in (i.hint or "") for i in aggregate.assumed)
    # Both in one plan: the aggregate's SUM reads its column through the decimal
    # marker (`DECIMAL_p_s($i)`), so it never takes the window's `$i` hint.
    both = t.select(t.d, w=t.d.sum().over(ibis.window(order_by=t.b, rows=(None, 0))))
    sums = [
        i for i in sv.verify(both.aggregate(s=both.d.sum())).assumed if i.kind == "SUM overflow"
    ]
    assert sorted("unscaled" in (i.hint or "") for i in sums) == [False, True]


def mixed():
    return ibis.table({"d": "decimal(10, 2)", "f": "float64", "g": "float32"}, name="t")


_MIXED = {
    "add": lambda t: t.d + t.f,
    "add, double first": lambda t: t.f + t.d,
    "subtract": lambda t: t.d - t.f,
    "subtract, double first": lambda t: t.f - t.d,
    "multiply": lambda t: t.d * t.f,
    "multiply, double first": lambda t: t.f * t.d,
    "divide": lambda t: t.d / t.f,
    "divide, double first": lambda t: t.f / t.d,
    "coalesce": lambda t: ibis.coalesce(t.d, t.f),
    "sum": lambda t: (t.d * t.f).sum(),
    "a float32 column": lambda t: t.g,
}


@pytest.mark.parametrize("name", list(_MIXED))
def test_a_decimal_with_a_double_is_reported_as_the_double_that_runs(name):
    """Ibis declares `d + f` as the decimal, and the plan computes the double
    Ibis's DuckDB SQL computes: the report states the run's type (ruling 467,
    M34). A float32 column keeps its own."""
    t = mixed()
    e = _MIXED[name](t)
    expr = t.aggregate(x=e) if name == "sum" else t.select(x=e)
    report = sv.verify(expr, on_inferred="ignore")
    tbl = pa.table(
        {
            "d": pa.array([decimal.Decimal("1.25")], pa.decimal128(10, 2)),
            "f": [0.5],
            "g": pa.array([1.5], pa.float32()),
        }
    )
    assert (
        report.output["x"].copy(nullable=True)
        == run_types(report, tbl, "duckdb", unverified=True)["x"]
    )
