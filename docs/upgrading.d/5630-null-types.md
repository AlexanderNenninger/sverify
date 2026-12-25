### A typed `NULL` in a result column keeps its type

`SELECT NULL::BIGINT AS c` gives a `BIGINT` column, where 0.12 gave a `TINYINT`. The same holds
for `NULL::SMALLINT` and `NULL::INTEGER`, and for `ibis.null("int64")`. If a consumer relies on the
narrow type, cast the column. A `NULL` without a type is still a `TINYINT` column. To choose another
type, state it where the `NULL` is made: `NULL::VARCHAR`, or `ibis.null("string")`.

A stored node whose query makes a column of `NULL`s and reads it beside a value of another type, as
in `t.mutate(n=ibis.null()).select(c=ibis._.n.fill_null("007"))`, is computed again at the first
refresh. On DuckDB and Spark, 0.12 stored the number 7 there
([#5630](https://github.com/AlexanderNenninger/sverify/issues/5630)). If its source has lost rows
since, the refresh stops with a `SinkKept` error: write the node to a new sink.
