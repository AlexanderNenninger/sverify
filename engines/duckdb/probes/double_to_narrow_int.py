"""DuckDB's cast of an integral double to TINYINT, SMALLINT and INTEGER at the edges (#5501).

    python double_to_narrow_int.py

A double inside the type's range gives its value; one outside it, NaN and the infinities
raise. Each value is read from a table, so no constant folding answers for the cast. Prints
one line per type and how many of its cases are as stated, then the clamp and the CASE that a
report's hint names, on the same values.
"""

import duckdb

TYPES = {"TINYINT": 8, "SMALLINT": 16, "INTEGER": 32}


def cast(con: duckdb.DuckDBPyConnection, expr: str, x: float | None) -> str:
    con.execute("CREATE OR REPLACE TABLE t (x DOUBLE)")
    con.execute("INSERT INTO t VALUES (?)", [x])
    try:
        return str(con.execute(f"SELECT {expr} FROM t").fetchall()[0][0])
    except duckdb.ConversionException:
        return "raises"


def main() -> None:
    con = duckdb.connect()
    print("duckdb", duckdb.__version__)
    for name, bits in TYPES.items():
        lo, hi = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
        inside = [float(v) for v in (lo, lo + 1, -1, 0, 1, hi - 1, hi)]
        outside = [float(lo - 1), float(hi + 1), float("nan"), float("inf"), float("-inf")]
        right = 0
        for fn in ("round", "floor", "ceil"):
            plain = f"CAST({fn}(x) AS {name})"
            right += sum(cast(con, plain, x) == str(int(x)) for x in inside)
            right += sum(cast(con, plain, x) == "raises" for x in outside)
        print(f"{name}: {right} of {3 * (len(inside) + len(outside))} as stated")
        clamp = f"CAST(round(least(greatest(x, {lo}), {hi})) AS {name})"
        case = f"CASE WHEN x BETWEEN {lo} AND {hi} THEN CAST(round(x) AS {name}) END"
        print("  outside and NULL, clamped:", [cast(con, clamp, x) for x in [*outside, None]])
        print("  outside and NULL, CASE:   ", [cast(con, case, x) for x in [*outside, None]])


if __name__ == "__main__":
    main()
