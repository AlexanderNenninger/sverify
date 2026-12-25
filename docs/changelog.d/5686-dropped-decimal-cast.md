### Known issue: Ibis drops a cast that rounds a decimal product to Ibis's own type

Ibis gives a product of two decimals the larger number of decimal places of its factors, though the
product has as many as both together. A cast of the product to exactly the type Ibis gives it is
dropped without a message, so sverify never sees it
([#5686](https://github.com/AlexanderNenninger/sverify/issues/5686)). With `price` as `decimal(9,2)` and
`rate` as `decimal(4,2)`, `(t.price * t.rate).cast("decimal(9, 2)").sum()` adds up products with four
places, where the query rounds each to two. To round, cast to another precision,
`(t.price * t.rate).cast("decimal(18, 2)")`; `(t.price * t.rate).type()` shows the type to avoid. In SQL the
cast is kept. 0.12.1 does the same.
