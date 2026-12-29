On Polars, a stored result over a table with a struct column that its query never names may
be computed again once, since the plan no longer holds that column
([#6516](https://github.com/AlexanderNenninger/sverify/issues/6516)). It applies to:

- an `sv.sql` step over a table with such a `STRUCT` column, or a map with struct values
- any step, also one in Ibis, over a table with a column that is a list of structs

Its sources are read in full at the first refresh, and its sink is written in full. On DuckDB
and Spark nothing is computed again, since sverify refused these queries there.

The refresh raises `SinkKept`, and writes nothing, where the sink holds rows that the
sources no longer give, such as those of a table that purges its old rows. Write such a
node to a new sink, and keep the old one as the record of the earlier rows.
