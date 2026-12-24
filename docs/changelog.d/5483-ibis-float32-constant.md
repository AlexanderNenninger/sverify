### Ibis: a float32 column compared with a constant like 0.1 has Ibis's rows

An Ibis expression that compared a float32 column with a float constant did it in double
precision, where the column's 0.1 is not 0.1: `t.f == 0.1` found no row, and `t.f <= 0.1`
left out the row with 0.1. Ibis on DuckDB compares in single precision, and so does
sverify now, on every engine, as it already did for SQL
([#5483](https://github.com/AlexanderNenninger/sverify/issues/5483)). It holds for `==`, `<` and the like,
`isin`, `between`, `cases`, `bucket`, `nullif` and `contains`. A constant that Python
writes with an exponent, such as `1e-05`, stays a double, as in DuckDB. A
`Decimal("0.1")` beside a float32 column was refused and is rounded to a float32 now,
from its exact value. Ibis on DuckDB rounds a `Decimal` to three places first
([IB-25](upstream/bugs/IB-25.json)), so `Decimal("0.0001")` gives other rows there.

Arithmetic on a float32 column (`t.f + 0.1`, `t.f / 0.1`) and a constant filled in
(`t.f.fill_null(0.1)`, `coalesce`, `ifelse`, `greatest`, `least`) are still computed in
double, and so is a comparison with their result. Ibis on DuckDB computes them in single
precision and can give other rows ([#5507](https://github.com/AlexanderNenninger/sverify/issues/5507)).
