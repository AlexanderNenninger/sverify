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


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("beside", BESIDE)
@pytest.mark.parametrize("form", FORMS)
def test_a_null_does_not_type_its_case(form, beside, engine):
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    query = f"SELECT {FORMS[form]} AS c, {BESIDE[beside]} AS k FROM t"
    report = sv.verify(query, tables={name: table.schema for name, table in TABLES.items()})
    assert report.verdict is sv.Verdict.PROVED
    con, own = sv.connect(), duckdb.connect()
    for name, table in TABLES.items():
        con.put(name, table)
        own.register(name, table)
    expected = own.execute(query).fetchall()
    got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
    assert sorted(map(str, got)) == sorted(map(str, expected))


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
    pytest.importorskip({"spark": "pyspark"}.get(engine, engine))
    nulls = [branches.format(x=form.format(t=ty)) for form in ONLY_NULLS.values()]
    cases = [f"CASE WHEN a = 1 THEN {x} ELSE {VALUES[ty]} END" for x in nulls]
    columns = ", ".join(f"{case} AS c{i}" for i, case in enumerate(cases))
    query = f"SELECT {columns}, (SELECT max(a) FROM u) AS k FROM t"
    report = sv.verify(query, tables={name: table.schema for name, table in TABLES.items()})
    assert report.verdict is sv.Verdict.PROVED
    con, own = sv.connect(), duckdb.connect()
    for name, table in TABLES.items():
        con.put(name, table)
        own.register(name, table)
    got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
    assert sorted(map(repr, got)) == sorted(map(repr, own.execute(query).fetchall()))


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
