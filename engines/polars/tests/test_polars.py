"""Polars against DuckDB and against Lean's `Rel.eval`.

Polars runs the plan Lean writes back out (`written_plan`, and the delta plans
of `--delta`). Results must agree with DuckDB, the oracle, as bags and with Lean
exactly, row order included: the translator keeps `Rel.eval`'s list order,
which is what makes `FetchRel` and windows meaningful.
"""

import datetime as dt
import json
import math
from decimal import Decimal
from pathlib import Path

import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import sverify as sv
from _pipelines import integer_powers
from _repo import ROOT
from _zero import one_zero
from sverify._fired import fired_check
from sverify._lean_eval import inline_tables, lean_rows, lean_values
from sverify.engine import (
    connect,
    plan_json,
    put_table,
    read_tables,
    run_checker,
    run_plan,
    substrait_json,
    written_plan,
)
from sverify.engines import ENGINES
from sverify.engines.plan import delta_plans
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import WEIGHT, IncrementalView
from sverify.io import Changes
from sverify.sql import Unsupported
from sverify.testing import canonical, duckdb_sql
from sverify_dev.examples import PIPELINES, create_tables
from sverify_polars import engine as polars_engine
from test_numeric import DOUBLES, INT_QUERIES, MIN, F
from test_numeric import PIPELINES as NUMERIC_PIPELINES
from test_numeric import R as NUMERIC_R
from test_numeric import values as numeric_values
from test_rewrites import QUERIES as REWRITE_QUERIES
from test_rewrites import R, S
from test_sql import EVENTS, interval_queries, lean_on
from test_windows import QUERIES as WINDOW_QUERIES
from test_windows import SCHEMA as WINDOW_SCHEMA

#: The repository's golden fixtures; absent when the tests run against a wheel.
FIXTURES = sorted((ROOT / "tests" / "fixtures").glob("*.json"))
SETTINGS = settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)


def rows_of(table: pa.Table) -> list[tuple]:
    return [tuple(r.values()) for r in table.to_pylist()]


def on_both(con, plan: str) -> tuple[list[tuple], list[tuple]]:
    """The plan's rows on DuckDB, the oracle, and on Polars."""
    return rows_of(run_plan(con, plan, "duckdb")), rows_of(run_plan(con, plan, "polars"))


# --- Golden fixtures -------------------------------------------------------


def expected(fixture: Path) -> tuple[int, list[str]]:
    """Exit code and rendered rows of a golden `.expected` file."""
    lines = fixture.with_suffix(".expected").read_text().splitlines()
    code = int(lines[-1].removeprefix("[exit ").removesuffix("]"))
    start = next((i for i, x in enumerate(lines) if x.startswith("rows (")), None)
    rows = [] if start is None else [x.strip() for x in lines[start + 1 : -1]]
    return code, rows


def render(v: object) -> str:
    """`Value.render` for the values in virtual tables."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, str):
        return json.dumps(v)
    return str(v)


def arrow_type(t: dict) -> pa.DataType:
    if any(k in t for k in ("i8", "i16", "i32", "i64")):
        return pa.int64()
    if "fp64" in t or "fp32" in t:
        return pa.float64()
    if "string" in t:
        return pa.string()
    if "bool" in t:
        return pa.bool_()
    if "precisionTimestamp" in t or "timestamp" in t:
        return pa.timestamp("us")
    if "date" in t:
        return pa.date32()
    raise AssertionError(f"no test data for {t}")


T0 = dt.datetime(2024, 1, 1)
POOLS = {
    pa.int64(): [0, 1, 2, 3, -1, 40],
    pa.float64(): [0.0, -0.0, 0.5, 1.5, -9999.0, math.nan, -math.nan, math.inf, -math.inf],
    pa.string(): ["ada", "bob", "cy"],
    pa.bool_(): [True, False],
    pa.timestamp("us"): [T0 + dt.timedelta(seconds=s) for s in (0, 30, 60, 90, 120)],
    pa.date32(): [dt.date(2024, 1, d) for d in (1, 2, 3)],
}


def table_schemas(plan: dict) -> dict[str, pa.Schema]:
    found: dict[str, pa.Schema] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "namedTable" in node:
                s = node["baseSchema"]
                found[".".join(node["namedTable"]["names"])] = pa.schema(
                    [
                        (n, arrow_type(t))
                        for n, t in zip(s["names"], s["struct"]["types"], strict=True)
                    ]
                )
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan)
    return found


def distinct(v: object) -> object:
    """Values as the model tells them apart (-0.0 from 0.0, -NaN from NaN)."""
    return (repr(v), math.copysign(1.0, v)) if isinstance(v, float) else repr(v)


@st.composite
def table_data(draw, schema: pa.Schema) -> pa.Table:
    """Rows whose every column is free of repeats (one NULL at most), so no
    window ORDER BY ties and the result is determined."""
    n = draw(st.integers(0, min(len(POOLS[f.type]) + 1 for f in schema)))
    cols = {}
    for f in schema:
        pool = [*POOLS[f.type], None]
        vals = draw(st.lists(st.sampled_from(pool), min_size=n, max_size=n, unique_by=distinct))
        cols[f.name] = pa.array(vals, type=f.type)
    return pa.table(cols, schema=schema)


def same_bag(a: list[tuple], b: list[tuple]) -> bool:
    return canonical(a) == canonical(b)


#: Accepted fixtures Polars refuses: overflow SATURATE, which it doesn't run.
POLARS_REFUSES = {"option_overflow_saturate"}


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda p: p.stem)
@SETTINGS
@given(data=st.data())
def test_golden_fixtures(fixture, data):
    code, rows = expected(fixture)
    source = fixture.read_text()
    if code != 0:
        with pytest.raises(ValueError, match="refuses the plan"):
            written_plan(source)
        return
    plan = written_plan(source)
    schemas = table_schemas(json.loads(plan))
    if not schemas:
        # Only virtual tables: Lean evaluated it for the golden file.
        got = rows_of(polars_engine.run(plan, {}))
        assert [f"({', '.join(map(render, r))})" for r in got] == rows
        return
    con = connect()
    tables = {t: data.draw(table_data(s)) for t, s in schemas.items()}
    for t, table in tables.items():
        put_table(con, t, table)
    if fixture.stem in POLARS_REFUSES:
        with pytest.raises(polars_engine.Unsupported, match="SATURATE"):
            run_plan(con, plan, "polars")
        return
    pl_rows = rows_of(run_plan(con, plan, "polars"))
    try:
        duck = rows_of(run_plan(con, plan, "duckdb"))
    except Unsupported:
        pass  # DuckDB's lowering refuses the plan: Lean's rows below decide.
    else:
        assert same_bag(duck, pl_rows)
    if all(f.type == pa.int64() for s in schemas.values() for f in s):
        inlined = inline_tables(json.loads(plan), {t: rows_of(x) for t, x in tables.items()})
        assert lean_rows(json.dumps(inlined)) == pl_rows


# --- Queries the other suites check against Lean ---------------------------

small = st.one_of(st.none(), st.integers(-3, 3))


def lean_and_polars(con, sql: str, rows: dict[str, list[tuple]]) -> tuple[list, list]:
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    inlined = inline_tables(json.loads(plan), rows)
    return lean_rows(json.dumps(inlined)), rows_of(run_plan(con, plan, "polars"))


@pytest.mark.parametrize("sql", WINDOW_QUERIES)
@SETTINGS
@given(rows=st.lists(st.tuples(small, small, small), max_size=10, unique_by=lambda r: (r[0], r[1])))
def test_windows_match_lean_in_order(sql, rows):
    con = connect()
    con.create("r", WINDOW_SCHEMA, rows)
    lean, polars = lean_and_polars(con, sql, {"r": rows})
    assert lean == polars
    assert same_bag(rows_of(duckdb_sql(con, sql)), polars)


@pytest.mark.parametrize("sql", REWRITE_QUERIES)
@SETTINGS
@given(
    r=st.lists(st.tuples(small, small, small), max_size=8),
    s=st.lists(st.tuples(small, small), max_size=5),
)
def test_rewrites_match_lean_in_order(sql, r, s):
    con = connect()
    con.create("r", R, r)
    con.create("s", S, s)
    lean, polars = lean_and_polars(con, sql, {"r": r, "s": s})
    assert lean == polars
    assert same_bag(rows_of(duckdb_sql(con, sql)), polars)


# --- Delta plans -------------------------------------------------------------

names = st.sampled_from(["ada", "bob", "cy", None])
orders_row = st.tuples(st.integers(0, 5), names, st.one_of(st.none(), st.integers(0, 40)))
customers_row = st.tuples(names, st.sampled_from(["Paris", "Rome", None]))
weights = st.sampled_from([1, -1, 2])


def with_weights(rows: list[tuple], ws: list[int], schema: pa.Schema) -> pa.Table:
    full = pa.schema([*schema, pa.field(WEIGHT, pa.int64())])
    return pa.Table.from_pylist(
        [dict(zip(full.names, (*r, w), strict=True)) for r, w in zip(rows, ws, strict=False)],
        schema=full,
    )


@pytest.mark.parametrize("name", PIPELINES)
@SETTINGS
@given(data=st.data())
def test_delta_plans_agree(name, data):
    """Every delta term on arbitrary change tables (weights included), on both
    engines."""
    con = connect()
    create_tables(
        con,
        data.draw(st.lists(orders_row, max_size=5)),
        data.draw(st.lists(customers_row, max_size=4)),
    )
    plan = to_substrait_json(PIPELINES[name])
    for t, row in [("orders", orders_row), ("customers", customers_row)]:
        rows = data.draw(st.lists(row, max_size=4))
        ws = data.draw(st.lists(weights, min_size=len(rows), max_size=len(rows)))
        put_table(con, t + "$delta", with_weights(rows, ws, con._arrow[t].schema))
    deltas = delta_plans(plan)
    assert deltas
    for d in deltas:
        assert set(read_tables(json.loads(d))) <= {
            "orders",
            "customers",
            "orders$delta",
            "customers$delta",
        }
        duck, pl_rows = on_both(con, d)
        assert same_bag(duck, pl_rows)


@pytest.mark.slow
@pytest.mark.parametrize("name", PIPELINES)
@SETTINGS
@given(data=st.data())
def test_polars_view_matches_duckdb_view(name, data):
    """The same batches maintained by each engine give the same view."""
    orders = data.draw(st.lists(orders_row, max_size=6))
    customers = data.draw(st.lists(customers_row, max_size=4))
    views = {}
    for engine in ENGINES:
        con = connect()
        create_tables(con, orders, customers)
        views[engine] = IncrementalView(con, PIPELINES[name], "v", engine=engine)  # type: ignore[arg-type]
    for _ in range(data.draw(st.integers(1, 3))):
        changes = {
            t: Changes(
                inserts=data.draw(
                    st.lists(orders_row if t == "orders" else customers_row, max_size=3)
                )
            )
            for t in views["polars"].tables
        }
        for view in views.values():
            view.apply(changes)
            assert view.rows() == view.recompute()
        assert views["polars"].rows() == views["duckdb"].rows()


# --- Semantic traps ------------------------------------------------------------


def polars_rows(con, sql: str) -> list[tuple]:
    # The reference's semantics, and the model's integer `power`: Polars
    # against the model.
    plan = integer_powers(json.loads(substrait_json(con, sql, "portable")))
    return rows_of(run_plan(con, written_plan(json.dumps(plan)), "polars"))


def test_null_join_keys_never_match():
    con = connect()
    con.create("r", R, [(1, None, 0), (2, 5, 0)])
    con.create("s", S, [(None, 7), (5, 8)])
    inner = "SELECT r.a, s.d FROM r JOIN s ON r.b = s.b"
    left = "SELECT r.a, s.d FROM r LEFT JOIN s ON r.b = s.b"
    assert polars_rows(con, inner) == [(2, 8)]
    assert polars_rows(con, left) == [(1, None), (2, 8)]
    for sql in (inner, left):
        lean, polars = lean_and_polars(
            con, sql, {"r": [(1, None, 0), (2, 5, 0)], "s": [(None, 7), (5, 8)]}
        )
        assert lean == polars


def test_left_join_keeps_lean_order():
    """Each left row in place: its matches in right order, or one padded row."""
    con = connect()
    r = [(1, 1, 0), (2, 9, 0), (3, 1, 0)]
    s = [(1, 20), (1, 10)]
    con.create("r", R, r)
    con.create("s", S, s)
    sql = "SELECT r.a, s.d FROM r LEFT JOIN s ON r.b = s.b AND s.d > 0"
    assert polars_rows(con, sql) == [(1, 20), (1, 10), (2, None), (3, 20), (3, 10)]


def test_float_join_keys_have_one_zero_and_one_nan():
    """As the float codes have it: NaN matches NaN, and -0.0 matches 0.0."""
    con = connect()
    schema = ibis.schema({"k": "float64", "v": "int64"})
    con.create("a", schema, [(math.nan, 1), (-0.0, 2), (0.0, 3), (None, 4)])
    con.create("b", schema, [(math.nan, 10), (0.0, 30), (None, 40)])
    sql = "SELECT a.v, b.v AS w FROM a JOIN b ON a.k = b.k"
    duck, pl_rows = on_both(con, written_plan(substrait_json(con, sql, semantics="duckdb")))
    assert pl_rows == [(1, 10), (2, 30), (3, 30)]
    assert same_bag(duck, pl_rows)


def test_three_valued_logic_in_filters():
    con = connect()
    rows = [(a, b, 0) for a in (None, -1, 1) for b in (None, -1, 1)]
    con.create("r", R, rows)
    cases = {
        # NOT (NULL AND FALSE) = TRUE keeps the row; NOT (NULL AND TRUE) = NULL drops it.
        "SELECT a, b FROM r WHERE NOT (a > 0 AND b > 0)": [
            (None, -1),
            (-1, None),
            (-1, -1),
            (-1, 1),
            (1, -1),
        ],
        "SELECT a, b FROM r WHERE a > 0 OR b > 0": [
            (None, 1),
            (-1, 1),
            (1, None),
            (1, -1),
            (1, 1),
        ],
        "SELECT a, b FROM r WHERE NOT (a > 0 OR b > 0)": [(-1, -1)],
    }
    for sql, want in cases.items():
        assert polars_rows(con, sql) == want, sql
        assert lean_and_polars(con, sql, {"r": rows})[0] == want, sql
        assert same_bag(rows_of(duckdb_sql(con, sql)), want), sql


@pytest.mark.parametrize(
    "direction", ["ASC NULLS FIRST", "ASC NULLS LAST", "DESC NULLS FIRST", "DESC NULLS LAST"]
)
def test_null_order_in_windows(direction):
    con = connect()
    rows = [(1, 2, 0), (1, None, 1), (1, 0, 2), (2, None, 3), (None, 1, 4), (None, None, 5)]
    con.create("r", WINDOW_SCHEMA, rows)
    sql = (
        f"SELECT s, t, ROW_NUMBER() OVER (PARTITION BY s ORDER BY t {direction}) AS n,"
        f" LAG(v) OVER (PARTITION BY s ORDER BY t {direction}) AS p FROM r"
    )
    lean, polars = lean_and_polars(con, sql, {"r": rows})
    assert lean == polars
    assert same_bag(rows_of(duckdb_sql(con, sql)), polars)
    first = [r[1] for r in polars if r[0] == 1 and r[2] == 1]
    assert first == ([None] if "NULLS FIRST" in direction else [0 if "ASC" in direction else 2])


def test_float_window_order_has_one_zero_and_one_nan():
    """-inf < 0.0 < inf < NaN: -0.0 is 0.0 and -NaN is NaN, so they tie and
    keep their input order (DataFusion's total order would split them). The values stay
    raw (D31, #1461): the `-0.0` row is still `-0.0`."""
    con = connect()
    schema = ibis.schema({"x": "float64"})
    xs = [math.nan, 0.0, -math.inf, -0.0, math.inf, -math.nan, None]
    con.create("f", schema, [(x,) for x in xs])
    sql = "SELECT x, ROW_NUMBER() OVER (ORDER BY x ASC NULLS LAST) AS n FROM f"
    duck, pl_rows = on_both(con, written_plan(substrait_json(con, sql, semantics="duckdb")))
    assert repr(pl_rows) == repr(
        [
            (-math.inf, 1),
            (0.0, 2),
            (-0.0, 3),
            (math.inf, 4),
            (math.nan, 5),
            (math.nan, 6),
            (None, 7),
        ]
    )
    assert canonical(duck) == canonical(pl_rows)


def test_integer_overflow_raises():
    """Lean's integers are unbounded; a 64-bit engine must not wrap."""
    con = connect()
    big = 2**62
    con.create("r", R, [(big, big, -(2**63))])
    for sql in [
        "SELECT a + b AS x FROM r",
        "SELECT a * b AS x FROM r",
        "SELECT c - 1 AS x FROM r",
        "SELECT -c AS x FROM r",
    ]:
        with pytest.raises(polars_engine.IntegerOverflow):
            polars_rows(con, sql)
    assert polars_rows(con, "SELECT a + (b - 1) AS x FROM r") == [(2**63 - 1,)]


def test_timestamp_arithmetic_is_checked_too():
    con = connect()
    schema = ibis.schema({"ts": "timestamp"})
    con.create("t", schema, [(dt.datetime(2024, 1, 1),)])
    t = con.table("t")
    expr = t.select(x=t.ts + ibis.interval(seconds=90), d=t.ts - t.ts)
    pl_rows = rows_of(run_plan(con, written_plan(to_substrait_json(expr)), "polars"))
    assert pl_rows == [(dt.datetime(2024, 1, 1, 0, 1, 30), dt.timedelta(0))]


# --- Refusals ----------------------------------------------------------------------


def test_unwritten_plans_are_refused():
    """Plans as producers write them use constructs Lean rewrites away (`gt`, casts,
    `ReadRel.projection`, …); the translator refuses them instead of guessing."""
    con = connect()
    con.create("r", R, [])
    raw = substrait_json(con, "SELECT a FROM r WHERE a > 1", semantics="duckdb")
    with pytest.raises(polars_engine.Unsupported):
        polars_engine.to_lazy(raw, {"r": pa.table({"a": [1], "b": [1], "c": [1]})})


def test_a_streamed_aggregate_beside_a_list_is_refused():
    """A list per group puts the whole grouping on Polars's in-memory engine,
    whose double sums are Kahan's and whose variances its own, outside
    Polars's `sum_order` and `stat_algo` (#2411, #2507). Each alone in a
    grouping streams, and so does an ungrouped list's neighbour."""
    con = connect()
    con.create("t", ibis.schema({"k": "int64", "x": "float64"}), [(1, 1.0), (1, 3.0)])
    t = con.table("t")
    aggs = {
        "sum": (t.x.sum(), 4.0),
        "mean": (t.x.mean(), 2.0),
        "var": (t.x.var(), 2.0),
        "var_pop": (t.x.var(how="pop"), 1.0),
        "std": (t.x.std(), math.sqrt(2.0)),
        "std_pop": (t.x.std(how="pop"), 1.0),
    }
    for name, (agg, want) in aggs.items():
        beside = t.group_by("k").aggregate(l=t.x.collect(), s=agg)
        with pytest.raises(polars_engine.Unsupported, match="in-memory engine"):
            run_plan(con, written_plan(to_substrait_json(beside)), "polars")
        alone = t.group_by("k").aggregate(s=agg)
        [(_, got)] = rows_of(run_plan(con, written_plan(to_substrait_json(alone)), "polars"))
        assert math.isclose(got, want), name
        ungrouped = t.aggregate(l=t.x.collect(), s=agg)
        [(lst, got)] = rows_of(run_plan(con, written_plan(to_substrait_json(ungrouped)), "polars"))
        assert lst == [1.0, 3.0] and math.isclose(got, want), name


def test_strings_order_by_code_point():
    """`BinFn.lt` orders strings by code point, as SQL does (#1492)."""
    con = connect()
    con.create(
        "o", ibis.schema({"name": "string"}), [("ada",), ("b",), ("\U0001f600",), ("\uffff",)]
    )
    rows = polars_rows(con, "SELECT name FROM o WHERE name < 'b'")
    assert sorted(rows) == [("ada",)]


def test_unknown_function_is_refused():
    con = connect()
    create_tables(con)
    plan = json.loads(
        written_plan(
            substrait_json(con, "SELECT id FROM orders WHERE amount > 10", semantics="duckdb")
        )
    )
    fn = plan["extensions"][0]["extensionFunction"]
    fn["name"] = "sqrt"
    filt = plan["relations"][0]["root"]["input"]["project"]["input"]["filter"]
    filt["condition"] = {
        "scalarFunction": {
            "functionReference": fn["functionAnchor"],
            "arguments": [filt["condition"]["scalarFunction"]["arguments"][0]],
        }
    }
    with pytest.raises(polars_engine.Unsupported, match="sqrt"):
        polars_engine.to_lazy(plan, {"orders": con._arrow["orders"]})


def test_integer_sum_overflow_raises():
    """`SUM` of integers is exact in Lean; an engine that wraps around would
    give a wrong sum (`Issue.wraps`)."""
    con = connect()
    con.create("r", R, [(2**62, 1, 0), (2**62, 1, 0), (1, 2, 0)])
    with pytest.raises(polars_engine.IntegerOverflow):
        polars_rows(con, "SELECT b, SUM(a) AS s FROM r GROUP BY b")
    assert polars_rows(con, "SELECT b, SUM(a - 1) AS s FROM r GROUP BY b") == [
        (1, 2**63 - 2),
        (2, 0),
    ]


def test_checker_writes_what_polars_reads():
    """`--write` output is a fixed point of the round trip the translator relies on."""
    con = connect()
    con.create("r", WINDOW_SCHEMA, [])
    once = written_plan(substrait_json(con, WINDOW_QUERIES[-1], semantics="duckdb"))
    code, twice, err = run_checker(("--write",), once)
    assert code == 0, err
    assert json.loads(twice) == json.loads(once)


# --- Integer division, powers, rounding and runtime errors --------------------


@pytest.mark.parametrize("sql", INT_QUERIES)
@SETTINGS
@given(rows=st.lists(st.tuples(small, small), max_size=8))
def test_integer_functions_match_lean_in_order(sql, rows):
    con = connect()
    con.create("r", NUMERIC_R, rows)
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    inlined = inline_tables(json.loads(plan), {"r": rows})
    polars = rows_of(run_plan(con, plan, "polars"))
    assert lean_values(json.dumps(inlined)) == polars
    assert same_bag(rows_of(duckdb_sql(con, sql)), polars)


def test_rounding_matches_duckdb_bit_for_bit():
    """Halves away from zero, `CEIL(-0.5)` is 0.0, NaN and ±∞ stay."""
    con = connect()
    xs = [*DOUBLES, -0.0, -0.4, math.nan, math.inf, -math.inf, None]
    con.create("r", F, [(x,) for x in xs])
    for sql in [
        "SELECT f, floor(f) AS x, ceil(f) AS y, round(f) AS z FROM r",
        "SELECT f, power(f, 2.0) AS p FROM r",
        # A zero divisor raises (`on_division_by_zero` = ERROR).
        "SELECT f, f / 10.0 AS x, CASE WHEN f <> 0 THEN 3.0 / f END AS y FROM r",
    ]:
        duck, pl_rows = on_both(con, written_plan(substrait_json(con, sql, semantics="duckdb")))
        if "/" in sql:
            # Polars divides by a constant through its reciprocal (PL-3): the
            # reference's division is within 2 ulps there (#444).
            for a, b in zip(duck, pl_rows, strict=True):
                for x, y in zip(a, b, strict=True):
                    assert (x is None) == (y is None), sql
                    if x is not None and math.isfinite(x):
                        assert abs(x - y) <= 2 * math.ulp(x), sql
                    elif x is not None:
                        assert repr(x) == repr(y), sql
        else:
            assert one_zero(duck) == one_zero(pl_rows), sql


def test_round_to_digits_matches_duckdb_bit_for_bit():
    """`round(x, d)` is DuckDB's (#335)."""
    con = connect()
    xs = [*DOUBLES, -0.0, -0.4, 521924.88982515107, 1e308, math.nan, math.inf, -math.inf, None]
    con.create("r", F, [(x,) for x in xs])
    sql = "SELECT f, round(f, 1) AS x, round(f, 22) AS w FROM r"
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    duck = rows_of(run_plan(con, plan, "duckdb"))
    assert one_zero(rows_of(run_plan(con, plan, "polars"))) == one_zero(duck)
    # Polars is exact for 0 ≤ d ≤ 22 only; other digits are refused
    # (polars-round-digits, #1270).
    for d in (-1, -5, -400, 23, 400):
        plan = written_plan(substrait_json(con, f"SELECT round(f, {d}) AS y FROM r", "duckdb"))
        with pytest.raises(polars_engine.Unsupported, match="polars-round-digits"):
            run_plan(con, plan, "polars")


def test_a_floored_double_casts_to_bigint_and_nan_and_overflow_refuse():
    con = connect()
    con.create("r", F, [(x,) for x in DOUBLES])
    sql = "SELECT f, CAST(floor(f) AS BIGINT) AS i FROM r"
    duck, pl_rows = on_both(con, written_plan(substrait_json(con, sql, "portable")))
    assert duck == pl_rows
    con.create("r", F, [(1.0,), (math.nan,)])
    with pytest.raises(polars_engine.BadCast):
        polars_rows(con, sql)
    con.create("r", F, [(2.0**63,)])
    with pytest.raises(polars_engine.BadCast):
        polars_rows(con, sql)


@pytest.mark.parametrize(
    ("sql", "error"),
    [
        ("SELECT a // b AS q FROM r WHERE a = 5", polars_engine.DivisionByZero),
        ("SELECT a % b AS q FROM r WHERE a = 5", polars_engine.DivisionByZero),
        # `%` of doubles: refused before it runs (polars-double-modulus, #1270).
        ("SELECT a % CAST(b AS DOUBLE) AS q FROM r WHERE a = 5", polars_engine.Unsupported),
        ("SELECT a // b AS q FROM r WHERE b = -1", polars_engine.Overflow),
        ("SELECT power(a, 2) AS p FROM r WHERE b = -1", polars_engine.Overflow),
        ("SELECT power(a, b) AS p FROM r WHERE b = -1", polars_engine.NegativeExponent),
        # An unused column is still computed.
        ("SELECT a FROM (SELECT a, a % b AS q FROM r)", polars_engine.DivisionByZero),
        # Wrapping, which an engine may do silently.
        ("SELECT a - 1 AS x FROM r WHERE b = -1", polars_engine.IntegerOverflow),
        ("SELECT -a AS x FROM r WHERE b = -1", polars_engine.IntegerOverflow),
    ],
)
def test_runtime_errors_raise(sql, error):
    con = connect()
    con.create("r", NUMERIC_R, [(5, 0), (MIN, -1), (7, 2)])
    with pytest.raises(error):
        polars_rows(con, sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CASE WHEN b <> 0 THEN a // b END AS q FROM r",
        "SELECT a // NULLIF(b, 0) AS q, a % NULLIF(b, 0) AS m FROM r",
        "SELECT a // b AS q FROM r WHERE b > 0",
        "SELECT CASE WHEN b > 0 THEN power(a, b) ELSE 0 END AS p FROM r WHERE a = 7",
    ],
)
def test_guarded_operations_do_not_raise(sql):
    """A `CASE` branch counts only on the rows that take it, and a filter's
    rows are the only ones a later projection sees."""
    con = connect()
    # Lean prints integers of magnitude 2^63 as double codes, so not MIN itself.
    rows = [(5, 0), (-7, 2), (7, -2), (None, 0), (MIN + 1, 1)]
    con.create("r", NUMERIC_R, rows)
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    polars = rows_of(run_plan(con, plan, "polars"))
    assert lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows}))) == polars


@pytest.mark.parametrize("i", range(len(NUMERIC_PIPELINES)))
@SETTINGS
@given(rows=st.lists(st.tuples(numeric_values, numeric_values), max_size=6))
def test_polars_fails_only_where_reported(i, rows):
    """Polars raises an error only where `Rel.mayIssues` reports one (and
    `IntegerOverflow` only where it warns of wrapping). When neither Polars
    nor DuckDB running the same plan fails and nothing wraps, they agree (Ibis's
    own DuckDB SQL is no oracle here: its `//` truncates)."""
    expr = NUMERIC_PIPELINES[i]
    report = sv.verify(expr, on_inferred="off")
    con = connect()
    put_table(
        con,
        "t",
        pa.table(
            {
                "qty": pa.array([q for q, _ in rows], pa.int64()),
                "n": pa.array([n for _, n in rows], pa.int64()),
                "amount": pa.array([1.0 for _ in rows], pa.float64()),
            }
        ),
    )
    plan = written_plan(to_substrait_json(expr))
    try:
        polars = rows_of(run_plan(con, plan, "polars"))
    except polars_engine.IntegerOverflow:
        assert any("overflow" in i.kind for i in report.issues)
        return
    except polars_engine.RuntimeIssue as e:
        assert report.errors, f"Polars failed ({e}) but no error was reported"
        return
    try:
        duck = rows_of(run_plan(con, plan, "duckdb"))
    except Exception:  # noqa: BLE001 - DuckDB raises on more rows (`Rel.loose`)
        return

    doubles = [t.is_floating() for t in expr.schema().values()]

    def numbers(rows: list[tuple]) -> list[tuple]:
        # Ibis types `qty ** n` as a double; an engine may give an integer there.
        # Integer columns stay exact: a float would merge 2**63-1 and 2**63-2.
        return [
            tuple(
                float(v) if is_double and type(v) is int else v
                for v, is_double in zip(r, doubles, strict=True)
            )
            for r in rows
        ]

    assert same_bag(numbers(duck), numbers(polars))


@pytest.mark.parametrize("name", ["lag_gap", "before_constant"])
def test_timestamp_differences_compare_with_intervals(name):
    """#65: Polars compares a Duration with an interval literal, not a Datetime."""
    con = connect()
    put_table(con, "events", EVENTS)
    plan = written_plan(plan_json(con, interval_queries(con.table("events"))[name]))
    lean = lean_on(json.loads(plan), {"events": EVENTS})
    got = run_plan(con, plan, "polars")
    assert canonical([tuple(r.values()) for r in got.to_pylist()]) == canonical(lean)


def test_greatest_and_least_of_many_columns_run_in_one_pick():
    # #340: a chain of GREATEST pairs as nested `when`s reads the whole chain
    # at each step, exponential in the columns. As one pick over the values,
    # 20 columns run at once, as DuckDB runs the same written plan, NaN, -0.0
    # and NULLs included.
    import time

    from sverify_duckdb.sql import lift_duckdb as lift

    values = [None, 0.0, -0.0, 1.5, math.inf, -math.inf, math.nan]
    cols = {f"c{i}": pa.array(values[i % 7 :] + values[: i % 7], pa.float64()) for i in range(20)}
    table = pa.table(cols)
    con = connect()
    put_table(con, "t", table)
    names = ", ".join(cols)
    sql = f"SELECT GREATEST({names}) AS g, LEAST({names}) AS l FROM t"
    schema = {"t": ibis.Schema.from_pyarrow(table.schema)}
    plan = written_plan(json.dumps(lift(sql, schema, "duckdb").plan))
    start = time.monotonic()
    got = run_plan(con, plan, "polars")
    assert time.monotonic() - start < 10
    key = [["nan" if isinstance(v, float) and math.isnan(v) else repr(v) for v in r.values()]
           for r in got.to_pylist()]  # fmt: skip
    want = [["nan" if isinstance(v, float) and math.isnan(v) else repr(v) for v in r.values()]
            for r in run_plan(con, plan, "duckdb").to_pylist()]  # fmt: skip
    assert key == want


def test_a_window_sum_of_both_infinities_raises_as_a_groups_does():
    """A window `SUM` or `AVG` whose frame holds `+inf` and `-inf` is NaN in
    `Rel.eval`, a domain issue (D37) that the checker reports for a window
    as for a grouped aggregate (`Rel.HasIssue`'s window arm). An unverified
    run raises it on both engines, as a group's (#4492 Y6)."""
    import math

    import ibis
    import pyarrow as pa
    from ibis import _

    import sverify as sv

    con = sv.connect()
    con.put("t", pa.table({"i": [0, 1, 2], "x": [1.0, math.inf, -math.inf]}))
    t = con.table("t")
    w = ibis.window(order_by=t.i, preceding=1, following=0)
    report = sv.verify(
        t.mutate(s=t.x.mean().over(w)).order_by("i"), requires={"t": [_.i.notnull()]}
    )
    with pytest.raises(Exception, match="domain error"):
        report.run(con, "duckdb", unverified=True)
    with pytest.raises(polars_engine.DomainError, match=r"\+inf and -inf would make a NaN"):
        report.run(con, "polars", unverified=True)


def test_aggregates_group_by_computed_keys():
    """sverify's Polars aggregate groups by computed key columns (`__sv_g0`,
    …), never by an input column as it is. PL-14: on Polars 2.1.0's streaming
    engine, `group_by` on one plain input column over a one-row frame whose
    value is NULL gives `var(ddof=0)` and `std(ddof=0)` 0.0 where the
    reference is NULL; a computed key gives NULL. A translation that grouped
    by the raw column would need a count check in `NativeAgg`."""
    con = connect()
    put_table(
        con, "t", pa.table({"g": pa.array([0], pa.int64()), "x": pa.array([None], pa.float64())})
    )
    sql = "SELECT g, var_pop(x) AS v, stddev_pop(x) AS s FROM t GROUP BY g"
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    lf = polars_engine.to_lazy(plan, {"t": con._arrow["t"]})
    by = [line for line in lf.explain().splitlines() if "AGGREGATE" in line or " BY [" in line]
    keys = [line.split(" BY [", 1)[1] for line in by if " BY [" in line]
    assert keys, lf.explain()
    assert all(k.startswith('col("__sv_g') for k in keys), keys
    assert rows_of(run_plan(con, plan, "polars")) == [(0, None, None)]


@pytest.mark.parametrize(
    "xs", [[math.nan], [None, math.nan], [math.nan, 1.0]], ids=["nan", "null-nan", "nan-one"]
)
def test_variance_of_a_nan_through_the_written_plan(xs):
    """A group whose values hold a NaN: the population variance and deviation
    are NaN, as `varOf` gives, from Polars's own `var` and `std`
    (polars-var-pop-one-nan-2), and a sample of one stays NULL."""
    con = connect()
    t = pa.table({"g": pa.array([1] * len(xs), pa.int64()), "x": pa.array(xs, pa.float64())})
    put_table(con, "t", t)
    sql = "SELECT g, var_pop(x) AS vp, stddev_pop(x) AS sp, var_samp(x) AS vs FROM t GROUP BY g"
    plan = written_plan(substrait_json(con, sql))
    ((g, vp, sp, vs),) = [tuple(r.values()) for r in run_plan(con, plan, "polars").to_pylist()]
    assert g == 1 and math.isnan(vp) and math.isnan(sp)
    assert (vs is None) == (len([x for x in xs if x is not None]) == 1)
    ((_, lvp, lsp, lvs),) = lean_on(json.loads(plan), {"t": t})
    assert math.isnan(lvp) and math.isnan(lsp) and (lvs is None) == (vs is None)


@pytest.mark.parametrize("grouped", [False, True], ids=["ungrouped", "grouped"])
def test_variance_of_finite_values_that_polars_makes_nan_is_refused(grouped):
    """polars-var-bound: over 100000 values of 1e308 the streaming kernel
    returns NaN (the reference: 0.0, and no NaN from finite values). The
    ungrouped plan raises `VarianceNaN`, the engine's limit, with or without
    guards, as `SubnormalDivisor` does for a division; grouped by a constant key
    the kernel gives the reference's 0.0 at every size. At 100,000 values the
    ungrouped kernel gives NaN on the default thread count and on one thread
    (`POLARS_MAX_THREADS=1`, read when Polars is imported), so the test holds on both;
    smaller sizes depend on the thread count (polars-var-bound)."""
    n = 100_000
    con = connect()
    t = pa.table({"g": pa.array([1] * n, pa.int64()), "x": pa.array([1e308] * n, pa.float64())})
    put_table(con, "t", t)
    sql = (
        "SELECT g, var_pop(x) AS vp FROM t GROUP BY g"
        if grouped
        else ("SELECT var_pop(x) AS vp FROM t")
    )
    plan = written_plan(substrait_json(con, sql))
    tables = {"t": con._arrow["t"]}
    for guards in (True, False):
        if grouped:  # a constant key gives 0.0 at every size: nothing to refuse
            assert polars_engine.run(plan, tables, guards=guards)["vp"].to_pylist() == [0.0]
        else:
            with pytest.raises(polars_engine.VarianceNaN):
                polars_engine.run(plan, tables, guards=guards)


@pytest.mark.parametrize("desc", [False, True], ids=["asc", "desc"])
@pytest.mark.parametrize(("bits", "preceding", "following"), [
    *((bits, *frame) for bits in (8, 32, 64) for frame in ((1, 0), (0, 1), (1, 1))),
    (8, 128, 0), (8, 0, 200),  # past the key's type: DuckDB adds in the offset's
])  # fmt: skip
@pytest.mark.parametrize("value", ["int", "bool", "count", "decimal", "tz", "ns"])
def test_a_range_frames_guard_raises_where_duckdb_does(value, bits, preceding, following, desc):
    """Polars computes a frame's bound in 128 bits, so the guard is what stops it where the
    bound leaves the key's type (#5721, polars-range-frame-bound): in memory and streaming,
    where DuckDB and the reference raise. Elsewhere all four give the same rows."""
    kinds = {"decimal": "decimal(10, 2)", "tz": "timestamp('UTC')", "ns": "timestamp(9)"}
    r = ibis.table(
        {"g": "int64", "k": f"int{bits}", "i": "int64", "b": "boolean", **kinds}, name="r"
    )
    w = ibis.range_window(
        group_by="g",
        order_by=ibis.desc("k") if desc else "k",
        preceding=preceding,
        following=following,
    )
    x = {"int": r.i.min(), "bool": r.b.min(), "count": r.count()}
    x |= {"decimal": r.decimal.sum(), "tz": r.tz.max(), "ns": r.ns.min()}
    x = x[value].over(w)
    plan = written_plan(to_substrait_json(r.select("g", "k", x=x)))

    def plain(v):  # Lean gives a timestamp as its count since 1970
        if not isinstance(v, dt.datetime):
            return v
        since = v.replace(tzinfo=dt.UTC) - dt.datetime(1970, 1, 1, tzinfo=dt.UTC)
        return since // dt.timedelta(microseconds=1) * (1000 if value == "ns" else 1)

    low, high = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    down, up = (following, preceding) if desc else (preceding, following)
    ordinary = [(1, 3, 5, True), (1, 4, None, False), (1, 4, 2, None), (1, None, 1, True)]
    fits = max(preceding, following) <= high
    for key, raises in ((low, fits and down > 0), (high, fits and up > 0), (0, False)):
        # One partition of ordinary keys, and one in which a row may overflow.
        rows = [*ordinary, (2, key, 7, True), (2, 5, 8, False), (2, None, 9, None)]
        records = [dict(zip("gkib", row, strict=True)) for row in rows]
        for i, row in enumerate(records):
            day = dt.datetime(2024, 1, 1 + i)
            row |= {"decimal": Decimal(i) / 4, "tz": day.replace(tzinfo=dt.UTC), "ns": day}
        rows = [tuple(row.values()) for row in records]
        table = pa.Table.from_pylist(records, r.schema().to_pyarrow())
        con = connect("duckdb")
        put_table(con, "r", table)
        lazy = polars_engine.to_lazy(plan, {"r": table})

        def in_memory(lazy=lazy):
            with polars_engine.raising_issues():
                kept = polars_engine._OPTIMIZATIONS
                return lazy.collect(engine="in-memory", optimizations=kept).rows()

        runs = {
            "duckdb": lambda con=con: rows_of(run_plan(con, plan, "duckdb")),
            "lean": lambda rows=rows: lean_values(
                json.dumps(inline_tables(json.loads(plan), {"r": rows}))
            ),
            "streaming": lambda con=con: rows_of(run_plan(con, plan, "polars")),
            "in-memory": in_memory,
        }
        if raises:
            said = "Overflow in a RANGE frame bound|Overflow in (addition|subtraction)"
            for name, run in runs.items():
                with pytest.raises(Exception, match="raised" if name == "lean" else said):
                    run()
            continue
        got = {
            name: sorted(((*row[:2], plain(row[2])) for row in run()), key=repr)
            for name, run in runs.items()
        }
        assert got["streaming"] == got["in-memory"] == got["duckdb"] == got["lean"], got


@pytest.mark.parametrize("width", [pa.int64(), pa.int32()], ids=str)
def test_the_lens_remainder_guard_raises_at_min_mod_neg_one(width):
    """Under `semantics="duckdb"` the lifted `a % b` carries the guard DuckDB's
    raise at `MIN % -1` needs (#2058): Polars runs it, at each width's own MIN;
    `(5, 0)` still raises the division by zero, and the other rows agree with
    Lean."""
    low = -(2 ** (width.bit_width - 1))
    sql = "SELECT a % b AS m FROM r"

    def run(rows):
        con = connect()
        cols = {k: pa.array([r[i] for r in rows], width) for i, k in enumerate("ab")}
        put_table(con, "r", pa.table(cols))
        plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
        return plan, lambda: rows_of(run_plan(con, plan, "polars"))

    _, go = run([(5, 2), (low, -1), (7, 2)])
    with pytest.raises(polars_engine.RuntimeIssue, match=r"MIN % -1"):
        go()
    _, go = run([(5, 0), (7, 2)])
    with pytest.raises(polars_engine.DivisionByZero) as fired:
        go()
    # A refresh holds the node for it (ruling 258, `sverify._fired`).
    assert fired_check(fired.value) == "division by zero"
    rows = [(5, 2), (-7, 2), (low + 1, -1), (None, 3), (4, None)]
    plan, go = run(rows)
    assert go() == lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows})))


def test_a_group_of_both_zeros_has_one_key_a_member_of_its_class():
    """Ruling 309 K2: grouping `[-0.0, 0.0]` on Polars gives one group, whose
    key is a zero, a member of the key's class, which the model admits
    (`Polars.key_zero_member`). The row `rel.keys`' `zero_sign` = `ONE_ZERO`
    rests on it (polars-join-float-keys)."""
    con = connect()
    con.create("r", ibis.schema({"x": "float64"}), [(-0.0,), (0.0,)])
    plan = written_plan(
        substrait_json(con, "SELECT x, COUNT(*) AS n FROM r GROUP BY x", "portable")
    )
    got = run_plan(con, plan, "polars").to_pylist()
    assert len(got) == 1 and got[0]["n"] == 2
    assert got[0]["x"] == 0.0
