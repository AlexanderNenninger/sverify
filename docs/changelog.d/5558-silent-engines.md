### An engine that doesn't say which zero it returns isn't carried under `zeros="exact"`

A postcondition that tells `-0.0` from `0.0` now refuses an engine whose entry states nothing
about the zero a rerun gives at an operation the plan uses. DuckDB, Polars and Spark state it
everywhere, so this concerns engines from outside only
([#5558](https://github.com/AlexanderNenninger/sverify/issues/5558)).
