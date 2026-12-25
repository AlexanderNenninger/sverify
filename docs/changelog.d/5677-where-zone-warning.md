### A source's `where` on a zoned column warns where the host is not in UTC

A Delta or Iceberg source whose `where` compares a zoned timestamp column with a bound that has no
offset is read in the process's time zone, so the rows it keeps depend on the host
([#5677](https://github.com/AlexanderNenninger/sverify/issues/5677)). A refresh now warns once per
source where the zone is not UTC, naming the source and the bound with an offset
(`TIMESTAMPTZ '2026-01-01 00:00:00+00'`), which reads no zone and is fine. Changing the filter does
not repair rows that a sink stored before. The read itself changes in 0.13.
