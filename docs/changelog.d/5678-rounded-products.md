### A refresh no longer rounds a product of decimals

An incremental refresh of an Ibis node could round what it computed from a product of two
decimal columns to the decimal places of one factor, without an error and under a proved
verdict ([#5678](https://github.com/AlexanderNenninger/sverify/issues/5678)). With
`price` as `decimal(9,2)` and `rate` as `decimal(4,2)`, the node
`t.group_by("k").agg(fee=(t.price * t.rate).sum())` stored 0.3900 where 0.3885 is right. The
first refresh of a node was right, and a later one was wrong for the groups that it changed.
It could happen where a node groups, uses `distinct` or a semi or anti join, and the product
is

- in a `sum`, also in a filter on that sum, which could drop rows;
- in a `min` or `max`, a key, a `distinct` or a column of the join, for a column computed
  from it, such as `max(price * rate) + 1`. The minimum, maximum or key itself was right.

The remainder of a product, `(price * rate) % 5`, and that of a constant with more decimal
places than the column, `Decimal("0.001") % price`, were rounded in the same places and in an
average. The second isn't proved by itself, so only a node with `on_unproved="warn"` could store
it.

Projections, inner joins, totals without a group, averages and SQL nodes were right.
So was a product cast to as many decimal places as both factors have together,
`(t.price * t.rate).cast("decimal(13,4)")`. A cast to fewer places may do nothing: Ibis drops
one to the type it gives the product
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). 0.9.0 to 0.12.1 do this, on
DuckDB, Polars and Spark. The first refresh computes the nodes that this can have touched
again, and a node that reads one gets the corrected rows with its next refresh
([Upgrading](upgrading.md)).

On Polars, nodes with such a product as a key, a `distinct` or a column of an earlier step or
of a join stopped at the second refresh with `the plan expects Decimal(precision=9, scale=2)`
instead; they refresh now
([#5672](https://github.com/AlexanderNenninger/sverify/issues/5672)).

A group's sum of 10^36 or more, of a column with fewer than two decimal places, no longer
stops a refresh.

Still wrong, also in a first run: a query that chooses between a value with fewer decimal places
and such a remainder, in this order, on DuckDB
and Spark
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). Sums, averages, arithmetic,
comparisons and filters over `ibis.ifelse(late, price, (price * rate) % 5)` round the remainder to
the places of `price`, under a proved verdict. A constant or a whole number in the place of
`price`, and a union of the two, do the same. Cast the remainder to as many decimal places as both
factors have together, `((price * rate) % 5).cast("decimal(13,4)")`. Polars refuses these queries.
