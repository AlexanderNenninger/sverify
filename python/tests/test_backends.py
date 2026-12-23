"""Every Ibis operation the checker verifies runs on every engine.

Each `verified` case of the coverage harness (`sverify_dev.coverage`) runs on
random tables: on DuckDB as Ibis compiles it to DuckDB's SQL, and on Polars
and DuckDB as the plan Lean writes back out (`written_plan`) from the Ibis
producer's plan. The results agree as bags with DuckDB's own (except for the
cases of `coverage.NO_DUCKDB_SQL`), and Polars and DuckDB running the plan,
which both follow `Rel.eval`'s list order, agree row for row where the order
is part of the result (below a FETCH, a window or a sort). Where a FETCH takes
"the first rows" of an unsorted input DuckDB's own SQL may take others, and it
adds the doubles of a SUM or AVG in an order of its own, so there only the
plans' results are compared. The
Snowflake SQL is generated for every case too (and parsed).

The Spark SQL of every case runs on a local Spark session (`spark_session`,
one JVM for the whole test) and agrees with DuckDB, row for row where the
order is part of the result. Spark has no table row order, so its SQL leaves
ties and a `LIMIT`'s rows open (`to_sql`'s default `rows` for it).
"""

import datetime as dt
import json
import math
from decimal import Decimal

import duckdb
import pyarrow as pa
import pytest
import sqlglot
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from _snowflake import SNOWFLAKE, needs_snowflake
from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import (
    connect,
    put_table,
    run_plan,
    writer_plan,
    written_plan,
)
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import Unsupported, parse_plan
from sverify.sql import to_sql as plan_sql
from sverify.sql.core import Aggregate, Fetch, Rel, order_matters
from sverify.testing import canonical, duckdb_ibis
from sverify_dev import coverage
from sverify_polars import engine as polars_engine
from sverify_spark.dialect import SPARK

VERIFIED = [c for c in coverage.CASES if c.expected == "verified"]

#: Cases an engine refuses, with the reason (`sverify_dev.coverage` says why).
REFUSED = coverage.REFUSED

T0 = dt.datetime(2024, 2, 28, 23, 0)
STAMPS = [
    T0 + dt.timedelta(hours=h, minutes=m, microseconds=u)
    for h, m, u in [(0, 0, 0), (1, 30, 5), (49, 0, 999_999), (-24 * 400, 7, 1), (24 * 365, 59, 0)]
] + [dt.datetime(1969, 12, 31, 23, 59, 59, 999_999), dt.datetime(2021, 1, 3, 12)]

ints = st.one_of(st.none(), st.integers(-3, 6))
names = st.sampled_from([None, "ada", "bob", "", "a%b", "Émile", " cy "])
doubles = st.sampled_from([None, 0.0, -0.0, 0.5, 1.5, -2.25, 1e300, math.inf, -math.inf, math.nan])


@st.composite
def tables(draw) -> dict[str, pa.Table]:
    """Rows for `t` and `u`. Timestamps are distinct within `t`, so the window
    cases (ordered by `ts`) have no ties."""
    n = draw(st.integers(0, len(STAMPS)))
    ts = draw(st.lists(st.sampled_from(STAMPS), min_size=n, max_size=n, unique=True))
    t = {
        "id": draw(st.lists(ints, min_size=n, max_size=n)),
        "name": draw(st.lists(names, min_size=n, max_size=n)),
        "amount": draw(st.lists(doubles, min_size=n, max_size=n)),
        "qty": draw(st.lists(ints, min_size=n, max_size=n)),
        "ts": ts,
        "flag": draw(st.lists(st.sampled_from([None, True, False]), min_size=n, max_size=n)),
    }
    m = draw(st.integers(0, 4))
    u = {
        "name": draw(st.lists(names, min_size=m, max_size=m)),
        "region": draw(st.lists(st.sampled_from([None, "eu", "us"]), min_size=m, max_size=m)),
    }
    schema = {name: s.to_pyarrow() for name, s in coverage.T.schema().items()}
    nl = draw(st.integers(0, 4))
    lists = st.one_of(st.none(), st.lists(ints, max_size=3))
    return {
        "t": pa.table({k: pa.array(v, schema[k]) for k, v in t.items()}),
        "u": pa.table({k: pa.array(v, pa.string()) for k, v in u.items()}),
        "l": pa.table(
            {
                "k": pa.array(draw(st.lists(ints, min_size=nl, max_size=nl)), pa.int64()),
                "xs": pa.array(
                    draw(st.lists(lists, min_size=nl, max_size=nl)), pa.list_(pa.int64())
                ),
            }
        ),
    }


def value(v):
    """An engine may type `ROW_NUMBER()` as a decimal; the model has one integer type: an
    integral decimal as an `int`, any other decimal by its value (`0.50` as `0.5`)."""
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else v.normalize()
    # `-0.0` as `0.0`: values are raw (D31) and the engines' writers differ in the sign.
    return v + 0.0 if isinstance(v, float) else v


def rows(table: pa.Table) -> list[tuple]:
    return [tuple(value(v) for v in r.values()) for r in table.to_pylist()]


def bags(rs: list[tuple]) -> list[tuple]:
    """Lists compared as bags: a list built from rows in no fixed order."""
    return [tuple(sorted(v, key=repr) if isinstance(v, list) else v for v in r) for r in rs]


def same(a: list[tuple], b: list[tuple]) -> bool:
    """Equal row for row; NaN equals NaN and -0.0 is not 0.0."""
    return repr(a) == repr(b)


def order_dependent(r: Rel) -> bool:
    """A FETCH of "the first rows", or a SUM or AVG of doubles, whose rounding
    depends on the order of the additions: there DuckDB's own SQL, with an
    order of its own, may give other values."""
    if isinstance(r, Fetch):
        return True
    if isinstance(r, Aggregate) and any(m.fn in ("fsum", "avg") for m in r.measures):
        return True
    return any(order_dependent(getattr(r, k)) for k in ("input", "left", "right") if hasattr(r, k))


@pytest.fixture(scope="module")
def con():
    con = connect()
    for table in coverage.TABLES:
        con.create(table.get_name(), table.schema())
    for name, table in coverage.MEMTABLES.items():
        put_table(con, name, table)
    return con


@pytest.mark.slow
@pytest.mark.parametrize("case", VERIFIED, ids=lambda c: c.label)
@settings(max_examples=25, deadline=None, suppress_health_check=list(HealthCheck))
@given(data=tables())
def test_engines_agree(con, case, data):
    for name, table in data.items():
        put_table(con, name, table)
    expr = case.build()
    plan = written_plan(to_substrait_json(expr))
    refused = REFUSED.get(case.label, {})
    results, failed, unicode = {}, set(), set()
    for engine in ("polars", "duckdb"):
        if engine in refused:
            error = polars_engine.Unsupported if engine == "polars" else Unsupported
            with pytest.raises(error, match=refused[engine]):
                run_plan(con, plan, engine)
            continue
        try:
            results[engine] = rows(run_plan(con, plan, engine))
        except duckdb.Error as e:
            if "differs between engines" in str(e) or "engines map differently" in str(e):
                # UPPER, LOWER, regex classes: the reference raises where the
                # engines' Unicode tables could differ (#70, D51).
                unicode.add(engine)
                continue
            failed.add(engine)
        except (polars_engine.NonAscii, polars_engine.CaseDiffers):
            # The same raise on Polars (#2857).
            unicode.add(engine)
        except polars_engine.RuntimeIssue:
            # A runtime error of `analysis/Sverify/Analysis/Safety.lean` (the data has
            # NaN and ±inf to cast): both engines raise it.
            failed.add(engine)
    both = {"polars", "duckdb"}
    if unicode:
        # Both engines raise it on this data, or the other one's raise is the case's refusal.
        assert unicode | (set(refused) & both) == both, (case.label, unicode)
        return
    if failed:
        assert failed | (set(refused) & both) == both
        return
    if not results:
        return
    if case.label in coverage.UNORDERED_LISTS:
        results = {e: bags(r) for e, r in results.items()}
    if case.label in coverage.APPROXIMATE:
        results = {e: approximately(r) for e, r in results.items()}
    try:
        root = parse_plan(json.loads(plan)).root
    except Unsupported:
        # The SQL dialects cannot read it (lists); only Polars ran it.
        root = None
    if "polars" in results and "duckdb" in results:
        assert root is not None
        pl_rows, duck = results["polars"], results["duckdb"]
        assert same(pl_rows, duck) if order_matters(root) else canonical(pl_rows) == canonical(duck)
    no_reference = case.label in coverage.NO_DUCKDB_SQL
    if (root is None or not order_dependent(root)) and not no_reference:
        # As Ibis returns it: DuckDB's result of Ibis's own SQL (or of the
        # case's `DUCKDB_ORACLE`), in the expression's types.
        oracle = coverage.DUCKDB_ORACLE.get(case.label, case.build)()
        out = duckdb_ibis(con, oracle)
        expected = rows(out.cast(expr.schema().to_pyarrow()))
        if case.label in coverage.UNORDERED_LISTS:
            expected = bags(expected)
        if case.label in coverage.APPROXIMATE:
            expected = approximately(expected)
        duck = canonical(expected)
        for got in results.values():
            assert canonical(got) == duck


def test_var_pop_of_one_nan(con):
    """#758: a frame whose only value is NaN. The reference's variance is NaN
    (`varOf`), and so is the plan's on DuckDB; DuckDB's own `VAR_POP`, which
    Ibis's SQL calls, gives 0.0 (DD-3, duckdb-var-pop-one-value), so the case
    takes `DUCKDB_ORACLE` as its oracle."""
    (case,) = [c for c in VERIFIED if c.label == "rolling variance (rows)"]
    schema = {name: s.to_pyarrow() for name, s in coverage.T.schema().items()}
    t = {"id": [1, 2], "name": ["a", "b"], "amount": [None, math.nan], "qty": [1, 2],
         "ts": STAMPS[:2], "flag": [None, None]}  # fmt: skip
    put_table(con, "t", pa.table({k: pa.array(v, schema[k]) for k, v in t.items()}))
    expr = case.build()
    plan = to_substrait_json(expr)

    def v(table: pa.Table) -> list:
        return table.column("v").to_pylist()

    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows(con.get("t"))})))
    (none, nan) = [r[-1] for r in lean]
    assert none is None and math.isnan(nan)
    (none, nan) = v(run_plan(con, written_plan(plan), "duckdb"))
    assert none is None and math.isnan(nan)
    (none, nan) = v(duckdb_ibis(con, coverage.DUCKDB_ORACLE[case.label]()))
    assert none is None and math.isnan(nan)
    assert v(duckdb_ibis(con, expr)) == [None, 0.0]


def test_cot_of_negative_zero_raises_on_every_engine(con):
    """The Hypothesis example behind `test_engines_agree[trigonometry]`'s seed-dependent
    failure (`--hypothesis-seed=5`): `amount = -0.0`. `cot(-0.0)` was `-inf` on DuckDB and
    `+inf` on Polars when its read made the zero positive (#1461, #1794). It is `1 / tan(x)`,
    a division by a zero, which raises on both since D76."""
    schema = {name: s.to_pyarrow() for name, s in coverage.T.schema().items()}
    t = {"id": [None], "name": [None], "amount": [-0.0], "qty": [None],
         "ts": STAMPS[:1], "flag": [None]}  # fmt: skip
    put_table(con, "t", pa.table({k: pa.array(v, schema[k]) for k, v in t.items()}))
    (case,) = [c for c in VERIFIED if c.label == "trigonometry"]
    plan = written_plan(to_substrait_json(case.build()))
    for e in ("polars", "duckdb"):
        with pytest.raises(Exception, match="(?i)division by zero|divide by zero"):
            run_plan(con, plan, e)


def approximately(rows: list[tuple]) -> list[tuple]:
    """Doubles to nine significant digits: engines compute some aggregates with
    their own algorithms (`VARIANCE`, `STDDEV`, #54)."""
    return [tuple(float(f"{v:.9g}") if isinstance(v, float) else v for v in r) for r in rows]


#: The cases that sort on a key with ties or number rows: Spark's SQL leaves their ties
#: open (`rows="multiset"`), so they agree with DuckDB as multisets.
TIES_OPEN = {
    "order_by",
    "order_by expression",
    "limit",
    "limit with offset",
    "order_by + limit",
    "row_number",
    "asof_join",
    "topk",
    "filter on a window",
    "filter on a window and a column",
    "lag",
    "rank",
    "dense_rank",
    "cumsum",
    "ntile",
    "first",
    "percent_rank, cume_dist",
    "rolling sum (range)",
    "rolling sum (interval)",
    "sum over group",
    "window over expressions",
    "running mean",
    "rolling mean (rows)",
    "rolling mean (interval)",
    "min over a sliding frame",
    "window sum of an expression",
    "stddev over group",
    "rolling variance (rows)",
    "last, nth",
    "max, count over frame",
    "scalar subquery, one row",
    "rolling sum by time",
    "group_concat over a window",
}

#: The cases that join strings in an order with ties (or none), with their
#: separator: the order of the parts is the engine's, so their strings agree as
#: bags of parts. No name of `names` holds a separator.
JOINED_OPEN = {
    "group_concat": ", ",
    "group_concat ordered": ", ",
    "group_concat over a window": "|",
}


def parts(rows: list[tuple], sep: str) -> list[tuple]:
    return [tuple(sorted(v.split(sep)) if isinstance(v, str) else v for v in r) for r in rows]


def engine_sql(case, engine: str, dialect, read: str) -> str | None:
    """The SQL of a case in the dialect's own `rows`: the query, or None where
    the dialect refuses it. It parses as `read` SQL (sqlglot). The plan is the
    one the engine's writer takes (`writer_plan`: the checker's shims, #2902),
    which also asks the dialect's refusals (#4606), so a refusal may come from
    either step."""

    def write() -> str:
        built = written_plan(to_substrait_json(case.build()))
        return plan_sql(json.loads(writer_plan(built, dialect, stated=True)), dialect)

    if engine in REFUSED.get(case.label, {}):
        with pytest.raises(Unsupported, match=REFUSED[case.label][engine]):
            write()
        return None
    sql = write()
    sqlglot.parse_one(sql, read=read)
    return sql


@needs_snowflake
@pytest.mark.backend("snowflake")
@pytest.mark.parametrize("case", VERIFIED, ids=lambda c: c.label)
def test_snowflake_sql(case):
    engine_sql(case, "snowflake", SNOWFLAKE, "snowflake")


@pytest.mark.backend("spark")
@pytest.mark.parametrize("case", VERIFIED, ids=lambda c: c.label)
def test_spark_sql(case):
    engine_sql(case, "spark", SPARK, "spark")


@pytest.mark.backend("spark")
@settings(max_examples=6, deadline=None, suppress_health_check=list(HealthCheck))
@given(data=tables())
def test_spark_agrees_with_duckdb(con, data):
    """Every case on one drawn pair of tables: one test, so one JVM."""
    from spark_session import put_tables, query

    put_tables(data)
    for name, table in data.items():
        put_table(con, name, table)
    for case in VERIFIED:
        sql = engine_sql(case, "spark", SPARK, "spark")
        if sql is None:
            continue
        plan = written_plan(to_substrait_json(case.build()))
        try:
            duck = rows(run_plan(con, plan, "duckdb"))
        except duckdb.Error:
            # A runtime error of `analysis/Sverify/Analysis/Safety.lean`: Spark raises too.
            with pytest.raises(Exception, match="(?i)sverify|overflow|cast"):
                query(sql)
            continue
        try:
            got = [tuple(value(v) for v in r) for r in query(sql)]
        except Exception as error:
            # IEEE division (`cot` is `1 / tan`) raises on Spark at a zero
            # divisor, where DuckDB gives ±inf: `sparkBin .fdivIeee` (ruling 161).
            if '"IEEE"' in plan and "DIVIDE_BY_ZERO" in str(error):
                continue
            raise
        if case.label in coverage.APPROXIMATE | coverage.APPROXIMATE_SPARK:
            got, duck = approximately(got), approximately(duck)
        if case.label in JOINED_OPEN:
            got, duck = parts(got, JOINED_OPEN[case.label]), parts(duck, JOINED_OPEN[case.label])
        root = parse_plan(json.loads(plan)).root
        ordered = order_matters(root) and case.label not in TIES_OPEN
        assert same(got, duck) if ordered else canonical(got) == canonical(duck), case.label


def test_connections_share_one_duckdb_database():
    """Connections keep their own tables but start no threads of their own:
    a connection is freed only by the cyclic garbage collector, and a DuckDB
    database per connection left one thread pool each until then."""
    psutil = pytest.importorskip("psutil")
    from sverify import connect
    from sverify_dev.examples import create_tables

    a, b = connect(), connect()
    create_tables(a, [(1, "ada", 3)])
    create_tables(b, [(2, "bob", 5)])
    assert a.rows("orders") == [(1, "ada", 3)]
    assert b.rows("orders") == [(2, "bob", 5)]
    before = psutil.Process().num_threads()
    cons = [connect() for _ in range(20)]
    for con in cons:
        create_tables(con, [(1, "ada", 3)])
        con.table("orders").count().execute()
    assert psutil.Process().num_threads() - before < 10


#: Scalar operations whose result is a zero of either sign for the `-0.0` row.
_ZERO_SIGNS = {
    "negation": lambda a: -a,
    "floor": lambda a: a.floor(),
    "ceil": lambda a: a.ceil(),
    "round": lambda a: a.round(),
    "sin": lambda a: a.sin(),
    "tan": lambda a: a.tan(),
    "abs": lambda a: a.abs(),
    "sqrt of abs": lambda a: a.abs().sqrt(),
    "atan": lambda a: a.atan(),
    "sum with a zero literal": lambda a: a + 0.0,
    "difference from a zero literal": lambda a: 0.0 - a,
    "difference of a zero literal": lambda a: a - 0.0,
    "difference": lambda a: a - a,
    "sum": lambda a: a + a,
    "product": lambda a: a * -1.0,
    "quotient": lambda a: a / -1.0,
    "cube": lambda a: a**3,
    "atan2": lambda a: a.atan2(a * 0.0 + 1.0),
}


#: Polars's literal kernels compute these as `x` or `-x` in a morsel of two rows or more
#: (polars-zero-add): a zero result is the class's other member (ruling 301).
_LITERAL_SHORTCUTS = {
    "sum with a zero literal",
    "difference from a zero literal",
    "difference of a zero literal",
}


@pytest.mark.parametrize("name", _ZERO_SIGNS)
def test_scalar_results_keep_the_sign_of_a_zero_on_polars_and_duckdb(con, name):
    """Values stay raw (D31, #1461, #1794): the plan's `-0.0` and `0.0` results are the
    reference's, so a later division reads the same infinity on both engines. Where
    Polars's literal kernel takes its shortcut, a zero is either member, and the other
    values are the same."""
    schema = {n: s.to_pyarrow() for n, s in coverage.T.schema().items()}
    amount = [-0.0, 0.0, -1.0, 2.0, -0.5, 0.5]
    t = {"id": list(range(6)), "name": [None] * 6, "amount": amount, "qty": [None] * 6,
         "ts": STAMPS[:1] * 6, "flag": [None] * 6}  # fmt: skip
    put_table(con, "t", pa.table({k: pa.array(v, schema[k]) for k, v in t.items()}))
    q = coverage.T.select(i=coverage.T.id, x=_ZERO_SIGNS[name](coverage.T.amount))
    plan = written_plan(to_substrait_json(q))

    def signed(engine: str) -> list:
        out = run_plan(con, plan, engine).sort_by("i").column("x").to_pylist()
        if name in _LITERAL_SHORTCUTS:
            return [str(v + 0.0) for v in out]
        return [math.copysign(1.0, v) if v == 0 else v for v in out]

    assert signed("polars") == signed("duckdb")
