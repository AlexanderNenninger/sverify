### Known issue: on Polars, a sum of a stored decimal product stops

On Polars, a node that takes a sum or an average, grouped or total, of a product of two decimals that
an earlier node of the same job stored stops at its first refresh with `the plan expects
Decimal(precision=9, scale=2)`, and writes nothing
([#5683](https://github.com/AlexanderNenninger/sverify/issues/5683)). An example is
`orders.select("k", fee=orders.price * orders.rate)`, stored, and then
`fees.group_by("k").agg(total=fees.fee.sum())`. Give the product its type in the first node,
`(orders.price * orders.rate).cast("decimal(18,4)")`, or run the second node as a job of its own that
reads the stored table. DuckDB is right, and so are a maximum, a `DISTINCT`, a key and a selection of
the column on Polars. 0.12.1 does the same.
