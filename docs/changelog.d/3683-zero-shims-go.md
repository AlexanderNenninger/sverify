### A double SUM, AVG or continuous quantile is an open place under exact zeros

Under `zeros="exact"` (and so `sv.equivalent()` with its defaults), a double
`SUM`, `AVG` or `QUANTILE_CONT` is an open place until a tie-down fixes its
zero, on every engine alike: the report names it in its open places, with the
projection that fixes it,
`CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN CAST('NaN' AS DOUBLE) ELSE c END`.
Polars and DuckDB now return their own zero there, where sverify used to
rewrite it to `+0.0`: Polars's `SUM` and `AVG` of zeros, and DuckDB's
`QUANTILE_CONT` and `MEDIAN` between zeros
([polars-sum-negative-zero](../engines/polars/facts/polars-sum-negative-zero.json),
[duckdb-minmax-zero-sign](../engines/duckdb/facts/duckdb-minmax-zero-sign.json)).
The native table reads of DuckDB and Spark read doubles raw, a `-0.0` and a
NaN's bits as the file holds them, where they used to read `-0.0` as `0.0` and
every NaN as one. Results compared up to one zero, the sinks' default, are unchanged (#3683).
