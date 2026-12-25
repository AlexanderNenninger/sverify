### Known issue: a source's `where` on a zoned timestamp depends on the host's time zone

On a host whose time zone isn't UTC, a Delta source with a `where` that compares a timestamp with a
time zone to a date without an offset, such as `where="ts >= '2026-01-01'"`, reads later changes in
the host's zone. On DuckDB, the first load uses UTC, so the table then misses new rows near the bound and
keeps deleted ones, or the refresh stops with `cannot delete`. On Polars, the load uses the host's
zone too, so its rows can differ from DuckDB's
([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). Write the bound with its
offset: `ts >= TIMESTAMPTZ '2026-01-01 00:00:00+00'`. A table that is already wrong stays wrong
until it is computed again. A column without a time zone isn't affected. 0.9.0 to 0.12.1 do the
same.
