"""Window functions in DuckDB SQL through sverify's own lift
(`sverify.sql_lift`): the eval and round-trip checks, and the refusals."""

import json

import ibis
import pytest

from _sql_lift import SCHEMAS, TABLES
from sverify.engine import run_checker
from sverify.plan_json import Unsupported as Refused
from sverify_dev.lift import check
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")

#: Queries of the subset, each through the eval and round-trip checks.
QUERIES = [
    # A double's negation in a plan with decimals is written back as it reads
    # (TPC-DS q89's `-(sum_sales - avg_monthly_sales)`).
    "SELECT customer, s, -(s - avg(s) OVER ()) AS x"
    " FROM (SELECT customer, sum(cost) AS s FROM orders GROUP BY customer)",
    # DuckDB's AVG of a DECIMAL is a DOUBLE: the exact sum by the count, over
    # a window too, and arithmetic with it is in doubles (TPC-DS q89).
    "SELECT customer, avg(cost) OVER (PARTITION BY customer) AS a FROM orders",
    "SELECT id, cost - avg(cost) OVER (PARTITION BY customer) AS dev FROM orders",
    # Window functions; ties only where the function is the same on them.
    "SELECT id, row_number() OVER (PARTITION BY customer ORDER BY id) AS rn,"
    " rank() OVER (ORDER BY customer) AS r, dense_rank() OVER (ORDER BY customer) AS d"
    " FROM orders",
    "SELECT id, lag(amount) OVER (ORDER BY id) AS p, lead(amount, 2, -1) OVER (ORDER BY id DESC)"
    " AS n, first_value(amount) OVER (PARTITION BY customer ORDER BY id) AS f FROM orders",
    "SELECT id, sum(amount) OVER (PARTITION BY customer) AS s, avg(price) OVER () AS a,"
    " sum(amount) OVER (ORDER BY id) AS run,"
    " max(amount) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) AS m FROM orders",
    "SELECT id, ntile(2) OVER (ORDER BY id) AS nt, percent_rank() OVER (ORDER BY id) AS pr,"
    " cume_dist() OVER (ORDER BY id) AS cd, lag(amount * 2) OVER (ORDER BY id) AS l2 FROM orders",
    "SELECT customer, sum(amount) AS s, rank() OVER (ORDER BY sum(amount) DESC) AS r,"
    " avg(sum(amount)) OVER () AS a FROM orders GROUP BY customer",
    # A named WINDOW is written out where it is used (#319): alone, extended
    # with an ORDER BY or a frame the named one lacks, and one per function.
    "SELECT id, sum(amount) OVER w AS s, rank() OVER (w ORDER BY id) AS r,"
    " max(id) OVER (w ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS m"
    " FROM orders WINDOW w AS (PARTITION BY customer)",
    "SELECT id, sum(id) OVER a AS s, sum(id) OVER b AS t FROM orders"
    " WINDOW a AS (ORDER BY id), b AS (PARTITION BY customer ORDER BY id"
    " ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)",
    # A plain ranking ignores the frame, empty or not (#625).
    "SELECT id, rank() OVER (ORDER BY customer ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING) AS r,"
    " cume_dist() OVER (ORDER BY customer ROWS BETWEEN 3 FOLLOWING AND 1 FOLLOWING) AS c"
    " FROM orders",
    # Computed window partitions.
    "SELECT id, rank() OVER (PARTITION BY amount % 2 ORDER BY -amount, id) AS r FROM orders",
    # #811: IGNORE NULLS (last observation carried forward), and RANGE frames
    # with INTERVAL offsets over timestamps and dates.
    "SELECT id, last_value(qty IGNORE NULLS) OVER (ORDER BY id"
    " ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS locf,"
    " first_value(price IGNORE NULLS) OVER (ORDER BY id"
    " ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS nxt FROM orders",
    "SELECT id, sum(amount) OVER (ORDER BY placed"
    " RANGE BETWEEN INTERVAL 7 DAY PRECEDING AND CURRENT ROW) AS wk,"
    " count(*) OVER (ORDER BY day RANGE BETWEEN INTERVAL 31 DAYS PRECEDING"
    " AND INTERVAL '1' DAY FOLLOWING) AS n,"
    " max(id) OVER (ORDER BY placed RANGE BETWEEN INTERVAL '36 hours' PRECEDING"
    " AND INTERVAL 1 HOUR FOLLOWING) AS m FROM orders",
    "SELECT id, first(qty) OVER (ORDER BY id DESC) AS f, bool_or(qty > 3) OVER (ORDER BY id) AS b"
    " FROM orders",
]


@pytest.mark.parametrize("query", QUERIES)
def test_eval_and_round_trip(query):
    # A: DuckDB on the SQL, and Lean on the lifted plan. C: DuckDB on the
    # plan Lean writes back.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


#: The default frame, RANGE to the current row's last peer, beside functions
#: that read the order of ties (ruling 476 C).
DEFAULT_FRAME = (
    "SELECT id, last_value(qty IGNORE NULLS) OVER (ORDER BY {k}"
    " ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS locf,"
    " last_value(customer RESPECT NULLS) OVER (ORDER BY {k}) AS lv FROM orders"
)


def test_a_default_frame_last_value_over_unique_keys():
    """Over keys the caller promises are unique (`id`), the last peer is the
    row itself, and the round trip writes it (T3)."""
    result = check(DEFAULT_FRAME.format(k="id"), TABLES, deterministic=True)
    assert result.ok, f"{result.stage}: {result.detail}"


def test_a_default_frame_last_value_over_tied_keys_is_refused():
    """Over keys that can tie (`customer`), which tied row is last is the
    engine's: the round trip refuses and names the fill-forward's ROWS frame (T1, T2)."""
    result = check(DEFAULT_FRAME.format(k="customer"), TABLES)
    assert result.stage == "round trip"
    assert "last_value over a RANGE frame" in result.detail


@pytest.mark.parametrize("query", [q for q in QUERIES if isinstance(q, str)])
def test_the_reference_lift_is_checked_too(query):
    plan = json.dumps(lift(query, SCHEMAS, "portable").plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out


@pytest.mark.parametrize(
    ("query", "message"),
    [
        (
            "SELECT sum(id) OVER (w PARTITION BY customer) FROM orders"
            " WINDOW w AS (PARTITION BY customer)",
            "adds a PARTITION BY",
        ),
        (
            "SELECT sum(id) OVER (w ORDER BY qty) FROM orders WINDOW w AS (ORDER BY id)",
            "adds an ORDER BY",
        ),
        (
            "SELECT sum(id) OVER w FROM orders WINDOW v AS (ORDER BY id), w AS (v)",
            "defined from another named window",
        ),
        ("SELECT count(DISTINCT id) OVER () FROM orders", "DISTINCT in a window"),
        ("SELECT sum(id) OVER (ORDER BY id GROUPS 1 PRECEDING) FROM orders", "GROUPS frames"),
        (
            "SELECT sum(id) OVER (ORDER BY placed RANGE INTERVAL 1 MONTH PRECEDING) FROM orders",
            "months and years",
        ),
        (
            "SELECT sum(id) OVER (ORDER BY day RANGE INTERVAL 1 HOUR PRECEDING) FROM orders",
            "whole days",
        ),
        (
            "SELECT sum(id) OVER (ORDER BY id ROWS INTERVAL 1 DAY PRECEDING) FROM orders",
            "RANGE frame",
        ),
        ("SELECT lag(qty IGNORE NULLS) OVER (ORDER BY id) FROM orders", "not supported"),
        # A ranking with its own ORDER BY ranks within the frame (#625).
        *(
            (
                f"SELECT id, {f}(ORDER BY id) OVER (ORDER BY customer {frame}) FROM orders",
                "its own ORDER BY",
            )
            for f in ("rank", "percent_rank", "cume_dist", "row_number", "dense_rank")
            for frame in (
                "ROWS BETWEEN 3 FOLLOWING AND 1 FOLLOWING",
                "ROWS BETWEEN 1 PRECEDING AND 2 PRECEDING",
                "",
            )
        ),
        # DuckDB refuses these (#4351, L39, L40).
        (
            "SELECT sum(id) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED FOLLOWING AND CURRENT ROW)"
            " AS s FROM orders",
            "start of UNBOUNDED FOLLOWING",
        ),
        (
            "SELECT sum(id) OVER (ORDER BY id ROWS BETWEEN CURRENT ROW AND UNBOUNDED PRECEDING)"
            " AS s FROM orders",
            "end of UNBOUNDED PRECEDING",
        ),
        (
            "SELECT sum(id) OVER w AS s FROM orders WINDOW w AS (ORDER BY id), w AS (ORDER BY qty)",
            "defined twice",
        ),
    ],
)
def test_refusals_say_what(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, SCHEMAS)


@pytest.mark.parametrize(
    "query",
    [
        # `avg` of integers: the exact sum by the count, in doubles.
        "SELECT id, avg(amount) OVER (PARTITION BY customer) AS a FROM orders",
    ],
)
def test_the_generated_lift_is_duckdbs_with_nan_and_infinities(query):
    # With DuckDB's semantics, these come from Lean's generated lift table
    # (#268), which states NaN and ±inf exactly instead of refusing them.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("n", [0, 1])
def test_an_integer_range_offset_needs_a_number_or_a_date(n):
    """DuckDB has no `TIMESTAMP - INTEGER`; over a date the integer counts days."""
    read = {"i": "int32", "x": "float64", "m": "decimal(10, 2)", "d": "date"}
    refused = {"ts": "timestamp(6)", "tm": "time", "s": "string", "p": "boolean", "b": "binary"}
    schema = {"t": ibis.schema(read | refused)}
    sql = f"SELECT count(*) OVER (ORDER BY {{}} RANGE BETWEEN {n} PRECEDING AND CURRENT ROW) AS n"
    for key in read:
        lift(f"{sql.format(key)} FROM t", schema)
    for key in refused:
        with pytest.raises(Refused, match=f"frame offset {n} over a key of type"):
            lift(f"{sql.format(key)} FROM t", schema)


def test_range_frame_bounds_overflow_as_in_duckdb():
    """DuckDB computes a RANGE frame's bounds in its integer key's type and
    raises where one leaves it (`sql_export/range_frames.test`); the plan
    raises there too, and agrees elsewhere."""
    import pyarrow as pa

    from sverify.engine import connect, put_table, run_plan, written_plan
    from sverify_dev.lift import check

    sql = "SELECT sum(x) OVER (ORDER BY x RANGE BETWEEN 1 PRECEDING AND 1 FOLLOWING) AS s FROM t"
    schema = {"t": ibis.schema({"x": "int32"})}
    ok = pa.table({"x": pa.array([1, 2, None, 5], pa.int32())})
    result = check(sql, {"t": ok})
    assert result.ok, f"{result.stage}: {result.detail}"
    con = connect()
    put_table(con, "t", pa.table({"x": pa.array([2147483647, 2147483646], pa.int32())}))
    plan = json.dumps(lift(sql, schema).plan)
    with pytest.raises(Exception, match="Overflow"):
        run_plan(con, written_plan(plan), "duckdb")


@pytest.mark.parametrize(
    ("frame", "desc", "rows", "raises"),
    [
        # 128 does not fit a TINYINT: DuckDB adds in INTEGER, the literal's
        # type, where no TINYINT key overflows (#4351, L47).
        ("128 PRECEDING AND 128 FOLLOWING", "", [-128, 0, 127, None], False),
        ("128 PRECEDING AND 128 FOLLOWING", " DESC", [-128, 0, 127, None], False),
        # 2^63 - 1 is a BIGINT: the edge rows of that type overflow.
        ("9223372036854775807 PRECEDING AND CURRENT ROW", "", [-1, 0, 127], False),
        ("9223372036854775807 PRECEDING AND CURRENT ROW", "", [-2, 0], True),
        ("CURRENT ROW AND 9223372036854775807 FOLLOWING", " DESC", [-2], True),
        # 127 fits: the bound is a TINYINT, as before.
        ("127 PRECEDING AND CURRENT ROW", "", [-2, 0], True),
    ],
)
def test_a_range_offset_past_the_key_type_widens_as_in_duckdb(frame, desc, rows, raises):
    """duckdb-range-offset-widens: an offset the key's type cannot hold is
    added in the offset's type, so the plan raises only where DuckDB does."""
    import duckdb
    import pyarrow as pa

    from sverify.engine import connect, put_table, run_plan, written_plan

    sql = f"SELECT x, count(*) OVER (ORDER BY x{desc} RANGE BETWEEN {frame}) AS c FROM t"
    t = pa.table({"x": pa.array(rows, pa.int8())})
    if not raises:
        result = check(sql, {"t": t})
        assert result.ok, f"{result.stage}: {result.detail}"
        return
    native = duckdb.connect()
    native.register("t", t)
    with pytest.raises(duckdb.Error, match="Overflow"):
        native.sql(sql).fetchall()
    con = connect()
    put_table(con, "t", t)
    plan = json.dumps(lift(sql, {"t": ibis.schema({"x": "int8"})}).plan)
    with pytest.raises(Exception, match="RANGE frame bound|Overflow"):
        run_plan(con, written_plan(plan), "duckdb")


def test_a_range_offset_past_the_key_type_is_refused_where_it_does_not_widen():
    """spark-range-offset-cast: an engine that casts the offset to the key's
    type raises on every input, so a dialect without the widening refuses."""
    import dataclasses

    from sverify.sql_lift import lift as lift_with
    from sverify_duckdb.sql import DUCKDB_SQL

    casting = dataclasses.replace(DUCKDB_SQL, range_offset_widens=False)
    sql = "SELECT x, count(*) OVER (ORDER BY x RANGE BETWEEN 128 PRECEDING AND CURRENT ROW) AS c"
    with pytest.raises(Refused, match="cast the ORDER BY key to a wider integer type"):
        lift_with(sql + " FROM t", {"t": ibis.schema({"x": "int8"})}, "duckdb", surface=casting)


@pytest.mark.parametrize("f", ["min", "max", "first_value", "last_value", "bool_and"])
def test_a_range_frame_over_a_boolean_is_proved_where_the_key_is_bounded(f):
    """#5719: the reference evaluates a boolean CASE whole, so the guard on
    the frame's bounds is one over integers. A bound on the key rules the
    overflow out, as for an integer argument, and the report asks for it."""
    import sverify as sv

    sql = (
        f"SELECT k, {f}(b) OVER (PARTITION BY g ORDER BY k"
        " RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS v FROM t"
    )
    tables = {"t": {"g": "BIGINT", "k": "BIGINT", "b": "BOOLEAN"}}
    free = sv.verify(sql, tables=tables)
    assert free.verdict == "unproved" and "state `k >= " in str(free)
    bounded = sv.verify(sql, tables=tables, requires={"t": ["k BETWEEN 0 AND 1000"]})
    assert bounded.verdict == "proved", str(bounded)


def test_a_range_frame_over_a_boolean_gives_duckdbs_rows_and_raises_where_it_does():
    import pyarrow as pa

    from sverify.engine import connect, put_table, run_plan, written_plan

    def t(keys, values):
        return {"t": pa.table({"k": pa.array(keys, pa.int8()), "b": pa.array(values, pa.bool_())})}

    sql = (
        "SELECT k, min(b) OVER (ORDER BY k RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS lo,"
        " max(b) OVER (ORDER BY k RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS hi FROM t"
    )
    result = check(sql, t([-127, 1, 2, 2, 4, None], [True, True, False, None, None, False]))
    assert result.ok, f"{result.stage}: {result.detail}"
    # -128 - 1 leaves the TINYINT.
    edge = t([-128, 1], [True, False])
    result = check(sql, edge)
    assert not result.ok and "Overflow" in str(result.detail)
    con = connect("duckdb")
    put_table(con, "t", edge["t"])
    plan = json.dumps(lift(sql, {"t": ibis.schema({"k": "int8", "b": "boolean"})}).plan)
    with pytest.raises(Exception, match="RANGE frame bound|Overflow"):
        run_plan(con, written_plan(plan), "duckdb")


_BACK = "OVER (ORDER BY qty RANGE BETWEEN 2 PRECEDING AND CURRENT ROW)"
_AHEAD = "OVER (ORDER BY qty RANGE BETWEEN CURRENT ROW AND 2 FOLLOWING)"
_OTHER = "OVER (ORDER BY k RANGE BETWEEN 2 PRECEDING AND CURRENT ROW)"
_IN = "qty BETWEEN 0 AND 1000"


@pytest.mark.parametrize("key", ["INTEGER", "BIGINT"])
@pytest.mark.parametrize(
    "query",
    [
        f"SELECT id, CASE WHEN {_IN} THEN count(*) {_BACK} END AS s FROM t",
        f"SELECT id, CASE WHEN {_IN} THEN count(*) {_AHEAD} END AS s FROM t",
        f"SELECT id, CASE WHEN {_IN} THEN min(b) {_BACK} END AS s FROM t",
        f"SELECT id, CASE WHEN {_IN} THEN count(*) {_BACK} END AS s,"
        f" CASE WHEN k BETWEEN 0 AND 1000 THEN count(*) {_OTHER} END AS u FROM t",
        f"SELECT id, {_IN} AND count(*) {_BACK} > 1 AS s FROM t",
        f"SELECT id, qty IS NULL OR NOT ({_IN}) OR count(*) {_BACK} > 1 AS s FROM t",
        f"SELECT id, coalesce(CASE WHEN qty < 0 THEN 0 END, count(*) {_AHEAD}) AS s FROM t",
        f"SELECT id FROM t ORDER BY CASE WHEN {_IN} THEN count(*) {_BACK} END, id",
        f"SELECT id FROM t QUALIFY {_IN} AND count(*) {_BACK} > 0",
        f"SELECT id FROM (SELECT id, count(*) {_BACK} AS s FROM t)",
        f"SELECT id, CASE WHEN {_IN} THEN sum(id) {_BACK} END AS s FROM t",
        f"SELECT qty, CASE WHEN {_IN} THEN count(*) {_BACK} END AS s FROM t GROUP BY qty",
        "SELECT id, CASE WHEN id > 9 THEN"
        f" count(*) {_BACK.replace('qty', 'max(qty)')} END AS s FROM t GROUP BY id",
        f"SELECT id, CASE WHEN m > 0 THEN count(*) {_BACK.replace('qty', 'm')} END AS s"
        " FROM (SELECT id, max(qty) OVER (PARTITION BY k) AS m FROM t)",
        f"SELECT id, s FROM (SELECT id, qty, count(*) {_BACK} AS s FROM t) WHERE {_IN}",
    ],
)
def test_a_range_frames_bound_is_checked_on_rows_whose_value_nothing_reads(key, query):
    """#6399: DuckDB computes the bound on every row of the window, so a `CASE`, `AND` or `OR`
    around the window's value doesn't rule its overflow out. A bound on the key does."""
    import duckdb

    import sverify as sv

    def rows(sql, *qty):
        con = duckdb.connect()
        con.execute(f"CREATE TABLE t (id BIGINT, qty {key}, k BIGINT, b BOOLEAN)")
        con.executemany(
            "INSERT INTO t VALUES (?, ?, ?, ?)",
            [(i, q, q if q in (None, 1, 2) else 5, True) for i, q in enumerate(qty)],
        )
        return sorted(map(repr, con.execute(sql).fetchall()))

    tables = {"t": {"id": "BIGINT", "qty": key, "k": "BIGINT", "b": "BOOLEAN"}}
    free = sv.verify(query, tables=tables)
    assert free.verdict == "unproved" and "RANGE frame bound" in str(free), str(free)
    end = 2 ** (31 if key == "INTEGER" else 63)
    if not query.startswith(
        "SELECT id FROM ("
    ):  # DuckDB leaves out a window whose value nothing reads
        with pytest.raises(duckdb.OutOfRangeException):
            rows(query, 1, end - 1 if "FOLLOWING" in query else -end)
    bounds = [_IN, "k BETWEEN 0 AND 1000"]
    bounded = sv.verify(query, tables=tables, requires={"t": bounds})
    summed = "sum(" in query  # its total has a check of its own
    assert bounded.verdict == ("proved_with_checks" if summed else "proved"), str(bounded)
    ok = (1, 2, 900, None, None)
    assert rows(bounded.to_sql("duckdb"), *ok) == rows(query, *ok)


def test_windows_over_one_range_frame_check_its_bound_once():
    schema = {"t": ibis.schema({"id": "int64", "qty": "int64"})}

    def checks(query):
        return json.dumps(lift(query, schema).plan).count("Overflow in a RANGE frame bound")

    assert checks(f"SELECT count(*) {_BACK} AS n, min(id) {_BACK} AS lo FROM t") == 1
    assert checks(f"SELECT count(*) {_BACK} AS n, min(id) {_AHEAD} AS lo FROM t") == 2


def test_range_frame_bound_guard_is_written_for_spark_and_snowflake():
    """The guard on a RANGE frame's integer bounds (`sverify_raise`) is
    written wherever the dialect raises (`EngineEntry.guards`): DuckDB, Spark and
    Snowflake. The date guards stay DuckDB's."""
    from sverify.engine import written_plan
    from sverify.sql import dialect_of, to_sql

    sql = "SELECT x, sum(x) OVER (ORDER BY x RANGE BETWEEN 1 PRECEDING AND 1 FOLLOWING) AS s FROM t"
    plan = json.loads(written_plan(json.dumps(lift(sql, {"t": ibis.schema({"x": "int32"})}).plan)))
    for name, fails in (("duckdb", "error("), ("spark", "raise_error("), ("snowflake", "CAST(")):
        written = to_sql(plan, dialect_of(name), deterministic=True)
        assert fails in written and "RANGE frame bound" in written, name
    from sverify import _support

    # Polars writes no SQL and runs the guard itself (#5721).
    _support.check(plan, "polars")


@pytest.mark.parametrize(
    "offset",
    ["INTERVAL 1 DAY", "INTERVAL '1 day 1 hour'", "INTERVAL 1 WEEK", "INTERVAL '2d'",
     "INTERVAL '1w'", "INTERVAL '1 days 0 hours'"],
)  # fmt: skip
def test_a_day_over_a_timestamptz_is_refused(offset):
    """DuckDB adds a day in the session's time zone, 23 or 25 hours across a
    daylight saving change (#4351, L23); an offset in hours is fixed."""
    schema = {"tz": ibis.schema({"ts": "timestamp('UTC')"})}
    frame = "PRECEDING AND CURRENT ROW) AS n FROM tz"
    with pytest.raises(Refused, match="session time zone"):
        lift(f"SELECT count(*) OVER (ORDER BY ts RANGE BETWEEN {offset} {frame}", schema)
    for hours in ("INTERVAL 23 HOUR", "INTERVAL 30 HOURS", "INTERVAL 1440 MINUTES", "INTERVAL '3h'",
                  "INTERVAL '0 days 25 hours'"):  # fmt: skip
        lift(f"SELECT count(*) OVER (ORDER BY ts RANGE BETWEEN {hours} {frame}", schema)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, sum(amount) OVER (PARTITION BY customer) AS s FROM orders",
        "SELECT id, avg(amount) OVER (ORDER BY id) AS a FROM orders",
        "SELECT id, sum(cost) OVER (PARTITION BY customer) AS s FROM orders",
        "SELECT id, rank() OVER (ORDER BY customer) AS r FROM orders",
    ],
)
def test_spark_s_window_gate_leaves_duckdb_s_reading(query):
    """Spark's gate refuses a windowed SUM or AVG of integers or decimals, and
    Spark's INT ranks (ruling 481 K3a, amendment E); DuckDB's lift reads them as
    before (C3)."""
    lifted = lift(query, SCHEMAS)
    if "rank" in query:
        assert lifted.schema["r"].is_int64()
