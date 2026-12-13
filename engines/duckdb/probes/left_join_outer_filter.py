"""Does DuckDB evaluate a WHERE over a left join on a pair that fails `on`? (#3993)

A filter that rejects NULLs lets an optimizer run the left join as an inner
join, and then `on` and the WHERE are filters side by side. If the WHERE
runs first, or on the right input before the join, it sees a pair that
fails `on` and can raise. Each query is safe under the plan as written:
the pairs that fail `on` carry NULLs into the WHERE.
"""

import duckdb

con = duckdb.connect()
print("duckdb", duckdb.__version__)


def tables(n: int) -> None:
    # a: n rows, keys 0..n-1. b: the same keys, one row per key; key 0 has
    # d = 0 and s = 'bad', the rest d = 1 and s = '7'.
    con.execute(f"CREATE OR REPLACE TABLE a AS SELECT i AS k, i + 5 AS x FROM range({n}) t(i)")
    con.execute(
        f"""CREATE OR REPLACE TABLE b AS SELECT i AS k,
            CASE WHEN i = 0 THEN 0 ELSE 1 END AS d,
            CASE WHEN i = 0 THEN 'bad' ELSE '7' END AS s
            FROM range({n}) t(i)"""
    )


QUERIES = {
    # The issue's example: the WHERE reads both sides.
    "mixed div": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 "
    "WHERE a.x // b.d > 1",
    "mixed div, on swapped": "SELECT count(*) FROM a LEFT JOIN b ON b.d <> 0 AND a.k = b.k "
    "WHERE a.x // b.d > 1",
    # The WHERE reads the right side only, so it can go below the join.
    "right cast": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.s <> 'bad' "
    "WHERE CAST(b.s AS INTEGER) > 1",
    "right div": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE 10 // b.d > 1",
    # No equality: a nested-loop or range join.
    "range join": "SELECT count(*) FROM a LEFT JOIN b ON a.k <= b.k AND a.k + 1 > b.k "
    "AND b.d <> 0 WHERE a.x // b.d > 1",
    # The null-rejecting test written out, then the raising one.
    "is not null first": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 "
    "WHERE b.k IS NOT NULL AND a.x // b.d > 1",
    # A subquery for the left join, filtered outside.
    "subquery": "SELECT count(*) FROM (SELECT a.x, b.d FROM a LEFT JOIN b "
    "ON a.k = b.k AND b.d <> 0) t WHERE t.x // t.d > 1",
}

for setting in (False, True):
    con.execute(f"SET error_on_division_by_zero = {str(setting).lower()}")
    for n in (5, 100_000):
        tables(n)
        for name, q in QUERIES.items():
            try:
                (r,) = con.execute(q).fetchone()
                out = f"ok {r}"
            except duckdb.Error as e:
                out = f"RAISES {type(e).__name__}: {str(e).splitlines()[0][:90]}"
            print(f"error_on_division_by_zero={setting} n={n} {name} | {out}")
            if n == 100_000 and setting:
                plan = con.execute("EXPLAIN " + q).fetchall()[0][1]
                print(plan)
