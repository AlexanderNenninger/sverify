### Lists and structs of doubles, and `COUNT(DISTINCT x)`, count among the options a plan depends on

A report names the options of an engine that a plan's result depends on, such as whether `-0.0`
equals `0.0`. These places were missing:

- comparisons, grouping, `DISTINCT`, joins and window partitions over a list or a struct that
  holds doubles;
- `COUNT(DISTINCT x)`, `SUM(DISTINCT x)` and `MODE(x)` over doubles.

`IS NULL` of a double no longer counts as a comparison, since no option changes it. Some plans that
filter on `x IS NOT NULL` move from `tested` to `proved`.

DuckDB, Polars and Spark compare them as the portable semantics does, so no result was wrong. An
engine from outside that differs there could be certified as exact. An engine without a profile
is now refused where its rows depend on doubles within a list
([#5621](https://github.com/AlexanderNenninger/sverify/issues/5621)).
