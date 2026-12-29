### The checker bounds `first_value`, `first` and list elements, and a cast around them gives its type

`report.facts` now gives a range for an integer that is one of a column's values: `first_value`, `last_value`, `nth_value`, `first`, `last`, `any_value` and the elements of a list built with `[a, b]` or `list_concat`. It said that nothing was known of them. A postcondition that needs the range, such as `o BETWEEN 1 AND 30`, can now be proved.

In SQL, `CAST(first(a ORDER BY k) AS SMALLINT)` over a `SMALLINT` column gives a `SMALLINT`, as a cast around `max(a)` does. It gave a `BIGINT`. The same holds for the other functions above, `UNNEST` and `a // 2` ([#6545](https://github.com/AlexanderNenninger/sverify/issues/6545)). A cast around a scalar subquery, a value read from text or an integer that is always `NULL` still has no effect.

Under `semantics="duckdb"`, a query that reads such a value where a function may raise, such as `sqrt(first(x ORDER BY k))` over an `x` in [1, 9], is no longer refused with `own_raise` when the range keeps it safe. DuckDB's `first`, `last` and `array_agg` keep a `NULL` that the portable semantics skips, and the checker took that to mean any value. No theorem covers this step, so the route's evidence is `tested`.
