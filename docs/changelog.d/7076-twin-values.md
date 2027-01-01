### Two `ibis.memtable`s with the same rows keep their own column types

A query that reads two memtables, or two `VALUES` lists, with equal rows and different column types gave both the types of one of them: an `int64` and an `int32` column came back as two `int32` columns, under a `proved` report, and a sink stored them so. The values were right. A sum of such an `int64` column could stop with an overflow that it doesn't have, and where the column held only NULLs, Polars refused the query. In 0.13.3 and before, check the column types of a table stored from such a query; its next refresh after the upgrade stops or computes it again, as for a changed query ([#7076](https://github.com/AlexanderNenninger/sverify/issues/7076)).

A memtable's timestamps with the time zone UTC keep it. They came back without one where the column had no NULL.
