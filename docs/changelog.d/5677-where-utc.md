### A source's `where` is read in UTC on every path

A `where` on a Delta or Iceberg source, or a scan that DuckDB reads itself, now runs with the session's time zone UTC, on any host and any engine. Before, the first read of a Delta source by DuckDB was in UTC, and the rest (a change feed, the Polars and Spark paths, Iceberg) used the host's zone. On a host outside UTC, a bound such as `ts >= '2026-01-01'` on a zoned column then kept other rows from one read to the next, and a sink could hold rows that the source's filter set aside, or lack rows it kept ([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)).

A node over a source with a `where` that may read the session's time zone (any `where` that is not only a comparison of columns without a zone with numbers and strings) is computed again once, from the source as it is now, since a sink written by an earlier release may hold wrong rows. A node whose sources have no such `where` keeps its sink and writes nothing.
