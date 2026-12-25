"""A `NULL` has no type of its own (#5630, ruling 556): beside another value it has that value's,
also where an earlier step made it a column. The checker wrote such a column as a BIGINT, and
DuckDB and Spark then read `'007'` beside it as the number 7."""

import json
from decimal import Decimal

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.engine import Connection
from sverify.incremental import written_plan

BIG = 2**53 + 1  # no double holds it
TABLE = pa.table(
    {
        "a": pa.array([1, 2], pa.int64()),
        "s": ["007", "8"],
        "i": pa.array([BIG, BIG + 2], pa.int64()),
        "m": pa.array([Decimal("1.25"), Decimal("3.10")], pa.decimal128(9, 2)),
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
    "of a measure": U.group_by("a").agg(n=U.n.max()).select("a", c=ibis._.n.fill_null("007")),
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
    "a decimal": U.select("a", c=U.n.fill_null(U.m)),
    "in a filter": U.filter(FILLED == "007").select("a", c=ibis._.s),
}


@pytest.fixture(params=PROFILED)
def con(request: pytest.FixtureRequest) -> Connection:
    pytest.importorskip({"spark": "pyspark"}.get(request.param, request.param))
    con = sv.connect(request.param)
    con.put("t", TABLE)
    return con


def rows(table: pa.Table) -> list[str]:
    return sorted(repr(tuple(row.values())) for row in table.to_pylist())


@pytest.mark.parametrize("form", IBIS)
def test_a_column_of_nulls_does_not_type_a_value(form: str, con: Connection) -> None:
    own = duckdb.connect()
    own.register("t", TABLE)
    report = sv.verify(IBIS[form])
    assert report.verdict is sv.Verdict.PROVED
    expected = own.sql(ibis.to_sql(IBIS[form], dialect="duckdb")).fetchall()
    assert rows(report.run(con)) == sorted(map(repr, expected))


SQL = {
    "in a subquery": "SELECT a, coalesce(n, '007') AS c FROM (SELECT a, NULL AS n FROM t) q",
    "of a grouped max": """SELECT a, coalesce(x, 2.5::DOUBLE) AS c
        FROM (SELECT a, max(NULL::DOUBLE) AS x FROM t GROUP BY a) q""",
    "of a grouped first": """SELECT a, coalesce(x, '007') AS c
        FROM (SELECT a, first(NULL::VARCHAR ORDER BY i) AS x FROM t GROUP BY a) q""",
    "written twice": """SELECT a, coalesce(CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL
        END, CASE WHEN a = 9 THEN NULL::VARCHAR WHEN a = 8 THEN NULL END, '007') AS c,
        (SELECT max(a) FROM t) AS k FROM t""",
}
# A typed `NULL` of a wider or another type than the values (#5625).
TYPED = ("NULL::BIGINT", "NULL::DOUBLE", "NULL::REAL", "NULL::DECIMAL(18, 4)")
CALLS = ("coalesce({n}, {v})", "greatest({n}, {v})", "nullif({v}, {n})", "if(a = 1, {n}, {v})")
SQL |= {
    f"{call.format(n=n, v=v)}": f"SELECT a, {call.format(n=n, v=v)} AS c FROM t"
    for n in TYPED
    for call in CALLS
    for v in ("i", "m")
}


@pytest.mark.parametrize("form", SQL)
def test_a_typed_null_converts_as_the_dialect_does(form: str, con: Connection) -> None:
    """The cast that DuckDB makes of the value stands in the plan; the `NULL` adds none."""
    own = duckdb.connect()
    own.register("t", TABLE)
    try:
        report = sv.verify(SQL[form], tables={"t": TABLE.schema})
    except sv.Unsupported:
        pytest.skip("not lifted")
    if report.verdict is not sv.Verdict.PROVED:
        pytest.skip(f"{report.verdict}")
    assert rows(report.run(con)) == sorted(map(repr, own.sql(SQL[form]).fetchall()))


WIDTHS = {
    "NULL": pa.int8(),  # no type stated: as before
    "NULL::SMALLINT": pa.int16(),
    "NULL::INTEGER": pa.int32(),
    "NULL::BIGINT": pa.int64(),
}


@pytest.mark.parametrize("null", WIDTHS)
def test_a_typed_null_keeps_its_width(null: str, con: Connection) -> None:
    report = sv.verify(f"SELECT a, {null} AS c FROM t", tables={"t": TABLE.schema})
    assert report.output["c"].to_pyarrow() == WIDTHS[null]
    assert report.run(con).schema.field("c").type == WIDTHS[null]


def test_an_ibis_null_keeps_its_width() -> None:
    report = sv.verify(T.select(c=ibis.null(), d=ibis.null("int64")))
    assert [str(t.to_pyarrow()) for t in report.output.values()] == ["int8", "int64"]


def test_a_column_of_another_type_is_refused() -> None:
    """The stop behind the rule: no expression is written whose branches have different types."""
    plan = json.loads(sv.verify(T.select(c=ibis.ifelse(T.a == 1, T.s, "007"))).internal_plan or "")
    branch = plan["relations"][0]["root"]["input"]["project"]["expressions"][0]["ifThen"]["ifs"][0]
    assert branch["then"]["selection"]["directReference"]["structField"].pop("field") == 1
    with pytest.raises(sv.SverifyError, match=r"column 1 .*beside text: .*CAST\(NULL AS VARCHAR\)"):
        written_plan(json.dumps(plan))
