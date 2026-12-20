### Guarded SQL raises on a window sum or quantile between infinities

A window `SUM` or `AVG` whose frame holds both `+∞` and `-∞` now raises a domain error in the written SQL and on Polars, as the grouped aggregate already did. DuckDB's `quantile_cont` between `-∞` and `+∞` now raises even when another value in the group is NaN ([#4492](https://github.com/AlexanderNenninger/sverify/issues/4492)).
