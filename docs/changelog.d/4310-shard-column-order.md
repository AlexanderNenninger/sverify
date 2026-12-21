### Polars reads a table's columns by name when it holds them in another order

The Polars engine matched a table's columns to the plan's by position when the
table was exactly as wide as the plan. A shard or input table with the same
columns in another order, which the schema check accepts by name, was read
with its values swapped. It is now read by name
([#4310](https://github.com/AlexanderNenninger/sverify/issues/4310)).
