"""#5501 (ruling 542): a cast of a double to an integer narrower than 64 bits checks the type's
range on every path to the parser, and its hint is the one of any value that may leave it."""

import json
import warnings

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json

T = ibis.table({"x": "!float64"}, name="t")
X = pa.schema([pa.field("x", pa.float64(), False)])
#: What DuckDB or sverify's guard in its SQL says past the type.
STOPS = "can't be cast|out of range"
RANGES = {"TINYINT": ("int8", 127), "SMALLINT": ("int16", 32767), "INTEGER": ("int32", 2**31 - 1)}


def verify(query, *requires, semantics="portable") -> sv.Report:
    return sv.verify(
        query,
        tables={"t": T},
        requires={"t": list(requires)},
        semantics=semantics,
        counterexamples=0,
    )


def kinds(report: sv.Report) -> list[str]:
    return [e.kind for e in report.errors]


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("name", RANGES)
@pytest.mark.parametrize("fn", ["round", "floor", "ceil"])
def test_sql_checks_the_range_of_the_type(fn, name, semantics):
    """One value past the type is an error, the type's own range none; DuckDB raises on that
    value."""
    top = RANGES[name][1]
    query = f"SELECT CAST({fn}(x) AS {name}) AS r FROM t"
    assert verify(query, f"x BETWEEN {-top - 1} AND {top}", semantics=semantics).verdict == "proved"
    past = verify(query, f"x BETWEEN 0 AND {top + 1}", semantics=semantics)
    assert kinds(past) == ["cast out of range"], past
    con = sv.connect()
    con.put("t", pa.table({"x": [top + 1.0]}, schema=X))
    with warnings.catch_warnings(), pytest.raises(Exception, match=STOPS):
        warnings.simplefilter("ignore")
        past.run(con, "duckdb", unverified=True)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT x FROM t WHERE CAST(floor(x) AS SMALLINT) > 3",
        "SELECT count(CAST(round(x) AS SMALLINT)) AS c FROM t",
    ],
)
def test_a_cast_that_is_no_output_is_checked_too(query):
    """Such a run gave rows, since no result column has the narrow type."""
    assert kinds(verify(query, "x BETWEEN 0 AND 1000000")) == ["cast out of range"]
    assert verify(query, "x BETWEEN 0 AND 30000").verdict == "proved"


@pytest.mark.parametrize("to", ["int8", "int16", "int32"])
def test_ibis_writes_one_cast_that_reads_as_the_two_through_int64(to):
    """Ibis's plan had a cast to `int64` before the narrow one (#4345). The checker reads the
    one cast as those two, so the plan it verifies and writes for an engine stays the same."""
    one, two = T.select(r=T.x.cast(to)), T.select(r=T.x.cast("int64").cast(to))
    plans = [to_substrait_json(q) for q in (one, two)]
    assert [p.count('"cast"') for p in plans] == [1, 2]
    assert written_plan(plans[0]) == written_plan(plans[1])
    requires = {"t": ["x BETWEEN -100 AND 100"]}
    reports = [sv.verify(q, requires=requires, counterexamples=0) for q in (one, two)]
    assert [r.verdict for r in reports] == ["proved", "proved"]


@pytest.mark.parametrize("to", ["int8", "int16", "int32"])
def test_a_plan_from_outside_raises_past_the_type(to):
    """Any producer's Substrait plan with the one cast: the model gives the type's largest value
    and raises one above it."""
    top = ibis.dtype(to).bounds.upper
    plan = to_substrait_json(T.select(r=T.x.cast(to)))

    def values(x: float) -> list[tuple]:
        return lean_values(json.dumps(inline_tables(json.loads(plan), {"t": [{"x": x}]})))

    assert values(float(top)) == [(top,)]
    with pytest.raises(LeanRaised):
        values(top + 1.0)


def test_a_lists_elements_are_checked():
    t = ibis.table({"l": "array<float64>"}, name="t")
    report = sv.verify(t.select(r=t.l.cast("array<int16>")), counterexamples=0)
    assert set(kinds(report)) == {"cast out of range"}
    assert any("INT16" in e.expr for e in report.errors), report.errors


@pytest.mark.parametrize("to", ["int8", "int16", "int32"])
def test_try_cast_gives_null_past_the_type(to):
    top = ibis.dtype(to).bounds.upper
    values = [float(top), top + 1.0, float("nan"), float("inf"), -top - 1.0, -top - 2.0]
    plan = json.loads(to_substrait_json(T.select(r=T.x.try_cast(to))))
    rows = {"t": [{"x": v} for v in values]}
    got = lean_values(json.dumps(inline_tables(plan, rows)))
    assert got == [(top,), (None,), (None,), (None,), (-top - 1,), (None,)]


@pytest.mark.parametrize(
    "value", ["round(x)", "n", "CAST(n AS DECIMAL(19, 0))"], ids=["double", "integer", "decimal"]
)
def test_one_hint_for_a_value_that_may_leave_the_type(value):
    """Ruling 542, R6: the bound first, a wider type second, a change of the query last."""
    report = sv.verify(
        f"SELECT CAST({value} AS SMALLINT) AS r FROM t",
        tables={"t": ibis.schema({"x": "!float64", "n": "!int64"})},
        on_inferred="off",
        counterexamples=0,
    )
    [issue] = [e for e in report.errors if e.kind == "cast out of range"]
    assert issue.hint is not None
    assert issue.hint.startswith("the value may leave SMALLINT (-32768 to 32767): state ")
    assert issue.hint.endswith(
        ", or cast to a wider type that the bound fits. To keep rows outside the range, give "
        "them NULL with `CASE WHEN x BETWEEN -32768 AND 32767 THEN … END`, or clamp them with "
        "`least(greatest(x, -32768), 32767)`, which also turns NULL into -32768"
    )


@pytest.mark.parametrize("name", RANGES)
def test_the_bound_the_hint_names_proves_the_cast(name):
    query = f"SELECT CAST(floor(x) AS {name}) AS r FROM t"
    report = verify(query)
    assert report.suggested_requires["t"], report.errors
    again = sv.verify(query, tables={"t": T}, requires=report.suggested_requires, counterexamples=0)
    assert again.verdict == "proved", again


@pytest.mark.parametrize(
    ("expr", "got"),
    [
        (
            "CASE WHEN x BETWEEN -32768 AND 32767 THEN CAST(floor(x) AS SMALLINT) END",
            [3, None, None, None],
        ),
        ("CAST(floor(least(greatest(x, -32768), 32767)) AS SMALLINT)", [3, 32767, 32767, -32768]),
        ("CAST(floor(least(greatest(x, 0), 1000000)) AS INTEGER)", [3, 40000, 1000000, 0]),
    ],
)
def test_the_ways_on_are_proved_and_run(expr, got):
    """`CASE` gives NULL for what doesn't fit. A clamp gives NaN the upper end and NULL the lower
    one, since `greatest` skips a NULL."""
    report = sv.verify(
        f"SELECT {expr} AS r FROM t",
        tables={"t": ibis.schema({"x": "float64"})},
        counterexamples=0,
    )
    assert report.verdict == "proved", report.errors
    con = sv.connect()
    con.put("t", pa.table({"x": [3.7, 40000.0, float("nan"), None]}))
    assert report.run(con, "duckdb").column("r").to_pylist() == got


def test_a_rounded_mean_that_may_leave_the_type_is_an_error_on_duckdb():
    """The exact mean of 0.7s gives 32767 and DuckDB's, a little above, 32768 (#5309)."""
    from test_duckdb_own_verdict import _sevens, _verified

    report = _verified("CAST(ceil(a * 46810) AS SMALLINT)")
    assert kinds(report) == ["own_raise"], report.errors
    con = sv.connect()
    con.put("t", _sevens())
    with warnings.catch_warnings(), pytest.raises(Exception, match=STOPS):
        warnings.simplefilter("ignore")
        report.run(con, "duckdb", unverified=True)
    kept = _verified("CAST(ceil(least(a, 0.7) * 46810) AS SMALLINT)")
    assert kept.verdict == "proved", kept.errors
