"""`Report.output` states the run's integer widths and timestamp type (#1484,
ruling 114): a computed integer is int64, a passed-through column keeps its
declared width, a timestamp has microseconds, on every engine (ruling 121: a
Polars run casts a passed-through narrow column back to its declared width)."""

import ibis
import ibis.expr.datatypes as dt
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.routes import RouteError

SCHEMA = {"a": "int8", "b": "int16", "c": "timestamp", "s": "string", "d": "timestamp"}


def table():
    return ibis.table(SCHEMA, name="t")


def data():
    ts = pa.array([0, 1_000_000], pa.timestamp("us"))
    return pa.table(
        {
            "a": pa.array([1, -5], pa.int8()),
            "b": pa.array([2, 3], pa.int16()),
            "c": ts,
            "s": ["x", "yz"],
            "d": ts,
        }
    )


#: The (case, engine) pairs whose plan the engine does not run (#271); any other
#: refusal fails.
UNSUPPORTED = {("abs(a)", "polars")}


def run_types(report, engine, case=None):
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", data())
    try:
        out = report.run(con, engine, unverified=True)
    except Exception as e:  # noqa: BLE001 - re-raised unless listed in UNSUPPORTED
        refused = isinstance(e, (sv.errors.UnsupportedError, sv.errors.RouteError))
        if (case, engine) in UNSUPPORTED and refused:
            pytest.skip(str(e))
        raise
    return {f.name: dt.dtype(ibis.formats.pyarrow.PyArrowType.to_ibis(f.type)) for f in out.schema}


COMPUTED = {
    "a + a": lambda t: t.a + t.a,
    "b * b": lambda t: t.b * t.b,
    "abs(a)": lambda t: t.a.abs(),
    "-b": lambda t: -t.b,
    "a % a": lambda t: t.a % t.a.nullif(0),
    "year(c)": lambda t: t.c.year(),
    "length(s)": lambda t: t.s.length(),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", COMPUTED)
def test_a_computed_integer_is_int64_in_the_report_and_the_run(name, engine):
    t = table()
    report = sv.verify(t.select(a=t.a, b=t.b, x=COMPUTED[name](t)), on_inferred="ignore")
    assert report.output["x"] == dt.int64
    assert report.output["a"] == dt.int8 and report.output["b"] == dt.int16
    assert dict(report.output) == run_types(report, engine, name)


@pytest.mark.parametrize("engine", PROFILED)
def test_timestamps_are_microseconds_in_the_report_and_the_run(engine):
    t = table()
    report = sv.verify(t.select(c=t.c, d=t.d))
    assert report.output["c"] == dt.Timestamp(scale=6)
    assert dict(report.output) == run_types(report, engine)


@pytest.mark.parametrize("engine", PROFILED)
def test_an_explicit_integer_cast_has_the_width_it_names(engine):
    """Ruling 114 (#1772): a cast to an integer type gives that type, in the report
    and in the run, narrowing, widening below 64 bits or widening to 64."""
    t = table()
    report = sv.verify(
        t.select(n=t.a.cast("int32"), w=t.b.cast("int64"), m=t.b.cast("int8"), a=t.a),
        on_inferred="ignore",
    )
    assert report.output["n"] == dt.int32 and report.output["w"] == dt.int64
    assert report.output["m"] == dt.int8 and report.output["a"] == dt.int8
    assert dict(report.output) == run_types(report, engine)


FLOOR = "CAST(floor(x) AS SMALLINT)"
CASE = "CASE WHEN x BETWEEN -32768 AND 32767 THEN {} END"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    ("query", "width"),
    [
        (CASE.format(FLOOR), "int16"),
        (CASE.format("CAST(round(x) AS INTEGER)"), "int32"),
        ("CASE WHEN x BETWEEN 0 AND 9 THEN CAST(ceil(x) AS TINYINT) END", "int8"),
        (f"CASE WHEN x BETWEEN 0 AND 9 THEN {FLOOR} ELSE 0::SMALLINT END", "int16"),
        (f"CASE WHEN x BETWEEN 0 AND 9 THEN {FLOOR} ELSE NULL::SMALLINT END", "int16"),
        (f"if(x BETWEEN 0 AND 9, {FLOOR}, NULL)", "int16"),
        (f"CAST({CASE.format(FLOOR)} AS SMALLINT)", "int16"),
        ("CASE WHEN n BETWEEN 0 AND 9 THEN CAST(n AS SMALLINT) END", "int16"),
        (f"CASE WHEN x BETWEEN 0 AND 9 THEN {FLOOR} ELSE 5000000000 END", "int64"),
    ],
)
def test_a_case_of_casts_has_the_width_they_name(query, width, engine):
    """The checker tracked the cast's width and no longer stated it of the result (#6447)."""
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    tables = {"t": {"x": "float64", "n": "int64"}}
    report = sv.verify(f"SELECT {query} AS c FROM t", tables=tables)
    assert report.verdict == "proved", report
    assert report.output["c"].copy(nullable=True) == dt.dtype(width)
    con = sv.connect()
    rows = {"x": pa.array([1.0, None, 40000.0]), "n": pa.array([1, None, 40000], pa.int64())}
    con.put("t", pa.table(rows))
    out = report.run(con, engine)
    assert out.schema.field("c").type == getattr(pa, width)()
    assert 1 in out["c"].to_pylist()


def test_a_case_of_constants_or_columns_is_int64():
    """Only casts name a type (ruling 114): Ibis types `ifelse(1, 0)` int8."""
    t = table()
    report = sv.verify(
        t.select(
            one=(t.a > 0).ifelse(1, 0),
            col=(t.a > 0).ifelse(t.a, t.b),
            cast=(t.b.between(0, 9)).ifelse(t.b.cast("int8"), 0),
        ),
        on_inferred="ignore",
    )
    types = {c: str(ty.copy(nullable=True)) for c, ty in report.output.items()}
    assert types == {"one": "int64", "col": "int64", "cast": "int8"}


def test_a_timestamp_difference_does_not_run():
    """`ts - ts` is an interval, which the run cannot return (ruling 114)."""
    t = table()
    report = sv.verify(t.select(x=t.c - t.d), on_inferred="ignore")
    with pytest.raises(ValueError, match="Arrow interval type is not supported"):
        run_types(report, "duckdb")


PRODUCT = "a::BIGINT * a::BIGINT"
WIDE = f"SELECT {PRODUCT} AS o FROM t GROUP BY"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    "query",
    [
        f"SELECT 1 AS o UNION ALL {WIDE} ROLLUP ({PRODUCT})",
        f"SELECT 1 AS o UNION ALL {WIDE} CUBE ({PRODUCT})",
        f"SELECT 1 AS o UNION ALL {WIDE} GROUPING SETS (({PRODUCT}), ())",
        f"SELECT * FROM (VALUES (1)) v(o) UNION ALL {WIDE} ROLLUP ({PRODUCT})",
        f"SELECT a AS o FROM t UNION ALL {WIDE} ROLLUP ({PRODUCT})",
        f"SELECT o - 1 AS o FROM (SELECT 1 AS o UNION ALL {WIDE} ROLLUP ({PRODUCT}))",
    ],
)
def test_a_union_with_grouping_sets_keeps_its_bigint(query, engine):
    # The cast of the INTEGER branch and the column of a grouping set read the
    # same in the model, `$0`, and the cast's width was dropped (#5988).
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    report = sv.verify(query, tables={"t": {"a": "int32"}})
    assert report.verdict == "proved", report
    assert report.output["o"] == dt.int64
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([2_000_000_000, 3], pa.int32())}))
    if engine == "polars" and "VALUES" in query:
        # Polars refuses `VALUES (1)` beside any BIGINT branch, also without a grouping set.
        with pytest.raises(RouteError, match="union column 0 of Int32 and Int64"):
            report.run(con, engine)
        return
    out = report.run(con, engine)
    assert out.schema.field("o").type == pa.int64()
    assert max(v for v in out["o"].to_pylist() if v is not None) >= 3_999_999_999_999_999_999


WIDTHS = {
    "column": ("a", "CAST(a AS BIGINT)", 4_000_000_000_000_000_000),
    "constant": ("CAST(100 AS TINYINT)", "CAST(100 AS BIGINT)", 10_000),
    "case": (
        "CASE WHEN z > 0 THEN CAST(100 AS TINYINT) ELSE CAST(50 AS TINYINT) END",
        "CASE WHEN z > 0 THEN CAST(100 AS BIGINT) ELSE CAST(50 AS BIGINT) END",
        10_000,
    ),
}


@pytest.mark.parametrize("wide_first", [True, False])
@pytest.mark.parametrize("name", list(WIDTHS))
def test_two_subqueries_with_equal_expressions_keep_the_wider_integer(name, wide_first):
    # The two projections read the same in the model and share one recorded width (#6186).
    narrow, wide, product = WIDTHS[name]
    parts = [
        f"(SELECT {wide} AS n, z + 1 AS y FROM t) p",
        f"(SELECT {narrow} AS m, z + 1 AS w FROM t) q",
    ]
    query = f"SELECT n * n AS r FROM {' CROSS JOIN '.join(parts if wide_first else parts[::-1])}"
    report = sv.verify(query, tables={"t": {"a": "int32", "z": "int64"}}, on_inferred="ignore")
    con = sv.connect()
    rows = {"a": pa.array([2_000_000_000], pa.int32()), "z": [1]}
    con.put("t", pa.table(rows))
    out = report.run(con, "duckdb")
    assert out.schema.field("r").type == pa.int64()
    assert out["r"].to_pylist() == [product]
