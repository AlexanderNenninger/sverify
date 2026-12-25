### Known issue: a source's `where` on a zoned timestamp depends on the host's time zone

On a host whose time zone isn't UTC, a Delta or Iceberg source can read the wrong rows if its `where` compares a
timestamp with a time zone to a date or time without an offset, as in `where="ts >= '2026-01-01'"`
([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). UTC is right. The first
load and a later refresh can also treat the same timestamp differently: with the host in New York, the
first refresh kept the rows that UTC gives, and the second dropped new rows with the same timestamps,
from a Delta source with a change feed and from an Iceberg source.

- On DuckDB, the first load uses UTC and later changes the host's zone. The table then misses new
  rows near the bound and keeps deleted ones, or the refresh stops with `cannot delete`.
- On Polars, the first load uses the host's zone too, so a table that Polars wrote has the wrong rows
  near the bound from the start.

Write the bound with its offset: `ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'`. Changing the filter
doesn't repair rows that are already stored: write the node to a new sink, and keep the old table if the
source no longer has every row. A column without a time zone isn't affected. 0.9.0 to 0.12.1 do the same.
0.13 will read the bound in UTC and check the sinks that were written before.
