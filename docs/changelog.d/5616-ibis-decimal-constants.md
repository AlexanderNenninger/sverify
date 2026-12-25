### Known issue: Ibis arithmetic with a constant like 0.1 is computed in double

DuckDB reads the `0.1` in Ibis's SQL as a decimal, so Ibis on DuckDB computes `t.n * 0.1`,
`t.n % 0.1` and `ibis.literal(0.1) + ibis.literal(0.2)` exactly. Sverify computes them in
double and can report a plan as proved that gives other rows
([#5616](https://github.com/AlexanderNenninger/sverify/issues/5616)). Over an integer column
`n`, `t.filter(t.n * 0.1 == 0.3)` drops the row with 3, and `t.n % 0.1` gives 0.0999…
instead of 0. Until this is fixed, write the constants as decimals:
`t.n * Decimal("0.1") == Decimal("0.3")`. SQL queries aren't affected.

The same holds for a `float32` constant: `t.d == ibis.literal(0.1, "float32")` of a double
column compares with 0.10000000149011612, where Ibis on DuckDB compares with 0.1. Write
`t.d == 0.1`. 0.12.0 and 0.12.1 behave the same with `t.n * 0.1`; the `float32` constant was
run on 0.12.1 only.
