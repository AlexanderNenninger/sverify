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


TYPES = {"TINYINT": "int8", "SMALLINT": "int16", "INTEGER": "int32", "BIGINT": "int64"}
#: An integer from an integer, a double and a column of the type itself.
SOURCES = ["CAST(n AS {t})", "CAST(floor(x) AS {t})", "{t}_c"]
FORMS = [
    "CASE WHEN n BETWEEN 0 AND 9 THEN {v} END",
    "CASE WHEN n BETWEEN 0 AND 9 THEN {v} ELSE NULL END",
    "CASE WHEN n BETWEEN 0 AND 9 THEN {v} ELSE {v} END",
    "if(n BETWEEN 0 AND 9, {v}, NULL)",
    "COALESCE({v}, {v})",
    "NULLIF({v}, 2)",
    "GREATEST({v}, {v})",
    "LEAST({v}, {v})",
    "CASE WHEN n > 0 THEN 1 ELSE 0 END",
    "CASE WHEN n > 0 THEN 1::{t} ELSE 0::{t} END",
]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("t", TYPES)
def test_only_a_cast_around_a_computed_integer_gives_a_narrow_type(t, engine):
    """Ruling 644 (#6447): `CASE`, `COALESCE`, `NULLIF`, `GREATEST` and `LEAST` give an int64,
    also of casts, and a cast around them the type it names. Both stand in one plan."""
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    forms = [f.format(v=s.format(t=t), t=t) for f in FORMS for s in SOURCES]
    exprs = [e for f in forms for e in (f, f"CAST({f} AS {t})")]
    query = ", ".join(f"{e} AS c{i}" for i, e in enumerate(exprs))
    schema = {"n": "BIGINT", "x": "DOUBLE", f"{t}_c": t}  # DuckDB's names: its `int8` is a BIGINT
    report = sv.verify(
        f"SELECT {query} FROM t",
        tables={"t": schema},
        requires={"t": [f"{c} IS NULL OR {c} BETWEEN 0 AND 100" for c in "nx"]},
    )
    assert report.verdict == "proved", report
    want = ["int64", TYPES[t]] * len(forms)
    assert [str(ty.copy(nullable=True)) for ty in report.output.values()] == want
    for n in ([1, 20, None], []):
        con = sv.connect()
        x = pa.array(n, pa.float64())
        columns = [pa.array(n, pa.int64()), x, pa.array(n, getattr(pa, TYPES[t])())]
        con.put("t", pa.table(dict(zip(schema, columns, strict=True))))
        out = report.run(con, engine)
        assert [str(f.type) for f in out.schema] == want
        rows = out.to_pydict()
        assert all(rows[f"c{i}"] == rows[f"c{i + 1}"] for i in range(0, len(exprs), 2))


#: Integers computed elsewhere, which an expression reads as a column.
READ = {
    "subquery": "SELECT {} AS o FROM (SELECT COALESCE(a, a) AS c FROM t)",
    "two subqueries": "SELECT {} AS o FROM (SELECT c FROM (SELECT GREATEST(a, a) AS c FROM t))",
    "cte": "WITH u AS (SELECT if(k > 0, a, NULL) AS c FROM t) SELECT {} AS o FROM u",
    "join": "SELECT {} AS o FROM t LEFT JOIN (SELECT k AS m, COALESCE(a, a) AS c FROM t) ON k = m",
    "union": "SELECT {} AS o FROM (SELECT a AS c FROM t UNION ALL SELECT COALESCE(a, a) FROM t)",
    "key": "SELECT {} AS o FROM (SELECT COALESCE(a, a) AS c FROM t) GROUP BY c",
    "aggregate": "SELECT {} AS o FROM (SELECT max(CASE WHEN k > 0 THEN a END) AS c FROM t)",
    "negated": "SELECT {} AS o FROM (SELECT -a AS c FROM t)",
    "unnest": "SELECT {} AS o FROM (SELECT unnest([a, a]) AS c FROM t)",
    "lateral unnest": "SELECT {} AS o FROM t, UNNEST([a, 1::SMALLINT]) AS u(c)",
    "list": "SELECT {} AS o FROM (SELECT l[1] AS c FROM (SELECT [a, a] AS l FROM t))",
}
#: The same computed where the cast is.
DIRECT = [
    "max(CASE WHEN k > 0 THEN a END)",
    "min(a)",
    "lag(a) OVER (ORDER BY k)",
    "-a",
    "abs(a)",
    "a % 3::SMALLINT",
    "a // 2::SMALLINT",
    "any_value(a)",
    "first(a ORDER BY k)",
    "last(a ORDER BY k)",
    "[a][1]",
    "[1::SMALLINT, NULL, a][2]",
    "first_value(a) OVER (ORDER BY k)",
    "last_value(a) OVER (ORDER BY k)",
    "nth_value(a, 2) OVER (ORDER BY k)",
]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_cast_of_an_integer_computed_below_gives_its_type(engine):
    """The cast stays also where it reads a column (#6447): only a table's own column, a
    constant and another cast have the type they name without it."""
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    queries = [q.format("CAST(c AS SMALLINT)") for q in READ.values()]
    # `flatten`, which `array_agg` is lifted with, runs on DuckDB only.
    direct = [*DIRECT, "array_agg(a ORDER BY k)[1]"] if engine == "duckdb" else DIRECT
    queries += [f"SELECT CAST({e} AS SMALLINT) AS o FROM t" for e in direct]
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([7, None], pa.int16()), "k": [1, 2]}))
    for query in queries:
        report = sv.verify(
            query,
            tables={"t": {"a": "SMALLINT", "k": "BIGINT"}},
            requires={"t": ["a IS NULL OR a BETWEEN -9 AND 9", sv.unique("k")]},
        )
        assert report.output["o"].copy(nullable=True) == dt.int16, query
        if (query, engine) != ("SELECT CAST(abs(a) AS SMALLINT) AS o FROM t", "polars"):
            assert report.run(con, engine).schema.field("o").type == pa.int16(), query


#: Integers that are NULL in every row.
NULLS = [
    "CASE WHEN k > 0 THEN NULL::SMALLINT END",
    "CASE WHEN k > 0 THEN CASE WHEN k > 1 THEN NULL::SMALLINT END ELSE NULL::SMALLINT END",
    "COALESCE(NULL::SMALLINT, NULL::SMALLINT)",
    "NULLIF(NULL::SMALLINT, a)",
    "GREATEST(NULL::SMALLINT, NULL::SMALLINT)",
    "-(NULL::SMALLINT)",
    "any_value(NULL::SMALLINT)",
    "lag(NULL::SMALLINT) OVER (ORDER BY k)",
    "NULL::SMALLINT - NULL::SMALLINT",
    "NULL::SMALLINT * NULL::SMALLINT",
    "first(NULL::SMALLINT ORDER BY k)",
    "last(NULL::SMALLINT ORDER BY k)",
    "arg_max(NULL::SMALLINT, k)",
    "nth_value(NULL::SMALLINT, 2) OVER (ORDER BY k)",
    "TRY_CAST(NULL::VARCHAR AS SMALLINT)",
]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("null", NULLS)
def test_a_cast_of_an_integer_that_is_always_null_runs(null, engine):
    """The checker knows no kind for it and refuses a cast of it, so the plan has none."""
    if "TRY_CAST" in null and engine == "polars":
        pytest.skip("Polars refuses a cast of text (#806)")
    below = f"SELECT {null} AS c FROM t"
    queries = [
        f"SELECT CAST({null} AS SMALLINT) AS o FROM t",
        f"SELECT CAST(c AS SMALLINT) AS o FROM ({below})",
        f"SELECT CAST(COALESCE(c, c) AS SMALLINT) AS o FROM ({below})",
        f"SELECT CAST(c AS SMALLINT) AS o FROM ({below} UNION ALL {below})",
        f"SELECT CAST(c AS SMALLINT) AS o FROM ({below}) GROUP BY c",
        f"SELECT CAST(c AS SMALLINT) AS o FROM ({below} UNION ALL SELECT a FROM t WHERE a IS NULL)",
        f"SELECT CAST(c AS SMALLINT) AS o FROM ({below} EXCEPT SELECT a FROM t WHERE a > 0)",
    ]
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([7, None], pa.int16()), "k": [1, 2]}))
    for query in queries:
        report = sv.verify(
            query,
            tables={"t": {"a": "SMALLINT", "k": "BIGINT"}},
            requires={"t": [sv.unique("k")]},
        )
        assert report.verdict == "proved", query
        assert set(report.run(con, engine)["o"].to_pylist()) == {None}, query


#: Integers for which the checker finds no range, over the SMALLINT column `a`.
NO_RANGE = {
    "(SELECT max(a) FROM t)": [7, 7],
    "max(TRY_CAST(v AS SMALLINT))": [2],
}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("value", NO_RANGE)
def test_a_cast_the_checker_finds_no_range_for_leaves_the_query_proved(value, engine):
    """The plan has no cast there, as before #6447: the checker couldn't show that it fits."""
    if "TRY_CAST" in value and engine == "polars":
        pytest.skip("Polars refuses a cast of text (#806)")
    queries = [
        f"SELECT CAST({value} AS SMALLINT) AS o FROM t",
        f"SELECT CAST(c AS SMALLINT) AS o FROM (SELECT {value} AS c FROM t)",
        f"SELECT CAST(COALESCE(c, c) AS SMALLINT) AS o FROM (SELECT {value} AS c FROM t)",
    ]
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([7, 2], pa.int16()), "k": [1, 2], "v": ["1", "2"]}))
    for query in queries:
        report = sv.verify(
            query,
            tables={"t": {"a": "SMALLINT", "k": "BIGINT", "v": "VARCHAR"}},
            requires={"t": ["a BETWEEN -9 AND 9", sv.unique("k")]},
        )
        assert report.verdict == "proved", query
        rows = report.run(con, engine)["o"].to_pylist()
        assert sorted(rows, key=str) == sorted(NO_RANGE[value], key=str), query


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("value", ["c", "COALESCE(c, c)", "-(-c)", "CASE WHEN c > 0 THEN c END"])
def test_a_cast_of_a_values_column_to_its_type_runs(value, engine):
    """Polars had the column at 32 bits and refused a cast of what was computed from it."""
    query = f"SELECT CAST({value} AS INTEGER) AS o FROM (VALUES (1), (2), (NULL)) v(c)"
    out = sv.verify(query).run(sv.connect(), engine)
    assert out.schema.field("o").type == pa.int32()
    assert sorted(out["o"].to_pylist(), key=str) == [1, 2, None]


def test_a_cast_of_a_column_with_the_type_writes_nothing():
    """Also through a subquery and as a grouping key: the plan keeps the bare column."""
    from sverify import _plugins

    for query in (
        "SELECT {} AS o FROM (SELECT a AS c FROM t)",
        "SELECT {} AS o FROM (SELECT CAST(COALESCE(a, a) AS SMALLINT) AS c FROM t)",
        "SELECT {} AS o FROM (SELECT a AS c FROM t) GROUP BY c",
        "SELECT {} AS o FROM (SELECT 5::SMALLINT AS c FROM t)",
    ):
        cast = query.format("CAST(c AS SMALLINT)")
        schemas = {"t": ibis.schema({"a": "int16"})}
        bare, kept = (
            _plugins.lift_sql("duckdb", q, schemas, "duckdb").plan
            for q in (query.format("c"), cast)
        )
        assert bare == kept, query
        assert (
            sv.verify(cast, tables={"t": {"a": "SMALLINT"}}).output["o"].copy(nullable=True)
            == dt.int16
        )


@pytest.mark.parametrize("form", ["{v}", *(f for f in FORMS[:8] if "NULLIF" not in f)])
def test_a_hugeint_is_a_decimal_and_an_unsigned_column_is_refused(form):
    """The rule is about signed integers of up to 64 bits (#350 has the others)."""
    query = "SELECT " + form.format(v="c") + " AS o FROM t"
    report = sv.verify(query, tables={"t": {"n": "BIGINT", "c": "HUGEINT"}})
    assert report.verdict == "proved"
    assert report.output["o"].copy(nullable=True) == dt.Decimal(38, 0)
    with pytest.raises(sv.errors.UnsupportedError, match="unsigned integers"):
        sv.verify(query, tables={"t": {"n": "BIGINT", "c": "UTINYINT"}})


@pytest.mark.parametrize("engine", PROFILED)
def test_a_cast_and_the_same_expression_bare_keep_their_own_types(engine):
    """A record of one width per expression would take 40000 for a SMALLINT."""
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    case = "CASE WHEN {} > 0 THEN {} END"
    a, n = case.format("a", "a"), case.format("n", "n")
    query = (
        f"SELECT CAST({a} AS SMALLINT) AS c, {a} AS d FROM (SELECT a FROM t) "
        f"UNION ALL SELECT 0 AS c, {n} AS d FROM (SELECT n FROM t)"
    )
    report = sv.verify(query, tables={"t": {"a": "int16", "n": "int64"}})
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([7], pa.int16()), "n": pa.array([40000], pa.int64())}))
    assert sorted(report.run(con, engine)["d"].to_pylist()) == [7, 40000]
    one = sv.verify(
        "SELECT CAST(a + a AS SMALLINT) AS c, a + a AS d FROM t",
        tables={"t": {"a": "int16"}},
        requires={"t": ["a BETWEEN 0 AND 9"]},
    )
    assert [str(ty.copy(nullable=True)) for ty in one.output.values()] == ["int16", "int64"]


IBIS_FORMS = {
    "ifelse": lambda t: (t.b > 0).ifelse(t.b, ibis.null("int16")),
    "cases": lambda t: ibis.cases((t.b > 0, t.b)),
    "coalesce": lambda t: ibis.coalesce(t.b, t.b),
    "nullif": lambda t: t.b.nullif(2),
    "greatest": lambda t: ibis.greatest(t.b, t.b),
    "least": lambda t: ibis.least(t.b, t.b),
}


@pytest.mark.parametrize("engine", PROFILED)
def test_ibis_drops_a_cast_to_the_type_it_already_gives(engine):
    """A limit (ruling 644): Ibis removes `.cast("int16")` of what it types int16 before
    sverify sees it, so the column is an int64. A cast through another type arrives."""
    t = table()
    columns, want = {}, {}
    for name, form in IBIS_FORMS.items():
        e = form(t)
        columns |= {name: e, f"{name}_cast": e.cast("int16")}
        columns |= {f"{name}_twice": e.cast("int32").cast("int16")}
        want |= {name: dt.int64, f"{name}_cast": dt.int64, f"{name}_twice": dt.int16}
    report = sv.verify(t.select(**columns))
    assert report.verdict == "proved", report
    assert {c: ty.copy(nullable=True) for c, ty in report.output.items()} == want
    assert dict(report.output) == run_types(report, engine)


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


#: A cast to BIGINT over a narrower integer, as a grouping key (#6519).
WIDE_KEYS = {
    "a cast": "SELECT CAST(CAST(k + k AS INTEGER) AS BIGINT) AS o, count(*) AS n FROM t GROUP BY 1",
    "a column": "SELECT CAST(a AS BIGINT) AS o, count(*) AS n FROM t GROUP BY 1",
    "no aggregate": "SELECT CAST(a AS BIGINT) AS o FROM t GROUP BY 1",
    "beside the column": "SELECT CAST(a AS BIGINT) AS o, a, max(k) AS n FROM t GROUP BY 1, 2",
    "a grouping set": "SELECT CAST(a AS BIGINT) AS o, k FROM t GROUP BY GROUPING SETS ((1, k), 1)",
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("query", WIDE_KEYS)
def test_a_grouping_key_cast_to_a_bigint_is_one(query, engine):
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([7, None], pa.int16()), "k": [1, 2]}))
    report = sv.verify(
        WIDE_KEYS[query],
        tables={"t": {"a": "SMALLINT", "k": "BIGINT"}},
        requires={"t": ["k BETWEEN 0 AND 9", sv.unique("k")]},
    )
    assert report.verdict == "proved"
    assert report.output["o"].copy(nullable=True) == dt.int64
    out = report.run(con, engine)
    assert out.schema.field("o").type == pa.int64()
    assert set(out["o"].to_pylist()) == ({2, 4} if query == "a cast" else {7, None})
    if query == "beside the column":
        assert out.schema.field("a").type == pa.int16()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("key", ["a", "a + a", "CASE WHEN f THEN 100 ELSE 0 END", "f"])
def test_an_outer_query_computes_with_such_a_key_in_64_bits(key, engine):
    """As without the `GROUP BY` (ruling 651, amendment A)."""
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array([100, None], pa.int16()), "f": [True, None]}))
    want = {"a": {10**8, None}, "a + a": {16 * 10**8, None}, "f": {1, None}}.get(key, {10**8, 0})
    for group in ("", " GROUP BY 1"):
        inner = f"SELECT CAST({key} AS BIGINT) AS o FROM t{group}"
        report = sv.verify(
            f"SELECT o * o * o * o AS r FROM ({inner})",
            tables={"t": {"a": "SMALLINT", "f": "BOOLEAN"}},
            requires={"t": ["a BETWEEN 0 AND 100 OR a IS NULL"]},
        )
        assert report.verdict == "proved"
        assert set(report.run(con, engine)["r"].to_pylist()) == want


def test_an_ibis_key_cast_to_a_bigint_is_one():
    t = table()
    by = t.group_by(o=t.b.cast("int64")).agg(n=t.count())
    assert sv.verify(by).output["o"].copy(nullable=True) == dt.int64


#: Lists over a column `v` of the type `{t}` and a list `l` of it, and whether their integers
#: keep that type.
LISTS = {
    "l": True,
    "ll": True,
    "CAST(l AS {t}[])": True,
    "NULL::{t}[]": True,
    "[1::{t}, 2::{t}]": True,
    "[5::{t}, NULL]": True,
    "[[5::{t}]]": True,
    "[1::{t} + 1::{t}]": False,
    "[CASE WHEN k > 1 THEN 1::{t} ELSE 0::{t} END]": False,
    "CAST([v] AS {t}[])": True,
    "CAST(coalesce(l, [v]) AS {t}[])": True,
    "CAST([l] AS {t}[][])": True,
    "[v]": False,
    "[v, NULL]": False,
    "[CAST(v AS {t})]": False,
    "[[v]]": False,
    "[l]": False,
    "ll[1]": False,
    "coalesce(l, [v])": False,
    "CASE WHEN k > 1 THEN l END": False,
}
#: The same where the list is not a projection's.
LIST_STEPS = {
    "SELECT l AS o FROM t GROUP BY l": True,
    "SELECT o FROM (SELECT k, l AS o FROM t) q WHERE k > 0": True,
    "SELECT lag(l) OVER (ORDER BY k) AS o FROM t": True,
    "SELECT l AS o FROM t UNION ALL SELECT l FROM t": True,
    "SELECT o FROM (SELECT CAST([v] AS {t}[]) AS o FROM t) q": True,
    "SELECT CAST(o AS {t}[]) AS o FROM (SELECT [v] AS o FROM t) q": True,
    "SELECT CAST([v] AS {t}[]) AS o FROM t ORDER BY k": True,
    "SELECT DISTINCT CAST([v] AS {t}[]) AS o FROM t": True,
    "SELECT CAST([v] AS {t}[]) AS o FROM t GROUP BY 1": True,
    "SELECT CAST([v] AS {t}[]) AS o FROM t UNION ALL SELECT [v] AS o FROM t": True,
    "SELECT [v] AS o FROM t UNION ALL SELECT CAST([v] AS {t}[]) AS o FROM t": False,
    "SELECT l AS o FROM t UNION ALL SELECT [v] AS o FROM t": True,
    "SELECT [v] AS o FROM t GROUP BY 1": False,
    "SELECT o FROM (SELECT [v] AS o FROM t)": False,
    "SELECT any_value(l) AS o FROM t GROUP BY k": False,
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("t", TYPES)
def test_a_computed_list_holds_int64_in_the_report_and_the_run(t, engine):
    """Ruling 675 (#6737): 644's rule for what a list holds. Only a source's list, a constant
    and a cast keep a narrow type."""
    if engine == "spark":
        from spark_session import session

        session()  # skips without pyspark or a JVM
    v = getattr(pa, TYPES[t])()
    schema = pa.schema(
        {"k": pa.int64(), "v": v, "l": pa.list_(v), "ll": pa.list_(pa.list_(v))},
    )
    rows = [
        {"k": 1, "v": 7, "l": [1, None], "ll": [[2], None, []]},
        {"k": 2, "v": None, "l": [], "ll": []},
        {"k": 3, "v": -1, "l": None, "ll": None},
    ]
    queries = {f"SELECT k, {e.format(t=t)} AS o FROM t": kept for e, kept in LISTS.items()}
    for query, kept in (queries | {q.format(t=t): kept for q, kept in LIST_STEPS.items()}).items():
        report = sv.verify(query, tables={"t": schema}, requires={"t": [sv.unique("k")]})
        declared = report.output["o"].to_pyarrow()
        inner = declared
        while pa.types.is_list(inner):
            inner = inner.value_type
        assert inner == (v if kept else pa.int64()), query
        for data in (rows, []):
            con = sv.connect()
            con.put("t", pa.Table.from_pylist(data, schema=schema))
            out = report.run(con, engine, unverified=True)["o"]
            assert _items(out.type) == _items(declared), query
            if query.startswith("SELECT k, "):
                want = _wanted(query, con)
                assert sorted(map(str, out.to_pylist())) == want, query


@pytest.mark.parametrize("engine", PROFILED)
def test_a_list_built_in_ibis_holds_int64(engine):
    t = table()
    report = sv.verify(t.select(o=ibis.array([t.b]), n=ibis.array([ibis.array([t.a])])))
    assert report.output["o"].value_type == dt.int64
    assert report.output["n"].value_type.value_type == dt.int64
    # Ibis builds a list of constants as it does any other.
    assert sv.verify(t.select(o=ibis.array([5, 6]))).output["o"].value_type == dt.int64
    want = {c: t.copy(nullable=True) for c, t in report.output.items()}
    assert dict(run_types(report, engine)) == want


@pytest.mark.parametrize("engine", PROFILED)
def test_a_cast_list_is_a_bigint_list_after_an_ibis_step(engine):
    """The SQL step's plan is `[a]`'s, which is all that the step after it reads."""
    step = sv.sql("SELECT a, CAST([a] AS TINYINT[]) AS o FROM t", tables={"t": table()})
    for query, bits in ((step, dt.int8), (step.select("o"), dt.int64)):
        report = sv.verify(query)
        assert report.output["o"].value_type == bits
        assert run_types(report, engine)["o"] == dt.Array(value_type=bits)


def _items(t):
    """The type without the names of the lists' items, which each engine chooses."""
    return ("list", _items(t.value_type)) if pa.types.is_list(t) else t


def _wanted(query, con):
    import duckdb

    db = duckdb.connect()
    db.register("t", con.table("t").to_pyarrow())
    return sorted(str(r[1]) for r in db.execute(query).fetchall())
