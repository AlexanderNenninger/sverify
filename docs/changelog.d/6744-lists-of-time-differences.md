### Lists of the time between two timestamps are refused

An Ibis query that collected `b - a` of two timestamps and used the list, such as for its length, was proved. DuckDB and
Spark then stopped with a type error, and Polars refused it
([#6744](https://github.com/AlexanderNenninger/sverify/issues/6744)). sverify now refuses it before a run. Collect a
number instead, such as `b.delta(a, unit="second")`.
