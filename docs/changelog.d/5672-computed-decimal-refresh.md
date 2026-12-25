### Known issue: a refresh on Polars stops at a computed decimal

On Polars, a stored node that groups by a computed decimal such as `d * d` or `d + d`, takes its
distinct values, or takes its `max` per group, stops at the first refresh that brings new rows, with
`column has type Decimal(…), the plan expects Decimal(…)`. Nothing is written, and the stored rows
are right. Refresh the node on DuckDB
([#5672](https://github.com/AlexanderNenninger/sverify/issues/5672)). 0.12.0 and 0.12.1 do the same.
