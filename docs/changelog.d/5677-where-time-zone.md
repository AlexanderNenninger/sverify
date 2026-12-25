### Known issue: a source's `where` on a zoned timestamp depends on the host's time zone

On a host whose time zone isn't UTC, a Delta or Iceberg source can read the wrong rows if its `where` compares a
timestamp with a time zone to a date or time without an offset, as in `where="ts >= '2026-01-01'"`, or uses a
function of the column, as in `hour(ts) < 6` ([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)).
UTC is right. 0.12.2 warns once for each source and `where` that this concerns, and names the bound to write.

- On DuckDB, the first load uses UTC and is right. Later refreshes, for a Delta source those through its change
  feed, use the host's zone. The table then misses new rows near the bound and keeps deleted ones, or the
  refresh stops with `cannot delete`.
- On Polars, the first load uses the host's zone too, so a table that Polars wrote has the wrong rows
  near the bound from the start.

Write the bound with its offset, `ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'`, which is right and doesn't warn.
Changing the filter doesn't repair rows that are already stored: write the node to a new sink, and keep the old
table if the source no longer has every row. A column without a time zone isn't affected. 0.9.0 to 0.12.1 do the
same, without the warning. 0.13 will read the bound in UTC and check the sinks that were written before.
