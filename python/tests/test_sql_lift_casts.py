"""Casts in DuckDB SQL through sverify's own lift (`sverify.sql_lift`):
the eval and round-trip checks, the semantics' casts, and the refusals."""

import datetime as dt_
import json

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import sverify as sv
from _sql_lift import SCHEMAS, TABLES
from sverify.engine import run_checker
from sverify.plan_json import Unsupported as Refused
from sverify_dev.lift import check
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")

#: Queries of the subset, each through the eval and round-trip checks.
QUERIES = [
    # An integer to BOOLEAN is `x <> 0`, NULL for NULL (dbt-real).
    "SELECT id, CAST(qty AS BOOLEAN) AS a, CAST(amount - 5 AS BOOLEAN) AS b,"
    " CAST(0 AS BOOLEAN) AS c, CAST(-3 AS BOOLEAN) AS d FROM orders",
    "SELECT id, CAST(qty AS DOUBLE) / 4 AS x, CAST(amount AS INTEGER) AS i,"
    " CAST(qty AS BIGINT) AS b FROM orders",
    # Casts from VARCHAR (#806): DuckDB's rules, black boxes Lean evaluates.
    "SELECT id, TRY_CAST(customer AS BIGINT) AS b, TRY_CAST(customer AS DOUBLE) AS d,"
    " TRY_CAST(customer AS BOOLEAN) AS t, TRY_CAST(customer AS DATE) AS dt,"
    " TRY_CAST(customer AS TIMESTAMP) AS ts, TRY_CAST(customer AS SMALLINT) AS s FROM orders",
    "SELECT id, CAST(CAST(amount AS VARCHAR) || '.5' AS BIGINT) AS b,"
    " CAST(' ' || CAST(qty AS VARCHAR) || 'e1 ' AS DOUBLE) AS d,"
    " CAST('2024-1-' || CAST(amount + 1 AS VARCHAR) AS DATE) AS dt,"
    " CAST('2024-01-05T1' || CAST(amount AS VARCHAR) || ':30:00.25' AS TIMESTAMP) AS ts,"
    " TRY_CAST('12.3 p' AS DOUBLE) AS flagged, TRY_CAST(':' AS DOUBLE) AS missing FROM orders",
    # A decimal to an integer or a coarser scale rounds half away from zero (#322).
    "SELECT id, CAST(cost AS BIGINT) AS i, CAST(cost AS INTEGER) AS n,"
    " CAST(cost AS DECIMAL(15, 1)) AS d, CAST(cost AS DECIMAL(5, 0)) AS w FROM orders",
    "SELECT CAST(2.5 AS BIGINT) AS a, CAST(-2.5 AS BIGINT) AS b, CAST(0.49 AS BIGINT) AS c",
    # Booleans and dates to text (#346): DuckDB's own `true`/`false` and `YYYY-MM-DD`, NULLs kept.
    "SELECT id, CAST(qty > 3 AS VARCHAR) AS b, CAST(NOT (qty > 3) AS VARCHAR) AS n,"
    " CAST(day AS VARCHAR) AS d FROM orders",
    # A decimal's text (D72): the scale's digits, a sign for a negative value.
    "SELECT id, CAST(cost AS VARCHAR) AS c, CAST(CAST(cost AS DECIMAL(8, 5)) AS VARCHAR) AS w,"
    " CAST(CAST(cost AS DECIMAL(20, 0)) AS VARCHAR) AS z FROM orders",
    "SELECT CAST(CAST('-0.05' AS DECIMAL(10, 2)) AS VARCHAR) AS a,"
    " CAST(CAST('12' AS DECIMAL(10, 0)) AS VARCHAR) AS b,"
    " CAST(CAST('0.0000001' AS DECIMAL(20, 10)) AS VARCHAR) AS c",
    # `DECIMAL(p)` is `DECIMAL(p, 0)` in DuckDB: '123.4' rounds to 123.
    "SELECT '123.4'::DECIMAL(9)::VARCHAR AS v, '123.4'::DECIMAL(9)::DOUBLE AS d,"
    " '-0.5'::DECIMAL(4)::VARCHAR AS n",
    "SELECT CAST(TRUE AS VARCHAR) AS t, CAST(FALSE AS VARCHAR) AS f,"
    " CAST(DATE '0001-01-01' AS VARCHAR) AS lo, CAST(DATE '9999-12-31' AS VARCHAR) AS hi,"
    " CAST(DATE '1970-01-01' AS VARCHAR) AS epoch",
    # A typed NULL string (#4351, L70).
    "SELECT id, CAST(CAST(NULL AS VARCHAR) AS DECIMAL(10, 2)) AS v FROM orders",
]


@pytest.mark.parametrize("query", QUERIES)
def test_eval_and_round_trip(query):
    # A: DuckDB on the SQL, and Lean on the lifted plan. C: DuckDB on the
    # plan Lean writes back.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("query", [q for q in QUERIES if isinstance(q, str)])
def test_the_reference_lift_is_checked_too(query):
    plan = json.dumps(lift(query, SCHEMAS, "portable").plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_a_double_cast_to_bigint_rounds_half_to_even(semantics):
    # DuckDB's cast rounds (R9), and the lifted text means DuckDB's value under both
    # semantics (D54, D55): the plan is the cast of the half-even round.
    lifted = lift("SELECT CAST(price AS BIGINT) AS i FROM orders", SCHEMAS, semantics)
    plan = json.dumps(lifted.plan)
    assert '"rounding"' in plan and "TIE_TO_EVEN" in plan


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_a_narrower_integer_cast_of_a_double_is_refused_with_its_spellings(semantics):
    with pytest.raises(Refused, match=r"CAST\(x AS BIGINT\)"):
        lift("SELECT CAST(price AS INTEGER) AS i FROM orders", SCHEMAS, semantics)
    spelled = "SELECT CAST(round(price) AS INTEGER) AS i FROM orders"
    assert lift(spelled, SCHEMAS, semantics).schema == ibis.schema({"i": "int32"})


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("SELECT '1e38'::DECIMAL(38,0)", "does not fit"),
        # DuckDB raises on these, which Python's Decimal reads.
        ("SELECT '_12.12'::DECIMAL(4,2)", "not supported"),
        ("SELECT '12_.12'::DECIMAL(4,2)", "not supported"),
        ("SELECT '1e-9999999999'::DECIMAL", "not supported"),
        # Python's Decimal reads any script's digits, DuckDB only ASCII (#4599).
        ("SELECT '١٢'::DECIMAL(5,1)", "not supported"),
        ("SELECT '１２'::DECIMAL(5,1)", "not supported"),
        ('SELECT 42::TINYINT::"null"', "CAST to"),
        ("SELECT TRY_CAST(id AS INT) FROM orders", "TRY_CAST"),
        ("SELECT CAST(customer AS DECIMAL(10, 2)) AS d FROM orders", "#27"),
        # DuckDB casts an aggregate's argument before its FILTER.
        ("SELECT count(customer::INTEGER) FILTER (WHERE id > 1) AS c FROM orders", "use TRY_CAST"),
        ("SELECT CAST(price AS HUGEINT) FROM orders", "HUGEINT"),
        # Unsigned integers are outside the core (#618): a constant above the
        # signed range is refused, never read as a negative.
        ("SELECT '340282366920938463463374607431768211455'::UHUGEINT", "HUGEINT"),
        ("SELECT 340282366920938463463374607431768211455 AS x", "HUGEINT"),
        ("SELECT 18446744073709551615::UBIGINT", "unsigned"),
        ("SELECT 9223372036854775808::UBIGINT", "unsigned"),
        ("SELECT 4294967295::UINTEGER", "unsigned"),
        ("SELECT CAST(id AS UINTEGER) FROM orders", "unsigned"),
        ("SELECT CAST(NULL AS INT[3]) FROM orders", "fixed-size array"),
        # DuckDB's TIMESTAMP(0) is seconds, TIMESTAMP(1) milliseconds,
        # TIMESTAMP(7) nanoseconds (#626).
        ("SELECT '2020-01-01 01:23:45.123456789'::TIMESTAMP(0)", "precision"),
        ("SELECT '2020-01-01 01:23:45.123456789'::TIMESTAMP(1)", "precision"),
        ("SELECT '2020-01-01 01:23:45.123456789'::TIMESTAMP(7)", "precision"),
    ],
)
def test_refusals_say_what(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, SCHEMAS)


def test_constants_out_of_range_are_cast_not_folded():
    # `200::TINYINT` raises in DuckDB: the plan casts, it doesn't hold an
    # INT8 literal of 200.
    plan = lift("SELECT 200::TINYINT AS x, 100::TINYINT AS y", {}).plan
    exprs = plan["relations"][0]["root"]["input"]["project"]["expressions"]
    assert "cast" in exprs[0] and exprs[1] == {"literal": {"i8": 100}}


def test_a_string_read_as_a_decimal_rounds_as_duckdb():
    # Half away from zero past the scale; DuckDB raises only where the
    # rounded value does not fit.
    query = (
        "SELECT '1.5'::DECIMAL(2,0) AS a, '-2.5'::DECIMAL(2,0) AS b,"
        " '1.25'::DECIMAL(3,1) AS c, '9.4'::DECIMAL(1,0) AS d"
    )
    result = check(query, {})
    assert result.ok, f"{result.stage}: {result.detail}"
    with pytest.raises(Refused, match="does not fit"):
        lift("SELECT '9.99'::DECIMAL(1,0)", {})


@pytest.mark.parametrize("p", [4, 5, 6])
def test_a_microsecond_precision_is_the_models(p):
    # DuckDB reads TIMESTAMP(4) to TIMESTAMP(6) as microseconds.
    plan = lift(f"SELECT '2020-01-01 01:23:45.123456'::TIMESTAMP({p}) AS t", {})
    assert plan.schema == lift("SELECT '2020-01-01 01:23:45.123456'::TIMESTAMP AS t", {}).schema


#: Strings of numbers in the subset Lean evaluates, and strings DuckDB
#: rejects for sure: a character no number has (`DuckDB/VarcharCasts.lean`).
_NUMBERS = st.from_regex(r"\A *[+-]?(\d{1,8}(\.\d{0,5})?|\.\d{1,5})([eE][+-]?\d{1,2})? *\Z")
_NOT_NUMBERS = st.from_regex(r"\A[0-9.]{0,3}[:,%p]{1,2}[0-9]{0,3}\Z")
_BOOLEANS = st.sampled_from(["true", "T", "yes", "Y", "1", "false", "f", "No", "n", "0", " t",
                             "on", "", "tru", "01"])  # fmt: skip


def _date_text(d: dt_.date, short: bool, sep: str) -> str:
    return f"{d.year:04d}{sep}{d.month}{sep}{d.day}" if short else d.isoformat()


_DATES = st.builds(
    _date_text,
    st.dates(dt_.date(1, 1, 1), dt_.date(9999, 12, 31)),
    st.booleans(),
    st.sampled_from(["-", "/", " "]),
)
_BAD_DATES = st.sampled_from(["2024-13-01", "2023-02-29", "2024-04-31", "2024-00-10", "x", ""])
_TIMESTAMPS = st.builds(
    lambda t, sep, digits: (
        t.isoformat(sep=sep, timespec="seconds")
        + ("." + f"{t.microsecond:06d}{t.microsecond % 1000:03d}"[:digits] if digits else "")
    ),
    st.datetimes(dt_.datetime(1, 1, 1), dt_.datetime(9999, 12, 31, 23, 59, 59)),
    st.sampled_from([" ", "T"]),
    st.integers(0, 9),
)


@settings(max_examples=40, deadline=None)
@given(
    vs=st.lists(
        st.one_of(st.none(), _NUMBERS, _NOT_NUMBERS, _BOOLEANS, _DATES, _BAD_DATES, _TIMESTAMPS),
        max_size=10,
    )
)
def test_casts_from_varchar_on_random_strings(vs):
    """`TRY_CAST` of strings to each type through the eval and round-trip checks (#806):
    DuckDB on the SQL, Lean's evaluators on the plan, DuckDB on the plan Lean
    writes back."""
    t = pa.table({"s": pa.array(vs, pa.string())})
    query = (
        "SELECT s, TRY_CAST(s AS BIGINT) AS b, TRY_CAST(s AS INTEGER) AS i,"
        " TRY_CAST(s AS DOUBLE) AS d, TRY_CAST(s AS BOOLEAN) AS t, TRY_CAST(s AS DATE) AS dt,"
        " TRY_CAST(s AS TIMESTAMP) AS ts FROM t"
    )
    result = check(query, {"t": t})
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    ("value", "kind"),
    [("12.3 p", "BIGINT"), (":", "DOUBLE"), ("maybe", "BOOLEAN"), ("2023-02-29", "DATE"),
     ("2024-01-05 23:60", "TIMESTAMP")],
)  # fmt: skip
def test_a_cast_of_a_bad_string_raises(value, kind):
    """`CAST` raises where `TRY_CAST` is NULL: the plan Lean writes back
    raises on DuckDB, and `verify` reports a domain error (#806)."""
    import sverify as sv
    from sverify.engine import connect, run_plan, written_plan

    sql = f"SELECT CAST(s AS {kind}) AS x FROM t"
    schemas = {"t": ibis.schema({"s": "string"})}
    con = connect()
    con.put("t", pa.table({"s": [value]}))
    with pytest.raises(Exception, match="(?i)conversion|could not convert|invalid"):
        run_plan(con, written_plan(json.dumps(lift(sql, schemas).plan)), "duckdb")
    report = sv.verify(sql, tables=schemas, counterexamples=0, on_inferred="off")
    assert "domain error" in [e.kind for e in report.errors]
    tried = sv.verify(sql.replace("CAST", "TRY_CAST"), tables=schemas, counterexamples=0)
    assert not tried.errors, tried.errors


def test_a_try_cast_to_a_number_proves_nothing_more():
    """`TRY_CAST` may be NULL; `CAST` is not NULL for a string, or raises."""
    import sverify as sv

    schemas = {"t": ibis.schema({"s": "!string"})}
    cast = sv.verify("SELECT CAST(s AS DOUBLE) AS x FROM t", tables=schemas,
                     ensures=["x IS NOT NULL"], counterexamples=0)  # fmt: skip
    assert all(c.proved for c in cast.ensures), cast
    tried = sv.verify("SELECT TRY_CAST(s AS DOUBLE) AS x FROM t", tables=schemas,
                      ensures=["x IS NOT NULL"], counterexamples=0)  # fmt: skip
    assert not any(c.proved for c in tried.ensures), tried


#: `CAST(round(x) AS BIGINT)` at the points where DuckDB's half-to-even cast
#: and the model's truncation could part (#1655, Fable's ruling on #1608 item
#: 9): halves, the zeros, and values DuckDB raises on.
ROUNDED_FINITE = [0.5, 1.5, 2.5, -0.5, -1.5, -0.0, 0.4, -0.4, 1e15 + 0.5]
ROUNDED_RAISING = [float("nan"), float("inf"), float("-inf"), 2.0**63]


@pytest.mark.parametrize("fn", ["round", "floor", "ceil"])
@pytest.mark.parametrize("x", ROUNDED_FINITE)
def test_a_cast_of_a_rounded_double_lifts_as_duckdb_computes_it(fn, x):
    """The argument is integral, so DuckDB's cast has no tie to break:
    the eval and round-trip checks agree at the halves and at `-0.0`."""
    result = check(f"SELECT CAST({fn}(x) AS BIGINT) AS b FROM t", {"t": pa.table({"x": [x]})})
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("fn", ["round", "floor", "ceil"])
def test_a_cast_of_a_rounded_double_raises_where_duckdb_does(fn):
    """NaN, `±∞` and `2⁶³` fail in DuckDB's cast. The lifted plan's cast may
    raise too: verify names it until bounds on `x` rule the failure out."""
    import sverify as sv

    query = f"SELECT CAST({fn}(x) AS BIGINT) AS b FROM t"
    for x in ROUNDED_RAISING:
        assert check(query, {"t": pa.table({"x": [x]})}).stage == "duckdb", x
    tables = {"t": ibis.schema({"x": "!float64"})}
    loose = sv.verify(query, tables=tables, semantics="duckdb", counterexamples=0)
    assert [e.kind for e in loose.errors] == ["cast out of range"], loose
    bounded = sv.verify(query, tables=tables, semantics="duckdb",
                        requires=["x > -1e9 AND x < 1e9"], counterexamples=0)  # fmt: skip
    assert bounded.verdict == "proved", bounded


#: `cast/float_integer_cast.test` (DuckDB 2.0.0): DuckDB rounds a REAL to the
#: nearest integer, and raises past the type's range after rounding (#2152).
FLOAT_CASTS = [
    *(
        f"SELECT CAST(0.55::FLOAT AS {t}) AS x"
        for t in ("TINYINT", "SMALLINT", "INTEGER", "BIGINT")
    ),
    *(f"SELECT CAST(1.5::FLOAT AS {t}) AS x" for t in ("TINYINT", "SMALLINT", "INTEGER", "BIGINT")),
    "SELECT CAST(127.5::FLOAT AS TINYINT) AS x",
    "SELECT CAST(127.6::FLOAT AS TINYINT) AS x",
    "SELECT CAST(32767.5::FLOAT AS SMALLINT) AS x",
]


@pytest.mark.parametrize("query", FLOAT_CASTS)
def test_a_float_cast_to_an_integer_is_refused_as_a_double_one(query):
    """The model's cast truncates: 0 for `0.55::FLOAT`, where DuckDB gives 1.
    A REAL is refused as a DOUBLE is, under both semantics (D54)."""
    for semantics in ("duckdb", "portable"):
        with pytest.raises(Refused, match=r"float32 .* rounds .*CAST\(x AS DOUBLE\)"):
            lift(query, {}, semantics)


def test_a_float_column_cast_to_an_integer_is_refused():
    schema = {"t": ibis.schema({"x": "float32"})}
    for semantics in ("duckdb", "portable"):
        with pytest.raises(Refused, match=r"float32 .* rounds .*CAST\(x AS DOUBLE\)"):
            lift("SELECT CAST(x AS INTEGER) AS i FROM t", schema, semantics)
    # The hint's spelling lifts.
    lift("SELECT CAST(round(CAST(x AS DOUBLE)) AS BIGINT) AS i FROM t", schema, "portable")


@pytest.mark.parametrize("value", ["1e400", "1e100000000", "-1e400", "1e30"])
def test_a_constant_past_the_decimals_digits_is_cast_in_the_plan(value):
    """#4351: a constant too large for the decimal is not folded; the plan
    casts it, which raises as DuckDB's cast does. It ended in a Python
    `InvalidOperation`."""
    got = lift(f"SELECT CAST({value} AS DECIMAL(10, 2)) AS v FROM orders", SCHEMAS)
    assert '"cast"' in json.dumps(got.plan)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT CAST(NULL AS DATE) + 1 AS o",
        "SELECT 1 + CAST(NULL AS DATE) AS o",
        "SELECT CAST(NULL AS DATE) - 1 AS o",
        "SELECT CAST(NULL AS DATE) + INTERVAL 1 DAY AS o",
        "SELECT d AS o FROM t UNION ALL SELECT CAST(NULL AS DATE) + 1",
        "SELECT CASE WHEN d > DATE '2025-01-01' THEN d ELSE CAST(NULL AS DATE) + 1 END AS o FROM t",
        "SELECT CAST(NULL AS VARCHAR[]) AS o",
        "SELECT CAST(NULL AS DOUBLE[][]) AS o",
        "SELECT CASE WHEN d IS NULL THEN CAST(NULL AS BIGINT[]) END AS o FROM t",
        "SELECT DISTINCT CAST(NULL AS DATE[]) AS o FROM t",
    ],
)
def test_a_typed_null_keeps_its_type(query):
    """A table stored from the result had a TIMESTAMP, or DuckDB's type "NULL" (#6370)."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT DATE '2024-01-01' AS d")
    report = sv.verify(query, tables={"t": {"d": "DATE"}})
    assert report.verdict == sv.Verdict.PROVED
    want, got = (con.execute(q) for q in (query, report.to_sql("duckdb")))
    assert got.description == want.description


#: Lists that hold no value, and what is read out of one.
OPEN_LISTS = [
    "(NULL::BIGINT[])[1]",
    "(NULL::DATE[])[1]",
    "list_extract(NULL::VARCHAR[], -1)",
    "(NULL::DECIMAL(9, 2)[][])[1][1]",
    "(CASE WHEN id > 9 THEN NULL::BIGINT[] END)[1]",
    "[(NULL::BIGINT[])[1], id]",
    "[id, (CASE WHEN id > 9 THEN NULL::BIGINT[] END)[1]]",
    "[(NULL::DATE[])[1]]",
    "[NULL::DATE]",
    "[[NULL::DATE]]",
    "[NULL::VARCHAR, NULL][1]",
    "[[NULL::DATE]][1][1]",
]


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("value", OPEN_LISTS)
def test_an_element_of_a_list_of_nulls_keeps_its_type(value, semantics):
    """The column came back as VARCHAR or BIGINT, or the query failed (#6591)."""
    query = f"SELECT {value} AS o FROM t"
    con = duckdb.connect()
    con.execute("CREATE TABLE t AS SELECT 1::BIGINT AS id")
    report = sv.verify(query, tables={"t": {"id": "BIGINT"}}, semantics=semantics)
    assert report.verdict == sv.Verdict.PROVED
    want, got = (con.sql(q) for q in (query, report.to_sql("duckdb")))
    assert got.types == want.types
    assert got.fetchall() == want.fetchall()


@pytest.mark.parametrize(
    ("value", "want"),
    [
        ("(NULL::INTEGER[])[1]", pa.int32()),
        ("(NULL::SMALLINT[][])[1][1]", pa.int16()),
        ("(NULL::DATE[])[1]", pa.date32()),
        # A list literal that begins with a `NULL` has no kind of its own either.
        ("([NULL::INTEGER])[1]", pa.int32()),
        ("([NULL::SMALLINT])[1]", pa.int16()),
        ("([NULL, 70000])[2]", pa.int32()),
        ("([[NULL::INTEGER], [7::INTEGER]])[2][1]", pa.int32()),
        ("([[NULL::INTEGER], [7::INTEGER]])[1][1]", pa.int32()),
        ("([NULL::BIGINT, 7])[1]", pa.int64()),
        ("(CASE WHEN id > 0 THEN [NULL::INTEGER, 7::INTEGER] END)[2]", pa.int32()),
    ],
)
def test_a_run_gives_an_element_of_an_open_list_its_type(value, want):
    """The report said `int32`, and the run gave text (#6591)."""
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1]}))
    report = sv.verify(f"SELECT {value} AS o FROM t", tables={"t": {"id": "BIGINT"}})
    out = report.run(con, "duckdb")
    assert report.output["o"] == ibis.schema(pa.schema([("o", want)]))["o"]
    assert out.schema.field("o").type == want
    native = duckdb.connect().execute(f"SELECT {value} AS o FROM (SELECT 1 AS id)")
    assert [(row["o"],) for row in out.to_pylist()] == native.fetchall()


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize(
    ("query", "want"),
    [
        ("SELECT {} AS o, count(*) AS c FROM t GROUP BY 1", "key"),
        ("SELECT g, {} AS o, max(id) AS c FROM t GROUP BY 1, 2", "key"),
        ("SELECT {} AS o FROM t GROUP BY 1", "key"),
        ("SELECT max({}) AS o FROM t", "value"),
        ("SELECT g, min({}) FILTER (WHERE id > 1) AS o FROM t GROUP BY g", "value"),
        ("SELECT id, max({}) OVER (PARTITION BY g) AS o, count({0}) OVER () AS n FROM t", "value"),
        ("SELECT max(v) AS o FROM (SELECT {} AS v FROM t)", "value"),
    ],
)
@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("NULL::DATE", pa.date32()),
        ("NULL::DOUBLE", pa.float64()),
        ("NULL::BIGINT", pa.int64()),
        ("NULL::VARCHAR", pa.string()),
        ("(NULL::BIGINT[])[1]", pa.int64()),
        ("(NULL::DATE[])[1]", pa.date32()),
    ],
)
def test_a_null_keeps_its_type_as_a_key_and_an_argument(value, kind, query, want, engine):
    """A key came back as another type, and an aggregate was proved and then refused (#6709)."""
    pytest.importorskip(engine)
    query = query.replace("{0}", "{}").replace("{}", value)
    con = sv.connect("duckdb")
    table = pa.table({"id": [1, 2], "g": [1, 1]})
    con.put("t", table)
    report = sv.verify(query, tables={"t": {"id": "BIGINT", "g": "BIGINT"}})
    out = report.run(con, engine)
    assert out.schema.field("o").type in (kind, pa.large_string() if kind == pa.string() else kind)
    db = duckdb.connect()
    db.register("t", table)
    rows = sorted((tuple(r.values()) for r in out.to_pylist()), key=str)
    assert rows == sorted(db.execute(query).fetchall(), key=str)


@pytest.mark.parametrize("name", ["sum", "avg"])
@pytest.mark.parametrize("rest", ["", " OVER (PARTITION BY g)"])
@pytest.mark.parametrize("value", ["NULL::DOUBLE", "NULL::BIGINT", "NULL::DECIMAL(9, 2)"])
def test_a_sum_over_a_typed_null_is_null(value, rest, name):
    """`sum of this type is not supported`, after a proof (#6709)."""
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1, 2], "g": [1, 1]}))
    query = f"SELECT {name}({value}){rest} AS o FROM t"
    out = sv.verify(query, tables={"t": {"id": "BIGINT", "g": "BIGINT"}}).run(con, "duckdb")
    assert set(out["o"].to_pylist()) == {None}


@pytest.mark.parametrize(
    "value",
    ["mad(NULL::FLOAT)", "first(NULL::STRUCT(i INTEGER))", "any_value(NULL::STRUCT(i INTEGER)[])"],
)
def test_an_aggregate_of_a_null_float_or_struct_runs(value):
    """The model has no `mad` of a `FLOAT` and the writer no column of `NULL` structs. Neither
    matters for a `NULL` (#6709, DuckDB's `test_mad` and `test_parallel_nested_aggregates`)."""
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1, 2], "g": [1, 1]}))
    query = f"SELECT g, {value} AS o FROM t GROUP BY g"
    out = sv.verify(query, tables={"t": {"id": "BIGINT", "g": "BIGINT"}}).run(con, "duckdb")
    assert out.to_pylist() == [{"g": 1, "o": None}]


@pytest.mark.parametrize(
    "query",
    [
        "SELECT avg(v) AS o FROM (SELECT NULL::BIGINT AS v FROM t)",
        "SELECT max(NULL::DATE) AS o FROM (SELECT NULL::BIGINT AS v FROM t)",
        "SELECT NULL::DATE AS o FROM (SELECT NULL::BIGINT AS v FROM t) GROUP BY 1",
        "SELECT max(NULL::INTEGER) AS o FROM (SELECT NULL::BIGINT AS v FROM t)",
    ],
)
def test_nulls_of_two_types_keep_them(query):
    """Projections of a `NULL` share the parser's record of their types (#6709)."""
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1, 2]}))
    out = sv.verify(query, tables={"t": {"id": "BIGINT"}}).run(con, "duckdb")
    db = duckdb.connect()
    db.execute("CREATE TABLE t AS SELECT unnest([1, 2])::BIGINT AS id")
    want = db.execute(query).to_arrow_table()
    assert out is not None and want is not None
    assert out.to_pylist() == want.to_pylist()
    assert out.schema.field("o").type == want.schema.field("o").type


#: A `CASE` whose branches have no kind of their own.
_OPEN_CASE = "CASE WHEN id > 1 THEN ([NULL, 70000::INTEGER])[2] ELSE (NULL::INTEGER[])[1] END"


def _type_of(value: str) -> pa.DataType:
    """The type of the column `value`, which the report and the run agree on."""
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1, 2]}))
    report = sv.verify(f"SELECT {value} AS o FROM t", tables={"t": {"id": "BIGINT"}})
    got = report.run(con, "duckdb").schema.field("o").type
    assert report.output["o"].copy(nullable=True) == ibis.schema(pa.schema([("o", got)]))["o"]
    return got


def test_a_case_of_list_elements_is_a_bigint():
    """As every bare integer `CASE` (ruling 644); it was an `INTEGER` alone (#6733)."""
    assert _type_of(_OPEN_CASE) == pa.int64()
    assert _type_of("CASE WHEN id > 1 THEN 7::INTEGER ELSE 8::INTEGER END") == pa.int64()


def test_an_untyped_null_of_a_list_has_the_type_of_a_plain_one():
    """It was an `INTEGER`, and the plain `NULL` was not (#6733)."""
    assert _type_of("([NULL, NULL])[1]") == _type_of("NULL")


@pytest.mark.parametrize(
    ("dtype", "want"),
    [
        ("timestamp('UTC')", "TIMESTAMP WITH TIME ZONE"),
        ("timestamp(9)", "TIMESTAMP_NS"),
        ("array<string>", "VARCHAR[]"),
        ("array<array<float64>>", "DOUBLE[][]"),
        ("array<timestamp('UTC')>", "TIMESTAMP WITH TIME ZONE[]"),
    ],
)
def test_a_typed_null_of_ibis_keeps_its_type(dtype, want):
    """Ibis writes NULLs of types that no cast in SQL gives the plan (#6370)."""
    t = ibis.table({"a": "int64"}, name="t")
    report = sv.verify(t.select(o=ibis.null(dtype)))
    con = duckdb.connect()
    con.execute("CREATE TABLE t (a BIGINT)")
    assert str(con.execute(report.to_sql("duckdb")).description[0][1]) == want


@pytest.mark.parametrize("dtype", ["struct<a: int64>", "array<struct<a: int64>>"])
def test_a_null_struct_is_refused(dtype):
    """No column of a struct is written (#94); its NULL had lost its type (#6370)."""
    t = ibis.table({"a": "int64"}, name="t")
    report = sv.verify(t.select(o=ibis.null(dtype)))
    with pytest.raises(sv.errors.RouteError, match="NULL of a struct type"):
        report.to_sql("duckdb")
