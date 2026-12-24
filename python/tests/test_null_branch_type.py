"""A `NULL` in a `CASE` has the type of the other branch (#5504), also where the checker writes one
without a type, beside a subquery: as a BIGINT there it turned `'007'` into 7."""

import duckdb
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
    "nested nulls": "CASE WHEN a = 1 THEN CASE WHEN a > 0 THEN NULL ELSE NULL END ELSE '007' END",
    "coalesce of a case": "coalesce(CASE WHEN a = 1 THEN NULL WHEN a = 2 THEN NULL END, '007')",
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
