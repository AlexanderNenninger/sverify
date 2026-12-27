### A lambda's comparisons count among the options a plan depends on

A comparison of doubles, or a `%`, inside a list's lambda was missing from what a report says
the plan depends on. DuckDB, Polars and Spark compare doubles as the portable semantics does, so
no result was wrong. An engine from outside that differs there could be certified as exact
([#5604](https://github.com/AlexanderNenninger/sverify/issues/5604)).
