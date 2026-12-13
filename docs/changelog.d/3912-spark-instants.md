### Instants run on Spark

Spark runs a plan over an instant (a UTC-zoned timestamp, D53) as DuckDB and
Polars do: compared, ordered, grouped, joined, and taken by `MIN`, `MAX`,
`CASE`, `COALESCE`, `NULLIF` and `DISTINCT`. An instant is a `TIMESTAMP_LTZ`
on sverify's session, whose zone is UTC
([spark-time-zones](../engines/spark/facts/spark-time-zones.json)), and comes
back as `timestamp[us, tz=UTC]`. Before, Spark refused every UTC-zoned column
([#3912](https://github.com/AlexanderNenninger/sverify/issues/3912)).
