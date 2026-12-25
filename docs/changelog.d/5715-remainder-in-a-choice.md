### Known issue: on DuckDB and Spark, a remainder of a product beside a value with fewer decimal places is rounded

On DuckDB and Spark, a query that chooses between a value with fewer decimal places and a remainder of a product, in this
order, rounds the remainder, although the plan is proved and at a first run too
([#5715](https://github.com/AlexanderNenninger/sverify/issues/5715)). Sums, averages, arithmetic, comparisons and
filters over `ibis.ifelse(late, price, (price * rate) % 5)` are then wrong. A constant or a whole number in the
place of `price`, and a union of the two, do the same. Polars refuses these queries.

Cast the remainder to as many decimal places as both factors have together:
`((price * rate) % 5).cast("decimal(13, 4)")` for two columns with 2 places each. This
was right on DuckDB and Polars; we haven't run it on Spark. In a union, give both sides the
same cast.
