### Arithmetic widened by a cast to BIGINT runs at 64 bits

A sum, difference, product or negation of narrower columns that a cast widens, such as
`max(a::BIGINT + b::BIGINT)` over `INTEGER` columns, was proved and then checked against
the columns' own width when it ran, in any query that has an aggregate, a window
function, `QUALIFY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT`, `NOT IN` or a scalar
subquery with an aggregate anywhere in it
([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On DuckDB and
Spark the run stopped with `CAST to a 32-bit integer out of range`. On Polars it could
return wrong values without a message: a sum past the narrower type became NULL, so
`max`, `min`, `avg`, `count(DISTINCT)`, a group key or a `HAVING` was wrong. These
queries now run at 64 bits, and one cast is enough, as in `a::BIGINT + b`. Results in
the narrower type are right too, as in `max((s::BIGINT + s::BIGINT)::INTEGER)` of a
`SMALLINT`. Arithmetic without a cast still stops past its column's width, as in DuckDB.
Division isn't covered: `max(a::BIGINT // b)` still goes wrong for `-2147483648 // -1`
([#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).

Ibis's `x + x` over such a sum is no longer refused as 32-bit arithmetic. In a Substrait
plan of your own, `add`, `subtract`, `multiply` or `negate` on integers without an output
type, which Substrait requires, is now 64-bit arithmetic; it was as wide as its arguments.

Stored tables keep their digests, so nothing is computed again: the upgrading page says
which tables that Polars wrote to check.
