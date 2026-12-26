### Arithmetic widened by a cast to BIGINT runs at 64 bits

A sum, difference, product or negation of narrower columns that a cast widens, such as
`max(a::BIGINT + b::BIGINT)` over `INTEGER` columns, was proved and then checked against
the columns' own width when it ran, in any query that has an aggregate, a window
function, `QUALIFY`, `DISTINCT`, `UNION`, `INTERSECT`, `EXCEPT`, `NOT IN` or a scalar
subquery with an aggregate anywhere in it
([#5543](https://github.com/AlexanderNenninger/sverify/issues/5543)). On DuckDB and
Spark the run stopped with `CAST to a 32-bit integer out of range`. On Polars it could
return wrong values without a message: a sum past the narrower type became NULL, so
`max`, `min`, `avg`, `count(DISTINCT)`, a group key or a `HAVING` was wrong. In Ibis no
cast is needed to meet it, since `(t.a + t.a).max()` widens by itself. These
queries now run at 64 bits, and one cast is enough, as in `a::BIGINT + b`. Results in
the narrower type are right too, as in `max((s::BIGINT + s::BIGINT)::INTEGER)` of a
`SMALLINT`. Arithmetic without a cast still stops past its column's width, as in DuckDB.
Division isn't covered: `max(a::BIGINT // b)` still goes wrong for `-2147483648 // -1`
([#5552](https://github.com/AlexanderNenninger/sverify/issues/5552)).

Ibis's `x + x` over such a sum is no longer refused as 32-bit arithmetic.

One call loses a check: `sverify.engines.run` given a report's `internal_plan`, for Ibis
arithmetic on narrow integers under an aggregate, such as `(-t.s).max()` over `int16`.
It stopped past the column's width, and now returns the wider value, as it did already
without an aggregate. Use `Report.run`, or a node's `internal_plan`, which keep the check
([#5566](https://github.com/AlexanderNenninger/sverify/issues/5566)).

A plan exported with `to_substrait()` isn't covered: the export still states this
arithmetic in the narrower type, so the plan stops past that type when it's read back
([#5557](https://github.com/AlexanderNenninger/sverify/issues/5557)).

A stored table of such a query is computed again at its first refresh: see
[Upgrading](upgrading.md).
