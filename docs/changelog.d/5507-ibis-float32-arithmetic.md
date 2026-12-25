### Ibis: arithmetic on a float32 column needs a cast, and a constant filled into one is a float32

DuckDB computes `t.f / 2` and `t.f + 0.1` of a float32 column in single precision.
Sverify computed them in double, so a filter such as `t.f / 2 > 0.1` could keep other rows
than Ibis on DuckDB. Sverify has no single-precision arithmetic yet
([#417](https://github.com/AlexanderNenninger/sverify/issues/417)), so it refuses `/`,
`//` and `%` of a float32 now, and `+`, `-` or `*` with a constant like 0.1, unless a
double takes part. The message shows the expression to write, such as
`_.f.cast("float64") / 2`, which gives the results from before
([#5507](https://github.com/AlexanderNenninger/sverify/issues/5507)).

A constant that `fill_null`, `coalesce`, `ifelse`, `cases`, `greatest` or `least` puts
beside a float32 is rounded to a float32, as in SQL and in Ibis on DuckDB, so the 0.1 in
`t.f.fill_null(0.1)` comes out as 0.10000000149011612. A `sum`, a `mean` and other
statistics of such a column are refused, as they are of any float32. So is a comparison of
a float32 with a column that holds a constant, or with `t.n * 0.1`.
A constant written with an exponent, such as `ibis.literal(1e-05, "float32")`, is a double
to DuckDB, so `greatest` or `coalesce` of a float32 and that constant is computed in
double. Arithmetic that only Ibis calls a float32, such as `ibis.literal(0.1, "float32") * t.n`,
stays refused, and the message shows it with a Python float.

Sverify refuses `clip` of a float32 to a bound with an exponent, such as
`t.f.clip(lower=ibis.literal(1e-05, "float32"))`, which ran before. So it does
with a constant halfway between two float32 values in `coalesce` or `ifelse`, such as
`t.f.fill_null(ibis.literal(16777217.0, "float32"))`. Cast the column first.
