"""The Snowflake SQL dialect.

* Snapshots: the SQL for every accepted golden fixture and for the delta
  plans of the incremental pipelines (`SVERIFY_UPDATE_SNAPSHOTS=1` rewrites
  them). Every query must parse as Snowflake SQL (sqlglot).
* Emulation: the queries run on fakesnow (Snowflake's dialect translated to
  DuckDB) and are compared with Lean's own evaluation (`Rel.eval` through
  `substrait-check`). This checks the generated SQL end to end, but DuckDB is
  not Snowflake: it proves nothing about Snowflake's behaviour.
* Real Snowflake: the same comparisons, only when `SNOWFLAKE_ACCOUNT`,
  `SNOWFLAKE_USER` and a credential are in the environment, or
  `SNOWFLAKE_CONNECTION_NAME`. Each run pins the session parameters
  (`SESSION`) and works in a schema of its own, dropped afterwards.
"""

from __future__ import annotations

import json
import math
import os
import re
import uuid
from collections.abc import Callable, Mapping
from decimal import Decimal
from pathlib import Path

import ibis
import pyarrow as pa
import pytest
import sqlglot

import sverify as sv
from _repo import needs_repo
from sverify import _support
from sverify.engine import run_checker
from sverify.engines.plan import substrait_json
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import delta_plans
from sverify.sql import Dialect, Unsupported, to_sql
from sverify_dev import examples
from sverify_dev.examples import PIPELINES, create_tables

SNOWFLAKE = pytest.importorskip("sverify_snowflake.dialect").SNOWFLAKE

pytestmark = pytest.mark.backend("snowflake")

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SNAPSHOTS = Path(__file__).parent / "sql_snapshots"

# The SQL view test of test_incremental.py, next to the Ibis pipelines.
SQL_QUERY = "select o.id, c.city from orders o, customers c where o.amount > 20"

ORDERS = [
    (1, "ada", 30),
    (2, "bob", 5),
    (2, "bob", 5),
    (3, None, 25),
    (4, "cy", None),
    (5, "ada", 0),
]
CUSTOMERS = [("ada", "Paris"), ("bob", None), (None, "Rome"), ("ada", "Lyon")]
DELTAS = {
    "orders$delta": [(6, "bob", 50, 1), (2, "bob", 5, -1), (7, "ada", 21, 1)],
    "customers$delta": [("cy", "Oslo", 1), ("ada", "Paris", -1)],
}
# Tie-free on every window's PARTITION BY and ORDER BY columns below.
ORDERED_ROWS = [(1, 10), (1, 30), (2, 20), (None, 40), (2, None), (1, 5)]
SCHEMAS = {
    "orders": [("id", "int"), ("customer", "str"), ("amount", "int")],
    "customers": [("name", "str"), ("city", "str")],
}
SCHEMAS |= {t + "$delta": [*cols, ("__weight", "int")] for t, cols in list(SCHEMAS.items())}
SCHEMAS["w"] = [("g", "int"), ("x", "int")]
TABLES = {"orders": ORDERS, "customers": CUSTOMERS, **DELTAS, "w": ORDERED_ROWS}


def substrait_literal(v: object) -> dict:
    if v is None:
        return {"literal": {"null": {"i64": {}}}}
    if isinstance(v, str):
        return {"literal": {"string": v}}
    return {"literal": {"i64": str(v)}}


def inline(plan: dict, tables: Mapping[str, list[tuple]]) -> dict:
    """A copy of `plan` with its named tables replaced by literal rows."""
    plan = json.loads(json.dumps(plan))

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "namedTable" in node:
                name = ".".join(node.pop("namedTable")["names"])
                rows = [{"fields": [substrait_literal(v) for v in r]} for r in tables[name]]
                node["virtualTable"] = {"expressions": rows}
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(plan)
    return plan


def accepted_fixtures() -> list[Path]:
    return [
        p
        for p in sorted(FIXTURES.glob("*.json"))
        if p.with_suffix(".expected").read_text().rstrip().endswith("[exit 0]")
    ]


def fixture_plan(path: Path) -> dict:
    """A fixture's plan."""
    return json.loads(path.read_text(encoding="utf-8"))


def pipeline_plans() -> dict[str, dict]:
    con = sv.connect()
    create_tables(con, ORDERS, CUSTOMERS)
    plans = {name: json.loads(to_substrait_json(expr)) for name, expr in PIPELINES.items()}
    plans["sql_query"] = json.loads(substrait_json(con, SQL_QUERY, semantics="duckdb"))
    return plans


PLANS = pipeline_plans()


# Windows and FETCH over named tables are refused (no row order). Over
# literal rows, which have one, they run, and so do windows with tie_free.
def ordered_plans() -> dict[str, dict]:
    ibis = sv.engine.ibis
    w = ibis.table({"g": "int64", "x": "int64"}, name="w")
    window = w.select(
        "g",
        "x",
        p=w.x.lag().over(group_by=w.g, order_by=ibis.asc(w.x, nulls_first=True)),
        n=w.x.lead(2, -1).over(order_by=ibis.desc(w.x)),
        rn=ibis.row_number().over(group_by=w.g, order_by=w.x),
    )
    con = sv.connect()
    con.create("w", ibis.schema({"g": "int64", "x": "int64"}), ORDERED_ROWS)
    fetch = "select x from w where g is not null limit 2 offset 1"
    return {
        "window": json.loads(to_substrait_json(window)),
        "fetch": json.loads(substrait_json(con, fetch, semantics="duckdb")),
    }


def feature_plans() -> dict[str, dict]:
    """DISTINCT, aggregates, semi, anti and outer joins and string functions."""
    o, c = examples.orders, examples.customers
    exprs = {
        "distinct": o.select("customer", "amount").distinct(),
        "semi_join": o.semi_join(c, o.customer == c.name),
        "anti_join": o.anti_join(c, o.customer == c.name),
        "outer_join": o.outer_join(c, o.customer == c.name),
        "union_distinct": o.select(x=o.customer).union(c.select(x=c.city), distinct=True),
        "aggregate": o.group_by("customer").aggregate(
            n=o.count(), s=o.amount.sum(), m=o.amount.max(), u=o.id.nunique()
        ),
        "global_aggregate": o.aggregate(n=o.amount.count(), lo=o.customer.min()),
        "strings": c.select(
            u=c.name + "!",  # `UPPER` waits for Snowflake's case-mapping facts (D51)
            n=c.city.length(),
            s=c.city.substr(1, 3),
            p=c.city.find("o"),
            l=c.city.like("%r%"),
            t=(c.city + "  ").rstrip(),
            b=c.name.startswith("a"),
        ),
    }
    con = sv.connect()
    create_tables(con, ORDERS, CUSTOMERS)
    return {k: json.loads(to_substrait_json(e)) for k, e in exprs.items()}


FEATURE_PLANS = feature_plans()
#: Sorted in Lean's order: the only ties in `ORDERS` are equal rows.
SORTED = {"order_by": examples.orders.order_by([examples.orders.amount.desc(), "id"])}


DELTA_PLANS = {
    f"{name}_delta{i}": json.loads(d)
    for name, plan in PLANS.items()
    for i, d in enumerate(delta_plans(json.dumps(plan)))
}


NAMED_ORDERED = ordered_plans()
ORDERED_PLANS = {f"{k}_inlined": inline(p, {"w": ORDERED_ROWS}) for k, p in NAMED_ORDERED.items()}
TIE_FREE = {"window_tie_free": NAMED_ORDERED["window"]}


def snowflake_sql(plan: dict, tie_free: bool = False) -> str:
    """The query, or the reason it is refused, for snapshots."""
    try:
        return to_sql(plan, SNOWFLAKE, deterministic=tie_free)
    except Unsupported as e:
        return f"-- Unsupported: {e}"


def check_snapshot(snapshot: Callable, name: str, sql: str, dialect: str = "snowflake") -> None:
    snapshot(SNAPSHOTS / f"{name}.{dialect}.sql", sql + "\n")
    if not sql.startswith("-- Unsupported"):
        sqlglot.parse_one(sql, read=dialect)


@pytest.mark.parametrize("path", accepted_fixtures(), ids=lambda p: p.stem)
def test_fixture_snapshot(path: Path, snapshot):
    check_snapshot(snapshot, path.stem, snowflake_sql(fixture_plan(path)))


ALL_PLANS = {**PLANS, **DELTA_PLANS, **ORDERED_PLANS, **TIE_FREE}


@pytest.mark.parametrize("name", sorted(ALL_PLANS))
def test_pipeline_snapshot(name: str, snapshot):
    sql = snowflake_sql(ALL_PLANS[name], tie_free=name in TIE_FREE)
    assert not sql.startswith("-- Unsupported"), sql  # the incremental fragment all maps
    check_snapshot(snapshot, f"pipeline_{name}", sql)


@needs_repo
def test_every_snapshot_has_a_test():
    """Each Snowflake and Spark snapshot is a fixture's or a pipeline's, so
    none outlives the test that wrote it (#211 left twelve behind)."""
    names = {p.stem for p in accepted_fixtures()} | {f"pipeline_{n}" for n in ALL_PLANS}
    for dialect in ("snowflake", "spark"):
        suffix = f".{dialect}.sql"
        orphans = [
            p.name for p in SNAPSHOTS.glob(f"*{suffix}") if p.name.removesuffix(suffix) not in names
        ]
        assert not orphans, orphans


# ------------------------------------------------------------ hooks on their own


def parses(sql: str) -> str:
    sqlglot.parse_one(f"SELECT {sql}", read="snowflake")
    return sql


def test_float_literals():
    # The base writer's: a zero keeps its sign (D31), one NaN; Snowflake reads
    # these texts as IEEE does (Snowflake behaviour recorded privately).
    assert parses(SNOWFLAKE.float_lit(math.nan)) == "CAST('NaN' AS FLOAT)"
    assert parses(SNOWFLAKE.float_lit(-math.inf)) == "CAST('-Infinity' AS FLOAT)"
    assert parses(SNOWFLAKE.float_lit(0.1)) == "CAST('0.1' AS FLOAT)"
    assert parses(SNOWFLAKE.float_lit(-0.0)) == "CAST('-0.0' AS FLOAT)"
    assert parses(SNOWFLAKE.float_lit(0.0)) == "CAST('0' AS FLOAT)"
    assert SNOWFLAKE.float_lit(-math.nan) == SNOWFLAKE.float_lit(math.nan)


def test_ieee_division_is_the_plain_divide():
    # DuckDB SQL lifted with `semantics="duckdb"` divides doubles under IEEE
    # (D39), which raises at a zero divisor as `/` does (D76): the writer writes
    # it as `/`, with `/`'s guards, whatever the option says.
    from sverify.engine import connect, put_table, written_plan

    con = connect()
    put_table(con, "t", pa.table({"a": [1.0], "b": [2.0]}))
    plan = written_plan(substrait_json(con, "SELECT a / b AS q FROM t", semantics="duckdb"))
    assert '"IEEE"' in plan
    error = plan.replace('"IEEE"', '"ERROR"')
    assert to_sql(json.loads(plan), SNOWFLAKE) == to_sql(json.loads(error), SNOWFLAKE)
    assert "division by zero" in to_sql(json.loads(plan), SNOWFLAKE)
    assert SNOWFLAKE.float_div("a", "b") == "(a / b)"


def test_zero_sign_readers_are_refused_or_guarded():
    """Ruling 160's gate: on Snowflake a column that holds -0.0 in every row
    can read as +0.0 (Snowflake behaviour recorded privately), so each
    operation that tells the zeros apart (`ZERO_SIGN_READERS`) is refused, or
    raises before a result that would tell them apart. A name added to the
    list needs a check here."""
    from sverify._functions import ZERO_SIGN_READERS
    from sverify.engine import connect, put_table, written_plan

    con = connect()
    put_table(con, "t", pa.table({"a": [1.0], "b": [2.0]}))

    def written(sql: str) -> str:
        plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
        return to_sql(json.loads(plan), SNOWFLAKE)

    def atan2() -> None:
        # Refused: Snowflake's plugin says so.
        assert _support.reason("atan2", "snowflake")

    def fdiv_ieee() -> None:
        # The plain `/`, which raises at a zero divisor of either sign.
        assert SNOWFLAKE.float_div("a", "b") == "(a / b)"
        assert re.search(r'ELSE \(s\d+\."c0" / s\d+\."c1"\)', written("SELECT a / b AS q FROM t"))

    def fpow() -> None:
        # A ±inf result (a zero base under a negative exponent) raises first.
        sql = written("SELECT power(a, b) AS p FROM t")
        assert "POWER(" in sql and "sverify: overflow to infinity" in sql

    checks = {"atan2": atan2, "fdivIeee": fdiv_ieee, "fpow": fpow}
    assert set(checks) == set(ZERO_SIGN_READERS)
    for name in ZERO_SIGN_READERS:
        checks[name]()


@pytest.mark.parametrize(
    ("label", "native"), [("rolling mean (rows)", False), ("running mean", True)]
)
def test_moving_window_sums_of_doubles_add_the_frame_anew(label, native):
    """Snowflake's own SUM over a moving frame can fall outside the plan's
    bound (Snowflake behaviour recorded privately): a moving frame's values
    are collected and added anew, a running frame keeps `SUM`."""
    from sverify.engine import written_plan
    from sverify_dev import coverage

    case = next(c for c in coverage.CASES if c.label == label)
    plan = json.loads(written_plan(to_substrait_json(case.build())))
    sql = to_sql(plan, SNOWFLAKE, deterministic=True, rows="sequence")
    # The frame's values, collected (the writer may name the window a column
    # of its own, which `REDUCE` reads), and added anew.
    collect = re.compile(
        r"ARRAY_AGG\(s\d+\.\"c2\"\) OVER \([^)]*ROWS BETWEEN 2 PRECEDING AND CURRENT ROW\)"
    )
    reduce = re.compile(
        r"REDUCE\([^,]+, CAST\(0 AS FLOAT\),"
        r" \(acc FLOAT, x VARIANT\) -> acc \+ CAST\(x AS FLOAT\)\)"
    )
    assert bool(collect.search(sql)) is not native
    assert bool(reduce.search(sql)) is not native
    assert ("SUM(" in sql) is native
    sqlglot.parse_one(sql, read="snowflake")


def test_temporal_literals():
    assert parses(SNOWFLAKE.timestamp_lit(1_500)) == (
        "CAST('1970-01-01 00:00:00.001500' AS TIMESTAMP_NTZ(6))"
    )
    assert parses(SNOWFLAKE.date_lit(-1)) == "CAST('1969-12-31' AS DATE)"
    # Intervals are NUMBERs of microseconds; Snowflake has no interval type.
    assert SNOWFLAKE.interval_lit(-10_000) == "-10000"
    ts = SNOWFLAKE.timestamp_lit(0)
    iv = SNOWFLAKE.interval_lit(-10_000)
    assert parses(SNOWFLAKE.time_add_interval(ts, iv)).startswith("DATEADD(MICROSECOND, -10000, ")
    assert parses(SNOWFLAKE.time_sub_interval(ts, iv)).startswith(
        "DATEADD(MICROSECOND, - (-10000), "
    )
    assert parses(SNOWFLAKE.time_diff("a", "b")) == "DATEDIFF(MICROSECOND, b, a)"
    with pytest.raises(Unsupported, match="years 1-9999"):
        SNOWFLAKE.timestamp_lit(-(10**18))
    with pytest.raises(Unsupported, match="interval result column"):
        SNOWFLAKE.result_kind("interval")


def test_time_range_frames_order_by_microseconds():
    """A RANGE frame with offsets over a timestamp orders by the key in
    microseconds and takes the offset as a number (Snowflake behaviour
    recorded privately)."""
    from sverify.engine import written_plan
    from sverify_dev import coverage

    case = next(c for c in coverage.CASES if c.label == "rolling sum by time")
    plan = json.loads(written_plan(to_substrait_json(case.build())))
    sql = to_sql(plan, SNOWFLAKE, deterministic=True, rows="sequence")
    assert re.search(
        r"ORDER BY DATE_PART\(EPOCH_MICROSECOND, [^)]+\) ASC NULLS LAST"
        r" RANGE BETWEEN 604799999999 PRECEDING AND CURRENT ROW",
        sql,
    )
    sqlglot.parse_one(sql, read="snowflake")


@pytest.mark.parametrize("label", ["intersect", "difference all"])
def test_set_operations_compare_with_equal_null(label):
    """Set operations compare rows with NULL equal to NULL, written as
    `EQUAL_NULL` (Snowflake behaviour recorded privately)."""
    from sverify.engine import written_plan
    from sverify_dev import coverage

    case = next(c for c in coverage.CASES if c.label == label)
    sql = to_sql(
        json.loads(written_plan(to_substrait_json(case.build()))), SNOWFLAKE, rows="sequence"
    )
    assert re.search(r'EQUAL_NULL\(s\d+\."c0", s\d+\."c0"\)', sql)
    assert "THEN FALSE" not in sql
    sqlglot.parse_one(sql, read="snowflake")


def test_strings_escape_backslashes():
    assert SNOWFLAKE.str_lit("it's a\\b") == "'it''s a\\\\b'"


def test_raise_of_a_string_raises():
    # A cast to VARCHAR never fails: the raise goes through a NUMBER
    # (Snowflake behaviour recorded privately).
    sql = parses(
        SNOWFLAKE.raise_("UPPER of non-ASCII text differs between engines", "x", "str", "nonAscii")
    )
    assert sql.startswith("TO_VARCHAR(CAST(") and sql.endswith("AS NUMBER(38,0)))")
    assert "AS VARCHAR)" not in sql
    assert parses(SNOWFLAKE.raise_("e", "x", "float", "raised")).endswith("AS FLOAT)")


def test_regex_search_counts_matches():
    # A search holds on '' for a pattern that matches the empty string; Snowflake's
    # REGEXP_INSTR('', p) is 0 there, REGEXP_COUNT 1 (Snowflake behaviour recorded privately).
    sql = parses(SNOWFLAKE.regex_search("s", "^$"))
    assert sql == "(REGEXP_COUNT(s, '^$') > 0)"
    assert "REGEXP_INSTR" not in sql


def test_substring_positions_fit_32_bits():
    # SUBSTR wraps starts and lengths at 32 bits (Snowflake behaviour recorded privately).
    assert parses(SNOWFLAKE.substring("s", "2", "3")) == "SUBSTR(s, 2, 3)"
    assert SNOWFLAKE.substring("s", "3000000000", "3000000000") == (
        "SUBSTR(s, 2147483647, 2147483647)"
    )
    with pytest.raises(Unsupported, match="2\\^32"):
        SNOWFLAKE.substring("s", "1", str(2**32))
    computed = parses(SNOWFLAKE.substring("s", "a", "n"))
    assert computed == (
        "SUBSTR(s, LEAST(a, IFF(a >= 4294967296, "
        "CAST('sverify: substring offset outside of supported range: ' || TO_VARCHAR(s) "
        "AS NUMBER(38,0)), 2147483647)), LEAST(n, 2147483647))"
    )
    # The start is written twice, however large it is.
    assert SNOWFLAKE.substring("s", "START", None).count("START") == 2


def test_double_modulus_is_refused():
    # MOD of doubles is a - b * TRUNC(a / b) in doubles: MOD(1e308, 91300419324.95021) is 0.0
    # where fmod gives 38369009987.85356 (Snowflake behaviour recorded privately).
    with pytest.raises(Unsupported, match="differs from the portable profile's fmod"):
        SNOWFLAKE.float_mod("a", "b")


def test_double_variance_reads_values_shifted_by_the_group_mean():
    """The textbook formula cancels on values far from their mean (0 for
    1e9 + {4, 7, 13, 16}; Snowflake behaviour recorded privately). The writer
    shifts each value by its group's mean (#1023), which keeps the
    reference's value (`momentNum_shift`); the checks read the values
    themselves. A DISTINCT variance has no such shift yet."""
    import ibis
    from ibis import _

    import sverify as sv
    from sverify.sql import to_sql

    t = ibis.table({"k": "int64", "x": "float64"}, name="t")
    req = {"t": [_.x.between(-1e10, 1e10)]}
    plan = sv.verify(t.group_by("k").aggregate(v=t.x.var()), requires=req).internal_plan
    assert plan is not None
    sql = to_sql(plan, SNOWFLAKE, rows="sequence")
    assert re.search(r"- AVG\(.*?\) OVER \(PARTITION BY ", sql)
    assert 'VAR_SAMP(s3."t0")' in sql and 'ABS(s3."m0")' in sql
    sqlglot.parse_one(sql, read="snowflake")
    query = "SELECT k, VAR_SAMP(DISTINCT x) AS v FROM t GROUP BY k"
    distinct = sv.verify(query, tables={"t": t}, requires=req).internal_plan
    assert distinct is not None
    with pytest.raises(Unsupported, match="#1023"):
        to_sql(distinct, SNOWFLAKE, rows="sequence")


def test_integer_literals_fold():
    assert SNOWFLAKE.int_add("1", "1") == "2"
    assert SNOWFLAKE.int_sub(SNOWFLAKE.int_lit(-5), "3") == "(-8)"
    assert SNOWFLAKE.int_neg(SNOWFLAKE.int_lit(-7)) == "7"
    # Past 64 bits the check stays, and raises at run time.
    big = parses(SNOWFLAKE.int_mul(str(2**63 - 1), "2"))
    assert big.startswith("IFF(") and "integer overflow" in big
    assert parses(SNOWFLAKE.int_add("x", "1")).startswith("IFF((x + 1) BETWEEN")


def test_windows_and_relations():
    over = SNOWFLAKE.over(['"c0"'], [SNOWFLAKE.sort_key('"c1"', True, False)])
    assert over == 'OVER (PARTITION BY "c0" ORDER BY "c1" DESC NULLS LAST)'
    assert SNOWFLAKE.lag('"c1"', 0, "NULL", over) == '"c1"'
    assert parses(SNOWFLAKE.lead('"c1"', 2, "0", over)) == f'LEAD("c1", 2, 0) {over}'
    with pytest.raises(Unsupported, match="ORDER BY"):
        SNOWFLAKE.over(['"c0"'], [])
    with pytest.raises(Unsupported, match="no row order"):
        SNOWFLAKE.row_ordinal()
    assert SNOWFLAKE.limit_offset(3, None) == "LIMIT NULL OFFSET 3"
    assert SNOWFLAKE.limit_offset(0, 2) == "LIMIT 2"
    with pytest.raises(Unsupported, match="no row order"):
        to_sql(NAMED_ORDERED["window"], SNOWFLAKE, rows="sequence")
    with pytest.raises(Unsupported, match="no row order"):
        to_sql(NAMED_ORDERED["fetch"], SNOWFLAKE, deterministic=True, rows="sequence")


def test_identifiers_are_quoted():
    con = sv.connect()
    create_tables(con)
    sql = to_sql(
        json.loads(
            substrait_json(
                con, ibis.to_sql(PIPELINES["inner_join"], dialect="duckdb"), semantics="duckdb"
            )
        ),
        SNOWFLAKE,
    )
    assert '"orders"' in sql
    assert re.search(r'(?<!")\borders\b(?!")', sql) is None


# ------------------------------------------------------------ execution


def lean_value(token: str) -> object:
    if token == "NULL":
        return None
    if token.startswith('"'):
        return json.loads(token)
    if token in ("true", "false"):
        return token == "true"
    return int(token)


def parse_lean_rows(out: str) -> list[tuple]:
    """The `rows (n):` section of `substrait-check` output."""
    token = re.compile(r'"(?:[^"\\]|\\.)*"|NULL|-?\d+|true|false')
    rows = []
    for line in out.split("rows (")[1].splitlines()[1:]:
        if not line.startswith("  ("):
            break
        rows.append(tuple(lean_value(t) for t in token.findall(line)))
    return rows


def lean_rows(plan: dict, tables: Mapping[str, list[tuple]]) -> list[tuple]:
    """`Rel.eval` of `plan` with its named tables replaced by `tables`."""
    code, out, err = run_checker((), json.dumps(inline(plan, tables)))
    assert code == 0, err
    return parse_lean_rows(out)


def normalize(v: object) -> object:
    if isinstance(v, Decimal) and v == v.to_integral_value():
        return int(v)
    return v


def canonical(rows) -> list[str]:
    return sorted(repr(tuple(normalize(v) for v in r)) for r in rows)


Run = Callable[[str], list[tuple]]


def load_tables(cur, suffix: str) -> Callable[[str], str]:
    """Create every test table (as a temporary table named `name + suffix`) and
    return a function that points a query at them."""
    d = SNOWFLAKE
    for name, cols in SCHEMAS.items():
        table = d.quote(name + suffix)
        defs = ", ".join(f"{d.quote(c)} {d.type_name(k)}" for c, k in cols)  # type: ignore[arg-type]
        cur.execute(f"CREATE TEMPORARY TABLE {table} ({defs})")
        for row in TABLES[name]:
            lits = [
                d.null(k) if v is None else d.str_lit(v) if k == "str" else d.int_lit(v)  # type: ignore[arg-type]
                for v, (_, k) in zip(row, cols, strict=True)
            ]
            cur.execute(f"INSERT INTO {table} VALUES ({', '.join(lits)})")

    def retarget(sql: str) -> str:
        for name in sorted(SCHEMAS, key=len, reverse=True):
            sql = re.sub(f'FROM "{re.escape(name)}"(?=[ )])', f'FROM "{name}{suffix}"', sql)
        return sql

    return retarget


def run_differential(
    run: Callable[[str], list[tuple]], retarget: Callable[[str], str], d: Dialect = SNOWFLAKE
) -> None:
    """Every plan of this module, as `d`'s SQL (`run` executes a query), against
    Lean's evaluation; `retarget` points a query at the loaded tables."""
    plans = {**PLANS, **DELTA_PLANS}
    for name, plan in plans.items():
        got = run(retarget(to_sql(plan, d, rows="sequence")))
        assert canonical(got) == canonical(lean_rows(plan, TABLES)), name
    for name, plan in ORDERED_PLANS.items():
        got = run(to_sql(plan, d, rows="sequence"))
        assert got == lean_rows(plan, {}), name  # in Lean's row order
    for name, plan in TIE_FREE.items():
        got = run(retarget(to_sql(plan, d, deterministic=True, rows="sequence")))
        assert canonical(got) == canonical(lean_rows(plan, TABLES)), name
    for name, plan in FEATURE_PLANS.items():
        got = run(retarget(to_sql(plan, d, rows="sequence")))
        assert canonical(got) == canonical(lean_rows(plan, TABLES)), name
    con = sv.connect()
    create_tables(con, ORDERS, CUSTOMERS)
    for name, expr in SORTED.items():
        plan = json.loads(to_substrait_json(expr))
        got = run(retarget(to_sql(plan, d, deterministic=True, rows="sequence")))
        assert [tuple(map(normalize, r)) for r in got] == lean_rows(plan, TABLES), name
    for path in accepted_fixtures():
        plan = json.loads(path.read_text())
        if "namedTable" in path.read_text():
            continue  # schema-only tables: covered by the pipelines above
        try:
            sql = to_sql(plan, d, rows="sequence")
        except Unsupported as e:
            # `UPPER` and `LOWER` of a column wait for Snowflake's case-mapping facts (D51).
            if "case mapping is not stated" not in str(e):
                raise
            continue
        assert canonical(run(sql)) == canonical(lean_rows(plan, {})), path.stem


def snowflake_differential(cur, suffix: str) -> None:
    retarget = load_tables(cur, suffix)
    run_differential(lambda sql: cur.execute(sql).fetchall(), retarget)


def run_semantics(cur) -> None:
    """Hooks whose Snowflake behaviour the Lean model depends on."""
    d = SNOWFLAKE
    nan, inf, zero = d.float_lit(math.nan), d.float_lit(math.inf), d.float_lit(0.0)
    one = d.float_lit(1.0)
    exprs = [d.float_eq(nan, nan), d.float_lt(inf, nan), d.float_lt(nan, one)]
    exprs += [d.is_nan(nan), d.float_eq(zero, one), d.float_lt(one, nan)]
    # Aliased: two of these are the same SQL, and would share a column name.
    row = cur.execute("SELECT " + ", ".join(f"{e} AS c{i}" for i, e in enumerate(exprs))).fetchone()
    assert row == (True, True, False, True, False, True)
    # Kleene logic, and COALESCE(…, FALSE) for IS TRUE.
    null = d.null("bool")
    row = cur.execute(
        f"SELECT {d.and3(null, 'FALSE')}, {d.or3(null, 'TRUE')}, {d.and3(null, 'TRUE')}, "
        f"{d.not3(null)}, {d.is_true(null)}"
    ).fetchone()
    assert row == (False, True, None, None, False)
    assert cur.execute(f"SELECT {d.str_lit('a\\b')}").fetchone() == ("a\\b",)
    ts = d.time_add_interval(d.timestamp_lit(0), d.interval_lit(86_400_000_001))
    assert str(cur.execute(f"SELECT {ts}").fetchone()[0]) == "1970-01-02 00:00:00.000001"
    # One zero at `=`: -0.0 equals 0.0 (values stay raw, D31).
    neg0 = d.float_neg(zero)
    assert cur.execute(f"SELECT {d.float_eq(neg0, zero)}").fetchone() == (True,)
    big = d.int_lit(2**62)
    with pytest.raises(Exception, match="(?i)overflow"):
        cur.execute(f"SELECT {d.int_add(big, big)}").fetchall()
    assert cur.execute(f"SELECT {d.int_mul(d.int_lit(-(2**31)), d.int_lit(2**32))}").fetchone() == (
        -(2**63),
    )


@pytest.fixture
def fakesnow_cursor():
    # Per test: fakesnow patches `snowflake.connector.connect` while it is
    # open, and a module-wide patch would turn the real leg below into
    # another emulated run.
    fakesnow = pytest.importorskip("fakesnow")
    import snowflake.connector

    with fakesnow.patch():
        conn = snowflake.connector.connect(database="sverify", schema="emulation")
        yield conn.cursor()


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_emulated_on_fakesnow_matches_lean(fakesnow_cursor):
    """EMULATION: fakesnow runs the queries on DuckDB, not on Snowflake."""
    snowflake_differential(fakesnow_cursor, "")


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_emulated_semantics_on_fakesnow(fakesnow_cursor):
    """EMULATION: fakesnow runs the queries on DuckDB, not on Snowflake."""
    run_semantics(fakesnow_cursor)


def snowflake_connection():
    env = os.environ
    if env.get("SNOWFLAKE_CONNECTION_NAME"):
        # A named connection of ~/.snowflake/config.toml (the Snowflake CLI's):
        # the connector reads its account and credential itself.
        import snowflake.connector

        return snowflake.connector.connect(connection_name=env["SNOWFLAKE_CONNECTION_NAME"])
    if not (env.get("SNOWFLAKE_ACCOUNT") and env.get("SNOWFLAKE_USER")):
        pytest.skip(
            "set SNOWFLAKE_CONNECTION_NAME, or SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER and a "
            "credential, to run on Snowflake"
        )
    import snowflake.connector

    keys = ("account", "user", "password", "authenticator", "private_key_file", "role")
    keys += ("warehouse", "database", "schema", "token")
    params = {k: env[f"SNOWFLAKE_{k.upper()}"] for k in keys if env.get(f"SNOWFLAKE_{k.upper()}")}
    return snowflake.connector.connect(**params)


#: The session parameters the written SQL's results depend on (the module
#: docstring of `sverify_snowflake.dialect`), pinned at connect time and asserted.
SESSION = {
    "TIMEZONE": "UTC",
    "TIMESTAMP_TYPE_MAPPING": "TIMESTAMP_NTZ",
    "DEFAULT_NULL_ORDERING": "LAST",
    "WEEK_START": "0",
    "WEEK_OF_YEAR_POLICY": "0",
    "QUOTED_IDENTIFIERS_IGNORE_CASE": "false",
}


def pin_session(cur) -> None:
    """Set `SESSION` and check that the session took each value."""
    for name, value in SESSION.items():
        literal = value if value.isdigit() or value in ("false", "true") else f"'{value}'"
        cur.execute(f"ALTER SESSION SET {name} = {literal}")
    cur.execute("SHOW PARAMETERS IN SESSION")
    names = [c[0].lower() for c in cur.description]
    got = {r[names.index("key")]: r[names.index("value")] for r in cur.fetchall()}
    assert {k: str(got[k]).lower() for k in SESSION} == {k: v.lower() for k, v in SESSION.items()}


def test_real_snowflake_matches_lean():
    """Opt-in: runs only with SNOWFLAKE_* connection variables set. The run
    has the session parameters of `SESSION` and a schema of its own
    (`SVERIFY_<uuid>`, in the connection's database), dropped afterwards. A
    role that may not create one runs in the connection's schema: its tables
    are temporary, so no other session sees them and none outlives the run."""
    with snowflake_connection() as conn:  # skips without an account
        import snowflake.connector

        cur = conn.cursor()
        schema = f"SVERIFY_{uuid.uuid4().hex[:12].upper()}"
        try:
            cur.execute(f'CREATE SCHEMA "{schema}"')
        except snowflake.connector.errors.ProgrammingError:
            # The role may not create a schema: the temporary tables isolate the run.
            schema = None
        try:
            if schema:
                cur.execute(f'USE SCHEMA "{schema}"')
            pin_session(cur)
            snowflake_differential(cur, f"_{uuid.uuid4().hex[:8]}")
            run_semantics(cur)
        finally:
            if schema:
                cur.execute(f'DROP SCHEMA IF EXISTS "{schema}"')


def test_a_variance_beside_a_distinct_sum_reads_defined_columns():
    """A `VAR_*`'s shifted values are carried past the step that marks a
    DISTINCT measure's first rows (#4492, Y24): every column the Snowflake
    query reads is defined."""
    from sqlglot.errors import OptimizeError
    from sqlglot.optimizer.qualify import qualify

    con = sv.connect()
    con.create("t", ibis.schema({"x": "float64", "i": "int64"}), [])
    plan = json.loads(substrait_json(con, "SELECT VAR_POP(x) AS v, SUM(DISTINCT i) AS s FROM t"))
    sql = to_sql(plan, SNOWFLAKE)
    schema: dict[str, object] = {'"t"': {'"x"': "DOUBLE", '"i"': "BIGINT"}}
    try:
        qualify(sqlglot.parse_one(sql, read="snowflake"), schema=schema, dialect="snowflake")
    except OptimizeError as e:
        pytest.fail(f"{e}\n{sql}")


@pytest.mark.parametrize("op", ["+", "-"])
def test_a_timestamp_plus_an_interval_is_checked(op):
    """`ts ± iv` raises past ±(2⁶³ − 2) µs (D82) on Snowflake as on DuckDB and
    Spark (#4492, Y15): its interval is its count of microseconds."""
    con = sv.connect()
    con.create("t", ibis.schema({"ts": "timestamp"}), [])
    big = "INTERVAL '9223372036854775807' MICROSECOND"
    plan = json.loads(substrait_json(con, f"SELECT ts {op} {big} AS r FROM t"))
    sql = to_sql(plan, SNOWFLAKE)
    assert "a timestamp past ±(2⁶³ − 2) microseconds" in sql
    sqlglot.parse_one(sql, read="snowflake")


@pytest.mark.parametrize("k", [2, 3, 12, 63, 64])
def test_an_integer_power_is_written_in_linear_size(k):
    """`x ^ k` checks the base once against the range whose powers fit, where
    a check per partial product grew as 3^(k-1) (#4492, Y42: 25.6 MB for
    k = 12). The range is the reference's: `-(r + 1)` stays where its odd
    power is the least BIGINT."""
    from sverify_snowflake.dialect import _int_root

    t = ibis.table({"x": "int64"}, name="t")
    plan = json.loads(to_substrait_json(t.mutate(y=t.x**k)))
    sql = to_sql(plan, SNOWFLAKE)
    assert len(sql) < 2_000 + 30 * k, len(sql)
    hi = _int_root(2**63 - 1, k)
    assert hi**k <= 2**63 - 1 < (hi + 1) ** k
    lo = -(hi + 1) if k in (3, 63) else -hi
    assert f"BETWEEN {lo} AND {hi}" in sql
    sqlglot.parse_one(sql, read="snowflake")
