On Polars, a stored result over a table with a column that its query never names may be
computed again once, since the plan no longer holds that column
([#6516](https://github.com/AlexanderNenninger/sverify/issues/6516)). These are the results
of:

- an `sv.sql` step over a table with a `STRUCT` column, or a map with struct values
- any step, also one in Ibis, over a table with a column that is a list of structs

The rows are the same. The first refresh reads the node's sources in full and writes its
sink in full. On DuckDB and Spark nothing is computed again, since sverify refused these
queries there.

Where the sources no longer give all the rows the sink holds, such as a source that purges
its old rows, the refresh raises `SinkKept` and deletes nothing. It does so at every later
refresh too. Write such a node to a new sink, and keep the old one as the record of the
earlier rows.
