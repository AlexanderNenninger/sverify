### Known issue: on Polars, a node over a computed decimal can stop

On Polars, a node stops at its first refresh with `the plan expects Decimal(…)`, and writes nothing,
if it reads what an earlier node of the same job stored and takes, grouped or total,

- a sum or an average of a stored product of two decimals, as in
  `orders.select("k", fee=orders.price * orders.rate)`, stored, and then
  `fees.group_by("k").agg(total=fees.fee.sum())`;
- a sum of a stored sum of such a product, `(orders.price * orders.rate).sum()`

([#5683](https://github.com/AlexanderNenninger/sverify/issues/5683)). Cast the product in
the first node, `(orders.price * orders.rate).cast("decimal(18, 4)")`, to a decimal with as many
decimal places as both factors have together: `decimal(18, 4)` for two columns with 2 places each,
`decimal(38, 6)` for 4 and 2. With fewer, Ibis can drop the cast
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)).
Or run the second node as a job of its own that reads the stored table. DuckDB is right, and so are a maximum, a `DISTINCT`, a key and a
selection of a stored product on Polars. 0.12.1 does the same.

A later refresh on Polars stops with the same message where a remainder has more digits before the
decimal point than Ibis gives it, such as `(t.a * t.b) % 900` for a `decimal(4,0)` and a
`decimal(4,2)`, and stands in a key, a `DISTINCT` or a `max` with a calculation on it
([#5672](https://github.com/AlexanderNenninger/sverify/issues/5672)). Cast the remainder to a wider
type, `((t.a * t.b) % 900).cast("decimal(9, 2)")`.
