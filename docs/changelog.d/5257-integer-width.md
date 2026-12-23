### INTEGER arithmetic overflows at 32 bits whatever its operands are

Sverify computed some INTEGER sums, differences and products at 64 bits, where
DuckDB raises past 2147483647: with `any_value(a)`, `l[1]`, an unnested
element, a column of `greatest(a, 0)`, or a `CASE` that reads no column.
`verify` proved the plan and the run returned the larger number. It now reports
the overflow ([#5257](https://github.com/AlexanderNenninger/sverify/issues/5257)).
