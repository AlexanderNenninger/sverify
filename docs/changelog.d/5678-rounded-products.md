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

A node that sums or groups by the remainder of a product keeps no state per group for now: each
refresh computes its view again and writes what changed. A cast of the remainder to a type with
enough decimal places keeps the state. A remainder that is only in a filter costs no state.

A group's sum of 10^36 or more, of a column with fewer than two decimal places, no longer
stops a refresh.

Still wrong, also in a first run
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)): two forms that put a value with
fewer decimal places first. Sums, averages, arithmetic, comparisons and filters over them round to
the places of the first value, under a proved verdict. Polars refuses both.

- On DuckDB and Spark, a `CASE` with a remainder of a product after a column, a constant or a whole
  number: `ibis.ifelse(late, price, (price * rate) % 5)`. Cast the remainder.
- On DuckDB, a union of a column with a product or such a remainder:
  `t.select(v=t.price).union(t.select(v=t.price * t.rate))`. Cast both inputs to one type. Spark
  isn't checked yet for this form.

The cast needs a type with enough decimal places for every value: for the product or its remainder,
as many as both factors have together. With a `price` of decimal(9,2) and a `rate` of decimal(4,2)
that's four, so `.cast("decimal(13,4)")`, which gives the right rows on DuckDB and Polars. A cast to
the type that Ibis shows for the column, here decimal(9,2), doesn't help.
