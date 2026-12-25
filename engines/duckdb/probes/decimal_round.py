"""`floor`, `ceil` and `round` of a decimal against exact arithmetic, and the
type of each result (duckdb-decimal-round). Run: python decimal_round.py"""

from collections.abc import Callable
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal, localcontext

import duckdb

TYPES = [(3, 1), (4, 2), (9, 3), (18, 4), (21, 1), (22, 2), (36, 16), (38, 2), (38, 20)]


def units(p: int, s: int) -> list[int]:
    """The type's ends, whole values and their neighbours, and ties at each place."""
    top, one = 10**p - 1, 10**s
    found = {0, 1, top}
    for whole in (0, 1, 2, 7):
        found |= {whole * one + e for e in (0, 1, -1, one // 2, one // 2 + 1, one // 2 - 1)}
    for k in range(1, s):
        half = 10 ** (s - k) // 2
        found |= {half - 1, half, half + 1, 3 * half}
    return sorted({sign * u for u in found if abs(u) <= top for sign in (1, -1)})


def rounded(k: int, s: int) -> Callable[[Decimal], Decimal]:
    return lambda x: x if k >= s else x.quantize(Decimal(1).scaleb(-k), ROUND_HALF_UP)


def main() -> None:
    con = duckdb.connect()
    values = wrong = 0
    with localcontext(prec=80):
        for p, s in TYPES:
            rows = ", ".join(
                f"(CAST('{Decimal(u).scaleb(-s):f}' AS DECIMAL({p}, {s})))" for u in units(p, s)
            )
            con.execute(f"CREATE OR REPLACE TABLE t AS SELECT * FROM (VALUES {rows}) v(x)")
            forms = {
                "floor(x)": lambda x: x.to_integral_value(ROUND_FLOOR),
                "ceil(x)": lambda x: x.to_integral_value(ROUND_CEILING),
                "round(x)": rounded(0, s),
                **{f"round(x, {k})": rounded(k, s) for k in sorted({0, 1, s - 1, s, s + 1, s + 5})},
            }
            for form, exact in forms.items():
                got = con.execute(f"SELECT x, {form}, typeof({form}) FROM t").fetchall()
                bad = [(x, v, exact(x)) for x, v, _ in got if v != exact(x)]
                values, wrong = values + len(got), wrong + len(bad)
                print(f"DECIMAL({p},{s})", form, {t for *_, t in got}, bad[:3])
    print(f"duckdb {duckdb.__version__}: {values} values, {wrong} differ")


if __name__ == "__main__":
    main()
