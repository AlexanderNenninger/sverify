"""Where DuckDB's cast of a double to DECIMAL(p, s) stops, for every type (#5502, ruling 546).

    python double_to_decimal_end.py

The product `x * 10^s` in doubles, rounded half away from zero, fits where it is below `10^p` as a
number and as a double. The script casts the doubles around `10^(p-s)`, and those whose product
lands on the double nearest `10^p`, and counts how often DuckDB agrees. Each value is read from a
table, so no constant folding answers for the cast.

It also counts the types with a double whose product is below `10^p` as a number only: the
precisions whose power of ten rounds down.
"""

import math
from collections import Counter
from fractions import Fraction

import duckdb


def product(x: float, s: int) -> int:
    """The rounded product, exact."""
    p = Fraction(abs(x) * float(10**s))
    return math.floor(p + Fraction(1, 2))


def around(p: int, s: int) -> list[float]:
    edge = float(Fraction(10) ** (p - s))
    x = edge
    for _ in range(4):
        x = math.nextafter(x, math.inf)
    out = {float(10**p) / float(10**s)}
    for _ in range(12):
        out.add(x)
        x = math.nextafter(x, 0)
    if p - s <= 15:
        # A product that only rounds up to `10^p`, such as 99.5 at DECIMAL(2, 0).
        out.add((10**p - 0.5) / float(10**s))
    return [v * sign for v in out for sign in (1, -1)]


def main() -> None:
    con = duckdb.connect()
    con.execute("CREATE TABLE t (x DOUBLE)")
    print("duckdb", duckdb.__version__)

    def fits(x: float, p: int, s: int) -> bool:
        con.execute("DELETE FROM t")
        con.execute("INSERT INTO t VALUES (?)", [x])
        try:
            con.execute(f"SELECT CAST(x AS DECIMAL({p}, {s})) FROM t").fetchall()
        except duckdb.ConversionException:
            return False
        return True

    casts = agree = types = 0
    only_as_number: Counter[int] = Counter()
    for p in range(1, 39):
        for s in range(p + 1):
            types += 1
            hit = False
            for x in around(p, s):
                n = product(x, s)
                casts += 1
                agree += fits(x, p, s) == (n < 10**p and float(n) < float(10**p))
                hit |= n < 10**p and not float(n) < float(10**p)
            only_as_number[p] += hit
    print(f"{agree} of {casts} casts as stated, over {types} types")
    per = {p: n for p, n in only_as_number.items() if n}
    print(f"below 10^p as a number only: {sum(per.values())} types;", end=" ")
    print(f"the precisions {sorted(per)} have {sum(p + 1 for p in per)} types")
    print("types per precision:", per)
    print("99.5 to DECIMAL(2, 0):", "fits" if fits(99.5, 2, 0) else "stops")


if __name__ == "__main__":
    main()
