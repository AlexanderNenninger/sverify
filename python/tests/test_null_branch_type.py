"""A `NULL` in a `CASE` has the type of the other branch (#5504), also where the checker writes one
without a type: as a BIGINT it turned `'007'` into 7, in SQL beside a subquery and in Ibis without
one."""

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv

TABLES = {
    "t": pa.table({"a": pa.array([1, 2], pa.int64()), "b": ["x", "y"]}),
    "u": pa.table({"a": pa.array([1], pa.int64())}),
}
BESIDE = {"a subquery": "(SELECT max(a) FROM u)", "an IN": "a IN (SELECT a FROM u)"}
FORMS = {
    "case": "CASE WHEN a = 1 THEN NULL ELSE '007' END",
    "typed": "CASE WHEN a = 1 THEN NULL::VARCHAR ELSE '007' END",
    "nested": "CASE WHEN a > 5 THEN 'q' WHEN a = 1 THEN NULL ELSE '007' END",
    "no else": "CASE WHEN a = 1 THEN '007' WHEN a = 2 THEN NULL END",
    "boolean, no else": "CASE WHEN a = 1 THEN TRUE WHEN a = 2 THEN NULL END",
    "date, no else": "CASE WHEN a = 1 THEN DATE '2024-05-06' WHEN a = 2 THEN NULL END",
    "two nulls first": "CASE WHEN a = 1 THEN NULL WHEN a = 2 THEN NULL ELSE '007' END",
    "greatest": "greatest(NULL, '007')",
    "least": "least('007', NULL)",
    "concat": "concat('0', CASE WHEN a = 1 THEN '07' WHEN a = 2 THEN NULL END)",
    "if": "if(a = 1, NULL, '007')",
    "coalesce": "coalesce(NULL, '007')",
    "nullif": "nullif('007', '8')",
    "boolean": "coalesce(NULL, TRUE)",
    "date": "coalesce(NULL, DATE '2024-01-01')",
    "timestamp": "coalesce(NULL, TIMESTAMP '2024-01-01 00:00:00')",
    "double": "CASE WHEN a = 1 THEN NULL ELSE 2.5::DOUBLE END",
    "integer": "CASE WHEN a = 1 THEN NULL ELSE 7 END",
    "column": "CASE WHEN a = 1 THEN NULL ELSE b END",
}


def agrees(query: str, engine: str) -> None:
    """The query is proved, and `engine` gives DuckDB's own rows."""
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    report = sv.verify(query, tables={name: table.schema for name, table in TABLES.items()})
    assert report.verdict is sv.Verdict.PROVED
    con, own = sv.connect(), duckdb.connect()
    for name, table in TABLES.items():
        con.put(name, table)
        own.register(name, table)
    got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
    assert sorted(map(repr, got)) == sorted(map(repr, own.execute(query).fetchall()))


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("beside", BESIDE)
@pytest.mark.parametrize("form", FORMS)
def test_a_null_does_not_type_its_case(form, beside, engine):
    query = f"SELECT {FORMS[form]} AS c, {BESIDE[beside]} AS k FROM t"
    agrees(query, engine)


ONLY_NULLS = {
    "typed": "NULL::{t}",
    "greatest": "greatest(NULL::{t}, NULL)",
    "least": "least(NULL, NULL::{t})",
    "least in greatest": "greatest(least(NULL::{t}, NULL), NULL)",
    "least in case": "CASE WHEN a = 9 THEN least(NULL::{t}, NULL) ELSE NULL END",
    "case": "CASE WHEN a = 9 THEN NULL::{t} WHEN a = 8 THEN NULL END",
    "if": "if(a = 9, NULL::{t}, NULL)",
    "coalesce": "coalesce(NULL::{t}, NULL)",
    "nullif": "nullif(NULL::{t}, NULL)",
}
VALUES = {
    "VARCHAR": "'007'",
    "BOOLEAN": "TRUE",
    "DATE": "DATE '2024-05-06'",
    "DOUBLE": "2.5::DOUBLE",
}


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("branches", ["{x} WHEN a = 5 THEN NULL", "NULL WHEN a = 5 THEN {x}"])
@pytest.mark.parametrize("ty", VALUES)
def test_nothing_but_nulls_does_not_type_a_case(ty, branches, engine):
    """Each form that gives only `NULL`s, before and after a `NULL` (#5639); once in a query,
    since one written twice is a column of an inner query (#5630)."""
    nulls = [branches.format(x=form.format(t=ty)) for form in ONLY_NULLS.values()]
    cases = [f"CASE WHEN a = 1 THEN {x} ELSE {VALUES[ty]} END" for x in nulls]
    columns = ", ".join(f"{case} AS c{i}" for i, case in enumerate(cases))
    query = f"SELECT {columns}, (SELECT max(a) FROM u) AS k FROM t"
    agrees(query, engine)


#: A typed `NULL` in one step and its reader in the next (#5630, 0.12.2's release checks).
READERS = {
    "coalesce": "coalesce(o, '007')",
    "case": "CASE WHEN a = 1 THEN o ELSE '007' END",
    "greatest": "greatest(o, '007')",
    "a column": "coalesce(o, b)",
}


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("beside", BESIDE)
@pytest.mark.parametrize("reader", READERS)
def test_a_typed_null_beside_a_subquery_keeps_its_type(reader, beside, engine):
    step = f"SELECT a, b, {BESIDE[beside]} AS k, NULL::VARCHAR AS o FROM t"
    agrees(f"SELECT a, {READERS[reader]} AS c FROM ({step}) q", engine)


ALWAYS_NULL = "CASE WHEN TRUE THEN NULL ELSE 'z' END"


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("other", ["'007'", "NULL"])
@pytest.mark.parametrize("cond", ["7 IN (SELECT a FROM u)", "a IN (SELECT a FROM u)"])
def test_a_case_that_is_always_null_does_not_type_an_if(cond, other, engine):
    """`'007'` became 7 up to 0.12.2, and 0.12.2 stops where both branches are NULL."""
    agrees(f"SELECT a, if({cond}, {ALWAYS_NULL}, {other}) AS c FROM t", engine)


T = ibis.table({"a": "int64", "b": "string"}, name="t")
IBIS = {
    "ifelse": (ibis.ifelse(T.a == 1, ibis.null(), "007"), [None, "007"]),
    "ifelse, None": (ibis.ifelse(T.a == 1, None, "007"), [None, "007"]),
    "cases": (ibis.cases((T.a == 1, ibis.null()), else_="007"), [None, "007"]),
    "two nulls": (
        ibis.ifelse(T.a == 1, None, ibis.ifelse(T.a == 3, None, "007")),
        [None, "007"],
    ),
    "boolean": (ibis.ifelse(T.a == 1, None, True), [None, True]),
    "typed": (ibis.ifelse(T.a == 1, ibis.null("string"), "007"), [None, "007"]),
    "float null": ((T.a + 2**53).nullif(ibis.null("float64")), [2**53 + 1, 2**53 + 2]),
}


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("form", IBIS)
def test_a_null_does_not_type_an_ibis_case(form, engine):
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    value, expected = IBIS[form]
    report = sv.verify(T.select("a", c=value), requires={"t": [ibis._.a.between(0, 9)]})
    assert report.verdict is sv.Verdict.PROVED
    con = sv.connect()
    con.put("t", TABLES["t"])
    rows = sorted(report.run(con, engine).to_pylist(), key=lambda row: row["a"])
    assert [repr(row["c"]) for row in rows] == [repr(v) for v in expected]
