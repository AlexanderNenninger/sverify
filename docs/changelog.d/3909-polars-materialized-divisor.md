### Double `%` and `//` verify on Polars by a grouping key

Polars divides by a column it holds at the frame's height with its exact
kernel, and by one value through the reciprocal. sverify now tells the two
apart where the plan shows it: under `semantics="polars"`, `%` and `//` of
doubles verify where the divisor is a grouping key, arithmetic over one, or
any divisor over a relation of at most one row, and a double division by
such a divisor gets the exact quotient's bound on Polars again (#3909). By a
table's column, a constant, a `CASE` of constants or a context value they
stay refused, since a caller's frame or a partition can hold a column as one
value, and the refusal names the cause and the ways out: DuckDB, Spark or
`unverified=True`.
