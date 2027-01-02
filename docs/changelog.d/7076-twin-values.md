### Two `ibis.memtable`s with the same rows keep their own column types

Fixes a wrong column type under a `proved` report, in 0.13.3 and before. A query that reads two memtables, or two `VALUES` lists, with equal rows and different column types gave both the types of one of them: an `int64` column beside an `int32` one came back as `int32`, and a sink stored it so. The values were right. A sum of such an `int64` column could stop with an overflow that it doesn't have, and where the column held only NULLs, Polars refused the query. [Upgrading](upgrading.md) says what happens to a table stored from such a query ([#7076](https://github.com/AlexanderNenninger/sverify/issues/7076)).

A memtable's timestamps with the time zone UTC keep it. They came back without one where the column had no NULL.
