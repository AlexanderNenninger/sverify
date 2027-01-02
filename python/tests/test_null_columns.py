"""A `NULL` has no type of its own (#5630, ruling 556): beside another value it has that value's,
also where an earlier step made it a column. The checker wrote such a column as a BIGINT, and
DuckDB and Spark then read `'007'` beside it as the number 7."""

import json
import re
from decimal import Decimal
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import SverifyError
from sverify.incremental import written_plan

BIG = 2**53 + 1  # no double holds it
TABLE = pa.table(
    {
        "a": pa.array([1, 2], pa.int64()),
        "s": ["007", "8"],
        "i": pa.array([BIG, BIG + 2], pa.int64()),
        "m": pa.array([Decimal("1.25"), Decimal("3.10")], pa.decimal128(9, 2)),
        "f": [0.123, 2.718],
    }
)
T = ibis.table(TABLE.schema, name="t")
U = T.mutate(n=ibis.null())
FILLED = U.n.fill_null("007")
WINDOW = ibis.window(order_by=U.a)

IBIS = {
    "fill_null": U.select("a", c=FILLED),
    "after a filter": U.filter(U.a > 0).select("a", c=ibis._.n.fill_null("007")),
    "after an order and a limit": U.order_by("a").limit(5).select("a", c=ibis._.n.fill_null("007")),
    "of a group": U.group_by("a", "n").agg(k=U.i.max()).select("a", c=ibis._.n.fill_null("007")),
    "in a measure": U.group_by("a").agg(c=FILLED.max()),
    "of a union": ibis.union(U.select("a", "n"), U.select("a", "n")).select(
        "a", c=ibis._.n.fill_null("007")
    ),
    "of a join": T.join(U.select("a", "n"), "a").select("a", c=ibis._.n.fill_null("007")),
    "of a window": U.select("a", n=U.n.lag().over(WINDOW)).select("a", c=ibis._.n.fill_null("007")),
    "ifelse": U.select("a", c=ibis.ifelse(U.a == 1, U.n, "007")),
    "ifelse, a column": U.select("a", c=ibis.ifelse(U.a == 1, U.n, U.s)),
    "greatest": U.select("a", c=ibis.greatest(U.n, "007")),
    "a boolean": U.select("a", c=U.n.fill_null(True)),
    "a decimal": U.select("a", c=ibis.ifelse(U.a == 1, U.n, U.m)),
    "in a filter": U.filter(FILLED == "007").select("a", c=ibis._.s),
}


def _type(column: pa.ChunkedArray) -> pa.DataType:
    """The type of a column, text of either size being text."""
    return pa.string() if pa.types.is_large_string(column.type) else column.type


def run(report: sv.Report, engine: str) -> pa.Table:
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    con = sv.connect()
    con.put("t", TABLE)
    return report.run(con, engine)


def has_reported_type(report: sv.Report, out: pa.Table) -> bool:
    """Does the column `c` have the type that the report gives it?"""
    reported, given = report.output["c"], ibis.schema(out.schema)["c"]
    return given.copy(nullable=True) == reported.copy(nullable=True)


def rows(table: pa.Table) -> list[str]:
    return sorted(repr(tuple(row.values())) for row in table.to_pylist())


@pytest.mark.parametrize("form", IBIS)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_column_of_nulls_does_not_type_a_value(form: str, engine: str) -> None:
    own = duckdb.connect()
    own.register("t", TABLE)
    report = sv.verify(IBIS[form])
    assert report.verdict is sv.Verdict.PROVED
    expected = own.sql(ibis.to_sql(IBIS[form], dialect="duckdb")).fetchall()
    out = run(report, engine)
    assert rows(out) == sorted(map(repr, expected))
    assert has_reported_type(report, out)  # text was reported as an integer (#7099)


SQL = {
    "in a subquery": "SELECT a, coalesce(n, '007') AS c FROM (SELECT a, NULL AS n FROM t) q",
    "in a union": "SELECT a, NULL AS c FROM t UNION ALL SELECT a, '007' FROM t",
    "written twice": """SELECT a, coalesce(CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL
        END, CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL END, '007') AS c,
        (SELECT max(a) FROM t) AS k FROM t""",
}
# A typed `NULL` of a wider or another type than the values (#5625). The model has no COALESCE and
# no GREATEST of decimals (#27).
CALLS = ("nullif({v}, {n})", "if(a = 1, {n}, {v})")
INTEGERS = (*CALLS, "coalesce({n}, {v})", "greatest({n}, {v})")
SQL |= {
    (call := form.format(n=n, v=v)): f"SELECT a, {call} AS c FROM t"
    for n, v, forms in [
        ("NULL::BIGINT", "i", INTEGERS),
        ("NULL::DOUBLE", "i", INTEGERS),
        ("NULL::DOUBLE", "m", INTEGERS),
        ("NULL::BIGINT", "m", CALLS),
        ("NULL::DECIMAL(18, 4)", "i", CALLS),
        ("NULL::DECIMAL(18, 4)", "m", CALLS),
    ]
    for form in forms
}


@pytest.mark.parametrize("form", SQL)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_typed_null_converts_as_the_dialect_does(form: str, engine: str) -> None:
    """The cast that DuckDB makes of the value is in the plan; the `NULL` adds none."""
    own = duckdb.connect()
    own.register("t", TABLE)
    report = sv.verify(SQL[form], tables={"t": TABLE.schema})
    assert report.verdict is sv.Verdict.PROVED
    assert rows(run(report, engine)) == sorted(map(repr, own.sql(SQL[form]).fetchall()))


# A column of a union whose one input is a typed `NULL` (#6190): the type is the other input's.
# With the `NULL` first, each was proved and then stopped on DuckDB or was read as 8 bits wide.
UNIONS = [
    (null, column, call)
    for null, column, calls in [
        ("DOUBLE", "f", ("round(v, 2)", "max(v)", "sum(v)", "v * v")),
        ("BIGINT", "a * 1000", ("max(v)", "sum(v)")),
        ("VARCHAR", "s", ("max(v)", "v || 'x'")),
        ("DECIMAL(9, 2)", "m", ("max(v)", "sum(v)", "v + v")),
    ]
    for call in calls
]


@pytest.mark.parametrize(("null", "column", "call"), UNIONS)
@pytest.mark.parametrize("null_first", [True, False])
@pytest.mark.parametrize("engine", PROFILED)
def test_a_typed_null_in_a_union(
    null: str, column: str, call: str, null_first: bool, engine: str
) -> None:
    inputs = [f"SELECT NULL::{null} AS v FROM t", f"SELECT {column} AS v FROM t"]
    union = " UNION ALL ".join(inputs if null_first else reversed(inputs))
    sql = f"SELECT {call} AS c FROM ({union}) u"
    own = duckdb.connect()
    own.register("t", TABLE)
    bounded = [T.f.between(-9, 9)]
    report = sv.verify(sql, tables={"t": TABLE.schema}, requires=bounded, on_inferred="ignore")
    assert rows(run(report, engine)) == sorted(map(repr, own.sql(sql).fetchall()))


@pytest.mark.parametrize("null", ["NULL", "NULL::DECIMAL(9, 2)"])
@pytest.mark.parametrize("null_first", [True, False])
def test_a_null_in_a_union_leaves_a_decimals_precision(null: str, null_first: bool) -> None:
    inputs = [f"SELECT {null} AS c FROM t", "SELECT m AS c FROM t"]
    union = " UNION ALL ".join(inputs if null_first else reversed(inputs))
    report = sv.verify(union, tables={"t": TABLE.schema})
    assert report.output["c"].to_pyarrow() == TABLE.schema.field("m").type
    assert run(report, "duckdb").schema.field("c").type == TABLE.schema.field("m").type


@pytest.mark.parametrize("null", ["NULL::INTEGER", "CASE WHEN a > 9 THEN NULL::BIGINT END"])
@pytest.mark.parametrize("call", ["sum(v)", "avg(v)", "max(v)", "v + v"])
def test_an_integer_null_beside_a_decimal(null: str, call: str) -> None:
    """The lift casts the `NULL` to the decimal, and the checked plan has it in the column's place.
    On DuckDB and Spark the SQL writer refuses that cast (#5130)."""
    union = f"SELECT m AS v FROM t UNION ALL SELECT {null} AS v FROM t"
    sql = f"SELECT {call} AS c FROM ({union}) u"
    own = duckdb.connect()
    own.register("t", TABLE)
    out = run(sv.verify(sql, tables={"t": TABLE.schema}, on_inferred="ignore"), "polars")
    assert rows(out) == sorted(map(repr, own.sql(sql).fetchall()))


def test_the_product_of_a_union_has_the_columns_width() -> None:
    """It was refused for the overflow of 8 bits."""
    t = T.select("a", w=T.a * 1000)
    v = t.select(v=ibis.null("int64")).union(t.select(v="w"))
    report = sv.verify(v.select(c=v.v * v.v), requires=[T.a.between(0, 9)])
    assert rows(run(report, "duckdb")) == ["(1000000,)", "(4000000,)", "(None,)", "(None,)"]


WIDTHS = {
    "NULL": pa.int8(),  # no type stated: as before
    "NULL::SMALLINT": pa.int16(),
    "NULL::INTEGER": pa.int32(),
    "NULL::BIGINT": pa.int64(),
}


@pytest.mark.parametrize("null", WIDTHS)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_typed_null_keeps_its_width(null: str, engine: str) -> None:
    report = sv.verify(f"SELECT a, {null} AS c FROM t", tables={"t": TABLE.schema})
    assert report.output["c"].to_pyarrow() == WIDTHS[null]
    assert run(report, engine).schema.field("c").type == WIDTHS[null]


def test_an_ibis_null_keeps_its_width() -> None:
    report = sv.verify(T.select(c=ibis.null(), d=ibis.null("int64")))
    assert [str(t.to_pyarrow()) for t in report.output.values()] == ["int8", "int64"]


def test_a_column_of_another_type_is_refused() -> None:
    """The stop behind the rule: no expression is written whose branches have different types."""
    plan = json.loads(sv.verify(T.select(c=ibis.ifelse(T.a == 1, T.s, "007"))).internal_plan or "")
    branch = plan["relations"][0]["root"]["input"]["project"]["expressions"][0]["ifThen"]["ifs"][0]
    assert branch["then"]["selection"]["directReference"]["structField"].pop("field") == 1
    with pytest.raises(SverifyError, match=r"CASE of an integer and text: .*cast one to the other"):
        written_plan(json.dumps(plan))


@pytest.mark.parametrize("name", ["lag", "lead"])
def test_a_default_beside_a_column_of_nulls(name: str) -> None:
    """The plan wrote the default as the integer that it held the column as: 7, 2 and 1."""

    def shifted(u: ibis.Table, default: object) -> ibis.Table:
        return u.select("a", c=getattr(u.n, name)(1, default).over(ibis.window(order_by=u.a)))

    # The column holds 8-bit integers: 300 stopped the run, after a proof (#7100).
    kinds = [("007", "string"), (2.5, "float64"), (True, "boolean")]
    kinds += [(300, "int16"), (128, "int16"), (-129, "int16"), (BIG, "int64")]
    computed: Any = ibis.literal(300)
    kinds += [(computed.cast("int64"), "int64"), (-computed, "int16")]
    for default, ty in kinds:
        with pytest.raises(SverifyError, match=rf'{name} of a column .*: ibis\.null\("{ty}"\)'):
            sv.verify(shifted(U, default))
    for default in (-128, 127):
        report = sv.verify(shifted(U, default))
        out = run(report, "duckdb")
        assert default in out["c"].to_pylist()
        assert has_reported_type(report, out)
    wide = run(sv.verify(shifted(T.mutate(n=ibis.null("int16")), 300)), "duckdb")
    assert 300 in wide["c"].to_pylist()
    typed = run(sv.verify(shifted(T.mutate(n=ibis.null("string")), "007")), "duckdb")
    assert rows(typed)[name == "lead"].endswith("'007')")
    # A plan with the text itself as the default.
    plan, casts = re.subn(
        r'\{"cast": \{"type": \{"i64": [^}]*\}\}, "input": '
        r'(\{"literal": \{)"i8": 7(\}\}), [^}]*\}\}',
        r'\1"string": "007"\2',
        sv.verify(shifted(U, 7)).internal_plan or "",
    )
    assert casts == 1
    with pytest.raises(SverifyError, match="LAG or LEAD has it beside text"):
        written_plan(plan)


@pytest.mark.parametrize(
    ("column", "default", "why"),
    [
        ("i", 2.5, "int64, with a default of type float64"),
        ("i", Decimal("2.5"), "int64, with a default of type decimal"),
        ("d", 7, "date, with a default of type int8"),
    ],
)
@pytest.mark.parametrize("name", ["lag", "lead"])
def test_a_default_that_the_columns_type_changes(
    name: str, column: str, default: object, why: str
) -> None:
    """2.5 came back as 2, where DuckDB rounds it to 3, and the 7 as 1970-01-08."""
    t = T.mutate(d=ibis.date("2024-05-06"))
    call = getattr(t[column], name)(1, default)
    with pytest.raises(SverifyError, match=f"{name} of a column of type {why}"):
        sv.verify(t.select(c=call.over(ibis.window(order_by=t.a))))


def test_a_whole_default_of_an_integer_column() -> None:
    order = ibis.window(order_by=T.a)
    null = ibis.null("float64")
    whole = T.select("a", c=T.i.lag(1, 2.0).over(order), n=T.i.lag(1, null).over(order))
    assert rows(run(sv.verify(whole), "duckdb")) == ["(1, 2, None)", f"(2, {BIG}, {BIG})"]


#: Lists of nothing but typed NULLs. Polars and Spark have no `list_concat`.
LISTS = [
    "[NULL::VARCHAR]",
    "[NULL::VARCHAR, NULL]",
    "CASE WHEN a > 0 THEN [NULL::VARCHAR] END",
    "[[NULL::VARCHAR]][1]",
    "list_concat([NULL::VARCHAR], [NULL::VARCHAR])",
]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("value", LISTS)
def test_a_list_of_nulls_keeps_its_type_in_a_group(value: str, engine: str) -> None:
    """The text beside its element came back as the number 7."""
    if "list_concat" in value and engine != "duckdb":
        pytest.skip("runs on DuckDB alone")
    for step in (
        f"SELECT a, {value} AS x FROM t",
        f"SELECT {value} AS x, count(*) AS n FROM t GROUP BY 1",
        f"SELECT any_value({value}) AS x FROM t",
    ):
        query = f"SELECT coalesce(x[1], '007') AS c FROM ({step}) q"
        out = run(sv.verify(query, tables={"t": T}), engine)["c"]
        assert _type(out) == pa.string(), query
        assert set(out.to_pylist()) == {"007"}, query


#: Calls with a NULL beside a value or in its place, where another argument must stay a
#: constant: the column's type and rows by `a`.
OVER = "OVER (ORDER BY a)"
ROWS = "OVER (ORDER BY a ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)"
CONSTANTS = {
    f"lag(i, 1, NULL) {OVER}": (pa.int64(), [None, BIG]),
    f"lead(i, 1, NULL::BIGINT) {OVER}": (pa.int64(), [BIG + 2, None]),
    f"lag(s, 1, NULL::VARCHAR) {OVER}": (pa.string(), [None, "007"]),
    f"lag(NULL::BIGINT, 1, NULL::BIGINT) {OVER}": (pa.int64(), [None, None]),
    f"lag(NULL::DATE, 1) {OVER}": (pa.date32(), [None, None]),
    f"nth_value(NULL::DATE, 2) {ROWS}": (pa.date32(), [None, None]),
    f"avg(NULL::BIGINT) {OVER}": (pa.float64(), [None, None]),
}


@pytest.mark.parametrize("engine", PROFILED)
def test_a_constant_argument_stays_one_beside_a_null(engine: str) -> None:
    """#6709: a NULL that a call reads as a value becomes a column below it, and an offset or
    a default doesn't. Alone and beside each other."""
    columns = [f"{call} AS c{i}" for i, call in enumerate(CONSTANTS)]
    for picked in [[c] for c in columns] + [columns]:
        query = f"SELECT a, {', '.join(picked)} FROM t"
        out = run(sv.verify(query, tables={"t": T}), engine).sort_by("a")
        for name in out.column_names[1:]:
            type_, want = CONSTANTS[list(CONSTANTS)[int(name[1:])]]
            assert _type(out[name]) == type_, (query, name)
            assert out[name].to_pylist() == want, (query, name)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    ("value", "other", "want"),
    [
        # DuckDB and Spark read the text beside a NULL without a type as the number 7.
        ("first(NULL::VARCHAR ORDER BY i)", "'007'", pa.scalar("007")),
        ("last((NULL::VARCHAR[])[1] ORDER BY i)", "'007'", pa.scalar("007")),
        ("first(([NULL::VARCHAR, NULL])[1] ORDER BY i)", "'007'", pa.scalar("007")),
        ("first(greatest(NULL::VARCHAR, NULL) ORDER BY i)", "'007'", pa.scalar("007")),
        ("first(NULL::BOOLEAN ORDER BY i)", "true", pa.scalar(True)),
        ("max(NULL::DOUBLE)", "2.5::DOUBLE", pa.scalar(2.5)),
    ],
)
def test_a_null_of_a_group_keeps_its_type(
    value: str, other: str, want: pa.Scalar, engine: str
) -> None:
    step = sv.sql(
        f"""SELECT a, coalesce(x, {other}) AS c
        FROM (SELECT a, {value} AS x FROM t GROUP BY a) q""",
        tables={"t": T},
    )
    con = sv.connect()
    con.put("t", TABLE)
    out = sv.verify(step).run(con, engine)
    assert _type(out["c"]) == want.type
    assert out["c"].to_pylist() == [want.as_py()] * len(set(TABLE["a"].to_pylist()))
