"""A column projected from an integer literal has the literal's declared width,
whatever its value (#1934): `ibis.literal(0, "int64")` starts a 64-bit column, so
later arithmetic on it is checked at 64 bits, and an `int8` literal still starts
an 8-bit one."""

from decimal import Decimal

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED

T = ibis.table({"x": "float64"}, name="t")


def lit(v, ty):
    return ibis.literal(v, ty)


def accumulated(ty, step, steps=3):
    """`e` starts at `0` of type `ty` and adds `step` where `x > 0`, `steps` times."""
    q = T.mutate(e=lit(0, ty))
    for _ in range(steps):
        q = q.mutate(e=q.e + ibis.cases((q.x > 0, lit(step, ty)), else_=lit(0, ty)))
    return q.select("e")


def run(report, engine):
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", pa.table({"x": [1.0, -1.0]}))
    return report.run(con, engine).column("e").to_pylist()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("ty", ["int16", "int32", "int64"])
def test_a_literal_column_keeps_its_declared_width(engine, ty):
    report = sv.verify(accumulated(ty, 100))
    assert report.issues == [], report.issues
    assert run(report, engine) == [300, 0]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_case_of_literals_keeps_their_declared_width(engine):
    """A `CASE` of int64 literals is an int64 column: `e * e` cannot overflow (#1968)."""
    q = T.mutate(e=ibis.cases((T.x > 0, lit(100, "int64")), else_=lit(0, "int64")))
    report = sv.verify(q.select(e=q.e * q.e))
    assert report.issues == [], report.issues
    assert run(report, engine) == [10_000, 0]


@pytest.mark.parametrize("ty", ["TINYINT", "SMALLINT"])
def test_a_case_of_narrow_literals_keeps_its_narrow_width(ty):
    """A `CASE` of `TINYINT` constants stays 8 bits: `e * e` past 127 is an
    overflow, as DuckDB raises it."""
    big = {"TINYINT": 100, "SMALLINT": 1000}[ty]
    sql = (
        f"SELECT e * e AS y FROM (SELECT CASE WHEN x > 0 THEN CAST({big} AS {ty}) "
        f"ELSE CAST(0 AS {ty}) END AS e FROM t)"
    )
    assert "overflow" in [i.kind for i in sv.verify(sql, tables={"t": {"x": "float64"}}).issues]


@pytest.mark.parametrize(
    ("ty", "big", "small"),
    [("TINYINT", 100, 10), ("SMALLINT", 1000, 100), ("INTEGER", 100000, 1000)],
)
def test_a_narrow_literal_column_keeps_its_narrow_width(ty, big, small):
    """Ibis widens `int8 + int8` to int16, so the narrow case is SQL: DuckDB
    multiplies two TINYINTs as a TINYINT and raises past 127."""

    def sql(v):
        return f"SELECT e * e AS y FROM (SELECT CAST({v} AS {ty}) AS e FROM t)"

    with pytest.raises(duckdb.Error, match="Overflow|out of range"):
        con = duckdb.connect()
        con.execute("CREATE TABLE t AS SELECT 1.0::DOUBLE AS x")
        con.execute(sql(big)).fetchall()
    tables = {"t": {"x": "float64"}}
    assert "overflow" in [i.kind for i in sv.verify(sql(big), tables=tables).issues]
    assert sv.verify(sql(small), tables=tables).issues == []


@pytest.mark.parametrize("engine", PROFILED)
def test_an_int64_literal_column_passes_32_bits(engine):
    """`2**31 - 1` as an int64 column, then `+ 1`: a 32-bit reading would
    report an overflow, and a 32-bit run would raise."""
    q = T.mutate(e=lit(2**31 - 1, "int64"))
    q = q.select(e=q.e + lit(1, "int64"))
    report = sv.verify(q)
    assert report.issues == [], report.issues
    assert run(report, engine) == [2**31, 2**31]


NUMBERS = {"t": {"a": "int32", "b": "boolean", "l": "array<int32>"}}
MAX = 2147483647


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
@pytest.mark.parametrize(
    "query",
    [
        f"SELECT {MAX} + CASE WHEN TRUE THEN 1 ELSE 0 END AS y FROM t",
        f"SELECT {MAX} + CASE WHEN TRUE THEN 1 END AS y FROM t",
        f"SELECT {MAX} + if(TRUE, 1, 0) AS y FROM t",
        f"SELECT {MAX} + l[1] AS y FROM t",
        f"SELECT any_value(a) + {MAX} AS y FROM t",
        f"SELECT MAX(greatest(a, 0)) + {MAX} AS y FROM t",
        f"SELECT x + {MAX} AS y FROM (SELECT greatest(a, 0) AS x FROM t)",
        f"SELECT x + {MAX} AS y FROM (SELECT unnest(l) AS x FROM t)",
        # A NULL and a literal: the literal's kind (#5262).
        f"SELECT CASE WHEN a < 0 THEN NULL ELSE {MAX} END + a AS y FROM t",
        f"SELECT CASE WHEN a < 0 THEN NULL WHEN a < 1 THEN NULL ELSE {MAX} END + 1 AS y FROM t",
        f"SELECT CAST(CASE WHEN a < 0 THEN NULL ELSE {MAX} END + a AS INTEGER) AS y FROM t",
        f"SELECT {MAX} + nullif(1, 0) AS y FROM t",
        f"SELECT nullif({MAX}, a) + 1 AS y FROM t",
        f"SELECT {MAX} + coalesce(NULL, 1) AS y FROM t",
        f"SELECT {MAX} + greatest(1, NULL) AS y FROM t",
        # A branch that is itself a CASE of NULLs.
        *(
            f"SELECT {sum_} AS y FROM t"
            for case in (
                f"CASE WHEN a > 1 THEN {MAX} WHEN a > 0 THEN NULL END",
                f"CASE WHEN a > 1 THEN {MAX} WHEN a > 0 THEN NULL ELSE NULL END",
                f"CASE WHEN a < 0 THEN NULL WHEN a > 1 THEN {MAX} WHEN a > 0 THEN NULL END",
                f"CASE WHEN a < 1 THEN (CASE WHEN b THEN NULL END) ELSE {MAX} END",
                f"coalesce(CASE WHEN b THEN NULL END, {MAX})",
                f"greatest(CASE WHEN b THEN NULL END, {MAX})",
            )
            for sum_ in (f"{case} + a", f"a + {case}")
        ),
    ],
)
def test_integer_arithmetic_overflows_at_its_declared_width(query, semantics):
    """Each adds two INTEGERs past 2147483647, which DuckDB raises; the operand's width
    was read as 64 bits, and the plan proved (#5257)."""
    con = duckdb.connect()
    con.sql("CREATE TABLE t AS SELECT 5::INTEGER AS a, TRUE AS b, [5, 6]::INTEGER[] AS l")
    with pytest.raises(duckdb.Error, match="Overflow in addition of INT32"):
        con.sql(query).fetchall()
    report = sv.verify(query, tables=NUMBERS, semantics=semantics)
    kinds = [i.kind for i in report.issues] + [n.issue.kind for n in report.needs if n.issue]
    assert "overflow" in kinds


@pytest.mark.parametrize(
    "query",
    [
        f"SELECT {MAX - 1} + CASE WHEN TRUE THEN 1 ELSE 0 END AS y FROM t",
        "SELECT a + CASE WHEN TRUE THEN 3000000000 ELSE 0 END AS y FROM t",
        f"SELECT CAST(any_value(a) AS BIGINT) + {MAX} AS y FROM t",
    ],
)
def test_integer_arithmetic_in_range_is_proved(query):
    """The declared width refuses nothing that fits it, a BIGINT operand's included."""
    assert sv.verify(query, tables=NUMBERS).verdict == sv.Verdict.PROVED


@pytest.mark.parametrize(
    ("query", "value"),
    [
        ("SELECT 4 + NULL AS y FROM t", None),
        ("SELECT NULL + NULL AS y FROM t", None),
        ("SELECT CASE WHEN a < 0 THEN NULL ELSE 5 END + 1 AS y FROM t", 6),
        ("SELECT nullif(5, a) + 1 AS y FROM t", None),
        ("SELECT coalesce(NULL, 1) + 1 AS y FROM t", 2),
        *(
            (f"SELECT {e} AS y FROM (SELECT CASE WHEN a < 0 THEN NULL ELSE {v} END AS x FROM t)", y)
            for e, v, y in [
                ("x + 1", "5", 6),
                ("x / 2", "5", 2.5),
                ("-x", "5", -5),
                ("CAST(x AS VARCHAR)", "5", "5"),
                ("x + 1", "CAST(0.5 AS DOUBLE)", 1.5),
                ("x + 1", "1.5", Decimal("2.5")),
                ("x || 'b'", "'a'", "ab"),
                ("year(x)", "DATE '2024-01-01'", 2024),
            ]
        ),
    ],
)
def test_arithmetic_on_a_null_literal_runs(query, value):
    """A NULL operand has no kind, and a `CASE` of a NULL and a literal has the literal's
    (#5261): each plan is proved, written and run."""
    con = sv.connect()
    t = {"a": pa.array([5], pa.int32()), "b": [True], "l": pa.array([[5]], pa.list_(pa.int32()))}
    con.put("t", pa.table(t))
    report = sv.verify(query, tables=NUMBERS)
    assert report.verdict == sv.Verdict.PROVED
    assert report.run(con, "duckdb").column("y").to_pylist() == [value]


@pytest.mark.parametrize(
    "case",
    [
        "CASE WHEN b THEN 5000000000 ELSE 1 END",
        "CASE WHEN b THEN NULL ELSE 5000000000 END",
        "CASE WHEN a < 0 THEN a WHEN b THEN 1 ELSE 5000000000 END",
        "CASE WHEN a < 0 THEN 1 ELSE CASE WHEN b THEN 5000000000 ELSE 2 END END",
        "CASE WHEN b THEN 5000000000 WHEN a > 0 THEN NULL END",
        "coalesce(CASE WHEN b THEN NULL END, CAST(2147483647 AS BIGINT))",
    ],
)
@pytest.mark.parametrize("aggregate", ["max", "min", "count"])
def test_a_case_with_a_bigint_literal_is_64_bits_in_an_aggregate(case, aggregate):
    """The written plan's `CASE` of literals counted as 8 bits, so the proved plan's run
    checked the sum at the INTEGER's width and raised."""
    query = f"SELECT {aggregate}({case} + a) AS y FROM t"
    t = pa.table({"a": pa.array([5, None, 7], pa.int32()), "b": [True, False, False]})
    con = sv.connect()
    con.put("t", t)
    raw = duckdb.connect()
    raw.register("t", t)
    report = sv.verify(query, tables={"t": {"a": "int32", "b": "boolean"}})
    assert report.verdict == sv.Verdict.PROVED
    assert report.run(con, "duckdb").column("y").to_pylist() == [raw.sql(query).fetchall()[0][0]]
