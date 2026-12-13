"""The reports sverify gives the probe's queries (#3993): does one list the
raise Spark gives (`left_join_outer_filter.py`)?"""

import ibis

import sverify as sv

TABLES = {
    "a": {"k": "BIGINT NOT NULL", "x": "BIGINT NOT NULL"},
    "b": {"k": "BIGINT NOT NULL", "d": "BIGINT NOT NULL", "s": "VARCHAR NOT NULL"},
}
IBIS_TABLES = {
    "a": ibis.table({"k": "!int64", "x": "!int64"}, name="a"),
    "b": ibis.table({"k": "!int64", "d": "!int64", "s": "!string"}, name="b"),
}
# (name, DuckDB SQL, Spark SQL): the guard `b.d <> 0` or `b.s <> 'bad'` is in `on`.
CASES = [
    (
        "mixed div",
        "SELECT a.x FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE a.x // b.d > 1",
        "SELECT a.x FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE a.x div b.d > 1",
    ),
    (
        "right div",
        "SELECT a.x FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE 10 // b.d > 1",
        "SELECT a.x FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE 10 div b.d > 1",
    ),
    (
        "right cast",
        "SELECT a.x FROM a LEFT JOIN b ON a.k = b.k AND b.s <> 'bad' "
        "WHERE CAST(b.s AS INTEGER) > 1",
        "SELECT a.x FROM a LEFT JOIN b ON a.k = b.k AND b.s <> 'bad' WHERE CAST(b.s AS INT) > 1",
    ),
]


def show(label: str, make) -> None:
    try:
        report = make()
        issues = [f"{i.code}" for i in report.issues]
        print(f"{label} | verdict {report.verdict.value} | issues {issues}")
    except Exception as e:
        print(f"{label} | {type(e).__name__}: {str(e).splitlines()[0][:120]}")


for name, duck, spark in CASES:
    for semantics in ("portable", "duckdb"):
        show(
            f"{name} duckdb-sql semantics={semantics}",
            lambda: sv.verify(duck, tables=TABLES, semantics=semantics),
        )
    for semantics in ("portable", "spark"):
        show(
            f"{name} spark-sql semantics={semantics}",
            lambda: sv.verify(
                sv.sql(spark, dialect="spark", tables=IBIS_TABLES), semantics=semantics
            ),
        )
